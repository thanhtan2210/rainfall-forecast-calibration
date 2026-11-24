"""NEA rainfall: bronze → silver (5 phút, giờ) → gold (ngày SGT, cờ is_label_valid).

Theo docs/data_flows.md mục 1.7 và quyết định Q3:

  bronze/obs_rain/event_date_sgt=D        (bản ghi chuẩn hóa mục 1.3, từ backfill_nea_rainfall.py)
    → silver/obs_rain_5min/event_date_sgt=D   + day_sgt, hour_start_sgt, qc_negative, qc_spike
    → silver/obs_rain_hourly/hour_date_sgt=D  tổng 12 mốc 5 phút theo giờ SGT
    → gold/obs_rain_daily/month=YYYY-MM       tổng ngày SGT theo (station_id, day_sgt)

Quy ước ngày: `event_time` của NEA được giả định là CUỐI khoảng 5 phút (câu hỏi mở #1), nên mốc 00:00
SGT thuộc ngày hôm trước (khoảng 23:55–00:00). day_sgt = ngày SGT của (event_time − 300 s) và ngày D gồm
288 mốc 00:05 … 24:00 (mốc 24:00 nằm trong phân vùng bronze của ngày D+1). --interval-ref start đổi sang
giả định ngược lại (day_sgt = ngày của event_time).

is_final = đã xử lý bronze của ngày D+1 (kể cả ngày 404 "không có dữ liệu"), vì mốc 24:00 của D nằm ở đó.
is_label_valid = n_readings ≥ 274/288 (≥ 95%), xét theo từng trạm, từng ngày (Q3) — chỉ là điều kiện đủ
mốc; bộ huấn luyện còn đòi is_final. revision_count tăng khi rain_mm hoặc n_readings của một
(trạm, ngày) đổi so với lần chạy trước (tương đương MERGE). Chưa làm: qc_stuck, dòng n_readings = 0 cho
trạm không có bản ghi, Delta (ghi Parquet, ghi đè theo phân vùng).

  python -m rainfall.batch.transform_obs_rain [--start YYYY-MM-DD] [--end YYYY-MM-DD]
"""
import argparse
import io
import shutil
import sys
from datetime import date, timedelta
from pathlib import Path

import duckdb

from rainfall.common.script_utils import swap_dir

from rainfall.common.paths import ROOT
SLOTS_PER_DAY = 288
LABEL_MIN_READINGS = 274
SPIKE_MM_PER_5MIN = 50.0


def processed_days(bronze: Path) -> list[date]:
    """Ngày đã xử lý bronze: có part-0000.parquet hoặc _EMPTY (404 code 17)."""
    out = []
    for d in (bronze / "obs_rain").glob("event_date_sgt=*"):
        if (d / "part-0000.parquet").exists() or (d / "_EMPTY").exists():
            out.append(date.fromisoformat(d.name.split("=", 1)[1]))
    return sorted(out)


