# Kết quả baseline hạn 1–5 ngày

Sinh bởi `rainfall.model.baseline` (2026-11-23). Dữ liệu: `gold.training_set` (hạn 1–5; hạn 6–7 xem `docs/design/data_flows.md` mục 9.1) và `gold.obs_rain_daily` (climatology).

## Nhận xét chính

*(Cập nhật 2026-11-23: đã có đủ NEA 2016-12 → 2026-11. BSS giờ tính so với **climatology dài hạn** `clim-smooth (long)`
(2016-12 → 2025-09, phủ 95 % ngày lịch), mốc khó hơn climatology ngắn trước đây nên BSS thấp hơn bản cũ ~0,02 dù mô hình
không đổi. Tập đánh giá 2025-10-01 → 2026-11-21 (đã lấp khoảng trống 10–11/2026); mùa gió vẫn chỉ có một năm đánh giá.)*

1. **Dự báo thô không dùng trực tiếp được, hiệu chỉnh cho lợi rõ.** BSS của mọi mô hình thô đều âm (−0,74 đến −1,32) và ROC AUC chỉ 0,59–0,63; các mô hình báo "≥ 1 mm" quá nhiều so với trạm (xem biểu đồ reliability). Sau hiệu chỉnh (`cal-v1-pooled`), BSS 0,18 và AUC ≈ 0,76; MAE giảm từ 6,6–7,9 xuống 5,6 mm.
2. **Đồng thuận giữa các mô hình có ích hơn bản thân giá trị mưa.** `frac-models` (tỷ lệ mô hình dự báo ≥ 1 mm) có AUC 0,70, cao hơn hẳn từng mô hình (0,59–0,63) và trung bình mô hình (0,60), nhưng chưa được hiệu chỉnh (BSS −0,59).
3. **Mô hình tối giản gần bằng mô hình đầy đủ.** `mos-min` (logistic chỉ trên trung bình mô hình) đạt BSS 0,179 và AUC 0,752, so với 0,176/0,755 của `cal-v1` từng hạn và 0,180 của `cal-v1-pooled`. Tháng và mưa quan trắc gần như không thêm thông tin; gộp hạn hơn một chút (+0,004 BSS).
4. **Kỹ năng giảm đều theo hạn, thay đổi nhiều theo mùa.** BSS của `cal-v1-pooled` giảm từ 0,212 (hạn 1) xuống 0,146 (hạn 5). Theo mùa: Đông Bắc (12–3) cao nhất (0,27), Tây Nam (6–9) 0,20, giữa mùa 2 (10–11) 0,15, giữa mùa 1 (4–5) gần như không có kỹ năng (0,03; mô hình thô ở đó có AUC ≈ 0,53).
5. **Climatology dài hạn là mốc tốt hơn hẳn bản ngắn.** `clim-smooth (long)` có AUC 0,60 so với 0,57 của bản ngắn, MAE 8,8 so với 9,1 mm, và chỉ 12,8 % mẫu phải dùng phương án dự phòng (bản ngắn 18,2 %); bản ngắn có BSS −0,02 so với bản dài. Persistence BSS −0,85. `cal-v1-pooled` vẫn bám đường chéo reliability khá sát. Quy ước: MAE dùng trung vị, RMSE dùng trung bình (smearing).

## Thiết lập

- **Chia theo thời gian (theo ngày mục tiêu), không xáo trộn:** train ≤ 2025-09-30; test ≥ 2025-10-01. Ngày mục tiêu đã dùng trong train: 2024-01-26 → 2025-09-30; trong tập đánh giá: 2025-10-01 → 2026-11-21.
- **Số mẫu:** train 177,745 (trạm × ngày phát hành × hạn), test 143,585; **tập đánh giá** (đủ 5 mô hình và mưa hôm trước) **139,280**, 91 trạm, tần suất ngày mưa ≥ 1 mm = 0.351. Mẫu test bị loại: thiếu một trong các mô hình: 805; thiếu mưa hôm trước: 3,500.
- **Climatology** (chỉ ngày có nhãn hợp lệ ≤ 2025-09-30; cửa sổ ±15 ngày cho clim-smooth; ≥ 20 ngày mới dùng thống kê của trạm):
  - **(short)** từ 2024-01-25 đến 2025-09-30: 35,611 (trạm, ngày) hợp lệ, 69 trạm, phủ 98% số ngày lịch.
    - clim-month (short): 18.1% mẫu đánh giá phải dùng phương án dự phòng (< 20 ngày)
    - clim-smooth (short): 18.2% mẫu đánh giá phải dùng phương án dự phòng (< 20 ngày)
  - **(long)** từ 2016-12-03 đến 2025-09-30: 178,410 (trạm, ngày) hợp lệ, 88 trạm, phủ 95% số ngày lịch.
    - clim-month (long): 12.7% mẫu đánh giá phải dùng phương án dự phòng (< 20 ngày)
    - clim-smooth (long): 12.8% mẫu đánh giá phải dùng phương án dự phòng (< 20 ngày)
- **BSS** tính so với **clim-smooth (long)** trên cùng tập mẫu (bảng "BSS theo climatology tham chiếu" cho các tham chiếu khác).
- **cal-v1 từng hạn** (hạn: số mẫu train / hệ số smearing / ngưỡng F1 trên train): d=1: 35,549 / 2.282 / 0.33; d=2: 35,549 / 2.433 / 0.28; d=3: 35,549 / 2.433 / 0.29; d=4: 35,549 / 2.516 / 0.29; d=5: 35,549 / 2.562 / 0.35.
- **cal-v1-pooled**: 177,745 mẫu train / smearing 2.455 / ngưỡng F1 0.28.
- **Quy ước metric:** MAE dùng dự báo trung vị (mô hình log1p không smearing), RMSE dùng dự báo trung bình (có smearing của Duan); raw, mmean, climatology và persist dùng cùng một lượng mưa cho cả hai nên MAE của climatology (trung bình, không phải trung vị) không phải mốc tối ưu cho MAE.
- **Xác suất thô** (`frac-models`) = tỷ lệ mô hình dự báo ≥ 1 mm (các giá trị 0, 0,2, …, 1). `mos-min` = logistic chỉ dùng log(1 + trung bình các mô hình), riêng từng hạn.
- Xác suất của mô hình tất định (raw, mmean, persist) là 0/1 nên Brier = tỷ lệ phân loại sai và BSS thường âm. Precision/recall/F1 cho biến cố mưa ≥ 1 mm, ngưỡng xác suất 0.5 (trừ các dòng ghi ngưỡng F1 tối ưu).
- Các hạn của cùng một ngày mục tiêu không độc lập nên khoảng tin cậy chưa tính; số mẫu từng ô ghi ở dòng *n*.
- Lưu ý chia tập: hàng train có ngày mục tiêu ≤ ngày cắt nhưng ngày phát hành trong tuần cuối của train có thể sau ngày phát hành của hàng test sớm nhất; không rò rỉ nhãn test, chỉ là mô hình đã thấy nhãn tới ngày cắt.

