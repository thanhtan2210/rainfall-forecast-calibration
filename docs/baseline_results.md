# Kết quả baseline hạn 1–5 ngày

Sinh bởi `scripts/baseline.py` (2026-10-27). Dữ liệu: `gold.training_set` (hạn 1–5; hạn 6–7 xem `docs/data_flows.md` mục 9.1) và `gold.obs_rain_daily` (climatology).

## Nhận xét chính

*(Bản climatology ngắn 2024-01 → 2025-09; sẽ cập nhật khi NEA 2016–2023 tải xong. Mùa gió trong tập đánh giá chỉ có một năm, 2025-10 → 2026-10, nên chênh lệch giữa các mùa mang tính tham khảo.)*

1. **Dự báo thô không dùng trực tiếp được, hiệu chỉnh cho lợi rõ.** BSS của mọi mô hình thô đều âm (−0,73 đến −1,32) và ROC AUC chỉ 0,59–0,62; các mô hình báo "≥ 1 mm" quá nhiều so với trạm (xác suất thô `frac-models` = 1 nhưng thực tế chỉ 50% ngày mưa, xem biểu đồ reliability). Sau hiệu chỉnh, BSS tăng lên khoảng 0,20 và AUC 0,75; MAE giảm từ 6,2–7,6 xuống 5,4 mm.
2. **Đồng thuận giữa các mô hình có ích hơn bản thân giá trị mưa.** `frac-models` (tỷ lệ mô hình dự báo ≥ 1 mm) có AUC 0,70, cao hơn hẳn từng mô hình (0,59–0,62) và trung bình mô hình (0,60), nhưng vẫn chưa được hiệu chỉnh (BSS −0,56).
3. **Mô hình tối giản gần bằng mô hình đầy đủ.** `mos-min` (logistic chỉ trên trung bình mô hình) đạt BSS 0,200 và AUC 0,748, so với 0,198/0,751 của `cal-v1` từng hạn và 0,202/0,755 của `cal-v1-pooled`. Tháng và mưa quan trắc gần như không thêm thông tin ở giai đoạn này; mô hình gộp hạn hơn một chút (+0,004 BSS), chênh lệch nhỏ.
4. **Kỹ năng giảm đều theo hạn, thay đổi nhiều theo mùa.** BSS của `cal-v1` giảm từ 0,235 (hạn 1) xuống 0,165 (hạn 5). Theo mùa: Đông Bắc (12–3) cao nhất (≈ 0,31, AUC ≈ 0,78), Tây Nam (6–9) ≈ 0,22, giữa mùa 2 (10–11) ≈ 0,14, giữa mùa 1 (4–5) gần như không có kỹ năng (BSS ≈ 0,04, AUC ≈ 0,62; các mô hình thô ở đó có AUC ≈ 0,5). Yếu nhất là hạn 5 trong giữa mùa 2 (BSS 0,07).
5. **Hiệu chỉnh tốt hơn climatology và persistence, và khá hiệu chuẩn.** Climatology ngắn gần như không có kỹ năng phân biệt (AUC ≈ 0,55) và không đơn điệu trên biểu đồ reliability (chỉ ~20 tháng dữ liệu, 16,6% mẫu dùng phương án dự phòng), persistence BSS −0,79. `cal-v1-pooled` bám đường chéo khá sát, lệch tối đa khoảng 0,08 so với đường chéo ở các khoảng xác suất có nhiều mẫu. Quy ước: MAE dùng trung vị, RMSE dùng trung bình (smearing).

## Thiết lập

- **Chia theo thời gian (theo ngày mục tiêu), không xáo trộn:** train ≤ 2025-09-30; test ≥ 2025-10-01. Ngày mục tiêu đã dùng trong train: 2024-01-26 → 2025-09-30; trong tập đánh giá: 2025-10-01 → 2026-10-25.
- **Số mẫu:** train 177,745 (trạm × ngày phát hành × hạn), test 132,500; **tập đánh giá** (đủ 5 mô hình và mưa hôm trước) **128,926**, 91 trạm, tần suất ngày mưa ≥ 1 mm = 0.335. Mẫu test bị loại: thiếu một trong các mô hình: 805; thiếu mưa hôm trước: 2,769.
- **Climatology** (chỉ ngày có nhãn hợp lệ ≤ 2025-09-30; cửa sổ ±15 ngày cho clim-smooth; ≥ 20 ngày mới dùng thống kê của trạm):
  - **(short)** từ 2024-01-25 đến 2025-09-30: 35,611 (trạm, ngày) hợp lệ, 69 trạm, phủ 98% số ngày lịch.
    - clim-month (short): 16.6% mẫu đánh giá phải dùng phương án dự phòng (< 20 ngày)
    - clim-smooth (short): 16.6% mẫu đánh giá phải dùng phương án dự phòng (< 20 ngày)
  - **(long)**: bỏ qua — chỉ 23% số ngày lịch từ 2016-12-01 đến 2025-09-30 có dữ liệu hợp lệ (cần ≥ 90%; NEA trước 2024 chưa tải xong).
- **BSS** tính so với **clim-smooth (short)** trên cùng tập mẫu (bảng "BSS theo climatology tham chiếu" cho các tham chiếu khác).
- **cal-v1 từng hạn** (hạn: số mẫu train / hệ số smearing / ngưỡng F1 trên train): d=1: 35,549 / 2.282 / 0.33; d=2: 35,549 / 2.433 / 0.28; d=3: 35,549 / 2.433 / 0.29; d=4: 35,549 / 2.516 / 0.29; d=5: 35,549 / 2.562 / 0.35.
- **cal-v1-pooled**: 177,745 mẫu train / smearing 2.455 / ngưỡng F1 0.28.
- **Quy ước metric:** MAE dùng dự báo trung vị (mô hình log1p không smearing), RMSE dùng dự báo trung bình (có smearing của Duan); raw, mmean, climatology và persist dùng cùng một lượng mưa cho cả hai nên MAE của climatology (trung bình, không phải trung vị) không phải mốc tối ưu cho MAE.
- **Xác suất thô** (`frac-models`) = tỷ lệ mô hình dự báo ≥ 1 mm (các giá trị 0, 0,2, …, 1). `mos-min` = logistic chỉ dùng log(1 + trung bình các mô hình), riêng từng hạn.
- Xác suất của mô hình tất định (raw, mmean, persist) là 0/1 nên Brier = tỷ lệ phân loại sai và BSS thường âm. Precision/recall/F1 cho biến cố mưa ≥ 1 mm, ngưỡng xác suất 0.5 (trừ các dòng ghi ngưỡng F1 tối ưu).
- Các hạn của cùng một ngày mục tiêu không độc lập nên khoảng tin cậy chưa tính; số mẫu từng ô ghi ở dòng *n*.
- Lưu ý chia tập: hàng train có ngày mục tiêu ≤ ngày cắt nhưng ngày phát hành trong tuần cuối của train có thể sau ngày phát hành của hàng test sớm nhất; không rò rỉ nhãn test, chỉ là mô hình đã thấy nhãn tới ngày cắt.

