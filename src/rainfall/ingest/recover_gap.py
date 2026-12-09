"""Nạp bù sau sự cố (server treo / mất điện / tắt máy): lấy lại mưa NEA và Previous Runs của khoảng bị mất.

Khoảng mất tính từ chu kỳ `ok` cuối trong data/logs/cycle.jsonl (trừ 1 giờ dự phòng) đến hiện tại. Nếu khoảng ngắn hơn
--min-gap-min thì không làm gì (chạy được an toàn sau mỗi lần khởi động: cron @reboot).

  1. backfill_nea_rainfall cho các ngày SGT giao với khoảng mất, vào thư mục riêng data/recover/<mốc>/ (không đụng
     bronze lịch sử; ngày hôm nay mới có một phần nên không được đánh dấu "xong" trong bronze chính).
  2. replay_to_kafka --source obs từ thư mục đó vào obs.rain. Spark MERGE idempotent theo (station_id, event_time) nên bản
     ghi đã có từ live không bị đếm hai lần; alert ghi status 'late' và không đè obs_latest bằng số cũ.
  3. refresh_previous_runs --back (số ngày mất + 1): Open-Meteo Previous Runs của các lần phát hành bị lỡ → `parity`.
Chu kỳ cron 15 phút kế tiếp xử lý phần còn lại (silver/gold, áp mô hình, chấm điểm, đồng bộ Postgres).

Dự báo NEA (fcst.nea) của khoảng mất KHÔNG lấy lại được: API chỉ trả bản tin hiện tại.

  python -m rainfall.ingest.recover_gap [--since 2026-11-26T12:30Z] [--min-gap-min 45] [--dry-run]
"""
import argparse
import json
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

from rainfall.common.config import SGT, UTC
from rainfall.common.paths import ROOT


def last_ok_cycle(log: Path) -> datetime | None:
    if not log.exists():
        return None
    for line in reversed(log.read_text(encoding="utf-8").splitlines()):
        try:
            r = json.loads(line)
        except ValueError:
            continue
        if r.get("status") == "ok":
            return datetime.fromisoformat(r["started"])
    return None


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--since", help="đầu khoảng mất (ISO, có múi giờ); mặc định: chu kỳ ok cuối − 1 giờ")
    ap.add_argument("--min-gap-min", type=float, default=45, help="khoảng mất ngắn hơn thì bỏ qua (phút)")
    ap.add_argument("--data-dir", default=str(ROOT / "data"))
    ap.add_argument("--dry-run", action="store_true", help="chỉ in kế hoạch")
    args = ap.parse_args()

    now = datetime.now(UTC)
    data = Path(args.data_dir)
    if args.since:
        since = datetime.fromisoformat(args.since.replace("Z", "+00:00"))
        gap_min = (now - since).total_seconds() / 60
    else:
        last = last_ok_cycle(data / "logs/cycle.jsonl")
        if last is None:
            print("không thấy chu kỳ ok nào trong cycle.jsonl — cần --since", file=sys.stderr)
            sys.exit(2)
        # ngưỡng so với chu kỳ ok cuối (reboot theo lịch chỉ mất ~1 chu kỳ → bỏ qua); 1 giờ dự phòng chỉ để chọn ngày nạp bù
        gap_min = (now - last).total_seconds() / 60
        since = last - timedelta(hours=1)
    print(f"{now:%Y-%m-%dT%H:%MZ} chu kỳ ok cuối cách {gap_min:.0f} phút; nạp bù từ {since.astimezone(UTC):%Y-%m-%dT%H:%MZ}", flush=True)
    if gap_min < args.min_gap_min:
        print("ngắn hơn ngưỡng → không cần nạp bù", flush=True)
        return

    d0, d1 = since.astimezone(SGT).date(), now.astimezone(SGT).date()
    work = data / "recover" / now.strftime("%Y%m%dT%H%MZ")
    back = (now.date() - since.astimezone(UTC).date()).days + 1
    py = sys.executable
    steps = [
        [py, "-m", "rainfall.ingest.backfill_nea_rainfall", "--start", d0.isoformat(), "--end", d1.isoformat(),
         "--priority-start", d0.isoformat(), "--raw-dir", str(work / "raw"), "--bronze-dir", str(work / "bronze")],
        # mốc 24:00 của ngày D nằm ở phân vùng D+1 → --end d1 là đủ (d1 = hôm nay)
        [py, "-m", "rainfall.ingest.replay_to_kafka", "--source", "obs", "--start", d0.isoformat(), "--end", d1.isoformat(),
         "--data-dir", str(work)],
        [py, "-m", "rainfall.ingest.refresh_previous_runs", "--back", str(back)],
    ]
    for cmd in steps:
        print(">>", " ".join(cmd[2:]), flush=True)
        if args.dry_run:
            continue
        r = subprocess.run(cmd)
        if r.returncode != 0:
            print(f"lỗi ({r.returncode}) ở {cmd[2]}", file=sys.stderr, flush=True)
            sys.exit(r.returncode)
    print("xong; chu kỳ 15 phút kế tiếp sẽ xử lý dữ liệu nạp bù", flush=True)


if __name__ == "__main__":
    main()