## Theo hạn

### Mọi mùa

**Brier Skill Score (so với clim-smooth (long); cao hơn là tốt)**

| Phương pháp | d=1 | d=2 | d=3 | d=4 | d=5 | 1–5 |
|---|---|---|---|---|---|---|
| raw:ecmwf_ifs025 | -1.196 | -1.250 | -1.255 | -1.219 | -1.189 | -1.222 |
| raw:gfs_seamless | -0.856 | -0.985 | -1.024 | -0.940 | -0.941 | -0.949 |
| raw:gem_global | -0.614 | -0.765 | -0.790 | -0.734 | -0.809 | -0.742 |
| raw:jma_seamless | -0.993 | -1.061 | -1.061 | -1.103 | -1.090 | -1.062 |
| raw:ecmwf_aifs025_single | -1.304 | -1.276 | -1.313 | -1.319 | -1.366 | -1.315 |
| mmean | -1.172 | -1.266 | -1.285 | -1.267 | -1.296 | -1.257 |
| frac-models | -0.545 | -0.617 | -0.653 | -0.558 | -0.551 | -0.585 |
| clim-month (short) | -0.037 | -0.040 | -0.038 | -0.043 | -0.041 | -0.040 |
| clim-smooth (short) | -0.020 | -0.017 | -0.020 | -0.021 | -0.019 | -0.019 |
| clim-pooled (short) | -0.025 | -0.028 | -0.027 | -0.032 | -0.029 | -0.028 |
| clim-month (long) | -0.007 | -0.009 | -0.008 | -0.010 | -0.009 | -0.009 |
| clim-smooth (long) | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 |
| clim-pooled (long) | -0.004 | -0.006 | -0.005 | -0.007 | -0.006 | -0.006 |
| persist | -0.803 | -0.743 | -0.858 | -0.873 | -0.953 | -0.845 |
| mos-min (logistic chỉ trên trung bình mô hình) | 0.206 | 0.209 | 0.182 | 0.160 | 0.137 | 0.179 |
| cal-v1 (từng hạn; logistic + OLS log1p) | 0.208 | 0.197 | 0.177 | 0.156 | 0.142 | 0.176 |
| cal-v1 (từng hạn; ngưỡng F1 tối ưu trên train) | 0.208 | 0.197 | 0.177 | 0.156 | 0.142 | 0.176 |
| cal-v1-pooled (gộp hạn) | 0.212 | 0.203 | 0.180 | 0.160 | 0.146 | 0.180 |
| cal-v1-pooled (gộp hạn; ngưỡng F1 tối ưu trên train) | 0.212 | 0.203 | 0.180 | 0.160 | 0.146 | 0.180 |
| *n* | 28,095 | 28,039 | 28,045 | 27,943 | 27,158 | 139,280 |

**ROC AUC (0,5 = ngẫu nhiên)**

| Phương pháp | d=1 | d=2 | d=3 | d=4 | d=5 | 1–5 |
|---|---|---|---|---|---|---|
| raw:ecmwf_ifs025 | 0.597 | 0.584 | 0.586 | 0.589 | 0.595 | 0.590 |
| raw:gfs_seamless | 0.629 | 0.610 | 0.608 | 0.601 | 0.585 | 0.607 |
| raw:gem_global | 0.645 | 0.622 | 0.619 | 0.625 | 0.616 | 0.625 |
| raw:jma_seamless | 0.631 | 0.613 | 0.612 | 0.605 | 0.609 | 0.614 |
| raw:ecmwf_aifs025_single | 0.586 | 0.591 | 0.585 | 0.584 | 0.576 | 0.585 |
| mmean | 0.609 | 0.593 | 0.590 | 0.591 | 0.589 | 0.595 |
| frac-models | 0.717 | 0.696 | 0.695 | 0.700 | 0.691 | 0.700 |
| clim-month (short) | 0.565 | 0.562 | 0.563 | 0.559 | 0.560 | 0.562 |
| clim-smooth (short) | 0.570 | 0.572 | 0.570 | 0.568 | 0.569 | 0.570 |
| clim-pooled (short) | 0.561 | 0.558 | 0.558 | 0.554 | 0.554 | 0.557 |
| clim-month (long) | 0.583 | 0.580 | 0.581 | 0.579 | 0.581 | 0.581 |
| clim-smooth (long) | 0.595 | 0.596 | 0.596 | 0.595 | 0.597 | 0.596 |
| clim-pooled (long) | 0.591 | 0.587 | 0.587 | 0.585 | 0.588 | 0.588 |
| persist | 0.542 | 0.558 | 0.528 | 0.523 | 0.504 | 0.531 |
| mos-min (logistic chỉ trên trung bình mô hình) | 0.768 | 0.773 | 0.750 | 0.743 | 0.725 | 0.752 |
| cal-v1 (từng hạn; logistic + OLS log1p) | 0.777 | 0.770 | 0.755 | 0.746 | 0.726 | 0.755 |
| cal-v1 (từng hạn; ngưỡng F1 tối ưu trên train) | 0.777 | 0.770 | 0.755 | 0.746 | 0.726 | 0.755 |
| cal-v1-pooled (gộp hạn) | 0.777 | 0.772 | 0.754 | 0.749 | 0.741 | 0.759 |
| cal-v1-pooled (gộp hạn; ngưỡng F1 tối ưu trên train) | 0.777 | 0.772 | 0.754 | 0.749 | 0.741 | 0.759 |
| *n* | 28,095 | 28,039 | 28,045 | 27,943 | 27,158 | 139,280 |

**MAE (mm/ngày; dự báo trung vị)**

