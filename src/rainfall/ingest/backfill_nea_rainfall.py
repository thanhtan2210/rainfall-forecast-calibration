"""Backfill NEA rainfall (data.gov.sg) → bronze Parquet, chạy tiếp được sau khi bị dừng.

Theo docs/data_flows.md mục 1.8: (1) tải thô theo ngày vào data/raw/nea/rainfall/date=YYYY-MM-DD/
(cùng bố cục rainfall.ingest.check_nea_rainfall), (2) chuẩn hóa thành bản ghi `obs.rain` / `ref.stations`
(mục 1.3) và ghi bronze Parquet phân vùng theo ngày SGT:

  data/bronze/obs_rain/event_date_sgt=YYYY-MM-DD/part-0000.parquet
  data/bronze/ref_stations/seen_date_sgt=YYYY-MM-DD/part-0000.parquet
  data/bronze/_manifest/obs_rain_backfill.jsonl   (mỗi ngày một dòng, thêm vào cuối)
  data/bronze/_manifest/obs_rain_progress.json    (tiến độ, ghi đè mỗi ngày)

Ngày xong = có part-0000.parquet hoặc _EMPTY trong phân vùng bronze (ghi nguyên tử: ghi file tạm
rồi đổi tên), nên dừng/chạy lại không làm hỏng hay tải lại ngày đã xong. Ngày lỗi không có phân
vùng → lần chạy sau tự thử lại.

  - 404 + code 17 (REAL_TIME_API_DATA_NOT_FOUND): "không có dữ liệu" → ghi _EMPTY, không phải lỗi.
  - 429: chờ rồi thử lại (backoff lũy thừa); tốc độ gọi tự giảm khi gặp 429 và tăng lại dần.
  - 5xx/timeout: thử lại vài lần; hết lượt thì ghi ngày đó là lỗi và đi tiếp.

API key (tùy chọn, tăng hạn mức): biến môi trường DATA_GOV_SG_API_KEY, gửi qua header x-api-key.

Dùng (cần pyarrow: .venv/Scripts/python):
  python -m rainfall.ingest.backfill_nea_rainfall --start 2016-12-01            # đến hôm qua (SGT)
  Thứ tự: 2024-01-25 → hôm qua trước, rồi 2016-12-01 → 2024-01-24 (--priority-start); ngày đã có
  phân vùng bronze thì bỏ qua.
  python -m rainfall.ingest.backfill_nea_rainfall --start 2026-10-01 --end 2026-10-03 --sleep 1.8
"""
import argparse
import io
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

URL = "https://api-open.data.gov.sg/v2/real-time/api/rainfall"
SGT = timezone(timedelta(hours=8))
UTC = timezone.utc
from rainfall.common.paths import ROOT
MAX_PAGES = 200  # một ngày bình thường là 12 trang


class FetchError(Exception):
    pass


class NoData(Exception):
    """HTTP 404 code 17: ngày không có dữ liệu."""


class Throttle:
    """Điều tốc dùng chung cho mọi luồng: giữ khoảng cách tối thiểu `cur` giây giữa hai lần BẮT ĐẦU
    request (toàn cục), tăng khi gặp 429, giảm dần khi chạy êm."""

    def __init__(self, base: float, floor: float, ceil: float = 6.0):
        self.cur, self.floor, self.ceil, self.ok_streak = base, floor, ceil, 0
        self.lock, self.next_start = threading.Lock(), 0.0

    def hit_429(self) -> None:
        with self.lock:
            self.cur = min(self.ceil, self.cur * 1.25)
            self.ok_streak = 0

    def ok(self) -> None:
        with self.lock:
            self.ok_streak += 1
            if self.ok_streak >= 60 and self.cur > self.floor:
                self.cur = max(self.floor, self.cur * 0.95)
                self.ok_streak = 0

    def acquire(self) -> None:
        with self.lock:
            now = time.monotonic()
            start = max(now, self.next_start)
            self.next_start = start + self.cur
        time.sleep(max(0.0, start - now))