def main() -> None:
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-dir", default=str(ROOT / "data"))
    ap.add_argument("--start", help="chỉ xử lý event_date_sgt ≥ ngày này (mặc định: tất cả)")
    ap.add_argument("--end", help="chỉ xử lý event_date_sgt ≤ ngày này")
    ap.add_argument("--interval-ref", choices=["end", "start"], default="end",
                    help="event_time của NEA là cuối (mặc định) hay đầu khoảng 5 phút")
    args = ap.parse_args()
    data = Path(args.data_dir)
    bronze, silver, gold = data / "bronze", data / "silver", data / "gold"
    days = processed_days(bronze)
    if not days:
        sys.exit("không có phân vùng bronze/obs_rain")
    shift = 300 if args.interval_ref == "end" else 0

    for d in (silver, gold):  # DuckDB không tạo thư mục cha
        d.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect()
    con.execute("SET TimeZone='UTC'")
    con.execute("CREATE TABLE processed(day DATE)")
    con.executemany("INSERT INTO processed VALUES (?)", [(d,) for d in days])
    where = []
    if args.start:
        where.append(f"event_date_sgt >= DATE '{args.start}'")
    if args.end:
        where.append(f"event_date_sgt <= DATE '{args.end}'")
    wsql = ("WHERE " + " AND ".join(where)) if where else ""

    # ---- silver.obs_rain_5min -------------------------------------------------------------
    con.execute(f"""
        CREATE VIEW bronze AS
        SELECT * FROM read_parquet('{bronze.as_posix()}/obs_rain/event_date_sgt=*/part-0000.parquet', hive_partitioning=true)
    """)
    out5 = silver / "obs_rain_5min"
    for (d,) in con.execute(f"SELECT DISTINCT event_date_sgt FROM bronze {wsql}").fetchall():
        for f in (out5 / f"event_date_sgt={d}").glob("part-*.parquet"):   # xóa bản cũ của phân vùng sắp ghi
            f.unlink()
    con.execute(f"""
        COPY (
          SELECT station_id, event_time, interval_s, value_mm, reading_type, ingest_time,
                 CAST(CAST(event_time AS TIMESTAMP) + INTERVAL 8 HOUR - INTERVAL {shift} SECOND AS DATE) AS day_sgt,
                 date_trunc('hour', CAST(event_time AS TIMESTAMP) + INTERVAL 8 HOUR - INTERVAL {shift} SECOND) AS hour_start_sgt,
                 coalesce(value_mm < 0, false) AS qc_negative,
                 coalesce(value_mm > {SPIKE_MM_PER_5MIN}, false) AS qc_spike,
                 event_date_sgt
          FROM bronze {wsql}
          ORDER BY event_date_sgt, event_time, station_id
        ) TO '{out5.as_posix()}' (FORMAT parquet, COMPRESSION zstd, PARTITION_BY (event_date_sgt),
                                  OVERWRITE_OR_IGNORE, FILENAME_PATTERN 'part-{{i}}')
    """)

    # ---- silver.obs_rain_hourly (đọc toàn bộ silver 5 phút: giờ 23 của D cần mốc 24:00 từ D+1) ----
    con.execute(f"""
        CREATE VIEW silver5 AS
        SELECT * FROM read_parquet('{out5.as_posix()}/event_date_sgt=*/part-*.parquet', hive_partitioning=true)
    """)
    outh = silver / "obs_rain_hourly"
    outh_tmp = silver / "obs_rain_hourly.tmp"
    shutil.rmtree(outh_tmp, ignore_errors=True)
    con.execute(f"""
        COPY (
          SELECT station_id, hour_start_sgt, CAST(hour_start_sgt AS DATE) AS hour_date_sgt,
                 round(sum(value_mm), 3) AS rain_mm, count(value_mm) AS n_readings,
                 sum(CAST(qc_negative OR qc_spike AS INTEGER)) AS n_qc_fail,
                 max(ingest_time) AS last_ingest_time
          FROM silver5
          GROUP BY station_id, hour_start_sgt
          ORDER BY hour_date_sgt, station_id, hour_start_sgt
        ) TO '{outh_tmp.as_posix()}' (FORMAT parquet, COMPRESSION zstd, PARTITION_BY (hour_date_sgt),
                                      FILENAME_PATTERN 'part-{{i}}')
    """)
    swap_dir(outh_tmp, outh)

    # ---- gold.obs_rain_daily ---------------------------------------------------------------
    outd = gold / "obs_rain_daily"
    outd_tmp = gold / "obs_rain_daily.tmp"
    shutil.rmtree(outd_tmp, ignore_errors=True)
    prev_glob = list(outd.glob("month=*/part-*.parquet"))
    if prev_glob:
        con.execute(f"""
            CREATE TEMP TABLE prev AS
            SELECT station_id, day_sgt, rain_mm, n_readings, revision_count, finalized_time
            FROM read_parquet('{outd.as_posix()}/month=*/part-*.parquet', hive_partitioning=true)
        """)
    else:
        con.execute("""CREATE TEMP TABLE prev(station_id VARCHAR, day_sgt DATE, rain_mm DOUBLE,
                       n_readings BIGINT, revision_count INTEGER, finalized_time TIMESTAMPTZ)""")
    con.execute(f"""
        CREATE TEMP TABLE daily AS
        WITH d5 AS (
          SELECT station_id, day_sgt, round(sum(value_mm), 3) AS rain_mm, count(value_mm) AS n_readings,
                 max(value_mm) AS max_5min_mm, sum(CAST(qc_negative OR qc_spike AS INTEGER)) AS n_qc_fail
          FROM silver5 GROUP BY station_id, day_sgt
        ), wet AS (
          SELECT station_id, hour_date_sgt AS day_sgt, count_if(rain_mm > 0) AS wet_hours
          FROM read_parquet('{outh.as_posix()}/hour_date_sgt=*/part-*.parquet', hive_partitioning=true)
          GROUP BY station_id, hour_date_sgt
        )
        SELECT d5.station_id, d5.day_sgt, d5.rain_mm, d5.n_readings,
               d5.n_readings / {SLOTS_PER_DAY}.0 AS completeness, d5.max_5min_mm,
               coalesce(wet.wet_hours, 0) AS wet_hours, d5.n_qc_fail,
               (d5.day_sgt + 1) IN (SELECT day FROM processed) AS is_final,
               d5.n_readings >= {LABEL_MIN_READINGS} AS is_label_valid
        FROM d5 LEFT JOIN wet USING (station_id, day_sgt)
    """)
    con.execute(f"""
        COPY (
          SELECT daily.*,
                 CASE WHEN daily.is_final THEN coalesce(prev.finalized_time, now()) END AS finalized_time,
                 coalesce(prev.revision_count, 0)
                   + CAST(prev.station_id IS NOT NULL
                          AND (prev.rain_mm IS DISTINCT FROM daily.rain_mm OR prev.n_readings <> daily.n_readings) AS INTEGER)
                   AS revision_count,
                 strftime(daily.day_sgt, '%Y-%m') AS month
          FROM daily LEFT JOIN prev USING (station_id, day_sgt)
          ORDER BY day_sgt, station_id
        ) TO '{outd_tmp.as_posix()}' (FORMAT parquet, COMPRESSION zstd, PARTITION_BY (month),
                                      FILENAME_PATTERN 'part-{{i}}')
    """)
    con.execute("DROP TABLE prev")
    swap_dir(outd_tmp, outd)

    n5 = con.execute("SELECT count(*), min(day_sgt), max(day_sgt) FROM silver5").fetchone()
    nh = con.execute(f"SELECT count(*) FROM read_parquet('{outh.as_posix()}/hour_date_sgt=*/part-*.parquet')").fetchone()[0]
    nd = con.execute("""SELECT count(*), count_if(is_final), count_if(is_final AND is_label_valid),
                               min(day_sgt), max(day_sgt) FROM daily""").fetchone()
    print(f"silver.obs_rain_5min: {n5[0]:,} dòng, day_sgt {n5[1]} → {n5[2]}")
    print(f"silver.obs_rain_hourly: {nh:,} dòng")
    print(f"gold.obs_rain_daily: {nd[0]:,} (trạm, ngày); is_final {nd[1]:,}; is_final và is_label_valid {nd[2]:,}; "
          f"{nd[3]} → {nd[4]}")


if __name__ == "__main__":
    main()
