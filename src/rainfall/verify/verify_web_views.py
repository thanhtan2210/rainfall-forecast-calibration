"""Kiểm chứng view web.* (sql/web.sql) bằng tính lại ĐỘC LẬP với DuckDB từ bảng Delta / Parquet gốc (không qua Postgres):

  1. web.forecast_current: lần phát hành selection = latest mới nhất của CURRENT (models/cal-v1-pooled/CURRENT), mỗi (trạm, hạn) một
     dòng (ưu tiên CURRENT, không có thì raw-clim-shrink-v1), trạm có trong station_cell_map → cùng tập khóa, p_ge_1/10/25;
  2. web.island_forecast: trung bình theo ngày mục tiêu trên trạm đang hoạt động → p_ge_1, tỷ lệ trạm P ≥ 0,5;
  3. web.reliability (cửa sổ 'all'): gold.scores theo (nguồn, hạn, mùa, khoảng P) và gộp mùa → n, P trung bình, tần suất;
  4. web.skill_summary: BSS toàn bộ theo (nguồn, hạn) từ gold.scores;
  5. web.station_month_clim: trung bình nhiều năm theo (trạm, tháng) từ data/gold/history_station_month.

  python -m rainfall.verify.verify_web_views [--tol 1e-9]
Thoát mã 1 nếu có FAIL. Cần RF_PG_DSN (đọc view như rf_writer; quyền rf_reader kiểm ở verify_postgres).
"""
import argparse
import os
import sys
from pathlib import Path

import duckdb
import psycopg
import pyarrow.parquet as pq
from deltalake import DeltaTable

from rainfall.common.config import SHRINK_VERSION
from rainfall.common.paths import ROOT
from rainfall.verify._check import Checker

SEASON = "CASE WHEN m IN (12, 1, 2, 3) THEN 'ne' WHEN m IN (4, 5) THEN 'inter1' WHEN m IN (6, 7, 8, 9) THEN 'sw' ELSE 'inter2' END"


