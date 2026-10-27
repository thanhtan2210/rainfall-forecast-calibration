"""Kiểm chứng: bảng ngày do streaming (Delta) tạo ra khớp bảng gold do batch (DuckDB) tạo ra.

So `data/delta/gold/obs_rain_daily` (Spark Structured Streaming) với `data/gold/obs_rain_daily` (scripts/transform_obs_rain.py)
trên các ngày SGT trong [--start, --end], theo từng (station_id, day_sgt):
  - cùng tập khóa (không thiếu / thừa dòng ở bên nào);
  - |rain_mm_stream − rain_mm_batch| < --tol (mặc định 0,01 mm); n_readings bằng nhau; is_label_valid bằng nhau.
Kèm các kiểm phụ: silver 5 phút không trùng khóa và có số dòng bằng bảng silver batch cùng khoảng; số dòng bronze;
silver giờ khớp silver giờ batch.

Cần replay đủ phân vùng bronze: ngày SGT D cần mốc 24:00 nằm ở phân vùng D+1, nên replay `--end` = ngày cuối + 1
(scripts/replay_to_kafka.py). Bản ghi dư ở hai đầu (ngày --start − 1 chỉ có mốc 24:00, ngày --end + 1 chỉ có vài mốc) nằm
ngoài khoảng so sánh.

  .venv/Scripts/python scripts/verify_streaming_vs_gold.py --start 2026-09-01 --end 2026-09-30
  .venv/Scripts/python scripts/verify_streaming_vs_gold.py --check-normalize 2026-09-15   # normalize live == replay
Thoát với mã 1 nếu có FAIL.
"""
import argparse
import importlib.util
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import duckdb
from deltalake import DeltaTable

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
results: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    results.append((name, bool(ok), detail))
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"  — {detail}" if detail else ""), flush=True)


def check_normalize(day: str) -> None:
    """normalize_nea_page (live) và normalize_day (replay) phải cho cùng bản ghi từ cùng response thô."""
    from kafka_common import normalize_nea_page
    spec = importlib.util.spec_from_file_location("nea_backfill", ROOT / "scripts/backfill_nea_rainfall.py")
    nb = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(nb)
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


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--start")
    ap.add_argument("--end")
    ap.add_argument("--tol", type=float, default=0.01)
    ap.add_argument("--data-dir", default=str(ROOT / "data"))
    ap.add_argument("--check-normalize", metavar="YYYY-MM-DD")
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
