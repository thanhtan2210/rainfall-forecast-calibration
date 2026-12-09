"""Mô hình lưu JSON (train_model) áp lại bằng numpy = sklearn; feature hạn xa; climatology và ngưỡng F1 (baseline)."""
import numpy as np
import pytest
from sklearn.linear_model import LinearRegression, LogisticRegression
from sklearn.preprocessing import StandardScaler

from rainfall.common.config import MODELS
from rainfall.model import baseline as B
from rainfall.model.train_model import apply_heads, apply_json, far_features, round_sig


@pytest.fixture(scope="module")
def fitted():
    rng = np.random.default_rng(0)
    X = rng.normal(size=(500, 6)) * [1, 2, 3, 0.5, 1, 4] + [0, 1, -2, 0, 3, 0]
    y = (X[:, 0] + 0.5 * X[:, 1] + rng.normal(size=500) > 0.5).astype(float)
    y10 = (X[:, 0] > 1.2).astype(float)
    amt = np.exp(np.clip(X[:, 0], -3, 3))
    sc = StandardScaler().fit(X)
    Z = sc.transform(X)
    lr, lr10 = LogisticRegression(max_iter=5000).fit(Z, y), LogisticRegression(max_iter=5000).fit(Z, y10)
    ols = LinearRegression().fit(Z, np.log1p(amt))
    m = {"scaler_mean": sc.mean_.tolist(), "scaler_scale": sc.scale_.tolist(),
         "logit_coef": lr.coef_[0].tolist(), "logit_intercept": float(lr.intercept_[0]),
         "ols_coef": ols.coef_.tolist(), "ols_intercept": float(ols.intercept_), "smear": 1.1,
         "heads": {"10": {"logit_coef": lr10.coef_[0].tolist(), "logit_intercept": float(lr10.intercept_[0])}}}
    return X, Z, m, lr, lr10, ols


def test_apply_json_matches_sklearn(fitted):
    X, Z, m, lr, _, ols = fitted
    p, med, mean = apply_json(m, X)
    assert np.max(np.abs(p - lr.predict_proba(Z)[:, 1])) < 1e-12
    pl = ols.predict(Z)
    assert np.allclose(med, np.maximum(np.expm1(pl), 0)) and np.allclose(mean, np.maximum(np.exp(pl) * 1.1 - 1, 0))
    assert (med >= 0).all() and (mean >= 0).all()


def test_apply_heads_matches_sklearn(fitted):
    X, Z, m, _, lr10, _ = fitted
    hp = apply_heads(m, X)
    assert set(hp) == {"10"} and np.max(np.abs(hp["10"] - lr10.predict_proba(Z)[:, 1])) < 1e-12
    assert apply_heads({k: v for k, v in m.items() if k != "heads"}, X) == {}


def test_round_sig_stable_hash_input():
    assert round_sig({"a": [0.1 + 0.2, -0.0], "b": 1}) == {"a": [0.3, 0.0], "b": 1}


def _d(fc_rows, month=6, obs=(1.0, 2.0, None)):
    n = len(fc_rows)
    d = {f"fcst_{m}_mm": np.array([r[i] for r in fc_rows], dtype=float) for i, m in enumerate(MODELS)}
    d["tmonth"] = np.full(n, month, dtype=float)
    for h, v in zip((24, 72, 168), obs):
        d[f"obs_rain_{h}h"] = np.full(n, np.nan if v is None else v)
    return d


def test_far_features():
    nan = np.nan
    d = _d([(nan, nan, 3.0, nan, nan), (0.0, 2.0, nan, nan, nan), (nan,) * 5])
    X = far_features(d, np.arange(3), np.array([0.5, 0.995, 0.2]))
    assert X.shape == (3, 9)
    assert X[0, 0] == pytest.approx(0.0) and X[1, 0] == pytest.approx(np.log(0.99 / 0.01))   # logit, kẹp 0,01–0,99
    assert X[0, 1] == pytest.approx(np.log1p(3.0)) and X[0, 2] == 1.0                         # chỉ GEM: mean, frac
    assert X[1, 1] == pytest.approx(np.log1p(2.0) / 2) and X[1, 2] == 0.5
    assert np.isnan(X[2, 1]) and np.isnan(X[2, 2])                                           # không có mô hình nào
    assert X[0, 8] == 1.0 and X[0, 5] == pytest.approx(np.log1p(1.0))                        # obs 168h thiếu → cờ


def test_best_f1_threshold_separable():
    p = np.array([0.1, 0.2, 0.3, 0.7, 0.8, 0.9])
    y = np.array([0, 0, 0, 1, 1, 1])
    thr = B.best_f1_threshold(p, y)
    assert 0.3 < thr <= 0.7


def test_clim_smooth_fallback_to_pooled():
    # trạm A có đủ ngày (mưa mọi ngày), trạm B chỉ 3 ngày → B dùng bản gộp trạm
    days = np.arange(19000, 19000 + 60)
    st = np.array(["A"] * len(days) + ["B"] * 3, dtype=object)
    td = np.concatenate([days, days[:3]])
    rr = np.concatenate([np.full(len(days), 5.0), np.zeros(3)])
    c = B.Clim(st, td, rr)
    p, amt, fb = c.predict("smooth", np.array(["A", "B", "Z"], dtype=object), np.array([days[30]] * 3))
    assert p[0] == 1.0 and not fb[0]
    assert fb[1] and fb[2] and 0.9 < p[1] <= 1.0                                              # gộp: gần như toàn A
    assert amt[0] == pytest.approx(5.0)