| Phương pháp | d=1 | d=2 | d=3 | d=4 | d=5 | 1–5 |
|---|---|---|---|---|---|---|
| raw:ecmwf_ifs025 | 7.63 | 7.56 | 7.57 | 7.58 | 7.33 | 7.53 |
| raw:gfs_seamless | 6.69 | 6.93 | 7.00 | 6.15 | 6.06 | 6.57 |
| raw:gem_global | 7.95 | 8.59 | 7.88 | 7.60 | 7.66 | 7.94 |
| raw:jma_seamless | 7.13 | 7.18 | 7.42 | 7.46 | 7.41 | 7.32 |
| raw:ecmwf_aifs025_single | 7.43 | 7.51 | 7.50 | 7.60 | 7.56 | 7.52 |
| mmean | 7.04 | 7.13 | 7.10 | 6.96 | 6.88 | 7.02 |
| frac-models | 7.04 | 7.13 | 7.10 | 6.96 | 6.88 | 7.02 |
| clim-month (short) | 9.24 | 9.25 | 9.24 | 9.29 | 9.23 | 9.25 |
| clim-smooth (short) | 9.15 | 9.13 | 9.13 | 9.18 | 9.12 | 9.14 |
| clim-pooled (short) | 9.23 | 9.23 | 9.22 | 9.28 | 9.22 | 9.24 |
| clim-month (long) | 8.81 | 8.82 | 8.80 | 8.87 | 8.80 | 8.82 |
| clim-smooth (long) | 8.76 | 8.76 | 8.76 | 8.81 | 8.76 | 8.77 |
| clim-pooled (long) | 8.77 | 8.78 | 8.77 | 8.83 | 8.76 | 8.78 |
| persist | 8.79 | 8.86 | 9.08 | 8.89 | 9.05 | 8.93 |
| mos-min (logistic chỉ trên trung bình mô hình) | 5.54 | 5.55 | 5.57 | 5.71 | 5.72 | 5.62 |
| cal-v1 (từng hạn; logistic + OLS log1p) | 5.59 | 5.58 | 5.60 | 5.73 | 5.69 | 5.64 |
| cal-v1 (từng hạn; ngưỡng F1 tối ưu trên train) | 5.59 | 5.58 | 5.60 | 5.73 | 5.69 | 5.64 |
| cal-v1-pooled (gộp hạn) | 5.54 | 5.57 | 5.60 | 5.73 | 5.72 | 5.63 |
| cal-v1-pooled (gộp hạn; ngưỡng F1 tối ưu trên train) | 5.54 | 5.57 | 5.60 | 5.73 | 5.72 | 5.63 |
| *n* | 28,095 | 28,039 | 28,045 | 27,943 | 27,158 | 139,280 |

**RMSE (mm/ngày; dự báo trung bình, smearing)**

| Phương pháp | d=1 | d=2 | d=3 | d=4 | d=5 | 1–5 |
|---|---|---|---|---|---|---|
| raw:ecmwf_ifs025 | 13.23 | 12.94 | 12.92 | 12.98 | 13.09 | 13.03 |
| raw:gfs_seamless | 12.95 | 13.33 | 13.51 | 13.00 | 13.27 | 13.22 |
| raw:gem_global | 15.03 | 17.10 | 15.11 | 14.56 | 14.57 | 15.31 |
| raw:jma_seamless | 12.43 | 12.61 | 12.95 | 13.03 | 13.07 | 12.82 |
| raw:ecmwf_aifs025_single | 12.43 | 12.34 | 12.35 | 12.49 | 12.44 | 12.41 |
| mmean | 12.29 | 12.34 | 12.34 | 12.46 | 12.48 | 12.38 |
| frac-models | 12.29 | 12.34 | 12.34 | 12.46 | 12.48 | 12.38 |
| clim-month (short) | 13.42 | 13.45 | 13.43 | 13.51 | 13.47 | 13.46 |
| clim-smooth (short) | 13.37 | 13.36 | 13.38 | 13.45 | 13.41 | 13.40 |
| clim-pooled (short) | 13.34 | 13.37 | 13.35 | 13.43 | 13.39 | 13.38 |
| clim-month (long) | 13.01 | 13.03 | 13.02 | 13.11 | 13.06 | 13.05 |
| clim-smooth (long) | 12.95 | 12.96 | 12.96 | 13.05 | 13.00 | 12.98 |
| clim-pooled (long) | 12.97 | 12.99 | 12.98 | 13.07 | 13.02 | 13.01 |
| persist | 17.65 | 17.93 | 18.11 | 17.52 | 18.05 | 17.85 |
| mos-min (logistic chỉ trên trung bình mô hình) | 12.22 | 12.22 | 12.28 | 12.47 | 12.50 | 12.34 |
| cal-v1 (từng hạn; logistic + OLS log1p) | 12.28 | 12.21 | 12.27 | 12.47 | 12.49 | 12.34 |
| cal-v1 (từng hạn; ngưỡng F1 tối ưu trên train) | 12.28 | 12.21 | 12.27 | 12.47 | 12.49 | 12.34 |
| cal-v1-pooled (gộp hạn) | 12.19 | 12.21 | 12.29 | 12.44 | 12.43 | 12.31 |
| cal-v1-pooled (gộp hạn; ngưỡng F1 tối ưu trên train) | 12.19 | 12.21 | 12.29 | 12.44 | 12.43 | 12.31 |
| *n* | 28,095 | 28,039 | 28,045 | 27,943 | 27,158 | 139,280 |

**F1 cho mưa ≥ 1 mm**

| Phương pháp | d=1 | d=2 | d=3 | d=4 | d=5 | 1–5 |
|---|---|---|---|---|---|---|
| raw:ecmwf_ifs025 | 0.569 | 0.559 | 0.561 | 0.561 | 0.564 | 0.563 |
| raw:gfs_seamless | 0.575 | 0.564 | 0.566 | 0.546 | 0.522 | 0.555 |
| raw:gem_global | 0.571 | 0.555 | 0.553 | 0.554 | 0.551 | 0.557 |
| raw:jma_seamless | 0.590 | 0.574 | 0.574 | 0.568 | 0.572 | 0.576 |
| raw:ecmwf_aifs025_single | 0.566 | 0.569 | 0.565 | 0.564 | 0.560 | 0.565 |
| mmean | 0.580 | 0.571 | 0.569 | 0.567 | 0.567 | 0.571 |
| frac-models | 0.594 | 0.578 | 0.577 | 0.579 | 0.578 | 0.581 |
| clim-month (short) | 0.388 | 0.384 | 0.385 | 0.380 | 0.373 | 0.382 |
| clim-smooth (short) | 0.400 | 0.404 | 0.399 | 0.396 | 0.394 | 0.399 |
| clim-pooled (short) | 0.341 | 0.334 | 0.335 | 0.329 | 0.311 | 0.330 |
| clim-month (long) | 0.402 | 0.399 | 0.401 | 0.398 | 0.394 | 0.399 |
| clim-smooth (long) | 0.403 | 0.400 | 0.402 | 0.401 | 0.397 | 0.401 |
| clim-pooled (long) | 0.388 | 0.382 | 0.384 | 0.383 | 0.372 | 0.382 |
| persist | 0.406 | 0.429 | 0.389 | 0.380 | 0.354 | 0.392 |
| mos-min (logistic chỉ trên trung bình mô hình) | 0.591 | 0.577 | 0.517 | 0.528 | 0.501 | 0.544 |
| cal-v1 (từng hạn; logistic + OLS log1p) | 0.601 | 0.601 | 0.602 | 0.585 | 0.538 | 0.587 |
| cal-v1 (từng hạn; ngưỡng F1 tối ưu trên train) | 0.628 | 0.613 | 0.605 | 0.595 | 0.585 | 0.605 |
| cal-v1-pooled (gộp hạn) | 0.596 | 0.601 | 0.587 | 0.598 | 0.569 | 0.590 |
| cal-v1-pooled (gộp hạn; ngưỡng F1 tối ưu trên train) | 0.620 | 0.614 | 0.605 | 0.591 | 0.595 | 0.605 |
| *n* | 28,095 | 28,039 | 28,045 | 27,943 | 27,158 | 139,280 |

