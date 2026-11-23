"""Kiểm chứng luồng dự báo NEA (mục 5.5) bằng bản tính lại ĐỘC LẬP từ response thô (data/raw/nea/forecast), không qua Spark.

  1. gold.fcst_nea_daily: với mỗi (sản phẩm, ngày phát hành I) trong [--start, --end], chọn lại lần phát hành muộn nhất có
     giờ SGT < mốc (4d 08:00, 24h 18:00), ngày mục tiêu > I phủ ≥ 12 giờ → so tập khóa và p_ge_1, lead_d, issue_time;
  2. gold.scores (source nea_4d / nea_24h): tính lại từ (1) × trạm (vùng gần nhất, 'all' = mọi trạm) × nhãn
     gold.obs_rain_daily (is_final, is_label_valid) → so tập khóa (trạm, ngày mục tiêu, source, lead) và brier;
  3. in bảng kỹ năng: Brier, BSS so với climatology, tỉ lệ báo mưa, tỉ lệ đúng của NEA cạnh cal-v1 trên cùng khóa.

  python scripts/verify_nea.py --start 2026-08-25 --end 2026-11-22
Thoát mã 1 nếu có FAIL.
"""
import argparse
import json
import sys
from datetime import date, timedelta
from pathlib import Path

import duckdb
from deltalake import DeltaTable

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import nea_forecast as nf  # noqa: E402

CUTOFF_H = {"4d": 8, "24h": 18}


