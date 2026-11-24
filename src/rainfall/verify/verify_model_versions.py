"""Kiểm chứng bản mô hình chạy song song (models/cal-v1-pooled/SHADOW) và ngưỡng 10 / 25 mm trong streaming, bằng tính lại
ĐỘC LẬP với numpy từ bảng batch gold.training_set và model.json (rainfall.model.train_model:apply_json, apply_heads):

  1. gold.forecast_out của mỗi bản song song: mọi hàng gold.training_set (hạn 1–5, ≥ 1 mô hình) có ngày phát hành trong
     [--start, --end] đều có dự báo; |Δ p_ge_1|, |Δ lượng kỳ vọng|, |Δ p_ge_10|, |Δ p_ge_25| < --tol;
     p_clim = climatology của chính bản đó (baseline.Clim 'smooth' dựng lại từ climatology.json).
  2. gold.scores của bản đó (cùng khoảng): y_ge_t = obs ≥ t, brier_t = (p_ge_t − y_ge_t)², p_clim_t = monthly_ge của
     climatology.json theo tháng ngày mục tiêu; nguồn raw_*: p_ge_t = 1{dự báo ≥ t}.
  3. Bảng kỹ năng trên cùng khóa (trạm, ngày, hạn): CURRENT so với từng bản song song — Brier/BSS ≥ 1 mm, BSS 10/25 mm.

  python -m rainfall.verify.verify_model_versions --start 2026-11-01 --end 2026-11-21
Thoát mã 1 nếu có FAIL.
"""
import argparse
import io
import json
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import duckdb
import numpy as np
from deltalake import DeltaTable

from rainfall.common.paths import ROOT
from rainfall.model import baseline as B  # noqa: E402
from rainfall.model.train_model import apply_heads, apply_json, far_features  # noqa: E402
from rainfall.verify._check import Checker


