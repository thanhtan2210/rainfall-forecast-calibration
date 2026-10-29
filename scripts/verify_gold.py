"""Kiểm thử bronze → silver → gold bằng cách tính lại độc lập (Python thuần, không dùng SQL của bước biến đổi).

  1. Chống leakage: mọi hàng gold.fcst_nwp_daily có max_issue_time ≤ issue_time; mọi hàng training_set có
     fcst_max_issue_time ≤ issue_time, giờ quan trắc cuối ≤ obs_cutoff, target_day > ngày phát hành.
  2. Khóa duy nhất ở silver/gold; bronze init_time khớp quy tắc B (import từ backfill_openmeteo_previous_runs).
  3. Đối chiếu tay (ngẫu nhiên có hạt giống, in cả hai phía):
       - gold.obs_rain_daily vs tổng tính lại từ JSON thô của NEA (ngày D + mốc 24:00 từ ngày D+1);
       - gold.fcst_nwp_daily vs tổng tính lại từ bronze Parquet (pyarrow);
       - gold.training_set: nhãn, cột dự báo, feature quan trắc tính lại từ nguồn thô.
  4. In tỷ lệ ngày mục tiêu đủ 24 giờ theo hạn (hạn nào dựng được từ Previous Runs).

  .venv/Scripts/python scripts/verify_gold.py [--seed 7]
"""
import argparse
import importlib.util
import json
import random
import sys
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import duckdb
import pyarrow.dataset as ds

ROOT = Path(__file__).resolve().parents[1]
SGT = timezone(timedelta(hours=8))
UTC = timezone.utc
MODELS = ["ecmwf_ifs025", "gfs_seamless", "gem_global", "jma_seamless", "ecmwf_aifs025_single"]
results: list[tuple[bool, str]] = []


def check(ok: bool, msg: str) -> None:
    results.append((ok, msg))
    print(("PASS " if ok else "FAIL ") + msg, flush=True)


