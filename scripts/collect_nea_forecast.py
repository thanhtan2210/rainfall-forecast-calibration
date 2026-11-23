"""Thu dự báo NEA 24 giờ / 4 ngày (scripts/nea_forecast.py) → data/raw/nea/forecast + topic Kafka `fcst.nea` (mục 5.5).

Live (cron mỗi giờ, scripts/remote.sh install-schedule): ngày phát hành hôm qua và hôm nay SGT; gửi lại mọi lần phát hành
của hai ngày đó (vài trăm bản ghi) — downstream MERGE theo (sản phẩm, lần phát hành, ngày mục tiêu, vùng) nên trùng vô hại.
Backfill: --start/--end, dùng file thô đã có cho ngày đã qua (chỉ tải ngày còn thiếu).

  python scripts/collect_nea_forecast.py --kafka                                   # live
  python scripts/collect_nea_forecast.py --start 2026-08-25 --end 2026-11-22 --kafka [--mode replay]
"""
import argparse
import io
import json
import os
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import nea_forecast as nf  # noqa: E402
from script_utils import load_script  # noqa: E402


def main() -> int:
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--start")
    ap.add_argument("--end")
    ap.add_argument("--kafka", action="store_true", help="gửi vào fcst.nea (mặc định chỉ lưu file thô)")
    ap.add_argument("--mode", default=None, choices=["live", "replay"])
    ap.add_argument("--bootstrap")
    ap.add_argument("--data-dir", default=str(ROOT / "data"))
    args = ap.parse_args()
    nb = load_script("nea_backfill", ROOT / "scripts/backfill_nea_rainfall.py")
    key = os.environ.get("DATA_GOV_SG_API_KEY") or None
    throttle = nb.Throttle(base=1.8 if not key else 0.6, floor=1.8 if not key else 0.6)
    raw = Path(args.data_dir) / "raw/nea/forecast"
    today = datetime.now(nf.SGT).date()
    if args.start:
        d0, d1 = date.fromisoformat(args.start), date.fromisoformat(args.end)
    else:
        d0, d1 = today - timedelta(days=1), today
    mode = args.mode or ("replay" if args.start else "live")
    sender = None
    if args.kafka:
        from kafka_common import BOOTSTRAP, KafkaSender
        sender = KafkaSender(args.bootstrap or BOOTSTRAP, "collect-nea-forecast")
    n = {p: 0 for p in nf.PRODUCTS}
    d = d0
    while d <= d1:
        for product in nf.PRODUCTS:
            f = raw / product / f"date={d}.json"
            ingest = datetime.now(nf.UTC)
            if f.exists() and d < today - timedelta(days=1):
                body = json.loads(f.read_text(encoding="utf-8"))
                ingest = datetime.fromtimestamp(f.stat().st_mtime, nf.UTC)
            else:
                try:
                    body = nf.fetch(nb, throttle, key, product, d)
                except nb.NoData:
                    continue
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_text(nf.dumps(body), encoding="utf-8")
            rows = nf.normalize(body, product, ingest, mode, f"nea-{product}-{d}-{ingest:%Y%m%dT%H%M%SZ}")
            for r in rows:
                if sender is not None:
                    sender.send("fcst.nea", f"{r['product']}|{r['issue_time']}", r)
            n[product] += len(rows)
        d += timedelta(days=1)
    bad = sender.flush(60) if sender is not None else 0
    print(f"{d0} → {d1}: {n} bản ghi{' → fcst.nea' if sender else ''}, lỗi giao nhận {bad}", flush=True)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
