"""Train model mưa Việt Nam (LR + GB, ghép trung bình) từ data/vn/gold/training_set.parquet → models/vn-v1/<phiên bản>/.

Mỗi ngưỡng mưa (1/5/10 mm) một cặp model, gộp các hạn 1–3 ngày (hạn là một biến). Dữ liệu từ HOLDOUT_START trở đi
không bao giờ dùng để train hay chọn tham số; chỉ rainfall.vn.evaluate chấm trên đó, một lần.

Ngưỡng kết luận: với mỗi (ngưỡng mưa, miền), chọn mức tin cậy max(p, 1−p) nhỏ nhất mà dự báo ngoài mẫu (kiểm tra
chéo theo khối thời gian, trên dữ liệu train) đúng ≥ TARGET. Dưới mức đó hệ thống trả "chưa chắc chắn".

Thư mục phiên bản: lr.json (tham số LR, áp lại bằng numpy), gb_<mm>.joblib, meta.json; CURRENT = tên phiên bản.
Phiên bản = vn-v1-<ngày cuối train yyyymmdd>-<8 ký tự sha256 của tham số LR, ngưỡng kết luận và mã băm file GB>.

  python -m rainfall.vn.train_model
"""
import hashlib
import json
import os
import sys
from datetime import date

import joblib
import numpy as np
import pyarrow.parquet as pq
import sklearn
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression

from rainfall.common.config import MODELS
from rainfall.model.train_model import round_sig
from rainfall.vn.build_training_set import GOLD
from rainfall.vn.config import MODEL_DIR, THRESHOLDS, stations

HOLDOUT_START = date(2026, 4, 5)        # kiểm tra cuối: 4–12/2026, chưa từng xem
TARGET = 0.92                           # độ đúng mục tiêu của những ngày có kết luận (trên kiểm tra chéo)
REGIONS = ("bac", "trung", "nam")
LR_C = 0.05
GB_PARAMS = dict(max_iter=200, learning_rate=0.05, max_leaf_nodes=8, min_samples_leaf=150,
                 l2_regularization=10.0, max_features=0.5)
GB_SEEDS = (0, 1, 2)
CV_FOLDS, CV_GAP_DAYS = 5, 5

FCST = [f"fcst_{m}_mm" for m in MODELS]
LOG_COLS = ["hour_max", "h01_08", "h09_16", "h17_24", "older_mm", "obs_d0", "obs_d1", "obs_d2"]
RAW_COLS = ["lead_d", "lat", "lon", "elev_m", "wet_hours", "nb_rain_log", "nb_wet_frac",
            "shortwave_radiation_mean", "relative_humidity_2m_mean", "relative_humidity_2m_min", "dew_point_2m_mean",
            "st_temp", "st_dewpoint", "st_slp", "st_wind_speed", "st_cloud_okta", "st_u", "st_v", "st_dep_mean24",
            "st_cloud_mean24", "st_dtemp_24h", "st_ddewpoint_24h", "st_dslp_24h"]


def load(path=GOLD) -> dict[str, np.ndarray]:
    t = pq.read_table(path)
    d = {c: t[c].to_numpy(zero_copy_only=False) for c in t.column_names}
    d["day"] = np.array(t["day"].to_pylist(), dtype=object)       # datetime.date
    return d


def features(d: dict) -> tuple[np.ndarray, list[str]]:
    """Ma trận biến (NaN = thiếu) dùng chung cho train và áp model."""
    f = np.column_stack([np.asarray(d[c], float) for c in FCST])
    L = np.log1p(f)
    row = np.nanmean(L, 1)
    Lf = np.where(np.isfinite(L), L, row[:, None])               # mô hình thiếu → trung bình các mô hình còn lại
    doy = np.array([x.timetuple().tm_yday for x in d["day"]]) / 365.25 * 2 * np.pi
    cols = {**{f"log_{c}": Lf[:, i] for i, c in enumerate(FCST)},
            "frac_ge1": np.nanmean(f >= 1, 1), "frac_ge5": np.nanmean(f >= 5, 1),
            "log_std": np.nanstd(L, 1), "log_max": np.nanmax(L, 1), "log_mean": row,
            **{f"log_{c}": np.log1p(np.asarray(d[c], float)) for c in LOG_COLS},
            "obs_d0_missing": np.isnan(np.asarray(d["obs_d0"], float)).astype(float),
            "sin1": np.sin(doy), "cos1": np.cos(doy), "sin2": np.sin(2 * doy), "cos2": np.cos(2 * doy),
            **{c: np.asarray(d[c], float) for c in RAW_COLS}}
    cols["fresh_minus_older"] = cols["log_mean"] - cols["log_older_mm"]
    return np.column_stack(list(cols.values())), list(cols)


