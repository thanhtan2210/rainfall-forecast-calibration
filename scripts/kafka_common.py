"""Dùng chung cho các producer Kafka (docs/data_flows.md mục 0.2, 8): định nghĩa topic, serialize bản ghi,
producer có kiểm tra giao nhận, và hàm chuẩn hóa NEA dùng chung cho live và replay.

Khóa message: obs.rain = station_id, obs.met = station_id, ref.stations = station_id, fcst.nwp = cell_id, fcst.nwp.runs = model.
Không đặt timestamp của message theo event_time: retention của Kafka tính theo timestamp message, nên bản ghi
lịch sử gửi lại (replay) phải mang timestamp lúc gửi, nếu không broker sẽ xóa ngay khi quá hạn lưu.
"""
import json
import os
from datetime import datetime, timedelta, timezone

SGT = timezone(timedelta(hours=8))
UTC = timezone.utc
BOOTSTRAP = os.environ.get("KAFKA_BOOTSTRAP", "localhost:9092")
DAY_MS = 24 * 3600 * 1000

# tên topic → (số partition, cấu hình). Theo docs/data_flows.md mục 8.
TOPICS = {
    "obs.rain": (3, {"cleanup.policy": "delete", "retention.ms": str(7 * DAY_MS)}),
    "ref.stations": (1, {"cleanup.policy": "compact", "min.cleanable.dirty.ratio": "0.1"}),
    "fcst.nwp": (3, {"cleanup.policy": "delete", "retention.ms": str(30 * DAY_MS)}),
    "fcst.nwp.runs": (1, {"cleanup.policy": "compact", "min.cleanable.dirty.ratio": "0.1"}),
    "obs.qc": (1, {"cleanup.policy": "delete", "retention.ms": str(30 * DAY_MS)}),     # cờ QC (scripts/obs_qc.py)
    "obs.met": (3, {"cleanup.policy": "delete", "retention.ms": str(7 * DAY_MS)}),       # gió/nhiệt/ẩm 1 phút
    "fcst.nea": (1, {"cleanup.policy": "delete", "retention.ms": str(30 * DAY_MS)}),     # dự báo NEA 24h/4 ngày
    "alerts.rain": (1, {"cleanup.policy": "delete", "retention.ms": str(30 * DAY_MS)}),  # scripts/alert_heavy_rain.py
}


def iso_z(dt: datetime) -> str:
    dt = dt.astimezone(UTC)
    return dt.strftime("%Y-%m-%dT%H:%M:%S") + (f".{dt.microsecond // 1000:03d}" if dt.microsecond else "") + "Z"


def iso_sgt(dt: datetime) -> str:
    return dt.astimezone(SGT).strftime("%Y-%m-%dT%H:%M:%S+08:00")


def dumps(value: dict) -> bytes:
    def default(o):
        if isinstance(o, datetime):
            return iso_z(o)
        raise TypeError(type(o))
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=default).encode("utf-8")


class KafkaSender:
    """Producer idempotent; send() không chặn, flush() trả số message lỗi giao nhận."""

    def __init__(self, bootstrap: str = BOOTSTRAP, client_id: str = "rainfall-producer"):
        from confluent_kafka import Producer
        self.errors: list[str] = []
        self.sent = 0
        self.p = Producer({"bootstrap.servers": bootstrap, "client.id": client_id, "enable.idempotence": True,
                           "compression.type": "lz4", "linger.ms": 50, "batch.size": 262144,
                           "queue.buffering.max.messages": 200000, "message.timeout.ms": 60000})

    def _cb(self, err, msg):
        if err is not None:
            self.errors.append(str(err))

    def send(self, topic: str, key: str, value: dict) -> None:
        while True:
            try:
                self.p.produce(topic, key=key.encode("utf-8"), value=dumps(value), on_delivery=self._cb)
                break
            except BufferError:  # hàng đợi nội bộ đầy: chờ broker nhận bớt
                self.p.poll(0.2)
        self.sent += 1
        self.p.poll(0)

    def flush(self, timeout: float = 60.0) -> int:
        left = self.p.flush(timeout)
        return len(self.errors) + left


