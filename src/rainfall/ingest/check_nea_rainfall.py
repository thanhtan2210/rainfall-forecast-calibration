"""Kiểm tra tính khả thi nguồn NEA rainfall (data.gov.sg, 5 phút/trạm).

Tải dữ liệu thô theo ngày vào data/raw/nea/rainfall/, rồi đo: số trạm, độ đầy đủ
(288 bản ghi 5 phút/ngày/trạm), giá trị bất thường, độ trễ của bản ghi mới nhất.
Chạy lại an toàn: ngày đã tải xong (có file _complete) sẽ được bỏ qua.

Ví dụ:
  python -m rainfall.ingest.check_nea_rainfall --start 2026-10-10 --end 2026-10-23
  python -m rainfall.ingest.check_nea_rainfall --sample-monthly 2016-12 2026-10
  python -m rainfall.ingest.check_nea_rainfall --analyze-only

API key (tùy chọn, tăng hạn mức): biến môi trường DATA_GOV_SG_API_KEY.
"""

from __future__ import annotations

import argparse
import io
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from rainfall.common.paths import ROOT

RAINFALL_URL = "https://api-open.data.gov.sg/v2/real-time/api/rainfall"
COLLECTION_METADATA_URL = "https://api-production.data.gov.sg/v2/public/api/collections/1459/metadata"
from rainfall.common.config import SGT

SLOTS_PER_DAY = 24 * 12  # 5 phút
MAX_PLAUSIBLE_5MIN_MM = 50.0  # ngưỡng đánh dấu nghi vấn, không phải ngưỡng loại bỏ

DEFAULT_DATA_DIR = ROOT / "data"


class FetchError(RuntimeError):
    pass


def http_get_json(url: str, params: dict | None, api_key: str | None, retries: int = 4) -> dict:
    if params:
        url = f"{url}?{urllib.parse.urlencode(params)}"
    headers = {"User-Agent": "rainfall-forecast-calibration/0.1", "Accept": "application/json"}
    if api_key:
        headers["x-api-key"] = api_key
    delay = 2.0
    for attempt in range(retries + 1):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=60) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", "replace")[:500]
            if e.code in (429, 500, 502, 503, 504) and attempt < retries:
                time.sleep(delay)
                delay *= 2
                continue
            raise FetchError(f"HTTP {e.code} cho {url}: {body}") from e
        except urllib.error.URLError as e:
            if attempt < retries:
                time.sleep(delay)
                delay *= 2
                continue
            raise FetchError(f"Lỗi mạng cho {url}: {e.reason}") from e
    raise AssertionError("unreachable")


def fetch_collection_metadata(raw_dir: Path, api_key: str | None) -> None:
    out = raw_dir / f"collection_1459_metadata_{date.today().isoformat()}.json"
    if out.exists():
        return
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(http_get_json(COLLECTION_METADATA_URL, None, api_key), ensure_ascii=False, indent=1), encoding="utf-8")


def fetch_day(raw_dir: Path, day: date, api_key: str | None, sleep_s: float) -> str:
    """Tải mọi trang của một ngày. Trả về trạng thái: skipped | complete | partial | error."""
    day_dir = raw_dir / "rainfall" / f"date={day.isoformat()}"
    if (day_dir / "_complete").exists():
        return "skipped"
    day_dir.mkdir(parents=True, exist_ok=True)
    for stale in day_dir.glob("page-*.json"):
        stale.unlink()

    token, page = None, 0
    try:
        while True:
            params = {"date": day.isoformat()}
            if token:
                params["paginationToken"] = token
            body = http_get_json(RAINFALL_URL, params, api_key)
            page += 1
            (day_dir / f"page-{page:04d}.json").write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
            if body.get("code") not in (0, None):
                raise FetchError(f"API trả code={body.get('code')}: {body.get('errorMsg')}")
            token = (body.get("data") or {}).get("paginationToken")
            if not token:
                break
            time.sleep(sleep_s)
    except FetchError as e:
        (day_dir / "_error.json").write_text(json.dumps({"error": str(e), "pages_saved": page}, ensure_ascii=False), encoding="utf-8")
        return "error"

    (day_dir / "_error.json").unlink(missing_ok=True)
    # Ngày hôm nay (SGT) còn đang tích lũy nên không đánh dấu hoàn tất.
    if day < datetime.now(SGT).date():
        (day_dir / "_complete").write_text(datetime.now(timezone.utc).isoformat(), encoding="utf-8")
        return "complete"
    return "partial"