**Precision**

| Phương pháp | d=1 | d=2 | d=3 | d=4 | d=5 | 1–5 |
|---|---|---|---|---|---|---|
| raw:ecmwf_ifs025 | 0.405 | 0.398 | 0.398 | 0.400 | 0.404 | 0.401 |
| raw:gfs_seamless | 0.440 | 0.423 | 0.419 | 0.422 | 0.417 | 0.424 |
| raw:gem_global | 0.478 | 0.449 | 0.445 | 0.454 | 0.442 | 0.453 |
| raw:jma_seamless | 0.429 | 0.418 | 0.418 | 0.412 | 0.415 | 0.418 |
| raw:ecmwf_aifs025_single | 0.396 | 0.399 | 0.395 | 0.394 | 0.390 | 0.395 |
| mmean | 0.410 | 0.400 | 0.398 | 0.399 | 0.397 | 0.401 |
| frac-models | 0.427 | 0.411 | 0.410 | 0.414 | 0.413 | 0.415 |
| clim-month (short) | 0.448 | 0.444 | 0.445 | 0.438 | 0.446 | 0.444 |
| clim-smooth (short) | 0.440 | 0.445 | 0.441 | 0.438 | 0.446 | 0.442 |
| clim-pooled (short) | 0.503 | 0.493 | 0.495 | 0.486 | 0.506 | 0.496 |
| clim-month (long) | 0.469 | 0.465 | 0.466 | 0.463 | 0.471 | 0.467 |
| clim-smooth (long) | 0.471 | 0.468 | 0.470 | 0.468 | 0.476 | 0.470 |
| clim-pooled (long) | 0.478 | 0.471 | 0.474 | 0.471 | 0.486 | 0.476 |
| persist | 0.405 | 0.426 | 0.388 | 0.380 | 0.356 | 0.392 |
| mos-min (logistic chỉ trên trung bình mô hình) | 0.610 | 0.606 | 0.577 | 0.569 | 0.571 | 0.588 |
| cal-v1 (từng hạn; logistic + OLS log1p) | 0.574 | 0.574 | 0.572 | 0.550 | 0.556 | 0.566 |
| cal-v1 (từng hạn; ngưỡng F1 tối ưu trên train) | 0.491 | 0.464 | 0.462 | 0.444 | 0.462 | 0.464 |
| cal-v1-pooled (gộp hạn) | 0.591 | 0.585 | 0.575 | 0.554 | 0.529 | 0.566 |
| cal-v1-pooled (gộp hạn; ngưỡng F1 tối ưu trên train) | 0.467 | 0.463 | 0.459 | 0.440 | 0.439 | 0.453 |
| *n* | 28,095 | 28,039 | 28,045 | 27,943 | 27,158 | 139,280 |

**Recall**

| Phương pháp | d=1 | d=2 | d=3 | d=4 | d=5 | 1–5 |
|---|---|---|---|---|---|---|
| raw:ecmwf_ifs025 | 0.954 | 0.940 | 0.952 | 0.936 | 0.932 | 0.943 |
| raw:gfs_seamless | 0.829 | 0.846 | 0.869 | 0.770 | 0.697 | 0.803 |
| raw:gem_global | 0.710 | 0.726 | 0.732 | 0.713 | 0.729 | 0.722 |
| raw:jma_seamless | 0.944 | 0.916 | 0.915 | 0.915 | 0.919 | 0.922 |
| raw:ecmwf_aifs025_single | 0.989 | 0.992 | 0.991 | 0.992 | 0.990 | 0.991 |
| mmean | 0.988 | 0.992 | 0.993 | 0.982 | 0.990 | 0.989 |
| frac-models | 0.974 | 0.973 | 0.975 | 0.962 | 0.962 | 0.969 |
| clim-month (short) | 0.342 | 0.339 | 0.339 | 0.336 | 0.321 | 0.335 |
| clim-smooth (short) | 0.366 | 0.370 | 0.365 | 0.362 | 0.353 | 0.363 |
| clim-pooled (short) | 0.257 | 0.252 | 0.253 | 0.249 | 0.225 | 0.247 |
| clim-month (long) | 0.352 | 0.349 | 0.351 | 0.349 | 0.338 | 0.348 |
| clim-smooth (long) | 0.352 | 0.349 | 0.352 | 0.350 | 0.341 | 0.349 |
| clim-pooled (long) | 0.327 | 0.322 | 0.323 | 0.322 | 0.302 | 0.319 |
| persist | 0.406 | 0.431 | 0.391 | 0.379 | 0.353 | 0.392 |
| mos-min (logistic chỉ trên trung bình mô hình) | 0.572 | 0.551 | 0.468 | 0.491 | 0.446 | 0.506 |
| cal-v1 (từng hạn; logistic + OLS log1p) | 0.631 | 0.631 | 0.636 | 0.625 | 0.520 | 0.609 |
| cal-v1 (từng hạn; ngưỡng F1 tối ưu trên train) | 0.871 | 0.901 | 0.875 | 0.901 | 0.798 | 0.870 |
| cal-v1-pooled (gộp hạn) | 0.601 | 0.617 | 0.599 | 0.649 | 0.614 | 0.616 |
| cal-v1-pooled (gộp hạn; ngưỡng F1 tối ưu trên train) | 0.921 | 0.908 | 0.889 | 0.900 | 0.922 | 0.908 |
| *n* | 28,095 | 28,039 | 28,045 | 27,943 | 27,158 | 139,280 |

## Theo mùa gió

### Mọi hạn 1–5

**Brier Skill Score (so với clim-smooth (long); cao hơn là tốt)**

