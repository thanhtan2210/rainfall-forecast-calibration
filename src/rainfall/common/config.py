"""Hằng số dùng chung (một nguồn duy nhất). Đổi ở đây là đổi ở mọi nơi — kể cả job Spark và script kiểm chứng."""
from datetime import timedelta, timezone

MODELS = ["ecmwf_ifs025", "gfs_seamless", "gem_global", "jma_seamless", "ecmwf_aifs025_single"]   # 5 mô hình Open-Meteo
LEADS = [1, 2, 3, 4, 5]               # hạn (ngày) của mô hình hiệu chỉnh cal-v1-pooled
SGT = timezone(timedelta(hours=8))    # giờ Singapore (Python)
UTC = timezone.utc  # noqa: UP017 — tên dùng chung cho mọi module
SGT_ZONE = "Asia/Singapore"           # tên múi giờ cho Spark SQL (from_utc_timestamp, ...)
SHRINK_VERSION = "raw-clim-shrink-v1"  # hạn 6–7 / không có mô hình: P = w · tỷ lệ mô hình ≥ 1 mm + (1 − w) · P_clim
SHRINK_W = 0.3
THRESHOLDS = (10, 25)                 # ngưỡng mm thêm ngoài 1 mm (p_ge_10, p_ge_25)
ROLL_DAYS = 30                        # cửa sổ gold.skill_rolling
NEA_CUTOFF_H = {"4d": 8, "24h": 18}   # giờ SGT: lần phát hành NEA muộn nhất được dùng cho ngày phát hành