def http_get_json(params: dict, api_key: str | None, throttle: Throttle, url: str = URL) -> dict:
    headers = {"User-Agent": "rainfall-forecast-calibration/0.1", "Accept": "application/json"}
    if api_key:
        headers["x-api-key"] = api_key
    url = f"{url}?{urllib.parse.urlencode(params)}"
    last = ""
    for attempt in range(8):
        throttle.acquire()
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=60) as r:
                body = json.load(r)
            throttle.ok()
            return body
        except urllib.error.HTTPError as e:
            raw = e.read()
            if e.code == 404:
                try:
                    code = json.loads(raw).get("code")
                except ValueError:
                    code = None
                if code == 17:
                    raise NoData()
                raise FetchError(f"HTTP 404: {raw[:200]!r}")
            if e.code == 429:
                throttle.hit_429()
                wait = min(120, 8 * 2 ** min(attempt, 4))
                print(f"  429, chờ {wait}s (nghỉ giữa request nay {throttle.cur:.2f}s)", file=sys.stderr)
                time.sleep(wait)
                last = "HTTP 429"
                continue
            if e.code >= 500:
                last = f"HTTP {e.code}"
                time.sleep(5 * (attempt + 1))
                continue
            raise FetchError(f"HTTP {e.code}: {raw[:200]!r}")
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            last = f"{type(e).__name__}: {e}"
            time.sleep(5 * (attempt + 1))
    raise FetchError(f"hết lượt thử: {last}")


def fetch_day(raw_dir: Path, day: date, api_key: str | None, throttle: Throttle, url: str = URL) -> tuple[str, str]:
    """Tải thô một ngày. Trả (status, ingest_time ISO UTC). status ∈ {reused, fetched, empty}."""
    day_dir = raw_dir / f"date={day}"
    complete, empty = day_dir / "_complete", day_dir / "_empty"
    if complete.exists() and list(day_dir.glob("page-*.json")):
        return "reused", complete.read_text(encoding="utf-8").strip()
    if empty.exists():
        return "empty", empty.read_text(encoding="utf-8").strip()
    day_dir.mkdir(parents=True, exist_ok=True)
    for old in day_dir.glob("page-*.json"):
        old.unlink()
    (day_dir / "_error.json").unlink(missing_ok=True)
    token, page = None, 0
    try:
        while True:
            params = {"date": day.isoformat()}
            if token:
                params["paginationToken"] = token
            body = http_get_json(params, api_key, throttle, url)
            page += 1
            if body.get("code") not in (0, None):
                raise FetchError(f"API trả code={body.get('code')}: {body.get('errorMsg')}")
            (day_dir / f"page-{page:04d}.json").write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
            token = (body.get("data") or {}).get("paginationToken")
            if not token:
                break
            if page >= MAX_PAGES:
                raise FetchError(f"quá {MAX_PAGES} trang")
    except NoData:
        stamp = datetime.now(UTC).isoformat()
        empty.write_text(stamp, encoding="utf-8")
        return "empty", stamp
    except FetchError as e:
        (day_dir / "_error.json").write_text(json.dumps({"error": str(e), "pages_saved": page}), encoding="utf-8")
        raise
    stamp = datetime.now(UTC).isoformat()
    complete.write_text(stamp, encoding="utf-8")
    return "fetched", stamp


OBS_SCHEMA = pa.schema([
    ("schema_version", pa.int32()), ("source", pa.string()), ("station_id", pa.string()),
    ("event_time", pa.timestamp("us", tz="UTC")), ("interval_s", pa.int32()),
    ("value_mm", pa.float64()), ("reading_type", pa.string()),
    ("ingest_time", pa.timestamp("us", tz="UTC")), ("producer_mode", pa.string()), ("fetch_id", pa.string()),
])
STATION_SCHEMA = pa.schema([
    ("station_id", pa.string()), ("device_id", pa.string()), ("name", pa.string()),
    ("lat", pa.float64()), ("lon", pa.float64()),
    ("ingest_time", pa.timestamp("us", tz="UTC")), ("producer_mode", pa.string()),
])


