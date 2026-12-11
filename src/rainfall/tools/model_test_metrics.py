"""Áp mô hình đã lưu (models/cal-v1-pooled) lên tập đánh giá test của baseline.py, in BSS / AUC / MAE theo hạn.

Dùng sau mỗi lần `python -m rainfall.model.train_model` để so với dòng `cal-v1-pooled (gộp hạn)` của docs/results/baseline_results.md
(cùng tập đánh giá: ngày mục tiêu ≥ --test-start, đủ mọi mô hình và có mưa hôm trước; BSS so với clim-smooth short lưu kèm
mô hình). Áp bằng model.json (train_model.apply_json), không huấn luyện lại.

  python -m rainfall.tools.model_test_metrics [--model-version cal-v1-pooled-20250930-b904873f] [--test-start 2025-10-01]
"""
import argparse
import io
import json
import sys
from collections.abc import Callable
from datetime import date
from pathlib import Path

import numpy as np
from sklearn.metrics import roc_auc_score

from rainfall.common.paths import ROOT
from rainfall.model import baseline as B  # noqa: E402
from rainfall.model.train_model import apply_json  # noqa: E402


def main() -> None:
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-dir", type=Path, default=ROOT / "data")
    ap.add_argument("--model-dir", type=Path, default=ROOT / "models/cal-v1-pooled")
    ap.add_argument("--model-version", help="mặc định: <model-dir>/CURRENT")
    ap.add_argument("--test-start", default="2025-10-01")
    args = ap.parse_args()
    cur = args.model_dir / "CURRENT"
    if not args.model_version and not cur.exists():
        sys.exit(f"LỖI: không thấy {cur}. Dựng mô hình: python -m rainfall.model.train_model (docs/operations/streaming_setup.md mục 11.1)")
    version = args.model_version or cur.read_text(encoding="utf-8").strip()
    m = json.loads((args.model_dir / version / "model.json").read_text(encoding="utf-8"))
    c = json.loads((args.model_dir / version / "climatology.json").read_text(encoding="utf-8"))
    B.MODELS = m["models"]
    d = B.load(args.data_dir)

    def day_i(s: str) -> int:
        return (date.fromisoformat(s) - B.EPOCH).days

    fc = np.column_stack([d[f"fcst_{x}_mm"] for x in B.MODELS])
    ev = np.where(~np.isnan(d["rain_mm"]) & (d["tday"] >= day_i(args.test_start)) & ~np.isnan(fc).any(axis=1)
                  & ~np.isnan(d["prev_rain_mm"]))[0]
    p, amed, _ = apply_json(m, B.features(d, ev, True))
    y = (d["rain_mm"][ev] >= 1).astype(float)
    st, td, rr = B.load_clim_source(args.data_dir, day_i(c["start"]), day_i(c["end"]))
    pc = B.Clim(st, td, rr).predict("smooth", d["station_id"][ev], d["tday"][ev])[0]
    lead = d["lead_d"][ev]
    obs = d["rain_mm"][ev]
    leads = sorted({int(x) for x in lead})

    def row(f: Callable[[np.ndarray], float], nd: int = 3) -> str:
        cells = [f(lead == k) for k in leads] + [f(np.ones(len(ev), dtype=bool))]
        return " | ".join(f"{v:.{nd}f}" for v in cells)

    print(f"{version} — tập đánh giá {len(ev):,} hàng (ngày mục tiêu ≥ {args.test_start})\n")
    print("| Chỉ số | " + " | ".join(f"d={k}" for k in leads) + f" | {leads[0]}–{leads[-1]} |")
    print("|---|" + "---|" * (len(leads) + 1))
    print("| BSS | " + row(lambda k: float(1 - np.mean((p[k] - y[k]) ** 2) / np.mean((pc[k] - y[k]) ** 2))) + " |")
    print("| AUC | " + row(lambda k: float(roc_auc_score(y[k], p[k]))) + " |")
    print("| MAE (mm) | " + row(lambda k: float(np.mean(np.abs(amed[k] - obs[k]))), 2) + " |")


if __name__ == "__main__":
    main()
