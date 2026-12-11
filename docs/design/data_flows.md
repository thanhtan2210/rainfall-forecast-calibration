# Luồng dữ liệu

Cập nhật: 2026-10-25. Tài liệu thiết kế — chưa có Kafka/Spark/pipeline. Bối cảnh: `docs/design/scope.md`,
trạng thái nguồn: `docs/design/data_sources.md`. Response mẫu thật: `docs/samples/` (mục 0.3).

Mọi số đo trong tài liệu này đo ngày **2026-10-25** từ máy cá nhân (Windows), không dùng API key,
trừ khi ghi khác. Ví dụ bản ghi đều lấy từ các file trong `docs/samples/`.

## Quyết định đã chốt (2026-10-25)

| # | Quyết định | Áp dụng ở |
|---|---|---|
| Q1 | Phát hành hằng ngày lúc **08:00 SGT** (00:00Z); độ trễ phát hành giả định **L = 12 h** cho mọi mô hình | 6.2, 7 |
| Q2 | MVP phục vụ bằng cách chọn **(b) `parity`** — live chỉ dùng phần dữ liệu mà Previous Runs cũng lộ ra; chạy song song **(a) `latest`** — lần chạy mới nhất — chỉ để so sánh kỹ năng | 2.7, 6.2, 7 |
| Q3 | Đáp án hợp lệ khi **≥ 95% mốc 5 phút** (`n_readings ≥ 274/288`), xét **theo từng trạm, từng ngày**; chốt ngày D lúc **06:00 SGT ngày D+1**, ghi bằng **MERGE** | 1.5, 1.7, 6.4, 7 |
| Q4 | Backfill NEA: thử **"Download files"** (collection 1459) trước; không đủ thì backfill qua API với key trong biến môi trường **`DATA_GOV_SG_API_KEY`**. **Kết quả 2026-10-26:** "Download files" không đạt (chỉ là tài liệu OpenAPI) → backfill qua API; `DATA_GOV_SG_API_KEY` chưa có trong môi trường nên đã chạy không key (script tự dùng key khi có biến này) | 1.8 |
| Q5 | Quy tắc B dùng **lưới chu kỳ đều 6 giờ (00/06/12/18Z) cho mọi mô hình**, kể cả GEM (hiện chỉ có 00/12Z), vì chưa kiểm được lưới chu kỳ lịch sử; chi phí đã đo ở 2.2 | 2.2, Câu hỏi mở #5 |

## 0. Quy ước chung

### 0.1 Thời gian

- Lưu mọi timestamp dạng `TIMESTAMP` (UTC) trong Delta; trong Kafka là chuỗi ISO-8601 **có offset**
  (giữ nguyên offset nguồn: NEA trả `+08:00`, Open-Meteo được gọi với `timezone=GMT` → ghi `Z`).
