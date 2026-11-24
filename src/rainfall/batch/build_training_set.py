"""gold.training_set: ghép dự báo, feature quan trắc và đáp án (docs/data_flows.md mục 6.4).

Khóa (station_id, issue_time, lead_d); ngày mục tiêu = ngày SGT của issue_time + lead_d; issue_time = 00:00Z
(= 08:00 SGT) hằng ngày (Q1).

  đáp án   gold.obs_rain_daily ON (station_id, day_sgt = target_day), chỉ giữ is_final AND is_label_valid
           (≥ 274/288 mốc tại đúng trạm đó, ngày đó — Q3); y_ge_1/10/25 = rain_mm ≥ ngưỡng.
  dự báo   gold.fcst_nwp_daily (selection = 'parity') qua gold.station_cell_map: một cột
           fcst_<model>_mm cho mỗi mô hình, NULL nếu mô hình thiếu/không đủ 24 giờ. Giữ dòng có ≥ 1
           mô hình đủ 24 giờ (n_models_complete).
  quan trắc  silver.obs_rain_hourly: tổng mưa 1/3/24/72/168 giờ kết thúc tại giờ tròn cuối cùng ≤ obs_cutoff
           = issue_time − 10 phút (giờ trễ NEA ~6 phút) → giờ cuối kết thúc 07:00 SGT, tức chỉ dùng
           dữ liệu có trước giờ phát hành. obs_last_hour_end_sgt ghi lại giờ cuối đã dùng.

Cột kiểm leakage: fcst_max_issue_time (≤ issue_time), obs_last_hour_end_sgt (≤ obs_cutoff SGT).
Thiết kế biến thể 'latest' (Q2) và feature toàn đảo chưa làm.

  python -m rainfall.batch.build_training_set
"""
import argparse
import io
import sys
from pathlib import Path

import duckdb

from rainfall.common.script_utils import fresh_dir, swap_dir

from rainfall.common.paths import ROOT
MODELS = ["ecmwf_ifs025", "gfs_seamless", "gem_global", "jma_seamless", "ecmwf_aifs025_single"]
MAX_LEAD_D = 7
OBS_CUTOFF_MIN = 10  # obs_cutoff = issue_time − 10 phút