def maxdiff(exp: dict, got: dict) -> float:
    return max((abs((exp[k] or 0) - (got[k] or 0)) for k in exp.keys() & got.keys()), default=0.0)


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-dir", default=str(ROOT / "data"))
    ap.add_argument("--model-dir", default=str(ROOT / "models/cal-v1-pooled"))
    ap.add_argument("--tol", type=float, default=1e-9)
    args = ap.parse_args()
    data, check = Path(args.data_dir), Checker()
    cur = (Path(args.model_dir) / "CURRENT").read_text(encoding="utf-8").strip()
    con = duckdb.connect()
    con.execute("SET TimeZone='UTC'")
    con.register("fo", DeltaTable(str(data / "delta/gold/forecast_out")).to_pyarrow_table(columns=[
        "station_id", "issue_date_sgt", "lead_d", "selection", "model_version", "p_ge_1", "p_ge_10", "p_ge_25", "station_active"]))
    con.register("sc", DeltaTable(str(data / "delta/gold/scores")).to_pyarrow_table(columns=[
        "source", "lead_d", "target_day_sgt", "p_ge_1", "y_ge_1", "brier", "brier_clim"]))
    con.register("cm", pq.read_table(data / "gold/station_cell_map", columns=["station_id"]))
    pg = psycopg.connect(os.environ["RF_PG_DSN"])

    # 1. forecast_current
    exp = {(s, l): (p1, p10, p25, act) for s, l, p1, p10, p25, act in con.execute(f"""
        WITH iss AS (SELECT max(issue_date_sgt) d FROM fo WHERE model_version = '{cur}' AND selection = 'latest')
        SELECT station_id, lead_d, p_ge_1, p_ge_10, p_ge_25, station_active FROM fo, iss
        WHERE issue_date_sgt = iss.d AND selection = 'latest' AND model_version IN ('{cur}', '{SHRINK_VERSION}')
          AND station_id IN (SELECT station_id FROM cm)
        QUALIFY row_number() OVER (PARTITION BY station_id, lead_d ORDER BY (model_version = '{cur}') DESC) = 1""").fetchall()}
    got = {(s, l): (p1, p10, p25, act) for s, l, p1, p10, p25, act in pg.execute(
        "SELECT station_id, lead_d, p_ge_1, p_ge_10, p_ge_25, station_active FROM web.forecast_current").fetchall()}
    check(exp.keys() == got.keys(), "web.forecast_current: cùng tập (trạm, hạn)",
          f"tính lại {len(exp):,}, view {len(got):,}, thiếu {sorted(exp.keys() - got.keys())[:2]}, thừa {sorted(got.keys() - exp.keys())[:2]}")
    d = max((abs((a or 0) - (b or 0)) for k in exp.keys() & got.keys() for a, b in zip(exp[k][:3], got[k][:3])), default=0.0)
    check(d < args.tol, "web.forecast_current: p_ge_1 / 10 / 25", f"max |Δ| {d:.1e}")

    # 2. island_forecast
    by: dict[int, list] = {}
    for (_, lead), (p1, _, _, act) in exp.items():
        if act:
            by.setdefault(lead, []).append(p1)
    e2 = {lead: (sum(v) / len(v), sum(x >= 0.5 for x in v) / len(v)) for lead, v in by.items()}
    g2 = {lead: (p, f) for lead, p, f in pg.execute("SELECT lead_d, p_ge_1, frac_likely_rain FROM web.island_forecast").fetchall()}
    d2 = max((abs(e2[k][i] - g2[k][i]) for k in e2.keys() & g2.keys() for i in (0, 1)), default=0.0)
    check(e2.keys() == g2.keys() and d2 < args.tol, "web.island_forecast: P trung bình, tỷ lệ trạm P ≥ 0,5",
          f"{len(e2)} hạn, max |Δ| {d2:.1e}")

    # 3. reliability (cửa sổ all; mùa NULL = gộp mùa)
    q = f"""WITH s AS (SELECT source, lead_d, (SELECT {SEASON} FROM (SELECT month(target_day_sgt) m)) season,
                              least(floor(p_ge_1 * 10), 9)::INT bin, p_ge_1, y_ge_1 FROM sc WHERE p_ge_1 IS NOT NULL)
            SELECT source, lead_d, season, bin, count(*), avg(p_ge_1), avg(y_ge_1) FROM s GROUP BY source, lead_d, season, bin
            UNION ALL
            SELECT source, lead_d, NULL, bin, count(*), avg(p_ge_1), avg(y_ge_1) FROM s GROUP BY source, lead_d, bin"""
    e3 = {k[:4]: k[4:] for k in con.execute(q).fetchall()}
    g3 = {k[:4]: k[4:] for k in pg.execute("SELECT source, lead_d, season, bin, n, p_mean, freq FROM web.reliability "
                                           "WHERE win = 'all'").fetchall()}
    nbad = sum(1 for k in e3.keys() & g3.keys() if e3[k][0] != g3[k][0])
    d3 = max((abs(e3[k][i] - g3[k][i]) for k in e3.keys() & g3.keys() for i in (1, 2)), default=0.0)
    check(e3.keys() == g3.keys() and nbad == 0 and d3 < 1e-9, "web.reliability (all): n, P trung bình, tần suất",
          f"{len(e3):,} ô, thiếu {len(e3.keys() - g3.keys())}, thừa {len(g3.keys() - e3.keys())}, n lệch {nbad}, max |Δ| {d3:.1e}")

    # 4. skill_summary
    e4 = {(s, l): b for s, l, b in con.execute(
        "SELECT source, lead_d, 1 - avg(brier) / nullif(avg(brier_clim), 0) FROM sc GROUP BY 1, 2").fetchall()}
    g4 = {(s, l): b for s, l, b in pg.execute("SELECT source, lead_d, bss_all FROM web.skill_summary").fetchall()}
    check(e4.keys() == g4.keys() and maxdiff(e4, g4) < 1e-9, "web.skill_summary: BSS toàn bộ theo (nguồn, hạn)",
          f"{len(e4)} cặp, max |Δ| {maxdiff(e4, g4):.1e}")

    # 5. station_month_clim
    hp = data / "gold/history_station_month"
    if hp.exists():
        con.register("hm", pq.read_table(hp))
        e5 = {(s, m): r for s, m, r in con.execute(
            "SELECT station_id, month, avg(rain_mm) FROM hm WHERE n_days >= 20 GROUP BY 1, 2").fetchall()}
        g5 = {(s, m): r for s, m, r in pg.execute("SELECT station_id, month, rain_mm FROM web.station_month_clim").fetchall()}
        check(e5.keys() == g5.keys() and maxdiff(e5, g5) < 1e-6, "web.station_month_clim: mưa tháng trung bình nhiều năm",
              f"{len(e5):,} (trạm, tháng), max |Δ| {maxdiff(e5, g5):.1e}")
    pg.close()
    return check.summary()


if __name__ == "__main__":
    sys.exit(main())
