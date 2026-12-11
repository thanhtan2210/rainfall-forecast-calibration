# Phạm vi bài toán

Cập nhật: 2026-10-19. Tài liệu sống — sửa khi có quyết định mới.

## Đã chốt

- **Vị trí: Singapore.** Lý do: mạng trạm đo mưa công khai, dày, cập nhật 5 phút (NEA qua
  data.gov.sg), có lịch sử nhiều năm → vừa có ground truth là cảm biến thật, vừa có luồng
  dữ liệu thời gian thực để làm streaming. Kích thước bản đồ không quan trọng.
- **Trọng tâm: streaming.** Kiến trúc thiên về xử lý dòng; lịch sử cũng được đưa qua cùng
  pipeline bằng cách replay.
- Cấu hình vùng vẫn tách riêng (`regions/<tên>.yaml`), không hard-code Singapore trong logic
  xử lý; chỉ các adapter nguồn dữ liệu là riêng cho từng nước.

## Phát biểu bài toán

Tại thời điểm phát hành `t`, với mỗi trạm `s` và hạn `d ∈ {1..7}` ngày, dự báo:

- lượng mưa ngày `R(s, t+d)` và xác suất `P(R ≥ ngưỡng)` (ngưỡng dự kiến 1/10/25 mm);
- hướng gió ngày (vector trung bình u, v → 8 hướng) — mục tiêu phụ;
- tổng mưa tuần.

Chỉ dùng thông tin đã có tại `t`. Ngày tính theo giờ Singapore (SGT, UTC+8), 00:00–24:00;
vì có dữ liệu 5 phút nên tự cộng đúng cửa sổ này cho cả quan trắc lẫn dự báo.

## Bốn nhiệm vụ của đề → nguồn dữ liệu

| Nhiệm vụ | Nguồn dự kiến |
|---|---|
| 1. Cảm biến mưa quá khứ | NEA rainfall 5 phút theo trạm (data.gov.sg); gió/nhiệt/ẩm 1 phút |
| 2. Dự báo quá khứ | Open-Meteo Previous Runs (nhiều mô hình, hạn 1–7 ngày); NEA 24h / 4-day outlook nếu lấy được lịch sử |
| 3. Mô hình mưa cục bộ | Hiệu chỉnh (MOS) theo trạm, gộp nhiều trạm; baseline: dự báo thô, climatology, persistence, bias correction |
| 4. Dự báo tuần tới | Dự báo live mỗi lần chạy mô hình → áp mô hình (3) → bản đồ 7 ngày |

Trạng thái kiểm tra từng nguồn: xem `docs/design/data_sources.md`.

## Kiến trúc (hướng Kappa + lakehouse)

```
Producers (poll/push)          Kafka topics             Spark Structured Streaming        Delta (bronze/silver/gold)
NEA rainfall 5'      ─┐        obs.rain                 QC + khử trùng lặp                 bronze: bản ghi thô
NEA gió/nhiệt/ẩm 1'  ─┤        obs.met                  cửa sổ 5' → giờ → ngày (SGT)       silver: chuẩn hóa, QC
NEA nowcast/24h/4d   ─┼──────> fcst.nea        ───────> watermark cho dữ liệu trễ/sửa ───> gold: feature (trạm, ngày, hạn)
Open-Meteo mỗi run   ─┤        fcst.nwp                 feature cuộn 1h/3h/24h                     │
Replay lịch sử       ─┘        (cùng topic)             chấm điểm dự báo liên tục                  ▼
                                                                                   train batch → model → dự báo 7 ngày → bản đồ
```

- Quan trắc là chuỗi sự kiện có timestamp nên **replay được qua Kafka**: backfill lịch sử và
  chạy live dùng chung một code streaming (đúng tinh thần Kappa). Replay tăng tốc cũng là
  cách kiểm tra tải.
- Huấn luyện vẫn là batch trên bảng gold.
- Báo cáo cần so sánh với Lambda (hai đường batch/speed, lặp logic) và nêu vì sao chọn hướng này.

### Các bài toán streaming cụ thể

1. Gộp 5 phút → giờ → ngày theo event-time, có watermark; NEA ghi rõ dữ liệu có thể thiếu
   và bị sửa sau → ghi bằng MERGE/upsert (veracity).
2. QC trực tuyến: trạm kẹt giá trị, giá trị đột biến, trạm im lặng.
3. Khử trùng lặp khi poll chồng lấn (Bloom filter — chương 6).
4. Feature trực tuyến: mưa cuộn 1h/3h/24h, tỷ lệ trạm đang mưa toàn đảo.
5. Phát hiện sự kiện mưa lớn vượt ngưỡng (alert stream).
6. Chấm điểm dự báo liên tục: join luồng dự báo với tổng mưa ngày khi ngày kết thúc →
   kỹ năng cuộn theo nguồn và theo hạn.

## Phân mức

| Mức | Nội dung |
|---|---|
| 1. MVP | Poller NEA rainfall + Open-Meteo → Kafka → Spark Streaming → Delta; một mô hình hiệu chỉnh + baseline; bản đồ 7 ngày |
| 2. Streaming đầy đủ | Thêm gió/nhiệt/ẩm 1 phút, dự báo NEA, QC trực tuyến, alert, chấm điểm liên tục, replay lịch sử |
| 3. Mở rộng | Gom cụm trạm theo chế độ mưa; analog forecasting (LSH); nguồn push thật (Himawari qua SNS/SQS, WIS2 MQTT) |

## Ngoài phạm vi

Tự chạy mô hình NWP; nowcasting bằng radar/deep learning; dự báo theo giờ; cảnh báo ngập.

## Lưu ý đã biết

- Singapore nhỏ (~50 × 27 km): lưới mô hình NWP chỉ có vài ô phủ đảo → feature dự báo gần
  như giống nhau giữa các trạm; khác biệt cục bộ chủ yếu đến từ quan trắc.
- Lưu lượng thực không lớn (vài chục trạm × 5 phút): velocity có thật nhưng throughput thấp;
  volume chủ yếu đến từ lịch sử + dự báo theo giờ × nhiều mô hình × 7 hạn.
- Mưa quanh năm (gió mùa Đông Bắc ~12–3, Tây Nam ~6–9, giữa mùa ~4–5 và 10–11): ít ngày
  khô hơn TP.HCM nên metric ít bị số 0 làm đẹp, nhưng mưa dông cục bộ khó dự báo ở hạn dài.
- data.gov.sg áp giới hạn tần suất gọi (tính theo cửa sổ 10 giây); cần API key miễn phí và
  điều tốc khi backfill.

## Quyết định còn mở

- Hạ tầng: Kafka + Spark + Delta trong Docker Compose có chạy nổi trên máy nhóm không.
- Thuật toán chương 2/3/9 nào đưa vào mức 3.