def load_backfill_module():
    spec = importlib.util.spec_from_file_location("om_backfill", ROOT / "scripts/backfill_openmeteo_previous_runs.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ---------- đọc NEA thô -----------------------------------------------------------------------
_raw_cache: dict[date, dict[tuple[str, datetime], float | None]] = {}


def raw_slots(raw_dir: Path, day: date) -> dict[tuple[str, datetime], float | None]:
    """Mọi (trạm, event_time UTC) → giá trị từ JSON thô của ngày API `day`."""
    if day not in _raw_cache:
        out = {}
        for pf in sorted((raw_dir / f"date={day}").glob("page-*.json")):
            for r in json.loads(pf.read_text(encoding="utf-8"))["data"]["readings"]:
                t = datetime.fromisoformat(r["timestamp"]).astimezone(UTC)
                for d in r["data"]:
                    out[(d["stationId"], t)] = d["value"]
        _raw_cache[day] = out
    return _raw_cache[day]


def raw_daily(raw_dir: Path, station: str, day: date) -> tuple[float, int]:
    """Tổng mưa và số mốc của ngày SGT `day`: mốc có (event_time − 5 phút) thuộc ngày đó (event_time = cuối khoảng)."""
    total, n = 0.0, 0
    for src in (day, day + timedelta(days=1)):
        for (sid, t), v in raw_slots(raw_dir, src).items():
            if sid == station and v is not None and (t.astimezone(SGT) - timedelta(minutes=5)).date() == day:
                total += v
                n += 1
    return round(total, 3), n


def raw_window_sum(raw_dir: Path, station: str, end_sgt: datetime, hours: int) -> tuple[float, int]:
    """Tổng mưa các mốc 5 phút có event_time ∈ (end − hours, end]; trả (tổng, số mốc)."""
    lo = end_sgt - timedelta(hours=hours)
    total, n = 0.0, 0
    for d in {(lo + timedelta(days=i)).date() for i in range(hours // 24 + 2)} | {end_sgt.date()}:
        if not (raw_dir / f"date={d}").exists():
            continue
        for (sid, t), v in raw_slots(raw_dir, d).items():
            ts = t.astimezone(SGT)
            if sid == station and v is not None and lo < ts <= end_sgt:
                total += v
                n += 1
    return round(total, 3), n


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-dir", default=str(ROOT / "data"))
    ap.add_argument("--raw-dir", default=str(ROOT / "data/raw/nea/rainfall"))
    ap.add_argument("--seed", type=int, default=7)
    args = ap.parse_args()
    data, raw_dir = Path(args.data_dir), Path(args.raw_dir)
    rnd = random.Random(args.seed)
    con = duckdb.connect()
    con.execute("SET TimeZone='UTC'")
    P = lambda sub, glob: f"{(data / sub).as_posix()}/{glob}"  # noqa: E731
    con.execute(f"CREATE VIEW fd AS SELECT * FROM read_parquet('{P('gold/fcst_nwp_daily', 'model=*/issue_month=*/part-*.parquet')}', hive_partitioning=true)")
    con.execute(f"CREATE VIEW ts AS SELECT * FROM read_parquet('{P('gold/training_set', 'issue_month=*/part-*.parquet')}', hive_partitioning=true)")
    con.execute(f"CREATE VIEW od AS SELECT * FROM read_parquet('{P('gold/obs_rain_daily', 'month=*/part-*.parquet')}', hive_partitioning=true)")
    con.execute(f"CREATE VIEW s5 AS SELECT * FROM read_parquet('{P('silver/obs_rain_5min', 'event_date_sgt=*/part-*.parquet')}', hive_partitioning=true)")
    con.execute(f"CREATE VIEW sh AS SELECT * FROM read_parquet('{P('silver/obs_rain_hourly', 'hour_date_sgt=*/part-*.parquet')}', hive_partitioning=true)")
    con.execute(f"CREATE VIEW sf AS SELECT * FROM read_parquet('{P('silver/fcst_nwp_hourly', 'model=*/event_month=*/part-*.parquet')}', hive_partitioning=true)")
    q = lambda sql: con.execute(sql).fetchall()  # noqa: E731

    print("== 1. Chống leakage ==")
    n = q("SELECT count(*) FROM fd")[0][0]
    bad = q("SELECT count(*) FROM fd WHERE max_issue_time > issue_time")[0][0]
    check(bad == 0, f"gold.fcst_nwp_daily: {bad} / {n:,} hàng có max_issue_time > issue_time")
    n = q("SELECT count(*) FROM ts")[0][0]
    bad = q("SELECT count(*) FROM ts WHERE fcst_max_issue_time > issue_time")[0][0]
    check(bad == 0, f"training_set: {bad} / {n:,} hàng có fcst_max_issue_time > issue_time")
    bad = q("""SELECT count(*) FROM ts WHERE obs_last_hour_end_sgt >
               CAST(issue_date_sgt AS TIMESTAMP) + INTERVAL 8 HOUR - INTERVAL 10 MINUTE""")[0][0]
    check(bad == 0, f"training_set: {bad} hàng có giờ quan trắc cuối kết thúc sau obs_cutoff (issue_time − 10 phút)")
    bad = q("SELECT count(*) FROM ts WHERE target_day_sgt <= issue_date_sgt OR lead_d < 1 OR lead_d > 7")[0][0]
    check(bad == 0, f"training_set: {bad} hàng có ngày mục tiêu không sau ngày phát hành")
    bad = q("SELECT count(*) FROM ts WHERE target_day_sgt - issue_date_sgt <> lead_d")[0][0]
    check(bad == 0, f"training_set: {bad} hàng có lead_d ≠ target_day − issue_date")
    bad = q("""SELECT count(*) FROM ts JOIN od ON ts.station_id = od.station_id AND ts.target_day_sgt = od.day_sgt
               WHERE NOT od.is_final OR NOT od.is_label_valid OR od.n_readings < 274""")[0][0]
    check(bad == 0, f"training_set: {bad} hàng có nhãn không final hoặc < 274 mốc")
    # Mọi bản ghi bronze được chọn đều có issue_time = init_time + 12 h và init_time + 12 h ≤ issue_time của hàng gold.
    bad = q("SELECT count(*) FROM sf WHERE issue_time <> init_time + INTERVAL 12 HOUR")[0][0]
    check(bad == 0, f"silver.fcst_nwp_hourly: {bad} hàng có issue_time ≠ init_time + 12 h")

    print("== 2. Khóa duy nhất / quy tắc B ==")
    for name, sql in [
        ("silver.obs_rain_5min (station_id, event_time)", "SELECT count(*) - count(DISTINCT (station_id, event_time)) FROM s5"),
        ("silver.obs_rain_hourly (station_id, hour_start_sgt)", "SELECT count(*) - count(DISTINCT (station_id, hour_start_sgt)) FROM sh"),
        ("gold.obs_rain_daily (station_id, day_sgt)", "SELECT count(*) - count(DISTINCT (station_id, day_sgt)) FROM od"),
        ("silver.fcst_nwp_hourly (model, cell_id, variable, init_time, event_time)",
         "SELECT count(*) - count(DISTINCT (model, cell_id, variable, init_time, event_time)) FROM sf"),
        ("gold.fcst_nwp_daily (model, cell_id, issue_time, target_day, selection)",
         "SELECT count(*) - count(DISTINCT (model, cell_id, issue_time, target_day_sgt, selection)) FROM fd"),
        ("gold.training_set (station_id, issue_time, lead_d)", "SELECT count(*) - count(DISTINCT (station_id, issue_time, lead_d)) FROM ts"),
    ]:
        d = q(sql)[0][0]
        check(d == 0, f"{name}: {d} khóa trùng")
    om = load_backfill_module()
    # CAST … AS TIMESTAMP (UTC trần) để khỏi cần pytz khi lấy kết quả ra Python
    sample = q("""SELECT model, CAST(event_time AS TIMESTAMP), previous_day, CAST(init_time AS TIMESTAMP), lead_h
                  FROM sf USING SAMPLE reservoir(3000 ROWS) REPEATABLE (%d)""" % args.seed)
    mism = [r for r in sample if om.init_time_rule_b(r[1].replace(tzinfo=UTC), r[2], r[0]) != r[3].replace(tzinfo=UTC)]
    check(not mism, f"init_time khớp quy tắc B trên {len(sample)} hàng silver ngẫu nhiên ({len(mism)} lệch)")

    print("== 3a. Đối chiếu gold.obs_rain_daily với JSON thô NEA ==")
    days = q("""SELECT station_id, day_sgt, rain_mm, n_readings, is_final, is_label_valid, completeness FROM od
                WHERE is_final AND day_sgt >= DATE '2024-01-26'""")
    have = [r for r in days if (raw_dir / f"date={r[1]}").exists() and (raw_dir / f"date={r[1] + timedelta(days=1)}").exists()]
    picks = rnd.sample(have, 4)
    low = sorted((r for r in have if 0 < r[3] < 288), key=lambda r: r[3])[:1]  # một ca thiếu mốc (nếu có)
    for r in picks + low:
        sid, d, rain, nr, fin, valid, comp = r
        t_rain, t_n = raw_daily(raw_dir, sid, d)
        check(abs(t_rain - rain) < 1e-6 and t_n == nr and valid == (nr >= 274),
              f"{sid} {d}: gold {rain} mm / {nr} mốc / valid={valid}  |  thô {t_rain} mm / {t_n} mốc")

    print("== 3b. Đối chiếu gold.fcst_nwp_daily với bronze Parquet (pyarrow) ==")
    fd_rows = q("""SELECT model, cell_id, issue_date_sgt, lead_d, target_day_sgt, rain_mm, n_hours,
                          CAST(max_issue_time AS TIMESTAMP), CAST(max_init_time AS TIMESTAMP)
                   FROM fd WHERE is_complete AND issue_date_sgt >= DATE '2024-02-10'
                   USING SAMPLE reservoir(6 ROWS) REPEATABLE (%d)""" % args.seed)
    incomplete = q("""SELECT model, cell_id, issue_date_sgt, lead_d, target_day_sgt, rain_mm, n_hours,
                             CAST(max_issue_time AS TIMESTAMP), CAST(max_init_time AS TIMESTAMP)
                      FROM fd WHERE NOT is_complete AND n_hours >= 15 AND issue_date_sgt >= DATE '2024-02-10' LIMIT 1""")
    for model, cell_id, idate, lead, tday, rain, nh, mis, mit in fd_rows + incomplete:
        lat, lon = (float(x) for x in cell_id.split("|")[1:3])
        dset = ds.dataset(str(data / "bronze/fcst_nwp" / f"model={model}"), format="parquet", partitioning="hive")
        v_lo = datetime.combine(tday - timedelta(days=1), datetime.min.time(), UTC) + timedelta(hours=16)
        v_hi = v_lo + timedelta(hours=24)
        tb = dset.to_table(filter=(ds.field("variable") == "precipitation") & (ds.field("event_time") > v_lo)
                           & (ds.field("event_time") <= v_hi) & (ds.field("cell_id") == cell_id))
        issue_ts = datetime.combine(idate, datetime.min.time(), UTC)
        best: dict[datetime, tuple[datetime, datetime, float]] = {}
        for ev, init, iss, val in zip(*(tb[c].to_pylist() for c in ("event_time", "init_time", "issue_time", "value"))):
            if iss <= issue_ts and (ev not in best or init > best[ev][0]):
                best[ev] = (init, iss, val)
        t_rain = round(sum(v[2] for v in best.values()), 3) if len(best) == 24 else None
        t_maxiss = max((v[1] for v in best.values()), default=None)
        ok = (t_rain == rain or (t_rain is not None and rain is not None and abs(t_rain - rain) < 1e-6)) and len(best) == nh \
            and (t_maxiss is None or t_maxiss <= issue_ts)
        check(ok, f"{model} {cell_id.split('|', 1)[1]} phát hành {idate} hạn {lead} → ngày {tday}: gold {rain} mm / {nh} giờ"
                  f"  |  tính lại {t_rain} mm / {len(best)} giờ, issue_time lớn nhất {t_maxiss:%m-%d %HZ} ≤ {issue_ts:%m-%d %HZ}")

    print("== 3c. Đối chiếu gold.training_set với nguồn thô ==")
    cmap = {(r[0], r[1]): r[2] for r in q(f"SELECT station_id, model, cell_id FROM read_parquet('{P('gold/station_cell_map', 'part-*.parquet')}')")}
    cols = ",".join(f"fcst_{m}_mm" for m in MODELS)
    rows = q(f"""SELECT station_id, issue_date_sgt, lead_d, target_day_sgt, rain_mm, label_n_readings, obs_rain_1h, obs_rain_24h,
                        obs_rain_168h, obs_hours_168h, {cols}
                 FROM ts WHERE issue_date_sgt >= DATE '2024-02-05'""")
    rows = [r for r in rows if all((raw_dir / f"date={r[1] - timedelta(days=k)}").exists() for k in range(0, 8))]
    seen_leads, picks = set(), []
    for r in rnd.sample(rows, len(rows)):
        if r[2] not in seen_leads and len(picks) < 5:
            seen_leads.add(r[2]); picks.append(r)
    for r in picks:
        sid, idate, lead, tday, rain, lab_n, o1, o24, o168, oh168 = r[:10]
        fc = dict(zip(MODELS, r[10:]))
        t_rain, t_n = raw_daily(raw_dir, sid, tday)
        end = datetime.combine(idate, datetime.min.time(), SGT) + timedelta(hours=7)  # 07:00 SGT ≤ 07:50
        r1, _ = raw_window_sum(raw_dir, sid, end, 1)
        r24, _ = raw_window_sum(raw_dir, sid, end, 24)
        r168, _ = raw_window_sum(raw_dir, sid, end, 168)
        obs_ok = all(abs((a or 0) - b) < 1e-6 for a, b in [(o1, r1), (o24, r24), (o168, r168)])
        check(abs(t_rain - rain) < 1e-6 and t_n == lab_n and obs_ok,
              f"{sid} phát hành {idate} hạn {lead} → {tday}: nhãn {rain} (thô {t_rain}); mưa 1h/24h/168h {o1}/{o24}/{o168} (thô {r1}/{r24}/{r168})")
        issue_ts = datetime.combine(idate, datetime.min.time(), UTC)
        for m, val in fc.items():
            if val is None:
                continue
            cell_id = cmap[(sid, m)]
            dset = ds.dataset(str(data / "bronze/fcst_nwp" / f"model={m}"), format="parquet", partitioning="hive")
            v_lo = datetime.combine(tday - timedelta(days=1), datetime.min.time(), UTC) + timedelta(hours=16)
            tb = dset.to_table(filter=(ds.field("variable") == "precipitation") & (ds.field("event_time") > v_lo)
                               & (ds.field("event_time") <= v_lo + timedelta(hours=24)) & (ds.field("cell_id") == cell_id))
            best: dict[datetime, tuple[datetime, float]] = {}
            for ev, init, iss, v in zip(*(tb[c].to_pylist() for c in ("event_time", "init_time", "issue_time", "value"))):
                if iss <= issue_ts and (ev not in best or init > best[ev][0]):
                    best[ev] = (init, v)
            t = round(sum(v[1] for v in best.values()), 3) if len(best) == 24 else None
            check(t is not None and abs(t - val) < 1e-6, f"   cột dự báo {m}: training_set {val} mm | tính lại {t} mm (ô {cell_id.split('|', 1)[1]})")

    print("== 4. Tỷ lệ ngày mục tiêu đủ 24 giờ theo hạn (ngày phát hành 2024-03-01 → 2026-09-30) ==")
    print("model                  " + "".join(f"  d={d}" for d in range(1, 8)))
    for m in MODELS:
        row = {d: p for d, p in q(f"""SELECT lead_d, round(100.0 * count_if(is_complete) / count(*), 1) FROM fd
                                       WHERE model = '{m}' AND issue_date_sgt BETWEEN DATE '2024-03-01' AND DATE '2026-09-30'
                                       GROUP BY lead_d""")}
        print(f"{m:22s}" + "".join(f" {row.get(d, 0.0):5.1f}" for d in range(1, 8)))

    failed = [m for ok, m in results if not ok]
    print(f"\nTổng: {len(results) - len(failed)} PASS, {len(failed)} FAIL")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
