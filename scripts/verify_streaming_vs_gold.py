"""Kiểm chứng: bảng ngày do streaming (Delta) tạo ra khớp bảng gold do batch (DuckDB) tạo ra.

So `data/delta/gold/obs_rain_daily` (Spark Structured Streaming) với `data/gold/obs_rain_daily` (scripts/transform_obs_rain.py)
trên các ngày SGT trong [--start, --end], theo từng (station_id, day_sgt):
  - cùng tập khóa (không thiếu / thừa dòng ở bên nào);
  - |rain_mm_stream − rain_mm_batch| < --tol (mặc định 0,01 mm); n_readings bằng nhau; is_label_valid bằng nhau.
Kèm các kiểm phụ: silver 5 phút không trùng khóa và có số dòng bằng bảng silver batch cùng khoảng; số dòng bronze;
silver giờ khớp silver giờ batch.

Luồng dự báo (bỏ qua bằng --skip-fcst; --skip-obs bỏ phần quan trắc): `data/delta/{silver/fcst_nwp_hourly,gold/fcst_nwp_daily}`
(scripts/streaming_fcst_nwp.py) so với `data/{silver,gold}/...` (scripts/transform_fcst_nwp.py), phải khớp HOÀN TOÀN:
  - silver (giờ hiệu lực trong ngày mục tiêu [--start, --end]): cùng tập khóa (model, cell_id, variable, init_time, event_time),
    cùng value, previous_day, lead_h, issue_time;
  - gold (target_day_sgt trong [--start, --end]): cùng tập khóa (model, cell_id, issue_time, target_day_sgt, selection), cùng
    lead_d, issue_date_sgt, n_hours, is_complete, rain_mm (cả NULL), min/max_init_time, max_issue_time, n_inits;
    và max_issue_time ≤ issue_time (chống leakage).

Cần replay đủ phân vùng bronze: ngày SGT D cần mốc 24:00 nằm ở phân vùng D+1, nên replay `--end` = ngày cuối + 1
(scripts/replay_to_kafka.py). Bản ghi dư ở hai đầu (ngày --start − 1 chỉ có mốc 24:00, ngày --end + 1 chỉ có vài mốc) nằm
ngoài khoảng so sánh.

Phần dự báo chỉ so được những ngày mục tiêu CHƯA có bản ghi live (collect_openmeteo_live.py, init_time_method = single_run):
batch (transform_fcst_nwp.py) chỉ đọc Previous Runs, còn silver streaming nhận thêm single run và xếp hạng nó cao hơn
(mục 2.6), nên silver lệch có chủ đích từ khi collector live chạy (trên server: ngày mục tiêu ≥ 2026-11-20). gold parity
không bị ảnh hưởng (prev_runs_visible = false cho bản ghi live).

  .venv/Scripts/python scripts/verify_streaming_vs_gold.py --start 2026-09-01 --end 2026-09-30
  .venv/Scripts/python scripts/verify_streaming_vs_gold.py --start 2026-09-01 --end 2026-09-30 --skip-obs  # chỉ dự báo
  .venv/Scripts/python scripts/verify_streaming_vs_gold.py --check-normalize 2026-09-15   # normalize live == replay
Thoát với mã 1 nếu có FAIL.
"""
import argparse
import io
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import duckdb
from deltalake import DeltaTable

from script_utils import load_script

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
results: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    results.append((name, bool(ok), detail))
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"  — {detail}" if detail else ""), flush=True)


def check_normalize(day: str) -> None:
    """normalize_nea_page (live) và normalize_day (replay) phải cho cùng bản ghi từ cùng response thô."""
    from kafka_common import normalize_nea_page
    nb = load_script("nea_backfill", ROOT / "scripts/backfill_nea_rainfall.py")
    day_dir = ROOT / f"data/raw/nea/rainfall/date={day}"
    ingest = datetime(2026, 1, 1, tzinfo=timezone.utc)
    obs, _, _ = nb.normalize_day(day_dir, ingest.isoformat())
    batch = {(r["station_id"], r["event_time"], r["value_mm"]) for r in obs.to_pylist()}
    live = set()
    for pf in sorted(day_dir.glob("page-*.json")):
        msgs, _ = normalize_nea_page(json.loads(pf.read_text(encoding="utf-8")), pf.stem, ingest, "live")
        for m in msgs:
            live.add((m["station_id"], datetime.fromisoformat(m["event_time"]).astimezone(timezone.utc), m["value_mm"]))
    check(f"normalize live == replay ({day})", live == batch, f"{len(live):,} và {len(batch):,} bản ghi, "
          f"chỉ ở live {len(live - batch)}, chỉ ở batch {len(batch - live)}")


