# Kiến trúc

Tổng quan cho người mới. Chi tiết từng luồng: [data_flows.md](data_flows.md). Nguồn dữ liệu: [data_sources.md](data_sources.md).
Vận hành: [streaming_setup.md](../operations/streaming_setup.md).

## 1. Luồng dữ liệu (Kappa: một đường xử lý cho cả live và lịch sử)

| Bước | Thành phần | Ghi chú |
|---|---|---|
| Thu thập | `ingest.produce_nea_live` (thường trực, 60 s/lần) → topic `obs.rain`, `ref.stations` | Bloom filter + cache 2,5 giờ khử trùng lặp |
| | `ingest.collect_openmeteo_live` (cron mỗi giờ) → `fcst.nwp`, `fcst.nwp.runs` | Single Runs, mọi lần chạy mới của 5 mô hình × 24 ô lưới |
| | `ingest.collect_nea_forecast` (cron mỗi giờ) → `fcst.nea` | dự báo 24 giờ theo vùng và 4 ngày toàn đảo của NEA |
| Lịch sử | `ingest.backfill_*` → bronze Parquet; `ingest.replay_to_kafka` đưa lại vào cùng topic | lịch sử đi qua cùng pipeline với live |
| Streaming | `streaming.streaming_cycle` (cron `*/15`): obs → fcst → nea → serve, mỗi bước `available-now` trong **một JVM** | Delta bronze/silver/gold; MERGE idempotent, nên chạy lại hay đến muộn đều cho cùng kết quả |
| Phục vụ | `serving.sync_postgres` ngay sau Spark → Postgres `rainfall.serving` | thay nguyên partition tháng đã đổi, trong một transaction |
| Giám sát | Uptime Kuma (push khi chu kỳ và đồng bộ đều ok), `ops/remote.sh status`, `serving.pipeline_run` | |
| Cảnh báo | `serving.alert_heavy_rain` (thường trực) đọc `obs.rain` → `alerts.rain` + `serving.alert` | ngưỡng ở `config/alerts.json` |

Bảng chính (Delta, `data/delta/`):

| Bảng | Khóa | Nội dung |
|---|---|---|
| `silver.obs_rain_5min` / `obs_rain_hourly` | trạm, mốc | mưa quan trắc (QC trực tuyến ở `silver.obs_qc`) |
| `gold.obs_rain_daily` | trạm, ngày SGT | nhãn ngày, `is_final` sau 06:00 D+1, `is_label_valid` (độ phủ) |
| `silver.fcst_nwp_hourly` | mô hình, ô, biến, init, giờ hiệu lực | dự báo theo giờ |
| `gold.fcst_nwp_daily` | mô hình, ô, phát hành, ngày mục tiêu, **selection** | tổng 24 giờ; `parity` (chỉ phần Previous Runs cũng có, như dữ liệu huấn luyện) và `latest` (lần chạy mới nhất, chỉ để so sánh) |
| `gold.forecast_out` | trạm, phát hành, hạn, **model_version**, selection | dự báo đã phát hành, **chỉ ghi một lần** (không ghi đè) |
| `gold.scores` | trạm, ngày mục tiêu, **source**, hạn | điểm của mọi nguồn: `<model_version>_<selection>`, `raw_<mô hình>_<selection>`, `nea_24h`, `nea_4d` |
| `gold.skill_rolling` | cuối cửa sổ, nguồn, hạn | Brier, BSS, AUC, MAE cuộn 30 ngày; BSS 10/25 mm |

Postgres `rainfall.serving` có các bảng `obs_daily`, `forecast`, `score`, `skill_rolling`, `qc`, `nea_forecast`,
`dim_station`, `station_cluster`, `alert`, `pipeline_run`. Ghi bằng `rf_writer`; web chỉ đọc bằng `rf_reader`.

## 2. Mô hình

