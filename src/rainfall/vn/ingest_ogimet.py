"""Tải bản tin SYNOP trạm Việt Nam từ Ogimet → data/vn/raw/ogimet/<đầu mã>/<YYYY-MM>.txt.gz (bản gốc) → silver Parquet.

Mỗi lần gọi lấy một tháng của một đầu mã WMO (488, 489), giãn cách ≥ 25 giây theo giới hạn của Ogimet. Tháng đã xong thì
bỏ qua; tháng hiện tại luôn tải lại. File chỉ được ghi khi nội dung đúng dạng, bằng đổi tên file tạm.

  python -m rainfall.vn.ingest_ogimet --start 2026-01 [--end 2026-12] [--parse-only]
  python -m rainfall.vn.ingest_ogimet --kafka          # live (cron 3 giờ/lần): tháng này (+ tháng trước nếu mới
                                                        # sang tháng) → gửi bản tin --kafka-days ngày gần nhất vào obs.synop.vn
Gửi lại bản tin cũ là bình thường: rainfall.streaming.streaming_vn gộp theo (trạm, giờ), bản tải sau thắng.
"""
import argparse
import gzip
import os
import sys
import time
import urllib.request
from calendar import monthrange
from datetime import datetime, timedelta, timezone

import pyarrow as pa
import pyarrow.parquet as pq

from rainfall.vn.config import RAW, VN_DATA, WMO_PREFIXES, is_vn
from rainfall.vn.synop import FIELDS, parse_lines

URL = "https://www.ogimet.com/cgi-bin/getsynop?block={p}&begin={y}{m:02d}010000&end={y}{m:02d}{d:02d}2359"
GAP_S = 25
OUT = RAW / "ogimet"
SILVER = VN_DATA / "silver" / "synop.parquet"
SCHEMA = pa.schema([("wmo", pa.string()), ("time", pa.timestamp("us", tz="UTC")), ("rain_24h", pa.float64()),
                    ("trace", pa.bool_())] + [(f, pa.float64()) for f in FIELDS[4:]])


def months(a: str, b: str) -> list[tuple[int, int]]:
    y, m = map(int, a.split("-"))
    end, out = tuple(map(int, b.split("-"))), []
    while (y, m) <= end:
        out.append((y, m))
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def valid(body: str, prefix: str) -> bool:
    lines = body.strip().splitlines()
    return bool(lines) and all(ln.startswith(prefix) for ln in lines[:5]) and lines[-1].startswith(prefix)


def fetch(prefix: str, y: int, m: int, tries: int = 4) -> str:
    url = URL.format(p=prefix, y=y, m=m, d=monthrange(y, m)[1])
    for k in range(tries):
        try:
            body = urllib.request.urlopen(url, timeout=180).read().decode("latin-1")
            if valid(body, prefix):
                return body
            print(f"  {prefix} {y}-{m:02d}: trả lời lạ: {body[:120]!r}", flush=True)
        except OSError as e:
            print(f"  {prefix} {y}-{m:02d}: {e!r}", flush=True)
        time.sleep(60 * (k + 1))
    raise RuntimeError(f"không tải được {prefix} {y}-{m:02d}")


def download(start: str, end: str) -> int:
    bad = 0
    for y, m in reversed(months(start, end)):          # mới nhất trước
        for p in WMO_PREFIXES:
            f = OUT / p / f"{y}-{m:02d}.txt.gz"
            # tháng đã qua: chỉ bỏ qua khi file tải sau ngày cuối tháng hơn 1 ngày (đủ bản tin báo muộn)
            done = datetime(y, m, monthrange(y, m)[1], tzinfo=timezone.utc) + timedelta(days=2)
            if f.exists() and datetime.fromtimestamp(f.stat().st_mtime, timezone.utc) >= done:
                continue
            try:
                body = fetch(p, y, m)
            except RuntimeError as e:
                print(e, flush=True)
                bad += 1
                continue
            f.parent.mkdir(parents=True, exist_ok=True)
            tmp = f.with_suffix(".tmp")
            tmp.write_bytes(gzip.compress(body.encode("latin-1"), mtime=0))
            os.replace(tmp, f)
            print(f"{p} {y}-{m:02d}: {body.count(chr(10)):,} dòng", flush=True)
            time.sleep(GAP_S)
    return bad


def build_silver() -> int:
    rows: list[dict] = []
    for f in sorted(OUT.glob("*/*.txt.gz")):
        rows += [r for r in parse_lines(gzip.decompress(f.read_bytes()).decode("latin-1").splitlines()) if is_vn(r["wmo"])]
    rows.sort(key=lambda r: (r["wmo"], r["time"]))
    SILVER.parent.mkdir(parents=True, exist_ok=True)
    tmp = SILVER.with_suffix(".tmp")
    pq.write_table(pa.Table.from_pylist(rows, schema=SCHEMA), tmp)
    os.replace(tmp, SILVER)
    return len(rows)


def kafka_messages(rows: list[dict], since: datetime, ingest: datetime) -> list[tuple[str, dict]]:
    """Bản ghi silver từ `since` → (khóa = mã trạm, message). Hàm thuần."""
    out = []
    for r in rows:
        if r["time"] >= since:
            out.append((r["wmo"], {"schema_version": 1, "source": "ogimet", **r, "ingest_time": ingest}))
    return out


def send_kafka(days: int) -> int:
    from rainfall.common.kafka_common import KafkaSender
    now = datetime.now(timezone.utc)
    t = pq.read_table(SILVER).to_pylist()
    msgs = kafka_messages(t, now - timedelta(days=days), now)
    k = KafkaSender(client_id="vn-ogimet")
    for key, v in msgs:
        k.send("obs.synop.vn", key, v)
    bad = k.flush()
    print(f"kafka obs.synop.vn: {len(msgs):,} bản tin, {bad} lỗi", flush=True)
    return bad


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    now = datetime.now(timezone.utc)
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--start", default=f"{now - timedelta(days=2):%Y-%m}")
    ap.add_argument("--end", default=f"{now:%Y-%m}")
    ap.add_argument("--parse-only", action="store_true")
    ap.add_argument("--kafka", action="store_true", help="gửi bản tin gần nhất vào topic obs.synop.vn")
    ap.add_argument("--kafka-days", type=int, default=3)
    a = ap.parse_args()
    bad = 0 if a.parse_only else download(a.start, a.end)
    print(f"silver: {build_silver():,} dòng; {bad} tháng lỗi", flush=True)
    if a.kafka:
        bad += send_kafka(a.kafka_days)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
