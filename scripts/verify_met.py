"""Kiểm chứng luồng met (scripts/streaming_obs_met.py) bằng bản tính lại ĐỘC LẬP bằng DuckDB từ Delta bronze.obs_met.

  1. silver: bản mới nhất theo ingest_time của mỗi (station_id, variable, event_time) trong bronze = silver.obs_met_1min;
  2. gold giờ / ngày: tính lại nhiệt, ẩm, tốc độ (m/s), gió vector (u, v, hướng, 8 hướng, độ ổn định), số phút và
     is_complete từ silver tính lại → so từng cột với gold.obs_met_hourly / gold.obs_met_daily (sai số 1e-3 trên cột đã
     làm tròn; 8 hướng được phép khác chỉ khi hướng nằm sát biên cung < 0,01°);
  3. --raw-dir (tùy chọn): giá trị silver khớp response thô của API (data/raw/nea/met/<biến>/date=D, scripts/check_nea_met.py)
     ở các (trạm, phút) mà cả hai cùng có.

  python scripts/verify_met.py [--start 2026-11-23 --end 2026-11-30] [--raw-dir data/raw/nea/met]
Thoát mã 1 nếu có FAIL.
"""
import argparse
import json
import sys
from pathlib import Path

import duckdb
from deltalake import DeltaTable

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
KNOT_MS = 0.514444
MIN_COVERAGE = 0.9
AGG_COLS = ["t_mean", "t_min", "t_max", "rh_mean", "rh_min", "ws_mean_ms", "ws_max_ms", "u_mean", "v_mean",
            "wind_dir_deg", "wind_steadiness", "n_t", "n_rh", "n_ws", "n_wd", "n_wind"]