def parse_day(day_dir: Path) -> tuple[dict, dict]:
    """Trả về (stations, readings) với readings[(station_id, timestamp)] = value."""
    stations: dict[str, dict] = {}
    readings: dict[tuple[str, str], float | None] = {}
    for page_file in sorted(day_dir.glob("page-*.json")):
        body = json.loads(page_file.read_text(encoding="utf-8"))
        data = body.get("data")
        if not isinstance(data, dict) or "readings" not in data:
            raise ValueError(f"{page_file}: schema không như dự kiến, keys={list(body)}")
        for st in data.get("stations", []):
            stations[st["id"]] = st
        for rd in data["readings"]:
            ts = rd["timestamp"]
            for item in rd.get("data", []):
                readings[(item["stationId"], ts)] = item.get("value")
    return stations, readings


def analyze(raw_dir: Path) -> dict:
    day_dirs = sorted((raw_dir / "rainfall").glob("date=*"))
    if not day_dirs:
        raise SystemExit(f"Chưa có dữ liệu thô trong {raw_dir / 'rainfall'}.")

    per_day = []
    station_meta: dict[str, dict] = {}
    station_days: dict[str, list[float]] = defaultdict(list)  # độ đầy đủ theo ngày của từng trạm
    latest_ts: datetime | None = None

    for day_dir in day_dirs:
        day = day_dir.name.split("=", 1)[1]
        if (day_dir / "_error.json").exists():
            per_day.append({"date": day, "status": "error",
                            "error": json.loads((day_dir / "_error.json").read_text(encoding="utf-8"))["error"]})
            continue
        stations, readings = parse_day(day_dir)
        station_meta.update(stations)

        counts: dict[str, int] = defaultdict(int)
        timestamps, nulls, negatives, suspicious = set(), 0, 0, []
        totals: dict[str, float] = defaultdict(float)
        for (sid, ts), value in readings.items():
            timestamps.add(ts)
            t = datetime.fromisoformat(ts)
            latest_ts = t if latest_ts is None or t > latest_ts else latest_ts
            if value is None:
                nulls += 1
                continue
            counts[sid] += 1
            totals[sid] += value
            if value < 0:
                negatives += 1
            elif value > MAX_PLAUSIBLE_5MIN_MM:
                suspicious.append({"station": sid, "timestamp": ts, "value": value})

        for sid in stations:
            station_days[sid].append(counts.get(sid, 0) / SLOTS_PER_DAY)
        completeness = [counts.get(sid, 0) / SLOTS_PER_DAY for sid in stations]
        per_day.append({
            "date": day,
            "status": "complete" if (day_dir / "_complete").exists() else "partial",
            "stations_in_metadata": len(stations),
            "stations_with_readings": len(counts),
            "distinct_timestamps": len(timestamps),
            "readings": len(readings),
            "null_values": nulls,
            "negative_values": negatives,
            "suspicious_values": suspicious,
            "median_station_completeness": sorted(completeness)[len(completeness) // 2] if completeness else None,
            "max_station_daily_total_mm": round(max(totals.values()), 1) if totals else None,
        })

    stations_summary = {
        sid: {
            "name": meta.get("name"),
            "lat": (meta.get("location") or {}).get("latitude"),
            "lon": (meta.get("location") or {}).get("longitude"),
            "days_seen": len(station_days[sid]),
            "mean_completeness": round(sum(station_days[sid]) / len(station_days[sid]), 3),
        }
        for sid, meta in sorted(station_meta.items())
    }
    now = datetime.now(timezone.utc)
    return {
        "generated_at": now.isoformat(),
        "source": RAINFALL_URL,
        "days": per_day,
        "stations": stations_summary,
        "latest_reading": latest_ts.isoformat() if latest_ts else None,
        "latest_reading_age_minutes": round((now - latest_ts).total_seconds() / 60, 1) if latest_ts else None,
    }


def print_report(report: dict) -> None:
    print(f"Nguồn: {report['source']}")
    if report["latest_reading"]:
        print(f"Bản ghi mới nhất: {report['latest_reading']} (cách đây {report['latest_reading_age_minutes']} phút)\n")
    else:
        print("Bản ghi mới nhất: không có\n")
    print("| Ngày | Trạng thái | Trạm (meta/có số liệu) | Mốc thời gian | Đầy đủ (trung vị) | null | âm | nghi vấn | Max tổng ngày (mm) |")
    print("|---|---|---|---|---|---|---|---|---|")
    for d in report["days"]:
        if d["status"] == "error":
            print(f"| {d['date']} | lỗi: {d['error'][:60]} | | | | | | | |")
            continue
        print(f"| {d['date']} | {d['status']} | {d['stations_in_metadata']}/{d['stations_with_readings']} | "
              f"{d['distinct_timestamps']}/{SLOTS_PER_DAY} | {d['median_station_completeness']:.3f} | "
              f"{d['null_values']} | {d['negative_values']} | {len(d['suspicious_values'])} | "
              f"{d['max_station_daily_total_mm']} |")
    low = {sid: s for sid, s in report["stations"].items() if s["mean_completeness"] < 0.9}
    print(f"\nTổng số trạm từng xuất hiện: {len(report['stations'])}; "
          f"trạm có độ đầy đủ trung bình < 90%: {len(low)}")
    for sid, s in low.items():
        print(f"  {sid} {s['name']}: {s['mean_completeness']:.3f} trên {s['days_seen']} ngày")


def build_dates(args: argparse.Namespace) -> list[date]:
    if args.sample_monthly:
        first = datetime.strptime(args.sample_monthly[0], "%Y-%m").date().replace(day=15)
        last = datetime.strptime(args.sample_monthly[1], "%Y-%m").date().replace(day=15)
        dates, d = [], first
        while d <= last:
            dates.append(d)
            d = (d.replace(day=1) + timedelta(days=32)).replace(day=15)
        return dates
    today = datetime.now(SGT).date()
    start = date.fromisoformat(args.start) if args.start else today - timedelta(days=13)
    end = date.fromisoformat(args.end) if args.end else today
    return [start + timedelta(days=i) for i in range((end - start).days + 1)]


def main() -> None:
    # Console Windows mặc định cp1252, không in được tiếng Việt.
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--start", help="YYYY-MM-DD (mặc định: 13 ngày trước)")
    parser.add_argument("--end", help="YYYY-MM-DD (mặc định: hôm nay, giờ SGT)")
    parser.add_argument("--sample-monthly", nargs=2, metavar=("YYYY-MM", "YYYY-MM"),
                        help="lấy ngày 15 của mỗi tháng trong khoảng, để xem lịch sử có từ khi nào")
    parser.add_argument("--analyze-only", action="store_true", help="không tải, chỉ phân tích dữ liệu đã có")
    parser.add_argument("--sleep", type=float, default=1.0, help="giây nghỉ giữa các request")
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA_DIR, help="thư mục gốc dữ liệu (mặc định: data/)")
    args = parser.parse_args()
    raw_dir = args.data_dir / "raw" / "nea"
    report_dir = args.data_dir / "interim" / "nea_rainfall_check"

    api_key = os.environ.get("DATA_GOV_SG_API_KEY")
    if not args.analyze_only:
        try:
            fetch_collection_metadata(raw_dir, api_key)
        except FetchError as e:
            print(f"Cảnh báo: không lấy được metadata collection: {e}", file=sys.stderr)
        for day in build_dates(args):
            status = fetch_day(raw_dir, day, api_key, args.sleep)
            print(f"{day}: {status}", file=sys.stderr)
            if status == "error":
                print(f"  {json.loads((raw_dir / 'rainfall' / f'date={day}' / '_error.json').read_text(encoding='utf-8'))['error']}",
                      file=sys.stderr)
            time.sleep(args.sleep)

    report = analyze(raw_dir)
    report_dir.mkdir(parents=True, exist_ok=True)
    (report_dir / "summary.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print_report(report)
    if any(d["status"] == "error" for d in report["days"]):
        sys.exit(1)


if __name__ == "__main__":
    main()
