"""Kiểm chứng logic cảnh báo mưa lớn (AlertEngine của scripts/alert_heavy_rain.py) bằng bản tính lại ĐỘC LẬP bằng DuckDB SQL.

Cùng bronze NEA [--start, --end], cùng config/alerts.json:
  - engine: đưa bản ghi theo thứ tự event_time qua AlertEngine (đường --from-bronze);
  - SQL: đợt mưa = mốc có mưa đầu tiên sau > dry_gap_min phút khô (window function), tổng cuộn bằng
    RANGE BETWEEN INTERVAL (window − 5) MINUTE PRECEDING, cảnh báo = mốc đầu tiên của đợt có tổng ≥ ngưỡng.
So theo khóa (station_id, level, episode_start): cùng tập khóa; event_time và rain_mm khớp. Kèm: serving.alert của consumer
live phải là tập con của kết quả engine trên cùng khoảng (nếu có RF_PG_DSN và --check-db).

  python scripts/verify_alerts.py --start 2026-09-01 --end 2026-11-22 [--check-db]
Thoát mã 1 nếu có FAIL.
"""
import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from alert_heavy_rain import AlertEngine  # noqa: E402

UTC = timezone.utc


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--start", required=True)
    ap.add_argument("--end", required=True)
    ap.add_argument("--data-dir", default=str(ROOT / "data"))
    ap.add_argument("--config", default=str(ROOT / "config/alerts.json"))
    ap.add_argument("--check-db", action="store_true")
    args = ap.parse_args()
    cfg = json.loads(Path(args.config).read_text(encoding="utf-8"))
    con = duckdb.connect()
    bronze = (Path(args.data_dir) / "bronze/obs_rain").as_posix()
    con.execute(f"""CREATE TABLE r AS SELECT station_id, CAST(event_time AT TIME ZONE 'UTC' AS TIMESTAMP) AS t, value_mm AS v
        FROM read_parquet('{bronze}/event_date_sgt=*/part-0000.parquet', hive_partitioning=true)
        WHERE event_date_sgt BETWEEN DATE '{args.start}' AND DATE '{args.end}' AND value_mm IS NOT NULL""")

    # 1. engine (cùng thứ tự với run_bronze)
    eng = AlertEngine(cfg)
    got = {}
    for st, t, v in con.execute("SELECT station_id, t, v FROM r ORDER BY t, station_id").fetchall():
        ts = t.replace(tzinfo=UTC)
        for a in eng.process(st, ts, v, now=ts):
            got[(st, a["level"], a["episode_start"].replace(tzinfo=None))] = (a["event_time"].replace(tzinfo=None), a["rain_mm"])

    # 2. SQL độc lập
    exp = {}
    gap = cfg["dry_gap_min"]
    for lv in cfg["levels"]:
        rows = con.execute(f"""
          WITH w AS (
            SELECT *, max(CASE WHEN v > 0 THEN t END) OVER (PARTITION BY station_id ORDER BY t
                       ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING) AS prev_wet FROM r),
          s AS (
            SELECT *, (v > 0 AND (prev_wet IS NULL OR t - prev_wet > INTERVAL {gap} MINUTE)) AS is_start FROM w),
          e AS (
            SELECT *, sum(is_start::INT) OVER (PARTITION BY station_id ORDER BY t ROWS UNBOUNDED PRECEDING) AS ep,
                   round(sum(v) OVER (PARTITION BY station_id ORDER BY t
                         RANGE BETWEEN INTERVAL {lv['window_min'] - 5} MINUTE PRECEDING AND CURRENT ROW), 3) AS tot FROM s),
          f AS (SELECT *, min(CASE WHEN is_start THEN t END) OVER (PARTITION BY station_id, ep) AS ep_start FROM e WHERE ep > 0)
          SELECT station_id, ep_start, min(t), arg_min(tot, t) FROM f WHERE tot >= {lv['threshold_mm']}
          GROUP BY station_id, ep_start""").fetchall()
        for st, ep, t, tot in rows:
            exp[(st, lv["level"], ep)] = (t, tot)

    fails = 0

    def check(ok, what, info):
        nonlocal fails
        fails += not ok
        print(f"{'PASS' if ok else 'FAIL'}  {what}  — {info}")

    for level in [lv["level"] for lv in cfg["levels"]]:
        e = {k: v for k, v in exp.items() if k[1] == level}
        g = {k: v for k, v in got.items() if k[1] == level}
        check(e.keys() == g.keys(), f"{level}: cùng tập khóa (trạm, mức, đợt)",
              f"engine {len(g)}, SQL {len(e)}; thiếu {sorted(e.keys() - g.keys())[:3]}, thừa {sorted(g.keys() - e.keys())[:3]}")
        diff = [k for k in e.keys() & g.keys() if e[k][0] != g[k][0] or abs(e[k][1] - g[k][1]) > 1e-6]
        check(not diff, f"{level}: event_time, rain_mm khớp", f"lệch {len(diff)}: {[(k, e[k], g[k]) for k in diff[:2]]}")
    if args.check_db:
        import psycopg
        with psycopg.connect(os.environ["RF_PG_DSN"]) as db:
            db.execute("SET TIME ZONE 'UTC'")
            live = {(s, lv, ep.replace(tzinfo=None)): (t.replace(tzinfo=None), mm) for s, lv, ep, t, mm in db.execute(
                "SELECT station_id, level, episode_start, event_time, rain_mm FROM serving.alert "
                "WHERE event_time >= %s AND event_time < %s::date + 1",
                (datetime.fromisoformat(args.start), args.end)).fetchall()}
        extra = sorted(live.keys() - got.keys())
        check(not extra, "serving.alert (consumer) ⊆ engine trên bronze", f"{len(live)} cảnh báo trong DB; ngoài engine: {extra[:3]}")
    print(f"Tổng: {'FAIL' if fails else 'tất cả PASS'} ({fails} FAIL)")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
