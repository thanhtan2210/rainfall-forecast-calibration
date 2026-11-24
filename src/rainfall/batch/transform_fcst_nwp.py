"""Open-Meteo Previous Runs: bronze → silver (giờ, khử trùng lặp) → gold (mưa theo ngày mục tiêu SGT × hạn).

Theo docs/data_flows.md mục 2.7 và 6.2 (quyết định Q1, Q2, Q5):

  bronze/fcst_nwp/model=M/event_month=YYYY-MM/cell=*.parquet
    → silver/fcst_nwp_hourly/model=M/event_month=YYYY-MM   khóa (model, cell_id, variable, init_time, event_time)
    → gold/fcst_nwp_daily/issue_month=YYYY-MM              khóa (model, cell_id, issue_time, target_day_sgt, selection)

gold.fcst_nwp_daily — với mỗi (mô hình, ô, ngày phát hành I, hạn d = 1..7):
  * issue_time = 00:00Z của ngày I (= 08:00 SGT); ngày mục tiêu D = I + d (ngày SGT);
  * giờ hiệu lực V thuộc D khi V ∈ (D 00:00 SGT, D+1 00:00 SGT] (mưa của V là tổng giờ liền trước V,
    nên giờ 24:00 SGT thuộc ngày D) — ngày SGT của khoảng (V − 1 h, V];
  * với mỗi V chỉ xét bản ghi có issue_time ≤ giờ phát hành (issue_time bản ghi = init_time + 12 h) và
    lấy bản ghi có init_time MỚI NHẤT trong số đó; rain_mm = tổng 24 giờ; chỉ điền khi đủ 24 giờ
    (n_hours = 24, is_complete), ngược lại NULL;
  * selection = 'parity' (bản ghi đều từ Previous Runs). Biến thể 'latest' cần Single Runs, chưa có
    lịch sử nên chưa làm;
  * max_issue_time là issue_time lớn nhất trong các bản ghi được chọn — phải ≤ issue_time (kiểm bởi
    rainfall.verify.verify_gold).

Chỉ cộng mưa (precipitation). Gió u/v chưa gộp theo ngày.

  python -m rainfall.batch.transform_fcst_nwp [--models ...]
"""
import argparse
import io
import shutil
import sys
from pathlib import Path

import duckdb

from rainfall.common.script_utils import fresh_dir, swap_dir

from rainfall.common.paths import ROOT
MODELS = ["ecmwf_ifs025", "gfs_seamless", "gem_global", "jma_seamless", "ecmwf_aifs025_single"]
MAX_LEAD_D = 7


def main() -> None:
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-dir", default=str(ROOT / "data"))
    ap.add_argument("--models", nargs="*", default=MODELS)
    ap.add_argument("--skip-silver", action="store_true", help="bỏ bước silver (đã có), chỉ tính lại gold")
    args = ap.parse_args()
    data = Path(args.data_dir)
    bronze, silver, gold = data / "bronze" / "fcst_nwp", data / "silver" / "fcst_nwp_hourly", data / "gold" / "fcst_nwp_daily"
    for d in (silver.parent, gold.parent):
        d.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect()
    con.execute("SET TimeZone='UTC'")
    con.execute("SET memory_limit='12GB'")

    # ---- silver: khử trùng lặp, thêm lead_h / cờ -----------------------------------------------
    for m in ([] if args.skip_silver else args.models):
        tmp = fresh_dir(silver)
        con.execute(f"""
            COPY (
              SELECT * EXCLUDE (rn) FROM (
                SELECT model, cell_id, cell_lat, cell_lon, variable, unit, event_time, value,
                       init_time, issue_time, previous_day, lead_h,
                       'open_meteo_previous_runs' AS source, true AS prev_runs_visible,
                       strftime(event_time, '%Y-%m') AS event_month,
                       row_number() OVER (PARTITION BY cell_id, variable, init_time, event_time
                                          ORDER BY previous_day) AS rn
                FROM read_parquet('{bronze.as_posix()}/model={m}/event_month=*/cell=*.parquet')
              ) WHERE rn = 1
            ) TO '{tmp.as_posix()}' (FORMAT parquet, COMPRESSION zstd, PARTITION_BY (model, event_month),
                                     FILENAME_PATTERN 'part-{{i}}')
        """)
        swap_dir(tmp / f"model={m}", silver / f"model={m}")
        shutil.rmtree(tmp, ignore_errors=True)
        print(f"silver {m}: xong", flush=True)

    # ---- gold.fcst_nwp_daily -----------------------------------------------------------------
    con.execute(f"""
        CREATE VIEW s AS
        SELECT * FROM read_parquet('{silver.as_posix()}/model=*/event_month=*/part-*.parquet', hive_partitioning=true)
        WHERE variable = 'precipitation'
    """)
    for m in args.models:
        con.execute(f"""
            CREATE OR REPLACE TEMP TABLE g AS
            WITH base AS (
              SELECT cell_id, event_time, init_time, issue_time, value,
                     CAST(CAST(event_time AS TIMESTAMP) + INTERVAL 8 HOUR - INTERVAL 1 HOUR AS DATE) AS target_day_sgt
              FROM s WHERE model = '{m}'
            ), cand AS (
              SELECT b.*, d.lead_d,
                     CAST(b.target_day_sgt - d.lead_d AS DATE) AS issue_date_sgt
              FROM base b CROSS JOIN (SELECT CAST(range AS INTEGER) AS lead_d FROM range(1, {MAX_LEAD_D + 1})) AS d
            ), vis AS (
              SELECT *, CAST(CAST(issue_date_sgt AS TIMESTAMP) AS TIMESTAMPTZ) AS issue_ts
              FROM cand
            ), pick AS (
              SELECT *, row_number() OVER (PARTITION BY cell_id, event_time, lead_d ORDER BY init_time DESC) AS rn
              FROM vis WHERE issue_time <= issue_ts
            )
            SELECT '{m}' AS model, cell_id, issue_ts AS issue_time, issue_date_sgt, lead_d, target_day_sgt,
                   'parity' AS selection,
                   CASE WHEN count(*) = 24 THEN round(sum(value), 3) END AS rain_mm,
                   count(*) AS n_hours, count(*) = 24 AS is_complete,
                   min(init_time) AS min_init_time, max(init_time) AS max_init_time,
                   max(issue_time) AS max_issue_time, count(DISTINCT init_time) AS n_inits,
                   strftime(issue_date_sgt, '%Y-%m') AS issue_month
            FROM pick WHERE rn = 1
            GROUP BY cell_id, issue_ts, issue_date_sgt, lead_d, target_day_sgt
        """)
        tmp = fresh_dir(gold)
        con.execute(f"""
            COPY (SELECT * FROM g ORDER BY issue_time, cell_id, lead_d)
            TO '{tmp.as_posix()}' (FORMAT parquet, COMPRESSION zstd, PARTITION_BY (model, issue_month),
                                   FILENAME_PATTERN 'part-{{i}}')
        """)
        swap_dir(tmp / f"model={m}", gold / f"model={m}")
        shutil.rmtree(tmp, ignore_errors=True)
        n, c = con.execute("SELECT count(*), count_if(is_complete) FROM g").fetchone()
        print(f"gold {m}: {n:,} dòng, đủ 24 giờ {c:,}", flush=True)

    ns = con.execute("SELECT count(*), CAST(min(event_time) AS VARCHAR), CAST(max(event_time) AS VARCHAR) FROM s").fetchone()
    print(f"silver.fcst_nwp_hourly (mưa): {ns[0]:,} dòng, {ns[1]} → {ns[2]}")


if __name__ == "__main__":
    main()