def lr_design(X: np.ndarray, wmo: np.ndarray, m: dict) -> np.ndarray:
    """Điền thiếu bằng trung vị lúc train, chuẩn hóa, thêm biến giả theo trạm."""
    Z = np.where(np.isfinite(X), X, np.asarray(m["median"]))
    Z = (Z - np.asarray(m["mean"])) / np.asarray(m["scale"])
    return np.column_stack([Z, (wmo[:, None] == np.asarray(m["stations"])[None, :]).astype(float)])


def fit_lr(X, y, wmo, st) -> dict:
    med = np.nan_to_num(np.nanmedian(X, 0))
    Z = np.where(np.isfinite(X), X, med)
    m = {"median": med.tolist(), "mean": Z.mean(0).tolist(), "scale": np.where(Z.std(0) > 0, Z.std(0), 1).tolist(),
         "stations": st}
    lr = LogisticRegression(C=LR_C, max_iter=5000).fit(lr_design(X, wmo, m), y)
    return m | {"coef": lr.coef_[0].tolist(), "intercept": float(lr.intercept_[0])}


def apply_lr(m: dict, X, wmo) -> np.ndarray:
    return 1 / (1 + np.exp(-(lr_design(X, wmo, m) @ np.asarray(m["coef"]) + m["intercept"])))


def fit_gb(X, y) -> list:
    return [HistGradientBoostingClassifier(**GB_PARAMS, random_state=s).fit(X, y) for s in GB_SEEDS]


def apply_gb(gbs: list, X) -> np.ndarray:
    return np.mean([g.predict_proba(X)[:, 1] for g in gbs], 0)


def folds(days: np.ndarray) -> list[tuple[np.ndarray, np.ndarray]]:
    """Khối thời gian liên tiếp; bỏ CV_GAP_DAYS ngày hai bên khối kiểm tra để hạn 1–3 ngày không rò sang nhau."""
    o = np.array([x.toordinal() for x in days])
    edges = np.quantile(o, np.linspace(0, 1, CV_FOLDS + 1))
    fid = np.clip(np.searchsorted(edges, o, "left") - 1, 0, CV_FOLDS - 1)
    out = []
    for k in range(CV_FOLDS):
        te = fid == k
        lo, hi = o[te].min(), o[te].max()
        out.append(((o < lo - CV_GAP_DAYS) | (o > hi + CV_GAP_DAYS), te))
    return out


def conclusion_cut(p: np.ndarray, y: np.ndarray, target: float = TARGET) -> float:
    """Mức tin cậy nhỏ nhất mà các dự báo có max(p, 1−p) ≥ mức đó đúng ≥ target (1.0 nếu không đạt)."""
    conf, ok = np.maximum(p, 1 - p), (p >= 0.5) == y
    for c in np.arange(0.5, 0.995, 0.005):
        s = conf >= c
        if s.sum() >= 50 and ok[s].mean() >= target:
            return round(float(c), 3)
    return 1.0


def predict_parts(model_dir, d: dict) -> dict[int, tuple[np.ndarray, np.ndarray]]:
    """Áp model đã lưu: {ngưỡng mm: (xác suất LR, xác suất GB)}."""
    lr = json.loads((model_dir / "lr.json").read_text(encoding="utf-8"))
    X, names = features(d)
    assert names == lr["features"], "danh sách biến khác lúc train"
    wmo = np.asarray(d["wmo"]).astype(str)
    return {int(mm): (apply_lr(lr["models"][mm], X, wmo), apply_gb(joblib.load(model_dir / f"gb_{mm}.joblib"), X))
            for mm in lr["models"]}


