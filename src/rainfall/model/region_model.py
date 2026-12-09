"""cal-region: xác suất "có mưa ≥ 1 / 10 / 25 mm ở ÍT NHẤT MỘT trạm trong vùng" cho 5 vùng NEA (Bắc / Nam / Đông / Tây /
Trung tâm), hạn 1–5 — câu hỏi dễ trả lời đúng hơn nhiều so với "đúng trạm này", nhất là với mưa to.

Dữ liệu: gold.training_set (như baseline.load), trạm gán vào vùng theo tâm vùng gần nhất (REGIONS, cùng tâm với dự báo
24 giờ của NEA). Một hàng = (vùng, ngày mục tiêu, hạn). Nhãn chỉ dùng khi ≥ --min-cover (60 %) số trạm thường có của
vùng có nhãn hợp lệ.

Feature (thứ tự = FEATURES): với mỗi mô hình Open-Meteo, trung bình và lớn nhất trên các trạm của log1p(mưa dự báo)
(thiếu → trung bình các mô hình có), tỷ lệ cặp (trạm, mô hình) ≥ 1 / 10 mm, sin/cos tháng, trung bình log1p mưa quan
trắc 24 / 72 giờ, one-hot hạn và vùng. Logistic riêng cho mỗi ngưỡng; chuẩn hóa chung.

Chấm điểm (test > --test-start): BSS so với tần suất theo (vùng, tháng) trên train; in kèm BSS mức trạm của cùng ngưỡng
(logistic cùng kiểu feature trên từng trạm) để so. Lưu JSON thuần → models/cal-region/<version>/model.json và CURRENT;
áp mỗi ngày bằng rainfall.serving.region_forecast (numpy, đọc serving.forecast).

  python -m rainfall.model.region_model [--train-end 2026-05-31] [--test-start 2026-06-01] [--dry-run]
"""
import argparse
import hashlib
import io
import json
import sys
import warnings
from datetime import date, datetime, timezone
from pathlib import Path

import numpy as np

from rainfall.common.config import MODELS
from rainfall.common.paths import ROOT

METHOD = "cal-region"
THRESHOLDS = (1, 10, 25)
LEADS = (1, 2, 3, 4, 5)
# tâm vùng dự báo 24 giờ của NEA (như rainfall.common.nea_forecast.REGION_CENTROIDS, build_blog_posts.REGIONS)
REGIONS = {"west": (1.35735, 103.7), "east": (1.35735, 103.94), "central": (1.35735, 103.82), "south": (1.29587, 103.82),
           "north": (1.41803, 103.82)}
REGION_LIST = list(REGIONS)
FEATURES = ([f"mean_log1p_{m}" for m in MODELS] + [f"max_log1p_{m}" for m in MODELS]
            + ["frac_ge_1", "frac_ge_10", "sin_month", "cos_month", "mean_log1p_obs_24h", "mean_log1p_obs_72h"]
            + [f"lead_{k}" for k in LEADS] + [f"region_{r}" for r in REGION_LIST])


def region_of(lat: float, lon: float) -> str:
    return min(REGIONS, key=lambda r: (REGIONS[r][0] - lat) ** 2 + (REGIONS[r][1] - lon) ** 2)


def group_features(fc: np.ndarray, obs24: np.ndarray, obs72: np.ndarray, month: int, lead: int, region: str) -> np.ndarray:
    """Vector feature của một nhóm (các trạm của một vùng cho một ngày mục tiêu và hạn).
    fc: (số trạm, số mô hình) mm, NaN = thiếu. Hàm thuần — dùng chung cho huấn luyện và serving."""
    lg = np.log1p(fc)
    with np.errstate(invalid="ignore"), warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        mean_m = np.nanmean(lg, axis=0) if np.isfinite(lg).any() else np.full(len(MODELS), np.nan)
        max_m = np.nanmax(lg, axis=0) if np.isfinite(lg).any() else np.full(len(MODELS), np.nan)
    fill = np.nanmean(mean_m) if np.isfinite(mean_m).any() else 0.0
    mean_m, max_m = np.where(np.isfinite(mean_m), mean_m, fill), np.where(np.isfinite(max_m), max_m, fill)
    ok = np.isfinite(fc)
    n = max(ok.sum(), 1)
    mo = month / 12 * 2 * np.pi
    o24 = np.log1p(obs24[np.isfinite(obs24)]).mean() if np.isfinite(obs24).any() else 0.0
    o72 = np.log1p(obs72[np.isfinite(obs72)]).mean() if np.isfinite(obs72).any() else 0.0
    return np.concatenate([mean_m, max_m, [(fc[ok] >= 1).sum() / n, (fc[ok] >= 10).sum() / n, np.sin(mo), np.cos(mo), o24, o72],
                           [float(lead == k) for k in LEADS], [float(region == r) for r in REGION_LIST]])