def normalize_day(day_dir: Path, ingest_iso: str) -> tuple[pa.Table, pa.Table, dict]:
    """Raw → bản ghi chuẩn hóa mục 1.3. Hàm này giống hệt cho live/replay (producer_mode khác)."""
    ingest = datetime.fromisoformat(ingest_iso)
    rows: dict[tuple[str, datetime], tuple] = {}
    stations: dict[str, tuple] = {}
    dup = conflict = nulls = negatives = 0
    vmax = 0.0
    pages = sorted(day_dir.glob("page-*.json"))
    for pf in pages:
        body = json.loads(pf.read_text(encoding="utf-8"))
        data = body.get("data")
        if not isinstance(data, dict) or "readings" not in data:
            raise ValueError(f"{pf}: schema không như dự kiến, keys={list(body)}")
        rtype, unit = data.get("readingType"), data.get("readingUnit")
        if unit != "mm":
            raise ValueError(f"{pf}: readingUnit={unit!r}, mong đợi 'mm'")
        for s in data.get("stations", []):
            loc = s.get("location") or {}
            stations[s["id"]] = (s["id"], s.get("deviceId"), s.get("name"),
                                 loc.get("latitude"), loc.get("longitude"), ingest, "replay")
        fetch_id = f"date={day_dir.name.split('=', 1)[1]}/{pf.stem}"
        for r in data["readings"]:
            et = datetime.fromisoformat(r["timestamp"]).astimezone(UTC)
            for d in r["data"]:
                key = (d["stationId"], et)
                v = d.get("value")
                if v is None:
                    nulls += 1
                else:
                    v = float(v)
                    negatives += v < 0
                    vmax = max(vmax, v)
                if key in rows:
                    dup += 1
                    conflict += rows[key][5] != v
                    continue
                rows[key] = (1, "nea_rainfall", d["stationId"], et, 300, v, rtype, ingest, "replay", fetch_id)
    ordered = sorted(rows.values(), key=lambda t: (t[3], t[2]))
    cols = list(zip(*ordered)) if ordered else [[] for _ in OBS_SCHEMA]
    obs = pa.Table.from_arrays([pa.array(c, type=f.type) for c, f in zip(cols, OBS_SCHEMA)], schema=OBS_SCHEMA)
    srows = sorted(stations.values())
    scols = list(zip(*srows)) if srows else [[] for _ in STATION_SCHEMA]
    st = pa.Table.from_arrays([pa.array(c, type=f.type) for c, f in zip(scols, STATION_SCHEMA)], schema=STATION_SCHEMA)
    slots = len({k[1] for k in rows})
    wrong_day = sum(1 for k in rows if k[1].astimezone(SGT).date().isoformat() != day_dir.name.split("=", 1)[1])
    stats = {"rows": len(rows), "stations": len(stations), "slots": slots, "pages": len(pages),
             "dup": dup, "conflict": conflict, "null_values": nulls, "negative_values": negatives,
             "max_value": vmax, "rows_outside_day": wrong_day}
    return obs, st, stats


def write_parquet_atomic(table: pa.Table, path: Path) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    pq.write_table(table, tmp, compression="zstd")
    os.replace(tmp, path)
    return path.stat().st_size


def day_done(bronze: Path, day: date) -> bool:
    d = bronze / "obs_rain" / f"event_date_sgt={day}"
    return (d / "part-0000.parquet").exists() or (d / "_EMPTY").exists()


