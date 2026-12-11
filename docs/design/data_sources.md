# Nguồn dữ liệu — kiểm tra tính khả thi

Mỗi nguồn ghi: khoảng thời gian, độ phủ, tỷ lệ thiếu, độ trễ, giới hạn truy cập.
Không ghi số liệu chưa đo được; "chưa kiểm tra" nghĩa là chưa gọi thử.

Ghi chú môi trường: container cloud (2026-10-18, 2026-10-24) chặn mọi host. Từ 2026-10-25 chạy
trên máy cá nhân (Windows, Python 3.11), gọi được cả data.gov.sg lẫn Open-Meteo.

Script kiểm tra NEA rainfall: `rainfall.ingest.check_nea_rainfall` (chỉ dùng thư viện chuẩn Python).

| Nguồn | Vai trò | Host | Trạng thái |
|---|---|---|---|
| NEA rainfall (data.gov.sg) | Ground truth mưa, 5 phút, theo trạm | `api-open.data.gov.sg` | **Đã kiểm tra 2026-10-25** — dùng được |
| NEA wind speed / direction, air temp, RH | Ground truth gió + feature, 1 phút | `api-open.data.gov.sg` | **Đã kiểm tra 2026-11-23** — dùng được từ 2017; **ngừng dùng từ 2026-11-24** (dữ liệu đã tải vẫn giữ trên server) |
| NEA 2h nowcast / 24h forecast / 4-day outlook | Nguồn dự báo bổ sung | `api-open.data.gov.sg` | 24h, 4 ngày: **đã kiểm tra 2026-11-23** — dùng được từ 2017 (`rainfall.ingest.check_nea_forecast`); 2h nowcast chưa |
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

Lệnh: `python -m rainfall.ingest.check_nea_rainfall --sleep 1.5`. Kết quả chi tiết:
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

Lệnh: `python -m rainfall.ingest.check_nea_rainfall --sample-monthly 2016-12 2026-10 --sleep 1.5`.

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

## Backfill bronze (số đo ngày 2026-10-26)

Script: `rainfall.ingest.backfill_nea_rainfall`, `rainfall.ingest.backfill_openmeteo_previous_runs`; thống kê:
`python -m rainfall.batch.bronze_stats nea|openmeteo` (cần `.venv`, xem `requirements.txt`). Dữ liệu nằm
ở `data/bronze/` (không commit). Thiết kế: `docs/design/data_flows.md`. Môi trường: Windows, Python 3.11,
pyarrow 26.0.

### NEA — nút "Download files"

Thử trước khi backfill qua API (`initiate-download` → `poll-download` của data.gov.sg):

| Dataset | File | Kích thước | Sửa lần cuối | Nội dung |
|---|---|---|---|---|
| Rainfall `d_6580738cdd7db79374ed3152159fbd69` | `.json` | 9 664 byte | 2025-12-16 | OpenAPI 3.0.3, đường dẫn `/rainfall` |
| Air Temperature `d_66b77726bbae1b33f218db60ff5861f0` | `.json` | 9 685 byte | 2025-12-16 | OpenAPI 3.0.3, đường dẫn `/air-temperature` |

Cả hai chỉ là tài liệu API, không có số liệu theo trạm → **không đạt** điều kiện chấp nhận
(`data_flows.md` mục 1.8) → backfill qua API. Ba dataset còn lại của collection (độ ẩm, hướng gió, tốc
độ gió) chưa kiểm.

### NEA rainfall → `data/bronze/obs_rain` (backfill **chưa xong**, đang chạy lại)

Cập nhật 2026-10-27: backfill chạy lại từ 2026-10-26 16:54 UTC với thứ tự mới (2024-01-25 → hôm qua, rồi cũ hơn), vẫn
**không có `DATA_GOV_SG_API_KEY`**. Đo trong 15,5 phút đầu: 38 ngày, tức ~25 giây/ngày (~0.5 request/giây, 3 luồng,
khoảng cách ≥ 1.8 s), 2 lần 429 (bộ điều tốc tự giãn lên 2.3 s), 0 lỗi; ước tính còn ~23 giờ cho ~3 430 ngày. Các số
dưới đây đo lúc dừng lần 1 (2026-10-26 16:14 UTC); tính lại bằng `rainfall.batch.bronze_stats nea`.