- **`cal-v1-pooled` (CURRENT):** logistic cho P(≥ 1 mm), cùng OLS trên log1p(mưa) cho lượng (có smearing).
  - Feature: log1p dự báo của 5 mô hình, tháng (sin/cos), mưa quan trắc 24/72/168 giờ trước phát hành, cờ thiếu, one-hot hạn 1–5.
  - Huấn luyện bằng `model.train_model`, lưu JSON thuần trong `models/cal-v1-pooled/<phiên bản>/`. Spark áp bằng biểu thức SQL, không cần numpy.
- **SHADOW (chạy song song):** các phiên bản trong `models/cal-v1-pooled/SHADOW` ghi thêm hàng với `model_version` riêng và có điểm riêng.
  - Bản hiện tại `cal-v1-pooled-20261031-…` huấn luyện tới 2026-10 với climatology dài hạn 2016–2025.
  - Bản này có thêm đầu ra P(≥ 10 / 25 mm) (`heads`) và mô hình hạn 6–7 (`far`).
  - Đổi bản chính: ghi tên phiên bản vào `CURRENT` khi `skill_rolling` của nó tốt hơn sau 2–3 tháng.
- **Hạn 6–7:** bản chính dùng `raw-clim-shrink-v1`, trộn cố định tỷ lệ mô hình ≥ 1 mm với climatology. Bản song song dùng `cal-far`.
- **Tham chiếu BSS:** climatology của CURRENT, dùng chung cho mọi nguồn để so được với nhau.

Thử nghiệm đã làm nhưng không triển khai: thêm feature (`experiment_v2.md`), HistGradientBoosting, analog LSH
(`analog_lsh.md`). Cụm trạm theo chế độ mưa: `station_clusters.md`.

## 3. Kiểm chứng

Mỗi phần có một module `verify.*` tính lại **độc lập** (DuckDB / numpy, không qua Spark) rồi so với kết quả thật. Thoát mã 1 nếu có FAIL.

| Module | So |
|---|---|
| `verify_gold` | lớp batch với dữ liệu thô (49 kiểm) |
| `verify_streaming_vs_gold` | streaming với batch trên cùng khoảng ngày |
| `verify_serving` | `forecast_out` / `scores` / `skill_rolling` với `baseline.fit_cal` và `baseline.Clim` |
| `verify_model_versions` | bản song song (hạn 1–5, `far`), ngưỡng 10/25 mm, gold `latest` |
| `verify_nea`, `verify_qc`, `verify_alerts` | dự báo NEA, QC trực tuyến, cảnh báo mưa lớn |
| `verify_postgres` | Delta với Postgres: số dòng, tổng các cột số, quyền `rf_reader` |

`tests/` (pytest) kiểm các hàm thuần, chạy local trong khoảng 10 giây.

## 4. Ràng buộc của server

- Server `quantumenia` có 5,8 GB RAM, dùng chung với dự án khác. Spark chỉ chạy trong chu kỳ, giới hạn container 2,3 GB. Khóa `/tmp/rf-cycle.lock` bảo đảm tại một thời điểm chỉ có một JVM.
- CPU không có AVX2, nên `duckdb` được ghim ở 1.5.6.
- Code không nằm trên server: `ops/remote.sh build` đóng mã nguồn local thành image. Server chỉ giữ `data/`, `models/`, `.env`.

## 5. Web

`web/` (Next.js, container `rf-web` ở `127.0.0.1:3100`, qua Tailscale cổng 10000) chỉ đọc Postgres bằng `rf_reader`:
- view `web.*` (`sql/web.sql`);
- `serving.obs_latest`, do `rf-alert` ghi mỗi 30 giây;
- `obs_5min` / `obs_hourly` (đồng bộ cửa sổ trượt);
- `history_*`, do `batch.build_history_stats` tạo hằng ngày.

Dự báo hiển thị là CURRENT áp lên `selection = latest`. Kiểm chứng: `verify_web_views` (view = tính lại từ Delta), `npm run test:data` (truy vấn web = SQL độc lập), `npm run e2e`.
