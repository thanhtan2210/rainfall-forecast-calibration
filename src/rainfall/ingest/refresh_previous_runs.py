"""Làm mới Open-Meteo Previous Runs cho vài ngày gần nhất rồi replay vào fcst.nwp — để `parity` live không bị đứng.

Bản ghi Single Runs live vào silver với prev_runs_visible = false nên không bao giờ vào `parity` (docs/operations/changelog.md mục 15).
Chạy hằng ngày (cron 00:20 UTC, sau mốc phát hành 08:00 SGT = 00:00 UTC):
  1. backfill_openmeteo_previous_runs --refresh-from (hôm nay − back) --end (hôm nay + ahead): tải lại các tháng giao với
     khoảng đó (5 mô hình × ô lưới, ~25–50 request), ghi đè bronze/fcst_nwp. Bản ghi có issue_time sau lúc tải bị bỏ
     (lần chạy mô hình chưa có) nên không lộ thông tin tương lai.
  2. replay_to_kafka --source fcst cùng khoảng ngày → chu kỳ Spark kế tiếp đánh dấu prev_runs_visible, tính lại gold
     `parity` và áp mô hình cho các ngày phát hành bị chạm.

  python -m rainfall.ingest.refresh_previous_runs [--back 3] [--ahead 8] [--dry-run]
"""
import argparse
import subprocess
import sys
from datetime import datetime, timedelta

from rainfall.common.config import UTC


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--back", type=int, default=3, help="số ngày trước hôm nay (UTC) được tải lại")
    ap.add_argument("--ahead", type=int, default=8, help="số ngày sau hôm nay (giờ hiệu lực của hạn 7 + 1 ngày dự phòng)")
    ap.add_argument("--dry-run", action="store_true", help="replay chỉ đếm, không gửi")
    args = ap.parse_args()
    today = datetime.now(UTC).date()
    start, end = today - timedelta(days=args.back), today + timedelta(days=args.ahead)
    print(f"{datetime.now(UTC):%Y-%m-%dT%H:%MZ} làm mới Previous Runs {start} → {end}", flush=True)
    py = sys.executable
    steps = [
        [py, "-m", "rainfall.ingest.backfill_openmeteo_previous_runs", "--refresh-from", start.isoformat(), "--end", end.isoformat()],
        [py, "-m", "rainfall.ingest.replay_to_kafka", "--source", "fcst", "--start", start.isoformat(), "--end", end.isoformat()]
        + (["--dry-run"] if args.dry_run else []),
    ]
    for cmd in steps:
        r = subprocess.run(cmd)
        if r.returncode != 0:
            print(f"lỗi ({r.returncode}): {' '.join(cmd[2:4])}", file=sys.stderr, flush=True)
            sys.exit(r.returncode)
    print("xong", flush=True)


if __name__ == "__main__":
    main()