## Theo hạn

### Mọi mùa

**Brier Skill Score (so với clim-smooth (short); cao hơn là tốt)**

| Phương pháp | d=1 | d=2 | d=3 | d=4 | d=5 | 1–5 |
|---|---|---|---|---|---|---|
| raw:ecmwf_ifs025 | -1.188 | -1.241 | -1.256 | -1.212 | -1.179 | -1.215 |
| raw:gfs_seamless | -0.842 | -0.978 | -1.016 | -0.912 | -0.914 | -0.933 |
| raw:gem_global | -0.574 | -0.769 | -0.791 | -0.701 | -0.794 | -0.725 |
| raw:jma_seamless | -0.981 | -1.041 | -1.049 | -1.101 | -1.081 | -1.050 |
| raw:ecmwf_aifs025_single | -1.303 | -1.269 | -1.317 | -1.318 | -1.368 | -1.315 |
| mmean | -1.162 | -1.258 | -1.287 | -1.273 | -1.297 | -1.255 |
| frac-models | -0.524 | -0.600 | -0.639 | -0.528 | -0.517 | -0.562 |
| clim-month (short) | -0.015 | -0.014 | -0.016 | -0.016 | -0.015 | -0.015 |
| clim-smooth (short) | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 |
| clim-pooled (short) | -0.003 | -0.002 | -0.003 | -0.004 | -0.003 | -0.003 |
| persist | -0.719 | -0.689 | -0.838 | -0.828 | -0.874 | -0.789 |
| mos-min (logistic chỉ trên trung bình mô hình) | 0.231 | 0.222 | 0.203 | 0.185 | 0.158 | 0.200 |
| cal-v1 (từng hạn; logistic + OLS log1p) | 0.235 | 0.214 | 0.197 | 0.179 | 0.165 | 0.198 |
| cal-v1 (từng hạn; ngưỡng F1 tối ưu trên train) | 0.235 | 0.214 | 0.197 | 0.179 | 0.165 | 0.198 |
| cal-v1-pooled (gộp hạn) | 0.236 | 0.219 | 0.199 | 0.184 | 0.171 | 0.202 |
| cal-v1-pooled (gộp hạn; ngưỡng F1 tối ưu trên train) | 0.236 | 0.219 | 0.199 | 0.184 | 0.171 | 0.202 |
| *n* | 26,029 | 25,977 | 25,932 | 25,886 | 25,102 | 128,926 |

**ROC AUC (0,5 = ngẫu nhiên)**

| Phương pháp | d=1 | d=2 | d=3 | d=4 | d=5 | 1–5 |
|---|---|---|---|---|---|---|
| raw:ecmwf_ifs025 | 0.600 | 0.587 | 0.588 | 0.591 | 0.597 | 0.593 |
| raw:gfs_seamless | 0.631 | 0.609 | 0.609 | 0.601 | 0.581 | 0.606 |
| raw:gem_global | 0.646 | 0.615 | 0.613 | 0.624 | 0.610 | 0.622 |
| raw:jma_seamless | 0.634 | 0.616 | 0.614 | 0.605 | 0.611 | 0.616 |
| raw:ecmwf_aifs025_single | 0.590 | 0.596 | 0.589 | 0.588 | 0.580 | 0.589 |
| mmean | 0.614 | 0.598 | 0.595 | 0.594 | 0.593 | 0.599 |
| frac-models | 0.720 | 0.692 | 0.692 | 0.702 | 0.689 | 0.699 |
| clim-month (short) | 0.537 | 0.541 | 0.536 | 0.535 | 0.536 | 0.537 |
| clim-smooth (short) | 0.548 | 0.552 | 0.547 | 0.547 | 0.548 | 0.549 |
| clim-pooled (short) | 0.534 | 0.538 | 0.533 | 0.532 | 0.532 | 0.534 |
| persist | 0.544 | 0.555 | 0.514 | 0.516 | 0.507 | 0.527 |
| mos-min (logistic chỉ trên trung bình mô hình) | 0.767 | 0.767 | 0.745 | 0.741 | 0.721 | 0.748 |
| cal-v1 (từng hạn; logistic + OLS log1p) | 0.776 | 0.765 | 0.748 | 0.741 | 0.723 | 0.751 |
| cal-v1 (từng hạn; ngưỡng F1 tối ưu trên train) | 0.776 | 0.765 | 0.748 | 0.741 | 0.723 | 0.751 |
| cal-v1-pooled (gộp hạn) | 0.776 | 0.767 | 0.748 | 0.745 | 0.738 | 0.755 |
| cal-v1-pooled (gộp hạn; ngưỡng F1 tối ưu trên train) | 0.776 | 0.767 | 0.748 | 0.745 | 0.738 | 0.755 |
| *n* | 26,029 | 25,977 | 25,932 | 25,886 | 25,102 | 128,926 |

**MAE (mm/ngày; dự báo trung vị)**

