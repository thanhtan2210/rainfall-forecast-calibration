"""Tải thử biến NWP mới (giai đoạn D) từ Open-Meteo Previous Runs: mỗi mô hình MỘT ô (ô có nhiều trạm nhất), 2024-01-25 → --end.

Biến: độ ẩm, điểm sương, mây, áp suất bề mặt (5 mô hình), CAPE (chỉ GFS và GEM có). previous_day1..7 (hạn 1–5 không dùng
day0). Cùng quy tắc B và độ trễ 12 h với backfill chính; ghi vào data/interim/pilot_nwp, KHÔNG đụng bronze/silver/gold.
Cùng hạn mức API (theo IP) với cron thu thập lúc phút 07 nên nghỉ --sleep giữa các lần gọi.

  python -m rainfall.ingest.pilot_openmeteo_extra [--end 2026-10-31] [--sleep 6]
"""
import argparse
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from rainfall.common.config import MODELS, UTC
from rainfall.common.paths import ROOT
from rainfall.ingest.backfill_openmeteo_previous_runs import (
    FIRST_MONTH,
    LAG_H,
    START,
    api_call,
    build_cells,
    init_time_rule_b,
    month_ranges,
)

VARS = ["relative_humidity_2m", "dew_point_2m", "cloud_cover", "surface_pressure"]
CAPE_MODELS = {"gfs_seamless", "gem_global"}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--end", default="2026-10-31")
    ap.add_argument("--sleep", type=float, default=6)
    ap.add_argument("--out", default=str(ROOT / "data/interim/pilot_nwp"))
    args = ap.parse_args()
    cells = build_cells(ROOT / "docs/samples/openmeteo_station_cells_2026-10-25.json",
                        ROOT / "data/raw/nea/rainfall/date=2026-10-24/page-0001.json")
    err = 0
    for m in MODELS:
        cell = max(cells[m], key=lambda c: c["n_stations"])
        names = VARS + (["cape"] if m in CAPE_MODELS else [])
        for ym, s, e in month_ranges(max(START, FIRST_MONTH.get(m, START)), date.fromisoformat(args.end), None):
            path = Path(args.out) / f"model={m}" / f"{ym}.parquet"
            if path.exists():
                continue
            try:
                body = api_call({"latitude": cell["req_lat"], "longitude": cell["req_lon"], "models": m, "timezone": "GMT",
                                 "hourly": ",".join(f"{v}_previous_day{n}" for v in names for n in range(1, 8)),
                                 "start_date": s.isoformat(), "end_date": e.isoformat()})
                if abs(body["latitude"] - cell["lat"]) > 1e-4 or abs(body["longitude"] - cell["lon"]) > 1e-4:
                    raise RuntimeError("API trả sai ô")
                h, now = body["hourly"], datetime.now(UTC)
                rows = []
                for i, t in enumerate(h["time"]):
                    vt = datetime.fromisoformat(t).replace(tzinfo=UTC)
                    for n in range(1, 8):
                        init = init_time_rule_b(vt, n, m)
                        if init + timedelta(hours=LAG_H) > now:
                            continue
                        for v in names:
                            x = (h.get(f"{v}_previous_day{n}") or [None] * len(h["time"]))[i]
                            if x is not None:
                                rows.append({"model": m, "variable": v, "event_time": vt, "init_time": init,
                                             "issue_time": init + timedelta(hours=LAG_H), "previous_day": n, "value": float(x)})
                if not rows:
                    raise RuntimeError("không có giá trị nào")
                path.parent.mkdir(parents=True, exist_ok=True)
                tmp = path.with_suffix(".tmp")
                pq.write_table(pa.Table.from_pylist(rows), tmp, compression="zstd")
                tmp.replace(path)
                print(f"{m} {ym} {len(rows)}", flush=True)
            except Exception as ex:  # noqa: BLE001 — ghi lại, đi tiếp; chạy lại sẽ thử lại chunk thiếu
                err += 1
                print(f"{m} {ym} LỖI {ex}", flush=True)
            time.sleep(args.sleep)
    print(f"xong, {err} lỗi")
    sys.exit(1 if err else 0)


if __name__ == "__main__":
    main()
