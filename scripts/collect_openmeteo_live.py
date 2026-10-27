"""Producer dự báo live Open-Meteo cho 5 mô hình × 24 ô → bronze (producer đầu tiên của `fcst.nwp`).

Theo docs/data_flows.md mục 3. Mỗi lần chạy (Task Scheduler gọi mỗi giờ):
  1. Đọc `https://api.open-meteo.com/data/<meta>/static/meta.json` của 5 mô hình để biết lần chạy mới nhất
     (`last_run_initialisation_time`, `last_run_availability_time`).
  2. Với mỗi mô hình, xét các chu kỳ từ lần chạy mới nhất lùi về --catchup-hours (khoảng cách chu kỳ =
     `update_interval_seconds` trong meta): chu kỳ nào chưa có file bronze thì tải đúng lần chạy đó bằng Single
     Runs API (`run=<init_time>`, mưa + tốc độ/hướng gió 10 m cho các ô của mô hình, 1 request đa vị trí/mô hình).
     Nhờ vậy máy tắt vài giờ vẫn bù được các lần chạy bị lỡ; lần chạy chưa có dữ liệu thì thử lại giờ sau.
  3. Ghi bronze nguyên tử, mỗi (mô hình, lần chạy) một file Parquet:
       data/bronze/fcst_nwp_live/model=<m>/init_date=YYYY-MM-DD/init=YYYYMMDDTHH.parquet
     cùng schema với bronze backfill (data_flows.md mục 2.3): `init_time_method = single_run`,
     `previous_day` = NULL, `issue_time = init_time + 12 h` (Q1, giả định như lịch sử),
     `producer_mode = live`, `ingest_time`. Bảng lần chạy (availability thật từ meta.json — để kiểm L = 12 h):
       data/bronze/fcst_nwp_runs/model=<m>/init=YYYYMMDDTHH.parquet
     Gió u/v tính từ tốc độ + hướng như backfill.
  Chạy lại không tạo dữ liệu trùng: file của (mô hình, init) đã có thì bỏ qua; ghi bằng đổi tên file tạm.

Đích ghi là `ParquetSink` (nhận danh sách message {key, value} cho mỗi lần chạy). Với --kafka, `MultiSink` ghi bronze
rồi `KafkaSink` gửi cùng message vào `fcst.nwp` (key cell_id) và một bản ghi `fcst.nwp.runs` (key model); lỗi Kafka chỉ
cảnh báo, lượt sau gửi bù (đánh dấu data/live/kafka_sent/*.ok).

Trạng thái: data/live/collector_status.json (lần chạy cuối, lần chạy mới nhất mỗi mô hình) và
data/logs/collect_openmeteo_live.log. `--status` in tóm tắt và thoát với mã 1 nếu thu thập đã dừng quá --stale-hours.

  .venv/Scripts/python scripts/collect_openmeteo_live.py              # chạy một lượt (Task Scheduler gọi lệnh này)
  .venv/Scripts/python scripts/collect_openmeteo_live.py --status
  .venv/Scripts/python scripts/collect_openmeteo_live.py --dry-run    # chỉ in kế hoạch
  .venv/Scripts/python scripts/collect_openmeteo_live.py --write-cells-config   # sinh lại config/openmeteo_cells.json
"""
import argparse
import http.client
import importlib.util
import json
import logging
import math
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

ROOT = Path(__file__).resolve().parents[1]
UTC = timezone.utc
META_URL = "https://api.open-meteo.com/data/{meta}/static/meta.json"
SINGLE_URL = "https://single-runs-api.open-meteo.com/v1/forecast"
UA = {"User-Agent": "rainfall-forecast-calibration/0.1"}
LAG_H = 12  # L, quyết định Q1
# Tên meta.json của từng mô hình (docs/data_flows.md mục 3.2). gfs_seamless → ncep_gfs013 và jma_seamless →
# jma_gsm là suy đoán theo lưới ô (câu hỏi mở #7); cmc_gem_gdps đã ngừng từ 05/2026, dùng cmc_gem_gdps_15km.
META = {"ecmwf_ifs025": "ecmwf_ifs025", "ecmwf_aifs025_single": "ecmwf_aifs025_single",
        "gfs_seamless": "ncep_gfs013", "gem_global": "cmc_gem_gdps_15km", "jma_seamless": "jma_gsm"}
BASES = {"precipitation": "mm", "wind_speed_10m": "m/s", "wind_direction_10m": "°"}

log = logging.getLogger("collect_openmeteo_live")

