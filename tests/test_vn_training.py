import numpy as np

from rainfall.vn.build_training_set import compose
from rainfall.vn.config import FRESH_HOURS, RUN_LATENCY_H, region, stations
from rainfall.vn.ingest_forecast import halves
from rainfall.vn.ingest_ogimet import months


def test_ngay_mua_19h_den_19h():
    t = np.arange(72.0)                       # giá trị = chỉ số giờ, bắt đầu 00Z ngày 0
    w = compose(t, t, 1 * 24 + 12)            # ngày mưa kết thúc 12Z ngày 1
    assert w[0] == 13 and w[-1] == 36 and len(w) == 24     # 13Z ngày 0 … 12Z ngày 1


def test_khong_dung_lan_chay_chua_cong_bo():
    fresh, older = np.full(72, 1.0), np.full(72, 2.0)
    w = compose(fresh, older, 36)
    assert (w[:FRESH_HOURS] == 1).all() and (w[FRESH_HOURS:] == 2).all()
    for h in range(1, 25):                    # init muộn nhất (so với giờ phát hành) + độ trễ công bố ≤ 0
        init = h - 24 if h <= FRESH_HOURS else h - 48
        assert init + RUN_LATENCY_H <= 0


def test_ngoai_khoang_la_nan():
    t = np.zeros(48)
    assert np.isnan(compose(t, t, 12)).all() and np.isnan(compose(t, t, 60)).all()


def test_danh_muc_tram_va_mien():
    st = stations()
    assert len({s["wmo"] for s in st}) == len(st) == 33
    assert all(region(s["lat"], s["lon"]) == s["region"] for s in st)


def test_chia_khoang():
    from datetime import date
    h = halves(date(2024, 2, 5), date(2025, 1, 10))
    assert h == [(date(2024, 2, 5), date(2024, 6, 30)), (date(2024, 7, 1), date(2024, 12, 31)),
                 (date(2025, 1, 1), date(2025, 1, 10))]
    assert months("2025-11", "2026-02") == [(2025, 11), (2025, 12), (2026, 1), (2026, 2)]