def main() -> None:
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--start", default="2016-12-01", help="YYYY-MM-DD (mặc định 2016-12-01)")
    ap.add_argument("--end", help="YYYY-MM-DD (mặc định: hôm qua, giờ SGT)")
    ap.add_argument("--raw-dir", default=str(ROOT / "data/raw/nea/rainfall"))
    ap.add_argument("--bronze-dir", default=str(ROOT / "data/bronze"))
    ap.add_argument("--sleep", type=float, help="khoảng cách tối thiểu giữa hai request (s); mặc định 1.8 không key, 0.6 có key")
    ap.add_argument("--workers", type=int, default=3,
                    help="số ngày tải song song (dùng chung một bộ điều tốc nên tổng tốc độ không đổi)")
    ap.add_argument("--priority-start", default="2024-01-25",
                    help="thứ tự tải: [priority-start → end] trước, rồi [start → priority-start − 1], mỗi đoạn "
                         "từ cũ đến mới (mặc định 2024-01-25 = mốc chung của Open-Meteo Previous Runs)")
    ap.add_argument("--dry-run", action="store_true", help="chỉ in thứ tự và số ngày cần làm, không gọi API")
    args = ap.parse_args()

    api_key = os.environ.get("DATA_GOV_SG_API_KEY") or None
    base = args.sleep if args.sleep is not None else (0.6 if api_key else 1.8)
    throttle = Throttle(base, floor=base)
    start = date.fromisoformat(args.start)
    end = date.fromisoformat(args.end) if args.end else datetime.now(SGT).date() - timedelta(days=1)
    days = [start + timedelta(days=i) for i in range((end - start).days + 1)]
    pstart = date.fromisoformat(args.priority_start)
    days = [d for d in days if d >= pstart] + [d for d in days if d < pstart]
    raw_dir, bronze = Path(args.raw_dir), Path(args.bronze_dir)
    manifest_dir = bronze / "_manifest"
    manifest_dir.mkdir(parents=True, exist_ok=True)
    todo = [d for d in days if not day_done(bronze, d)]
    if args.dry_run:
        first = [d for d in todo if d >= pstart]
        print(f"{len(todo)} ngày cần làm ({len(first)} từ {pstart}, {len(todo) - len(first)} trước đó); "
              f"thứ tự: {todo[0] if todo else '-'} … {first[-1] if first else '-'}, rồi "
              f"{next((d for d in todo if d < pstart), '-')} … {todo[-1] if todo else '-'}", file=sys.stderr)
        return
    print(f"{len(days)} ngày ({start} → {end}); đã xong {len(days) - len(todo)}; cần làm {len(todo)}; "
          f"API key: {'có' if api_key else 'không'}; khoảng cách giữa request {base}s; {args.workers} luồng", file=sys.stderr)

    def process(day: date) -> dict:
        t_day = time.time()
        entry = {"date": day.isoformat()}
        try:
            status, ingest = fetch_day(raw_dir, day, api_key, throttle)
            if status == "empty":
                p = bronze / "obs_rain" / f"event_date_sgt={day}"
                p.mkdir(parents=True, exist_ok=True)
                (p / "_EMPTY").write_text(json.dumps({"date": day.isoformat(), "http": 404, "code": 17,
                                                      "meaning": "không có dữ liệu"}), encoding="utf-8")
                entry |= {"status": "empty", "rows": 0}
            else:
                day_dir = raw_dir / f"date={day}"
                obs, st, stats = normalize_day(day_dir, ingest)
                size = write_parquet_atomic(st, bronze / "ref_stations" / f"seen_date_sgt={day}" / "part-0000.parquet")
                size += write_parquet_atomic(obs, bronze / "obs_rain" / f"event_date_sgt={day}" / "part-0000.parquet")
                raw_bytes = sum(f.stat().st_size for f in day_dir.glob("page-*.json"))
                entry |= {"status": "ok", "source": status, "raw_bytes": raw_bytes, "parquet_bytes": size} | stats
        except Exception as e:  # noqa: BLE001 — ghi lại và đi tiếp, lần chạy sau thử lại
            entry |= {"status": "error", "error": f"{type(e).__name__}: {e}"}
        entry["elapsed_s"] = round(time.time() - t_day, 1)
        entry["at"] = datetime.now(UTC).isoformat(timespec="seconds")
        return entry

    t0, errors, done_now, finished = time.time(), [], 0, 0
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = {pool.submit(process, d): d for d in todo}
        for fut in as_completed(futures):
            day, entry = futures[fut], fut.result()
            finished += 1
            if entry["status"] == "error":
                errors.append(day)
            else:
                done_now += 1
            with (manifest_dir / "obs_rain_backfill.jsonl").open("a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")
            eta_h = (time.time() - t0) / finished * (len(todo) - finished) / 3600
            progress = {"updated": entry["at"], "range": [start.isoformat(), end.isoformat()],
                        "total_days": len(days), "already_done_before_run": len(days) - len(todo),
                        "done_this_run": done_now, "errors_this_run": len(errors),
                        "remaining": len(todo) - finished, "last_date": day.isoformat(),
                        "last_status": entry["status"], "workers": args.workers,
                        "sleep_s": round(throttle.cur, 2), "eta_hours": round(eta_h, 1)}
            (manifest_dir / "obs_rain_progress.json").write_text(json.dumps(progress), encoding="utf-8")
            print(f"[{finished}/{len(todo)}] {day} {entry['status']} rows={entry.get('rows')} "
                  f"{entry['elapsed_s']}s ETA {eta_h:.1f}h" + (f" LỖI {entry['error']}" if entry["status"] == "error" else ""),
                  file=sys.stderr, flush=True)
    print(f"xong: {done_now} ngày ghi mới, {len(errors)} lỗi" + (f" ({errors[:5]}…)" if errors else ""), file=sys.stderr)
    sys.exit(1 if errors else 0)


if __name__ == "__main__":
    main()