def apply(m: dict, X: np.ndarray) -> dict[int, np.ndarray]:
    Z = (X - np.array(m["scaler_mean"])) / np.array(m["scaler_scale"])
    return {int(t): 1 / (1 + np.exp(-(Z @ np.array(h["coef"]) + h["intercept"]))) for t, h in m["heads"].items()}


def load_groups(data: Path, min_cover: float):
    """→ (X, nhãn {ngưỡng: mảng}, tday, tháng, vùng, hạn, có_nhãn, dữ liệu trạm) cho mọi nhóm (vùng, ngày, hạn)."""
    import pyarrow.parquet as pq

    from rainfall.model import baseline as B
    d = B.load(data, lead_max=max(LEADS))
    meta = pq.read_table(data / "gold/station_cell_map", columns=["station_id", "station_lat", "station_lon"]).to_pylist()
    reg_of = {r["station_id"]: region_of(r["station_lat"], r["station_lon"]) for r in meta}
    keep = np.array([s in reg_of for s in d["station_id"]])
    d = {k: v[keep] for k, v in d.items()}
    reg = np.array([reg_of[s] for s in d["station_id"]], dtype=object)
    fc = np.column_stack([d[f"fcst_{m}_mm"] for m in MODELS])
    # số trạm "thường có" của mỗi vùng = trung vị số trạm có nhãn mỗi ngày
    key = np.char.add(np.char.add(reg.astype(str), "|"), (d["tday"] * 10 + d["lead_d"]).astype(int).astype(str))
    order = np.argsort(key, kind="stable")
    uk, start = np.unique(key[order], return_index=True)
    bounds = list(start) + [len(order)]
    rows, ys, meta_g = [], {t: [] for t in THRESHOLDS}, []
    for i in range(len(uk)):
        idx = order[bounds[i]:bounds[i + 1]]
        r, lead, tday, month = reg[idx[0]], int(d["lead_d"][idx[0]]), int(d["tday"][idx[0]]), int(d["tmonth"][idx[0]])
        rain = d["rain_mm"][idx]
        lab = np.isfinite(rain)
        rows.append(group_features(fc[idx], d["obs_rain_24h"][idx], d["obs_rain_72h"][idx], month, lead, r))
        for t in THRESHOLDS:
            ys[t].append(float((rain[lab] >= t).any()) if lab.any() else np.nan)
        meta_g.append((r, lead, tday, month, int(lab.sum())))
    X = np.array(rows)
    reg_g = np.array([m[0] for m in meta_g], dtype=object)
    nlab = np.array([m[4] for m in meta_g])
    typical = {r: np.median(nlab[(reg_g == r) & (nlab > 0)]) for r in REGION_LIST}
    covered = nlab >= np.array([min_cover * typical[r] for r in reg_g])
    Y = {t: np.where(covered, np.array(ys[t]), np.nan) for t in THRESHOLDS}
    return X, Y, np.array([m[2] for m in meta_g]), np.array([m[3] for m in meta_g]), reg_g, np.array([m[1] for m in meta_g]), d


def station_bss(d, tr_end, te_start, t):
    """BSS mức trạm cho cùng ngưỡng (logistic trên feature của baseline, hạn 1–5 gộp) — để so với mức vùng."""
    from rainfall.model import baseline as B
    ok = np.isfinite(d["rain_mm"]) & ~np.all(np.isnan(np.column_stack([d[f"fcst_{m}_mm"] for m in MODELS])), axis=1)
    tri, tei = np.where(ok & (d["tday"] <= tr_end))[0], np.where(ok & (d["tday"] >= te_start))[0]
    y = (d["rain_mm"] >= t).astype(float)
    sc = B.StandardScaler().fit(B.features(d, tri, True))
    lr = B.LogisticRegression(max_iter=3000).fit(sc.transform(B.features(d, tri, True)), y[tri])
    p = lr.predict_proba(sc.transform(B.features(d, tei, True)))[:, 1]
    clim = np.array([y[tri][d["tmonth"][tri] == mo].mean() for mo in range(1, 13)])
    pc = clim[d["tmonth"][tei].astype(int) - 1]
    return 1 - np.mean((p - y[tei]) ** 2) / np.mean((pc - y[tei]) ** 2)


