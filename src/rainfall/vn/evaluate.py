"""Chấm model Việt Nam (CURRENT hoặc --version) trên giai đoạn kiểm tra cuối (từ HOLDOUT_START), không train lại.

Báo theo hạn và ngưỡng mưa: luôn đoán lớp đông, mưa dự báo thô (trung bình các mô hình ≥ ngưỡng), LR, GB, ghép;
mọi ngày kèm khoảng tin cậy 95% (bootstrap theo tuần); ngày có kết luận kèm độ phủ; tỷ lệ bắt được ngày mưa;
theo miền và theo tháng. Ghi thêm models/vn-v1/<phiên bản>/holdout.json.

  python -m rainfall.vn.evaluate
"""
import argparse
import json
import sys

import numpy as np

from rainfall.vn.config import MODEL_DIR
from rainfall.vn.train_model import FCST, HOLDOUT_START, REGIONS, load, predict_parts

REG_VI = {"bac": "Bắc", "trung": "Trung", "nam": "Nam"}


def week_ci(ok: np.ndarray, week: np.ndarray, n: int = 2000) -> list[float]:
    u, iv = np.unique(week, return_inverse=True)
    a, c = np.bincount(iv, ok), np.bincount(iv)
    W = np.random.default_rng(0).integers(0, len(u), (n, len(u)))
    return np.percentile(a[W].sum(1) / c[W].sum(1), [2.5, 97.5]).round(4).tolist()


def score(y, p, cut, week) -> dict:
    ok = (p >= 0.5) == y
    c = np.maximum(p, 1 - p) >= cut
    return {"n": int(len(y)), "acc": round(float(ok.mean()), 4), "ci": week_ci(ok, week),
            "concl_acc": round(float(ok[c].mean()), 4) if c.any() else None, "coverage": round(float(c.mean()), 4),
            "recall": round(float((p[y == 1] >= 0.5).mean()), 4) if (y == 1).any() else None,
            "rain_call_right": round(float(y[p >= 0.5].mean()), 4) if (p >= 0.5).any() else None,
            "dry_call_right": round(float(1 - y[p < 0.5].mean()), 4) if (p < 0.5).any() else None}


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--version", default=None)
    a = ap.parse_args()
    version = a.version or (MODEL_DIR / "CURRENT").read_text(encoding="utf-8").strip()
    mdir = MODEL_DIR / version
    meta = json.loads((mdir / "meta.json").read_text(encoding="utf-8"))
    d = load()
    keep = np.array([x >= HOLDOUT_START for x in d["day"]])
    d = {k: v[keep] for k, v in d.items()}
    parts = predict_parts(mdir, d)
    rain = np.asarray(d["rain_mm"], float)
    lead, reg = np.asarray(d["lead_d"]), np.asarray(d["region"]).astype(str)
    month = np.array([x.month for x in d["day"]])
    week = np.array([x.toordinal() // 7 for x in d["day"]])
    raw = np.nanmean(np.column_stack([np.asarray(d[c], float) for c in FCST]), 1)
    print(f"{version}: kiểm tra cuối {min(d['day'])} … {max(d['day'])}, {keep.sum():,} dòng, "
          f"{len(set(d['wmo']))} trạm (chấm một lần)\n")
    out = {"version": version, "rows": int(keep.sum()), "results": {}}
    for mm, (plr, pgb) in parts.items():
        y = (rain >= mm).astype(int)
        p = (plr + pgb) / 2
        cut = np.array([meta["conclusion_cut"][str(mm)][r] for r in reg])
        for k in sorted(set(lead.tolist())):
            m = lead == k
            base = max(y[m].mean(), 1 - y[m].mean())
            r = {"base": round(float(base), 4),
                 "raw": round(float(((raw[m] >= mm) == y[m]).mean()), 4),
                 "lr": round(float(((plr[m] >= .5) == y[m]).mean()), 4),
                 "gb": round(float(((pgb[m] >= .5) == y[m]).mean()), 4),
                 "blend": score(y[m], p[m], cut[m], week[m]),
                 "region": {g: score(y[m & (reg == g)], p[m & (reg == g)], cut[m & (reg == g)], week[m & (reg == g)])
                            for g in REGIONS if (m & (reg == g)).any()},
                 "month": {int(t): score(y[m & (month == t)], p[m & (month == t)], cut[m & (month == t)],
                                         week[m & (month == t)]) for t in sorted(set(month[m].tolist()))}}
            out["results"][f"{mm}mm_lead{k}"] = r
            b = r["blend"]
            print(f"≥{mm} mm, trước {k} ngày ({b['n']:,} dòng): luôn đoán lớp đông {r['base']:.1%} | thô {r['raw']:.1%} | "
                  f"LR {r['lr']:.1%} | GB {r['gb']:.1%} | ghép {b['acc']:.1%} [{b['ci'][0]:.1%}–{b['ci'][1]:.1%}] | "
                  f"kết luận {b['concl_acc']:.1%} phủ {b['coverage']:.1%} | bắt mưa {b['recall']:.1%}")
            print("   miền: " + "; ".join(f"{REG_VI[g]} {s['acc']:.1%} / kết luận {s['concl_acc']:.1%} phủ {s['coverage']:.0%}"
                                          for g, s in r["region"].items()))
            if mm == 1 and k == 1:
                print("   tháng: " + "; ".join(f"{t}: {s['acc']:.1%} / {s['concl_acc']:.1%} phủ {s['coverage']:.0%}"
                                               for t, s in r["month"].items()))
    rep = mdir / "holdout.json"
    rep.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n→ {rep}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