| Phương pháp | Đông Bắc (12–3) | Giữa mùa 1 (4–5) | Tây Nam (6–9) | Giữa mùa 2 (10–11) | cả năm |
|---|---|---|---|---|---|
| raw:ecmwf_ifs025 | -0.987 | -1.110 | -1.456 | -1.219 | -1.222 |
| raw:gfs_seamless | -0.685 | -0.968 | -1.379 | -0.683 | -0.949 |
| raw:gem_global | -0.729 | -0.934 | -0.737 | -0.664 | -0.742 |
| raw:jma_seamless | -0.898 | -1.050 | -1.205 | -1.049 | -1.062 |
| raw:ecmwf_aifs025_single | -1.018 | -1.168 | -1.584 | -1.346 | -1.315 |
| mmean | -1.032 | -1.128 | -1.543 | -1.193 | -1.257 |
| frac-models | -0.416 | -0.674 | -0.688 | -0.574 | -0.585 |
| clim-month (short) | -0.045 | -0.027 | -0.038 | -0.044 | -0.040 |
| clim-smooth (short) | -0.055 | -0.017 | -0.026 | 0.019 | -0.019 |
| clim-pooled (short) | -0.024 | -0.022 | -0.026 | -0.037 | -0.028 |
| clim-month (long) | 0.005 | -0.021 | -0.010 | -0.013 | -0.009 |
| clim-smooth (long) | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 |
| clim-pooled (long) | 0.015 | -0.022 | -0.004 | -0.018 | -0.006 |
| persist | -0.766 | -0.950 | -0.861 | -0.847 | -0.845 |
| mos-min (logistic chỉ trên trung bình mô hình) | 0.261 | 0.029 | 0.191 | 0.166 | 0.179 |
| cal-v1 (từng hạn; logistic + OLS log1p) | 0.268 | 0.027 | 0.195 | 0.146 | 0.176 |
| cal-v1 (từng hạn; ngưỡng F1 tối ưu trên train) | 0.268 | 0.027 | 0.195 | 0.146 | 0.176 |
| cal-v1-pooled (gộp hạn) | 0.274 | 0.029 | 0.200 | 0.149 | 0.180 |
| cal-v1-pooled (gộp hạn; ngưỡng F1 tối ưu trên train) | 0.274 | 0.029 | 0.200 | 0.149 | 0.180 |
| *n* | 35,390 | 18,126 | 47,886 | 37,878 | 139,280 |

**ROC AUC (0,5 = ngẫu nhiên)**

| Phương pháp | Đông Bắc (12–3) | Giữa mùa 1 (4–5) | Tây Nam (6–9) | Giữa mùa 2 (10–11) | cả năm |
|---|---|---|---|---|---|
| raw:ecmwf_ifs025 | 0.646 | 0.508 | 0.599 | 0.545 | 0.590 |
| raw:gfs_seamless | 0.669 | 0.531 | 0.577 | 0.625 | 0.607 |
| raw:gem_global | 0.652 | 0.532 | 0.610 | 0.633 | 0.625 |
| raw:jma_seamless | 0.636 | 0.526 | 0.622 | 0.582 | 0.614 |
| raw:ecmwf_aifs025_single | 0.656 | 0.500 | 0.594 | 0.523 | 0.585 |
| mmean | 0.651 | 0.509 | 0.602 | 0.554 | 0.595 |
| frac-models | 0.747 | 0.557 | 0.692 | 0.692 | 0.700 |
| clim-month (short) | 0.451 | 0.487 | 0.486 | 0.637 | 0.562 |
| clim-smooth (short) | 0.487 | 0.523 | 0.504 | 0.644 | 0.570 |
| clim-pooled (short) | 0.393 | 0.434 | 0.520 | 0.624 | 0.557 |
| clim-month (long) | 0.528 | 0.475 | 0.519 | 0.640 | 0.581 |
| clim-smooth (long) | 0.529 | 0.525 | 0.559 | 0.656 | 0.596 |
| clim-pooled (long) | 0.515 | 0.434 | 0.520 | 0.624 | 0.588 |
| persist | 0.521 | 0.510 | 0.514 | 0.543 | 0.531 |
| mos-min (logistic chỉ trên trung bình mô hình) | 0.775 | 0.600 | 0.762 | 0.755 | 0.752 |
| cal-v1 (từng hạn; logistic + OLS log1p) | 0.782 | 0.621 | 0.761 | 0.759 | 0.755 |
| cal-v1 (từng hạn; ngưỡng F1 tối ưu trên train) | 0.782 | 0.621 | 0.761 | 0.759 | 0.755 |
| cal-v1-pooled (gộp hạn) | 0.786 | 0.623 | 0.767 | 0.762 | 0.759 |
| cal-v1-pooled (gộp hạn; ngưỡng F1 tối ưu trên train) | 0.786 | 0.623 | 0.767 | 0.762 | 0.759 |
| *n* | 35,390 | 18,126 | 47,886 | 37,878 | 139,280 |

**MAE (mm/ngày; dự báo trung vị)**

| Phương pháp | Đông Bắc (12–3) | Giữa mùa 1 (4–5) | Tây Nam (6–9) | Giữa mùa 2 (10–11) | cả năm |
|---|---|---|---|---|---|
| raw:ecmwf_ifs025 | 6.89 | 9.33 | 6.62 | 8.43 | 7.53 |
| raw:gfs_seamless | 6.32 | 8.41 | 5.80 | 6.90 | 6.57 |
| raw:gem_global | 7.70 | 10.14 | 6.66 | 8.72 | 7.94 |
| raw:jma_seamless | 6.76 | 8.88 | 6.83 | 7.72 | 7.32 |
| raw:ecmwf_aifs025_single | 6.27 | 9.58 | 6.73 | 8.70 | 7.52 |
| mmean | 6.53 | 8.84 | 6.25 | 7.59 | 7.02 |
| frac-models | 6.53 | 8.84 | 6.25 | 7.59 | 7.02 |
| clim-month (short) | 10.56 | 9.89 | 7.80 | 9.56 | 9.25 |
| clim-smooth (short) | 10.72 | 9.87 | 7.81 | 9.00 | 9.14 |
| clim-pooled (short) | 10.46 | 9.93 | 7.80 | 9.58 | 9.24 |
| clim-month (long) | 9.44 | 9.51 | 8.12 | 8.80 | 8.82 |
| clim-smooth (long) | 9.38 | 9.53 | 8.09 | 8.70 | 8.77 |
| clim-pooled (long) | 9.30 | 9.55 | 8.08 | 8.81 | 8.78 |
| persist | 9.22 | 11.40 | 7.66 | 9.09 | 8.93 |
| mos-min (logistic chỉ trên trung bình mô hình) | 5.62 | 7.36 | 4.95 | 5.63 | 5.62 |
| cal-v1 (từng hạn; logistic + OLS log1p) | 5.59 | 7.41 | 4.93 | 5.74 | 5.64 |
| cal-v1 (từng hạn; ngưỡng F1 tối ưu trên train) | 5.59 | 7.41 | 4.93 | 5.74 | 5.64 |
| cal-v1-pooled (gộp hạn) | 5.59 | 7.41 | 4.92 | 5.72 | 5.63 |
| cal-v1-pooled (gộp hạn; ngưỡng F1 tối ưu trên train) | 5.59 | 7.41 | 4.92 | 5.72 | 5.63 |
| *n* | 35,390 | 18,126 | 47,886 | 37,878 | 139,280 |

**RMSE (mm/ngày; dự báo trung bình, smearing)**