| Phương pháp | d=1 | d=2 | d=3 | d=4 | d=5 | 1–5 |
|---|---|---|---|---|---|---|
| raw:ecmwf_ifs025 | 7.26 | 7.25 | 7.16 | 7.18 | 6.99 | 7.17 |
| raw:gfs_seamless | 6.30 | 6.68 | 6.67 | 5.71 | 5.67 | 6.21 |
| raw:gem_global | 7.70 | 8.00 | 7.64 | 7.21 | 7.46 | 7.60 |
| raw:jma_seamless | 6.95 | 6.96 | 7.17 | 7.22 | 7.22 | 7.10 |
| raw:ecmwf_aifs025_single | 6.99 | 7.17 | 7.12 | 7.25 | 7.20 | 7.14 |
| mmean | 6.73 | 6.87 | 6.81 | 6.62 | 6.60 | 6.73 |
| frac-models | 6.73 | 6.87 | 6.81 | 6.62 | 6.60 | 6.73 |
| clim-month (short) | 8.99 | 8.99 | 8.97 | 9.01 | 8.95 | 8.98 |
| clim-smooth (short) | 8.95 | 8.96 | 8.93 | 8.97 | 8.90 | 8.94 |
| clim-pooled (short) | 8.97 | 8.97 | 8.95 | 8.99 | 8.93 | 8.96 |
| persist | 8.30 | 8.49 | 8.76 | 8.53 | 8.70 | 8.55 |
| mos-min (logistic chỉ trên trung bình mô hình) | 5.33 | 5.42 | 5.35 | 5.49 | 5.53 | 5.42 |
| cal-v1 (từng hạn; logistic + OLS log1p) | 5.35 | 5.43 | 5.38 | 5.50 | 5.50 | 5.43 |
| cal-v1 (từng hạn; ngưỡng F1 tối ưu trên train) | 5.35 | 5.43 | 5.38 | 5.50 | 5.50 | 5.43 |
| cal-v1-pooled (gộp hạn) | 5.32 | 5.42 | 5.37 | 5.50 | 5.52 | 5.43 |
| cal-v1-pooled (gộp hạn; ngưỡng F1 tối ưu trên train) | 5.32 | 5.42 | 5.37 | 5.50 | 5.52 | 5.43 |
| *n* | 26,029 | 25,977 | 25,932 | 25,886 | 25,102 | 128,926 |

**RMSE (mm/ngày; dự báo trung bình, smearing)**

| Phương pháp | d=1 | d=2 | d=3 | d=4 | d=5 | 1–5 |
|---|---|---|---|---|---|---|
| raw:ecmwf_ifs025 | 12.99 | 12.79 | 12.60 | 12.67 | 12.85 | 12.78 |
| raw:gfs_seamless | 12.57 | 13.15 | 13.22 | 12.60 | 12.97 | 12.90 |
| raw:gem_global | 14.81 | 15.98 | 14.88 | 14.18 | 14.52 | 14.89 |
| raw:jma_seamless | 12.27 | 12.42 | 12.71 | 12.79 | 12.89 | 12.62 |
| raw:ecmwf_aifs025_single | 12.13 | 12.13 | 12.06 | 12.24 | 12.19 | 12.15 |
| mmean | 12.06 | 12.24 | 12.11 | 12.18 | 12.29 | 12.17 |
| frac-models | 12.06 | 12.24 | 12.11 | 12.18 | 12.29 | 12.17 |
| clim-month (short) | 13.25 | 13.29 | 13.24 | 13.31 | 13.27 | 13.27 |
| clim-smooth (short) | 13.21 | 13.25 | 13.19 | 13.26 | 13.23 | 13.23 |
| clim-pooled (short) | 13.16 | 13.20 | 13.15 | 13.22 | 13.18 | 13.18 |
| persist | 17.15 | 17.61 | 17.79 | 17.12 | 17.75 | 17.48 |
| mos-min (logistic chỉ trên trung bình mô hình) | 12.01 | 12.14 | 12.07 | 12.21 | 12.31 | 12.15 |
| cal-v1 (từng hạn; logistic + OLS log1p) | 12.00 | 12.07 | 12.04 | 12.20 | 12.28 | 12.11 |
| cal-v1 (từng hạn; ngưỡng F1 tối ưu trên train) | 12.00 | 12.07 | 12.04 | 12.20 | 12.28 | 12.11 |
| cal-v1-pooled (gộp hạn) | 11.96 | 12.08 | 12.04 | 12.15 | 12.19 | 12.08 |
| cal-v1-pooled (gộp hạn; ngưỡng F1 tối ưu trên train) | 11.96 | 12.08 | 12.04 | 12.15 | 12.19 | 12.08 |
| *n* | 26,029 | 25,977 | 25,932 | 25,886 | 25,102 | 128,926 |

**F1 cho mưa ≥ 1 mm**

| Phương pháp | d=1 | d=2 | d=3 | d=4 | d=5 | 1–5 |
|---|---|---|---|---|---|---|
| raw:ecmwf_ifs025 | 0.552 | 0.544 | 0.543 | 0.543 | 0.548 | 0.546 |
| raw:gfs_seamless | 0.561 | 0.547 | 0.546 | 0.528 | 0.500 | 0.538 |
| raw:gem_global | 0.556 | 0.534 | 0.531 | 0.538 | 0.528 | 0.537 |
| raw:jma_seamless | 0.573 | 0.560 | 0.555 | 0.549 | 0.555 | 0.559 |
| raw:ecmwf_aifs025_single | 0.549 | 0.556 | 0.547 | 0.548 | 0.544 | 0.549 |
| mmean | 0.564 | 0.557 | 0.551 | 0.550 | 0.552 | 0.555 |
| frac-models | 0.579 | 0.565 | 0.560 | 0.562 | 0.563 | 0.566 |
| clim-month (short) | 0.321 | 0.325 | 0.319 | 0.318 | 0.308 | 0.318 |
| clim-smooth (short) | 0.353 | 0.358 | 0.352 | 0.353 | 0.344 | 0.352 |
| clim-pooled (short) | 0.249 | 0.252 | 0.244 | 0.243 | 0.217 | 0.241 |
| persist | 0.392 | 0.408 | 0.353 | 0.356 | 0.344 | 0.371 |
| mos-min (logistic chỉ trên trung bình mô hình) | 0.570 | 0.543 | 0.475 | 0.491 | 0.462 | 0.510 |
| cal-v1 (từng hạn; logistic + OLS log1p) | 0.575 | 0.578 | 0.578 | 0.558 | 0.507 | 0.560 |
| cal-v1 (từng hạn; ngưỡng F1 tối ưu trên train) | 0.615 | 0.602 | 0.587 | 0.578 | 0.566 | 0.590 |
| cal-v1-pooled (gộp hạn) | 0.568 | 0.575 | 0.559 | 0.574 | 0.546 | 0.564 |
| cal-v1-pooled (gộp hạn; ngưỡng F1 tối ưu trên train) | 0.607 | 0.602 | 0.588 | 0.574 | 0.580 | 0.590 |
| *n* | 26,029 | 25,977 | 25,932 | 25,886 | 25,102 | 128,926 |

