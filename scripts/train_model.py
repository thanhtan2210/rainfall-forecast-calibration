"""Huấn luyện và lưu cal-v1-pooled (hạn 1–5) → models/cal-v1-pooled/<version>/, dùng cho job áp mô hình streaming.

Cùng dữ liệu, cùng chia tập và CÙNG HÀM với scripts/baseline.py (`fit_cal`, `features`, `Clim`): train = hàng
gold.training_set có nhãn, ≥ 1 mô hình đủ 24 giờ, ngày mục tiêu ≤ --train-end; lead_d one-hot. Lưu dạng JSON thuần (không
pickle) để job Spark (không có numpy) áp được bằng biểu thức SQL:

  model.json         hệ số StandardScaler / LogisticRegression / LinearRegression (log1p), smearing, ngưỡng F1, danh
                     sách feature theo thứ tự, phiên bản, dấu vân tay tập train
  climatology.json   clim-smooth (short) của baseline (cửa sổ ±15 ngày, ≥ 20 ngày mới dùng của trạm, ngược lại gộp
                     trạm) — tham chiếu BSS và nền cho hạn 6–7 (raw kéo về climatology, xem streaming_serve_score.py)
  CURRENT            (ở models/cal-v1-pooled/) tên phiên bản mặc định cho job áp mô hình

Phiên bản = cal-v1-pooled-<train_end yyyymmdd>-<8 ký tự sha256 của tham số làm tròn 10 chữ số có nghĩa>. Sau khi lưu, đọc lại JSON và áp bằng numpy
thuần trên mọi hàng train + test: phải trùng dự báo của `fit_cal` (|Δ xác suất| < 1e-9), nếu không thì thoát mã 1.

  .venv/Scripts/python scripts/train_model.py [--train-end 2025-09-30] [--clim-short-start 2024-01-25]
"""
import argparse
import hashlib
import io
import json
import sys
from datetime import date, datetime, timezone
from pathlib import Path

import numpy as np
import sklearn

sys.path.insert(0, str(Path(__file__).resolve().parent))
import baseline as B  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
METHOD = "cal-v1-pooled"
HASH_DIGITS = 10   # số chữ số có nghĩa khi tính mã phiên bản


