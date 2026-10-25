# Nguồn dữ liệu — kiểm tra tính khả thi

Mỗi nguồn ghi: khoảng thời gian, độ phủ, tỷ lệ thiếu, độ trễ, giới hạn truy cập.
Không ghi số liệu chưa đo được; "chưa kiểm tra" nghĩa là chưa gọi thử.

Ghi chú môi trường: container cloud (2026-10-18, 2026-10-24) chặn mọi host. Từ 2026-10-25 chạy
trên máy cá nhân (Windows, Python 3.11), gọi được cả data.gov.sg lẫn Open-Meteo.

Script kiểm tra NEA rainfall: `scripts/check_nea_rainfall.py` (chỉ dùng thư viện chuẩn Python).

| Nguồn | Vai trò | Host | Trạng thái |
|---|---|---|---|
| NEA rainfall (data.gov.sg) | Ground truth mưa, 5 phút, theo trạm | `api-open.data.gov.sg` | **Đã kiểm tra 2026-10-25** — dùng được |
| NEA wind speed / direction, air temp, RH | Ground truth gió + feature, 1 phút | `api-open.data.gov.sg` | Chưa kiểm tra |
| NEA 2h nowcast / 24h forecast / 4-day outlook | Nguồn dự báo bổ sung | `api-open.data.gov.sg` | Chưa kiểm tra |
| Open-Meteo Previous Runs | Dự báo quá khứ theo hạn 1–7 ngày | `previous-runs-api.open-meteo.com` | **Đã kiểm tra 2026-10-25** — dùng được từ 01/2024 |
| Open-Meteo Forecast | Dự báo live | `api.open-meteo.com` | Chưa kiểm tra |
| Himawari-9 (NOAA trên AWS, SNS→SQS) | Push stream, mức 3 | `noaa-himawari9.s3.amazonaws.com` | Chưa kiểm tra |
| WMO WIS2 Global Broker (MQTT) | Push stream, mức 3 | `globalbroker.meteo.fr:8883` | Chưa kiểm tra |

## NEA rainfall — data.gov.sg

### Theo tài liệu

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

### Đo thực tế (2026-10-25, 14 ngày 2026-10-12 → 2026-10-25, chưa dùng API key)

Lệnh: `python scripts/check_nea_rainfall.py --sleep 1.5`. Kết quả chi tiết:
`data/interim/nea_rainfall_check/summary.json`.

- **Không cần API key** vẫn gọi được (HTTP 200). Chưa đo hạn mức có/không key.
- Schema: `{code, data: {stations, readings, readingType, readingUnit, paginationToken}, errorMsg}`;
  `readingType = "TB1 Rainfall 5 Minute Total F"`, đơn vị `mm`. Mỗi trang 25 mốc 5 phút (~2 giờ),
  sắp **mới → cũ**; một ngày đủ = 12 trang ≈ 1.1 MB JSON thô.
- **Số trạm: 89–90/ngày** (90 trạm khác nhau trong 14 ngày). Danh sách `stations` của mỗi ngày
  chỉ gồm trạm có số liệu ngày đó (meta = có số liệu ở mọi ngày).
- **Độ đầy đủ:** 13 ngày trọn vẹn đều đủ 288/288 mốc; trung vị theo trạm = 1.000; không có
  giá trị null, âm, hay > 50 mm/5 phút. Hai trạm có độ đầy đủ trung bình < 90%: S203 Pasir Panjang
  Road (0.897 trên 11 ngày), S90 Bukit Timah Road (0.890 trên 14 ngày — con số này gồm cả ngày
  hôm nay chưa hết nên hơi thấp).
- **Độ trễ:** bản ghi mới nhất 13:55 SGT khi đo lúc ~13:59 SGT → trễ ~4 phút (một lần đo).
- Max tổng ngày tại một trạm trong 14 ngày: 81.0 mm (2026-10-21); ngày 2026-10-23 toàn đảo 0.0 mm.
- Tốc độ tải không key, nghỉ 1.5 s giữa request: ~30 s/ngày (14 ngày mất 7 phút 16 s) →
  backfill đủ ~3600 ngày từ 12/2016 ước ~30 giờ nếu giữ tốc độ này; cần API key hoặc nút
  "Download files" để nhanh hơn.

### Lịch sử (mẫu ngày 15 mỗi tháng, 12/2016 → 10/2026)

Lệnh: `python scripts/check_nea_rainfall.py --sample-monthly 2016-12 2026-10 --sleep 1.5`.

Chạy 48 phút 47 s cho 119 ngày mẫu. Bảng đầy đủ: `data/interim/nea_rainfall_check/summary.json`.

- **API trả đủ lịch sử từ 2016-12-15** qua tham số `date` (ngày mẫu đầu tiên đã có 55 trạm,
  288/288 mốc). 118/119 ngày mẫu tải được.
- **Ngày không có dữ liệu:** `date=2018-04-15` trả HTTP 404
  `{"code":17,"name":"REAL_TIME_API_DATA_NOT_FOUND"}`. Dò từng ngày 2018-03-10 → 2018-05-09:
  404 ở 2018-04-12, 04-14, 04-15 (04-13 bị 429, chưa rõ); các ngày khác 200.
  → Script backfill phải coi 404 code 17 là "ngày trống", không phải lỗi.