TS = pa.timestamp("us", tz="UTC")
# Bảng lần chạy (fcst.nwp.runs, docs/data_flows.md mục 3.3). Schema tường minh để các file đọc chung được
# (availability/modification/data_end chỉ biết cho lần chạy mới nhất trong meta.json lúc phát hiện).
RUNS_SCHEMA = pa.schema([
    ("model", pa.string()), ("init_time", TS), ("availability_time", TS), ("modification_time", TS),
    ("data_end_time", TS), ("update_interval_s", pa.int32()), ("temporal_resolution_s", pa.int32()),
    ("detected_time", TS), ("n_rows", pa.int64()), ("n_cells", pa.int32()), ("max_lead_h", pa.int32()),
])


def load_backfill_module():
    spec = importlib.util.spec_from_file_location("om_backfill", ROOT / "scripts/backfill_openmeteo_previous_runs.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def http_json(url: str, retries: int = 4):
    last = ""
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=90) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            raw = e.read()
            try:
                reason = json.loads(raw).get("reason", "")
            except ValueError:
                reason = raw[:120].decode("utf-8", "replace")
            if e.code == 429:
                log.warning("429 (%s) → chờ 65 s", reason)
                time.sleep(65)
                last = f"429 {reason}"
                continue
            if e.code >= 500:
                last = f"HTTP {e.code} {reason}"
                time.sleep(5 * (attempt + 1))
                continue
            raise ApiError(e.code, reason)
        except (urllib.error.URLError, TimeoutError, ConnectionError, http.client.HTTPException, ValueError) as e:
            last = f"{type(e).__name__}: {e}"
            time.sleep(5 * (attempt + 1))
    raise ApiError(0, f"hết lượt thử: {last}")


class ApiError(Exception):
    def __init__(self, code: int, reason: str):
        super().__init__(f"HTTP {code}: {reason}")
        self.code, self.reason = code, reason


