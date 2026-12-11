# Cụm trạm theo chế độ mưa (kmeans-clim12x2-corrpca-v1)

74 trạm có ≥ 730 ngày hợp lệ trong 2016-12-01 → 2025-09-30; chọn k = 3 (silhouette 0.202).

| k | silhouette |
|---|---|
| 3 | 0.202 |
| 4 | 0.204 |
| 5 | 0.176 |
| 6 | 0.199 |
| 7 | 0.171 |
| 8 | 0.176 |

| Cụm | Số trạm | Tâm (lat, lon) | Tỷ lệ ngày ≥ 1 mm | Mưa TB (mm/ngày) | Tháng ướt nhất | Tương quan trong cụm | Ví dụ trạm |
|---|---|---|---|---|---|---|---|
| 0 | 30 | 1.367, 103.789 | 0.456 | 7.39 | 11 | 0.63 | Macritchie Reservoir, Lower Peirce Reservoir, Sungei Kadut Street 3 |
| 1 | 18 | 1.359, 103.803 | 0.471 | 8.51 | 11 | 0.63 | Sunset Way, Pasir Panjang Road, Yishun Ring Road |
| 2 | 26 | 1.314, 103.877 | 0.408 | 6.38 | 11 | 0.60 | Jalan Noordin (Pulau Ubin), East Coast Park, Marina Barrage |

Tương quan trung bình giữa mọi cặp trạm: 0.59.