- **Chưa có `DATA_GOV_SG_API_KEY`** trong môi trường nên chạy không key. Bộ điều tốc chung giữ
  khoảng cách ≥ 1.8 s giữa hai request, 3 ngày tải song song; tự giãn thêm khi gặp 429.
  Tốc độ đo được ~31 giây/ngày (≈ 0.4 request/giây; ước tính toàn bộ ~22–32 giờ), gặp 4 lần 429 (một
  phần do tôi gọi chen thăm dò trong lúc chạy), 0 lỗi.
- Đã làm: **146 ngày có dữ liệu + 1 ngày 404 code 17** (2016-12-01), tức 2016-12-01 → 2017-04-26, trên
  tổng 3 616 ngày (2016-12-01 → 2026-10-25). Còn lại 3 469 ngày; ngày đã xong sẽ được bỏ qua khi chạy lại.
  Thứ tự tải của lần chạy tới (đã sửa script): 2024-01-25 → hôm qua trước, rồi 2016-12-01 → 2024-01-24.
- Số dòng: **2 250 285**; 60 trạm khác nhau; giá trị lớn nhất 14.2 mm/5 phút; không giá trị null/âm.
- **Thiếu:** 6 ngày có < 288 mốc 5 phút; tỷ lệ thiếu tổng (dòng / (số trạm có số liệu trong ngày × 288)) =
  **3.32%**. Trạm-ngày hợp lệ làm đáp án (≥ 274/288 mốc, Q3): 7 446 / 8 082 = **92.13%**
  (2016: 92.4%; 2017: 92.1%). Trạm có tỉ lệ hợp lệ thấp: S72 (0%/13 ngày), S103 (0%/13), S60 (21%/73),
  S106 (48%/145), S89 (51%/146), S102 (66%/139), S118 (77%/145). Giai đoạn này kém đầy đủ hơn
  2026 (2026-10-12 → 24: gần 100% mốc ở 89 trạm), nên cỡ mẫu đáp án thật sự dùng được cần tính lại sau khi backfill xong.
- Dung lượng: bronze `obs_rain` 0.9 MB + `ref_stations` 0.6 MB (≈ 10.6 KB/ngày); raw JSON 87.2 MB
  (≈ 0.6 MB/ngày) → ngoại suy toàn bộ ~40 MB bronze + ~2.2 GB raw (ngày gần đây nhiều dòng hơn nên bronze có thể lớn hơn).

### Open-Meteo Previous Runs → `data/bronze/fcst_nwp` (**xong**)

- Chạy 2026-10-26 15:17 → 16:13 UTC (tổng 49 phút thời gian request), **764/764 chunk** (mô hình × ô × tháng),
  0 lỗi, 0 lần 429. Không dùng API key.
- Phạm vi: 5 mô hình × 24 ô (IFS 4, GFS 7, GEM 6, JMA 3, AIFS 4), `previous_day0..7`, biến `precipitation`,
  `wind_speed_10m`, `wind_direction_10m` (từ API) và `wind_u_10m`, `wind_v_10m` (tính). Từ 2024-01-25
  (AIFS từ 2025-02-01) đến 2026-10-25 (UTC): 24 120 giờ/ô (AIFS 15 168).
- Tổng **21 569 846 dòng**, **64.8 MB** Parquet (zstd). Mỗi bản ghi có `init_time` theo quy tắc B (lưới 6 giờ) và
  `issue_time = init_time + 12 h`.

| Mô hình | Ô | Dòng | Dung lượng | Thiếu mưa N=0 / N=1 / N=7 | Thiếu gió N=0 / N=1 / N=7 |
|---|---|---|---|---|---|
| `ecmwf_ifs025` | 4 | 3 809 260 | 10.1 MB | 1.89% / 0.99% / 2.12% | 0.90% / 1.00% / 1.59% |
| `gfs_seamless` | 7 | 6 753 180 | 21.5 MB | 0.00% / 0.00% / 0.05% | 0.00% / 0.00% / 0.05% |
| `gem_global` | 6 | 5 765 934 | 21.0 MB | 0.00% / 0.00% / 0.04% | 0.00% / 0.00% / 0.53% |
| `jma_seamless` | 3 | 2 890 584 | 6.4 MB | 0.00% / 0.00% / 1.32% | 0.00% / 0.00% / 0.00% |
| `ecmwf_aifs025_single` | 4 | 2 350 888 | 5.8 MB | 2.50% / 2.66% / 3.61% | 2.53% / 2.69% / 3.64% |

