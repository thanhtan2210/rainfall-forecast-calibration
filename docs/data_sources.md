# Nguồn dữ liệu — kiểm tra tính khả thi

Mỗi nguồn ghi: khoảng thời gian, độ phủ, tỷ lệ thiếu, độ trễ, giới hạn truy cập.
Không ghi số liệu chưa đo được; "chưa kiểm tra" nghĩa là chưa gọi thử.

Ghi chú môi trường: ngày 2026-10-18 và lại ngày 2026-10-24 (sau khi đã chỉnh cài đặt mạng),
container cloud vẫn chặn mọi host bên dưới (proxy trả 403, kể cả `example.com`), nên chưa gọi
thử được nguồn nào.

Script kiểm tra NEA rainfall: `scripts/check_nea_rainfall.py` (chỉ dùng thư viện chuẩn Python).
Đã chạy thật ngày 2026-10-24 → lỗi 403 ở mọi request; phần phân tích mới chỉ được kiểm tra
bằng dữ liệu giả lập, chưa có số liệu thật.

| Nguồn | Vai trò | Host | Trạng thái |
|---|---|---|---|
| NEA rainfall (data.gov.sg) | Ground truth mưa, 5 phút, theo trạm | `api-open.data.gov.sg` | Chưa kiểm tra |
| NEA wind speed / direction, air temp, RH | Ground truth gió + feature, 1 phút | `api-open.data.gov.sg` | Chưa kiểm tra |
| NEA 2h nowcast / 24h forecast / 4-day outlook | Nguồn dự báo bổ sung | `api-open.data.gov.sg` | Chưa kiểm tra |
| Open-Meteo Previous Runs | Dự báo quá khứ theo hạn 1–7 ngày | `previous-runs-api.open-meteo.com` | Chưa kiểm tra |
| Open-Meteo Forecast | Dự báo live | `api.open-meteo.com` | Chưa kiểm tra |
| Himawari-9 (NOAA trên AWS, SNS→SQS) | Push stream, mức 3 | `noaa-himawari9.s3.amazonaws.com` | Chưa kiểm tra |
| WMO WIS2 Global Broker (MQTT) | Push stream, mức 3 | `globalbroker.meteo.fr:8883` | Chưa kiểm tra |

## Theo tài liệu (chưa đo thực tế)

### NEA rainfall — data.gov.sg

Xác nhận từ trang dataset (ảnh chụp do người dùng gửi, 2026-10-25):
- Dataset "Rainfall across Singapore" (NEA), thuộc collection 1459 "Realtime Weather Readings
  across Singapore": **Data from Dec 2016 to Oct 2026**, cập nhật 5 phút.
- Endpoint: `https://api-open.data.gov.sg/v2/real-time/api/rainfall`; tham số `date`
  (`YYYY-MM-DD` → mọi bản ghi của ngày; `YYYY-MM-DDTHH:mm:ss` → bản ghi tại thời điểm đó);
  không có `date` → bản ghi mới nhất; đơn vị mm; header API key: `x-api-key`.
- Trang ghi: dữ liệu có thể có khoảng trống do sự cố kỹ thuật và có thể bị sửa sau.
- Collection 1459 cũng có Air Temperature (từ 05/2016), Relative Humidity (từ 11/2016),
  Wind Direction, Wind Speed; có nút "Download files (5)".
- Collection 1456 "Weather Forecast": 2-hour, 24-hour, 4-day forecast, coverage 03/2016–10/2026.
- Giới hạn tần suất tính theo cửa sổ 10 giây; có API key thì hạn mức cao hơn.

Cần đo (script): số trạm, % thiếu theo trạm, độ trễ thực tế, API có trả đủ lịch sử từ 2016
qua tham số `date` không, kích thước file trong "Download files".

### Open-Meteo Previous Runs

Cần đo: mô hình nào có cho Singapore, dữ liệu bắt đầu từ ngày nào, cách `previous_dayN`
gán giờ, giới hạn gọi API.