| Phương pháp | Đông Bắc (12–3) | Giữa mùa 1 (4–5) | Tây Nam (6–9) | Giữa mùa 2 (10–11) | cả năm |
|---|---|---|---|---|---|
| raw:ecmwf_ifs025 | 13.97 | 14.20 | 12.56 | 12.08 | 13.03 |
| raw:gfs_seamless | 13.97 | 14.48 | 12.76 | 12.40 | 13.22 |
| raw:gem_global | 15.77 | 16.80 | 14.09 | 15.60 | 15.31 |
| raw:jma_seamless | 13.53 | 13.74 | 12.88 | 11.53 | 12.82 |
| raw:ecmwf_aifs025_single | 13.17 | 13.17 | 12.10 | 11.67 | 12.41 |
| mmean | 13.31 | 13.48 | 12.17 | 11.13 | 12.38 |
| frac-models | 13.31 | 13.48 | 12.17 | 11.13 | 12.38 |
| clim-month (short) | 15.28 | 13.97 | 12.74 | 12.21 | 13.46 |
| clim-smooth (short) | 15.36 | 13.93 | 12.81 | 11.80 | 13.40 |
| clim-pooled (short) | 15.10 | 13.94 | 12.71 | 12.15 | 13.38 |
| clim-month (long) | 14.33 | 13.93 | 12.80 | 11.57 | 13.05 |
| clim-smooth (long) | 14.18 | 13.85 | 12.80 | 11.53 | 12.98 |
| clim-pooled (long) | 14.24 | 13.94 | 12.77 | 11.55 | 13.01 |
| persist | 19.06 | 19.67 | 16.99 | 16.81 | 17.85 |
| mos-min (logistic chỉ trên trung bình mô hình) | 13.21 | 13.47 | 12.22 | 10.99 | 12.34 |
| cal-v1 (từng hạn; logistic + OLS log1p) | 13.06 | 13.34 | 12.25 | 11.24 | 12.34 |
| cal-v1 (từng hạn; ngưỡng F1 tối ưu trên train) | 13.06 | 13.34 | 12.25 | 11.24 | 12.34 |
| cal-v1-pooled (gộp hạn) | 13.01 | 13.37 | 12.19 | 11.21 | 12.31 |
| cal-v1-pooled (gộp hạn; ngưỡng F1 tối ưu trên train) | 13.01 | 13.37 | 12.19 | 11.21 | 12.31 |
| *n* | 35,390 | 18,126 | 47,886 | 37,878 | 139,280 |

**F1 cho mưa ≥ 1 mm**

| Phương pháp | Đông Bắc (12–3) | Giữa mùa 1 (4–5) | Tây Nam (6–9) | Giữa mùa 2 (10–11) | cả năm |
|---|---|---|---|---|---|
| raw:ecmwf_ifs025 | 0.547 | 0.618 | 0.508 | 0.603 | 0.563 |
| raw:gfs_seamless | 0.561 | 0.599 | 0.483 | 0.615 | 0.555 |
| raw:gem_global | 0.544 | 0.572 | 0.478 | 0.627 | 0.557 |
| raw:jma_seamless | 0.534 | 0.639 | 0.519 | 0.625 | 0.576 |
| raw:ecmwf_aifs025_single | 0.558 | 0.630 | 0.509 | 0.595 | 0.565 |
| mmean | 0.554 | 0.634 | 0.515 | 0.611 | 0.571 |
| frac-models | 0.570 | 0.630 | 0.523 | 0.624 | 0.581 |
| clim-month (short) | 0.231 | 0.444 | 0.128 | 0.571 | 0.382 |
| clim-smooth (short) | 0.316 | 0.501 | 0.130 | 0.544 | 0.399 |
| clim-pooled (short) | 0.000 | 0.370 | 0.000 | 0.566 | 0.330 |
| clim-month (long) | 0.343 | 0.327 | 0.155 | 0.579 | 0.399 |
| clim-smooth (long) | 0.345 | 0.414 | 0.063 | 0.574 | 0.401 |
| clim-pooled (long) | 0.366 | 0.370 | 0.000 | 0.566 | 0.382 |
| persist | 0.337 | 0.464 | 0.318 | 0.460 | 0.392 |
| mos-min (logistic chỉ trên trung bình mô hình) | 0.492 | 0.514 | 0.500 | 0.621 | 0.544 |
| cal-v1 (từng hạn; logistic + OLS log1p) | 0.545 | 0.602 | 0.507 | 0.657 | 0.587 |
| cal-v1 (từng hạn; ngưỡng F1 tối ưu trên train) | 0.592 | 0.623 | 0.567 | 0.639 | 0.605 |
| cal-v1-pooled (gộp hạn) | 0.559 | 0.592 | 0.516 | 0.659 | 0.590 |
| cal-v1-pooled (gộp hạn; ngưỡng F1 tối ưu trên train) | 0.585 | 0.629 | 0.567 | 0.640 | 0.605 |
| *n* | 35,390 | 18,126 | 47,886 | 37,878 | 139,280 |

**Precision**

| Phương pháp | Đông Bắc (12–3) | Giữa mùa 1 (4–5) | Tây Nam (6–9) | Giữa mùa 2 (10–11) | cả năm |
|---|---|---|---|---|---|
| raw:ecmwf_ifs025 | 0.390 | 0.464 | 0.349 | 0.436 | 0.401 |
| raw:gfs_seamless | 0.426 | 0.480 | 0.342 | 0.508 | 0.424 |
| raw:gem_global | 0.416 | 0.483 | 0.404 | 0.511 | 0.453 |
| raw:jma_seamless | 0.394 | 0.473 | 0.369 | 0.457 | 0.418 |
| raw:ecmwf_aifs025_single | 0.391 | 0.460 | 0.343 | 0.424 | 0.395 |
| mmean | 0.389 | 0.464 | 0.347 | 0.440 | 0.401 |
| frac-models | 0.410 | 0.466 | 0.359 | 0.455 | 0.415 |
| clim-month (short) | 0.279 | 0.437 | 0.329 | 0.542 | 0.444 |
| clim-smooth (short) | 0.319 | 0.471 | 0.332 | 0.527 | 0.442 |
| clim-pooled (short) | – | 0.383 | – | 0.550 | 0.496 |
| clim-month (long) | 0.391 | 0.415 | 0.418 | 0.522 | 0.467 |
| clim-smooth (long) | 0.384 | 0.486 | 0.349 | 0.512 | 0.470 |
| clim-pooled (long) | 0.416 | 0.383 | – | 0.550 | 0.476 |
| persist | 0.331 | 0.471 | 0.316 | 0.464 | 0.392 |
| mos-min (logistic chỉ trên trung bình mô hình) | 0.599 | 0.546 | 0.594 | 0.597 | 0.588 |
| cal-v1 (từng hạn; logistic + OLS log1p) | 0.595 | 0.518 | 0.569 | 0.578 | 0.566 |
| cal-v1 (từng hạn; ngưỡng F1 tối ưu trên train) | 0.489 | 0.466 | 0.431 | 0.479 | 0.464 |
| cal-v1-pooled (gộp hạn) | 0.613 | 0.510 | 0.570 | 0.575 | 0.566 |
| cal-v1-pooled (gộp hạn; ngưỡng F1 tối ưu trên train) | 0.463 | 0.468 | 0.416 | 0.475 | 0.453 |
| *n* | 35,390 | 18,126 | 47,886 | 37,878 | 139,280 |

