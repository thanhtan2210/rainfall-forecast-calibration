"""Kiểm chứng QC streaming (Delta silver/obs_qc, scripts/obs_qc.py) bằng cách tính lại ĐỘC LẬP bằng DuckDB SQL.

Nguồn tính lại: silver batch (data/silver/obs_rain_5min, obs_rain_hourly của scripts/transform_obs_rain.py) và tọa độ trạm ở
data/gold/station_cell_map — không dùng code Spark. Cùng định nghĩa và hằng số với obs_qc.py (import hằng số, không import
logic). So theo khóa (station_id, check, window_start) trên ngày QC [--start, --end]: cùng tập khóa; window_end, value, n khớp.

Cần replay đủ bronze để Delta có QC cho khoảng đó (QC chỉ tính lại ngày bị chạm), cộng 1 ngày mỗi đầu cho ngữ cảnh.

  python scripts/verify_qc.py --start 2026-09-02 --end 2026-09-29
Thoát mã 1 nếu có FAIL.
"""
import argparse
import sys
from datetime import date, timedelta
from pathlib import Path

import duckdb
from deltalake import DeltaTable

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from qc_rules import (GAP_COVERAGE, GAP_S, SPATIAL_KM, SPATIAL_MIN_NB, SPATIAL_MM, SPIKE_MM,  # noqa: E402
                      STUCK_SLOTS)


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--start", required=True)
    ap.add_argument("--end", required=True)
    ap.add_argument("--data-dir", default=str(ROOT / "data"))
    args = ap.parse_args()
    data = Path(args.data_dir)
    d0, d1 = date.fromisoformat(args.start), date.fromisoformat(args.end)
    lo, hi = d0 - timedelta(days=1), d1 + timedelta(days=1)
    con = duckdb.connect()
    con.execute("SET TimeZone='UTC'")
    s5p = (data / "silver/obs_rain_5min").as_posix()
    shp = (data / "silver/obs_rain_hourly").as_posix()
    cmp_ = (data / "gold/station_cell_map").as_posix()
    # event_time là UTC; hour_start_sgt là giờ SGT (không múi giờ) như ở batch
    con.execute(f"""CREATE TABLE s5 AS SELECT station_id, CAST(event_time AS TIMESTAMP) AS t, value_mm
        FROM read_parquet('{s5p}/event_date_sgt=*/*.parquet', hive_partitioning=true)
        WHERE day_sgt BETWEEN DATE '{lo}' AND DATE '{hi}'""")
    con.execute(f"""CREATE TABLE sh AS SELECT station_id, CAST(hour_start_sgt AS TIMESTAMP) AS h, rain_mm
        FROM read_parquet('{shp}/hour_date_sgt=*/*.parquet', hive_partitioning=true)
        WHERE hour_date_sgt BETWEEN DATE '{lo}' AND DATE '{hi}' AND n_readings > 0""")
    con.execute(f"""CREATE TABLE st AS SELECT DISTINCT station_id, station_lat AS lat, station_lon AS lon
        FROM read_parquet('{cmp_}/*.parquet') WHERE station_lat IS NOT NULL""")
    sgt_day = "CAST(({c} + INTERVAL 8 HOUR) AS DATE)"
    expected = con.execute(f"""
      WITH x AS (
        SELECT *, lag(t) OVER w AS pt, lag(value_mm) OVER w AS pv FROM s5 WINDOW w AS (PARTITION BY station_id ORDER BY t)),
      r AS (
        SELECT *, sum(CASE WHEN pt IS NULL OR epoch(t) - epoch(pt) <> 300 OR value_mm IS DISTINCT FROM pv THEN 1 ELSE 0 END)
               OVER (PARTITION BY station_id ORDER BY t ROWS UNBOUNDED PRECEDING) AS run FROM x),
      stuck AS (
        SELECT station_id, 'stuck' AS chk, min(t) AS ws, max(t) AS we, first(value_mm) AS v, count(*) AS n
        FROM r GROUP BY station_id, run HAVING first(value_mm) > 0 AND count(*) >= {STUCK_SLOTS}),
      spike AS (SELECT station_id, 'spike', t, t, value_mm, 1 FROM s5 WHERE value_mm > {SPIKE_MM}),
      sd AS (SELECT DISTINCT station_id, {sgt_day.format(c='t')} AS od FROM s5),
      nday AS (SELECT od AS d, count(*) AS n_day FROM sd GROUP BY 1),
      qd AS (SELECT CAST(range AS DATE) AS d FROM range(DATE '{d0}', DATE '{d1}' + INTERVAL 1 DAY, INTERVAL 1 DAY)),
      act AS (SELECT DISTINCT sd.station_id, qd.d FROM sd JOIN qd ON abs(sd.od - qd.d) <= 1),
      -- lưới 288 mốc của ngày D: 00:05 … 24:00 SGT = D−1 16:05Z … D 16:00Z, tới mốc lớn nhất đã có
      slot AS (
        SELECT qd.d, s.range AS t FROM qd, LATERAL range(CAST(qd.d AS TIMESTAMP) - INTERVAL 8 HOUR + INTERVAL 5 MINUTE,
                                                      CAST(qd.d AS TIMESTAMP) + INTERVAL 16 HOUR + INTERVAL 1 SECOND,
                                                      INTERVAL 5 MINUTE) s
        WHERE s.range <= (SELECT max(t) FROM s5)),
      grid AS (
        SELECT a.station_id, a.d, sl.t, (o.t IS NULL) AS miss FROM act a JOIN slot sl USING (d)
        LEFT JOIN s5 o ON o.station_id = a.station_id AND o.t = sl.t),
      isl AS (
        SELECT *, row_number() OVER (PARTITION BY station_id, d ORDER BY t)
                - row_number() OVER (PARTITION BY station_id, d, miss ORDER BY t) AS grp FROM grid),
      g AS (
        SELECT station_id, d, min(t) AS ws, max(t) AS we, count(*) AS slots FROM isl WHERE miss
        GROUP BY station_id, d, grp HAVING count(*) > {GAP_S // 300}),
      gc AS (
        SELECT g.station_id, g.d, g.ws, g.we, g.slots, count(DISTINCT o.station_id) AS n_other
        FROM g LEFT JOIN s5 o ON o.station_id <> g.station_id AND o.t BETWEEN g.ws AND g.we
        GROUP BY ALL),
      gap AS (
        SELECT gc.station_id, 'gap', ws, we, slots * 5.0, n_other FROM gc JOIN nday n USING (d)
        WHERE n_other >= {GAP_COVERAGE} * greatest(n_day - 1, 1)),
      pairs AS (
        SELECT a.station_id, b.station_id AS nb_id FROM st a JOIN st b ON a.station_id <> b.station_id
        WHERE 2 * 6371.0 * asin(sqrt(pow(sin(radians(b.lat - a.lat) / 2), 2)
              + cos(radians(a.lat)) * cos(radians(b.lat)) * pow(sin(radians(b.lon - a.lon) / 2), 2))) <= {SPATIAL_KM}),
      spatial AS (
        SELECT s.station_id, 'spatial', s.h - INTERVAL 8 HOUR, s.h - INTERVAL 7 HOUR, s.rain_mm, count(*)
        FROM sh s JOIN pairs p ON p.station_id = s.station_id JOIN sh nb ON nb.station_id = p.nb_id AND nb.h = s.h
        WHERE s.rain_mm >= {SPATIAL_MM} GROUP BY s.station_id, s.h, s.rain_mm
        HAVING count(*) >= {SPATIAL_MIN_NB} AND max(nb.rain_mm) = 0),
      allq AS (SELECT * FROM stuck UNION ALL SELECT * FROM spike UNION ALL SELECT * FROM gap UNION ALL SELECT * FROM spatial)
      SELECT station_id, chk, ws, we, round(v, 3), n FROM allq
      WHERE {sgt_day.format(c='ws')} BETWEEN DATE '{d0}' AND DATE '{d1}'""").fetchall()

    dt = DeltaTable(str(data / "delta/silver/obs_qc"))
    tbl = dt.to_pyarrow_table(filters=[("qc_day_sgt", ">=", d0), ("qc_day_sgt", "<=", d1)])
    got = {(r["station_id"], r["check"], r["window_start"].replace(tzinfo=None)):
           (r["window_end"].replace(tzinfo=None), r["value"], r["n"]) for r in tbl.to_pylist()}
    exp = {(s, c, ws): (we, v, n) for s, c, ws, we, v, n in expected}
    fails = 0

    def check(ok, what, info):
        nonlocal fails
        fails += not ok
        print(f"{'PASS' if ok else 'FAIL'}  {what}  — {info}")

    for c in ("stuck", "spike", "gap", "spatial"):
        e = {k: v for k, v in exp.items() if k[1] == c}
        g = {k: v for k, v in got.items() if k[1] == c}
        only_e, only_g = sorted(e.keys() - g.keys()), sorted(g.keys() - e.keys())
        check(not only_e and not only_g, f"{c}: cùng tập khóa",
              f"streaming {len(g)}, tính lại {len(e)}; thiếu {only_e[:3]}, thừa {only_g[:3]}")
        diff = [k for k in e.keys() & g.keys()
                if e[k][0] != g[k][0] or abs((e[k][1] or 0) - (g[k][1] or 0)) > 1e-6 or e[k][2] != g[k][2]]
        check(not diff, f"{c}: window_end, value, n khớp", f"lệch {len(diff)}: {[(k, e[k], g[k]) for k in diff[:2]]}")
    print(f"Tổng: {'FAIL' if fails else 'tất cả PASS'} ({fails} FAIL)")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
