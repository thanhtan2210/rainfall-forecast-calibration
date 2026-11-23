"""Kiểm chứng áp mô hình + chấm điểm streaming (scripts/streaming_serve_score.py) với baseline.py trên cùng ngày.

So các bảng Delta gold.forecast_out / gold.scores / gold.skill_rolling với kết quả tính lại bằng numpy từ bảng batch
(scripts/build_training_set.py, transform_*.py) và CHÍNH các hàm của scripts/baseline.py:

  1. Mô hình lưu (models/.../model.json) = baseline: huấn luyện lại bằng baseline.fit_cal (train ≤ train_end của mô hình),
     áp model.json bằng numpy → |Δp| < 1e-9 trên mọi hàng train + test.
  2. forecast_out hạn 1–5 (cal-v1-pooled): mọi hàng gold.training_set có ngày mục tiêu trong khoảng kiểm đều có trong
     forecast_out; |Δ P(≥ 1 mm)|, |Δ lượng kỳ vọng|, |Δ lượng trung vị| so với baseline.fit_cal < --tol (1e-6).
  3. forecast_out hạn 6–7 / không có mô hình (raw-clim-shrink-v1): tính lại từ gold.fcst_nwp_daily batch + station_cell_map
     + baseline.Clim (clim-smooth short) → |Δ| < --tol; confidence = low. p_clim của mọi hàng = baseline.Clim.
  4. scores: tập khóa (trạm, ngày, source, hạn) = {dự báo trong forecast_out + dự báo thô batch} × {ngày có nhãn is_final AND
     is_label_valid của batch}; p_ge_1 khớp giá trị baseline (< --tol), y_ge_1 và obs_mm khớp nhãn batch.
  5. skill_rolling: Brier, BSS (so climatology), ROC AUC (sklearn.roc_auc_score) cuộn 30 ngày tính lại từ các giá trị baseline
     → |Δ| < --tol, cùng n.
Kiểm 2–4 xét ngày mục tiêu [--start − 29 ngày, --end]: đó là mọi ngày mà các cửa sổ skill kết thúc trong [--start, --end]
dùng tới. Vì vậy replay phải đủ dữ liệu từ trước đó (docs/streaming_setup.md mục 11), với s0 = --start − 29 ngày:
fcst từ ngày UTC s0 − 1 (ngày mục tiêu SGT bắt đầu 16:00Z hôm trước), obs từ s0 − 7 − 30 ngày (ngày phát hành sớm nhất
s0 − 7; cửa sổ 168 giờ và tập trạm đang hoạt động 30 ngày). Tháng 9/2026: fcst từ 2026-08-02, obs từ 2026-06-27.

  .venv/Scripts/python scripts/verify_serving.py --start 2026-09-01 --end 2026-09-30 [--model-dir models/cal-v1-pooled]
Thoát mã 1 nếu có FAIL.
"""
import argparse
import io
import json
import sys
from datetime import date, timedelta
from pathlib import Path

import duckdb
import numpy as np
from deltalake import DeltaTable
from sklearn.metrics import roc_auc_score

sys.path.insert(0, str(Path(__file__).resolve().parent))
import baseline as B  # noqa: E402
from train_model import apply_json  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
SHRINK_VERSION, SHRINK_W, ROLL_DAYS = "raw-clim-shrink-v1", 0.3, 30
results: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    results.append((name, bool(ok), detail))
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"  — {detail}" if detail else ""), flush=True)


def delta_rows(con, name: str, path: Path) -> None:
    con.register(f"{name}_a", DeltaTable(str(path)).to_pyarrow_table())
    cols = con.execute(f"DESCRIBE SELECT * FROM {name}_a").fetchall()
    rep = ", ".join(f"CAST({c[0]} AS TIMESTAMP) AS {c[0]}" for c in cols if c[1].startswith("TIMESTAMP WITH"))
    con.execute(f"CREATE VIEW {name} AS SELECT * {('REPLACE (' + rep + ')') if rep else ''} FROM {name}_a")


