"""Producer NEA rainfall live → Kafka `obs.rain` và `ref.stations` (docs/data_flows.md mục 1.2, 1.3, 1.6, 8).

Mỗi 60 giây gọi TRANG 1 của `date=<hôm nay SGT>` (25 mốc ≈ 2 giờ gần nhất). Trong 30 phút đầu sau 00:00 SGT gọi thêm
trang 1 của ngày hôm qua (các mốc cuối ngày có thể đến muộn). Mỗi poll trả lại ~25 mốc đã gửi, nên producer giữ một
cache (station_id, event_time) → value của 2 giờ gần nhất và chỉ gửi bản ghi MỚI hoặc ĐỔI GIÁ TRỊ; bản ghi trạm
(`ref.stations`) chỉ gửi khi trạm lần đầu thấy trong ngày SGT hoặc tên/tọa độ đổi. Downstream vẫn khử trùng lặp
(khởi động lại producer sẽ gửi lại các mốc trong cửa sổ).

Lưu response thô vào data/raw/nea/live/date=D/<fetch_id>.json (tùy chọn --save-raw) để truy vết `fetch_id`.

  .venv/Scripts/python scripts/produce_nea_live.py [--interval 60] [--once] [--dry-run] [--save-raw]

Biến môi trường: DATA_GOV_SG_API_KEY (tùy chọn), KAFKA_BOOTSTRAP (mặc định localhost:9092).
Chú ý: cùng một giới hạn tần suất data.gov.sg với backfill NEA; 1 request/phút là rất nhỏ so với giới hạn.
"""
import argparse
import importlib.util
import json
import logging
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from kafka_common import BOOTSTRAP, KafkaSender, UTC, iso_z, nea_station_message, normalize_nea_page

ROOT = Path(__file__).resolve().parents[1]
SGT = timezone(timedelta(hours=8))
CACHE_WINDOW = timedelta(hours=2, minutes=30)
log = logging.getLogger("produce_nea_live")


def load_backfill():
    spec = importlib.util.spec_from_file_location("nea_backfill", ROOT / "scripts/backfill_nea_rainfall.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class Dedup:
    """Cache của 2 giờ gần nhất: chỉ cho qua bản ghi mới hoặc đổi giá trị."""

    def __init__(self):
        self.vals: dict[tuple[str, str], object] = {}
        self.stations: dict[str, tuple] = {}
        self.station_day: dict[str, str] = {}

    def is_new(self, msg: dict) -> bool:
        key = (msg["station_id"], msg["event_time"])
        if key in self.vals and self.vals[key] == msg["value_mm"]:
            return False
        self.vals[key] = msg["value_mm"]
        return True

    def station_changed(self, st: dict, day: str) -> bool:
        loc = st.get("location") or {}
        sig = (st.get("deviceId"), st.get("name"), loc.get("latitude"), loc.get("longitude"))
        changed = self.stations.get(st["id"]) != sig or self.station_day.get(st["id"]) != day
        self.stations[st["id"]], self.station_day[st["id"]] = sig, day
        return changed

    def evict(self, now: datetime) -> None:
        cut = (now - CACHE_WINDOW).astimezone(SGT).strftime("%Y-%m-%dT%H:%M:%S")
        self.vals = {k: v for k, v in self.vals.items() if k[1][:19] >= cut}


def poll_once(nb, throttle, api_key, sender, dedup: Dedup, days: list[str], mode: str, raw_dir: Path | None,
              dry: bool) -> dict:
    stats = {"fetched": 0, "sent_obs": 0, "sent_stations": 0, "errors": []}
    for day in days:
        ingest = datetime.now(UTC)
        fetch_id = f"nea-{ingest:%Y%m%dT%H%M%SZ}-d{day}-p1"
        try:
            body = nb.http_get_json({"date": day}, api_key, throttle)
        except nb.NoData:
            continue
        except nb.FetchError as e:
            stats["errors"].append(f"{day}: {e}")
            log.error("%s: %s", day, e)
            continue
        stats["fetched"] += 1
        if raw_dir is not None:
            d = raw_dir / f"date={day}"
            d.mkdir(parents=True, exist_ok=True)
            (d / f"{fetch_id}.json").write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
        msgs, stations = normalize_nea_page(body, fetch_id, ingest, mode)
        for st in stations:
            if dedup.station_changed(st, day) and not dry:
                sender.send("ref.stations", st["id"], nea_station_message(st, day, ingest, mode))
                stats["sent_stations"] += 1
        for m in msgs:
            if dedup.is_new(m):
                if not dry:
                    sender.send("obs.rain", m["station_id"], m)
                stats["sent_obs"] += 1
    if sender is not None and not dry:
        bad = sender.flush(30)
        if bad:
            stats["errors"].append(f"{bad} message lỗi giao nhận: {sender.errors[:2]}")
    return stats


def main() -> None:
    for s in (sys.stdout, sys.stderr):
        if s is not None:
            s.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--bootstrap", default=BOOTSTRAP)
    ap.add_argument("--interval", type=float, default=60.0, help="giây giữa hai lần poll")
    ap.add_argument("--once", action="store_true", help="poll một lần rồi thoát")
    ap.add_argument("--dry-run", action="store_true", help="không gửi Kafka, chỉ in số bản ghi mới")
    ap.add_argument("--save-raw", action="store_true")
    ap.add_argument("--mode", default="live", choices=["live", "replay"])
    ap.add_argument("--data-dir", default=str(ROOT / "data"))
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", stream=sys.stderr)
    nb = load_backfill()
    api_key = os.environ.get("DATA_GOV_SG_API_KEY") or None
    throttle = nb.Throttle(base=1.8 if not api_key else 0.6, floor=1.8 if not api_key else 0.6)
    sender = None if args.dry_run else KafkaSender(args.bootstrap, "produce-nea-live")
    raw_dir = Path(args.data_dir) / "raw/nea/live" if args.save_raw else None
    dedup = Dedup()
    while True:
        t0 = time.monotonic()
        now = datetime.now(UTC)
        sgt = now.astimezone(SGT)
        days = [sgt.date().isoformat()]
        if sgt.hour == 0 and sgt.minute < 30:
            days.append((sgt.date() - timedelta(days=1)).isoformat())
        st = poll_once(nb, throttle, api_key, sender, dedup, days, args.mode, raw_dir, args.dry_run)
        dedup.evict(now)
        log.info("poll %s: gọi %d, bản ghi mới %d, trạm %d, lỗi %d", ",".join(days), st["fetched"], st["sent_obs"],
                 st["sent_stations"], len(st["errors"]))
        if args.once:
            sys.exit(1 if st["errors"] else 0)
        time.sleep(max(1.0, args.interval - (time.monotonic() - t0)))


if __name__ == "__main__":
    main()