Thiếu mưa theo N (mọi ô của mô hình): IFS 0.99–2.12% (N=0: 1.89%); GFS 0–0.05%; GEM 0–0.49%; JMA 0–1.32%;
AIFS 2.50–5.23% (N=4 cao nhất). Thiếu = 1 − (giá trị khác null) / (số giờ của các tháng đã tải).

Nguồn gốc phần thiếu (kiểm cho mưa N=0 của IFS và AIFS): thiếu **tập trung thành đoạn liên tục, không rải rác**.
AIFS: 379 giờ đầu chuỗi (2025-02-01 → 2025-02-16 18Z; dữ liệu thật bắt đầu 2025-02-16 19Z) → sau đó 0%.
IFS: 214 giờ đầu chuỗi (2024-01-25 → 2024-02-02 21Z) và một khoảng trống 243 giờ (2024-02-19 22Z → 2024-03-01 00Z) ở N=0.
Các khoảng trống của GEM (≤ 0.49%) và JMA (1.32%) chưa định vị. Tỷ lệ thiếu cao hơn ở N lớn của AIFS/IFS
cho thấy phần lớn thiếu là dữ liệu chưa tồn tại ở đầu chuỗi chứ không phải lỗi tải.


## NEA gió / nhiệt / ẩm 1 phút (kiểm tra 2026-11-23; ngừng dùng 2026-11-24, script đã xóa)

- Endpoint `v2/real-time/api/{air-temperature, relative-humidity, wind-speed, wind-direction}`; cùng định dạng rainfall,
  `?date=` phân trang 25 phút/trang (mới nhất trước) → ~58 trang/biến/ngày.
- 17 trạm, **trùng mã và vị trí với trạm mưa** (17/17 nhiệt/ẩm, 16/17 gió) → ghép trực tiếp theo station_id.
- Đầy đủ 20–22/11/2026: phủ phút trung vị 99,8 % (gió hướng 99,4 %), không trùng, không null, không giá trị ngoài miền.
- Gió: `Wind Speed AVG(S)10M M1M` (trung bình 10 phút, cập nhật mỗi phút), **knot**; hướng là hướng gió thổi TỪ, độ.
- Độ trễ endpoint latest: gió ~3,7 phút, ẩm ~4,7 phút, nhiệt ~5,8 phút (max ~8 phút) → trang 1 (25 phút) đủ cho poll 60 s.
- Lịch sử (01/06 mỗi năm): 11–17 trạm, nhịp 60 s từ 2017; 2016 chỉ có nhiệt độ và mốc lệch giây (:59 → làm tròn về phút).


## NEA dự báo 24 giờ / 4 ngày (kiểm tra 2026-11-23, `rainfall.ingest.check_nea_forecast`)

- `twenty-four-hr-forecast`, `four-day-outlook`; `?date=D` trả mọi lần phát hành trong ngày D (một trang).
- Dự báo là MÃ thời tiết (TL, SH, LR, RA, PS, CL, PC…), không có xác suất. 24h: 3–4 khoảng × 5 vùng + phần chung;
  4 ngày: một mã toàn đảo cho mỗi ngày D+1..D+4, kèm nhiệt/ẩm/gió.
- Mẫu 94 ngày 2017–2026: 24h thiếu 3, 4 ngày thiếu 4. Phát hành 24h ~6–12 lần/ngày (05:30, 11:30, 17:30, 23:30 là chính),
  4 ngày 2 lần (~05:00, ~17:00). Công bố sau giờ phát hành ~9 phút (p90 12).
- Luôn có bản 4 ngày trước 08:00 SGT và bản 24h trước 18:00 SGT. Bản 4 ngày báo mưa ở 91 % số ngày.