def agg_sql(key: str) -> str:
    return f"""
      WITH w AS (
        SELECT station_id, {key}, event_time,
               max(value) FILTER (WHERE variable = 'air_temperature') AS t,
               max(value) FILTER (WHERE variable = 'relative_humidity') AS rh,
               max(value) FILTER (WHERE variable = 'wind_speed') * {KNOT_MS} AS ws,
               max(value) FILTER (WHERE variable = 'wind_direction') AS wd
        FROM s GROUP BY ALL),
      p AS (SELECT *, CASE WHEN ws IS NOT NULL AND wd IS NOT NULL THEN -ws * sin(radians(wd)) END AS u,
                      CASE WHEN ws IS NOT NULL AND wd IS NOT NULL THEN -ws * cos(radians(wd)) END AS v,
                      CASE WHEN ws IS NOT NULL AND wd IS NOT NULL THEN ws END AS wsp FROM w),
      g AS (SELECT station_id, {key}, round(avg(t), 4) t_mean, min(t) t_min, max(t) t_max, round(avg(rh), 4) rh_mean,
                   min(rh) rh_min, round(avg(ws), 4) ws_mean_ms, round(max(ws), 4) ws_max_ms, avg(u) um, avg(v) vm,
                   avg(wsp) wsp, count(t) n_t, count(rh) n_rh, count(ws) n_ws, count(wd) n_wd, count(u) n_wind
            FROM p GROUP BY ALL)
      SELECT * EXCLUDE (um, vm, wsp), round(um, 4) u_mean, round(vm, 4) v_mean,
             CASE WHEN n_wind > 0 THEN round((degrees(atan2(-um, -vm)) + 360) % 360, 2) END wind_dir_deg,
             CASE WHEN n_wind > 0 THEN ['N','NE','E','SE','S','SW','W','NW'][
                  CAST(floor(((round((degrees(atan2(-um, -vm)) + 360) % 360, 2) + 22.5) % 360) / 45) AS INT) + 1] END wind_dir_8,
             CASE WHEN wsp > 0 THEN round(sqrt(um * um + vm * vm) / wsp, 4) END wind_steadiness,
             n_t >= {MIN_COVERAGE * 1440} AND n_rh >= {MIN_COVERAGE * 1440} AND n_wind >= {MIN_COVERAGE * 1440} is_complete
      FROM g"""


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--delta-dir", default=str(ROOT / "data/delta"))
    ap.add_argument("--start")
    ap.add_argument("--end")
    ap.add_argument("--raw-dir")
    args = ap.parse_args()
    d = Path(args.delta_dir)
    con = duckdb.connect()
    con.execute("SET TimeZone = 'UTC'")
    for name, sub in [("bronze", "bronze/obs_met"), ("silver", "silver/obs_met_1min"),
                      ("gh", "gold/obs_met_hourly"), ("gd", "gold/obs_met_daily")]:
        con.register(name + "_arrow", DeltaTable(str(d / sub)).to_pyarrow_table())
        con.execute(f"CREATE TABLE {name} AS SELECT * FROM {name}_arrow")
    flt = ""
    if args.start and args.end:
        flt = f"WHERE day_sgt BETWEEN DATE '{args.start}' AND DATE '{args.end}'"
    # silver tính lại từ bronze (giờ/ngày SGT theo đầu phút)
    con.execute(f"""CREATE TABLE s AS SELECT * FROM (
        SELECT station_id, variable, event_time, arg_max(value, ingest_time) AS value,
               CAST((event_time - INTERVAL 60 SECOND) AT TIME ZONE 'Asia/Singapore' AS DATE) AS day_sgt,
               date_trunc('hour', CAST((event_time - INTERVAL 60 SECOND) AT TIME ZONE 'Asia/Singapore' AS TIMESTAMP)) AS hour_start_sgt
        FROM bronze GROUP BY station_id, variable, event_time) {flt}""")
    fails = 0

    def check(ok, what, info):
        nonlocal fails
        fails += not ok
        print(f"{'PASS' if ok else 'FAIL'}  {what}  — {info}")

    n_s = con.execute("SELECT count(*) FROM s").fetchone()[0]
    bad = con.execute(f"""SELECT count(*) FROM s FULL JOIN (SELECT * FROM silver {flt}) t USING (station_id, variable, event_time)
                          WHERE s.value IS DISTINCT FROM t.value OR s.station_id IS NULL OR t.station_id IS NULL""").fetchone()[0]
    check(bad == 0, "silver 1 phút = bản mới nhất của bronze", f"{n_s:,} khóa, lệch {bad}")
    by_var = con.execute("SELECT variable, count(*), count(DISTINCT station_id) FROM s GROUP BY 1 ORDER BY 1").fetchall()
    print("      " + ", ".join(f"{v}: {n:,} ({k} trạm)" for v, n, k in by_var))

    for tbl, key, gold in [("giờ", "hour_start_sgt", "gh"), ("ngày", "day_sgt", "gd")]:
        con.execute(f"CREATE OR REPLACE TABLE e AS {agg_sql(key)}")
        gflt = "" if not flt else (flt if key == "day_sgt" else
                                   f"WHERE hour_date_sgt BETWEEN DATE '{args.start}' AND DATE '{args.end}'")
        con.execute(f"CREATE OR REPLACE TABLE g AS SELECT * FROM {gold} {gflt}")
        ne, ng = con.execute("SELECT (SELECT count(*) FROM e), (SELECT count(*) FROM g)").fetchone()
        miss = con.execute(f"SELECT count(*) FROM e ANTI JOIN g USING (station_id, {key})").fetchone()[0]
        extra = con.execute(f"SELECT count(*) FROM g ANTI JOIN e USING (station_id, {key})").fetchone()[0]
        check(miss == 0 and extra == 0, f"gold {tbl}: cùng tập khóa (trạm, {key})", f"tính lại {ne:,}, gold {ng:,}, thiếu {miss}, thừa {extra}")
        diffs = {}
        for c in AGG_COLS:
            diffs[c] = con.execute(f"""SELECT count(*) FROM e JOIN g USING (station_id, {key})
                WHERE (e.{c} IS NULL) <> (g.{c} IS NULL) OR abs(e.{c} - g.{c}) > 1e-3""").fetchone()[0]
        bad_cols = {c: n for c, n in diffs.items() if n}
        check(not bad_cols, f"gold {tbl}: {len(AGG_COLS)} cột số khớp", f"lệch {bad_cols or 0}")
        n8 = con.execute(f"""SELECT count(*) FROM e JOIN g USING (station_id, {key})
            WHERE e.wind_dir_8 IS DISTINCT FROM g.wind_dir_8 AND abs((e.wind_dir_deg + 22.5) % 45) > 0.01
              AND abs((e.wind_dir_deg + 22.5) % 45 - 45) > 0.01""").fetchone()[0]
        check(n8 == 0, f"gold {tbl}: hướng 8 cung khớp", f"lệch {n8}")
        if key == "day_sgt":
            nc = con.execute("SELECT count(*) FROM e JOIN g USING (station_id, day_sgt) WHERE e.is_complete <> g.is_complete").fetchone()[0]
            check(nc == 0, "gold ngày: is_complete khớp", f"lệch {nc}")

    if args.raw_dir:
        rows = []
        for p in Path(args.raw_dir).glob("*/date=*/page-*.json"):
            from kafka_common import MET_VARS
            var = MET_VARS[p.parent.parent.name]
            for r in json.loads(p.read_text(encoding="utf-8"))["data"]["readings"]:
                for x in r["data"]:
                    rows.append((x["stationId"], var, r["timestamp"], x.get("value")))
        con.execute("CREATE TABLE raw (station_id TEXT, variable TEXT, ts TEXT, value DOUBLE)")
        con.executemany("INSERT INTO raw VALUES (?, ?, ?, ?)", rows)
        r = con.execute("""SELECT count(*), count(*) FILTER (WHERE r.value IS DISTINCT FROM s.value) FROM
            (SELECT station_id, variable, date_trunc('minute', CAST(ts AS TIMESTAMPTZ)) AS event_time, first(value) AS value
             FROM raw GROUP BY ALL) r JOIN s USING (station_id, variable, event_time)""").fetchone()
        check(r[1] == 0, "silver khớp response thô API (cùng trạm, phút)", f"{r[0]:,} điểm chung, lệch {r[1]}")
    print(f"Tổng: {'FAIL' if fails else 'tất cả PASS'} ({fails} FAIL)")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