def main() -> int:
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--start", required=True, help="ngày phát hành đầu")
    ap.add_argument("--end", required=True, help="ngày phát hành cuối")
    ap.add_argument("--data-dir", default=str(ROOT / "data"))
    ap.add_argument("--model-dir", default=str(ROOT / "models/cal-v1-pooled"))
    ap.add_argument("--tol", type=float, default=1e-6)
    args = ap.parse_args()
    data, mdir = Path(args.data_dir), Path(args.model_dir)
    check = Checker()

    current = (mdir / "CURRENT").read_text(encoding="utf-8").strip()
    shadows = [v for v in ((mdir / "SHADOW").read_text(encoding="utf-8").split() if (mdir / "SHADOW").exists() else [])
               if v != current]
    check(bool(shadows), "có bản chạy song song", f"SHADOW = {shadows}")
    # kiểm mọi bản (CURRENT và SHADOW) có đầu ra thêm (`heads`) — từ 2026-11-24 bản chính cũng có heads / far
    extended = [v for v in [current, *shadows]
                if "heads" in json.loads((mdir / v / "model.json").read_text(encoding="utf-8"))]
    i0, i1 = ((date.fromisoformat(x) - B.EPOCH).days for x in (args.start, args.end))
    d = B.load(data)
    issue = d["tday"] - d["lead_d"]
    fc = np.column_stack([d[f"fcst_{m}_mm"] for m in B.MODELS])
    rows = np.where((issue >= i0) & (issue <= i1) & ~np.all(np.isnan(fc), axis=1))[0]
    X = B.features(d, rows, True)
    con = duckdb.connect()
    con.register("fo", DeltaTable(str(data / "delta/gold/forecast_out")).to_pyarrow_table(
        filters=[("issue_date_sgt", ">=", date.fromisoformat(args.start)), ("issue_date_sgt", "<=", date.fromisoformat(args.end))]))
    con.register("sc", DeltaTable(str(data / "delta/gold/scores")).to_pyarrow_table(
        filters=[("target_day_sgt", ">=", date.fromisoformat(args.start))]))

    for v in extended:
        m = json.loads((mdir / v / "model.json").read_text(encoding="utf-8"))
        c = json.loads((mdir / v / "climatology.json").read_text(encoding="utf-8"))
        p, _, _ = apply_json(m, X)
        got = {(s, int(t), int(l)): r for s, t, l, *r in con.execute(
            "SELECT station_id, CAST(target_day_sgt - DATE '1970-01-01' AS INTEGER), lead_d, p_ge_1, pred_mm, p_ge_10, "
            "p_ge_25, p_clim FROM fo WHERE model_version = ?", [v]).fetchall()}
        keys = [(d["station_id"][i], int(d["tday"][i]), int(d["lead_d"][i])) for i in rows]
        miss = [k for k in keys if k not in got]
        # một chiều như verify_serving: streaming dự báo cho MỌI trạm của station_cell_map, training_set chỉ có hàng có dữ liệu
        check(not miss, f"{v}: mọi hàng training_set đều có trong forecast_out",
              f"training_set {len(keys):,}, forecast_out {len(got):,}, thiếu {miss[:2]}")
        # tính lại từ CHÍNH đầu vào lưu trong hàng forecast_out (fcst_*, obs_*, tháng, hạn): forecast_out chỉ ghi một lần, còn
        # gold dự báo / training_set có thể đã được sửa sau đó, nên so với training_set chỉ đúng khi đầu vào chưa đổi
        cols = [f"fcst_{x}_mm" for x in B.MODELS] + ["obs_rain_24h", "obs_rain_72h", "obs_rain_168h"]
        rr = con.execute(f"SELECT month(target_day_sgt) AS tmonth, lead_d, p_ge_1, pred_mm, p_ge_10, p_ge_25, {', '.join(cols)} "
                         "FROM fo WHERE model_version = ? AND lead_d <= 5", [v]).fetchnumpy()
        dd = {c_: np.ma.filled(rr[c_].astype(float), np.nan) for c_ in [*cols, "tmonth", "lead_d"]}
        Xr = B.features(dd, np.arange(len(dd["tmonth"])), True)
        pr, _, ar = apply_json(m, Xr)
        hr = apply_heads(m, Xr)
        dif = [float(np.max(np.abs(e - np.ma.filled(rr[c_].astype(float), np.nan)))) if len(e) else 0.0
               for e, c_ in ((pr, "p_ge_1"), (ar, "pred_mm"), (hr["10"], "p_ge_10"), (hr["25"], "p_ge_25"))]
        check(len(pr) > 0 and max(dif) < args.tol, f"{v}: p_ge_1, lượng kỳ vọng, p_ge_10, p_ge_25 = numpy trên đầu vào của hàng",
              f"{len(pr):,} hàng hạn 1–5, max |Δ| = " + ", ".join(f"{x:.1e}" for x in dif))
        # so với training_set (đầu vào batch): chỉ báo số hàng lệch, không tính là FAIL
        ok = [j for j, k in enumerate(keys) if k in got]
        nlech = sum(1 for j in ok if abs(p[j] - got[keys[j]][0]) > args.tol)
        print(f"      so với training_set: {len(ok):,} hàng chung, {nlech:,} hàng lệch > tol (gold dự báo sửa sau khi ghi)")

        # climatology của bản: dựng lại Clim từ đếm cửa sổ đã lưu
        win = np.array([c["win_n"], c["win_wet"], c["win_rain"]], dtype=float)
        pw = np.array([c["pooled_n"], c["pooled_wet"], c["pooled_rain"]], dtype=float)
        si = {s: k for k, s in enumerate(c["stations"])}
        _, md = B.days_to_md(np.array([k[1] for k in keys]))
        pc = []
        for (s, _, _), k in zip(keys, md):
            n = win[0, si[s], k] if s in si else 0.0
            pc.append(win[1, si[s], k] / n if n >= c["min_n"] else pw[1, k] / pw[0, k])
        check(max((abs(pc[j] - got[keys[j]][4]) for j in ok), default=0.0) < args.tol,
              f"{v}: p_clim = climatology của bản ({c['name']})", f"{len(ok):,} hàng")

        # 2. điểm
        sc = con.execute("SELECT p_ge_10, p_ge_25, obs_mm, y_ge_10, y_ge_25, brier_10, brier_25, p_clim_10, p_clim_25, "
                         "month(target_day_sgt) FROM sc WHERE source = ? AND lead_d <= 5", [v + "_parity"]).fetchall()
        bad = 0
        for p10, p25, obs, y10, y25, b10, b25, c10, c25, mo in sc:
            for pt, yt, bt, ct, t in ((p10, y10, b10, c10, "10"), (p25, y25, b25, c25, "25")):
                yy = 1.0 if obs >= int(t) else 0.0
                bad += (yt != yy) or abs(bt - (pt - yy) ** 2) > 1e-12 or abs(ct - c["monthly_ge"][t][mo - 1]) > 1e-12
        check(bool(sc) and bad == 0, f"{v}: scores y_ge/brier/p_clim 10, 25 mm đúng", f"{len(sc):,} điểm, lệch {bad}")
    raw_bad = con.execute("SELECT count(*), sum(CASE WHEN p_ge_10 = CASE WHEN pred_mm >= 10 THEN 1 ELSE 0 END "
                          "AND p_ge_25 = CASE WHEN pred_mm >= 25 THEN 1 ELSE 0 END THEN 0 ELSE 1 END) "
                          "FROM sc WHERE source LIKE 'raw_%' AND p_ge_10 IS NOT NULL").fetchone()
    check(raw_bad[0] > 0 and raw_bad[1] == 0, "scores raw_*: p_ge_10/25 = 1{dự báo ≥ ngưỡng}", f"{raw_bad[0]:,} điểm, lệch {raw_bad[1]}")

    # 2b. hạn 6–7 (far): tính lại p từ CHÍNH đầu vào lưu trong hàng forecast_out (fcst_*, obs_*, p_clim của bản).
    # Không so với training_set: forecast_out chỉ ghi một lần, gold dự báo có thể được sửa sau đó (revision_count).
    for v in extended:
        m = json.loads((mdir / v / "model.json").read_text(encoding="utf-8"))
        if "far" not in m:
            continue
        cols = [f"fcst_{x}_mm" for x in B.MODELS] + ["obs_rain_24h", "obs_rain_72h", "obs_rain_168h"]
        rr = con.execute(f"SELECT month(target_day_sgt) AS tmonth, p_clim, p_ge_1, {', '.join(cols)} FROM fo "
                         "WHERE model_version = ? AND method = 'cal-far'", [v]).fetchnumpy()
        dd = {c_: np.ma.filled(rr[c_].astype(float), np.nan) for c_ in cols}
        dd["tmonth"] = rr["tmonth"].astype(float)
        idx = np.arange(len(dd["tmonth"]))
        X = far_features(dd, idx, rr["p_clim"].astype(float))
        f = m["far"]
        Z = (X - np.array(f["scaler_mean"])) / np.array(f["scaler_scale"])
        pe = 1 / (1 + np.exp(-(Z @ np.array(f["logit_coef"]) + f["logit_intercept"])))
        dmax = float(np.max(np.abs(pe - rr["p_ge_1"].astype(float)))) if len(idx) else float("nan")
        check(len(idx) > 0 and dmax < args.tol, f"{v}: hạn 6–7 (cal-far) = numpy trên đầu vào của hàng",
              f"{len(idx):,} hàng, max |Δp| = {dmax:.1e}")

    # 2c. selection = latest: gold tính lại từ silver (mọi bản ghi; mỗi giờ init mới nhất có issue_time ≤ 00:00Z ngày I)
    con.register("sil", DeltaTable(str(data / "delta/silver/fcst_nwp_hourly")).to_pyarrow_dataset())
    con.register("gd", DeltaTable(str(data / "delta/gold/fcst_nwp_daily")).to_pyarrow_dataset())
    con.execute("SET TimeZone='UTC'")
    days = [r[0] for r in con.execute("SELECT DISTINCT target_day_sgt FROM gd WHERE selection = 'latest' "
                                      "ORDER BY 1 DESC LIMIT 3 OFFSET 2").fetchall()]
    rows = con.execute("""SELECT model, cell_id, epoch(event_time), value, epoch(init_time), epoch(issue_time), target_day_sgt FROM sil
                          WHERE variable = 'precipitation' AND target_day_sgt IN (SELECT unnest(?))""", [days]).fetchall()
    best = {}
    for mo_, ce, et, val, it, iss_t, td in rows:
        for lead in range(1, 8):
            cut = datetime.combine(td - timedelta(days=lead), datetime.min.time(), timezone.utc).timestamp()
            if iss_t <= cut:
                k = (mo_, ce, td, lead, et)
                if k not in best or it > best[k][0]:
                    best[k] = (it, val)
    agg = {}
    for (mo_, ce, td, lead, _), (_, val) in best.items():
        a = agg.setdefault((mo_, ce, td, lead), [0, 0.0])
        a[0] += 1; a[1] += val
    exp_l = {k: (round(v[1], 3) if v[0] == 24 else None) for k, v in agg.items()}
    got_l = {(mo_, ce, td, l): r for mo_, ce, td, l, r in con.execute(
        "SELECT model, cell_id, target_day_sgt, lead_d, rain_mm FROM gd WHERE selection = 'latest' "
        "AND target_day_sgt IN (SELECT unnest(?))", [days]).fetchall()}
    badk = [k for k in exp_l.keys() | got_l.keys() if k not in exp_l or k not in got_l
            or (exp_l[k] is None) != (got_l[k] is None) or (exp_l[k] is not None and abs(exp_l[k] - got_l[k]) > 1e-6)]
    check(bool(exp_l) and not badk, f"gold latest = tính lại từ silver ({', '.join(map(str, days))})",
          f"{len(exp_l):,} khóa, lệch {len(badk)} {sorted(badk)[:2]}")
    srcs = {r[0] for r in con.execute("SELECT DISTINCT source FROM sc WHERE source LIKE '%_latest'").fetchall()}
    check(any(x.startswith("raw_") for x in srcs) and f"{current}_latest" in srcs, "scores có nguồn latest",
          ", ".join(sorted(srcs)[:8]))

    # 3. kỹ năng trên cùng khóa
    print("\nKỹ năng trên cùng (trạm, ngày mục tiêu, hạn) — BSS so với climatology của CURRENT (≥ 1 mm) / monthly_ge (10, 25):")
    for v in shadows:
        r = con.execute("""
          SELECT a.lead_d, count(*), avg(a.brier), avg(b.brier), 1 - avg(a.brier) / avg(a.brier_clim),
                 1 - avg(b.brier) / avg(b.brier_clim), 1 - avg(a.brier_10) / avg(a.brier_clim_10),
                 1 - avg(a.brier_25) / avg(a.brier_clim_25)
          FROM sc a JOIN sc b USING (station_id, target_day_sgt, lead_d)
          WHERE a.source = ? AND b.source = ? GROUP BY 1 ORDER BY 1""", [current + "_parity", v + "_parity"]).fetchall()
        print(f"  CURRENT = {current}, SHADOW = {v}; BSS10/25 của CURRENT")
        print(f"  {'hạn':>3s} {'n':>6s} {'Brier CUR':>9s} {'Brier SHA':>9s} {'BSS CUR':>7s} {'BSS SHA':>7s} {'BSS10':>7s} {'BSS25':>7s}")
        fmt = lambda x, w: f"{x:>{w}.3f}" if x is not None else f"{'—':>{w}s}"  # noqa: E731
        for row in r:
            print(f"  {row[0]:3d} {row[1]:6,d} " + " ".join(fmt(x, 9 if k < 2 else 7) for k, x in enumerate(row[2:])))
    return check.summary()


if __name__ == "__main__":
    sys.exit(main())
