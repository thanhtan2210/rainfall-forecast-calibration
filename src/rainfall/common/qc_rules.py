"""Hằng số quy tắc QC NEA rainfall — dùng chung cho rainfall.streaming.obs_qc (Spark) và rainfall.verify.verify_qc (DuckDB, không có pyspark)."""
STUCK_SLOTS = 12        # ≥ 12 mốc 5 phút liên tiếp cùng giá trị > 0 (1 giờ)
SPIKE_MM = 50.0         # mm / 5 phút (trùng SPIKE_MM của streaming_obs_rain.py)
GAP_S = 3600            # khoảng trống > 60 phút
GAP_COVERAGE = 0.8      # tỷ lệ trạm khác vẫn báo trong khoảng trống
SPATIAL_MM = 20.0       # mm / giờ
SPATIAL_KM = 5.0        # bán kính lân cận
SPATIAL_MIN_NB = 2      # số trạm lân cận tối thiểu có số liệu