**Precision**

| Phương pháp | d=1 | d=2 | d=3 | d=4 | d=5 | 1–5 |
|---|---|---|---|---|---|---|
| raw:ecmwf_ifs025 | 0.389 | 0.384 | 0.380 | 0.384 | 0.389 | 0.385 |
| raw:gfs_seamless | 0.424 | 0.407 | 0.401 | 0.406 | 0.399 | 0.408 |
| raw:gem_global | 0.464 | 0.429 | 0.422 | 0.437 | 0.423 | 0.434 |
| raw:jma_seamless | 0.413 | 0.405 | 0.401 | 0.395 | 0.400 | 0.403 |
| raw:ecmwf_aifs025_single | 0.380 | 0.386 | 0.378 | 0.378 | 0.375 | 0.380 |
| mmean | 0.395 | 0.388 | 0.382 | 0.382 | 0.383 | 0.386 |
| frac-models | 0.412 | 0.399 | 0.393 | 0.398 | 0.399 | 0.400 |
| clim-month (short) | 0.402 | 0.409 | 0.398 | 0.397 | 0.405 | 0.402 |
| clim-smooth (short) | 0.408 | 0.416 | 0.406 | 0.407 | 0.413 | 0.410 |
| clim-pooled (short) | 0.452 | 0.460 | 0.441 | 0.440 | 0.465 | 0.451 |
| persist | 0.394 | 0.410 | 0.352 | 0.355 | 0.344 | 0.371 |
| mos-min (logistic chỉ trên trung bình mô hình) | 0.608 | 0.595 | 0.555 | 0.557 | 0.559 | 0.577 |
| cal-v1 (từng hạn; logistic + OLS log1p) | 0.567 | 0.569 | 0.560 | 0.541 | 0.550 | 0.558 |
| cal-v1 (từng hạn; ngưỡng F1 tối ưu trên train) | 0.481 | 0.455 | 0.446 | 0.428 | 0.447 | 0.451 |
| cal-v1-pooled (gộp hạn) | 0.586 | 0.578 | 0.563 | 0.546 | 0.522 | 0.558 |
| cal-v1-pooled (gộp hạn; ngưỡng F1 tối ưu trên train) | 0.455 | 0.453 | 0.443 | 0.424 | 0.426 | 0.440 |
| *n* | 26,029 | 25,977 | 25,932 | 25,886 | 25,102 | 128,926 |

**Recall**

| Phương pháp | d=1 | d=2 | d=3 | d=4 | d=5 | 1–5 |
|---|---|---|---|---|---|---|
| raw:ecmwf_ifs025 | 0.948 | 0.932 | 0.945 | 0.927 | 0.923 | 0.935 |
| raw:gfs_seamless | 0.827 | 0.834 | 0.858 | 0.754 | 0.669 | 0.789 |
| raw:gem_global | 0.695 | 0.707 | 0.715 | 0.698 | 0.703 | 0.704 |
| raw:jma_seamless | 0.937 | 0.906 | 0.903 | 0.904 | 0.908 | 0.912 |
| raw:ecmwf_aifs025_single | 0.988 | 0.991 | 0.990 | 0.991 | 0.989 | 0.990 |
| mmean | 0.987 | 0.992 | 0.992 | 0.980 | 0.989 | 0.988 |
| frac-models | 0.972 | 0.969 | 0.971 | 0.958 | 0.957 | 0.965 |
| clim-month (short) | 0.267 | 0.270 | 0.266 | 0.265 | 0.249 | 0.264 |
| clim-smooth (short) | 0.311 | 0.315 | 0.311 | 0.311 | 0.295 | 0.309 |
| clim-pooled (short) | 0.172 | 0.174 | 0.169 | 0.168 | 0.141 | 0.165 |
| persist | 0.391 | 0.406 | 0.354 | 0.356 | 0.344 | 0.371 |
| mos-min (logistic chỉ trên trung bình mô hình) | 0.536 | 0.499 | 0.415 | 0.439 | 0.394 | 0.457 |
| cal-v1 (từng hạn; logistic + OLS log1p) | 0.584 | 0.587 | 0.597 | 0.576 | 0.470 | 0.563 |
| cal-v1 (từng hạn; ngưỡng F1 tối ưu trên train) | 0.854 | 0.889 | 0.859 | 0.889 | 0.772 | 0.853 |
| cal-v1-pooled (gộp hạn) | 0.551 | 0.572 | 0.555 | 0.604 | 0.573 | 0.571 |
| cal-v1-pooled (gộp hạn; ngưỡng F1 tối ưu trên train) | 0.910 | 0.898 | 0.874 | 0.888 | 0.912 | 0.896 |
| *n* | 26,029 | 25,977 | 25,932 | 25,886 | 25,102 | 128,926 |

## Theo mùa gió

### Mọi hạn 1–5

**Brier Skill Score (so với clim-smooth (short); cao hơn là tốt)**

