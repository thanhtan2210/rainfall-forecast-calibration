## Nhận xét chính

*(Cập nhật 2026-11-23: đã có đủ NEA 2016-12 → 2026-11. BSS giờ tính so với **climatology dài hạn** `clim-smooth (long)`
(2016-12 → 2025-09, phủ 95 % ngày lịch), mốc khó hơn climatology ngắn trước đây nên BSS thấp hơn bản cũ ~0,02 dù mô hình
không đổi. Tập đánh giá 2025-10-01 → 2026-11-21 (đã lấp khoảng trống 10–11/2026); mùa gió vẫn chỉ có một năm đánh giá.)*

1. **Dự báo thô không dùng trực tiếp được, hiệu chỉnh cho lợi rõ.** BSS của mọi mô hình thô đều âm (−0,74 đến −1,32) và ROC AUC chỉ 0,59–0,63; các mô hình báo "≥ 1 mm" quá nhiều so với trạm (xem biểu đồ reliability). Sau hiệu chỉnh (`cal-v1-pooled`), BSS 0,18 và AUC ≈ 0,76; MAE giảm từ 6,6–7,9 xuống 5,6 mm.
2. **Đồng thuận giữa các mô hình có ích hơn bản thân giá trị mưa.** `frac-models` (tỷ lệ mô hình dự báo ≥ 1 mm) có AUC 0,70, cao hơn hẳn từng mô hình (0,59–0,63) và trung bình mô hình (0,60), nhưng chưa được hiệu chỉnh (BSS −0,59).
3. **Mô hình tối giản gần bằng mô hình đầy đủ.** `mos-min` (logistic chỉ trên trung bình mô hình) đạt BSS 0,179 và AUC 0,752, so với 0,176/0,755 của `cal-v1` từng hạn và 0,180 của `cal-v1-pooled`. Tháng và mưa quan trắc gần như không thêm thông tin; gộp hạn hơn một chút (+0,004 BSS).
4. **Kỹ năng giảm đều theo hạn, thay đổi nhiều theo mùa.** BSS của `cal-v1-pooled` giảm từ 0,212 (hạn 1) xuống 0,146 (hạn 5). Theo mùa: Đông Bắc (12–3) cao nhất (0,27), Tây Nam (6–9) 0,20, giữa mùa 2 (10–11) 0,15, giữa mùa 1 (4–5) gần như không có kỹ năng (0,03; mô hình thô ở đó có AUC ≈ 0,53).
5. **Climatology dài hạn là mốc tốt hơn hẳn bản ngắn.** `clim-smooth (long)` có AUC 0,60 so với 0,57 của bản ngắn, MAE 8,8 so với 9,1 mm, và chỉ 12,8 % mẫu phải dùng phương án dự phòng (bản ngắn 18,2 %); bản ngắn có BSS −0,02 so với bản dài. Persistence BSS −0,85. `cal-v1-pooled` vẫn bám đường chéo reliability khá sát. Quy ước: MAE dùng trung vị, RMSE dùng trung bình (smearing).