def main() -> None:
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-dir", default=str(ROOT / "data"))
    args = ap.parse_args()
    data = Path(args.data_dir)
    gold = data / "gold"
    con = duckdb.connect()
    con.execute("SET TimeZone='UTC'")
    con.execute(f"""CREATE VIEW obs_daily AS SELECT * FROM read_parquet(
        '{(gold / 'obs_rain_daily').as_posix()}/month=*/part-*.parquet', hive_partitioning=true)""")
    con.execute(f"""CREATE VIEW fcst AS SELECT * FROM read_parquet(
        '{(gold / 'fcst_nwp_daily').as_posix()}/model=*/issue_month=*/part-*.parquet', hive_partitioning=true)
        WHERE selection = 'parity' AND is_complete""")
    con.execute(f"CREATE VIEW cellmap AS SELECT * FROM read_parquet('{(gold / 'station_cell_map').as_posix()}/part-*.parquet')")
    con.execute(f"""CREATE VIEW hourly AS SELECT * FROM read_parquet(
        '{(data / 'silver/obs_rain_hourly').as_posix()}/hour_date_sgt=*/part-*.parquet', hive_partitioning=true)""")

    pivot = ",\n".join(
        f"max(rain_mm) FILTER (WHERE model = '{m}') AS fcst_{m}_mm" for m in MODELS)
    out = gold / "training_set"
    out.parent.mkdir(parents=True, exist_ok=True)
    con.execute(f"""
        CREATE TABLE training AS
        WITH lab AS (
          SELECT station_id, day_sgt AS target_day_sgt, rain_mm, n_readings
          FROM obs_daily WHERE is_final AND is_label_valid
        ), base AS (
          SELECT l.station_id, l.target_day_sgt, d.lead_d,
                 CAST(l.target_day_sgt - d.lead_d AS DATE) AS issue_date_sgt, l.rain_mm, l.n_readings
          FROM lab l CROSS JOIN (SELECT CAST(range AS INTEGER) AS lead_d FROM range(1, {MAX_LEAD_D + 1})) d
        ), f AS (
          SELECT m.station_id, f.model, f.issue_date_sgt, f.lead_d, f.target_day_sgt, f.rain_mm,
                 f.max_issue_time, f.max_init_time
          FROM fcst f JOIN cellmap m ON f.model = m.model AND f.cell_id = m.cell_id AND m.has_forecast_data
        ), fw AS (
          SELECT station_id, issue_date_sgt, lead_d, target_day_sgt,
                 {pivot},
                 count(*) AS n_models_complete, max(max_issue_time) AS fcst_max_issue_time,
                 max(max_init_time) AS fcst_max_init_time
          FROM f GROUP BY station_id, issue_date_sgt, lead_d, target_day_sgt
        ), j AS (
          SELECT b.station_id, b.issue_date_sgt, b.lead_d, b.target_day_sgt,
                 CAST(CAST(b.issue_date_sgt AS TIMESTAMP) AS TIMESTAMPTZ) AS issue_time,
                 fw.* EXCLUDE (station_id, issue_date_sgt, lead_d, target_day_sgt),
                 b.rain_mm AS rain_mm, b.n_readings AS label_n_readings
          FROM base b JOIN fw USING (station_id, issue_date_sgt, lead_d, target_day_sgt)
        ), issues AS (
          SELECT DISTINCT station_id, issue_date_sgt,
                 CAST(issue_date_sgt AS TIMESTAMP) + INTERVAL 8 HOUR - INTERVAL {OBS_CUTOFF_MIN} MINUTE AS cutoff_sgt
          FROM j
        ), feat AS (
          SELECT i.station_id, i.issue_date_sgt,
                 -- giờ tròn cuối cùng kết thúc ≤ cutoff: 07:00 SGT khi cutoff = 07:50
                 date_trunc('hour', i.cutoff_sgt) AS last_end_sgt,
                 round(sum(h.rain_mm) FILTER (WHERE h.hour_start_sgt >= date_trunc('hour', i.cutoff_sgt) - INTERVAL 1 HOUR), 3) AS obs_rain_1h,
                 round(sum(h.rain_mm) FILTER (WHERE h.hour_start_sgt >= date_trunc('hour', i.cutoff_sgt) - INTERVAL 3 HOUR), 3) AS obs_rain_3h,
                 round(sum(h.rain_mm) FILTER (WHERE h.hour_start_sgt >= date_trunc('hour', i.cutoff_sgt) - INTERVAL 24 HOUR), 3) AS obs_rain_24h,
                 round(sum(h.rain_mm) FILTER (WHERE h.hour_start_sgt >= date_trunc('hour', i.cutoff_sgt) - INTERVAL 72 HOUR), 3) AS obs_rain_72h,
                 round(sum(h.rain_mm), 3) AS obs_rain_168h,
                 count(*) FILTER (WHERE h.hour_start_sgt >= date_trunc('hour', i.cutoff_sgt) - INTERVAL 24 HOUR) AS obs_hours_24h,
                 count(h.station_id) AS obs_hours_168h,
                 max(h.hour_start_sgt) + INTERVAL 1 HOUR AS obs_last_hour_end_sgt
          FROM issues i LEFT JOIN hourly h
            ON h.station_id = i.station_id
           AND h.hour_start_sgt >= date_trunc('hour', i.cutoff_sgt) - INTERVAL 168 HOUR
           AND h.hour_start_sgt < date_trunc('hour', i.cutoff_sgt)
          GROUP BY i.station_id, i.issue_date_sgt, i.cutoff_sgt
        )
        SELECT j.station_id, j.issue_time, j.issue_date_sgt, j.lead_d, j.target_day_sgt,
               {", ".join(f"j.fcst_{m}_mm" for m in MODELS)}, j.n_models_complete,
               j.fcst_max_issue_time, j.fcst_max_init_time,
               feat.obs_rain_1h, feat.obs_rain_3h, feat.obs_rain_24h, feat.obs_rain_72h, feat.obs_rain_168h,
               feat.obs_hours_24h, feat.obs_hours_168h, feat.obs_last_hour_end_sgt,
               feat.last_end_sgt AS obs_window_end_sgt,
               j.rain_mm, j.rain_mm >= 1 AS y_ge_1, j.rain_mm >= 10 AS y_ge_10, j.rain_mm >= 25 AS y_ge_25,
               j.label_n_readings,
               strftime(j.issue_date_sgt, '%Y-%m') AS issue_month
        FROM j LEFT JOIN feat USING (station_id, issue_date_sgt)
    """)
    tmp = fresh_dir(out)
    con.execute(f"""
        COPY (SELECT * FROM training ORDER BY issue_time, station_id, lead_d)
        TO '{tmp.as_posix()}' (FORMAT parquet, COMPRESSION zstd, PARTITION_BY (issue_month),
                               FILENAME_PATTERN 'part-{{i}}')
    """)
    swap_dir(tmp, out)
    n, st, d0, d1 = con.execute("SELECT count(*), count(DISTINCT station_id), CAST(min(issue_date_sgt) AS VARCHAR), "
                                "CAST(max(issue_date_sgt) AS VARCHAR) FROM training").fetchone()
    print(f"gold.training_set: {n:,} dòng, {st} trạm, ngày phát hành {d0} → {d1}")
    print("theo hạn:", con.execute("SELECT lead_d, count(*) FROM training GROUP BY 1 ORDER BY 1").fetchall())
    print("số dòng có cột dự báo (không null):",
          con.execute("SELECT " + ", ".join(f"count(fcst_{m}_mm) AS {m}" for m in MODELS) + " FROM training").fetchone())


if __name__ == "__main__":
    main()
