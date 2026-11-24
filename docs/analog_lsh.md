# Dự báo analog bằng LSH (giai đoạn 7, thử nghiệm — không triển khai)

`rainfall.model.analog_forecast --evaluate`, 2026-11-24.

## Phương pháp

- **Vector của một (trạm, ngày phát hành):** log1p mưa dự báo của 5 mô hình × hạn 1–5 (parity), tổng 25 chiều, chuẩn hóa z.
- **Thư viện:** `gold.training_set`, chỉ gồm các lần phát hành mà mọi nhãn hạn ≤ 5 đều ≤ 2025-09-30. Tổng 37 027 (trạm, ngày phát hành).
- **Tìm láng giềng:** LSH p-stable (Euclid). Chỉ xét analog cùng mùa (lệch ±45 ngày) và có ngày phát hành sớm hơn ít nhất 6 ngày, rồi xếp lại theo khoảng cách thật.
- **Xác suất:** P(≥ t) = tỷ lệ K analog có mưa quan trắc ≥ t.
- **Tập test:** từ 2025-10-01, chỉ các lần phát hành đủ 5 mô hình (25 902 lần phát hành × trạm). Đây cũng là tập đánh giá của `cal-v1-pooled`.

## Kết quả (≥ 1 mm, hạn 1–5 gộp)

| Cấu hình | Trùng với kNN chính xác | Brier | BSS (so với climatology dài hạn) | AUC |
|---|---|---|---|---|
| K = 50, w = 4, 12 bảng × 4 phép chiếu | 29 % | 0,246 | −0,069 | 0,651 |
| K = 100, w = 8, 20 bảng | 93 % | 0,230 | 0,001 | 0,670 |
| K = 300, w = 8, 20 bảng | 91 % | 0,209 | 0,093 | 0,700 |
| *cal-v1-pooled (để so sánh)* | | | *0,180* | *0,759* |

Hạn 1 với K = 300: BSS 0,150, AUC 0,729.

## Kết luận

- Khi xô LSH đủ rộng (w = 8), tập láng giềng của LSH trùng tới 91–93 % với kNN chính xác. Vì vậy kết quả kém **không phải do LSH**.
- Analog vẫn thua rõ cal-v1. Thư viện chỉ có khoảng 20 tháng dự báo, nên trong cửa sổ mùa ±45 ngày mỗi truy vấn chỉ tìm được vài nghìn ứng viên. Phải lấy K lớn mới giảm được nhiễu, nhưng khi đó dự báo bị kéo về gần climatology.
- **Không đưa vào chu kỳ live.** Script vẫn giữ lại để thử lại khi có thêm lịch sử: Open-Meteo Previous Runs từ 2024 trở về trước, hoặc dùng p_analog làm feature cho mô hình hiệu chỉnh.
