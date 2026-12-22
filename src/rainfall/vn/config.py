"""Hằng số của khu vực Việt Nam. Ngày mưa D = (12Z D−1, 12Z D] = 19:00 hôm trước → 19:00 ngày D, giờ Việt Nam."""
import csv
from datetime import timedelta, timezone

from rainfall.common.paths import DATA, ROOT

ICT = timezone(timedelta(hours=7))      # giờ Việt Nam
VN_DATA = DATA / "vn"
RAW = VN_DATA / "raw"
MODEL_DIR = ROOT / "models" / "vn-v1"

REPORT_HOUR_UTC = 12                    # trạm báo mưa 24 giờ lúc 12Z = 19:00 VN; cũng là giờ phát hành
LEADS = [1, 2, 3]
THRESHOLDS = (1, 5, 10)                 # mm trong ngày mưa
# Lần chạy mô hình có trên API sau ~8 giờ → 8 giờ cuối của ngày mưa phải lấy từ lần chạy cũ hơn một ngày.
RUN_LATENCY_H = 8
FRESH_HOURS = 24 - RUN_LATENCY_H        # 16 giờ đầu dùng previous_day{k}, còn lại previous_day{k+1}

WMO_MIN, WMO_MAX = 48800, 48920         # dải mã trạm WMO của Việt Nam
WMO_PREFIXES = ("488", "489")


def is_vn(wmo: str) -> bool:
    return wmo.isdigit() and WMO_MIN <= int(wmo) <= WMO_MAX


def region(lat: float, lon: float) -> str:
    """Bắc Bộ (≥ 20°N) / Trung Bộ, Tây Nguyên và đảo Biển Đông / Nam Bộ — ranh giới gần đúng."""
    if lat >= 20:
        return "bac"
    return "trung" if lon >= 107.3 or lat > 12 else "nam"


def stations() -> list[dict]:
    """config/vn_stations.csv: trạm SYNOP có báo mưa 24 giờ (tọa độ từ danh mục NOAA ISD)."""
    with open(ROOT / "config" / "vn_stations.csv", encoding="utf-8", newline="") as f:
        return [{**r, "lat": float(r["lat"]), "lon": float(r["lon"]), "elev_m": float(r["elev_m"])}
                for r in csv.DictReader(f)]
