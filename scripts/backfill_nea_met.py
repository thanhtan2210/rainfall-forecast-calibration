"""Backfill NEA gió / nhiệt / ẩm 1 phút (4 endpoint của scripts/check_nea_met.py) → data/raw/nea/met/<biến>/date=D/.

Mỗi (biến, ngày) ~58 trang (25 phút/trang); ngày xong có `_complete` (hoặc `_empty` khi NEA không có dữ liệu) nên dừng /
chạy lại không tải lại (cùng cơ chế fetch_day của scripts/backfill_nea_rainfall.py). Thứ tự: ngày MỚI trước (dữ liệu
gần đây dùng được sớm nhất). Chạy một luồng và chậm (mặc định 2,5 s/request) vì dùng chung hạn mức data.gov.sg với producer
live (5 request/phút). Không đi qua Kafka: lịch sử được biến đổi bằng batch (scripts/transform_obs_met.py).

  python scripts/backfill_nea_met.py --start 2024-01-01 [--end <hôm qua>] [--sleep 2.5]
Trên server chạy nền: scripts/remote.sh met-backfill (container rf-met-backfill, log data/logs/met_backfill.log).
"""
import argparse
import io
import os
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from kafka_common import MET_VARS  # noqa: E402
from script_utils import load_script  # noqa: E402

SGT = timezone(timedelta(hours=8))
BASE = "https://api-open.data.gov.sg/v2/real-time/api/"


def main() -> int:
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--start", default="2024-01-01")
    ap.add_argument("--end", help="mặc định: hôm qua (SGT)")
    ap.add_argument("--sleep", type=float, default=2.5)
    ap.add_argument("--data-dir", default=str(ROOT / "data"))
    args = ap.parse_args()
    nb = load_script("nea_backfill", ROOT / "scripts/backfill_nea_rainfall.py")
    key = os.environ.get("DATA_GOV_SG_API_KEY") or None
    gap = min(args.sleep, 0.6) if key else args.sleep
    throttle = nb.Throttle(base=gap, floor=gap)
    raw = Path(args.data_dir) / "raw/nea/met"
    d0 = date.fromisoformat(args.start)
    d1 = date.fromisoformat(args.end) if args.end else datetime.now(SGT).date() - timedelta(days=1)
    days = [d1 - timedelta(days=k) for k in range((d1 - d0).days + 1)]
    todo = [(d, ep) for d in days for ep in MET_VARS
            if not ((raw / ep / f"date={d}" / "_complete").exists() or (raw / ep / f"date={d}" / "_empty").exists())]
    print(f"{d0} → {d1}: {len(days) * len(MET_VARS)} (ngày, biến), còn {len(todo)}; {gap} s/request", flush=True)
    t0, errors = time.time(), 0
    for i, (d, ep) in enumerate(todo, 1):
        try:
            status, _ = nb.fetch_day(raw / ep, d, key, throttle, BASE + ep)
        except nb.FetchError as e:
            errors += 1
            status = f"LỖI {e}"
        if i % 20 == 0 or status.startswith("LỖI"):
            el = time.time() - t0
            print(f"[{i}/{len(todo)}] {d} {ep}: {status}; {el / 3600:.1f} giờ, còn ~{el / i * (len(todo) - i) / 3600:.1f} giờ, "
                  f"lỗi {errors}", flush=True)
    print(f"xong: {len(todo)} (ngày, biến), lỗi {errors}", flush=True)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
