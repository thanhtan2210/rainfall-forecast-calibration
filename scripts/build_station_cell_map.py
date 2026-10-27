"""gold.station_cell_map: trạm NEA ↔ ô lưới của từng mô hình Open-Meteo (docs/data_flows.md mục 6.1).

Tọa độ trạm lấy từ bronze/ref_stations (bản ghi mới nhất của mỗi trạm). Với mỗi mô hình, một request
Previous Runs đa vị trí (cùng API và cùng cách chọn ô `land` như backfill_openmeteo_previous_runs.py)
trả ô lưới của từng trạm; cell_id có cùng định dạng với bronze/fcst_nwp (`model|lat(4)|lon(4)`).

  has_forecast_data = ô có dữ liệu trong bronze/fcst_nwp. Backfill hiện chỉ tải 24 ô phủ các trạm đang
  hoạt động năm 2026; trạm đã đóng có thể rơi vào ô khác → has_forecast_data = false và không vào
  bộ huấn luyện (cần tải thêm ô nếu muốn dùng).

  .venv/Scripts/python scripts/build_station_cell_map.py
"""
import argparse
import io
import json
import math
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq

ROOT = Path(__file__).resolve().parents[1]
URL = "https://previous-runs-api.open-meteo.com/v1/forecast"
MODELS = ["ecmwf_ifs025", "gfs_seamless", "gem_global", "jma_seamless", "ecmwf_aifs025_single"]
CHUNK = 50


def haversine_km(lat1, lon1, lat2, lon2) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 6371.0088 * 2 * math.asin(math.sqrt(a))


def api(params: dict) -> list[dict]:
    url = f"{URL}?{urllib.parse.urlencode(params)}"
    for attempt in range(6):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "rainfall-forecast-calibration/0.1"}),
                                        timeout=120) as r:
                body = json.load(r)
            return body if isinstance(body, list) else [body]
        except urllib.error.HTTPError as e:
            if e.code == 429:
                time.sleep(65)
                continue
            raise RuntimeError(f"HTTP {e.code}: {e.read()[:200]!r}")
        except (urllib.error.URLError, TimeoutError, ValueError):
            time.sleep(10 * (attempt + 1))
    raise RuntimeError("hết lượt thử")


def main() -> None:
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-dir", default=str(ROOT / "data"))
    ap.add_argument("--probe-date", default="2026-10-20", help="ngày bất kỳ có dữ liệu, chỉ để API trả ô")
    args = ap.parse_args()
    data = Path(args.data_dir)
    con = duckdb.connect()
    con.execute("SET TimeZone='UTC'")
    stations = con.execute(f"""
        SELECT station_id, name, lat, lon FROM (
          SELECT *, row_number() OVER (PARTITION BY station_id ORDER BY seen_date_sgt DESC) rn
          FROM read_parquet('{(data / 'bronze/ref_stations').as_posix()}/seen_date_sgt=*/part-0000.parquet', hive_partitioning=true)
        ) WHERE rn = 1 ORDER BY station_id
    """).fetchall()
    have_cells = {(m, c) for m, c in con.execute(
        f"SELECT DISTINCT model, cell_id FROM read_parquet('{(data / 'silver/fcst_nwp_hourly').as_posix()}/model=*/event_month=*/part-*.parquet', hive_partitioning=true)"
    ).fetchall()}
    print(f"{len(stations)} trạm; {len(have_cells)} (mô hình, ô) có dữ liệu dự báo", flush=True)

    rows = []
    for m in MODELS:
        for i in range(0, len(stations), CHUNK):
            part = stations[i:i + CHUNK]
            res = api({"latitude": ",".join(str(s[2]) for s in part), "longitude": ",".join(str(s[3]) for s in part),
                       "hourly": "precipitation", "models": m, "timezone": "GMT",
                       "start_date": args.probe_date, "end_date": args.probe_date})
            if len(res) != len(part):
                raise RuntimeError(f"{m}: API trả {len(res)} vị trí, mong đợi {len(part)}")
            for (sid, name, lat, lon), r in zip(part, res):
                cl, cn = r["latitude"], r["longitude"]
                cell_id = f"{m}|{cl:.4f}|{cn:.4f}"
                rows.append((sid, name, lat, lon, m, cell_id, cl, cn, round(haversine_km(lat, lon, cl, cn), 2),
                             (m, cell_id) in have_cells))
            time.sleep(1)
        print(f"{m}: xong", flush=True)

    cols = ["station_id", "station_name", "station_lat", "station_lon", "model", "cell_id", "cell_lat", "cell_lon",
            "dist_km", "has_forecast_data"]
    types = [pa.string(), pa.string(), pa.float64(), pa.float64(), pa.string(), pa.string(), pa.float64(), pa.float64(),
             pa.float64(), pa.bool_()]
    table = pa.Table.from_arrays([pa.array(c, type=t) for c, t in zip(zip(*rows), types)], names=cols)
    out = data / "gold/station_cell_map"
    out.mkdir(parents=True, exist_ok=True)
    pq.write_table(table, out / "part-0000.parquet", compression="zstd")
    miss = {}
    for r in rows:
        if not r[-1]:
            miss.setdefault(r[4], set()).add(r[0])
    print(f"gold.station_cell_map: {len(rows)} dòng ({len(stations)} trạm × {len(MODELS)} mô hình)")
    for m in MODELS:
        print(f"  {m}: {len(miss.get(m, ()))} trạm rơi vào ô chưa tải"
              + (f" ({', '.join(sorted(miss[m])[:8])}…)" if miss.get(m) else ""))


if __name__ == "__main__":
    main()