- Ngày mục tiêu = **ngày SGT** (UTC+8), 00:00–24:00.
- Một giá trị tích lũy được gắn với **thời điểm cuối khoảng**: `event_time` = cuối khoảng,
  `interval_s` = độ dài khoảng. Ngày/giờ của bản ghi tính theo **đầu khoảng**:
  `day_sgt = to_date(from_utc_timestamp(event_time - interval_s, 'Asia/Singapore'))`.
  Nhờ vậy ngày D gồm các khoảng (D 00:00, D+1 00:00] SGT cho cả quan trắc lẫn dự báo.
  - Open-Meteo: giá trị giờ `H` là tổng của giờ **trước** `H` — kiểm chứng: Single Run khởi tạo
    12Z có giá trị `null` ở đúng 12:00 và có số từ 13:00 (`docs/samples/openmeteo_single_run_gfs_2026-10-20T12Z.json`).
  - NEA: **chưa rõ** timestamp là đầu hay cuối khoảng 5 phút (xem Câu hỏi còn mở #1). Tạm giả
    định là cuối khoảng; nếu sai chỉ lệch 1/288 mốc ở biên ngày.
- Ba mốc thời gian của mỗi bản ghi dự báo:
  - `event_time` (= valid time): thời điểm mà dự báo nói tới (cuối giờ tích lũy);
  - `init_time`: giờ khởi tạo lần chạy mô hình (00/06/12/18Z);
  - `issue_time`: thời điểm dự báo **được coi là đã phát hành/dùng được** — mốc dùng để chống
    leakage (mục 6). `lead_h = event_time − init_time` (giờ).
- `ingest_time`: thời điểm producer nhận response (UTC), luôn có.

### 0.2 Bất biến live = replay

Producer live và producer replay dùng **chung hàm chuẩn hóa** (`raw response → list[record]`) và
ghi vào **cùng topic**. Bản ghi chỉ khác ở `ingest_time` và `producer_mode ∈ {live, replay}`;
`producer_mode` chỉ dùng để giám sát, code streaming **không được rẽ nhánh** theo nó. Tính đúng
không dựa vào việc watermark loại bản ghi trễ (mục 0.4), nên dữ liệu lịch sử bơm vào muộn vẫn
được tính.

### 0.3 Response mẫu (`docs/samples/`, gọi ngày 2026-10-25)

| File | Nguồn | Ghi chú |
|---|---|---|
| `nea_rainfall_latest_2026-10-25T2120.json` | NEA, không `date` | cắt còn 3 trạm (bản gốc 89 trạm, 12.9 KB) |
| `nea_rainfall_date_2026-10-25_page1.json` | NEA, `date=2026-10-25` trang 1 | cắt còn 3 trạm, 3 mốc (bản gốc 25 mốc, 78.7 KB); mốc 21:35 mới có 4 trạm |
| `nea_rainfall_404_2018-04-15.json` | NEA, ngày không có dữ liệu | nguyên bản |
| `openmeteo_previous_runs_gfs_2026-10-21_gmt.json` | Previous Runs, GFS, `previous_day1..7` | nguyên bản |
| `openmeteo_single_run_gfs_2026-10-20T12Z.json` | Single Runs, GFS run 12Z | cắt 30 giờ đầu |
| `openmeteo_forecast_5models_2026-10-25.json` | Forecast, 5 mô hình | cắt 30 giờ đầu (bản gốc 192 giờ) |
| `openmeteo_model_meta_2026-10-25T1338Z.json` | `/data/<model>/static/meta.json` | bỏ trường `crs_wkt` |
| `openmeteo_station_cells_2026-10-25.json` | Forecast, 89 vị trí trạm | ánh xạ trạm → ô lưới (mục 6.1) |
| `nea_rainfall_latency_poll_2026-10-25.txt` | NEA, poll 30 s × 40 lần | đo độ trễ (mục 1.5) |

### 0.4 Mẫu xử lý chung của mọi luồng

```
Kafka topic ──> [Spark job] parse JSON → withWatermark(event_time) → dropDuplicatesWithinWatermark(khóa)
                 └─ foreachBatch:
                      1. append micro-batch vào bronze (kèm topic/partition/offset Kafka)
                      2. MERGE vào silver theo khóa tự nhiên (insert mới / update nếu giá trị đổi)
                      3. lấy tập khóa tổng hợp bị ảnh hưởng (vd. (station_id, day_sgt))
                         → tính lại từ silver → MERGE vào bảng tổng hợp
```

- **Khử trùng lặp hai lớp:** `dropDuplicatesWithinWatermark` (hoặc Bloom filter — chương 6) giảm
  ghi thừa; **MERGE theo khóa tự nhiên** là lớp đảm bảo đúng (idempotent), nên bản trùng lọt qua
  watermark hay replay lại cả ngày đều vô hại.
- **Watermark chỉ để giới hạn state**, không dùng để loại dữ liệu: bước 3 tính lại toàn bộ khóa
  bị ảnh hưởng từ silver, nên bản ghi đến muộn (hoặc bị sửa) luôn được phản ánh.
- Bảng tổng hợp có cờ `is_final`; khi một bản ghi làm đổi giá trị của khóa đã final, ghi
  `revision_count += 1` và phát lại việc chấm điểm cho khóa đó (mục 7).

## Danh sách luồng

| # | Luồng | Mức | Topic | Nhiệm vụ đề |
|---|---|---|---|---|
| 1 | NEA Rainfall (quan trắc mưa 5 phút) | **MVP** | `obs.rain` | 1, 3, 4 (đáp án + feature) |
| 1b | Danh mục trạm NEA | **MVP** | `ref.stations` | 1, 4 (bản đồ) |
| 2 | Open-Meteo Previous Runs (dự báo quá khứ) | **MVP** | `fcst.nwp` | 2, 3 |
| 3 | Open-Meteo Forecast / Single Runs (dự báo live) | **MVP** | `fcst.nwp`, `fcst.nwp.runs` | 4 |
| 4 | NEA gió / nhiệt / ẩm | sau MVP | `obs.met` | 1, 3 |
| 5 | NEA 2h / 24h / 4-day forecast | sau MVP | `fcst.nea` | 2, 3 |
| — | Luồng ghép huấn luyện | **MVP** | (Delta) | 3 |
| — | Luồng chấm điểm liên tục | **MVP** | (Delta) | 3, 4 |

## Sơ đồ tổng thể

```mermaid
flowchart LR
  subgraph SRC[Nguồn]
    NEA[NEA rainfall API<br/>5 phút]
    NEAF[(Lưu trữ thô NEA<br/>data/raw/nea)]
    OMM[Open-Meteo<br/>meta.json]
    OMS[Open-Meteo<br/>Single Runs / Forecast]
    OMP[Open-Meteo<br/>Previous Runs]
    OMF[(Lưu trữ thô Open-Meteo)]
    NEAM[NEA gió/nhiệt/ẩm]:::later
    NEAP[NEA 2h/24h/4-day]:::later
  end
  subgraph PRD[Producers]
    P1[nea_rain_poller<br/>live]
    R1[nea_rain_replayer]
    P3[nwp_run_watcher<br/>+ nwp_live_fetcher]
    R2[nwp_hist_replayer]
    P4[nea_met_poller]:::later
    P5[nea_fcst_poller]:::later
  end
  subgraph K[Kafka]
    T1[obs.rain]
    T1b[ref.stations]
    T3[fcst.nwp]
    T3r[fcst.nwp.runs]
    T4[obs.met]:::later
    T5[fcst.nea]:::later
  end
  subgraph SS[Spark Structured Streaming]
    J1[obs_rain_job]
    J0[stations_job]
    J3[fcst_nwp_job]
    J4[obs_met_job]:::later
  end
  subgraph D[Delta]
    B1[bronze.obs_rain]
    S1[silver.obs_rain_5min]
    S1h[silver.obs_rain_hourly]
    G1[gold.obs_rain_daily]
    G1f[gold.obs_features]
    S0[silver.ref_stations]
    B3[bronze.fcst_nwp]
    S3[silver.fcst_nwp_hourly]
    S3r[silver.fcst_nwp_runs]
    G3[gold.fcst_nwp_daily]
    GM[gold.station_cell_map]
    GT[gold.training_set]
    GF[gold.forecast_out]
    GS[gold.scores]
  end
  NEA --> P1 & NEAF
  NEAF --> R1
  OMM --> P3
  OMS --> P3
  OMP --> OMF --> R2
  P1 & R1 --> T1 & T1b
  P3 --> T3 & T3r
  R2 --> T3
  NEAM --> P4 --> T4
  NEAP --> P5 --> T5
  T1 --> J1 --> B1 --> S1 --> S1h --> G1
  S1 --> G1f
  T1b --> J0 --> S0
  T3 --> J3 --> B3 --> S3 --> G3
  T3r --> J3 --> S3r
  T4 --> J4
  S0 --> GM
  G1 & G1f & G3 & GM --> GT
  GT --> TR[train batch<br/>MOS] --> M[(model registry)]
  M --> SV[serve: mỗi issue_time] --> GF --> MAP[bản đồ 7 ngày]
  G3 & G1f --> SV
  G1 -->|ngày kết thúc| SC[chấm điểm] --> GS --> DB[dashboard kỹ năng]
  GF & G3 --> SC
  classDef later stroke-dasharray: 5 5,color:#888
```

Nét đứt = sau MVP.

---

## 1. Luồng NEA Rainfall → `obs.rain` (MVP)

### 1.1 Mục đích

- **Nhiệm vụ 1** (cảm biến quá khứ): nguồn duy nhất của tổng mưa ngày theo trạm = **đáp án**
  (label) cho huấn luyện và chấm điểm.
- **Nhiệm vụ 3**: feature quan trắc trước `issue_time` (mưa cuộn 1h/3h/24h/3 ngày/7 ngày, tỷ lệ
  trạm đang mưa toàn đảo).
- **Nhiệm vụ 4**: feature live lúc phát hành; dashboard mưa hiện tại; QC/alert (sau MVP).
- Người dùng: training (label + feature), live serving (feature), chấm điểm (label), dashboard.

### 1.2 Cơ chế lấy dữ liệu

- **Poll** (data.gov.sg không có push).
- Endpoint: `GET https://api-open.data.gov.sg/v2/real-time/api/rainfall?date=<YYYY-MM-DD hôm nay SGT>`
  — **trang 1** (25 mốc mới nhất ≈ 2 giờ, ~79 KB), **mỗi 60 s**. Trong 30 phút đầu sau 00:00 SGT
  poll thêm trang 1 của ngày hôm qua.
  - Không dùng endpoint "mới nhất" (không `date`) vì nó chỉ trả **một** mốc. Đo được: lúc
    13:38:14Z, `date=` trang 1 có mốc 21:35 SGT với **4/89 trạm** trong khi endpoint mới nhất vẫn
    trả 21:30 (89 trạm); hiện tượng tương tự ở lần tải trước (mốc 13:55 SGT chỉ 4 trạm, sau đủ 89).
    → Trạm của cùng một mốc đến **lệch nhau vài phút**; poll cửa sổ 2 giờ chồng lấn mới bắt được
    phần đến muộn.
- **Phát hiện dữ liệu mới:** không cần cờ; mọi bản ghi trong trang được phát lại, dedup ở downstream
  (mục 1.6). Có thể bỏ qua trang nếu hash nội dung trùng lần poll trước (tối ưu, không bắt buộc).
- **Giới hạn tần suất:** không key vẫn gọi được; đo được ~6 request / cửa sổ 10 s (cứ ~7 request
  cách 1.2 s thì có một HTTP 429). 1 request/phút cho live là rất xa giới hạn. Có API key thì hạn
  mức cao hơn (chưa đo).
- **Xử lý mã lỗi:**
  - `200` + `code: 0`: bình thường.
  - `404` + `{"code":17,"name":"REAL_TIME_API_DATA_NOT_FOUND"}` (mẫu: `nea_rainfall_404_2018-04-15.json`):
    **ngày không có dữ liệu**, không phải lỗi — ghi lại vào log/tập "ngày trống", không retry.
  - `429`: chờ rồi thử lại, backoff lũy thừa có jitter (3, 6, 12, 24 s…, tối đa ~60 s), dùng
    `Retry-After` nếu có (response đã thấy không có header này).
  - `403`: data.gov.sg (Cloudflare) chặn User-Agent mặc định của Python `urllib` — đo được
    2026-10-25. Producer **phải** đặt `User-Agent` riêng (như `rainfall.ingest.check_nea_rainfall`).
  - `5xx`/timeout: retry như 429; quá N lần thì bỏ lượt, lượt poll sau (60 s) tự lấp lại vì cửa
    sổ chồng lấn 2 giờ.
- Phân trang: `paginationToken` (vd. `"b2Zmc2V0PTI1"` = base64 `offset=25`). Live chỉ cần trang 1.

### 1.3 Schema bản ghi chuẩn hóa (`obs.rain`, JSON, một bản ghi = một trạm × một mốc 5 phút)

| Trường | Kiểu | Đơn vị | Ý nghĩa |
|---|---|---|---|
| `schema_version` | int | | `1` |
| `source` | string | | `"nea_rainfall"` |
| `station_id` | string | | mã trạm NEA, vd. `S218` |
| `event_time` | string ISO-8601 (+08:00) | | `readings[].timestamp` của NEA |
| `interval_s` | int | s | `300` |
| `value_mm` | double | mm | tổng mưa 5 phút |
| `reading_type` | string | | `readingType` của response (`TB1 Rainfall 5 Minute Total F`) |
| `ingest_time` | string ISO-8601 (Z) | | lúc producer nhận response |
| `producer_mode` | string | | `live` \| `replay` |
| `fetch_id` | string | | định danh lần gọi API (truy vết về file thô) |

Tọa độ/tên trạm **không** nằm trong bản ghi này mà ở `ref.stations` (1.3b).

Ví dụ (từ `nea_rainfall_date_2026-10-25_page1.json`, trạm S218 mốc 21:30; `ingest_time` = thời
điểm lưu file):

```json
{"schema_version":1,"source":"nea_rainfall","station_id":"S218",
 "event_time":"2026-10-25T21:30:00+08:00","interval_s":300,"value_mm":0.2,
 "reading_type":"TB1 Rainfall 5 Minute Total F","ingest_time":"2026-10-25T13:38:14Z",
 "producer_mode":"live","fetch_id":"nea-20261025T133814Z-p1"}
```

Kích thước: 281 byte (JSON gọn).

### 1.3b `ref.stations` (danh mục trạm, MVP)

Mỗi response NEA có `data.stations` (chỉ gồm trạm có số liệu trong phạm vi trả về). Producer phát
một bản ghi/trạm/ngày SGT (chỉ khi khác bản trước, so hash):

| Trường | Kiểu | Ví dụ (S218, `nea_rainfall_latest_2026-10-25T2120.json`) |
|---|---|---|
| `station_id` | string | `S218` |
| `device_id` | string | `S218` |
| `name` | string | `Bukit Batok Street 34` |
| `lat`, `lon` | double (độ) | `1.36491`, `103.75065` |
| `seen_date_sgt` | date | `2026-10-25` |
| `ingest_time`, `producer_mode` | như trên | |

Topic **compacted**, key `station_id`, 1 partition. Spark dựng `silver.ref_stations` dạng SCD2
(`valid_from`, `valid_to`) vì tọa độ có thể đổi và trạm mở/đóng (113 mã trạm khác nhau trong
lịch sử, 89–90 trạm/ngày hiện nay — `data_sources.md`).

### 1.4 Kafka topic

- Tên: `obs.rain`. Key: **`station_id`**.
- Lý do: thứ tự theo trạm được giữ trong một partition → QC trực tuyến (kẹt giá trị, đột biến,
  trạm im lặng) và mưa cuộn theo trạm chỉ cần state cục bộ một partition; phân bố đều (~90 khóa).
- Partition: **3**. Lưu lượng live ~26 nghìn bản ghi/ngày ≈ 0.3 bản ghi/s (≈ 7 MB/ngày JSON) nếu
  producer lọc bản đã gửi (mục 8; không lọc thì ×~120 do poll chồng), một
  partition là đủ; 3 để replay song song và thử nghiệm scale. Retention: 7 ngày (lịch sử dài nằm
  ở lưu trữ thô + bronze, replay được).

### 1.5 Thời gian & dữ liệu trễ

- `event_time` = `readings[].timestamp` của NEA (đã có offset `+08:00`).
- **Độ trễ đo được** (poll endpoint mới nhất mỗi 30 s, 13:27Z → 13:47Z, `nea_rainfall_latency_poll_2026-10-25.txt`):
  4 mốc 21:25, 21:30, 21:35, 21:40 xuất hiện sau mốc **5.6–6.8 phút** (vd. 21:25 có mặt giữa
  21:30:34 và 21:31:05 SGT; 21:40 giữa 21:46:16 và 21:46:47), luôn đủ 89 trạm, không mốc nào bị bỏ. Một số trạm (4 trạm) có mặt sớm hơn, ~3 phút. Lần đo trước (13:59 SGT, mốc
  13:55) khớp ~4 phút.
- **Sửa số liệu sau:** trang dataset ghi dữ liệu "có thể bị sửa". Kiểm tra 2026-10-25: tải lại
  ngày 2026-10-24 (~14 giờ sau lần tải đầu) và 2026-10-12 (~13 ngày sau) → **0 giá trị thay đổi**
  (25 602 và 25 577 bản ghi). Tải lại 2026-10-25 sau ~7.5 giờ → không giá trị nào đổi, chỉ có
  84 trạm được **bổ sung** ở mốc 13:55 (mốc từng chỉ có 4 trạm). Tức là đã thấy "đến muộn", chưa
  thấy "bị sửa" (Câu hỏi mở #2).
- **Watermark đề xuất:** `withWatermark("event_time", "2 hours")` — phủ cửa sổ poll 2 giờ; chỉ
  dùng để giới hạn state dedup/QC, không dùng để loại bản ghi (mục 0.4).
- **Upsert:** `MERGE INTO silver.obs_rain_5min ON (station_id, event_time)`; update khi
  `value_mm` khác (ghi `revision_count`, `last_ingest_time`). Bảng ngày được tính lại cho các
  `(station_id, day_sgt)` bị chạm.
- **Chốt ngày (Q3):** job chốt chạy lúc **06:00 SGT ngày D+1**, `MERGE INTO gold.obs_rain_daily
  ON (station_id, day_sgt)` đặt `is_final = true`, `finalized_time`, và
  `is_label_valid = (n_readings ≥ 274)` cho **từng trạm** của ngày D (trạm không có bản ghi nào
  trong ngày cũng được ghi một dòng `n_readings = 0`, `is_label_valid = false` nếu trạm còn hoạt
  động theo `silver.ref_stations`). Bản ghi đến sau 06:00 vẫn MERGE: tính lại tổng, `n_readings`,
  `is_label_valid`, tăng `revision_count` và kích hoạt chấm lại.

### 1.6 Khử trùng lặp

- Khóa duy nhất: **`(station_id, event_time)`**.
- Vì sao trùng: mỗi lần poll (60 s) trả lại 25 mốc ≈ 2 giờ → mỗi bản ghi được phát ~120 lần ở
  live. Replay lại một ngày, retry sau timeout, hay chạy live và replay chồng thời gian cũng sinh
  trùng.
- Dedup: `dropDuplicatesWithinWatermark(["station_id","event_time"])` trong stream (state ~2 giờ ×
  90 trạm × 24 mốc ≈ 2 nghìn khóa — nhỏ) + MERGE idempotent ở silver. Bloom filter (chương 6) có
  thể thay cho lớp thứ nhất để minh họa; lớp MERGE vẫn giữ.
- Bản đến muộn bổ sung trạm cho một mốc đã thấy **không** bị coi là trùng vì khóa có `station_id`.

### 1.7 Bảng Delta

| Tầng | Bảng | Khóa | Partition | Nội dung / phép biến đổi |
|---|---|---|---|---|
| bronze | `bronze.obs_rain` | (không; append) | `event_date_sgt` (ngày SGT của `event_time`) | bản ghi chuẩn hóa mục 1.3. Khi có Kafka thêm `kafka_topic/partition/offset/timestamp`. Backfill hiện ghi **trực tiếp** (chưa qua Kafka) từng ngày một Parquet `part-0000.parquet`, nên chạy lại một ngày là ghi đè nguyên ngày (idempotent); `rainfall.ingest.backfill_nea_rainfall` |
| silver | `silver.obs_rain_5min` | `(station_id, event_time)` | `event_month` (yyyy-MM SGT) | dedup, MERGE; cột QC: `qc_negative`, `qc_spike` (> 50 mm/5'), `qc_stuck` (cùng giá trị > 0 lặp ≥ 12 mốc), `revision_count`, `first_ingest_time`, `last_ingest_time` |
| silver | `silver.obs_rain_hourly` | `(station_id, hour_start_sgt)` | `event_month` | tổng 12 mốc 5' (khoảng đầu giờ…cuối giờ); `n_readings` (≤ 12), `n_qc_fail` |
| gold | `gold.obs_rain_daily` | `(station_id, day_sgt)` | `month` | tổng 288 mốc của ngày SGT; `n_readings`, `completeness = n/288`, `max_5min_mm`, `wet_hours`, `is_final`, `finalized_time`, `is_label_valid`, `revision_count`. **Đáp án** (Q3): chỉ dùng khi `is_label_valid` (`n_readings ≥ 274`, tức ≥ 95%, theo trạm × ngày) |
| gold | `gold.obs_features` | `(station_id, cutoff_time)` | `month` | feature tại một mốc cắt (mục 6.3): mưa 1h/3h/24h/3d/7d, số ngày khô liên tiếp, tỷ lệ trạm có mưa trong 1h/24h toàn đảo |

Partition theo tháng (không theo ngày): ~26 nghìn dòng/ngày → partition ngày quá nhỏ.

Ước tính khối lượng: lịch sử 12/2016 → 10/2026 ≈ 3 600 ngày × 48–90 trạm × 288 ≈ **55–90 triệu**
dòng 5 phút (bronze JSON ~15–25 GB nếu giữ 281 B/bản ghi; Delta/Parquet nhỏ hơn nhiều).

### 1.8 Replay

- **Hai bước tách rời:**
  1. *Tải về* (idempotent, tiếp tục được), theo thứ tự ưu tiên (Q4):
     - **(i) "Download files"** của collection 1459: thử trước. Chỉ dùng nếu file có đủ mốc 5 phút
       theo trạm, có `station_id` khớp API, và phủ 12/2016 → nay; kiểm bằng cách so vài ngày với API
       (đếm mốc, đếm trạm, so từng giá trị). Lưu nguyên file vào `data/raw/nea/rainfall_files/`;
       bước phát lại có một bộ đọc riêng cho định dạng này nhưng ra **cùng** schema bản ghi.
       **Đã thử 2026-10-26: không đạt.** Nút gọi `GET api-open.data.gov.sg/v1/public/api/datasets/
       <datasetId>/initiate-download` rồi `poll-download` (trả URL S3 ký sẵn, hết hạn sau 1 giờ).
       Dataset Rainfall `d_6580738cdd7db79374ed3152159fbd69` trả `d_6580738c….json`: **9 664 byte,
       JSON OpenAPI 3.0.3** ("Real-time API weather services", đường dẫn `/rainfall`), sửa lần cuối
       2025-12-16 — chỉ là tài liệu API, không có số liệu theo trạm. Dataset Air Temperature cũng
       vậy (9 685 byte, đường dẫn `/air-temperature`). Các dataset còn lại (độ ẩm, hướng gió, tốc
       độ gió) chưa kiểm vì cùng collection; nếu muốn dùng nút này phải kiểm lại.
     - **(ii) API theo ngày** cho phần (i) không phủ hoặc không khớp: `GET ...?date=YYYY-MM-DD`
       theo trang, header `x-api-key` lấy từ biến môi trường `DATA_GOV_SG_API_KEY` (như
       `rainfall.ingest.check_nea_rainfall`), lưu nguyên response vào
       `data/raw/nea/rainfall/date=YYYY-MM-DD/page-NNNN.json` + `_complete`. 404 code 17 → ghi
       `_empty`. Tốc độ đo được không key: ~30 s/ngày → ~30 giờ cho ~3 600 ngày; có key thì
       nhanh hơn, hạn mức chưa đo (#4).
  2. *Phát lại*: `nea_rain_replayer` đọc lưu trữ thô theo thứ tự ngày tăng dần, gọi **cùng hàm
     chuẩn hóa** với live, phát vào `obs.rain` và `ref.stations` với `producer_mode="replay"`.
- **Tốc độ:** tham số `--speed` (hệ số so với thời gian thực, vd. ×1000 ≈ 1 ngày/86 s) hoặc
  `--max-rate` bản ghi/s (thử tải). Mặc định: tối đa mà broker nhận, giữ thứ tự ngày.
- **Không phân biệt live/replay:** event-time lấy từ dữ liệu; dedup/MERGE theo khóa tự nhiên;
  không dựa vào watermark để loại dữ liệu → replay chạy trước, song song hay sau live đều cho
  cùng kết quả. Thứ tự khuyến nghị lúc khởi tạo: replay hết lịch sử → bật live; replay bổ sung
  (lấp khoảng trống) chạy bất cứ lúc nào.

---

## 2. Luồng Open-Meteo Previous Runs → `fcst.nwp` (MVP, lịch sử)

### 2.1 Mục đích

- **Nhiệm vụ 2** (dự báo quá khứ): dự báo mưa theo giờ của 5 mô hình chính (ECMWF IFS, GFS,
  GEM, JMA, ECMWF AIFS) với hạn 1–7 ngày, từ ~01/2024 (AIFS từ 02/2025).
- **Nhiệm vụ 3**: feature đầu vào MOS cho tập huấn luyện/kiểm định; chấm điểm baseline "dự báo thô".
- Người dùng: training, chấm điểm lịch sử. Không dùng cho live serving.

### 2.2 Cơ chế lấy dữ liệu

- **Poll theo lô (batch backfill), không live.** Endpoint:
  `GET https://previous-runs-api.open-meteo.com/v1/forecast?latitude=<ô>&longitude=<ô>&hourly=precipitation,precipitation_previous_day1,...,precipitation_previous_day7&models=<model>&timezone=GMT&start_date=..&end_date=..`
- Gọi theo **ô lưới** (không theo trạm): 89 trạm chỉ rơi vào 3–7 ô/mô hình (mục 6.1), tổng 24
  cặp (mô hình, ô). **Tọa độ gọi = tọa độ một trạm đại diện của ô** (trạm có mã nhỏ nhất ánh xạ
  vào ô), không phải tâm ô: đo 2026-10-26 cho thấy tâm ô biển (1.25, 103.75) của ECMWF IFS/AIFS
  được Open-Meteo trả về ô khác (1.5, 103.75) do chọn ô đất liền gần nhất. Script kiểm tọa độ
  API trả về đúng ô mong đợi (22/24 ô gọi được bằng tâm ô, 24/24 bằng tọa độ trạm).
- **Biến backfill** (`rainfall.ingest.backfill_openmeteo_previous_runs`): `precipitation` (mm),
  `wind_speed_10m` (m/s, `wind_speed_unit=ms`), `wind_direction_10m` (°), mỗi biến với `previous_day0..7`
  (24 biến/request). **`wind_u_10m`, `wind_v_10m` được tính** từ tốc độ + hướng cùng (ô, giờ, N):
  `u = −s·sin θ`, `v = −s·cos θ`, vì API không có `wind_u_component_10m_previous_dayN` (trả 400).
  Kiểm với IFS (`wind_u/v_component_10m` gốc, N = 0): lệch tối đa 0.025 m/s (trung bình 0.004,
  do làm tròn tốc độ 0.1 m/s và hướng nguyên độ). GEM không có thành phần gốc (toàn `null`).
- **`cuối_khối` cho quy tắc B** dùng độ phân giải thời gian thiên về lớn (an toàn): IFS 3 h (6 h
  từ N ≥ 6), GFS 1 h (3 h từ N ≥ 5, vì GFS chuyển sang bước 3 h sau hạn 120 h), GEM 1 h, JMA và
  AIFS 6 h. Với gió (biến tức thời, chưa kiểm quy tắc A) dùng cùng cutoff: cutoff lớn hơn hay
  bằng `V − 24N` nên init_time chỉ có thể mới hơn thật → `issue_time` chỉ muộn hơn.
- Chia khoảng theo tháng: tổng 764 request (IFS 4 ô × 34 tháng, GFS 7 × 34, GEM 6 × 34, JMA 3 × 34,
  AIFS 4 × 21 vì dữ liệu từ 2025-02), mỗi request ~3–8 giây, chưa gặp 429 trong lần chạy thử.
- **`previous_dayN` gán lần chạy thế nào — đã kiểm chứng cho cả 5 mô hình** (2026-10-25: so khớp
  từng giờ có mưa > 0 của Previous Runs với từng lần chạy lấy từ Single Runs API, 12 ngày
  2026-10-10 → 2026-10-21, N = 0..7; `python -m rainfall.ingest.check_openmeteo_previous_runs --model <m>
  --start 2026-10-10 --end 2026-10-21`):

  **Quy tắc A — chỉ để giải thích dữ liệu, không dùng để tính `issue_time`** (xem "Hai quy tắc" bên dưới):

  > Giá trị `previous_dayN` tại giờ hiệu lực `V` lấy từ **lần chạy mới nhất** thỏa cả hai:
  > 1. `init_time ≤ cuối_khối(V) − 24·N giờ` (`cuối_khối` = V làm tròn lên bội số độ phân giải
  >    thời gian của mô hình: 1 h GFS/GEM, 3 h IFS, 6 h JMA/AIFS);
  > 2. lần chạy có hạn dự báo **≥ 24·(N+1) giờ**, tức phủ trọn "ngày N". Điều này loại các lần
  >    chạy ngắn: IFS 06/18Z (hạn 144 h) không dùng cho N ≥ 6, JMA 06/18Z (hạn 132 h) không dùng
  >    cho N ≥ 5.
  >
  > Do đó `lead_h ∈ [24N, 24N + chu kỳ)` tính tới cuối khối, **không** đúng bằng 24N.

  | Mô hình | Số (giờ, N=1..7) khớp quy tắc | Vi phạm | Vi phạm nếu dời mốc cắt −6 h / +6 h |
  |---|---|---|---|
  | `gfs_seamless` | 319 | 0 | 89% / 90% |
  | `ecmwf_ifs025` | 1 012 | 0 (36 nếu bỏ điều kiện 2) | 70% / 68% |
  | `gem_global` | 265 | 0 | 37% / 63% |
  | `jma_seamless` | 1 693 | 0 (72 nếu bỏ điều kiện 2) | 55% / 55% |
  | `ecmwf_aifs025_single` | 1 701 | 0 | 48% / 53% |

  Cột cuối là phép thử phản chứng: quy tắc lệch một chu kỳ bị bắt ra ngay, nên 0 vi phạm có ý
  nghĩa. AIFS không có trường hợp khớp *duy nhất* nào ở N ≥ 1 vì giá trị nhỏ và thô (tổng 6 h
  chia đều, làm tròn 0.1) khiến nhiều lần chạy trùng giá trị; kết luận cho AIFS dựa vào phép thử
  phản chứng. Phép so làm tròn giá trị Single Runs về 1 chữ số thập phân vì Previous Runs chỉ trả
  1 chữ số: ngoại lệ GFS `previous_day5` ghi trước đây (khớp lead 106) **chính là do làm tròn**.
  GFS sau hạn 120 h sang bước 3 h, Single Runs trả 0.13 trong khi Previous Runs trả 0.1; sau khi
  làm tròn thì khớp đúng quy tắc.

  **Hai quy tắc gán `init_time` (sửa 2026-10-26).** Điều kiện 2 của quy tắc A dựa vào hạn *hiện
  nay* của chu kỳ 06/18Z, mà chỉ kiểm được ở 10/2026 (Single Runs có từ ~05/2026). Nếu trong
  2024–2025 hạn này **dài hơn** hiện nay thì nguồn thật của giá trị là một lần chạy *mới hơn* lần
  chạy A chọn; gán A khi đó cho `issue_time = init_time + L` **sớm hơn thực tế → leakage**. Vì vậy:

  - **Quy tắc A** (có điều kiện 2): chỉ dùng để giải thích dữ liệu và làm phép kiểm ở trên.
  - **Quy tắc B** (không dùng thông tin hạn nào): `init_time` = chu kỳ mới nhất trên **lưới đều
    6 giờ (00/06/12/18Z, Q5)** có `init_time ≤ cuối_khối(V) − 24·N`, kể cả khi lần chạy đó không
    tồn tại hay không có giá trị ở V
    (điều kiện "có giá trị ở V" cũng là hạn ngầm nên bị bỏ). **Mọi `init_time` và `issue_time`
    của dữ liệu lịch sử tính theo B.** Quy tắc thật nằm trong tập các chu kỳ mà B xét, nên
    `init_time` thật ≤ B và `issue_time` theo B không bao giờ sớm hơn thực tế: sai số chỉ có thể
    làm giá trị bị coi là dùng được *muộn hơn*, tức mất thông tin chứ không rò rỉ (với điều kiện
    lưới chu kỳ lịch sử không dày hơn 6 giờ — rủi ro còn lại ở Câu hỏi mở #5).

  Số giờ mà A và B cho `init_time` khác nhau (cùng dữ liệu 10–21/10/2026; 12 ngày × 24 giờ × 8
  giá trị N = 2 304 giờ mỗi mô hình, tính cả giờ giá trị 0; "vượt mốc" = số giờ trong đó tồn tại
  mốc phát hành 00Z với `A + L ≤ I < B + L`, L = 12 h, tức chọn A hay B làm đổi việc giá trị có
  được dùng tại mốc phát hành đó; script: các dòng `init_diff`):

  | Mô hình | Chu kỳ → hạn đo được (h)¹ | N bị ảnh hưởng | Giờ khác (/2 304) | Vượt mốc phát hành | Lệch tối đa B − A |
  |---|---|---|---|---|---|
  | `gfs_seamless` | 00/06/12/18Z → 239 | không | 0 | 0 | — |
  | `ecmwf_ifs025` | 00/12Z → 239; 06/18Z → **144** | 6, 7 | 288 (12.5%): 144 mỗi N | 144 (6.3%): 72 mỗi N | 6 h |
  | `gem_global` | 00/12Z → 239² | không | 0 | 0 | — |
  | `jma_seamless` | 00/12Z → 239; 06/18Z → **132** | 5, 6, 7 | 432 (18.8%): 144 mỗi N | 216 (9.4%): 72 mỗi N | 6 h |
  | `ecmwf_aifs025_single` | 00/06/12/18Z → 239 | không | 0 | 0 | — |

  ¹ 239 h là giới hạn do tham số `forecast_days=10` của lần kiểm, hạn thật dài hơn; chỉ cần ≥ 192 h
  (N = 7). ² Lần chạy GEM 2026-10-20T00Z tồn tại nhưng toàn `null` (khoảng trống dữ liệu); được loại
  khỏi lưới chu kỳ khi đếm, nếu giữ lại thì thêm 12 giờ khác ở N = 0, 1 (không liên quan hạn).

  Bảng trên đo B trên lưới chu kỳ **đo được hôm nay**; với lưới 6 giờ (Q5) chỉ GEM đổi (lưới đo
  được của GEM là 00/12Z), các mô hình khác đã có đủ 4 chu kỳ/ngày nên giữ nguyên. Hiểu bảng:
  chọn B thay A chỉ đổi kết quả với IFS ở N = 6, 7 và JMA ở N = 5, 6, 7 (hạn 6–8 ngày),
  lệch tối đa 6 giờ, và khác nhau đúng ở nửa số giờ trong ngày (nửa kia cả hai cùng chọn 00Z/12Z).
  Chi phí của việc chọn B là mất thông tin ở các giờ "vượt mốc": 6.3% số giờ của IFS và 9.4% của
  JMA tính trên cả 8 giá trị N, tập trung ở hạn xa (N ≥ 5); không có chi phí với GFS, GEM, AIFS.
  Đây là mức phải trả để loại khả năng leakage; nếu sau này kiểm được hạn lịch sử (Câu hỏi mở #5)
  thì có thể quay lại A cho riêng khoảng thời gian đó.

  **Chi phí của lưới 6 giờ với GEM (Q5).** Lưới đo được của GEM là 00/12Z; dùng lưới 6 giờ thì `init_time`
  gán cho giá trị có thể mới hơn tới 6 h (một chu kỳ 06/18Z không tồn tại). Đo bằng
  `--compare-grid-h 6` (cùng dữ liệu, L = 12 h, mốc phát hành 00Z; 288 giờ mỗi N); "vượt mốc" =
  số giờ mà giá trị dùng được tại mốc phát hành theo lưới 00/12Z nhưng không theo lưới 6 giờ:

  | N | 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7 | Tổng/2 304 |
  |---|---|---|---|---|---|---|---|---|---|
  | Giờ có `init_time` khác | 150³ | 150³ | 144 | 144 | 144 | 144 | 144 | 144 | 1 164 (50.5%) |
  | Vượt mốc phát hành | 84³ | 84³ | 72 | 72 | 72 | 72 | 72 | 72 | 600 (26.0%) |
  | Lệch tối đa (h) | 18³ | 18³ | 6 | 6 | 6 | 6 | 6 | 6 | |

  ³ N = 0, 1 bị cộng thêm 6 giờ khác / 12 giờ vượt mốc / lệch 18 h do lần chạy rỗng 2026-10-20T00Z
  (khoảng trống dữ liệu, bị loại khỏi lưới đo được nhưng có trong lưới 6 giờ). Không kể phần này, mỗi
  N đều có 144/288 (50%) giờ khác và 72/288 (25%) giờ vượt mốc. Cùng phép đo cho kết quả 0 với
  IFS, JMA, AIFS; GFS khác 5 giờ ở N = 0 do lần chạy 2026-10-21T18Z không tải được (cũng là khoảng
  trống). Nghĩa là chọn lưới 6 giờ làm GEM mất thông tin ở **mọi hạn**, khoảng một phần tư số giờ
  (đối với hạn 1–7 ngày, thông tin của chu kỳ 12Z hôm trước coi như tới muộn thêm 6 giờ tại mốc
  phát hành 00Z). GEM chỉ là một trong năm mô hình; nếu MOS cho thấy GEM quan trọng thì nên kiểm
  lưới chu kỳ lịch sử của GEM để quay lại lưới 00/12Z cho mô hình này.

  Ví dụ (GFS, ô 1.3472, 103.8281; `openmeteo_previous_runs_gfs_2026-10-21_gmt.json` và
  `openmeteo_single_run_gfs_2026-10-20T12Z.json`):

  | `V` (UTC) | `previous_day1` | Run 12Z 20/10 tại V | Lần chạy khớp duy nhất | `lead_h` |
  |---|---|---|---|---|
  | 2026-10-21T09:00 | 0.4 | 0.5 | 06Z 20/10 | 27 |
  | 2026-10-21T10:00 | 1.4 | 1.3 | 06Z 20/10 | 28 |
  | 2026-10-21T11:00 | 0.8 | 1.9 | 06Z 20/10 | 29 |
  | 2026-10-21T12:00 | 0.5 | 0.5 | 12Z 20/10 | 24 |

  Với mô hình tích lũy 3 h/6 h (IFS `temporal_resolution_seconds=10800`, JMA/AIFS `21600`)
  Open-Meteo chia đều tổng khối cho từng giờ (vd. `0.50, 0.50, 0.50`).
- **Suy `init_time` khi chuẩn hóa** (producer `nwp_hist_replayer`): theo **quy tắc B** — với mỗi
  (mô hình, V, N), chọn chu kỳ mới nhất `≤ cuối_khối(V) − 24N` và `< V` trên **lưới đều 6 giờ
  (00/06/12/18Z) cho mọi mô hình** (Q5). Không dùng hạn của lần chạy, không dùng việc lần chạy có
  tồn tại hay "có giá trị ở V". `issue_time = init_time + L`. (Lưới đo được hiện nay: GFS, IFS, JMA,
  AIFS 00/06/12/18Z; GEM 00/12Z.)
- **Hệ quả:** tổng ngày của `previous_dayN` là **trộn nhiều lần chạy** (vd. ngày SGT D, N=1 dùng
  các lần chạy từ ~12Z D−2 đến 12Z D−1 UTC); lần chạy mới nhất (12Z D−1 = 20:00 SGT D−1) chỉ có sau
  ~6–10 giờ, tức là **sau khi ngày D đã bắt đầu**. Không thể coi "tổng ngày `previous_day1`" là
  dự báo hạn 1 ngày → phải dựng lại `init_time` cho từng giờ và chọn theo `issue_time` (mục 6).
- **Single Runs API** (`single-runs-api.open-meteo.com`, tham số `run=`) cho đúng một lần chạy
  nhưng chỉ có từ khoảng **05/2026** (thử: 04/2026 trả "model run is not available"; JMA từ 06/2026;
  GEM 06/2026 trả toàn `null`) → không đủ cho huấn luyện, dùng cho live (luồng 3) và kiểm chứng.
- **Giới hạn tần suất:** không cần key (gọi được, HTTP 200). Điều khoản Open-Meteo (bản miễn phí,
  phi thương mại): < 10 000 call/ngày, 5 000/giờ, 600/phút, 300 000/tháng; tính theo IP. Cách
  tính request nhiều biến/nhiều ngày/nhiều vị trí **chưa rõ** (Câu hỏi mở #6). Backfill 800
  request, nghỉ 1 s → vài chục phút.
- **Xử lý mã lỗi:** `429` → chờ 60 s (giới hạn theo phút) rồi thử lại, lũy thừa nếu lặp;
  `400` với `reason` → lỗi tham số/không có dữ liệu, ghi log, không retry; giá trị `null` trong
  response = không có dữ liệu cho giờ/hạn đó (không phát bản ghi).

### 2.3 Schema bản ghi chuẩn hóa (`fcst.nwp`, chung cho luồng 2 và 3)

Một bản ghi = một mô hình × một ô × một biến × một lần chạy × một giờ hiệu lực.

| Trường | Kiểu | Đơn vị | Ý nghĩa |
|---|---|---|---|
| `schema_version` | int | | `1` |
| `source` | string | | `open_meteo_previous_runs` \| `open_meteo_single_runs` \| `open_meteo_forecast` |
| `model` | string | | tên mô hình Open-Meteo, vd. `gfs_seamless` |
| `cell_lat`, `cell_lon` | double | độ | tọa độ ô lưới Open-Meteo trả về |
| `cell_id` | string | | `model\|lat(4 số)\|lon(4 số)` |
| `variable` | string | | `precipitation`, `wind_speed_10m`, `wind_direction_10m` (lấy từ API), `wind_u_10m`, `wind_v_10m` (tính, mục 2.2) |
| `unit` | string | | `mm` |
| `event_time` | string ISO-8601 (Z) | | giờ hiệu lực (cuối giờ tích lũy) |
| `interval_s` | int | s | `3600` |
| `value` | double | mm | tổng mưa giờ |
| `init_time` | string ISO-8601 (Z) | | giờ khởi tạo lần chạy |
| `init_time_method` | string | | `inferred_previous_day` (luồng 2: cận trên theo quy tắc B, mục 2.2) \| `single_run` \| `meta_json` (luồng 3) |
| `previous_day` | int, null | ngày | N của `previous_dayN` (0 = biến không hậu tố); null ở luồng 3 |
| `lead_h` | int | giờ | `event_time − init_time` |
| `issue_time` | string ISO-8601 (Z) | | luồng 2: `init_time + L` với `L = 12 h` (giả định thận trọng, mục 6.2); luồng 3: như luồng 2 (để train/serve nhất quán), giờ có thật từ `meta.json` lưu ở `fcst.nwp.runs` |
| `issue_time_method` | string | | `init_plus_assumed_lag_12h` |
| `ingest_time` | string ISO-8601 (Z) | | |
| `producer_mode` | string | | `live` \| `replay` |
| `fetch_id` | string | | |

Ví dụ (từ `openmeteo_previous_runs_gfs_2026-10-21_gmt.json`, giờ 12:00Z, `previous_day1 = 0.5`;
`init_time` suy theo quy tắc 2.2 và trùng giá trị Single Run 12Z):

```json
{"schema_version":1,"source":"open_meteo_previous_runs","model":"gfs_seamless",
 "cell_lat":1.3472214,"cell_lon":103.828125,"cell_id":"gfs_seamless|1.3472|103.8281",
 "variable":"precipitation","unit":"mm","event_time":"2026-10-21T12:00:00Z","interval_s":3600,
 "value":0.5,"init_time":"2026-10-20T12:00:00Z","init_time_method":"inferred_previous_day",
 "previous_day":1,"lead_h":24,"issue_time":"2026-10-21T00:00:00Z",
 "issue_time_method":"init_plus_assumed_lag_12h","ingest_time":"2026-10-25T13:38:21Z",
 "producer_mode":"replay","fetch_id":"omprev-gfs_seamless-20261025T133821Z"}
```

Kích thước: 571 byte. Có thể bỏ `cell_lat/lon`, `unit`, `issue_time_method` (suy ra được) nếu cần
gọn; giữ để bản ghi tự mô tả.

### 2.4 Kafka topic

- Tên: `fcst.nwp` (chung với luồng 3). Key: **`cell_id`** (= `model|lat|lon`).
- Lý do: mọi bản ghi của một chuỗi (mô hình, ô) nằm cùng partition → thứ tự theo `init_time` được
  giữ, tổng ngày theo ô tính được bằng state cục bộ; 24 khóa đủ phân bố.
- Partition: **3**.

### 2.5 Thời gian & dữ liệu trễ

- `event_time` = `hourly.time` (gọi với `timezone=GMT`). `init_time` suy theo quy tắc 2.2.
- Không có "trễ" theo nghĩa streaming (dữ liệu đã cũ). Watermark `"1 day"` chỉ để giới hạn
  state dedup khi replay.
- Upsert: `MERGE INTO silver.fcst_nwp_hourly ON (model, cell_id, variable, init_time, event_time)`.
  Previous Runs có thể được Open-Meteo bổ sung/"reconstruct" về sau (tài liệu nói có thể dựng lại
  dữ liệu cũ theo yêu cầu) → MERGE cập nhật nếu giá trị đổi.

### 2.6 Khử trùng lặp

- Khóa duy nhất: **`(model, cell_id, variable, init_time, event_time)`**.
- Trùng phát sinh khi: chạy lại backfill một tháng; các khoảng `start_date/end_date` chồng nhau;
  và **giữa nguồn**: cùng (lần chạy, giờ) có thể đến từ Previous Runs, Single Runs và Forecast
  (đã thấy: `previous_day1` 12:00Z = 0.5 = Single Run 12Z). Ưu tiên khi giá trị khác nhau:
  `single_run` > `meta_json` > `inferred_previous_day` (cột `source` giữ nguồn thắng).

### 2.7 Bảng Delta (chung luồng 2–3)

| Tầng | Bảng | Khóa | Partition | Nội dung / phép biến đổi |
|---|---|---|---|---|
| bronze | `bronze.fcst_nwp` | append | `model`, `event_month` | bản ghi chuẩn hóa mục 2.3 (backfill ghi trực tiếp, chưa qua Kafka; mỗi file = một ô × một tháng, `data/bronze/fcst_nwp/model=<m>/event_month=<YYYY-MM>/cell=<lat>_<lon>.parquet`) |
| silver | `silver.fcst_nwp_hourly` | `(model, cell_id, variable, init_time, event_time)` | `init_month` | dedup + ưu tiên nguồn; `lead_h`, `issue_time`, `source`, `revision_count`, `prev_runs_visible` (mục 6.2) |
| silver | `silver.fcst_nwp_runs` | `(model, init_time)` | — | từ `fcst.nwp.runs` (luồng 3): `availability_time` thật, `n_cells`, `n_hours` |
| gold | `gold.fcst_nwp_daily` | `(model, cell_id, issue_time, target_day_sgt, selection)` | `issue_month` | `selection ∈ {parity, latest}` (Q2); tổng ngày SGT theo quy tắc chọn ở mục 6.2: với mỗi giờ của ngày mục tiêu lấy bản ghi `init_time` mới nhất có `issue_time ≤ issue cutoff`; cột `lead_d`, `rain_mm`, `n_hours` (phải = 24), `min_init_time`, `max_init_time`, `n_inits` |
| gold | `gold.station_cell_map` | `(station_id, model)` | — | ô lưới cho từng trạm (mục 6.1) |

Ước tính khối lượng lịch sử: 24 cặp × 24 giờ × 8 giá trị (`N=0..7`) ≈ 4 600 bản ghi/ngày ×
~1 000 ngày ≈ **4.6 triệu** bản ghi (~2.6 GB JSON bronze); gold ngày nhỏ (24 × 7 hạn × 1 000).

### 2.8 Replay

- Bước 1: `nwp_hist_fetch` tải Previous Runs theo (mô hình, ô, tháng) về
  `data/raw/openmeteo/previous_runs/model=../cell=../month=YYYY-MM.json` (idempotent).
- Bước 2: `nwp_hist_replayer` đọc theo tháng tăng dần, chuẩn hóa (suy `init_time`), phát vào
  `fcst.nwp` với `producer_mode="replay"`. Cùng hàm chuẩn hóa schema với luồng 3 (khác bước suy
  `init_time`, ghi rõ bằng `init_time_method`).
- Tốc độ: không ràng buộc thời gian thực (dự báo không phải chuỗi đo liên tục) — phát tối đa.

---

## 3. Luồng Open-Meteo dự báo live → `fcst.nwp`, `fcst.nwp.runs` (MVP)

### 3.1 Mục đích

- **Nhiệm vụ 4**: dự báo 7 ngày tới của 5 mô hình → áp mô hình MOS → bản đồ.
- Tích lũy kho **từng lần chạy đầy đủ** từ nay về sau → tương lai huấn luyện lại bằng lần chạy
  thật thay vì `previous_dayN` trộn lần chạy.
- Người dùng: live serving, chấm điểm liên tục, (sau này) training.

### 3.2 Cơ chế lấy dữ liệu

- **Phát hiện lần chạy mới — đã xác nhận có endpoint metadata:**
  `GET https://api.open-meteo.com/data/<meta_name>/static/meta.json` trả
  `last_run_initialisation_time`, `last_run_availability_time`, `last_run_modification_time`,
  `update_interval_seconds`, `temporal_resolution_seconds` (Unix giây). Tên `meta_name` khác tên
  `models=`:

  | `models=` | `meta_name` | Lần chạy mới nhất (13:38Z 25/10) | Có lúc | Trễ | Chu kỳ | Độ phân giải thời gian |
  |---|---|---|---|---|---|---|
  | `ecmwf_ifs025` | `ecmwf_ifs025` | 06Z | 13:24Z | 7.4 h | 6 h | 3 h |
  | `gfs_seamless` | `ncep_gfs013` (giả định — xem #7) | 06Z | 11:26Z | 5.5 h | 6 h | 1 h |
  | `gem_global` | `cmc_gem_gdps_15km` | 00Z | 05:57Z | 6.0 h | 12 h | 1 h |
  | `jma_seamless` | `jma_gsm` | 00Z | 09:34Z | 9.6 h | 6 h | 6 h |
  | `ecmwf_aifs025_single` | `ecmwf_aifs025_single` | 06Z | 13:37Z | 7.6 h | 6 h | 6 h |

  (Mỗi mô hình mới đo một lần; `cmc_gem_gdps` cũ đã ngừng ở 05/2026, đừng dùng.) Mẫu:
  `openmeteo_model_meta_2026-10-25T1338Z.json`.
- `nwp_run_watcher`: poll 5 file `meta.json` **mỗi 10 phút**; khi
  `last_run_initialisation_time` (hoặc `last_run_modification_time`) đổi → phát sự kiện lên
  `fcst.nwp.runs` và kích hoạt `nwp_live_fetcher`.
- `nwp_live_fetcher`: lấy **đúng lần chạy đó** bằng Single Runs API
  (`run=<init_time>`, `forecast_days=9`, nhiều vị trí trong một request = các ô của mô hình,
  `timezone=GMT`) → `init_time_method="single_run"`. Dự phòng: Forecast API
  (`api.open-meteo.com/v1/forecast`), gắn `init_time` từ `meta.json` (`meta_json`), có rủi ro
  lệch lần chạy nếu Open-Meteo cập nhật giữa chừng (Câu hỏi mở #8). Mẫu Forecast:
  `openmeteo_forecast_5models_2026-10-25.json`.
- Số request ước tính: meta 5 × 144/ngày = 720; dữ liệu ~18 lần chạy/ngày (IFS/GFS/JMA/AIFS 4,
  GEM 2) × 1 request (đa vị trí) → **~740 request/ngày** (nếu Open-Meteo tính mỗi vị trí là một
  call: ~720 + 18 × 5 ≈ 810). Dưới hạn mức 10 000/ngày.
- Mã lỗi: như 2.2. `400 "The requested model run is not available"` ngay sau khi phát hiện
  → lần chạy chưa vào Single Runs; thử lại sau 10 phút, quá 1 giờ thì dùng Forecast API.

### 3.3 Schema

- `fcst.nwp`: như 2.3, `previous_day = null`, `producer_mode = "live"`. Ví dụ từ Forecast API
  (`openmeteo_forecast_5models_2026-10-25.json`, gọi 13:27:04Z, ô IFS 1.5, 103.75; `meta.json`
  lúc đó: lần chạy IFS 06Z, có lúc 13:24:57Z):

  ```json
  {"schema_version":1,"source":"open_meteo_forecast","model":"ecmwf_ifs025",
   "cell_lat":1.5,"cell_lon":103.75,"cell_id":"ecmwf_ifs025|1.5000|103.7500",
   "variable":"precipitation","unit":"mm","event_time":"2026-10-26T04:00:00Z","interval_s":3600,
   "value":0.4,"init_time":"2026-10-25T06:00:00Z","init_time_method":"meta_json",
   "previous_day":null,"lead_h":22,"issue_time":"2026-10-25T18:00:00Z",
   "issue_time_method":"init_plus_assumed_lag_12h","ingest_time":"2026-10-25T13:27:04Z",
   "producer_mode":"live","fetch_id":"omfc-20261025T132704Z"}
  ```

  (Mẫu gọi với `timezone=Asia/Singapore` nên giờ trong file là `2026-10-26T12:00` SGT = 04:00Z.)
- `fcst.nwp.runs` (một bản ghi / lần chạy mới phát hiện):

  | Trường | Kiểu | Ví dụ (IFS, từ mẫu meta) |
  |---|---|---|
  | `model` | string | `ecmwf_ifs025` |
  | `meta_name` | string | `ecmwf_ifs025` |
  | `init_time` | ISO (Z) | `2026-10-25T06:00:00Z` |
  | `availability_time` | ISO (Z) | `2026-10-25T13:24:57Z` |
  | `modification_time` | ISO (Z) | `2026-10-25T13:23:53Z` |
  | `data_end_time` | ISO (Z) | `2026-10-31T09:00:00Z` |
  | `update_interval_s`, `temporal_resolution_s` | int | `21600`, `10800` |
  | `detected_time` (= `ingest_time`) | ISO (Z) | lúc watcher thấy đổi |

  Key `model`, compacted, 1 partition. Dùng để đo trễ phát hành thật theo thời gian và hiệu chỉnh `L` (mục 6.2).

### 3.4 Topic, thời gian, dedup, bảng

- Topic `fcst.nwp`, key `cell_id`, 3 partition (như 2.4). Lưu lượng: Σ(ô × 216 giờ × lần
  chạy/ngày) ≈ (4·4 + 7·4 + 6·2 + 3·4 + 4·4) × 216 ≈ **18 nghìn bản ghi/ngày** (~10 MB JSON).
- `event_time` = giờ hiệu lực; watermark `"1 day"` (lần chạy đến một cục, không trễ lẻ tẻ).
- Khóa dedup như 2.6. Trùng do: watcher thấy `modification_time` đổi mà `init_time` không đổi →
  tải lại cả lần chạy; retry; Forecast + Single Runs cùng lần chạy.
- Bảng: dùng chung 2.7. `silver.fcst_nwp_runs` từ `fcst.nwp.runs`.

### 3.5 Replay

- Luồng live tự lưu response thô vào `data/raw/openmeteo/live/model=../init=..json`; replay đọc
  lại và phát vào `fcst.nwp` như luồng 2 (cùng hàm chuẩn hóa). Single Runs từ ~05/2026 cũng
  backfill được qua đường này (thêm một tập lần chạy thật để kiểm tra sai khác train/serve).

---

### 3.6 Cài đặt producer live (2026-10-27)

`rainfall.ingest.collect_openmeteo_live` là producer đầu tiên của `fcst.nwp`/`fcst.nwp.runs`. Mỗi lượt: đọc `meta.json` của 5 mô hình
(`ecmwf_ifs025`, `ecmwf_aifs025_single`, `ncep_gfs013` cho `gfs_seamless`, `cmc_gem_gdps_15km` cho `gem_global`, `jma_gsm` cho
`jma_seamless` — hai tên cuối là suy đoán theo lưới ô, câu hỏi mở #7) → với các chu kỳ từ lần chạy mới nhất lùi về 48 giờ
(bước = `update_interval_seconds`) chưa có file thì tải đúng lần chạy đó bằng Single Runs (`run=<init_time>`, mưa + tốc độ/hướng
gió 10 m, 9 ngày, 1 request đa vị trí/mô hình cho các ô của mô hình) → ghi:
- `data/bronze/fcst_nwp_live/model=<m>/init_date=YYYY-MM-DD/init=YYYYMMDDTHH.parquet`: cùng schema bronze backfill (mục 2.3), `init_time_method = single_run`,
  `previous_day = NULL`, `producer_mode = live`, `issue_time = init_time + 12 h` (giả định như lịch sử), gió u/v tính từ tốc độ + hướng;
- `data/bronze/fcst_nwp_runs/model=<m>/init=YYYYMMDDTHH.parquet`: bảng lần chạy (`fcst.nwp.runs`), kèm `availability_time` thật từ meta.json cho lần chạy mới nhất lúc phát hiện.

**Chống trùng:** (mô hình, init_time) đã có đủ hai file thì bỏ qua; ghi bằng file tạm rồi đổi tên; khóa `data/live/collector.lock` chặn hai lượt chạy
chồng nhau. Chạy lại ngay không tải gì thêm; xóa một file thì lượt sau bù đúng lần chạy đó (đã thử). Lần chạy chưa có trong Single Runs
(HTTP 400) hoặc toàn `null` được thử lại ở lượt sau, trong cửa sổ 48 giờ.

**Đích ghi:** logic tách khỏi `ParquetSink` (nhận danh sách message `{key = cell_id, value = bản ghi}` mỗi lần chạy, hai hàm `has_run`/`write_run`).
Chuyển sang Kafka = viết `KafkaSink` với hai hàm đó (`has_run` bằng committed offset hoặc bảng lần chạy, `write_run` = produce các message), không đổi phần còn lại.

**Kết quả thử 2026-10-27:** 41 lần chạy (48 giờ, 5 mô hình), 66 068 dòng, 24 ô, khóa `(model, cell_id, variable, init_time, event_time)` duy nhất. Độ trễ
`availability_time − init_time` của lần chạy mới nhất mỗi mô hình (2026-10-26): GFS 6.03 h, GEM 6.15 h, AIFS 7.58 h, IFS 7.68 h, JMA 9.53 h — đều dưới L = 12 h
(câu hỏi mở #9; mới một mẫu mỗi mô hình, bảng `fcst_nwp_runs` sẽ tích lũy thêm). Lần chạy 06/18Z của IFS và JMA ngắn (lead tối đa 146 h và 137 h), 00/12Z đủ 215 h (9 ngày).

**Lịch chạy:** Windows Task Scheduler, tác vụ `RainfallForecast-OpenMeteoLive` (người dùng hiện tại, chỉ khi đã đăng nhập, không cần quyền quản trị): mỗi giờ,
`.venv\Scripts\pythonw.exe scripts\collect_openmeteo_live.py`, thư mục làm việc là gốc repo, giới hạn 20 phút, không chạy chồng, `StartWhenAvailable`
(máy tắt hoặc ngủ thì chạy bù khi bật lại; cửa sổ bù 48 giờ). Máy phải bật thì mới thu được dữ liệu; lần chạy lỡ quá 48 giờ không bù được từ Single Runs trừ khi tăng `--catchup-hours`.

Kiểm tra (PowerShell, tại gốc repo):

```powershell
Get-ScheduledTask -TaskName RainfallForecast-OpenMeteoLive | Get-ScheduledTaskInfo      # LastRunTime, LastTaskResult (0 = thành công), NextRunTime
.venv\Scripts\python scripts\collect_openmeteo_live.py --status                          # lần chạy cuối, lần chạy mới nhất mỗi mô hình; mã thoát 1 nếu > 3 giờ không chạy
Get-Content data\logs\collect_openmeteo_live.log -Tail 20 -Encoding UTF8                  # nhật ký
Get-ChildItem dataronzecst_nwp_live -Recurse -Filter *.parquet | Sort-Object LastWriteTime | Select-Object -Last 3 FullName, LastWriteTime
Start-ScheduledTask -TaskName RainfallForecast-OpenMeteoLive                              # chạy ngay
Disable-ScheduledTask -TaskName RainfallForecast-OpenMeteoLive                            # tạm dừng
Unregister-ScheduledTask -TaskName RainfallForecast-OpenMeteoLive -Confirm:$false         # gỡ
```

## 4. Luồng NEA gió / nhiệt / ẩm → `obs.met` (sau MVP)

- **Mục đích:** ground truth hướng gió ngày (mục tiêu phụ, u/v trung bình → 8 hướng) — nhiệm vụ
  1/3; nhiệt/ẩm làm feature quan trắc trước `issue_time`.
- **Cơ chế:** poll `.../v2/real-time/api/{wind-direction, wind-speed, air-temperature, relative-humidity}`
  `?date=<hôm nay>` trang 1 mỗi 60 s, như 1.2 (theo `scope.md` là 1 phút/lần — **chưa kiểm tra**).
  4 endpoint × 1/phút vẫn dưới hạn mức đo được. Mã lỗi xử lý như 1.2.
- **Schema:** như 1.3, thêm `variable ∈ {wind_dir, wind_speed, air_temp, rh}`, `value`, `unit`
  (`deg`, đơn vị tốc độ theo `readingUnit` — chưa xem, `degC`, `%`), `interval_s = 60`.
  Ví dụ: **chưa gọi thử** — bổ sung khi kiểm tra nguồn.
- **Topic:** `obs.met`, key `station_id` (trạm gió khác trạm mưa — nối qua `ref.stations` và
  khoảng cách), 3 partition.
- **Thời gian/dedup:** khóa `(station_id, variable, event_time)`; watermark 2 h; MERGE.
- **Bảng:** `silver.obs_met_1min` → `silver.obs_met_hourly` (gió: trung bình vector u, v từ
  tốc độ + hướng, không trung bình hướng trực tiếp) → `gold.obs_wind_daily` (u, v ngày, hướng 8
  cung, `completeness`).
- **Replay:** như 1.8, thêm thư mục `data/raw/nea/<variable>/`.

## 5. Luồng NEA 2h / 24h / 4-day forecast → `fcst.nea` (sau MVP)

- **Mục đích:** nguồn dự báo bổ sung (nhiệm vụ 2/3) và baseline "dự báo chính thức" khi chấm
  điểm; 4-day outlook phủ hạn 1–4.
- **Cơ chế:** poll `.../v2/real-time/api/{two-hr-forecast, twenty-four-hr-forecast, four-day-outlook}`
  mỗi 10–30 phút; phát hiện bản mới qua trường thời điểm cập nhật/phát hành trong response
  (**chưa kiểm tra** tên trường). Lịch sử: collection 1456 ghi 03/2016–10/2026, cách lấy theo
  `date` **chưa kiểm tra**.
- **Schema:** dự báo dạng chữ/loại thời tiết theo vùng (không phải mm) → chuẩn hóa
  `area`/`region`, `issue_time` (thời điểm cập nhật của NEA), `valid_start`, `valid_end`,
  `forecast_text`, `forecast_category` (ánh xạ sang biến có mưa/không), `lead` = `valid_start −
  issue_time`. Ví dụ: **chưa gọi thử**.
- **Topic:** `fcst.nea`, key `product|area`, 1 partition (vài trăm bản ghi/ngày).
- **Dedup:** khóa `(product, area, issue_time, valid_start)`; poll dày hơn chu kỳ cập nhật của
  NEA nên dự kiến cùng bản tin được lấy nhiều lần → trùng nhiều.
- **Bảng:** `silver.fcst_nea` → `gold.fcst_nea_daily` (xác suất/ cờ mưa theo vùng × ngày × hạn);
  ánh xạ trạm → vùng theo tọa độ.

---

## 6. Luồng ghép (join) ra bảng huấn luyện

### 6.1 Trạm ↔ ô lưới

- Lấy bằng một request Forecast đa vị trí (89 tọa độ trạm, mỗi mô hình), đọc `latitude/longitude`
  Open-Meteo trả về (`openmeteo_station_cells_2026-10-25.json`). Open-Meteo **không** trả ô gần nhất
  theo khoảng cách thuần (vd. IFS: 64 trạm rơi vào ô 1.5, 103.75 dù đảo nằm ~1.25–1.45° N) — có
  vẻ chọn ô đất liền (tham số `cell_selection`, mặc định `land` theo tài liệu Open-Meteo — chưa tự
  kiểm chứng). Dùng đúng ô API trả để ánh xạ khớp với dữ liệu tải về.

  | Mô hình | Số ô phủ 89 trạm | Phân bố |
  |---|---|---|
  | `ecmwf_ifs025` | 4 | 64 / 23 / 1 / 1 |
  | `gfs_seamless` | 7 | 35 / 20 / 17 / 7 / 7 / 2 / 1 |
  | `gem_global` | 6 | 47 / 22 / 13 / 5 / 1 / 1 |
  | `jma_seamless` | 3 | 70 / 18 / 1 |
  | `ecmwf_aifs025_single` | 4 | 64 / 23 / 1 / 1 |

- `gold.station_cell_map(station_id, model, cell_id, cell_lat, cell_lon, dist_km)`; tính lại khi
  `silver.ref_stations` có trạm mới (một request đa vị trí cho các trạm mới).
- Trạm mới/đóng: ánh xạ theo `valid_from/valid_to` của trạm; mô hình xử lý tập trạm thay đổi.

### 6.2 `issue_time` và chọn dự báo (chống leakage phía dự báo)

- **Mốc phát hành cố định hằng ngày** (Q1): `issue_time = 08:00 SGT`
  (00:00Z) mỗi ngày `I`. Hạn `lead_d = d ∈ {1..7}` ↔ ngày mục tiêu `D = I + d` (ngày SGT). **Từ Previous Runs chỉ dựng được d ≤ 5 (d = 6 chỉ GEM, d = 7 không có), xem mục 9.1.**
- **Độ trễ phát hành giả định** (Q1) `L = 12 h` cho mọi mô hình (đo được 5.5–9.6 h, một lần/mô hình):
  bản ghi dự báo dùng được tại `issue_time` khi `init_time + L ≤ issue_time`, tức
  `init_time ≤ 12Z ngày I−1` UTC. Cột `issue_time` của mỗi bản ghi = `init_time + L`.
  Áp **cùng** quy tắc cho live (không dùng `availability_time` thật) để train và serve thấy cùng
  loại thông tin; `availability_time` thật trong `silver.fcst_nwp_runs` dùng để kiểm `L` còn an toàn.
- **Quy tắc chọn** (`gold.fcst_nwp_daily`): với mỗi (mô hình, ô, `issue_time`, `D`) và mỗi giờ hiệu
  lực `V ∈ (D 00:00, D+1 00:00]` SGT, lấy bản ghi trong `silver.fcst_nwp_hourly` có
  `issue_time_rec ≤ issue_time` và `init_time` **lớn nhất**; tổng 24 giờ → `rain_mm`. Bỏ (null)
  nếu thiếu giờ nào (`n_hours < 24`).
  - Lịch sử (Previous Runs): mỗi lần chạy chỉ lộ ra các lát 6 h (`lead ∈ [24N, 24N+6)`), nên giờ
    `V` dùng lần chạy mới nhất trong các lát hợp lệ — thường cũ hơn lần chạy live tốt nhất đến
    ~24 h (vd. `d = 1`: chủ yếu `previous_day2`).
  - Live: có lần chạy đầy đủ → nếu không giới hạn sẽ chọn đúng một lần chạy mới nhất ≤ 12Z I−1,
    "tươi" hơn lịch sử.
- **Hai biến thể chọn (Q2)** — cột `selection` của `gold.fcst_nwp_daily`:
  - **`parity` (b) — dùng cho MVP** (huấn luyện và phục vụ): chỉ xét bản ghi có
    `prev_runs_visible = true`. Cột này của `silver.fcst_nwp_hourly` là true khi `init_time` là
    lần chạy mới nhất có `init_time ≤ event_time − 24·N` với `N = floor(lead_h / 24)`, trong các lần
    chạy của mô hình đó có giá trị ở giờ này — tức đúng giá trị Previous Runs sẽ trả cho
    `previous_dayN`. Bản ghi từ Previous Runs luôn true; bản ghi live được tính cờ khi các lần
    chạy đã về silver. Nhờ vậy feature lúc phục vụ có cùng phân phối với lúc huấn luyện.
    Cờ này mô phỏng *giá trị* mà Previous Runs sẽ trả (dùng hạn thật của lần chạy live, tức quy
    tắc A); còn `init_time`/`issue_time` của dòng lịch sử luôn theo quy tắc B (mục 2.2) nên không
    rò rỉ dù hạn lịch sử khác hiện nay.
  - **`latest` (a) — chỉ để so sánh:** không lọc `prev_runs_visible`. Mô hình MOS (huấn luyện
    trên `parity`) cũng được áp lên feature `latest`; kết quả ghi riêng (`selection = latest` trong
    `gold.forecast_out` / `gold.scores`), **không** đưa lên bản đồ. Khi đủ lịch sử Single Runs
    (từ 05/2026) có thể huấn luyện riêng trên `latest` để đo thông tin bị bỏ phí ở `parity`.
- Mưa giờ của IFS/JMA/AIFS là khối 3 h/6 h chia đều; khối vắt qua 00:00 SGT (16Z) bị chia theo tỷ
  lệ giờ → sai số nhỏ ở biên ngày, chấp nhận.

### 6.3 Feature quan trắc (chống leakage phía quan trắc)

- Mốc cắt quan trắc: `obs_cutoff = issue_time − 10 phút` (trễ đo được ~6 phút) — chỉ dùng
  `silver.obs_rain_5min` có `event_time ≤ obs_cutoff`. Với lịch sử không biết lúc bản ghi thực sự
  có mặt, dùng quy tắc theo `event_time` này cho cả live lẫn lịch sử (live thêm điều kiện
  `first_ingest_time ≤ issue_time`).
- `gold.obs_features(station_id, cutoff_time = obs_cutoff)`: mưa 1h/3h/24h/3d/7d đến cutoff, tỷ lệ
  trạm toàn đảo có mưa trong 24h, `completeness` của các cửa sổ đó.
- Climatology (theo trạm × tháng/mùa): tính **chỉ từ dữ liệu trước ngày bắt đầu tập kiểm định**
  (expanding window theo fold), không dùng toàn bộ chuỗi.

### 6.4 Bảng `gold.training_set`

- Khóa: `(station_id, issue_time, lead_d)`; `target_day = date_SGT(issue_time) + lead_d`.
- Ghép:
  1. `gold.station_cell_map` → `cell_id` của từng mô hình cho trạm;
  2. `gold.fcst_nwp_daily ON (model, cell_id, issue_time, target_day)` với `selection = 'parity'` → 5 cột
     `fcst_<model>_mm` (+ `n_inits`, `max_init_time` để kiểm tra);
  3. `gold.obs_features ON (station_id, cutoff_time = issue_time − 10 phút)`;
  4. **label** `gold.obs_rain_daily ON (station_id, day_sgt = target_day)` → `rain_mm`,
     `y_ge_1/10/25`; chỉ giữ `is_label_valid` (≥ 274/288 mốc tại đúng trạm đó, ngày đó — Q3).
- Kiểm tra bắt buộc (assert khi dựng bảng):
  `max_init_time + L ≤ issue_time`, `target_day > date_SGT(issue_time)`,
  `max(event_time của feature quan trắc) ≤ issue_time`.
- Chia tập theo thời gian (blocked), khoảng đệm ≥ 7 ngày giữa train và kiểm định vì các hạn
  1–7 ngày chồng ngày mục tiêu.
- Số dòng ước tính: ~1 000 ngày phát hành (01/2024 → 10/2026) × ~60–90 trạm × 7 hạn ≈ 0.4–0.6 triệu.
  AIFS null trước 02/2025 → mô hình phải chịu thiếu cột hoặc huấn luyện riêng tập có AIFS.

## 7. Luồng chấm điểm liên tục

- **Đầu vào dự báo MOS:** job serve chạy mỗi `issue_time` (08:00 SGT), dựng hàng giống
  `gold.training_set` (không có label) từ `gold.fcst_nwp_daily` + `gold.obs_features`, áp mô hình,
  ghi `gold.forecast_out(station_id, issue_time, lead_d, model_version, selection)` → `target_day`,
  `pred_mm`, `p_ge_1/10/25`, `confidence` (`normal` với `lead_d ≤ 5`, `low` với `lead_d ≥ 6` — mục 9.1; hạn 6–7 dùng phương pháp
  đơn giản huấn luyện từ Single Runs). Mỗi lần phát hành ghi hai bộ: `selection = parity` (bản chính, lên
  bản đồ) và `selection = latest` (so sánh, Q2). Bảng này không bao giờ bị ghi đè cho một `issue_time` đã qua (chỉ thêm
  `model_version` mới), để chấm điểm đúng thứ đã phát hành.
- **Kích hoạt:** Change Data Feed của `gold.obs_rain_daily` (stream đọc CDF): mỗi khi một
  `(station_id, D)` chuyển `is_final = true` (lúc 06:00 SGT D+1, Q3) hoặc bị sửa sau khi đã
  final. Chỉ chấm các dòng `is_label_valid`; dòng mất hiệu lực sau khi sửa thì xóa điểm tương ứng.
- **foreachBatch:** với tập `(station_id, D)` mới final, join (batch, bảng tĩnh) với:
  - `gold.forecast_out` (MOS) `ON station_id, target_day = D` → các bản phát hành
    `issue_time = D−1 … D−7` lúc 08:00 SGT, `lead_d = 1..7`;
  - dự báo thô: `gold.fcst_nwp_daily` qua `gold.station_cell_map`, cùng `issue_time`/`lead_d`;
  - baseline: persistence (mưa ngày gần nhất đã final trước `issue_time`), climatology (6.3).
- Ghi `MERGE INTO gold.scores ON (station_id, target_day, source, lead_d)`: `pred_mm`, `obs_mm`,
  `err`, `abs_err`, `p_ge_*`, `y_ge_*`. `source ∈ {mos_<version>_parity, mos_<version>_latest,
raw_<model>_parity, raw_<model>_latest, persistence, climatology}`.
- Tổng hợp cuộn: `gold.skill_rolling(window_end, source, lead_d, metric)` — MAE, RMSE, bias,
  Brier và CSI/POD/FAR cho ngưỡng 1/10/25 mm, cửa sổ 30 và 90 ngày; tính lại các
  `window_end ≥ D` bị chạm (sửa số liệu cũ cũng lan đúng).
- Dashboard đọc `gold.skill_rolling`; bản đồ 7 ngày đọc `gold.forecast_out` của `issue_time` mới nhất.

## 8. Bảng tổng hợp topic

| Topic | Key | Partition | Cleanup | Lưu lượng live ước tính | Mức |
|---|---|---|---|---|---|
| `obs.rain` | `station_id` | 3 | delete, 7 ngày | ~26 nghìn bản ghi/ngày (~7 MB) — trước dedup ×~120 do poll chồng | MVP |
| `ref.stations` | `station_id` | 1 | compact | ~90/ngày (chỉ khi đổi) | MVP |
| `fcst.nwp` | `cell_id` | 3 | delete, 30 ngày | ~18 nghìn/ngày (~10 MB) | MVP |
| `fcst.nwp.runs` | `model` | 1 | compact | ~18/ngày | MVP |
| `obs.met` | `station_id` | 3 | delete, 7 ngày | chưa đo | sau MVP |
| `fcst.nea` | `product\|area` | 1 | delete, 30 ngày | chưa đo | sau MVP |

Ghi chú `obs.rain`: poll 60 s × 25 mốc × 89 trạm ≈ 3.2 triệu bản ghi/ngày gửi lên Kafka nếu
không lọc ở producer. Đề xuất producer giữ một cache nhỏ (khóa → giá trị) của 2 giờ gần nhất và
chỉ phát bản ghi mới/đổi (≈ 26 nghìn/ngày); Kafka vẫn nhận trùng khi producer khởi động lại,
downstream vẫn dedup.

## 9. Cài đặt batch bronze → silver → gold (2026-10-27)

Chưa có Kafka/Spark: các bước dưới đây chạy batch trên Parquet bằng DuckDB (SQL viết sao cho chuyển sang
Spark SQL được). Chạy lần lượt (cần `.venv`, xem `requirements.txt`):

| Bước | Script | Đọc | Ghi |
|---|---|---|---|
| NEA | `rainfall.batch.transform_obs_rain` | `bronze/obs_rain` | `silver/obs_rain_5min`, `silver/obs_rain_hourly`, `gold/obs_rain_daily` |
| Dự báo | `rainfall.batch.transform_fcst_nwp` | `bronze/fcst_nwp` | `silver/fcst_nwp_hourly`, `gold/fcst_nwp_daily` |
| Ánh xạ | `rainfall.batch.build_station_cell_map` | `bronze/ref_stations` + Open-Meteo | `gold/station_cell_map` |
| Ghép | `rainfall.batch.build_training_set` | các bảng gold + `silver/obs_rain_hourly` | `gold/training_set` |
| Kiểm | `rainfall.verify.verify_gold` | tất cả + JSON thô NEA + bronze | (in PASS/FAIL) |

**Khác thiết kế ở các mục trên** (có chủ ý, chưa phải Delta):
- Ghi Parquet, ghi đè theo phân vùng thay cho MERGE; `revision_count`/`finalized_time` của `gold.obs_rain_daily` vẫn
  được giữ qua các lần chạy bằng cách đọc bản trước (ổn định: chạy lại không làm tăng `revision_count` của ngày đã chốt).
- `silver.fcst_nwp_hourly` phân vùng `model`/`event_month` (không phải `init_month`) vì gold đọc theo ngày mục tiêu.
- Chưa làm: `qc_stuck`; dòng `n_readings = 0` cho trạm không có bản ghi; gió u/v theo ngày; `selection = latest` (cần
  Single Runs); feature toàn đảo; `silver.fcst_nwp_runs`.

**Ngày NEA (giả định #1 của câu hỏi mở):** `event_time` được coi là cuối khoảng 5 phút, nên ngày SGT D gồm 288 mốc
00:05 … 24:00 và mốc 24:00 nằm trong phân vùng bronze của D+1 (`--interval-ref start` đổi giả định). `is_final` = đã xử lý
bronze của D+1 (kể cả ngày 404); `is_label_valid` = `n_readings ≥ 274` (Q3); bộ huấn luyện đòi cả hai.

**`gold.fcst_nwp_daily` (parity, Q1/Q2/Q5):** `issue_time = 00:00Z` ngày phát hành; ngày mục tiêu D = I + d; giờ V thuộc D khi
V ∈ (D 00:00 SGT, D+1 00:00 SGT]; với mỗi V lấy bản ghi có `issue_time ≤ issue_time` của hàng và `init_time` mới nhất;
`rain_mm` chỉ điền khi đủ 24 giờ. `max_issue_time` được ghi lại để kiểm leakage.

### 9.1 Phát hiện: hạn 6–7 không dựng được từ Previous Runs

Đo trên toàn bộ gold (ngày phát hành 2024-03-01 → 2026-09-30), tỷ lệ (ngày mục tiêu, hạn) đủ 24 giờ:

| Mô hình | d=1 | d=2 | d=3 | d=4 | d=5 | d=6 | d=7 |
|---|---|---|---|---|---|---|---|
| `ecmwf_ifs025` | 100% | 100% | 100% | 100% | 99.4% | **0%** (20/24 giờ) | 0% |
| `gfs_seamless` | 100% | 100% | 100% | 100% | 100% | **0%** (23/24 giờ) | 0% |
| `gem_global` | 100% | 100% | 100% | 100% | 100% | 100% | **0%** (1/24 giờ) |
| `jma_seamless` | 100% | 100% | 100% | 100% | 98.5% | **0%** (20/24 giờ) | 0% |
| `ecmwf_aifs025_single` | 99.8% | 99.8% | 99.8% | 99.8% | 99.8% | **0%** (20/24 giờ) | 0% |

Nguyên nhân (suy ra từ quy tắc, khớp số đo): hàng phát hành `I` (00Z) chỉ thấy lần chạy có `init_time ≤ I − 12 h` (L = 12 h),
còn `previous_dayN` có N ≤ 7. Với lưới 6 giờ, giờ V có giá trị khi `cuối_khối(V) < I − 6 h + 24·N`; với N = 7 là
`cuối_khối(V) < I + 162 h`. Ngày mục tiêu hạn d kết thúc ở `I + 24d + 16 h` (24:00 SGT) nên: d = 6 kết thúc ở I + 160 h —
đủ với mô hình bước 1 giờ (GEM), thiếu giờ cuối với mô hình khối 3/6 giờ (V = 16Z thuộc khối kết thúc 18Z = I + 162 h); d = 7
kết thúc ở I + 184 h, vượt xa. Đây không phải do tính bảo thủ của quy tắc B: khối 3/6 giờ đã được kiểm là thật (mục 2.2).

**Quyết định (2026-10-27):**
- **Hạn 1–5:** mô hình MOS chính, huấn luyện từ Previous Runs (`gold.training_set`). Hạn 6 của GEM trong Previous Runs
  không dùng cho MOS chính, để hạn 6 và 7 dùng chung một phương pháp.
- **Hạn 6–7:** phương pháp đơn giản — hiệu chỉnh sai lệch (bias correction), quantile mapping, hoặc kéo dần về
  climatology theo hạn (ứng viên đầu tiên: bias correction rồi kéo về climatology với trọng số theo hạn; chọn bằng
  kiểm định thời gian) — huấn luyện từ **Single Runs** và **dự báo live tích lũy** từ khoảng 04/2026 đến nay, dùng cùng
  mốc phát hành 08:00 SGT và lần chạy 12Z ngày trước. Kết quả hạn 6–7 được đánh dấu **độ tin cậy thấp hơn**
  (`gold.forecast_out.confidence = 'low'` với `lead_d ≥ 6`, `'normal'` với `lead_d ≤ 5`) và bản đồ/dashboard phải hiển thị
  khác biệt này.
- **Bỏ** phương án phát hành 20:00 SGT; giữ phát hành 08:00 SGT, L = 12 giờ (Q1).

**Kiểm tra Single Runs có đủ hạn tới hết ngày thứ 7 (2026-10-27).** Ngày thứ 7 kết thúc lúc 24:00 SGT, cách lần chạy 12Z
ngày trước phát hành 196 giờ. `rainfall.ingest.check_single_runs_coverage` gọi Single Runs cho lần chạy 12Z của mỗi ngày
2026-04-15 → 2026-10-25 (194 ngày), một ô đại diện cho mỗi mô hình (ô nhiều trạm nhất), forecast_days = 16, và đếm giờ
`null` trong lead 1…196:

| Mô hình | Lần chạy 12Z có dữ liệu / 194 ngày thử | Có dữ liệu từ | Ngày thiếu sau mốc bắt đầu | Lead tối đa | Đủ tới 196 giờ |
|---|---|---|---|---|---|
| `ecmwf_ifs025` | 193 | ≤ 2026-04-15¹ | 2026-06-10 | 360 h | 193/193 |
| `gfs_seamless` | 192 | ≤ 2026-04-15¹ | 2026-06-10, 2026-09-14 | 383 h | 192/192 |
| `gem_global` | **67** | 2026-08-18 | 2026-08-20, 2026-09-10 | 240 h | 67/67 |
| `jma_seamless` | 165 | 2026-05-12 | 2026-05-28, 2026-06-10 | 264 h | 165/165 |
| `ecmwf_aifs025_single` | 194 | ≤ 2026-04-15¹ | không | 360 h | 194/194 |

¹ Thăm dò thêm: IFS, GFS, AIFS không có lần chạy 2026-04-01, có từ 2026-04-05 trở đi (mốc bắt đầu thật nằm giữa).

**Kết luận:** có — khi lần chạy 12Z tồn tại thì có giá trị liên tục tới hết ngày thứ 7 (và xa hơn) cho cả 5 mô hình, không
ngày nào thiếu giờ giữa chuỗi. Hạn chế là **độ dài lịch sử**: IFS, GFS, AIFS ~6.5 tháng (~190 ngày mục tiêu hạn 7), JMA ~5.5 tháng,
GEM chỉ ~2.3 tháng (và thiếu 127 ngày đầu của khoảng quét) → hạn 6–7 sẽ huấn luyện trên ít dữ liệu hơn hạn 1–5 nhiều,
phương pháp đơn giản vì thế là hợp lý. Việc quét chỉ kiểm lần chạy 12Z ở một ô mỗi mô hình. Mỗi lần chạy mới nên được
lưu lại ngay khi có (luồng 3), vì không biết Open-Meteo giữ Single Runs bao lâu.

### 9.2 Kết quả kiểm thử (`rainfall.verify.verify_gold`, 2026-10-27: 47 PASS, 0 FAIL)

Dữ liệu lúc kiểm: NEA bronze 2016-12-02 → 2017-04-26 và 2024-01-26 → 2024-03-04 (backfill đang chạy), Open-Meteo đủ; bộ huấn luyện
14 046 dòng, 63 trạm, ngày phát hành 2024-01-20 → 2024-03-02.
- **Chống leakage:** 0/141 067 hàng `gold.fcst_nwp_daily` có `max_issue_time > issue_time`; 0/14 046 hàng `training_set`
  có `fcst_max_issue_time > issue_time`, giờ quan trắc cuối sau `obs_cutoff` (= issue_time − 10 phút), ngày mục tiêu không sau ngày
  phát hành, `lead_d ≠ target_day − issue_date`, hoặc nhãn không final/< 274 mốc. 0 hàng silver có `issue_time ≠ init_time + 12 h`;
  `init_time` của 3 000 hàng silver ngẫu nhiên đều khớp quy tắc B.
- **Khóa duy nhất:** 0 khóa trùng ở cả 6 bảng silver/gold.
- **Đối chiếu tay với nguồn thô** (Python thuần, hạt giống 7): 5 (trạm, ngày) NEA khớp tổng mưa và số mốc với JSON thô (có cả ca
  9 mốc → `is_label_valid = false`); 6 hàng + 1 hàng thiếu giờ của `gold.fcst_nwp_daily` khớp với tính lại từ bronze (kể cả
  `n_hours`); 5 hàng `training_set` khớp nhãn, mưa 1h/24h/168h trước giờ phát hành và 17 cột dự báo với nguồn thô.

## Câu hỏi còn mở

| # | Câu hỏi | Ảnh hưởng | Cách kiểm đề xuất |
|---|---|---|---|
| 1 | Timestamp NEA là đầu hay cuối khoảng 5 phút? | Biên ngày SGT lệch 1/288 mốc | Hỏi data.gov.sg/NEA; hoặc so tổng mưa ngày với số liệu ngày chính thức của NEA (Meteorological Service Singapore) cho một trạm |
| 2 | NEA có thực sự sửa giá trị cũ không, sau bao lâu? | Thời điểm `is_final`, tần suất chấm lại | Tải lại định kỳ (hằng tuần) các ngày 1, 7, 30, 90 ngày trước, so sánh với bronze |
| 3 | ~~"Download files" của collection 1459 chứa gì?~~ **Đã trả lời 2026-10-26:** chỉ là tài liệu OpenAPI (Rainfall 9 664 byte; Air Temperature 9 685 byte), không có số liệu. Còn mở: có cách tải hàng loạt nào khác không | Tốc độ backfill | Hỏi data.gov.sg; hiện phải dùng API |
| 4 | Hạn mức NEA có API key là bao nhiêu? | Tốc độ backfill | Đăng ký key, đo như đã đo không key |
| 5 | **Đã xử lý bằng phương án bảo thủ (Q5): lưới 6 giờ cho mọi mô hình.** Quy tắc A khớp 0 vi phạm cho 5 mô hình ở 10/2026; `issue_time` lịch sử theo quy tắc B nên không phụ thuộc kết quả này. **Rủi ro còn lại, vẫn mở:** (i) lưới chu kỳ lịch sử 2024–2025 dày hơn 6 giờ (không thấy khả năng với các mô hình toàn cầu này, chưa kiểm) → B chưa là cận trên, có thể leakage; (ii) hạn lịch sử của chu kỳ 06/18Z IFS, JMA chỉ quyết định chi phí của B (6.3% / 9.4% giờ mất thông tin); (iii) chi phí lưới 6 giờ với GEM: 26% giờ vượt mốc phát hành (2.2) | (i) leakage; (ii), (iii) mất thông tin | (i) Đối chiếu lịch chạy trong ghi chú phát hành của ECMWF/JMA/CMC/NOAA cho 2024–2025; nếu kiểm được GEM chỉ có 00/12Z thì đổi lưới GEM về 00/12Z. (ii) Chạy lại `check_openmeteo_previous_runs.py` định kỳ khi Single Runs có thêm lịch sử |
| 6 | Open-Meteo tính call thế nào cho request nhiều vị trí/nhiều biến/khoảng dài? | Ước tính hạn mức | Hỏi Open-Meteo hoặc theo dõi khi nhận 429 |
| 7 | `meta.json` nào ứng với `gfs_seamless` (`ncep_gfs013` hay `ncep_gfs025`) và `jma_seamless` ở Singapore? | Bỏ sót/nhận nhầm lần chạy mới | So `init_time` của Single Runs `gfs_seamless` với hai meta trong vài ngày; tọa độ ô 1.3472/103.8281 khớp lưới 0.117° → nghiêng về `ncep_gfs013` |
| 8 | Forecast API có trả lẫn hai lần chạy khi đang cập nhật? | Chỉ ảnh hưởng đường dự phòng | So Forecast API với Single Runs cùng `init_time` nhiều lần ngay sau khi meta đổi |
| 9 | ~~Giờ phát hành và `L`~~ — **đã chốt Q1** (08:00 SGT, 12 h). Còn mở: `L = 12 h` có luôn an toàn? | Leakage nếu một lần chạy về trễ hơn 12 h | Theo dõi `availability_time − init_time` trong `silver.fcst_nwp_runs`; cảnh báo nếu > 12 h |
| 10 | ~~`parity` hay `latest`~~ — **đã chốt Q2** (`parity` cho MVP, `latest` để so sánh). Còn mở: chênh lệch kỹ năng hai biến thể là bao nhiêu? | Có nên chuyển sang `latest` sau MVP | So `gold.skill_rolling` hai biến thể sau ≥ 30 ngày live |
| 11 | ~~Ngưỡng đáp án, giờ chốt~~ — **đã chốt Q3** (≥ 95% theo trạm × ngày, 06:00 SGT, MERGE). Còn mở: ngưỡng 95% loại bao nhiêu mẫu? | Số mẫu huấn luyện (vd. S36 trung bình 0.519, giai đoạn 08/2017–02/2018 thường 279–284/288 mốc) | Thống kê `is_label_valid` theo trạm và theo tháng sau backfill |
| 12 | Dùng một ô hay trung bình nhiều ô quanh trạm (vd. 3×3)? `cell_selection=land` có đúng là thứ cần? | Feature dự báo | Thử `cell_selection=nearest` và so kỹ năng thô |
| 13 | Endpoint, tần suất thật, trường "thời điểm phát hành" của NEA gió/nhiệt/ẩm và 2h/24h/4-day | Luồng 4–5 | Gọi thử từng endpoint như đã làm với rainfall |
| 14 | Hạn mức Open-Meteo có đủ khi thêm biến (gió u/v, CAPE…) và nhiều ô hơn? | Mở rộng feature | Ước lại khi chốt danh sách biến |
| 15 | ~~Hạn 6–7 ngày không dựng được từ Previous Runs~~ **Đã quyết định 2026-10-27 (mục 9.1):** hạn 1–5 dùng MOS chính từ Previous Runs; hạn 6–7 dùng phương pháp đơn giản (bias correction / quantile mapping / kéo về climatology) huấn luyện từ Single Runs và dự báo live tích lũy, đánh dấu `confidence = low`; bỏ phương án phát hành 20:00. Single Runs đủ tới giờ thứ 196 cho cả 5 mô hình. **Còn mở:** chọn phương pháp cụ thể cho hạn 6–7; lịch sử Single Runs chỉ ~6.5 tháng (GEM ~2.3 tháng) và chưa biết Open-Meteo giữ bao lâu | Nhiệm vụ 4 (dự báo 7 ngày) | Kiểm định thời gian trên Single Runs sau khi có bảng huấn luyện hạn 6–7; lưu mọi lần chạy live ngay khi có |
