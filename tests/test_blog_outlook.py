from datetime import date, timedelta

from rainfall.batch.build_blog_posts import (
    category,
    chance_word,
    nearest_region,
    outlook_text,
    rank_text,
    summary_text,
    vs_clim,
    vs_normal,
)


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
    assert s.startswith("Thứ Bảy 28/11: nhiều khả năng mưa vừa (khả năng mưa 72 %).")
    assert "dễ mưa nhất là Thứ Bảy 28/11 (72 %), ít mưa nhất là Thứ Hai 30/11 (10 %)" in s
    assert "Chưa thấy dấu hiệu mưa to." in s and "P(" not in s
    assert "**gần như chắc chắn**" in b
    assert "**phía Đông**" in b and "phía Tây" in b
    assert "chênh nhau khá nhiều" in b                           # 12,5 − 4 ≥ 3 mm
    assert "**cao hơn**" in b                                   # 0,72 / 0,5 ≥ 1,25
    assert b.count("\n| ") == 8                                  # dòng đầu bảng + 7 ngày
    assert "(khó đoán trước)" in b
    assert "khoảng 80 % số trạm có khả năng mưa từ 50 %" in b
    assert "Hôm qua dự báo đúng đến đâu?" in b and "86 trạm" in b and "Dự báo khá sát." in b
    t, s, b = outlook_text("en", date(2026, 11, 27), days, regions[:1], {"ECMWF": 4.0}, None, date(2026, 11, 26))
    assert t.startswith("Forecast discussion 27 Nov 2026")
    assert "By region" not in b and "weather models" not in b and "yesterday" not in b
    assert "(hard to call)" in b


def test_plain_words():
    assert [chance_word(p, "vi") for p in (0.1, 0.3, 0.5, 0.8)] == ["ít khả năng", "có thể", "khá chắc", "gần như chắc chắn"]
    assert vs_normal(1.3, "vi") == "nhiều mưa hơn mọi năm" and vs_normal(0.95, "en") == "about normal" and vs_normal(None, "vi") == ""
    assert rank_text(1, 8, "vi") == "Ẩm nhất trong 8 năm" and rank_text(8, 8, "en") == "The driest in 8 years"


def test_summary_flat_and_heavy():
    days = _days()
    for d in days:
        d["p1"] = 0.6
    days[2]["p25"] = 0.3
    s = summary_text("vi", days)
    assert "gần như nhau, khoảng 60 %" in s and "mưa to (trên 25 mm, dễ đọng nước) vào Thứ Hai 30/11" in s


def test_summary_mentions_heavy_region():
    days = _days()
    s = summary_text("vi", days, [(days[1]["day"], "west", 0.44)])
    assert "mưa to có thể xảy ra ở đâu đó phía Tây Chủ nhật 29/11 (44 %)" in s and "Chưa thấy" not in s