FCST_GOLD_COLS = ["lead_d", "issue_date_sgt", "n_hours", "is_complete", "rain_mm", "min_init_time", "max_init_time",
                  "max_issue_time", "n_inits"]


def compare_fcst(data: Path, start: str, end: str) -> None:
    con = duckdb.connect()   # connection riêng: DuckDB 2.0 chặn câu lệnh mới khi còn kết quả fetchone() chưa đọc hết
    con.execute("SET TimeZone='UTC'")
    rng = f"BETWEEN DATE '{start}' AND DATE '{end}'"
    tday = "CAST(CAST(event_time AS TIMESTAMP) + INTERVAL 8 HOUR - INTERVAL 1 HOUR AS DATE)"
    for name, sub in (("fsd", "silver/fcst_nwp_hourly"), ("fgd", "gold/fcst_nwp_daily")):
        con.register(f"{name}_arrow", DeltaTable(str(data / "delta" / sub)).to_pyarrow_table())
    con.execute(f"CREATE VIEW fss AS SELECT * FROM fsd_arrow WHERE target_day_sgt {rng}")
    con.execute(f"""CREATE VIEW fsb AS SELECT * FROM read_parquet('{(data / 'silver/fcst_nwp_hourly').as_posix()}/model=*/event_month=*/part-*.parquet',
                    hive_partitioning=true) WHERE {tday} {rng}""")
    con.execute(f"CREATE VIEW fgs AS SELECT * FROM fgd_arrow WHERE selection = 'parity' AND target_day_sgt {rng}")
    con.execute(f"""CREATE VIEW fgb AS SELECT * FROM read_parquet('{(data / 'gold/fcst_nwp_daily').as_posix()}/model=*/issue_month=*/part-*.parquet',
                    hive_partitioning=true) WHERE target_day_sgt {rng}""")

    sk = "model, cell_id, variable, init_time, event_time"
    ns, nb = (con.execute(f"SELECT count(*) FROM {v}").fetchone()[0] for v in ("fss", "fsb"))
    dup = con.execute(f"SELECT count(*) FROM (SELECT {sk} FROM fss GROUP BY ALL HAVING count(*) > 1)").fetchone()[0]
    only_s, only_b = (con.execute(f"SELECT count(*) FROM (SELECT {sk} FROM {a} EXCEPT SELECT {sk} FROM {b})").fetchone()[0]
                      for a, b in (("fss", "fsb"), ("fsb", "fss")))
    check("dự báo silver: cùng tập khóa (model, cell_id, variable, init_time, event_time)",
          ns > 0 and dup == 0 and only_s == 0 and only_b == 0,
          f"streaming {ns:,}, batch {nb:,}; trùng {dup}, chỉ ở streaming {only_s}, chỉ ở batch {only_b}")
    bad = con.execute(f"""SELECT count_if(s.value IS DISTINCT FROM b.value), count_if(s.previous_day IS DISTINCT FROM b.previous_day),
                                 count_if(s.lead_h IS DISTINCT FROM b.lead_h), count_if(s.issue_time IS DISTINCT FROM b.issue_time)
                          FROM fss s JOIN fsb b USING ({sk})""").fetchone()
    check("dự báo silver: cùng value, previous_day, lead_h, issue_time", not any(bad),
          f"lệch value {bad[0]}, previous_day {bad[1]}, lead_h {bad[2]}, issue_time {bad[3]}")

    gk = "model, cell_id, issue_time, target_day_sgt, selection"
    ns, nb = (con.execute(f"SELECT count(*) FROM {v}").fetchone()[0] for v in ("fgs", "fgb"))
    dup = con.execute(f"SELECT count(*) FROM (SELECT {gk} FROM fgs GROUP BY ALL HAVING count(*) > 1)").fetchone()[0]
    only_s, only_b = (con.execute(f"SELECT count(*) FROM (SELECT {gk} FROM {a} EXCEPT SELECT {gk} FROM {b})").fetchone()[0]
                      for a, b in (("fgs", "fgb"), ("fgb", "fgs")))
    check("dự báo gold: cùng tập khóa (model, cell_id, issue_time, target_day_sgt, selection)",
          ns > 0 and dup == 0 and only_s == 0 and only_b == 0,
          f"streaming {ns:,}, batch {nb:,}; trùng {dup}, chỉ ở streaming {only_s}, chỉ ở batch {only_b}")
    diffs = con.execute("SELECT " + ", ".join(f"count_if(s.{c} IS DISTINCT FROM b.{c})" for c in FCST_GOLD_COLS)
                        + f", max(abs(s.rain_mm - b.rain_mm)), count(*), count_if(s.is_complete) FROM fgs s JOIN fgb b USING ({gk})").fetchone()
    per = dict(zip(FCST_GOLD_COLS, diffs[:len(FCST_GOLD_COLS)]))
    check("dự báo gold: mọi cột giống hệt (rain_mm kể cả NULL, n_hours, init/issue, n_inits)", not any(per.values()),
          f"{diffs[-2]:,} hàng, đủ 24 giờ {diffs[-1]:,}; lệch lớn nhất rain_mm {diffs[-3]} mm; "
          + ", ".join(f"{c} {n}" for c, n in per.items() if n) if any(per.values()) else
          f"{diffs[-2]:,} hàng, đủ 24 giờ {diffs[-1]:,}; lệch lớn nhất rain_mm {diffs[-3]} mm")
    if any(per.values()):
        print("  ví dụ lệch:", con.execute(f"""SELECT model, cell_id, CAST(target_day_sgt AS VARCHAR), s.lead_d, s.rain_mm, b.rain_mm,
                   s.n_hours, b.n_hours FROM fgs s JOIN fgb b USING ({gk})
                   WHERE {' OR '.join(f's.{c} IS DISTINCT FROM b.{c}' for c in FCST_GOLD_COLS)} LIMIT 5""").fetchall())
    leak = con.execute("SELECT count_if(max_issue_time > issue_time) FROM fgs").fetchone()[0]
    check("dự báo gold streaming: max_issue_time ≤ issue_time", leak == 0, f"{leak} hàng vi phạm")
    nbz = DeltaTable(str(data / "delta/bronze/fcst_nwp")).to_pyarrow_table(columns=["cell_id"]).num_rows
    print(f"(thông tin) bronze dự báo Delta: {nbz:,} dòng; silver revision_count > 0: "
          f"{con.execute('SELECT count_if(revision_count > 0) FROM fsd_arrow').fetchone()[0]}", flush=True)


