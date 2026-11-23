"""Thử nghiệm cho cal-v2 (mục 6.2): feature mới so với cal-v1-pooled trên CÙNG dữ liệu, chia tập và tập đánh giá với
scripts/baseline.py (train ≤ --train-end, đánh giá = test đủ 5 mô hình và mưa hôm trước; BSS so với clim-smooth (long)).

Biến thể (đều gộp hạn, lead_d one-hot, logistic + StandardScaler như cal-v1 — áp được bằng biểu thức SQL trong Spark):
  v1          feature của cal-v1 (baseline.features)
  +clim       + logit(P_clim) của clim-smooth (long) tại (trạm, ngày mục tiêu)
  +cons       + đồng thuận mô hình: tỷ lệ mô hình ≥ 1 mm, tỷ lệ ≥ 10 mm, độ lệch chuẩn và max của log1p(dự báo)
  +clim+cons  cả hai
  hgb         HistGradientBoosting trên +clim+cons — chỉ để đo TRẦN (không xuất được thành biểu thức SQL)
Ngưỡng 10 / 25 mm: cùng các biến thể, nhãn rain_mm ≥ 10 / ≥ 25; tham chiếu BSS = tần suất theo tháng của climatology dài
hạn (gộp trạm) cho ngưỡng đó.

  python scripts/experiment_v2.py [--out data/reports/experiment_v2.md]
"""
import argparse
import io
import sys
from datetime import date
from pathlib import Path

import numpy as np
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score
from sklearn.preprocessing import StandardScaler

sys.path.insert(0, str(Path(__file__).resolve().parent))
import baseline as B  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


def cons_features(d, idx):
    fc = np.column_stack([d[f"fcst_{m}_mm"][idx] for m in B.MODELS])
    lf = np.log1p(fc)
    with np.errstate(invalid="ignore"):
        return np.column_stack([np.nanmean((fc >= 1).astype(float), axis=1), np.nanmean((fc >= 10).astype(float), axis=1),
                                np.nan_to_num(np.nanstd(lf, axis=1)), np.nan_to_num(np.nanmax(lf, axis=1))])


def logit(p):
    p = np.clip(p, 0.01, 0.99)
    return np.log(p / (1 - p))


