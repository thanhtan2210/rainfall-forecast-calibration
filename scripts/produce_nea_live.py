"""Producer NEA rainfall live → Kafka `obs.rain` và `ref.stations` (docs/data_flows.md mục 1.2, 1.3, 1.6, 8).

Mỗi 60 giây gọi TRANG 1 của `date=<hôm nay SGT>` (mưa: 25 mốc ≈ 2 giờ gần nhất; thêm 4 endpoint gió/nhiệt/ẩm → `obs.met`,
25 phút gần nhất, trừ khi --no-met). Trong 30 phút đầu sau 00:00 SGT gọi thêm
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
import io
import json
import logging
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from kafka_common import (BOOTSTRAP, MET_VARS, KafkaSender, UTC, iso_z, nea_station_message, normalize_nea_met_page,
                          normalize_nea_page)
from bloom import RotatingBloom
from script_utils import load_script

ROOT = Path(__file__).resolve().parents[1]
SGT = timezone(timedelta(hours=8))
CACHE_WINDOW = timedelta(hours=2, minutes=30)
# Bloom: ~65 trạm × 30 mốc ≈ 2 000 khóa phân biệt mỗi cửa sổ, lấy dư 2,5 lần; p = 0,1 % → m ≈ 72 000 bit (9 KB), k = 10
BLOOM_N, BLOOM_P = 5000, 0.001
log = logging.getLogger("produce_nea_live")


def load_backfill():
    return load_script("nea_backfill", ROOT / "scripts/backfill_nea_rainfall.py")


class Dedup:
    """Hai tầng: Bloom filter xoay vòng (scripts/bloom.py) rồi cache 2 giờ gần nhất (station_id, event_time) → value.

    Khóa Bloom = trạm|mốc|giá trị. Bloom trả "chưa thấy" → chắc chắn mới (không âm tính giả), gửi luôn không cần tra cache.
    Bloom trả "có thể đã thấy" → tra cache: trùng giá trị thì bỏ; không trùng là dương tính giả của Bloom (đếm `bloom_fp`).
    Bloom xoay mỗi CACHE_WINDOW nên nhớ mỗi khóa ≥ CACHE_WINDOW kể từ lúc thêm ≥ thời gian cache giữ khóa đó
    → kết quả giống hệt chỉ dùng cache (kiểm ở scripts/test_bloom.py); cache vẫn giữ để phát hiện bản ghi đổi giá trị.
    """

    def __init__(self, bloom: bool = True):
        self.vals: dict[tuple[str, str], object] = {}
        self.stations: dict[str, tuple] = {}
        self.station_day: dict[str, str] = {}
        self.bloom = RotatingBloom(BLOOM_N, BLOOM_P) if bloom else None
        self.rotated_at: datetime | None = None
        self.stats = {"bloom_new": 0, "bloom_maybe": 0, "bloom_fp": 0}

    def is_new(self, msg: dict) -> bool:
        if "value_mm" not in msg:                        # obs.met: trường giá trị tên `value`
            msg = {**msg, "value_mm": msg["value"]}
        key = (msg["station_id"], msg["event_time"])
        if self.bloom is not None:
            bk = f"{key[0]}|{key[1]}|{msg['value_mm']}"
            if bk not in self.bloom:
                self.stats["bloom_new"] += 1
                self.bloom.add(bk)
                self.vals[key] = msg["value_mm"]
                return True
            self.stats["bloom_maybe"] += 1
            if not (key in self.vals and self.vals[key] == msg["value_mm"]):
                self.stats["bloom_fp"] += 1
                self.bloom.add(bk)                   # thêm vào filter hiện tại, nếu không sẽ bị quên sau khi xoay
                self.vals[key] = msg["value_mm"]
                return True
            return False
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
        if self.bloom is not None:
            if self.rotated_at is None:
                self.rotated_at = now
            elif now - self.rotated_at >= CACHE_WINDOW:
                self.bloom.rotate()
                self.rotated_at = now


def poll_met(nb, throttle, api_key, sender, dedups: dict, days: list[str], mode: str, dry: bool, stats: dict) -> None:
    """Gió/nhiệt/ẩm 1 phút → obs.met: trang 1 (25 phút gần nhất) của mỗi endpoint; Dedup riêng cho mỗi biến."""
    for ep in MET_VARS:
        for day in days:
            ingest = datetime.now(UTC)
            fetch_id = f"nea-{ep}-{ingest:%Y%m%dT%H%M%SZ}-d{day}-p1"
            try:
                body = nb.http_get_json({"date": day}, api_key, throttle, nb.URL.rsplit("/", 1)[0] + "/" + ep)
            except nb.NoData:
                continue
            except nb.FetchError as e:
                stats["errors"].append(f"{ep} {day}: {e}")
                log.error("%s %s: %s", ep, day, e)
                continue
            stats["fetched"] += 1
            for m in normalize_nea_met_page(body, ep, fetch_id, ingest, mode):
                if dedups[ep].is_new(m):
                    if not dry:
                        sender.send("obs.met", m["station_id"], m)
                    stats["sent_met"] += 1


def poll_once(nb, throttle, api_key, sender, dedup: Dedup, days: list[str], mode: str, raw_dir: Path | None,
              dry: bool, met: dict | None = None) -> dict:
    stats = {"fetched": 0, "sent_obs": 0, "sent_stations": 0, "sent_met": 0, "errors": []}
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
    if met is not None:
        poll_met(nb, throttle, api_key, sender, met, days, mode, dry, stats)
    if sender is not None and not dry:
        bad = sender.flush(30)
        if bad:
            stats["errors"].append(f"{bad} message lỗi giao nhận: {sender.errors[:2]}")
    return stats


def main() -> None:
    for s in (sys.stdout, sys.stderr):
        if isinstance(s, io.TextIOWrapper):
            s.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--bootstrap", default=BOOTSTRAP)
    ap.add_argument("--interval", type=float, default=60.0, help="giây giữa hai lần poll")
    ap.add_argument("--once", action="store_true", help="poll một lần rồi thoát")
    ap.add_argument("--dry-run", action="store_true", help="không gửi Kafka, chỉ in số bản ghi mới")
    ap.add_argument("--save-raw", action="store_true")
    ap.add_argument("--no-met", action="store_true", help="không poll gió/nhiệt/ẩm (obs.met)")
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
    met = None if args.no_met else {ep: Dedup() for ep in MET_VARS}
    while True:
        t0 = time.monotonic()
        now = datetime.now(UTC)
        sgt = now.astimezone(SGT)
        days = [sgt.date().isoformat()]
        if sgt.hour == 0 and sgt.minute < 30:
            days.append((sgt.date() - timedelta(days=1)).isoformat())
        st = poll_once(nb, throttle, api_key, sender, dedup, days, args.mode, raw_dir, args.dry_run, met)
        for d in [dedup, *(met or {}).values()]:
            d.evict(now)
        b = dedup.stats
        log.info("poll %s: gọi %d, bản ghi mới %d, met %d, trạm %d, lỗi %d | bloom mới %d, có-thể %d, dương tính giả hoặc hết hạn %d (%.3f%%)",
                 ",".join(days), st["fetched"], st["sent_obs"], st["sent_met"], st["sent_stations"], len(st["errors"]), b["bloom_new"],
                 b["bloom_maybe"], b["bloom_fp"], 100 * b["bloom_fp"] / max(1, b["bloom_maybe"]))
        if args.once:
            sys.exit(1 if st["errors"] else 0)
        time.sleep(max(1.0, args.interval - (time.monotonic() - t0)))


if __name__ == "__main__":
    main()