def main() -> None:
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--start")
    ap.add_argument("--end")
    ap.add_argument("--tol", type=float, default=0.01)
    ap.add_argument("--data-dir", default=str(ROOT / "data"))
    ap.add_argument("--check-normalize", metavar="YYYY-MM-DD")
    ap.add_argument("--skip-obs", action="store_true", help="bỏ phần quan trắc (obs.rain)")
    ap.add_argument("--skip-fcst", action="store_true", help="bỏ phần dự báo (fcst.nwp)")
    args = ap.parse_args()
    if args.check_normalize:
        check_normalize(args.check_normalize)
        sys.exit(0 if all(ok for _, ok, _ in results) else 1)
    if not (args.start and args.end):
        ap.error("cần --start và --end")
    data = Path(args.data_dir)
    con = duckdb.connect()
    con.execute("SET TimeZone='UTC'")
    rng = f"BETWEEN DATE '{args.start}' AND DATE '{args.end}'"

    n_s = n_b = None
    if not args.skip_obs:
        def delta_view(name, path):
            con.register(f"{name}_arrow", DeltaTable(str(path)).to_pyarrow_table())
            con.execute(f"CREATE VIEW {name} AS SELECT * FROM {name}_arrow")

        delta_view("sd", data / "delta/gold/obs_rain_daily")
        delta_view("s5", data / "delta/silver/obs_rain_5min")
        delta_view("sh", data / "delta/silver/obs_rain_hourly")
        con.execute(f"""CREATE VIEW bd AS SELECT * FROM read_parquet('{(data / 'gold/obs_rain_daily').as_posix()}/month=*/part-*.parquet',
                        hive_partitioning=true) WHERE day_sgt {rng}""")
        con.execute(f"""CREATE VIEW b5 AS SELECT * FROM read_parquet('{(data / 'silver/obs_rain_5min').as_posix()}/event_date_sgt=*/part-*.parquet',
                        hive_partitioning=true) WHERE day_sgt {rng}""")
        con.execute(f"""CREATE VIEW bh AS SELECT * FROM read_parquet('{(data / 'silver/obs_rain_hourly').as_posix()}/hour_date_sgt=*/part-*.parquet',
                        hive_partitioning=true) WHERE hour_date_sgt {rng}""")
        con.execute(f"CREATE VIEW sdr AS SELECT * FROM sd WHERE day_sgt {rng}")

        n_s, n_b = (con.execute(f"SELECT count(*) FROM {v}").fetchone()[0] for v in ("sdr", "bd"))
        check("có dữ liệu ở cả hai phía", n_s > 0 and n_b > 0, f"streaming {n_s:,} (trạm, ngày); batch {n_b:,}")
        only_s = con.execute("SELECT count(*) FROM sdr s WHERE NOT EXISTS (SELECT 1 FROM bd b WHERE b.station_id = s.station_id AND b.day_sgt = s.day_sgt)").fetchone()[0]
        only_b = con.execute("SELECT count(*) FROM bd b WHERE NOT EXISTS (SELECT 1 FROM sdr s WHERE b.station_id = s.station_id AND b.day_sgt = s.day_sgt)").fetchone()[0]
        check("cùng tập khóa (trạm, ngày)", only_s == 0 and only_b == 0, f"chỉ ở streaming {only_s}, chỉ ở batch {only_b}")
        bad_rain, bad_n, bad_lv, maxdiff, joined = con.execute(f"""
            SELECT count_if(abs(s.rain_mm - b.rain_mm) >= {args.tol} OR (s.rain_mm IS NULL) <> (b.rain_mm IS NULL)),
                   count_if(s.n_readings <> b.n_readings), count_if(s.is_label_valid <> b.is_label_valid),
                   max(abs(s.rain_mm - b.rain_mm)), count(*)
            FROM sdr s JOIN bd b USING (station_id, day_sgt)""").fetchone()
        check(f"rain_mm lệch < {args.tol} mm", bad_rain == 0, f"{bad_rain} (trạm, ngày) lệch trên {joined:,}; lệch lớn nhất {maxdiff} mm")
        check("n_readings bằng nhau", bad_n == 0, f"{bad_n} (trạm, ngày) khác")
        check("is_label_valid bằng nhau", bad_lv == 0, f"{bad_lv} (trạm, ngày) khác; hợp lệ streaming "
              f"{con.execute('SELECT count_if(is_label_valid) FROM sdr').fetchone()[0]:,}, batch "
              f"{con.execute('SELECT count_if(is_label_valid) FROM bd').fetchone()[0]:,}")
        if bad_rain or bad_n or bad_lv:
            print("  ví dụ lệch:", con.execute(f"""
                SELECT station_id, CAST(day_sgt AS VARCHAR), s.rain_mm, b.rain_mm, s.n_readings, b.n_readings
                FROM sdr s JOIN bd b USING (station_id, day_sgt)
                WHERE abs(s.rain_mm - b.rain_mm) >= {args.tol} OR s.n_readings <> b.n_readings LIMIT 5""").fetchall())

        dup = con.execute(f"SELECT count(*) FROM (SELECT station_id, event_time FROM s5 WHERE day_sgt {rng} "
                          "GROUP BY 1, 2 HAVING count(*) > 1)").fetchone()[0]
        check("silver 5 phút không trùng khóa (station_id, event_time)", dup == 0, f"{dup} khóa trùng")
        c5s = con.execute(f"SELECT count(*) FROM s5 WHERE day_sgt {rng}").fetchone()[0]
        c5b = con.execute("SELECT count(*) FROM b5").fetchone()[0]
        check("số dòng silver 5 phút bằng batch", c5s == c5b, f"streaming {c5s:,}; batch {c5b:,}")
        bad_h, jh = con.execute(f"""
            SELECT count_if(abs(s.rain_mm - b.rain_mm) >= {args.tol} OR s.n_readings <> b.n_readings), count(*)
            FROM (SELECT * FROM sh WHERE hour_date_sgt {rng}) s JOIN bh b USING (station_id, hour_start_sgt)""").fetchone()
        nsh = con.execute(f"SELECT count(*) FROM sh WHERE hour_date_sgt {rng}").fetchone()[0]
        nbh = con.execute("SELECT count(*) FROM bh").fetchone()[0]
        check("silver giờ khớp batch", bad_h == 0 and nsh == nbh, f"streaming {nsh:,} giờ, batch {nbh:,}; {bad_h} giờ lệch trên {jh:,}")
        nb_bronze = DeltaTable(str(data / "delta/bronze/obs_rain")).to_pyarrow_table(columns=["station_id"]).num_rows
        print(f"(thông tin) bronze Delta: {nb_bronze:,} dòng; revision_count > 0 ở silver 5 phút: "
              f"{con.execute('SELECT count_if(revision_count > 0) FROM s5').fetchone()[0]}")
    if not args.skip_fcst:
        compare_fcst(data, args.start, args.end)
    ok = all(r[1] for r in results)
    print(f"\nTổng: {sum(r[1] for r in results)} PASS, {sum(not r[1] for r in results)} FAIL")
    out = data / "interim/streaming_verify.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"range": [args.start, args.end], "tol": args.tol, "keys_stream": n_s, "keys_batch": n_b,
                               "checks": [{"name": n, "pass": k, "detail": d} for n, k, d in results]},
                              ensure_ascii=False, indent=1), encoding="utf-8")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