def main() -> None:
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-dir", default=str(ROOT / "data"))
    ap.add_argument("--train-end", default="2025-09-30")
    ap.add_argument("--test-start", default="2025-10-01")
    ap.add_argument("--clim-long-start", default="2016-12-01")
    ap.add_argument("--out", default=str(ROOT / "data/reports/experiment_v2.md"))
    ap.add_argument("--late-start", default="2026-04-01", help="đầu giai đoạn đánh giá cho thử nghiệm huấn luyện lại")
    args = ap.parse_args()
    day_i = lambda s: (date.fromisoformat(s) - B.EPOCH).days  # noqa: E731
    data = Path(args.data_dir)
    d = B.load(data)
    tr_end, te_start = day_i(args.train_end), day_i(args.test_start)
    fc_mat = np.column_stack([d[f"fcst_{m}_mm"] for m in B.MODELS])
    has_label, has_fc = ~np.isnan(d["rain_mm"]), ~np.all(np.isnan(fc_mat), axis=1)
    train = has_label & has_fc & (d["tday"] <= tr_end)
    ev = has_label & has_fc & (d["tday"] >= te_start) & ~np.any(np.isnan(fc_mat), axis=1) & ~np.isnan(d["prev_rain_mm"])
    st, td, rr = B.load_clim_source(data, day_i(args.clim_long_start), tr_end)
    clim = B.Clim(st, td, rr)
    p_clim, _, _ = clim.predict("smooth", d["station_id"], d["tday"].astype(int))
    # tần suất theo tháng (gộp trạm) của climatology dài hạn cho mỗi ngưỡng — tham chiếu BSS cho 10 / 25 mm
    cm, _ = B.days_to_md(td)
    ref = {}
    for thr in (1, 10, 25):
        freq = np.array([(rr[cm == m] >= thr).mean() for m in range(1, 13)])
        ref[thr] = freq[d["tmonth"].astype(int) - 1]
    ref[1] = p_clim

    lead_oh = np.column_stack([(d["lead_d"] == l).astype(float) for l in B.LEADS])
    allidx = np.arange(len(d["tday"]))
    base = B.features(d, allidx)
    X = {"v1": np.column_stack([base, lead_oh]),
         "+clim": np.column_stack([base, logit(p_clim), lead_oh]),
         "+cons": np.column_stack([base, cons_features(d, allidx), lead_oh]),
         "+clim+cons": np.column_stack([base, logit(p_clim), cons_features(d, allidx), lead_oh])}
    tri, evi = np.where(train)[0], np.where(ev)[0]
    L = ["# Thử nghiệm cal-v2 (mục 6.2)\n",
         f"Train ≤ {args.train_end} ({len(tri):,} hàng); tập đánh giá {len(evi):,} hàng (cùng baseline). "
         "BSS so với climatology dài hạn (≥ 1 mm: clim-smooth (long); 10/25 mm: tần suất theo tháng gộp trạm).\n"]
    for thr in (1, 10, 25):
        y = (d["rain_mm"] >= thr).astype(float)
        bc = np.mean((ref[thr][evi] - y[evi]) ** 2)
        L += [f"\n## Ngưỡng ≥ {thr} mm (tần suất trong tập đánh giá {y[evi].mean():.3f})\n",
              "| Biến thể | BSS 1–5 | AUC 1–5 | " + " | ".join(f"BSS d={l}" for l in B.LEADS) + " |",
              "|---|---|---|" + "---|" * len(B.LEADS)]
        variants = list(X) + ["hgb (trần, không triển khai)"]
        for name in variants:
            if name.startswith("hgb"):
                Xa = X["+clim+cons"]
                mdl = HistGradientBoostingClassifier(max_iter=300, learning_rate=0.05, random_state=0).fit(Xa[tri], y[tri])
                p = mdl.predict_proba(Xa[evi])[:, 1]
            else:
                sc = StandardScaler().fit(X[name][tri])
                lr = LogisticRegression(max_iter=5000).fit(sc.transform(X[name][tri]), y[tri])
                p = lr.predict_proba(sc.transform(X[name][evi]))[:, 1]
            bss = 1 - np.mean((p - y[evi]) ** 2) / bc
            per = []
            for l in B.LEADS:
                m = d["lead_d"][evi] == l
                per.append(1 - np.mean((p[m] - y[evi][m]) ** 2) / np.mean((ref[thr][evi][m] - y[evi][m]) ** 2))
            auc = roc_auc_score(y[evi], p)
            L.append(f"| {name} | {bss:.3f} | {auc:.3f} | " + " | ".join(f"{v:.3f}" for v in per) + " |")
            print(f"≥{thr} mm {name:28s} BSS {bss:.3f} AUC {auc:.3f}", flush=True)
    # theo mùa cho ≥ 1 mm, v1 so với +clim+cons
    y = (d["rain_mm"] >= 1).astype(float)
    L += ["\n## ≥ 1 mm theo mùa (BSS)\n", "| Biến thể | " + " | ".join(B.SEASONS) + " |", "|---|" + "---|" * len(B.SEASONS)]
    for name in ("v1", "+clim+cons"):
        sc = StandardScaler().fit(X[name][tri])
        lr = LogisticRegression(max_iter=5000).fit(sc.transform(X[name][tri]), y[tri])
        p = lr.predict_proba(sc.transform(X[name][evi]))[:, 1]
        row = []
        for months in B.SEASONS.values():
            m = np.isin(d["tmonth"][evi], months)
            row.append(1 - np.mean((p[m] - y[evi][m]) ** 2) / np.mean((ref[1][evi][m] - y[evi][m]) ** 2))
        L.append(f"| {name} | " + " | ".join(f"{v:.3f}" for v in row) + " |")
    # khoảng tin cậy cho chênh lệch BSS (+cons − v1), bootstrap theo ngày mục tiêu (mẫu cùng ngày tương quan mạnh)
    def fit_p(name, rows_tr, rows_te):
        sc = StandardScaler().fit(X[name][rows_tr])
        lr = LogisticRegression(max_iter=5000).fit(sc.transform(X[name][rows_tr]), y[rows_tr])
        return lr.predict_proba(sc.transform(X[name][rows_te]))[:, 1]

    pa, pb = fit_p("v1", tri, evi), fit_p("+cons", tri, evi)
    days = d["tday"][evi].astype(int)
    ud, inv = np.unique(days, return_inverse=True)
    sa, sb, sr = (np.bincount(inv, (p - y[evi]) ** 2) for p in (pa, pb, ref[1][evi]))
    rng = np.random.default_rng(0)
    diffs = []
    for _ in range(1000):
        k = np.bincount(rng.integers(0, len(ud), len(ud)), minlength=len(ud))
        diffs.append((1 - (k @ sb) / (k @ sr)) - (1 - (k @ sa) / (k @ sr)))
    lo, hi = np.percentile(diffs, [2.5, 97.5])
    L += [f"\n## +cons − v1 (≥ 1 mm): ΔBSS {np.mean(diffs):+.4f}, khoảng tin cậy 95 % [{lo:+.4f}, {hi:+.4f}] "
          f"(bootstrap 1 000 lần theo {len(ud)} ngày mục tiêu)\n"]
    print(f"ΔBSS +cons − v1: {np.mean(diffs):+.4f} [{lo:+.4f}, {hi:+.4f}]", flush=True)

    # huấn luyện lại định kỳ: cùng tập đánh giá nửa sau (≥ --late-start), train cũ vs train kéo dài tới trước nửa sau
    late = day_i(args.late_start)
    evl = np.where(ev & (d["tday"] >= late))[0]
    L += [f"\n## Huấn luyện lại (đánh giá ≥ {args.late_start}, {len(evl):,} hàng, ≥ 1 mm)\n",
          "| Biến thể | train ≤ " + args.train_end + " | train ≤ ngày trước " + args.late_start + " |", "|---|---|---|"]
    tr_late = np.where(has_label & has_fc & (d["tday"] < late - 7))[0]   # chừa 7 ngày: hạn tối đa 5 ngày
    bcl = np.mean((ref[1][evl] - y[evl]) ** 2)
    for name in ("v1", "+cons"):
        b_old = 1 - np.mean((fit_p(name, tri, evl) - y[evl]) ** 2) / bcl
        b_new = 1 - np.mean((fit_p(name, tr_late, evl) - y[evl]) ** 2) / bcl
        L.append(f"| {name} | {b_old:.3f} | {b_new:.3f} |")
        print(f"huấn luyện lại {name}: {b_old:.3f} → {b_new:.3f} (train {len(tri):,} → {len(tr_late):,})", flush=True)
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text("\n".join(L) + "\n", encoding="utf-8")
    print(f"đã ghi {args.out}")


if __name__ == "__main__":
    main()
