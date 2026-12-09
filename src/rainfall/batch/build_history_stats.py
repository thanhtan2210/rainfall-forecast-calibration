"""Thống kê lịch sử mưa cho trang "Lịch sử & thống kê" của web → data/gold/history_station_month, history_island_day.

Nguồn: nhãn ngày của gold.obs_rain_daily, gồm bản batch (data/gold/obs_rain_daily, từ 2016-12) HỢP với bản streaming
(data/delta/gold/obs_rain_daily, từ 2026-08). Khi trùng (trạm, ngày) thì lấy bản streaming (mới hơn). Chỉ dùng ngày
is_final AND is_label_valid.

  history_station_month  (station_id, year, month): n_days có nhãn, rain_mm tổng, wet_days (≥ 1 mm), days_ge_10, days_ge_25,
                         max_day_mm, max_day (ngày đầu tiên đạt max)
  history_island_day     (day_sgt): n_stations, mean_mm, median_mm, wet_frac (tỷ lệ trạm ≥ 1 mm), max_mm, max_station

Climatology tháng (trung bình nhiều năm) tính trong view web.* từ history_station_month. Chạy hằng ngày sau khi chốt nhãn
D+1 (cron 06:30 SGT, ops/remote.sh install-schedule); rainfall.serving.sync_postgres chép sang Postgres khi file đổi.

  python -m rainfall.batch.build_history_stats
"""
import argparse
import sys
from pathlib import Path

import duckdb
from deltalake import DeltaTable

from rainfall.common.paths import ROOT
from rainfall.common.script_utils import fresh_dir, swap_dir

SQL_LABELS = """
    WITH b AS (SELECT station_id, day_sgt, rain_mm FROM read_parquet('{batch}/month=*/*.parquet', hive_partitioning=true)
               WHERE is_final AND is_label_valid AND rain_mm IS NOT NULL),
         s AS (SELECT station_id, day_sgt, rain_mm FROM live WHERE is_final AND is_label_valid AND rain_mm IS NOT NULL)
    SELECT * FROM s
    UNION ALL
    SELECT * FROM b WHERE NOT EXISTS (SELECT 1 FROM live l WHERE l.station_id = b.station_id AND l.day_sgt = b.day_sgt)
"""

SQL_STATION_MONTH = """
    SELECT station_id, year(day_sgt)::INTEGER AS year, month(day_sgt)::INTEGER AS month, count(*)::INTEGER AS n_days,
           round(sum(rain_mm), 3) AS rain_mm, count_if(rain_mm >= 1)::INTEGER AS wet_days,
           count_if(rain_mm >= 10)::INTEGER AS days_ge_10, count_if(rain_mm >= 25)::INTEGER AS days_ge_25,
           max(rain_mm) AS max_day_mm, arg_max(day_sgt, (rain_mm, -epoch(day_sgt))) AS max_day
    FROM labels GROUP BY ALL ORDER BY station_id, year, month
"""

SQL_ISLAND_DAY = """
    SELECT day_sgt, count(*)::INTEGER AS n_stations, round(avg(rain_mm), 3) AS mean_mm, round(median(rain_mm), 3) AS median_mm,
           count_if(rain_mm >= 1) / count(*) AS wet_frac, max(rain_mm) AS max_mm, arg_max(station_id, rain_mm) AS max_station
    FROM labels GROUP BY day_sgt ORDER BY day_sgt
"""


def build(data: Path) -> dict:
    con = duckdb.connect()
    con.execute("SET TimeZone='UTC'")
    live_path = data / "delta/gold/obs_rain_daily"
    if DeltaTable.is_deltatable(str(live_path)):
        con.register("live", DeltaTable(str(live_path)).to_pyarrow_table(
            columns=["station_id", "day_sgt", "rain_mm", "is_final", "is_label_valid"]))
    else:
        con.execute("CREATE TABLE live (station_id VARCHAR, day_sgt DATE, rain_mm DOUBLE, is_final BOOLEAN, is_label_valid BOOLEAN)")
    con.execute("CREATE TABLE labels AS " + SQL_LABELS.format(batch=(data / "gold/obs_rain_daily").as_posix()))
    out = {}
    for name, sql in (("history_station_month", SQL_STATION_MONTH), ("history_island_day", SQL_ISLAND_DAY)):
        dst = data / "gold" / name
        tmp = fresh_dir(dst)
        tmp.mkdir(parents=True)
        con.execute(f"COPY ({sql}) TO '{(tmp / 'part-0.parquet').as_posix()}' (FORMAT parquet)")
        swap_dir(tmp, dst)
        out[name] = con.execute(f"SELECT count(*) FROM ({sql})").fetchone()[0]
    out["days"] = con.execute("SELECT min(day_sgt)::VARCHAR, max(day_sgt)::VARCHAR, count(*) FROM labels").fetchone()
    return out


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-dir", default=str(ROOT / "data"))
    args = ap.parse_args()
    r = build(Path(args.data_dir))
    d0, d1, n = r["days"]
    print(f"nhãn {n:,} (trạm, ngày) {d0} → {d1}; history_station_month {r['history_station_month']:,} dòng, "
          f"history_island_day {r['history_island_day']:,} dòng")
    return 0


if __name__ == "__main__":
    sys.exit(main())