**Recall**

| Phương pháp | Đông Bắc (12–3) | Giữa mùa 1 (4–5) | Tây Nam (6–9) | Giữa mùa 2 (10–11) | cả năm |
|---|---|---|---|---|---|
| raw:ecmwf_ifs025 | 0.917 | 0.927 | 0.934 | 0.977 | 0.943 |
| raw:gfs_seamless | 0.822 | 0.798 | 0.818 | 0.780 | 0.803 |
| raw:gem_global | 0.788 | 0.701 | 0.587 | 0.811 | 0.722 |
| raw:jma_seamless | 0.831 | 0.982 | 0.879 | 0.992 | 0.922 |
| raw:ecmwf_aifs025_single | 0.973 | 1.000 | 0.989 | 1.000 | 0.991 |
| mmean | 0.962 | 0.999 | 0.994 | 0.999 | 0.989 |
| frac-models | 0.937 | 0.973 | 0.962 | 0.996 | 0.969 |
| clim-month (short) | 0.197 | 0.451 | 0.079 | 0.602 | 0.335 |
| clim-smooth (short) | 0.314 | 0.533 | 0.081 | 0.563 | 0.363 |
| clim-pooled (short) | 0.000 | 0.358 | 0.000 | 0.584 | 0.247 |
| clim-month (long) | 0.306 | 0.270 | 0.095 | 0.649 | 0.348 |
| clim-smooth (long) | 0.313 | 0.361 | 0.035 | 0.653 | 0.349 |
| clim-pooled (long) | 0.327 | 0.358 | 0.000 | 0.584 | 0.319 |
| persist | 0.343 | 0.458 | 0.320 | 0.457 | 0.392 |
| mos-min (logistic chỉ trên trung bình mô hình) | 0.417 | 0.486 | 0.432 | 0.646 | 0.506 |
| cal-v1 (từng hạn; logistic + OLS log1p) | 0.504 | 0.717 | 0.458 | 0.762 | 0.609 |
| cal-v1 (từng hạn; ngưỡng F1 tối ưu trên train) | 0.749 | 0.938 | 0.826 | 0.957 | 0.870 |
| cal-v1-pooled (gộp hạn) | 0.514 | 0.707 | 0.471 | 0.770 | 0.616 |
| cal-v1-pooled (gộp hạn; ngưỡng F1 tối ưu trên train) | 0.792 | 0.960 | 0.887 | 0.979 | 0.908 |
| *n* | 35,390 | 18,126 | 47,886 | 37,878 | 139,280 |

## BSS theo climatology tham chiếu (hạn 1–5, mọi mùa)

| Phương pháp | clim-month (short) | clim-smooth (short) | clim-pooled (short) | clim-month (long) | clim-smooth (long) | clim-pooled (long) |
|---|---|---|---|---|---|---|
| mmean | -1.170 | -1.214 | -1.195 | -1.237 | -1.257 | -1.244 |
| frac-models | -0.524 | -0.555 | -0.542 | -0.571 | -0.585 | -0.576 |
| raw:ecmwf_ifs025 | -1.137 | -1.180 | -1.161 | -1.203 | -1.222 | -1.209 |
| cal-v1 (từng hạn; logistic + OLS log1p) | 0.208 | 0.192 | 0.199 | 0.183 | 0.176 | 0.181 |
| cal-v1-pooled (gộp hạn) | 0.212 | 0.196 | 0.203 | 0.188 | 0.180 | 0.185 |

## Biểu đồ reliability (hạn 1–5, mọi mùa, tập đánh giá)

![reliability](figures/reliability_lead1-5.png)

Hình dưới là số mẫu mỗi khoảng xác suất (thang log). Đường chéo = hiệu chỉnh hoàn hảo.

## Hạn × mùa (số mẫu từng ô)

**n (tập đánh giá)**

| Hạn | Đông Bắc (12–3) | Giữa mùa 1 (4–5) | Tây Nam (6–9) | Giữa mùa 2 (10–11) |
|---|---|---|---|---|
| d=1 | 7,093 | 3,802 | 9,612 | 7,588 |
| d=2 | 7,086 | 3,786 | 9,593 | 7,574 |
| d=3 | 7,077 | 3,773 | 9,574 | 7,621 |
| d=4 | 7,070 | 3,759 | 9,562 | 7,552 |
| d=5 | 7,064 | 3,006 | 9,545 | 7,543 |

**frac-models — BSS**

| Hạn | Đông Bắc (12–3) | Giữa mùa 1 (4–5) | Tây Nam (6–9) | Giữa mùa 2 (10–11) |
|---|---|---|---|---|
| d=1 | -0.451 (n=7,093) | -0.696 (n=3,802) | -0.615 (n=9,612) | -0.469 (n=7,588) |
| d=2 | -0.473 (n=7,086) | -0.719 (n=3,786) | -0.740 (n=9,593) | -0.553 (n=7,574) |
| d=3 | -0.529 (n=7,077) | -0.767 (n=3,773) | -0.806 (n=9,574) | -0.532 (n=7,621) |
| d=4 | -0.354 (n=7,070) | -0.625 (n=3,759) | -0.604 (n=9,562) | -0.654 (n=7,552) |
| d=5 | -0.274 (n=7,064) | -0.536 (n=3,006) | -0.677 (n=9,545) | -0.663 (n=7,543) |

**frac-models — ROC AUC**

| Hạn | Đông Bắc (12–3) | Giữa mùa 1 (4–5) | Tây Nam (6–9) | Giữa mùa 2 (10–11) |
|---|---|---|---|---|
| d=1 | 0.741 (n=7,093) | 0.591 (n=3,802) | 0.710 (n=9,612) | 0.726 (n=7,588) |
| d=2 | 0.736 (n=7,086) | 0.514 (n=3,786) | 0.711 (n=9,593) | 0.704 (n=7,574) |
| d=3 | 0.737 (n=7,077) | 0.563 (n=3,773) | 0.661 (n=9,574) | 0.721 (n=7,621) |
| d=4 | 0.763 (n=7,070) | 0.561 (n=3,759) | 0.715 (n=9,562) | 0.646 (n=7,552) |
| d=5 | 0.764 (n=7,064) | 0.569 (n=3,006) | 0.666 (n=9,545) | 0.661 (n=7,543) |

**frac-models — MAE (mm; trung vị)**