def main() -> None:
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--start", required=True)
    ap.add_argument("--end", required=True)
    ap.add_argument("--tol", type=float, default=1e-6)
    ap.add_argument("--data-dir", default=str(ROOT / "data"))
    ap.add_argument("--model-dir", default=str(ROOT / "models/cal-v1-pooled"))
    ap.add_argument("--model-version")
    args = ap.parse_args()
    data, mdir = Path(args.data_dir), Path(args.model_dir)
    if not ((mdir / "CURRENT").exists() or args.model_version):
        sys.exit(f"LỖI: không thấy {mdir / 'CURRENT'}. models/ không nằm trong git; dựng lại bằng\n"
                 "  python scripts/train_model.py\n(docs/streaming_setup.md mục 11.1)")
    version = args.model_version or (mdir / "CURRENT").read_text(encoding="utf-8").strip()
    model = json.loads((mdir / version / "model.json").read_text(encoding="utf-8"))
    day_i = lambda s: (date.fromisoformat(s) - B.EPOCH).days  # noqa: E731
    d0, d1, tr_end = day_i(args.start), day_i(args.end), day_i(model["train_end"])
    s0 = d0 - (ROLL_DAYS - 1)   # ngày mục tiêu đầu tiên của cửa sổ skill kết thúc ở --start: kiểm 2–4 trên [s0, d1]
    B.MODELS = model["models"]

    # ---- 1. baseline.fit_cal và mô hình đã lưu --------------------------------------------------------------------
    d = B.load(data)
    has_label = ~np.isnan(d["rain_mm"])
    fc_mat = np.column_stack([d[f"fcst_{m}_mm"] for m in B.MODELS])
    has_fc = ~np.all(np.isnan(fc_mat), axis=1)
    train = has_label & has_fc & (d["tday"] <= tr_end)
    rows = np.where(has_label & has_fc)[0]
    y = (d["rain_mm"] >= 1).astype(float)
    p_b, amed_b, amean_b, *_ = B.fit_cal(d, y, np.where(train)[0], rows, True)
    p_j, _, amean_j = apply_json(model, B.features(d, rows, True))
    dj = max(float(np.max(np.abs(p_j - p_b))), float(np.max(np.abs(amean_j - amean_b))))
    check("mô hình lưu = baseline.fit_cal (train + test)", dj < 1e-9,
          f"{version}; {int(train.sum()):,} hàng train; max |Δ| = {dj:.1e} trên {len(rows):,} hàng")
    win = (d["tday"][rows] >= s0) & (d["tday"][rows] <= d1)
    r = rows[win]
    exp_cal = {(d["station_id"][i], int(d["tday"][i] - d["lead_d"][i]), int(d["lead_d"][i])): (p_b[k], amean_b[k], amed_b[k])
               for k, i in zip(np.where(win)[0], r)}

    # ---- đọc Delta + batch ---------------------------------------------------------------------------------------
    con = duckdb.connect()
    con.execute("SET TimeZone='UTC'")
    for n, sub in (("fo", "gold/forecast_out"), ("sc", "gold/scores"), ("sk", "gold/skill_rolling")):
        delta_rows(con, n, data / "delta" / sub)
    g = data / "gold"
    con.execute(f"""CREATE VIEW bfd AS SELECT * FROM read_parquet('{(g / 'fcst_nwp_daily').as_posix()}/model=*/issue_month=*/part-*.parquet',
                    hive_partitioning=true) WHERE selection = 'parity' AND is_complete""")
    con.execute(f"CREATE VIEW cmap AS SELECT * FROM read_parquet('{(g / 'station_cell_map').as_posix()}/part-*.parquet') WHERE has_forecast_data")
    con.execute(f"""CREATE VIEW bod AS SELECT * FROM read_parquet('{(g / 'obs_rain_daily').as_posix()}/month=*/part-*.parquet',
                    hive_partitioning=true)""")
    ep = lambda c: f"CAST({c} - DATE '1970-01-01' AS INTEGER)"  # noqa: E731
    fo = con.execute(f"""SELECT station_id, {ep('issue_date_sgt')}, lead_d, {ep('target_day_sgt')}, model_version, p_ge_1, pred_mm,
                                pred_median_mm, p_clim, confidence, n_models
                         FROM fo WHERE {ep('target_day_sgt')} BETWEEN {s0} AND {d1}
                           AND selection = 'parity' AND model_version IN ('{version}', '{SHRINK_VERSION}')""").fetchall()
    cj = json.loads((mdir / version / "climatology.json").read_text(encoding="utf-8"))
    st_c, td_c, rr_c = B.load_clim_source(data, day_i(cj["start"]), day_i(cj["end"]))
    clim = B.Clim(st_c, td_c, rr_c)

    # ---- 2. forecast_out hạn 1–5 vs baseline ----------------------------------------------------------------------
    fo_cal = {(s, i, l): (p, a, am) for s, i, l, t, mv, p, a, am, *_ in fo if mv == version}
    missing = [k for k in exp_cal if k not in fo_cal]
    common = [k for k in exp_cal if k in fo_cal]
    dmax = [max(abs(fo_cal[k][j] - exp_cal[k][j]) for k in common) if common else float("nan") for j in range(3)]
    check(f"forecast_out hạn 1–5: mọi hàng training_set (ngày mục tiêu {B.EPOCH + timedelta(days=s0)} → {args.end}) có dự báo", not missing and len(exp_cal) > 0,
          f"{len(exp_cal):,} hàng training_set, thiếu {len(missing)}; forecast_out cal {len(fo_cal):,} hàng"
          + (f"; ví dụ thiếu {missing[:3]}" if missing else ""))
    check(f"forecast_out hạn 1–5 = baseline.fit_cal (< {args.tol:g})", common and max(dmax) < args.tol,
          f"max |Δp| {dmax[0]:.2e}, |Δ lượng kỳ vọng| {dmax[1]:.2e}, |Δ trung vị| {dmax[2]:.2e} trên {len(common):,} hàng")
    bad_conf = sum(1 for row in fo if row[4] == version and row[9] != "normal")
    check("forecast_out hạn 1–5: confidence = normal, model_version đúng", bad_conf == 0 and
          all(row[2] <= 5 for row in fo if row[4] == version), f"{bad_conf} hàng sai confidence")

    # ---- 3. hạn 6–7 / không có mô hình: raw kéo về climatology ----------------------------------------------------
    raw = {}
    for s, i, l, m, v in con.execute(f"""SELECT c.station_id, {ep('f.issue_date_sgt')}, f.lead_d, f.model, f.rain_mm
                                          FROM bfd f JOIN cmap c USING (model, cell_id)
                                          WHERE {ep('f.target_day_sgt')} BETWEEN {s0} AND {d1}""").fetchall():
        raw.setdefault((s, i, l), {})[m] = v
    sh = [row for row in fo if row[4] == SHRINK_VERSION]
    if sh:
        pc, ac, _ = clim.predict("smooth", np.array([x[0] for x in sh], dtype=object), np.array([x[3] for x in sh]))
        dp = da = 0.0
        bad_n = 0
        for (s, i, l, t, mv, p, a, am, pcl, conf, nm), pcx, acx in zip(sh, pc, ac):
            vals = list(raw.get((s, i, l), {}).values())
            bad_n += len(vals) != nm or conf != "low"
            ep_ = SHRINK_W * np.mean([v >= 1 for v in vals]) + (1 - SHRINK_W) * pcx if vals else pcx
            ea_ = SHRINK_W * np.mean(vals) + (1 - SHRINK_W) * acx if vals else acx
            dp, da = max(dp, abs(p - ep_)), max(da, abs(a - ea_))
        check(f"forecast_out {SHRINK_VERSION} = raw kéo về baseline.Clim (< {args.tol:g})", dp < args.tol and da < args.tol and bad_n == 0,
              f"{len(sh):,} hàng (hạn {sorted({x[2] for x in sh})}); max |Δp| {dp:.2e}, |Δ lượng| {da:.2e}; số mô hình/confidence sai {bad_n}")
    pc_all, _, _ = clim.predict("smooth", np.array([x[0] for x in fo], dtype=object), np.array([x[3] for x in fo]))
    dpc = float(np.max(np.abs(np.array([x[8] for x in fo]) - pc_all))) if fo else float("nan")
    check("forecast_out p_clim = baseline.Clim('smooth')", dpc < args.tol, f"max |Δ| {dpc:.2e} trên {len(fo):,} hàng")

    # giá trị kỳ vọng của mọi hàng forecast_out (để chấm điểm)
    exp_fo = {}
    for row in fo:
        s, i, l, t, mv = row[:5]
        if mv == version and (s, i, l) in exp_cal:
            exp_fo[(s, t, f"{mv}_parity", l)] = exp_cal[(s, i, l)][0]
        elif mv == SHRINK_VERSION:
            vals = list(raw.get((s, i, l), {}).values())
            pcx = clim.predict("smooth", np.array([s], dtype=object), np.array([t]))[0][0]
            exp_fo[(s, t, f"{mv}_parity", l)] = SHRINK_W * np.mean([v >= 1 for v in vals]) + (1 - SHRINK_W) * pcx if vals else pcx

    # ---- 4. scores ------------------------------------------------------------------------------------------------
    lab = {(s, t): v for s, t, v in con.execute(f"""SELECT station_id, {ep('day_sgt')}, rain_mm FROM bod
                                                   WHERE is_final AND is_label_valid AND {ep('day_sgt')} BETWEEN {s0} AND {d1}""").fetchall()}
    exp_sc = {k: p for k, p in exp_fo.items() if (k[0], k[1]) in lab}
    for (s, i, l), mv in raw.items():
        t = i + l
        if (s, t) in lab:
            for m, v in mv.items():
                exp_sc[(s, t, f"raw_{m}_parity", l)] = 1.0 if v >= 1 else 0.0
    sc = {(s, t, src, l): (p, yv, ob, pcl) for s, t, src, l, p, yv, ob, pcl in con.execute(
        f"""SELECT station_id, {ep('target_day_sgt')}, source, lead_d, p_ge_1, y_ge_1, obs_mm, p_clim FROM sc
            WHERE {ep('target_day_sgt')} BETWEEN {s0} AND {d1}
                AND source IN ('{version}_parity', '{SHRINK_VERSION}_parity') OR (source LIKE 'raw_%_parity'
                AND {ep('target_day_sgt')} BETWEEN {s0} AND {d1})""").fetchall()}
    only_s, only_e = set(sc) - set(exp_sc), set(exp_sc) - set(sc)
    check("scores: cùng tập khóa (trạm, ngày, source, hạn)", not only_s and not only_e and len(sc) > 0,
          f"streaming {len(sc):,}, kỳ vọng {len(exp_sc):,}; chỉ ở streaming {len(only_s)}, thiếu {len(only_e)}"
          + (f"; ví dụ {sorted(only_s or only_e)[:2]}" if only_s or only_e else ""))
    com = [k for k in sc if k in exp_sc]
    dps = max((abs(sc[k][0] - exp_sc[k]) for k in com), default=float("nan"))
    bad_y = sum(1 for k in com if sc[k][1] != (1.0 if lab[(k[0], k[1])] >= 1 else 0.0) or abs(sc[k][2] - lab[(k[0], k[1])]) > 1e-9)
    check(f"scores: p_ge_1 = baseline (< {args.tol:g}), y_ge_1 / obs_mm = nhãn batch", dps < args.tol and bad_y == 0,
          f"max |Δp| {dps:.2e}; nhãn sai {bad_y}; theo source: "
          + ", ".join(f"{s.split('_parity')[0][:24]} {n:,}" for s, n in sorted(
              {k[2]: sum(1 for x in com if x[2] == k[2]) for k in com}.items())))

    # ---- 5. skill_rolling -----------------------------------------------------------------------------------------
    sk = con.execute(f"""SELECT {ep('window_end')}, source, lead_d, n, brier, bss, auc FROM sk
                         WHERE {ep('window_end')} BETWEEN {d0} AND {d1}
                           AND (source IN ('{version}_parity', '{SHRINK_VERSION}_parity') OR source LIKE 'raw_%_parity')""").fetchall()
    by = {}
    for (s, t, src, l), p in exp_sc.items():
        by.setdefault((src, l), []).append((t, p, 1.0 if lab[(s, t)] >= 1 else 0.0,
                                             clim.predict("smooth", np.array([s], dtype=object), np.array([t]))[0][0]))
    arr = {k: np.array(v) for k, v in by.items()}
    dmx, bad_n, n_auc = {"brier": 0.0, "bss": 0.0, "auc": 0.0}, 0, 0
    exp_keys = set()
    last = max((k[1] for k in exp_sc), default=d0)
    for (src, l), a in arr.items():
        for we in range(d0, min(d1, last) + 1):
            w = a[(a[:, 0] <= we) & (a[:, 0] > we - ROLL_DAYS)]
            if len(w):
                exp_keys.add((we, src, l))
    skd = {(we, src, l): (n, br, bss, auc) for we, src, l, n, br, bss, auc in sk}
    for key in exp_keys & set(skd):
        we, src, l = key
        a = arr[(src, l)]
        w = a[(a[:, 0] <= we) & (a[:, 0] > we - ROLL_DAYS)]
        n, br, bss, auc = skd[key]
        ebr = float(np.mean((w[:, 1] - w[:, 2]) ** 2))
        ebc = float(np.mean((w[:, 3] - w[:, 2]) ** 2))
        bad_n += n != len(w)
        dmx["brier"] = max(dmx["brier"], abs(br - ebr))
        if ebc > 0:
            dmx["bss"] = max(dmx["bss"], abs(bss - (1 - ebr / ebc)))
        if 0 < w[:, 2].sum() < len(w):
            n_auc += 1
            dmx["auc"] = max(dmx["auc"], abs(auc - roc_auc_score(w[:, 2], w[:, 1])))
    miss_k, extra_k = exp_keys - set(skd), set(skd) - exp_keys
    check("skill_rolling: cùng tập (window_end, source, hạn)", not miss_k and not extra_k and len(skd) > 0,
          f"streaming {len(skd):,}, kỳ vọng {len(exp_keys):,}; thiếu {len(miss_k)}, thừa {len(extra_k)}")
    check(f"skill_rolling: Brier, BSS, AUC (sklearn) cuộn {ROLL_DAYS} ngày = baseline (< {args.tol:g})",
          bad_n == 0 and max(dmx.values()) < args.tol,
          f"max |Δ| Brier {dmx['brier']:.2e}, BSS {dmx['bss']:.2e}, AUC {dmx['auc']:.2e} ({n_auc:,} cửa sổ có AUC); n sai {bad_n}")

    # thông tin: kỹ năng tháng (cả cửa sổ) theo hạn cho nguồn chính
    print("(thông tin) BSS / AUC trên cả khoảng, theo hạn:")
    for src in sorted({k[0] for k in arr}):
        if src.startswith("raw_") and not src.startswith("raw_gem"):
            continue
        cells = []
        for l in range(1, 8):
            a = arr.get((src, l))
            if a is None or not (0 < a[:, 2].sum() < len(a)):
                continue
            bss = 1 - np.mean((a[:, 1] - a[:, 2]) ** 2) / np.mean((a[:, 3] - a[:, 2]) ** 2)
            cells.append(f"d{l} {bss:+.3f}/{roc_auc_score(a[:, 2], a[:, 1]):.3f} (n {len(a)})")
        print(f"  {src}: " + "; ".join(cells))
    print(f"\nTổng: {sum(r[1] for r in results)} PASS, {sum(not r[1] for r in results)} FAIL")
    sys.exit(0 if all(r[1] for r in results) else 1)


if __name__ == "__main__":
    main()