| Phương pháp | Đông Bắc (12–3) | Giữa mùa 1 (4–5) | Tây Nam (6–9) | Giữa mùa 2 (10–11) | cả năm |
|---|---|---|---|---|---|
| raw:ecmwf_ifs025 | -0.884 | -1.075 | -1.395 | -1.467 | -1.215 |
| raw:gfs_seamless | -0.597 | -0.935 | -1.319 | -0.731 | -0.933 |
| raw:gem_global | -0.640 | -0.902 | -0.693 | -0.769 | -0.725 |
| raw:jma_seamless | -0.800 | -1.016 | -1.150 | -1.249 | -1.050 |
| raw:ecmwf_aifs025_single | -0.914 | -1.132 | -1.519 | -1.649 | -1.315 |
| mmean | -0.927 | -1.093 | -1.479 | -1.441 | -1.255 |
| frac-models | -0.343 | -0.646 | -0.646 | -0.657 | -0.562 |
| clim-month (short) | 0.009 | -0.010 | -0.012 | -0.059 | -0.015 |
| clim-smooth (short) | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 |
| clim-pooled (short) | 0.029 | -0.005 | -0.000 | -0.048 | -0.003 |
| persist | -0.675 | -0.917 | -0.815 | -0.810 | -0.789 |
| mos-min (logistic chỉ trên trung bình mô hình) | 0.299 | 0.046 | 0.212 | 0.157 | 0.200 |
| cal-v1 (từng hạn; logistic + OLS log1p) | 0.306 | 0.043 | 0.215 | 0.135 | 0.198 |
| cal-v1 (từng hạn; ngưỡng F1 tối ưu trên train) | 0.306 | 0.043 | 0.215 | 0.135 | 0.198 |
| cal-v1-pooled (gộp hạn) | 0.311 | 0.045 | 0.220 | 0.137 | 0.202 |
| cal-v1-pooled (gộp hạn; ngưỡng F1 tối ưu trên train) | 0.311 | 0.045 | 0.220 | 0.137 | 0.202 |
| *n* | 35,390 | 18,126 | 47,886 | 27,524 | 128,926 |

**ROC AUC (0,5 = ngẫu nhiên)**

| Phương pháp | Đông Bắc (12–3) | Giữa mùa 1 (4–5) | Tây Nam (6–9) | Giữa mùa 2 (10–11) | cả năm |
|---|---|---|---|---|---|
| raw:ecmwf_ifs025 | 0.646 | 0.508 | 0.599 | 0.553 | 0.593 |
| raw:gfs_seamless | 0.669 | 0.531 | 0.577 | 0.626 | 0.606 |
| raw:gem_global | 0.652 | 0.532 | 0.610 | 0.637 | 0.622 |
| raw:jma_seamless | 0.636 | 0.526 | 0.622 | 0.597 | 0.616 |
| raw:ecmwf_aifs025_single | 0.656 | 0.500 | 0.594 | 0.528 | 0.589 |
| mmean | 0.651 | 0.509 | 0.602 | 0.565 | 0.599 |
| frac-models | 0.747 | 0.557 | 0.692 | 0.701 | 0.699 |
| clim-month (short) | 0.451 | 0.487 | 0.486 | 0.615 | 0.537 |
| clim-smooth (short) | 0.487 | 0.523 | 0.504 | 0.618 | 0.549 |
| clim-pooled (short) | 0.393 | 0.434 | 0.520 | 0.601 | 0.534 |
| persist | 0.521 | 0.510 | 0.514 | 0.544 | 0.527 |
| mos-min (logistic chỉ trên trung bình mô hình) | 0.775 | 0.600 | 0.762 | 0.750 | 0.748 |
| cal-v1 (từng hạn; logistic + OLS log1p) | 0.782 | 0.621 | 0.761 | 0.753 | 0.751 |
| cal-v1 (từng hạn; ngưỡng F1 tối ưu trên train) | 0.782 | 0.621 | 0.761 | 0.753 | 0.751 |
| cal-v1-pooled (gộp hạn) | 0.786 | 0.623 | 0.767 | 0.753 | 0.755 |
| cal-v1-pooled (gộp hạn; ngưỡng F1 tối ưu trên train) | 0.786 | 0.623 | 0.767 | 0.753 | 0.755 |
| *n* | 35,390 | 18,126 | 47,886 | 27,524 | 128,926 |

**MAE (mm/ngày; dự báo trung vị)**

| Phương pháp | Đông Bắc (12–3) | Giữa mùa 1 (4–5) | Tây Nam (6–9) | Giữa mùa 2 (10–11) | cả năm |
|---|---|---|---|---|---|
| raw:ecmwf_ifs025 | 6.89 | 9.33 | 6.62 | 7.06 | 7.17 |
| raw:gfs_seamless | 6.32 | 8.41 | 5.80 | 5.34 | 6.21 |
| raw:gem_global | 7.70 | 10.14 | 6.66 | 7.45 | 7.60 |
| raw:jma_seamless | 6.76 | 8.88 | 6.83 | 6.86 | 7.10 |
| raw:ecmwf_aifs025_single | 6.27 | 9.58 | 6.73 | 7.39 | 7.14 |
| mmean | 6.53 | 8.84 | 6.25 | 6.40 | 6.73 |
| frac-models | 6.53 | 8.84 | 6.25 | 6.40 | 6.73 |
| clim-month (short) | 10.56 | 9.89 | 7.80 | 8.41 | 8.98 |
| clim-smooth (short) | 10.72 | 9.87 | 7.81 | 8.01 | 8.94 |
| clim-pooled (short) | 10.46 | 9.93 | 7.80 | 8.41 | 8.96 |
| persist | 9.22 | 11.40 | 7.66 | 7.38 | 8.55 |
| mos-min (logistic chỉ trên trung bình mô hình) | 5.62 | 7.36 | 4.95 | 4.74 | 5.42 |
| cal-v1 (từng hạn; logistic + OLS log1p) | 5.59 | 7.41 | 4.93 | 4.80 | 5.43 |
| cal-v1 (từng hạn; ngưỡng F1 tối ưu trên train) | 5.59 | 7.41 | 4.93 | 4.80 | 5.43 |
| cal-v1-pooled (gộp hạn) | 5.59 | 7.41 | 4.92 | 4.79 | 5.43 |
| cal-v1-pooled (gộp hạn; ngưỡng F1 tối ưu trên train) | 5.59 | 7.41 | 4.92 | 4.79 | 5.43 |
| *n* | 35,390 | 18,126 | 47,886 | 27,524 | 128,926 |

**RMSE (mm/ngày; dự báo trung bình, smearing)**