# ---------------------------------------------------------------------------------------------------
# Sink
# ---------------------------------------------------------------------------------------------------
class ParquetSink:
    """Ghi mỗi (mô hình, lần chạy) thành một file Parquet nguyên tử; has_run() là cơ chế chống trùng."""

    def __init__(self, bronze: Path, schema: pa.Schema):
        self.bronze, self.schema = bronze, schema

    def _data_path(self, model: str, init: datetime) -> Path:
        return self.bronze / "fcst_nwp_live" / f"model={model}" / f"init_date={init:%Y-%m-%d}" / f"init={init:%Y%m%dT%H}.parquet"

    def _runs_path(self, model: str, init: datetime) -> Path:
        return self.bronze / "fcst_nwp_runs" / f"model={model}" / f"init={init:%Y%m%dT%H}.parquet"

    def has_run(self, model: str, init: datetime) -> bool:
        return self._data_path(model, init).exists() and self._runs_path(model, init).exists()

    def write_run(self, model: str, init: datetime, messages: list[dict], run_info: dict) -> int:
        cols = {f.name: [m["value"][f.name] for m in messages] for f in self.schema}
        table = pa.Table.from_arrays([pa.array(cols[f.name], type=f.type) for f in self.schema], schema=self.schema)
        self._atomic(table, self._data_path(model, init))
        info = pa.Table.from_arrays([pa.array([run_info[f.name]], type=f.type) for f in RUNS_SCHEMA], schema=RUNS_SCHEMA)
        self._atomic(info, self._runs_path(model, init))
        return table.num_rows

    @staticmethod
    def _atomic(table: pa.Table, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        pq.write_table(table, tmp, compression="zstd")
        os.replace(tmp, path)


class KafkaSink:
    """Gửi mỗi lần chạy vào `fcst.nwp` (key cell_id) và `fcst.nwp.runs` (key model). Đánh dấu đã gửi bằng file
    data/live/kafka_sent/<model>_<init>.ok sau khi broker xác nhận hết message; chưa có file thì lượt sau gửi lại."""

    def __init__(self, state_dir: Path, bootstrap: str | None = None):
        self.dir, self.bootstrap, self._sender = state_dir, bootstrap, None

    def _marker(self, model: str, init: datetime) -> Path:
        return self.dir / f"{model}_{init:%Y%m%dT%H}.ok"

    def has_run(self, model: str, init: datetime) -> bool:
        return self._marker(model, init).exists()

    def write_run(self, model: str, init: datetime, messages: list[dict], run_info: dict) -> int:
        if self._sender is None:
            from kafka_common import BOOTSTRAP, KafkaSender
            self._sender = KafkaSender(self.bootstrap or BOOTSTRAP, "collect-openmeteo-live")
        self._sender.errors.clear()
        for m in messages:
            self._sender.send("fcst.nwp", m["key"], m["value"])
        info = {k: run_info.get(k) for k in ("model", "meta_name", "init_time", "availability_time", "modification_time",
                                              "data_end_time", "update_interval_s", "temporal_resolution_s", "detected_time")}
        self._sender.send("fcst.nwp.runs", model, info)
        bad = self._sender.flush(60)
        if bad:
            raise RuntimeError(f"{bad} message lỗi giao nhận: {self._sender.errors[:2]}")
        self.dir.mkdir(parents=True, exist_ok=True)
        self._marker(model, init).write_text(datetime.now(UTC).isoformat(), encoding="utf-8")
        return len(messages)


class MultiSink:
    """Ghi bronze Parquet trước, rồi gửi Kafka. Lỗi Kafka KHÔNG làm hỏng lượt chạy: bronze vẫn có, lượt sau (cửa sổ bù
    --catchup-hours) tải lại lần chạy đó và chỉ gửi phần còn thiếu."""

    def __init__(self, parquet: ParquetSink, kafka: KafkaSink):
        self.parquet, self.kafka = parquet, kafka
        self.kafka_failed: list[str] = []

    def has_run(self, model: str, init: datetime) -> bool:
        return self.parquet.has_run(model, init) and self.kafka.has_run(model, init)

    def write_run(self, model: str, init: datetime, messages: list[dict], run_info: dict) -> int:
        n = len(messages)
        if not self.parquet.has_run(model, init):
            n = self.parquet.write_run(model, init, messages, run_info)
        try:
            self.kafka.write_run(model, init, messages, run_info)
            log.info("%s %s: đã gửi Kafka (fcst.nwp + fcst.nwp.runs)", model, init.isoformat())
        except Exception as e:  # noqa: BLE001
            self.kafka_failed.append(f"{model} {init:%Y-%m-%dT%HZ}: {e}")
            log.warning("%s %s: chưa gửi được Kafka (%s); sẽ thử lại ở lượt sau", model, init.isoformat(), e)
        return n


# ---------------------------------------------------------------------------------------------------
# Producer
# ---------------------------------------------------------------------------------------------------
def build_messages(model: str, cells: list[dict], body: list[dict], init: datetime, ingest: datetime) -> list[dict]:
    """Single Runs → danh sách message {key = cell_id, value = bản ghi mục 2.3}; chỉ giữ giá trị khác null."""
    msgs: list[dict] = []
    for cell, res in zip(cells, body):
        if abs(res["latitude"] - cell["lat"]) > 1e-4 or abs(res["longitude"] - cell["lon"]) > 1e-4:
            raise ApiError(0, f"API trả ô {res['latitude']},{res['longitude']}, mong đợi {cell['lat']},{cell['lon']}")
        cell_id = f"{model}|{cell['lat']:.4f}|{cell['lon']:.4f}"
        h = res["hourly"]
        times = [datetime.fromisoformat(t).replace(tzinfo=UTC) for t in h["time"]]
        fetch_id = f"omlive-{model}-{init:%Y%m%dT%H}"

        def rec(variable, unit, vt, value):
            return {"key": cell_id, "value": {
                "schema_version": 1, "source": "open_meteo_single_runs", "model": model,
                "cell_lat": cell["lat"], "cell_lon": cell["lon"], "cell_id": cell_id, "variable": variable,
                "unit": unit, "event_time": vt, "interval_s": 3600, "value": float(value), "init_time": init,
                "init_time_method": "single_run", "previous_day": None,
                "lead_h": int((vt - init).total_seconds() // 3600), "issue_time": init + timedelta(hours=LAG_H),
                "issue_time_method": "init_plus_assumed_lag_12h", "ingest_time": ingest,
                "producer_mode": "live", "fetch_id": fetch_id}}

        for i, vt in enumerate(times):
            for b, unit in BASES.items():
                v = h[b][i]
                if v is not None:
                    msgs.append(rec(b, unit, vt, v))
            sp, di = h["wind_speed_10m"][i], h["wind_direction_10m"][i]
            if sp is not None and di is not None:
                rad = math.radians(di)
                msgs.append(rec("wind_u_10m", "m/s", vt, -sp * math.sin(rad)))
                msgs.append(rec("wind_v_10m", "m/s", vt, -sp * math.cos(rad)))
    return msgs


def fetch_run(model: str, cells: list[dict], init: datetime, forecast_days: int) -> list[dict]:
    params = {"latitude": ",".join(str(c["req_lat"]) for c in cells), "longitude": ",".join(str(c["req_lon"]) for c in cells),
              "hourly": ",".join(BASES), "models": model, "timezone": "GMT", "wind_speed_unit": "ms",
              "run": f"{init:%Y-%m-%dT%H:%M}", "forecast_days": forecast_days}
    body = http_json(f"{SINGLE_URL}?{urllib.parse.urlencode(params)}")
    return body if isinstance(body, list) else [body]


def to_dt(ts) -> datetime | None:
    return datetime.fromtimestamp(ts, UTC) if ts else None


def run_once(args, sink: ParquetSink, cells: dict) -> dict:
    now = datetime.now(UTC)
    status = {"started": now.isoformat(timespec="seconds"), "models": {}, "errors": []}
    for model in args.models:
        ms = status["models"][model] = {"latest_init": None, "fetched": [], "skipped": 0, "unavailable": [], "error": None}
        try:
            meta = http_json(META_URL.format(meta=META[model]))
        except ApiError as e:
            ms["error"] = f"meta: {e}"
            status["errors"].append(f"{model} meta: {e}")
            log.error("%s: không đọc được meta.json: %s", model, e)
            continue
        latest = to_dt(meta["last_run_initialisation_time"])
        interval = timedelta(seconds=meta.get("update_interval_seconds") or 21600)
        ms["latest_init"] = latest.isoformat(timespec="seconds")
        n_cycles = int(timedelta(hours=args.catchup_hours) / interval) + 1
        for k in range(n_cycles):
            init = latest - k * interval
            if sink.has_run(model, init):
                ms["skipped"] += 1
                continue
            if args.dry_run:
                log.info("%s: sẽ tải lần chạy %s", model, init.isoformat())
                ms["fetched"].append(f"{init:%Y-%m-%dT%HZ} (dry-run)")
                continue
            try:
                ingest = datetime.now(UTC)
                body = fetch_run(model, cells[model], init, args.forecast_days)
                msgs = build_messages(model, cells[model], body, init, ingest)
                if not msgs:
                    raise ApiError(400, "lần chạy không có giá trị nào (toàn null)")
            except ApiError as e:
                if e.code == 400:  # lần chạy chưa có trong Single Runs / không tồn tại: thử lại giờ sau
                    ms["unavailable"].append(f"{init:%Y-%m-%dT%HZ}: {e.reason[:60]}")
                    log.warning("%s %s chưa có dữ liệu: %s", model, init.isoformat(), e.reason)
                else:
                    ms["error"] = f"{init:%Y-%m-%dT%HZ}: {e}"
                    status["errors"].append(f"{model} {init:%Y-%m-%dT%HZ}: {e}")
                    log.error("%s %s lỗi: %s", model, init.isoformat(), e)
                continue
            is_latest = init == latest
            run_info = {"model": model, "meta_name": META[model], "init_time": init, "availability_time": to_dt(meta["last_run_availability_time"]) if is_latest else None,
                        "modification_time": to_dt(meta.get("last_run_modification_time")) if is_latest else None,
                        "data_end_time": to_dt(meta.get("data_end_time")) if is_latest else None,
                        "update_interval_s": int(interval.total_seconds()),
                        "temporal_resolution_s": meta.get("temporal_resolution_seconds"),
                        "detected_time": ingest, "n_rows": len(msgs), "n_cells": len(cells[model]),
                        "max_lead_h": max(m["value"]["lead_h"] for m in msgs)}
            n = sink.write_run(model, init, msgs, run_info)
            ms["fetched"].append(f"{init:%Y-%m-%dT%HZ} ({n} dòng, lead tối đa {run_info['max_lead_h']} h)")
            log.info("%s: ghi lần chạy %s — %d dòng, lead tối đa %d h", model, init.isoformat(), n, run_info["max_lead_h"])
            time.sleep(args.sleep)
    status["finished"] = datetime.now(UTC).isoformat(timespec="seconds")
    return status


def acquire_lock(path: Path, stale_s: int = 1800) -> bool:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and time.time() - path.stat().st_mtime > stale_s:
        path.unlink(missing_ok=True)
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        os.write(fd, str(os.getpid()).encode())
        os.close(fd)
        return True
    except FileExistsError:
        return False


def print_status(status_file: Path, stale_hours: float) -> int:
    if not status_file.exists():
        print("chưa có trạng thái: collector chưa chạy lần nào")
        return 1
    st = json.loads(status_file.read_text(encoding="utf-8"))
    last = datetime.fromisoformat(st["last_finished"])
    age_h = (datetime.now(UTC) - last).total_seconds() / 3600
    ok_at = st.get("last_success")
    print(f"lần chạy cuối kết thúc: {st['last_finished']} ({age_h:.1f} giờ trước); lần cuối không lỗi: {ok_at}")
    for m, ms in st["models"].items():
        print(f"  {m:22s} lần chạy mới nhất theo meta: {ms['latest_init']}; lượt trước tải {len(ms['fetched'])}, "
              f"bỏ qua {ms['skipped']}, chưa có {len(ms['unavailable'])}" + (f"; LỖI {ms['error']}" if ms["error"] else ""))
    if st.get("errors"):
        print("lỗi lượt cuối:", "; ".join(st["errors"]))
    stale = age_h > stale_hours
    print("TRẠNG THÁI: " + (f"DỪNG (quá {stale_hours} giờ chưa chạy)" if stale else "đang chạy bình thường"))
    return 1 if stale else 0


def main() -> None:
    for stream in (sys.stdout, sys.stderr):  # pythonw (Task Scheduler) có thể không có stdout/stderr
        if stream is not None:
            stream.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-dir", default=str(ROOT / "data"))
    ap.add_argument("--cells-config", default=str(ROOT / "config/openmeteo_cells.json"))
    ap.add_argument("--models", nargs="*", default=list(META))
    ap.add_argument("--catchup-hours", type=int, default=48, help="bù các lần chạy lỡ trong khoảng này")
    ap.add_argument("--forecast-days", type=int, default=9, help="số ngày dự báo lưu (≥ 9 để phủ hết ngày thứ 7)")
    ap.add_argument("--sleep", type=float, default=1.0)
    ap.add_argument("--kafka", action="store_true", help="ngoài bronze còn gửi vào fcst.nwp và fcst.nwp.runs "
                    "(broker: biến môi trường KAFKA_BOOTSTRAP, mặc định localhost:9092)")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--stale-hours", type=float, default=3.0)
    ap.add_argument("--write-cells-config", action="store_true")
    args = ap.parse_args()
    data = Path(args.data_dir)
    status_file = data / "live/collector_status.json"

    if args.status:
        sys.exit(print_status(status_file, args.stale_hours))
    if args.write_cells_config:
        om = load_backfill_module()
        cells = om.build_cells(ROOT / "docs/samples/openmeteo_station_cells_2026-10-25.json",
                               ROOT / "data/raw/nea/rainfall/date=2026-10-24/page-0001.json")
        Path(args.cells_config).write_text(json.dumps({"_comment": "24 ô lưới (mô hình × ô) phủ các trạm NEA; req_lat/req_lon = "
                                                       "tọa độ trạm đại diện dùng để gọi API (xem scripts/backfill_openmeteo_previous_runs.py). "
                                                       "Sinh bằng collect_openmeteo_live.py --write-cells-config.", "cells": cells},
                                                      ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print("đã ghi", args.cells_config)
        return

    (data / "logs").mkdir(parents=True, exist_ok=True)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                        handlers=[logging.FileHandler(data / "logs/collect_openmeteo_live.log", encoding="utf-8")]
                        + ([logging.StreamHandler(sys.stderr)] if sys.stderr is not None else []))
    cells = json.loads(Path(args.cells_config).read_text(encoding="utf-8"))["cells"]
    lock = data / "live/collector.lock"
    if not acquire_lock(lock):
        log.warning("đang có một lượt chạy khác (khóa %s), bỏ qua", lock)
        return
    try:
        om = load_backfill_module()
        sink = ParquetSink(data / "bronze", om.SCHEMA)
        if args.kafka:
            sink = MultiSink(sink, KafkaSink(data / "live/kafka_sent"))
        status = run_once(args, sink, cells)
        status["kafka_pending"] = list(getattr(sink, "kafka_failed", []))
    finally:
        lock.unlink(missing_ok=True)
    prev = json.loads(status_file.read_text(encoding="utf-8")) if status_file.exists() else {}
    out = {"last_finished": status["finished"], "last_success": status["finished"] if not status["errors"] else prev.get("last_success"),
           "models": status["models"], "errors": status["errors"], "kafka_pending": status.get("kafka_pending", [])}
    if not args.dry_run:
        status_file.parent.mkdir(parents=True, exist_ok=True)
        status_file.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    log.info("xong: %d mô hình, %d lỗi", len(status["models"]), len(status["errors"]))
    sys.exit(1 if status["errors"] else 0)


if __name__ == "__main__":
    main()