# ---------------------------------------------------------------------------------------------------
# NEA: raw response → bản ghi chuẩn hóa (mục 1.3). Dùng cho live; replay đọc bronze đã chuẩn hóa bằng
# scripts/backfill_nea_rainfall.py:normalize_day, hai hàm cho cùng kết quả (kiểm ở verify_streaming_vs_gold.py).
# ---------------------------------------------------------------------------------------------------
def nea_obs_message(station_id: str, event_time: datetime, value, reading_type: str, ingest: datetime,
                    mode: str, fetch_id: str) -> dict:
    return {"schema_version": 1, "source": "nea_rainfall", "station_id": station_id,
            "event_time": iso_sgt(event_time), "interval_s": 300,
            "value_mm": None if value is None else float(value), "reading_type": reading_type,
            "ingest_time": iso_z(ingest), "producer_mode": mode, "fetch_id": fetch_id}


def nea_station_message(station: dict, seen_date_sgt: str, ingest: datetime, mode: str) -> dict:
    loc = station.get("location") or {}
    return {"schema_version": 1, "station_id": station["id"], "device_id": station.get("deviceId"),
            "name": station.get("name"), "lat": loc.get("latitude"), "lon": loc.get("longitude"),
            "seen_date_sgt": seen_date_sgt, "ingest_time": iso_z(ingest), "producer_mode": mode}


def normalize_nea_page(body: dict, fetch_id: str, ingest: datetime, mode: str):
    """Một trang response NEA → (list obs message, list station dict thô). Cùng quy tắc với normalize_day:
    khóa (station_id, event_time) trùng trong trang chỉ giữ bản đầu, giá trị null giữ nguyên."""
    data = body.get("data")
    if not isinstance(data, dict) or "readings" not in data:
        raise ValueError(f"response NEA không như dự kiến, keys={list(body)}")
    if data.get("readingUnit") != "mm":
        raise ValueError(f"readingUnit={data.get('readingUnit')!r}, mong đợi 'mm'")
    rtype = data.get("readingType")
    seen, out = set(), []
    for r in data["readings"]:
        et = datetime.fromisoformat(r["timestamp"]).astimezone(UTC)
        for d in r["data"]:
            key = (d["stationId"], et)
            if key in seen:
                continue
            seen.add(key)
            out.append(nea_obs_message(d["stationId"], et, d.get("value"), rtype, ingest, mode, fetch_id))
    return out, data.get("stations", [])


# NEA gió / nhiệt / ẩm 1 phút (scripts/check_nea_met.py): endpoint → tên biến trong obs.met
MET_VARS = {"air-temperature": "air_temperature", "relative-humidity": "relative_humidity",
            "wind-speed": "wind_speed", "wind-direction": "wind_direction"}


def normalize_nea_met_page(body: dict, endpoint: str, fetch_id: str, ingest: datetime, mode: str) -> list[dict]:
    """Một trang response NEA met → list message obs.met. Mốc làm tròn về phút (bản ghi cũ có giây = 59);
    khóa (station_id, event_time) trùng trong trang chỉ giữ bản đầu (trang mới nhất trước)."""
    data = body.get("data")
    if not isinstance(data, dict) or "readings" not in data:
        raise ValueError(f"response NEA met không như dự kiến, keys={list(body)}")
    var, unit, rtype = MET_VARS[endpoint], data.get("readingUnit"), data.get("readingType")
    loc = {s["id"]: (s.get("location") or {}) for s in data.get("stations", [])}   # trạm met: tọa độ đi kèm bản ghi
    seen, out = set(), []
    for r in data["readings"]:
        et = datetime.fromisoformat(r["timestamp"]).astimezone(UTC).replace(second=0, microsecond=0)
        for d in r["data"]:
            key = (d["stationId"], et)
            if key in seen:
                continue
            seen.add(key)
            v = d.get("value")
            out.append({"schema_version": 1, "source": "nea_met", "variable": var, "station_id": d["stationId"],
                        "event_time": iso_sgt(et), "interval_s": 60, "value": None if v is None else float(v),
                        "unit": unit, "reading_type": rtype,
                        "lat": loc.get(d["stationId"], {}).get("latitude"), "lon": loc.get(d["stationId"], {}).get("longitude"),
                        "ingest_time": iso_z(ingest), "producer_mode": mode,
                        "fetch_id": fetch_id})
    return out