def predict(model_dir, d: dict) -> dict[int, np.ndarray]:
    """Áp model đã lưu: {ngưỡng mm: xác suất ghép = trung bình LR và GB}."""
    return {mm: (a + b) / 2 for mm, (a, b) in predict_parts(model_dir, d).items()}


def train(d: dict) -> tuple[dict, dict, dict]:
    X, names = features(d)
    wmo = np.asarray(d["wmo"]).astype(str)
    st = sorted({s["wmo"] for s in stations()})
    reg = np.asarray(d["region"]).astype(str)
    lrs, gbs, cuts, cv = {}, {}, {}, {}
    for mm in THRESHOLDS:
        y = (np.asarray(d["rain_mm"], float) >= mm).astype(int)
        oof = np.full(len(y), np.nan)
        for a, b in folds(d["day"]):
            oof[b] = (apply_lr(fit_lr(X[a], y[a], wmo[a], st), X[b], wmo[b]) + apply_gb(fit_gb(X[a], y[a]), X[b])) / 2
        cuts[str(mm)] = {r: conclusion_cut(oof[reg == r], y[reg == r]) for r in REGIONS}
        conf = np.maximum(oof, 1 - oof) >= np.array([cuts[str(mm)][r] for r in reg])
        ok = (oof >= 0.5) == y
        cv[str(mm)] = {"acc": round(float(ok.mean()), 4), "base": round(float(max(y.mean(), 1 - y.mean())), 4),
                       "concl_acc": round(float(ok[conf].mean()), 4), "coverage": round(float(conf.mean()), 4)}
        print(f"≥{mm} mm CV: mọi ngày {cv[str(mm)]['acc']:.2%} (luôn đoán lớp đông {cv[str(mm)]['base']:.2%}) | "
              f"kết luận {cv[str(mm)]['concl_acc']:.2%} phủ {cv[str(mm)]['coverage']:.1%} | ngưỡng {cuts[str(mm)]}",
              flush=True)
        lrs[str(mm)], gbs[str(mm)] = fit_lr(X, y, wmo, st), fit_gb(X, y)
    return {"features": names, "models": lrs}, gbs, {"conclusion_cut": cuts, "cv": cv}


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    d = load()
    keep = np.array([x < HOLDOUT_START for x in d["day"]])
    d = {k: v[keep] for k, v in d.items()}
    end = max(d["day"])
    print(f"train: {keep.sum():,} dòng, {min(d['day'])} … {end} (bỏ ngoài từ {HOLDOUT_START})", flush=True)
    lr, gbs, meta = train(d)
    gb_hash = hashlib.sha256(b"".join(joblib.hash(gbs[k]).encode() for k in sorted(gbs))).hexdigest()
    sha = hashlib.sha256(json.dumps(round_sig([lr, meta["conclusion_cut"], gb_hash]), sort_keys=True)
                         .encode()).hexdigest()[:8]
    version = f"vn-v1-{end:%Y%m%d}-{sha}"
    out = MODEL_DIR / version
    out.mkdir(parents=True, exist_ok=True)
    (out / "lr.json").write_text(json.dumps(lr), encoding="utf-8")
    for mm, g in gbs.items():
        joblib.dump(g, out / f"gb_{mm}.joblib")
    meta |= {"version": version, "train_end": str(end), "holdout_start": str(HOLDOUT_START), "target": TARGET,
             "rows": int(keep.sum()), "sklearn": sklearn.__version__, "lr_C": LR_C, "gb": GB_PARAMS,
             "gb_seeds": list(GB_SEEDS)}
    (out / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp = MODEL_DIR / "CURRENT.tmp"
    tmp.write_text(version + "\n", encoding="utf-8")
    os.replace(tmp, MODEL_DIR / "CURRENT")
    print(f"CURRENT = {version}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