| Phương pháp | Đông Bắc (12–3) | Giữa mùa 1 (4–5) | Tây Nam (6–9) | Giữa mùa 2 (10–11) | cả năm |
|---|---|---|---|---|---|
| raw:ecmwf_ifs025 | 13.97 | 14.20 | 12.56 | 10.33 | 12.78 |
| raw:gfs_seamless | 13.97 | 14.48 | 12.76 | 10.38 | 12.90 |
| raw:gem_global | 15.77 | 16.80 | 14.09 | 13.70 | 14.89 |
| raw:jma_seamless | 13.53 | 13.74 | 12.88 | 9.87 | 12.62 |
| raw:ecmwf_aifs025_single | 13.17 | 13.17 | 12.10 | 9.98 | 12.15 |
| mmean | 13.31 | 13.48 | 12.17 | 9.43 | 12.17 |
| frac-models | 13.31 | 13.48 | 12.17 | 9.43 | 12.17 |
| clim-month (short) | 15.28 | 13.97 | 12.74 | 10.68 | 13.27 |
| clim-smooth (short) | 15.36 | 13.93 | 12.81 | 10.16 | 13.23 |
| clim-pooled (short) | 15.10 | 13.94 | 12.71 | 10.57 | 13.18 |
| persist | 19.06 | 19.67 | 16.99 | 14.41 | 17.48 |
| mos-min (logistic chỉ trên trung bình mô hình) | 13.21 | 13.47 | 12.22 | 9.35 | 12.15 |
| cal-v1 (từng hạn; logistic + OLS log1p) | 13.06 | 13.34 | 12.25 | 9.49 | 12.11 |
| cal-v1 (từng hạn; ngưỡng F1 tối ưu trên train) | 13.06 | 13.34 | 12.25 | 9.49 | 12.11 |
| cal-v1-pooled (gộp hạn) | 13.01 | 13.37 | 12.19 | 9.47 | 12.08 |
| cal-v1-pooled (gộp hạn; ngưỡng F1 tối ưu trên train) | 13.01 | 13.37 | 12.19 | 9.47 | 12.08 |
| *n* | 35,390 | 18,126 | 47,886 | 27,524 | 128,926 |

**F1 cho mưa ≥ 1 mm**

| Phương pháp | Đông Bắc (12–3) | Giữa mùa 1 (4–5) | Tây Nam (6–9) | Giữa mùa 2 (10–11) | cả năm |
|---|---|---|---|---|---|
| raw:ecmwf_ifs025 | 0.547 | 0.618 | 0.508 | 0.549 | 0.546 |
| raw:gfs_seamless | 0.561 | 0.599 | 0.483 | 0.560 | 0.538 |
| raw:gem_global | 0.544 | 0.572 | 0.478 | 0.580 | 0.537 |
| raw:jma_seamless | 0.534 | 0.639 | 0.519 | 0.579 | 0.559 |
| raw:ecmwf_aifs025_single | 0.558 | 0.630 | 0.509 | 0.541 | 0.549 |
| mmean | 0.554 | 0.634 | 0.515 | 0.561 | 0.555 |
| frac-models | 0.570 | 0.630 | 0.523 | 0.578 | 0.566 |
| clim-month (short) | 0.231 | 0.444 | 0.128 | 0.472 | 0.318 |
| clim-smooth (short) | 0.316 | 0.501 | 0.130 | 0.461 | 0.352 |
| clim-pooled (short) | 0.000 | 0.370 | 0.000 | 0.464 | 0.241 |
| persist | 0.337 | 0.464 | 0.318 | 0.408 | 0.371 |
| mos-min (logistic chỉ trên trung bình mô hình) | 0.492 | 0.514 | 0.500 | 0.538 | 0.510 |
| cal-v1 (từng hạn; logistic + OLS log1p) | 0.545 | 0.602 | 0.507 | 0.600 | 0.560 |
| cal-v1 (từng hạn; ngưỡng F1 tối ưu trên train) | 0.592 | 0.623 | 0.567 | 0.593 | 0.590 |
| cal-v1-pooled (gộp hạn) | 0.559 | 0.592 | 0.516 | 0.602 | 0.564 |
| cal-v1-pooled (gộp hạn; ngưỡng F1 tối ưu trên train) | 0.585 | 0.629 | 0.567 | 0.597 | 0.590 |
| *n* | 35,390 | 18,126 | 47,886 | 27,524 | 128,926 |

**Precision**

| Phương pháp | Đông Bắc (12–3) | Giữa mùa 1 (4–5) | Tây Nam (6–9) | Giữa mùa 2 (10–11) | cả năm |
|---|---|---|---|---|---|
| raw:ecmwf_ifs025 | 0.390 | 0.464 | 0.349 | 0.384 | 0.385 |
| raw:gfs_seamless | 0.426 | 0.480 | 0.342 | 0.464 | 0.408 |
| raw:gem_global | 0.416 | 0.483 | 0.404 | 0.460 | 0.434 |
| raw:jma_seamless | 0.394 | 0.473 | 0.369 | 0.409 | 0.403 |
| raw:ecmwf_aifs025_single | 0.391 | 0.460 | 0.343 | 0.371 | 0.380 |
| mmean | 0.389 | 0.464 | 0.347 | 0.390 | 0.386 |
| frac-models | 0.410 | 0.466 | 0.359 | 0.407 | 0.400 |
| clim-month (short) | 0.279 | 0.437 | 0.329 | 0.504 | 0.402 |
| clim-smooth (short) | 0.319 | 0.471 | 0.332 | 0.483 | 0.410 |
| clim-pooled (short) | – | 0.383 | – | 0.518 | 0.451 |
| persist | 0.331 | 0.471 | 0.316 | 0.417 | 0.371 |
| mos-min (logistic chỉ trên trung bình mô hình) | 0.599 | 0.546 | 0.594 | 0.564 | 0.577 |
| cal-v1 (từng hạn; logistic + OLS log1p) | 0.595 | 0.518 | 0.569 | 0.557 | 0.558 |
| cal-v1 (từng hạn; ngưỡng F1 tối ưu trên train) | 0.489 | 0.466 | 0.431 | 0.434 | 0.451 |
| cal-v1-pooled (gộp hạn) | 0.613 | 0.510 | 0.570 | 0.551 | 0.558 |
| cal-v1-pooled (gộp hạn; ngưỡng F1 tối ưu trên train) | 0.463 | 0.468 | 0.416 | 0.431 | 0.440 |
| *n* | 35,390 | 18,126 | 47,886 | 27,524 | 128,926 |

**Recall**

