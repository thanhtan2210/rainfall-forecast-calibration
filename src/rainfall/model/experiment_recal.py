"""Thí nghiệm: hiệu chỉnh lại theo mùa gió (Platt trên logit) có làm xác suất "đúng nghĩa" hơn không?

Ba đoạn thời gian liên tiếp trên gold.training_set (hạn 1–5, cal-v1-pooled cùng hàm `fit_cal` của baseline):
  train  ≤ --train-end            huấn luyện mô hình gốc
  recal  (train-end, --recal-end]  học hiệu chỉnh: (a) Platt chung, (b) Platt riêng mỗi mùa
  test   > --recal-end             chấm: ECE (10 khoảng), BSS so với tần suất theo tháng của train, theo mùa và tổng

Mùa: NE = tháng 12–3 (gió mùa Đông Bắc), SW = 6–9 (Tây Nam), INTER = 4–5, 10–11 (giao mùa).
Chỉ in bảng; quyết định có đưa vào serving hay không dựa trên kết quả (docs/operations/changelog.md).

  python -m rainfall.model.experiment_recal [--train-end 2025-03-31] [--recal-end 2026-03-31]
"""
import argparse
import io
import sys
from datetime import date
from pathlib import Path

import numpy as np

from rainfall.common.paths import ROOT

SEASON = {**{m: "NE" for m in (12, 1, 2, 3)}, **{m: "SW" for m in (6, 7, 8, 9)}, **{m: "INTER" for m in (4, 5, 10, 11)}}


def ece(p: np.ndarray, y: np.ndarray, bins: int = 10) -> float:
    """Sai số hiệu chỉnh kỳ vọng: trung bình có trọng số |P trung bình − tần suất thực| trên 10 khoảng đều."""
    idx = np.minimum((p * bins).astype(int), bins - 1)
    return float(sum(abs(p[idx == b].mean() - y[idx == b].mean()) * (idx == b).sum() for b in range(bins) if (idx == b).any()) / len(p))


def platt(p: np.ndarray, y: np.ndarray):
    from sklearn.linear_model import LogisticRegression
    z = np.log(np.clip(p, 1e-4, 1 - 1e-4) / (1 - np.clip(p, 1e-4, 1 - 1e-4)))[:, None]
    lr = LogisticRegression(C=1e4, max_iter=1000).fit(z, y)
    return lambda q: lr.predict_proba(np.log(np.clip(q, 1e-4, 1 - 1e-4) / (1 - np.clip(q, 1e-4, 1 - 1e-4)))[:, None])[:, 1]


def main() -> None:
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-dir", default=str(ROOT / "data"))
    ap.add_argument("--train-end", default="2025-03-31")
    ap.add_argument("--recal-end", default="2026-03-31")
    args = ap.parse_args()
    from rainfall.model import baseline as B
    day = lambda s: (date.fromisoformat(s) - B.EPOCH).days  # noqa: E731
    d = B.load(Path(args.data_dir))
    fc = np.column_stack([d[f"fcst_{m}_mm"] for m in B.MODELS])
    ok = np.isfinite(d["rain_mm"]) & ~np.all(np.isnan(fc), axis=1)
    tr = np.where(ok & (d["tday"] <= day(args.train_end)))[0]
    rc = np.where(ok & (d["tday"] > day(args.train_end)) & (d["tday"] <= day(args.recal_end)))[0]
    te = np.where(ok & (d["tday"] > day(args.recal_end)))[0]
    season = np.array([SEASON[int(m)] for m in d["tmonth"]])
    print(f"train {len(tr):,} · recal {len(rc):,} · test {len(te):,} hàng")
    for t in (1, 10, 25):
        y = (d["rain_mm"] >= t).astype(float)
        both = np.concatenate([rc, te])
        p_all = B.fit_cal(d, y, tr, both, True)[0]
        p_rc, p_te = p_all[:len(rc)], p_all[len(rc):]
        g = platt(p_rc, y[rc])
        by_s = {s: platt(p_rc[season[rc] == s], y[rc][season[rc] == s]) for s in SEASON.values()}
        p_g = g(p_te)
        p_s = np.empty_like(p_te)
        for s, f in by_s.items():
            m = season[te] == s
            if m.any():
                p_s[m] = f(p_te[m])
        clim = np.array([y[tr][d["tmonth"][tr] == mo].mean() for mo in range(1, 13)])
        pc = clim[d["tmonth"][te].astype(int) - 1]
        yt = y[te]
        print(f"\n≥ {t} mm (tần suất test {yt.mean():.0%})")
        print(f"{'':10} {'ECE gốc':>8} {'ECE chung':>10} {'ECE mùa':>8} | {'BSS gốc':>8} {'BSS chung':>10} {'BSS mùa':>8}")
        for s in ("ALL", "NE", "INTER", "SW"):
            m = np.ones(len(te), bool) if s == "ALL" else season[te] == s
            if m.sum() < 500:
                continue
            bs = lambda p, m=m, yt=yt, pc=pc: 1 - np.mean((p[m] - yt[m]) ** 2) / np.mean((pc[m] - yt[m]) ** 2)  # noqa: E731
            print(f"{s:10} {ece(p_te[m], yt[m]):8.3f} {ece(p_g[m], yt[m]):10.3f} {ece(p_s[m], yt[m]):8.3f} | "
                  f"{bs(p_te):+8.3f} {bs(p_g):+10.3f} {bs(p_s):+8.3f}")


if __name__ == "__main__":
    main()