def main() -> None:
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-dir", default=str(ROOT / "data"))
    ap.add_argument("--train-end", default="2026-05-31")
    ap.add_argument("--test-start", default="2026-06-01")
    ap.add_argument("--min-cover", type=float, default=0.6)
    ap.add_argument("--out-dir", default=str(ROOT / "models" / METHOD))
    ap.add_argument("--dry-run", action="store_true", help="chỉ in điểm, không lưu")
    ap.add_argument("--final", action="store_true", help="sau khi chấm, huấn luyện lại trên mọi ngày có nhãn rồi lưu")
    args = ap.parse_args()
    from sklearn.linear_model import LogisticRegression
    from sklearn.preprocessing import StandardScaler
    epoch = date(1970, 1, 1)
    tr_end, te_start = (date.fromisoformat(args.train_end) - epoch).days, (date.fromisoformat(args.test_start) - epoch).days
    X, Y, tday, month, reg, lead, d = load_groups(Path(args.data_dir), args.min_cover)
    print(f"{len(X):,} nhóm (vùng × ngày × hạn), {np.isfinite(Y[1]).sum():,} có nhãn; ngày {epoch.fromordinal(epoch.toordinal() + int(tday.min()))}"
          f" … {epoch.fromordinal(epoch.toordinal() + int(tday.max()))}")
    heads, report = {}, {}
    for t in THRESHOLDS:
        y = Y[t]
        lab = np.isfinite(y)
        tr, te = lab & (tday <= tr_end), lab & (tday >= te_start)
        sc = StandardScaler().fit(X[tr])
        lr = LogisticRegression(max_iter=5000, C=1.0).fit(sc.transform(X[tr]), y[tr])
        p = lr.predict_proba(sc.transform(X[te]))[:, 1]
        clim = {(r, mo): y[tr & (reg == r) & (month == mo)].mean() for r in REGION_LIST for mo in range(1, 13)}
        pc = np.array([clim[(r, mo)] for r, mo in zip(reg[te], month[te])])
        bss = 1 - np.mean((p - y[te]) ** 2) / np.mean((pc - y[te]) ** 2)
        by_lead = {int(k): round(float(1 - np.mean((p[lead[te] == k] - y[te][lead[te] == k]) ** 2)
                                       / np.mean((pc[lead[te] == k] - y[te][lead[te] == k]) ** 2)), 3) for k in LEADS}
        sb = station_bss(d, tr_end, te_start, t)
        report[t] = {"bss_region": round(float(bss), 3), "bss_station": round(float(sb), 3), "by_lead": by_lead,
                     "base_rate": round(float(y[te].mean()), 3), "n_test": int(te.sum())}
        print(f"≥ {t:2} mm: BSS vùng {bss:+.3f} (tần suất {y[te].mean():.0%}) · BSS trạm {sb:+.3f} · theo hạn {by_lead}")
        if args.final:
            tr = lab
            sc = StandardScaler().fit(X[tr])
            lr = LogisticRegression(max_iter=5000, C=1.0).fit(sc.transform(X[tr]), y[tr])
        heads[t] = (sc, lr, {f"{r}|{mo}": round(float(v), 4) for (r, mo), v in clim.items()})
    if args.dry_run:
        return
    sc0 = heads[1][0]   # chuẩn hóa của đầu ≥ 1 mm; các đầu khác dùng scaler riêng → lưu mỗi đầu đủ hệ số trên thang chung
    m = {"method": METHOD, "features": FEATURES, "regions": REGIONS, "leads": list(LEADS), "min_cover": args.min_cover,
         "scaler_mean": sc0.mean_.tolist(), "scaler_scale": sc0.scale_.tolist(), "heads": {}, "clim": {}, "report": report,
         "train_end": "all" if args.final else args.train_end, "created": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    for t, (sc, lr, clim) in heads.items():
        # đổi hệ số sang thang chuẩn hóa của sc0: z_t = (x − μ_t)/σ_t = (z0·σ0 + μ0 − μ_t)/σ_t
        a = sc0.scale_ / sc.scale_
        b = (sc0.mean_ - sc.mean_) / sc.scale_
        coef = lr.coef_[0] * a
        m["heads"][str(t)] = {"coef": coef.tolist(), "intercept": float(lr.intercept_[0] + lr.coef_[0] @ b)}
        m["clim"][str(t)] = clim
    h = hashlib.sha256(json.dumps(m["heads"], sort_keys=True).encode()).hexdigest()[:8]
    version = f"{METHOD}-{m['train_end'].replace('-', '')}-{h}"
    m["model_version"] = version
    # kiểm: áp bằng apply() phải trùng sklearn
    for t, (sc, lr, _) in heads.items():
        ref = lr.predict_proba(sc.transform(X[:500]))[:, 1]
        got = apply(m, X[:500])[t]
        assert np.max(np.abs(ref - got)) < 1e-9, f"lệch hệ số đầu {t}"
    out = Path(args.out_dir) / version
    out.mkdir(parents=True, exist_ok=True)
    (out / "model.json").write_text(json.dumps(m, ensure_ascii=False, indent=1), encoding="utf-8")
    (Path(args.out_dir) / "CURRENT").write_text(version + "\n", encoding="utf-8")
    print(f"đã lưu {out} và CURRENT")


if __name__ == "__main__":
    main()