def round_sig(x, digits: int = HASH_DIGITS):
    """Làm tròn mọi số thực trong cấu trúc lồng nhau đến `digits` chữ số có nghĩa (chỉ để tính hash)."""
    if isinstance(x, float):
        return float(f"{x:.{digits}g}") + 0.0   # + 0.0: -0.0 → 0.0
    if isinstance(x, dict):
        return {k: round_sig(v, digits) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [round_sig(v, digits) for v in x]
    return x


def apply_json(m: dict, X: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Áp model.json lên ma trận feature thô (chưa chuẩn hóa): (xác suất, lượng trung vị, lượng trung bình)."""
    Z = (X - np.array(m["scaler_mean"])) / np.array(m["scaler_scale"])
    p = 1.0 / (1.0 + np.exp(-(Z @ np.array(m["logit_coef"]) + m["logit_intercept"])))
    pl = Z @ np.array(m["ols_coef"]) + m["ols_intercept"]
    return p, np.maximum(np.expm1(pl), 0), np.maximum(np.exp(pl) * m["smear"] - 1, 0)


def main() -> None:
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-dir", default=str(ROOT / "data"))
    ap.add_argument("--train-end", default="2025-09-30")
    ap.add_argument("--test-start", default="2025-10-01")
    ap.add_argument("--clim-short-start", default="2024-01-25")
    ap.add_argument("--out-dir", default=str(ROOT / "models" / METHOD))
    args = ap.parse_args()
    day_i = lambda s: (date.fromisoformat(s) - B.EPOCH).days  # noqa: E731
    tr_end, te_start = day_i(args.train_end), day_i(args.test_start)
    data = Path(args.data_dir)

    d = B.load(data)
    has_label = ~np.isnan(d["rain_mm"])
    fc_mat = np.column_stack([d[f"fcst_{m}_mm"] for m in B.MODELS])
    has_fc = ~np.all(np.isnan(fc_mat), axis=1)
    train = has_label & has_fc & (d["tday"] <= tr_end)
    test = has_label & has_fc & (d["tday"] >= te_start)
    y = (d["rain_mm"] >= 1).astype(float)
    tri, tei = np.where(train)[0], np.where(test | train)[0]   # như baseline.py
    p, a_med, a_mean, thr, smear, (sc, lr, ols) = B.fit_cal(d, y, tri, tei, True)

    names = B.FEATURE_NAMES + [f"lead_d_{l}" for l in B.LEADS]
    params = {"scaler_mean": sc.mean_.tolist(), "scaler_scale": sc.scale_.tolist(),
              "logit_coef": lr.coef_[0].tolist(), "logit_intercept": float(lr.intercept_[0]),
              "ols_coef": ols.coef_.tolist(), "ols_intercept": float(ols.intercept_), "smear": smear}
    # Mã phiên bản chỉ băm tham số đã làm tròn 10 chữ số có nghĩa: numpy/scipy/hệ điều hành khác nhau cho hệ số lệch ~1e-13
    # (thứ tự cộng dấu phẩy động), vẫn cùng mô hình; model.json lưu hệ số ĐẦY ĐỦ. Xem docs/streaming_setup.md.
    sha = hashlib.sha256(json.dumps(round_sig(params), sort_keys=True).encode("utf-8")).hexdigest()[:8]
    version = f"{METHOD}-{args.train_end.replace('-', '')}-{sha}"
    fp = {"rows": int(train.sum()), "stations": int(len(set(d["station_id"][train]))),
          "target_day_min": B.day_str(d["tday"][train].min()), "target_day_max": B.day_str(d["tday"][train].max()),
          "rain_mm_sum": round(float(np.sum(d["rain_mm"][train])), 3), "y_mean": float(np.mean(y[train]))}
    model = {"model_version": version, "method": METHOD, "leads": B.LEADS, "models": B.MODELS,
             "features": names, "feature_doc": {
                 "log1p_fcst_<m>": "log(1 + gold.fcst_nwp_daily.rain_mm, parity, is_complete); thiếu → trung bình các log1p còn lại",
                 "sin_month/cos_month": "sin/cos(2π · tháng của ngày mục tiêu / 12)",
                 "log1p_obs_rain_<h>": "log(1 + tổng mưa silver.obs_rain_hourly h giờ kết thúc 07:00 SGT ngày phát hành); NULL → 0",
                 "obs_missing": "1 nếu một trong ba tổng obs là NULL", "lead_d_<l>": "one-hot hạn"},
             **params, "threshold_f1": float(thr), "train_end": args.train_end, "train_fingerprint": fp,
             "created_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
             "sklearn_version": sklearn.__version__, "numpy_version": np.__version__,
             "source": "scripts/baseline.py:fit_cal (lead_onehot=True), scripts/train_model.py"}

    st, td, rr = B.load_clim_source(data, day_i(args.clim_short_start), tr_end)
    c = B.Clim(st, td, rr)
    clim = {"name": "clim-smooth (short)", "start": args.clim_short_start, "end": args.train_end,
            "min_n": B.CLIM_MIN_N, "half_window": B.CLIM_HALF_WINDOW,
            "doy_index": "chỉ số 0…365 của (tháng, ngày) trong năm nhuận 2000",
            "stations": sorted(c.names, key=c.names.get),
            "win_n": c.win[0].tolist(), "win_wet": c.win[1].tolist(), "win_rain": c.win[2].tolist(),
            "pooled_n": c.pwin[0].tolist(), "pooled_wet": c.pwin[1].tolist(), "pooled_rain": c.pwin[2].tolist()}

    out = Path(args.out_dir) / version
    out.mkdir(parents=True, exist_ok=True)
    (out / "model.json").write_text(json.dumps(model, ensure_ascii=False, indent=1), encoding="utf-8")
    (out / "climatology.json").write_text(json.dumps(clim, ensure_ascii=False), encoding="utf-8")
    (Path(args.out_dir) / "CURRENT").write_text(version + "\n", encoding="utf-8")

    # kiểm: JSON đọc lại, áp bằng numpy thuần == fit_cal
    m2 = json.loads((out / "model.json").read_text(encoding="utf-8"))
    p2, an2, as2 = apply_json(m2, B.features(d, tei, True))
    dp, da = float(np.max(np.abs(p2 - p))), float(np.max(np.abs(as2 - a_mean)))
    te_only = test[tei]
    print(f"{version}: train {fp['rows']:,} hàng ({fp['target_day_min']} → {fp['target_day_max']}), smearing {smear:.3f}, "
          f"ngưỡng F1 {thr:.2f}; test có nhãn {int(te_only.sum()):,} hàng")
    print(f"model.json áp lại so với fit_cal (train + test): max |Δp| = {dp:.2e}, max |Δ lượng trung bình| = {da:.2e}")
    print(f"climatology: {c.n_days:,} (trạm, ngày), {c.n_stations} trạm → {out}")
    if dp >= 1e-9 or da >= 1e-9:
        print("FAIL: mô hình lưu không tái tạo đúng dự báo của baseline")
        sys.exit(1)


if __name__ == "__main__":
    main()
