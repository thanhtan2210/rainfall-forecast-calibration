from datetime import date, timedelta

import numpy as np

import rainfall.vn.train_model as T
from rainfall.vn.config import stations


def fake(n=900, seed=0):
    """Tập train giả có đủ cột như data/vn/gold/training_set.parquet."""
    r = np.random.default_rng(seed)
    st = stations()[:6]
    d = {"wmo": np.array([st[i % 6]["wmo"] for i in range(n)]),
         "region": np.array([st[i % 6]["region"] for i in range(n)]),
         "day": np.array([date(2024, 3, 1) + timedelta(days=i // 6) for i in range(n)], dtype=object),
         "lead_d": r.integers(1, 4, n).astype(float)}
    signal = r.gamma(.6, 8, n)
    for c in T.FCST:
        d[c] = signal * r.uniform(.5, 1.5, n)
    d["fcst_ecmwf_aifs025_single_mm"][::2] = np.nan          # mô hình thiếu một nửa như thật
    for c in T.LOG_COLS:
        d[c] = r.gamma(.6, 8, n)
    for c in T.RAW_COLS:
        d.setdefault(c, r.normal(size=n))
    d["st_slp"][::7] = np.nan
    d["rain_mm"] = signal * r.uniform(0, 2, n)
    return d


def small(monkeypatch):
    monkeypatch.setattr(T, "GB_PARAMS", {**T.GB_PARAMS, "max_iter": 20, "min_samples_leaf": 20})
    monkeypatch.setattr(T, "GB_SEEDS", (0,))
    monkeypatch.setattr(T, "THRESHOLDS", (1, 5))


def test_train_hai_lan_giong_nhau(monkeypatch):
    small(monkeypatch)
    d = fake()
    a, b = T.train(d), T.train(d)
    assert a[0] == b[0] and a[2] == b[2]
    X, _ = T.features(d)
    for mm in a[1]:
        assert np.array_equal(T.apply_gb(a[1][mm], X), T.apply_gb(b[1][mm], X))


def test_model_da_luu_cho_cung_ket_qua(monkeypatch, tmp_path):
    import json

    import joblib
    small(monkeypatch)
    d = fake()
    lr, gbs, _ = T.train(d)
    (tmp_path / "lr.json").write_text(json.dumps(lr), encoding="utf-8")
    for mm, g in gbs.items():
        joblib.dump(g, tmp_path / f"gb_{mm}.joblib")
    X, _ = T.features(d)
    wmo = d["wmo"].astype(str)
    got = T.predict(tmp_path, d)
    for mm in gbs:
        want = (T.apply_lr(lr["models"][mm], X, wmo) + T.apply_gb(gbs[mm], X)) / 2
        assert np.allclose(got[int(mm)], want, atol=1e-12)


def test_nguong_ket_luan():
    p = np.r_[np.full(100, .95), np.full(100, .62)]
    y = np.r_[np.ones(100), np.r_[np.ones(55), np.zeros(45)]].astype(int)
    c = T.conclusion_cut(p, y)
    assert .6 < c <= .95 and T.conclusion_cut(p[:100], y[:100]) <= c   # bỏ nhóm 0.62 (đúng 55%), giữ nhóm 0.95
    assert T.conclusion_cut(np.full(100, .6), np.r_[np.ones(55), np.zeros(45)].astype(int)) == 1.0


def test_khoi_cv_khong_chong_nhau():
    days = np.array([date(2024, 1, 1) + timedelta(days=i) for i in range(500)], dtype=object)
    o = np.array([x.toordinal() for x in days])
    for tr, te in T.folds(days):
        assert not (tr & te).any()
        assert np.abs(o[tr][:, None] - o[te][None, :]).min() > T.CV_GAP_DAYS


def test_ban_tin_va_ket_luan():
    from datetime import datetime, timezone

    from rainfall.vn.serve_forecast import decide, default_issue
    assert default_issue(datetime(2026, 12, 22, 13, 30, tzinfo=timezone.utc)) == date(2026, 12, 22)
    assert default_issue(datetime(2026, 12, 23, 2, 0, tzinfo=timezone.utc)) == date(2026, 12, 22)
    assert decide(np.array([.9, .1, .6]), np.array([.8, .8, .8])) == ["rain", "dry", "uncertain"]