def expected_gold(raw: Path, d0: date, d1: date) -> dict:
    exp = {}
    d = d0
    while d <= d1:
        for product in nf.PRODUCTS:
            f = raw / product / f"date={d}.json"
            if not f.exists():
                continue
            rows = nf.normalize(json.loads(f.read_text(encoding="utf-8")), product, nf.datetime.now(nf.UTC), "v", "v")
            # bản mới nhất của mỗi khóa trong file (như silver: updated_time lớn nhất)
            best = {}
            for r in rows:
                k = (r["issue_time"], r["target_day_sgt"], r["region"])
                if k not in best or r["updated_time"] > best[k]["updated_time"]:
                    best[k] = r
            elig = [r for r in best.values() if nf._t(r["issue_time"]).date() == d
                    and nf._t(r["issue_time"]).hour < CUTOFF_H[product] and date.fromisoformat(r["target_day_sgt"]) > d]
            if not elig:
                continue
            last = max(nf._t(r["issue_time"]) for r in elig)
            for r in elig:
                if nf._t(r["issue_time"]) == last and r["hours"] >= 12:
                    t = date.fromisoformat(r["target_day_sgt"])
                    exp[(product, d, t, r["region"])] = (1.0 if r["rain"] else 0.0, (t - d).days, last)
        d += timedelta(days=1)
    return exp


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--start", required=True)
    ap.add_argument("--end", required=True)
    ap.add_argument("--data-dir", default=str(ROOT / "data"))
    args = ap.parse_args()
    data = Path(args.data_dir)
    d0, d1 = date.fromisoformat(args.start), date.fromisoformat(args.end)
    fails = 0

    def check(ok, what, info):
        nonlocal fails
        fails += not ok
        print(f"{'PASS' if ok else 'FAIL'}  {what}  — {info}")

    exp = expected_gold(data / "raw/nea/forecast", d0, d1)
    g = DeltaTable(str(data / "delta/gold/fcst_nea_daily")).to_pyarrow_table().to_pylist()
    got = {(r["product"], r["issue_date_sgt"], r["target_day_sgt"], r["region"]): (r["p_ge_1"], r["lead_d"], r["issue_time"])
           for r in g if d0 <= r["issue_date_sgt"] <= d1}
    for product in nf.PRODUCTS:
        e = {k: v for k, v in exp.items() if k[0] == product}
        o = {k: v for k, v in got.items() if k[0] == product}
        check(e.keys() == o.keys(), f"gold {product}: cùng tập khóa (ngày phát hành, mục tiêu, vùng)",
              f"tính lại {len(e)}, gold {len(o)}, thiếu {sorted(e.keys() - o.keys())[:2]}, thừa {sorted(o.keys() - e.keys())[:2]}")
        bad = [k for k in e.keys() & o.keys() if e[k][0] != o[k][0] or e[k][1] != o[k][1] or e[k][2] != o[k][2]]
        check(not bad, f"gold {product}: p_ge_1, lead_d, issue_time khớp", f"lệch {len(bad)}: {[(k, e[k], o[k]) for k in bad[:2]]}")

    # 2. điểm
    import pyarrow.parquet as pq
    cm = pq.read_table(data / "gold/station_cell_map", columns=["station_id", "station_lat", "station_lon", "has_forecast_data"])
    st = {}
    for r in cm.to_pylist():
        if r["has_forecast_data"]:
            st[r["station_id"]] = min(nf.REGION_CENTROIDS, key=lambda g_: (nf.REGION_CENTROIDS[g_][0] - r["station_lat"]) ** 2
                                      + (nf.REGION_CENTROIDS[g_][1] - r["station_lon"]) ** 2)
    con = duckdb.connect()
    con.register("od_a", DeltaTable(str(data / "delta/gold/obs_rain_daily")).to_pyarrow_table(
        columns=["station_id", "day_sgt", "rain_mm", "is_final", "is_label_valid"]))
    lab = {(s, d): mm for s, d, mm in con.execute(
        "SELECT station_id, day_sgt, rain_mm FROM od_a WHERE is_final AND is_label_valid").fetchall()}
    exp_sc = {}
    for (product, _i, t, reg), (p, lead, _) in exp.items():
        for s, sreg in st.items():
            if (reg == "all" or reg == sreg) and (s, t) in lab:
                y = 1.0 if lab[(s, t)] >= 1 else 0.0
                exp_sc[(s, t, f"nea_{product}", lead)] = (p - y) ** 2
    con.register("sc_a", DeltaTable(str(data / "delta/gold/scores")).to_pyarrow_table(
        columns=["station_id", "target_day_sgt", "source", "lead_d", "brier", "brier_clim", "p_ge_1", "y_ge_1"]))
    t_lo, t_hi = min(k[1] for k in exp_sc), max(k[1] for k in exp_sc)
    got_sc = {(s, t, src, l): b for s, t, src, l, b in con.execute(
        "SELECT station_id, target_day_sgt, source, lead_d, brier FROM sc_a WHERE source LIKE 'nea_%' "
        "AND target_day_sgt BETWEEN ? AND ?", [t_lo, t_hi]).fetchall()}
    check(exp_sc.keys() == got_sc.keys(), "scores nea_*: cùng tập khóa (trạm, ngày, nguồn, hạn)",
          f"tính lại {len(exp_sc):,}, gold {len(got_sc):,}, thiếu {sorted(exp_sc.keys() - got_sc.keys())[:2]}, "
          f"thừa {sorted(got_sc.keys() - exp_sc.keys())[:2]}")
    bad = [k for k in exp_sc.keys() & got_sc.keys() if abs(exp_sc[k] - got_sc[k]) > 1e-9]
    check(not bad, "scores nea_*: brier khớp", f"lệch {len(bad)}")

    # 3. bảng kỹ năng (cùng khóa trạm-ngày-hạn với cal-v1)
    print(f"\nKỹ năng {t_lo} → {t_hi} (chỉ các (trạm, ngày, hạn) mà cả NEA và cal-v1 đều có điểm):")
    rows = con.execute("""
      WITH n AS (SELECT * FROM sc_a WHERE source LIKE 'nea_%' AND target_day_sgt BETWEEN $1 AND $2),
           c AS (SELECT * FROM sc_a WHERE source LIKE 'cal-v1%parity' AND target_day_sgt BETWEEN $1 AND $2)
      SELECT n.source, n.lead_d, count(*) n, avg(n.y_ge_1) wet,
             avg(n.p_ge_1) nea_says_rain, avg(CASE WHEN n.p_ge_1 = n.y_ge_1 THEN 1 ELSE 0 END) nea_acc,
             avg(n.brier) nea_brier, 1 - avg(n.brier) / avg(n.brier_clim) nea_bss,
             avg(c.brier) cal_brier, 1 - avg(c.brier) / avg(c.brier_clim) cal_bss
      FROM n JOIN c USING (station_id, target_day_sgt, lead_d) GROUP BY 1, 2 ORDER BY 1, 2""", [t_lo, t_hi]).fetchall()
    print(f"  {'nguồn':8s} hạn {'n':>6s} {'mưa':>5s} {'NEA báo':>7s} {'NEA đúng':>8s} {'Brier NEA':>9s} {'BSS NEA':>8s} "
          f"{'Brier cal':>9s} {'BSS cal':>8s}")
    for src, lead, n, wet, says, acc, nb_, nbss, cb, cbss in rows:
        print(f"  {src:8s} {lead:3d} {n:6,d} {wet:5.2f} {says:7.2f} {acc:8.2f} {nb_:9.3f} {nbss:8.3f} {cb:9.3f} {cbss:8.3f}")
    print(f"Tổng: {'FAIL' if fails else 'tất cả PASS'} ({fails} FAIL)")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