| Hạn | Đông Bắc (12–3) | Giữa mùa 1 (4–5) | Tây Nam (6–9) | Giữa mùa 2 (10–11) |
|---|---|---|---|---|
| d=1 | 6.49 (n=7,093) | 9.00 (n=3,802) | 6.21 (n=9,612) | 7.62 (n=7,588) |
| d=2 | 6.64 (n=7,086) | 9.22 (n=3,786) | 6.32 (n=9,593) | 7.59 (n=7,574) |
| d=3 | 6.65 (n=7,077) | 9.12 (n=3,773) | 6.33 (n=9,574) | 7.49 (n=7,621) |
| d=4 | 6.40 (n=7,070) | 8.64 (n=3,759) | 6.13 (n=9,562) | 7.70 (n=7,552) |
| d=5 | 6.50 (n=7,064) | 8.10 (n=3,006) | 6.27 (n=9,545) | 7.53 (n=7,543) |

**cal-v1 (từng hạn; logistic + OLS log1p) — BSS**

| Hạn | Đông Bắc (12–3) | Giữa mùa 1 (4–5) | Tây Nam (6–9) | Giữa mùa 2 (10–11) |
|---|---|---|---|---|
| d=1 | 0.300 (n=7,093) | 0.042 (n=3,802) | 0.247 (n=9,612) | 0.166 (n=7,588) |
| d=2 | 0.276 (n=7,086) | 0.029 (n=3,786) | 0.215 (n=9,593) | 0.191 (n=7,574) |
| d=3 | 0.264 (n=7,077) | 0.003 (n=3,773) | 0.191 (n=9,574) | 0.172 (n=7,621) |
| d=4 | 0.263 (n=7,070) | 0.015 (n=3,759) | 0.175 (n=9,562) | 0.111 (n=7,552) |
| d=5 | 0.238 (n=7,064) | 0.049 (n=3,006) | 0.145 (n=9,545) | 0.089 (n=7,543) |

**cal-v1 (từng hạn; logistic + OLS log1p) — ROC AUC**

| Hạn | Đông Bắc (12–3) | Giữa mùa 1 (4–5) | Tây Nam (6–9) | Giữa mùa 2 (10–11) |
|---|---|---|---|---|
| d=1 | 0.802 (n=7,093) | 0.635 (n=3,802) | 0.807 (n=9,612) | 0.776 (n=7,588) |
| d=2 | 0.786 (n=7,086) | 0.649 (n=3,786) | 0.780 (n=9,593) | 0.794 (n=7,574) |
| d=3 | 0.776 (n=7,077) | 0.598 (n=3,773) | 0.758 (n=9,574) | 0.775 (n=7,621) |
| d=4 | 0.791 (n=7,070) | 0.602 (n=3,759) | 0.743 (n=9,562) | 0.752 (n=7,552) |
| d=5 | 0.776 (n=7,064) | 0.639 (n=3,006) | 0.710 (n=9,545) | 0.703 (n=7,543) |

**cal-v1 (từng hạn; logistic + OLS log1p) — MAE (mm; trung vị)**

| Hạn | Đông Bắc (12–3) | Giữa mùa 1 (4–5) | Tây Nam (6–9) | Giữa mùa 2 (10–11) |
|---|---|---|---|---|
| d=1 | 5.35 (n=7,093) | 7.37 (n=3,802) | 4.91 (n=9,612) | 5.77 (n=7,588) |
| d=2 | 5.54 (n=7,086) | 7.44 (n=3,786) | 4.94 (n=9,593) | 5.51 (n=7,574) |
| d=3 | 5.60 (n=7,077) | 7.47 (n=3,773) | 4.88 (n=9,574) | 5.59 (n=7,621) |
| d=4 | 5.66 (n=7,070) | 7.49 (n=3,759) | 4.92 (n=9,562) | 5.96 (n=7,552) |
| d=5 | 5.82 (n=7,064) | 7.23 (n=3,006) | 4.98 (n=9,545) | 5.86 (n=7,543) |

**cal-v1-pooled (gộp hạn) — BSS**

| Hạn | Đông Bắc (12–3) | Giữa mùa 1 (4–5) | Tây Nam (6–9) | Giữa mùa 2 (10–11) |
|---|---|---|---|---|
| d=1 | 0.296 (n=7,093) | 0.046 (n=3,802) | 0.244 (n=9,612) | 0.187 (n=7,588) |
| d=2 | 0.276 (n=7,086) | 0.023 (n=3,786) | 0.225 (n=9,593) | 0.203 (n=7,574) |
| d=3 | 0.270 (n=7,077) | 0.010 (n=3,773) | 0.191 (n=9,574) | 0.173 (n=7,621) |
| d=4 | 0.274 (n=7,070) | 0.014 (n=3,759) | 0.180 (n=9,562) | 0.109 (n=7,552) |
| d=5 | 0.251 (n=7,064) | 0.055 (n=3,006) | 0.159 (n=9,545) | 0.074 (n=7,543) |

**cal-v1-pooled (gộp hạn) — ROC AUC**

| Hạn | Đông Bắc (12–3) | Giữa mùa 1 (4–5) | Tây Nam (6–9) | Giữa mùa 2 (10–11) |
|---|---|---|---|---|
| d=1 | 0.795 (n=7,093) | 0.634 (n=3,802) | 0.801 (n=9,612) | 0.778 (n=7,588) |
| d=2 | 0.786 (n=7,086) | 0.637 (n=3,786) | 0.787 (n=9,593) | 0.796 (n=7,574) |
| d=3 | 0.780 (n=7,077) | 0.587 (n=3,773) | 0.755 (n=9,574) | 0.771 (n=7,621) |
| d=4 | 0.793 (n=7,070) | 0.602 (n=3,759) | 0.754 (n=9,562) | 0.743 (n=7,552) |
| d=5 | 0.781 (n=7,064) | 0.668 (n=3,006) | 0.735 (n=9,545) | 0.722 (n=7,543) |

**cal-v1-pooled (gộp hạn) — MAE (mm; trung vị)**

| Hạn | Đông Bắc (12–3) | Giữa mùa 1 (4–5) | Tây Nam (6–9) | Giữa mùa 2 (10–11) |
|---|---|---|---|---|
| d=1 | 5.38 (n=7,093) | 7.39 (n=3,802) | 4.85 (n=9,612) | 5.63 (n=7,588) |
| d=2 | 5.56 (n=7,086) | 7.45 (n=3,786) | 4.91 (n=9,593) | 5.49 (n=7,574) |
| d=3 | 5.59 (n=7,077) | 7.43 (n=3,773) | 4.89 (n=9,574) | 5.59 (n=7,621) |
| d=4 | 5.65 (n=7,070) | 7.48 (n=3,759) | 4.93 (n=9,562) | 5.97 (n=7,552) |
| d=5 | 5.76 (n=7,064) | 7.27 (n=3,006) | 5.03 (n=9,545) | 5.94 (n=7,543) |

