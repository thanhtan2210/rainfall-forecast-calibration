r"""Tải dự báo quá khứ (Open-Meteo Previous Runs) theo giờ cho trạm Việt Nam → data/vn/raw/previous_runs/<nhóm>/…json.gz.

Mỗi file là một (trạm, khoảng thời gian) với mọi mô hình của nhóm; đã có thì bỏ qua, ghi bằng đổi tên file tạm.
`previous_dayN` tại giờ t = dự báo từ lần chạy mô hình trước t ít nhất N ngày; cách ghép theo giờ phát hành ở build_training_set.

  python -m rainfall.vn.ingest_forecast [--group precipitation] [--days 1 2 3 4] [--start 2024-02-05] [--end 2026-12-16]
  python -m rainfall.vn.ingest_forecast --group radiation_humidity --vars shortwave_radiation relative_humidity_2m \
      dew_point_2m --models gfs_seamless icon_seamless ecmwf_ifs025 gem_global
"""
import argparse
import gzip
import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import date, timedelta

from rainfall.common.config import MODELS
from rainfall.vn.config import RAW, stations

API = "https://previous-runs-api.open-meteo.com/v1/forecast"
OUT = RAW / "previous_runs"


def halves(a: date, b: date) -> list[tuple[date, date]]:
    """Chia theo nửa năm: mốc cố định nên kéo dài --end không phải tải lại file cũ."""
    out = []
    while a <= b:
        e = date(a.year, 6, 30) if a.month <= 6 else date(a.year, 12, 31)
        out.append((a, min(e, b)))
        a = e + timedelta(days=1)
    return out


def quota_wait(msg: str) -> float:
    """Số giây chờ khi bị 429: hết hạn mức giờ → đầu giờ sau (+1 phút), hết hạn mức ngày → 1 giờ, hết hạn mức phút → 70 s."""
    if "Hourly" in msg:
        return 3660 - time.time() % 3600
    return 3600 if "Daily" in msg else 70


def get(url: str, tries: int = 8) -> dict:
    k = 0
    while k < tries:
        try:
            return json.loads(urllib.request.urlopen(url, timeout=240).read())
        except urllib.error.HTTPError as e:
            msg = e.read()[:200].decode("utf-8", "replace")
            print(f"  HTTP {e.code} {msg!r}", flush=True)
            if e.code == 400:
                raise
            if e.code == 429:                      # hết hạn mức: chờ rồi gọi lại, không tính vào số lượt thử
                time.sleep(quota_wait(msg))
                continue
            time.sleep(90)
        except (OSError, ValueError) as e:
            print(f"  {e!r}", flush=True)
            time.sleep(20 * (k + 1))
        k += 1
    raise RuntimeError("hết lượt thử")


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--group", default="precipitation", help="tên thư mục")
    ap.add_argument("--vars", nargs="+", help="biến theo giờ (mặc định = tên nhóm)")
    ap.add_argument("--days", type=int, nargs="+", default=[1, 2, 3, 4])
    ap.add_argument("--models", nargs="+", default=MODELS)
    ap.add_argument("--start", type=date.fromisoformat, default=date(2024, 2, 5))
    ap.add_argument("--end", type=date.fromisoformat, default=date.today() - timedelta(days=5))
    ap.add_argument("--sleep", type=float, default=3)
    a = ap.parse_args()
    hourly = ",".join(f"{v}_previous_day{n}" for v in a.vars or [a.group] for n in a.days)
    bad = 0
    for s0, e0 in reversed(halves(a.start, a.end)):
        for s in stations():
            f = OUT / a.group / f"{s['wmo']}_{s0}_{e0}.json.gz"
            if f.exists():
                continue
            t = time.time()
            try:
                d = get(f"{API}?latitude={s['lat']}&longitude={s['lon']}&hourly={hourly}&models={','.join(a.models)}"
                        f"&start_date={s0}&end_date={e0}&timezone=GMT")
            except (RuntimeError, urllib.error.HTTPError) as e:
                print(f"LỖI {f.name}: {e}", flush=True)
                bad += 1
                continue
            f.parent.mkdir(parents=True, exist_ok=True)
            tmp = f.with_suffix(".tmp")
            tmp.write_bytes(gzip.compress(json.dumps(d, separators=(",", ":")).encode(), mtime=0))
            os.replace(tmp, f)
            print(f"{f.name} {time.time() - t:.0f}s", flush=True)
            time.sleep(a.sleep)
    print(f"XONG, {bad} lỗi", flush=True)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