| Phương pháp | Đông Bắc (12–3) | Giữa mùa 1 (4–5) | Tây Nam (6–9) | Giữa mùa 2 (10–11) | cả năm |
|---|---|---|---|---|---|
| raw:ecmwf_ifs025 | 0.917 | 0.927 | 0.934 | 0.963 | 0.935 |
| raw:gfs_seamless | 0.822 | 0.798 | 0.818 | 0.705 | 0.789 |
| raw:gem_global | 0.788 | 0.701 | 0.587 | 0.782 | 0.704 |
| raw:jma_seamless | 0.831 | 0.982 | 0.879 | 0.990 | 0.912 |
| raw:ecmwf_aifs025_single | 0.973 | 1.000 | 0.989 | 0.999 | 0.990 |
| mmean | 0.962 | 0.999 | 0.994 | 0.999 | 0.988 |
| frac-models | 0.937 | 0.973 | 0.962 | 0.995 | 0.965 |
| clim-month (short) | 0.197 | 0.451 | 0.079 | 0.444 | 0.264 |
| clim-smooth (short) | 0.314 | 0.533 | 0.081 | 0.442 | 0.309 |
| clim-pooled (short) | 0.000 | 0.358 | 0.000 | 0.420 | 0.165 |
| persist | 0.343 | 0.458 | 0.320 | 0.400 | 0.371 |
| mos-min (logistic chỉ trên trung bình mô hình) | 0.417 | 0.486 | 0.432 | 0.514 | 0.457 |
| cal-v1 (từng hạn; logistic + OLS log1p) | 0.504 | 0.717 | 0.458 | 0.650 | 0.563 |
| cal-v1 (từng hạn; ngưỡng F1 tối ưu trên train) | 0.749 | 0.938 | 0.826 | 0.936 | 0.853 |
| cal-v1-pooled (gộp hạn) | 0.514 | 0.707 | 0.471 | 0.663 | 0.571 |
| cal-v1-pooled (gộp hạn; ngưỡng F1 tối ưu trên train) | 0.792 | 0.960 | 0.887 | 0.970 | 0.896 |
| *n* | 35,390 | 18,126 | 47,886 | 27,524 | 128,926 |

## BSS theo climatology tham chiếu (hạn 1–5, mọi mùa)

| Phương pháp | clim-month (short) | clim-smooth (short) | clim-pooled (short) |
|---|---|---|---|
| mmean | -1.221 | -1.255 | -1.249 |
| frac-models | -0.538 | -0.562 | -0.558 |
| raw:ecmwf_ifs025 | -1.182 | -1.215 | -1.209 |
| cal-v1 (từng hạn; logistic + OLS log1p) | 0.210 | 0.198 | 0.201 |
| cal-v1-pooled (gộp hạn) | 0.214 | 0.202 | 0.204 |

## Biểu đồ reliability (hạn 1–5, mọi mùa, tập đánh giá)

![reliability](figures/reliability_lead1-5.png)

Hình dưới là số mẫu mỗi khoảng xác suất (thang log). Đường chéo = hiệu chỉnh hoàn hảo.

## Hạn × mùa (số mẫu từng ô)

**n (tập đánh giá)**

| Hạn | Đông Bắc (12–3) | Giữa mùa 1 (4–5) | Tây Nam (6–9) | Giữa mùa 2 (10–11) |
|---|---|---|---|---|
| d=1 | 7,093 | 3,802 | 9,612 | 5,522 |
| d=2 | 7,086 | 3,786 | 9,593 | 5,512 |
| d=3 | 7,077 | 3,773 | 9,574 | 5,508 |
| d=4 | 7,070 | 3,759 | 9,562 | 5,495 |
| d=5 | 7,064 | 3,006 | 9,545 | 5,487 |

**frac-models — BSS**

| Hạn | Đông Bắc (12–3) | Giữa mùa 1 (4–5) | Tây Nam (6–9) | Giữa mùa 2 (10–11) |
|---|---|---|---|---|
| d=1 | -0.376 (n=7,093) | -0.670 (n=3,802) | -0.574 (n=9,612) | -0.530 (n=5,522) |
| d=2 | -0.400 (n=7,086) | -0.687 (n=3,786) | -0.696 (n=9,593) | -0.645 (n=5,512) |
| d=3 | -0.451 (n=7,077) | -0.736 (n=3,773) | -0.761 (n=9,574) | -0.616 (n=5,508) |
| d=4 | -0.283 (n=7,070) | -0.596 (n=3,759) | -0.565 (n=9,562) | -0.751 (n=5,495) |
| d=5 | -0.205 (n=7,064) | -0.514 (n=3,006) | -0.635 (n=9,545) | -0.747 (n=5,487) |

**frac-models — ROC AUC**

| Hạn | Đông Bắc (12–3) | Giữa mùa 1 (4–5) | Tây Nam (6–9) | Giữa mùa 2 (10–11) |
|---|---|---|---|---|
| d=1 | 0.741 (n=7,093) | 0.591 (n=3,802) | 0.710 (n=9,612) | 0.752 (n=5,522) |
| d=2 | 0.736 (n=7,086) | 0.514 (n=3,786) | 0.711 (n=9,593) | 0.698 (n=5,512) |
| d=3 | 0.737 (n=7,077) | 0.563 (n=3,773) | 0.661 (n=9,574) | 0.733 (n=5,508) |
| d=4 | 0.763 (n=7,070) | 0.561 (n=3,759) | 0.715 (n=9,562) | 0.655 (n=5,495) |
| d=5 | 0.764 (n=7,064) | 0.569 (n=3,006) | 0.666 (n=9,545) | 0.663 (n=5,487) |

**frac-models — MAE (mm; trung vị)**

| Hạn | Đông Bắc (12–3) | Giữa mùa 1 (4–5) | Tây Nam (6–9) | Giữa mùa 2 (10–11) |
|---|---|---|---|---|
| d=1 | 6.49 (n=7,093) | 9.00 (n=3,802) | 6.21 (n=9,612) | 6.37 (n=5,522) |
| d=2 | 6.64 (n=7,086) | 9.22 (n=3,786) | 6.32 (n=9,593) | 6.54 (n=5,512) |
| d=3 | 6.65 (n=7,077) | 9.12 (n=3,773) | 6.33 (n=9,574) | 6.27 (n=5,508) |
| d=4 | 6.40 (n=7,070) | 8.64 (n=3,759) | 6.13 (n=9,562) | 6.35 (n=5,495) |
| d=5 | 6.50 (n=7,064) | 8.10 (n=3,006) | 6.27 (n=9,545) | 6.49 (n=5,487) |

