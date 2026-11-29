from datetime import date

import numpy as np

from rainfall.common.config import MODELS
from rainfall.model.region_model import FEATURES, apply, group_features, region_of
from rainfall.serving.region_forecast import region_rows


def test_region_of_matches_nea_centroids():
    assert region_of(1.36, 103.95) == "east" and region_of(1.43, 103.82) == "north" and region_of(1.33, 103.70) == "west"


def test_group_features_shape_and_missing():
    fc = np.array([[0.0, 12.0, np.nan, 3.0, 1.0], [5.0, np.nan, np.nan, 0.5, 0.0]])
    x = group_features(fc, np.array([1.0, np.nan]), np.array([np.nan, np.nan]), 11, 2, "east")
    assert x.shape == (len(FEATURES),) and np.isfinite(x).all()
    i = FEATURES.index("max_log1p_" + MODELS[1])
    assert abs(x[i] - np.log1p(12.0)) < 1e-12
    assert x[FEATURES.index("frac_ge_10")] == 1 / 7                 # 7 cặp (trạm, mô hình) có số, 1 cặp ≥ 10 mm
    assert x[FEATURES.index("lead_2")] == 1 and x[FEATURES.index("region_east")] == 1
    # vùng không có mô hình nào: vẫn hữu hạn
    assert np.isfinite(group_features(np.full((3, 5), np.nan), np.full(3, np.nan), np.full(3, np.nan), 1, 1, "west")).all()


def test_region_rows_groups_and_applies():
    n = len(FEATURES)
    m = {"model_version": "cal-region-x", "leads": [1, 2, 3, 4, 5], "scaler_mean": [0.0] * n, "scaler_scale": [1.0] * n,
         "heads": {str(t): {"coef": [0.0] * n, "intercept": 0.0} for t in (1, 10, 25)},
         "clim": {str(t): {"east|11": 0.5} for t in (1, 10, 25)}}
    d = date(2026, 11, 29)
    rows = [(d, 1, 1.36, 103.95, 1, 2, None, 3, 4, 0.0, 0.0), (d, 1, 1.35, 103.96, 0, 0, 0, 0, 0, None, None),
            (d, 1, 1.43, 103.82, 9, 9, 9, 9, 9, 1.0, 2.0), (d, 7, 1.43, 103.82, 1, 1, 1, 1, 1, 0.0, 0.0)]
    out = region_rows(m, rows)
    assert [(r[2], r[4]) for r in out] == [("east", 2), ("north", 1)]   # hạn 7 bị bỏ
    assert out[0][5] == 0.5 and out[0][8] == 0.5 and out[1][8] is None  # hệ số 0 → 0,5; khí hậu thiếu → None
    assert abs(apply(m, np.zeros((1, n)))[25][0] - 0.5) < 1e-12
