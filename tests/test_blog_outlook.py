from datetime import date, timedelta

from rainfall.batch.build_blog_posts import category, nearest_region, outlook_text, vs_clim


def _days():
    d0 = date(2026, 11, 28)
    ps = [0.72, 0.4, 0.1, 0.65, 0.5, 0.55, 0.5]
    return [{"day": d0 + timedelta(days=i), "lead": i + 1, "p1": p, "p10": 0.45 if i == 0 else 0.1, "p25": 0.1, "clim": 0.5,
             "mm": 10.0, "frac": 0.8, "low": i >= 5, "n": 88} for i, p in enumerate(ps)]


def test_category_matches_web_thresholds():
    assert category(0.8, 0.5, 0.3) == "heavy"
    assert category(0.7, 0.45, 0.1) == "likelyMod"
    assert category(0.7, 0.2, 0.05) == "likely"
    assert category(0.4, None, None) == "chance"
    assert category(0.2, 0.0, 0.0) == "slight"
    assert category(0.05, 0.0, 0.0) == "dry"


def test_region_and_clim():
    assert nearest_region(1.36, 103.95) == "east"
    assert nearest_region(1.43, 103.82) == "north"
    assert vs_clim(0.7, 0.5) == "above" and vs_clim(0.5, 0.5) == "near" and vs_clim(0.2, 0.5) == "below"
    assert vs_clim(0.5, None) is None


def test_outlook_text_both_languages():
    days = _days()
    regions = [("east", 0.8), ("central", 0.7), ("west", 0.6)]
    raw = {"ECMWF": 4.0, "GFS": 12.5, "GEM": 6.0}
    check = {"p": 0.6, "obs": 0.55, "n": 86}
    t, s, b = outlook_text("vi", date(2026, 11, 27), days, regions, raw, check, date(2026, 11, 26))
    assert "Nhận định dự báo 27/11/2026" in t and "nhiều khả năng mưa vừa" in t
    assert "Thứ Bảy 28/11" in s
    assert "**phía Đông**" in b and "phía Tây" in b
    assert "chênh nhau khá nhiều" in b                           # 12,5 − 4 ≥ 3 mm
    assert "**cao hơn**" in b                                   # 0,72 / 0,5 ≥ 1,25
    assert b.count("\n| ") == 8                                  # dòng đầu bảng + 7 ngày
    assert "(độ tin cậy thấp)" in b
    assert "ngày ít khả năng mưa nhất là Thứ Hai 30/11" in b
    assert "khoảng 80 % số trạm có xác suất" in b
    assert "Hôm qua dự báo đúng đến đâu?" in b and "86 trạm" in b
    t, s, b = outlook_text("en", date(2026, 11, 27), days, regions[:1], {"ECMWF": 4.0}, None, date(2026, 11, 26))
    assert t.startswith("Forecast discussion 27 Nov 2026")
    assert "By region" not in b and "Raw models" not in b and "yesterday" not in b
    assert "(low confidence)" in b