- **Mốc thời gian thiếu trong ngày:** 08/2017 → 02/2018 thường thiếu 4–9 mốc/ngày (279–284/288);
  2018-03-15 chỉ 189/288; 2022-09-15 273/288; 2023-04-15 200/288. Các ngày mẫu khác đủ 288.
- **Số trạm thay đổi theo thời gian** (trạm có số liệu trong ngày mẫu):

  | Giai đoạn | Số trạm |
  |---|---|
  | 12/2016 – 03/2017 | 55–57 |
  | 04/2017 – 05/2020 | 48–55 |
  | 06/2020 – 12/2020 | 73–77 |
  | 01/2021 – 12/2023 | 64–72 |
  | 01/2024 – 04/2026 | 56–64 |
  | 05/2026 – 08/2026 | 77 |
  | 09/2026 – nay | 88–90 |

  Tổng cộng 113 mã trạm khác nhau xuất hiện trong 133 ngày đã tải → mô hình phải xử lý trạm
  mở/đóng (không giả định tập trạm cố định).
- Không có giá trị null, âm, hay > 50 mm/5 phút ở bất kỳ ngày mẫu nào. Max tổng ngày tại một
  trạm: 131.2 mm (2025-06-15).
- Trạm có độ đầy đủ trung bình < 90% (trên các ngày đã tải): S36 Upper Serangoon Road 0.519
  (60 ngày), S130 Clementi Stadium 0.194 (2 ngày), S127/S129/S132 (sân vận động) ~0.87 (19 ngày),
  S46 Sime Road 0.880 (45 ngày).
- **Hạn mức không key (ước lượng):** gọi liên tục cách 1.2 s thì cứ ~7 request bị một HTTP 429
  → khoảng 6 request / cửa sổ 10 s. Script đã tự retry khi 429.

## Open-Meteo Previous Runs

Đo ngày 2026-10-25, điểm `1.3521, 103.8198` (giữa đảo), `timezone=Asia/Singapore`, không key.
Endpoint: `https://previous-runs-api.open-meteo.com/v1/forecast`, biến `precipitation` và
`precipitation_previous_dayN` (N = 1..7). Theo tài liệu Open-Meteo, `previous_dayN` là giá trị
tại cùng giờ đó lấy từ lần chạy cách đó N×24 giờ, tức hạn dự báo ~N ngày (chưa tự kiểm chứng
cách gán giờ chạy).

Hạn có sẵn (thử 2026-10-10 → 2026-10-16, 168 giờ) và ngày đầu tiên có dữ liệu (một request
2020-01-01 → 2026-10-24; "đủ" = tỷ lệ giờ không null kể từ ngày đầu):

| Model | Ô lưới gần nhất | Hạn có (ngày) | `previous_day1` từ | `previous_day7` từ | Ghi chú |
|---|---|---|---|---|---|
| `ecmwf_ifs025` | 1.50, 103.75 | 1–7 | 2024-02-04 (đủ 100%) | 2024-02-10 (99.5%) | |
| `gfs_seamless` | 1.35, 103.83 | 1–7 | 2024-01-19 (100%) | 2024-01-25 (100%) | `precipitation` (day0) từ 2021-03-23 |
| `jma_seamless` | 1.50, 104.00 | 1–7 | 2020-01-01 (100%) | 2021-01-08 (99.4%) | lâu nhất; ô lưới thô, lệch đông |
| `gem_global` | 1.35, 103.80 | 1–7 | 2024-01-19 (100%) | 2024-01-25 (100%) | |
| `ecmwf_aifs025_single` | 1.50, 103.75 | 1–7 | 2025-02-18 (100%) | 2025-02-24 (100%) | mô hình AI, lịch sử ngắn |
| `best_match` | 1.37, 103.80 | 1–7 | 2024-01-19 (100%) | 2024-01-25 (100%) | trộn nhiều model, không rõ nguồn |
| `icon_seamless` / `icon_global` | 1.375, 103.875 | 1–6 | 2024-01-19 | không có | |
| `ukmo_global_deterministic_10km` | 1.41, 103.78 | 1–6 | 2024-08-08 (84%) | không có | thiếu nhiều |
| `meteofrance_arpege_world` | 1.25, 103.75 | 1–3 | — | không có | |
| `cma_grapes_global` | 1.31, 103.88 | 1–4 | — | không có | tổng mưa 3 ngày = 0 → nghi lỗi |
| `bom_access_global`, `kma_seamless` | — | không | — | — | toàn null |

Kết luận tạm:
- Mốc chung cho hạn 1–7 của nhiều model là **~2024-01-25** → tập huấn luyện/kiểm định MOS khả thi
  ~21 tháng (01/2024 → 10/2026) với ECMWF IFS, GFS, GEM, JMA; thêm ICON (hạn 1–6).
- JMA là model duy nhất có hạn 7 từ 2021 nếu cần chuỗi dài hơn.
- Như dự đoán trong `scope.md`, mỗi model chỉ có 1–2 ô lưới phủ đảo → feature dự báo gần như
  như nhau giữa các trạm.
- Chưa đo: giới hạn gọi API (theo tài liệu: free, phi thương mại), thời gian phát hành mỗi run.