**cal-v1 (từng hạn; logistic + OLS log1p) — BSS**

| Hạn | Đông Bắc (12–3) | Giữa mùa 1 (4–5) | Tây Nam (6–9) | Giữa mùa 2 (10–11) |
|---|---|---|---|---|
| d=1 | 0.336 (n=7,093) | 0.057 (n=3,802) | 0.266 (n=9,612) | 0.180 (n=5,522) |
| d=2 | 0.312 (n=7,086) | 0.047 (n=3,786) | 0.235 (n=9,593) | 0.173 (n=5,512) |
| d=3 | 0.302 (n=7,077) | 0.021 (n=3,773) | 0.211 (n=9,574) | 0.162 (n=5,508) |
| d=4 | 0.302 (n=7,070) | 0.032 (n=3,759) | 0.195 (n=9,562) | 0.092 (n=5,495) |
| d=5 | 0.279 (n=7,064) | 0.063 (n=3,006) | 0.166 (n=9,545) | 0.068 (n=5,487) |

**cal-v1 (từng hạn; logistic + OLS log1p) — ROC AUC**

| Hạn | Đông Bắc (12–3) | Giữa mùa 1 (4–5) | Tây Nam (6–9) | Giữa mùa 2 (10–11) |
|---|---|---|---|---|
| d=1 | 0.802 (n=7,093) | 0.635 (n=3,802) | 0.807 (n=9,612) | 0.774 (n=5,522) |
| d=2 | 0.786 (n=7,086) | 0.649 (n=3,786) | 0.780 (n=9,593) | 0.787 (n=5,512) |
| d=3 | 0.776 (n=7,077) | 0.598 (n=3,773) | 0.758 (n=9,574) | 0.772 (n=5,508) |
| d=4 | 0.791 (n=7,070) | 0.602 (n=3,759) | 0.743 (n=9,562) | 0.742 (n=5,495) |
| d=5 | 0.776 (n=7,064) | 0.639 (n=3,006) | 0.710 (n=9,545) | 0.691 (n=5,487) |

**cal-v1 (từng hạn; logistic + OLS log1p) — MAE (mm; trung vị)**

| Hạn | Đông Bắc (12–3) | Giữa mùa 1 (4–5) | Tây Nam (6–9) | Giữa mùa 2 (10–11) |
|---|---|---|---|---|
| d=1 | 5.35 (n=7,093) | 7.37 (n=3,802) | 4.91 (n=9,612) | 4.72 (n=5,522) |
| d=2 | 5.54 (n=7,086) | 7.44 (n=3,786) | 4.94 (n=9,593) | 4.77 (n=5,512) |
| d=3 | 5.60 (n=7,077) | 7.47 (n=3,773) | 4.88 (n=9,574) | 4.55 (n=5,508) |
| d=4 | 5.66 (n=7,070) | 7.49 (n=3,759) | 4.92 (n=9,562) | 4.95 (n=5,495) |
| d=5 | 5.82 (n=7,064) | 7.23 (n=3,006) | 4.98 (n=9,545) | 5.03 (n=5,487) |

**cal-v1-pooled (gộp hạn) — BSS**

| Hạn | Đông Bắc (12–3) | Giữa mùa 1 (4–5) | Tây Nam (6–9) | Giữa mùa 2 (10–11) |
|---|---|---|---|---|
| d=1 | 0.333 (n=7,093) | 0.060 (n=3,802) | 0.263 (n=9,612) | 0.191 (n=5,522) |
| d=2 | 0.312 (n=7,086) | 0.041 (n=3,786) | 0.244 (n=9,593) | 0.185 (n=5,512) |
| d=3 | 0.307 (n=7,077) | 0.028 (n=3,773) | 0.211 (n=9,574) | 0.163 (n=5,508) |
| d=4 | 0.313 (n=7,070) | 0.031 (n=3,759) | 0.200 (n=9,562) | 0.096 (n=5,495) |
| d=5 | 0.292 (n=7,064) | 0.069 (n=3,006) | 0.181 (n=9,545) | 0.048 (n=5,487) |

**cal-v1-pooled (gộp hạn) — ROC AUC**

| Hạn | Đông Bắc (12–3) | Giữa mùa 1 (4–5) | Tây Nam (6–9) | Giữa mùa 2 (10–11) |
|---|---|---|---|---|
| d=1 | 0.795 (n=7,093) | 0.634 (n=3,802) | 0.801 (n=9,612) | 0.777 (n=5,522) |
| d=2 | 0.786 (n=7,086) | 0.637 (n=3,786) | 0.787 (n=9,593) | 0.788 (n=5,512) |
| d=3 | 0.780 (n=7,077) | 0.587 (n=3,773) | 0.755 (n=9,574) | 0.764 (n=5,508) |
| d=4 | 0.793 (n=7,070) | 0.602 (n=3,759) | 0.754 (n=9,562) | 0.732 (n=5,495) |
| d=5 | 0.781 (n=7,064) | 0.668 (n=3,006) | 0.735 (n=9,545) | 0.708 (n=5,487) |

**cal-v1-pooled (gộp hạn) — MAE (mm; trung vị)**

| Hạn | Đông Bắc (12–3) | Giữa mùa 1 (4–5) | Tây Nam (6–9) | Giữa mùa 2 (10–11) |
|---|---|---|---|---|
| d=1 | 5.38 (n=7,093) | 7.39 (n=3,802) | 4.85 (n=9,612) | 4.65 (n=5,522) |
| d=2 | 5.56 (n=7,086) | 7.45 (n=3,786) | 4.91 (n=9,593) | 4.75 (n=5,512) |
| d=3 | 5.59 (n=7,077) | 7.43 (n=3,773) | 4.89 (n=9,574) | 4.53 (n=5,508) |
| d=4 | 5.65 (n=7,070) | 7.48 (n=3,759) | 4.93 (n=9,562) | 4.94 (n=5,495) |
| d=5 | 5.76 (n=7,064) | 7.27 (n=3,006) | 5.03 (n=9,545) | 5.09 (n=5,487) |

