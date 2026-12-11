# Nhật ký thay đổi (vận hành và mô hình)

Tiếp nối [streaming_setup.md](streaming_setup.md) mục 1–12.3 (hướng dẫn vận hành). Mỗi mục ghi lại một thay đổi trên server:
việc đã làm, kết quả kiểm chứng và sự cố. Số mục giữ như khi còn nằm trong streaming_setup.md (12.x → x). Tên script cũ
(`scripts/<tên>.py`) đã đổi sang module `rainfall.<nhóm>.<tên>` từ 2026-11-24.

## 4 QC trực tuyến (`rainfall.streaming.obs_qc`, từ 2026-11-23)

Chạy trong job `streaming_obs_rain.py` sau mỗi micro-batch (không tốn RAM thường trực; ~+5 s/lô), **chỉ gắn cờ**, không đổi
silver/gold/nhãn. Ngưỡng ở `rainfall.common.qc_rules`. Ghi Delta `silver/obs_qc` (khóa `station_id, check, window_start`), topic
`obs.qc`, Postgres `serving.qc`.

| check | điều kiện |
|---|---|
| `stuck` | ≥ 12 mốc 5 phút liên tiếp cùng giá trị > 0 |
| `spike` | > 50 mm / 5 phút |
| `gap` | theo từng ngày D: trạm có mốc trong D − 1..D + 1 thiếu > 12 mốc liên tiếp trên lưới 288 mốc của D (tới mốc lớn nhất đã có), trong lúc ≥ 80 % trạm khác vẫn báo. Khoảng trống nhiều ngày → một cờ mỗi ngày; trạm đang im lặng được gắn cờ ngay |
| `spatial` | ≥ 20 mm / giờ trong khi ≥ 2 trạm trong bán kính 5 km có số liệu và đều 0 mm |

Mỗi lô tính lại các ngày bị chạm cộng ngày liền trước, trên dữ liệu ± 1 ngày, rồi xóa + ghi lại (idempotent, tất định).
Bản đầu định nghĩa `gap` theo hai mốc liên tiếp → bỏ sót khoảng trống > 1 ngày (ngày bắt đầu không nằm trong ngày bị chạm khi
trạm báo lại); đã đổi sang định nghĩa theo ngày. Tính lại sau khi đổi quy tắc, không cần replay:
`remote.sh spark sh -c 'SPARK_APP=/app/src/rainfall/streaming/obs_qc.py /app/ops/spark-submit-obs-rain.sh --start … --end …'`.
Kiểm: `rainfall.verify.verify_qc` (DuckDB trên silver batch, độc lập với Spark) — 2026-09-02 → 2026-11-21: stuck 8, spike 0,
gap 82, spatial 1, 8/8 PASS.

## 5 Cảnh báo mưa lớn (`rainfall.serving.alert_heavy_rain`, service `rf-alert`)

Consumer Python thường trực đọc `obs.rain` → topic `alerts.rain` + `serving.alert` (ghi trực tiếp, `ON CONFLICT DO NOTHING`).
Quy tắc ở `config/alerts.json`: `heavy` = tổng 60 phút ≥ 30 mm, `very_heavy` = tổng 180 phút ≥ 70 mm; một cảnh báo cho mỗi
(trạm, mức, đợt mưa), đợt mới sau > 60 phút khô; `status = late` khi event time cũ hơn 3 giờ lúc phát hiện. Logic ở
`AlertEngine` (không I/O); luồng nhảy lùi > 3 giờ (đợt replay mới trong topic) → dựng lại trạng thái trạm. Khởi động: đọc
lại 3 giờ gần nhất theo timestamp Kafka.

RAM: mặc định librdkafka tải trước `queued.min.messages` = 100 000 message/partition → ~150 MB, chạm `mem_limit` 128m khi
đọc lại một đợt replay; với `queued.min.messages` 1000, `queued.max.messages.kbytes` 1024, fetch 1 MB, lô 100 → ~58 MB.

Kiểm: `rainfall.verify.verify_alerts --check-db` — engine (đường `--from-bronze`) = SQL độc lập (DuckDB, window function) và
`serving.alert` của consumer ⊆ engine. 2026-08-31 → 2026-11-23: heavy 361, very_heavy 72, 5/5 PASS.

RAM lúc rảnh sau 12.4–12.5 (2026-11-23): Kafka ~270 MB, producer ~37 MB, `rf-alert` ~58 MB, Spark ~0 → **~365 MB**.

## 6 Bloom filter khử trùng lặp ở producer NEA (2026-11-23)

`rainfall.common.bloom` (Bloom filter + bản xoay vòng 2 thế hệ) là tầng lọc đầu của `Dedup` trong `rainfall.ingest.produce_nea_live`:
khóa `trạm|mốc|giá trị`; "chưa thấy" → chắc chắn mới, gửi không cần tra cache; "có thể đã thấy" → tra cache 2,5 giờ
(giữ để phát hiện bản ghi NEA sửa giá trị). Kích thước n = 5 000, p = 0,1 % → m = 71 888 bit (~9 KB), k = 10; xoay mỗi
2,5 giờ (= cửa sổ cache) nên Bloom không bao giờ quên một khóa cache còn giữ → kết quả gửi giống hệt chỉ dùng cache.

Kiểm thử `ops/remote.sh py scripts/test_bloom.py` (5/5 PASS): không âm tính giả; dương tính giả đo 0,0985 % (thiết kế
0,1 %); 24 giờ poll mô phỏng gửi giống hệt bản chỉ cache, kể cả Bloom cố tình quá nhỏ (23 090 dương tính giả). Log mỗi poll
in số "bloom mới / có thể / dương tính giả hoặc hết hạn". RAM producer không đổi (~35 MB).

## 7 Gió / nhiệt / ẩm 1 phút: `obs.met` (2026-11-23; ngừng dùng 2026-11-24, code đã xóa)

- Producer NEA poll thêm 4 endpoint mỗi phút (5 request/phút) → topic `obs.met` (3 partition, 7 ngày), Dedup + Bloom
  riêng cho mỗi biến; message mang lat/lon của trạm. RAM producer không đổi (~35 MB).
- `scripts/streaming_obs_met.py` là bước `met` của chu kỳ (sau `obs`): bronze/obs_met → silver/obs_met_1min (dạng dài,
  MERGE theo trạm, biến, phút) → gold/obs_met_hourly, gold/obs_met_daily (nhiệt mean/min/max, ẩm mean/min, gió m/s
  mean/max, gió vector u/v → hướng độ + 8 cung + độ ổn định, số phút mỗi biến, is_complete ≥ 90 %, chốt 06:00 D+1).
  Live: ~1 600 bản ghi/chu kỳ, ~30 s. Đồng bộ Postgres: `serving.met_hourly`, `serving.met_daily`.
- Replay từ response thô: `replay_to_kafka.py --source met-raw --start D1 --end D2` (đọc data/raw/nea/met).
- Kiểm chứng `ops/remote.sh py scripts/verify_met.py --raw-dir data/raw/nea/met`: 10/10 PASS cho 20–23/11
  (294 342 khóa silver; gold giờ 1 403, ngày 92 khớp từng cột; silver khớp response thô API ở 292 729 điểm).
- Chưa đưa vào mô hình: feature met (gió ngày, ẩm, nhiệt) để dành cho 6.2 khi có đủ lịch sử (backfill met 2017+).

## 8 Dự báo NEA 24 giờ / 4 ngày làm nguồn so sánh (2026-11-23)

- `rainfall.ingest.collect_nea_forecast --kafka` (cron phút 12 mỗi giờ; ngày hôm qua và hôm nay) → topic `fcst.nea`; backfill
  `--start/--end` (đã chạy 2026-08-25 → 11-23). Chuẩn hóa ở `rainfall.common.nea_forecast`.
- Bước `nea` của chu kỳ (`rainfall.streaming.streaming_fcst_nea`): bronze → silver → gold/fcst_nea_daily: lần phát hành muộn nhất
  trước 08:00 SGT (4 ngày, cùng mốc với cal-v1) hoặc 18:00 SGT (24h cho ngày mai — NEA có thêm ~10 giờ thông tin), ngày mục
  tiêu phủ ≥ 12 giờ, p_ge_1 ∈ {0, 1}. Chấm điểm trong `streaming_serve_score.py` (source `nea_4d`, `nea_24h`; trạm nhận
  vùng gần nhất); query `score_nea` chấm lại khi dự báo NEA đến sau nhãn. Postgres: `serving.nea_forecast`, điểm trong
  `serving.score`/`skill_rolling`.
- Kiểm chứng `ops/remote.sh py rainfall.verify.verify_nea --start 2026-08-25 --end 2026-11-22`: 6/6 PASS (gold 450 + 360 khóa,
  37 839 điểm khớp bản tính lại từ JSON thô). Kỹ năng 26/8–22/11 trên cùng khóa:

  | nguồn | hạn | NEA báo mưa | NEA đúng | Brier NEA | BSS NEA | Brier cal-v1 | BSS cal-v1 |
  |---|---|---|---|---|---|---|---|
  | nea_24h | 1 | 61 % | 62 % | 0,375 | −0,66 | 0,172 | 0,24 |
  | nea_4d | 1 | 77 % | 54 % | 0,461 | −1,04 | 0,172 | 0,24 |
  | nea_4d | 4 | 80 % | 52 % | 0,484 | −1,14 | 0,192 | 0,15 |

  Tỉ lệ ngày mưa ≥ 1 mm tại trạm là 33 %. NEA dự báo cho cả vùng/đảo ("có thể mưa giông ở đâu đó") nên báo mưa quá nhiều
  so với một trạm cụ thể; Brier của dự báo 0/1 kém hơn climatology. So sánh công bằng hơn (hiệu chỉnh mã NEA thành xác suất
  theo trạm) để dành cho 6.2.

## 9 Lịch sử NEA 2016–2026 cho lớp batch (6.1, 2026-11-23)

- Bronze NEA trên server đã đủ 2016-12-01 → 2026-11-22 (thiếu duy nhất 2019-03-12, đã tải bù; 28 ngày NEA không có dữ liệu,
  đánh dấu `_EMPTY`). Lớp batch gold trước đó chỉ có 2016-12 → 2017-04 và 2024-01 → nay; đã chạy `transform_obs_rain.py`
  theo từng năm (mỗi năm < 1 phút) → gold.obs_rain_daily 222 197 (trạm, ngày), 207 127 có nhãn hợp lệ.
- Sửa lỗi ghi Parquet của các script batch (`transform_obs_rain`, `transform_fcst_nwp`, `build_training_set`): DuckDB
  `COPY ... OVERWRITE_OR_IGNORE` chỉ ghi đè file cùng tên, nên file `part-{i}` thừa từ lần ghi trước (số luồng khác) còn lại
  và nhân đôi dòng — `verify_gold` bắt được 73 613 khóa giờ trùng. Nay ghi ra `<bảng>.tmp` rồi thay cả thư mục
  (`script_utils.swap_dir`); bảng 5 phút xóa file cũ của phân vùng trước khi ghi. `verify_gold` 49/49 PASS.
- `baseline.py --out data/reports/baseline_results.md --fig-dir data/reports/figures` trên server (`/app/docs` trong image
  chỉ đọc), rồi `scp -O` về `docs/`. Climatology dài hạn (2016-12 → 2025-09, 95 % ngày lịch) nay là mốc BSS.
- Chưa làm: mô hình live (`models/cal-v1-pooled`) vẫn dùng climatology ngắn lưu cùng mô hình; huấn luyện lại ở 6.2.
  Lịch sử met 1 phút từ 2017 (~760 nghìn request) chưa tải: cần API key data.gov.sg (~5 ngày) hoặc ~16 ngày không key.

## 10 Mô hình chạy song song và ngưỡng 10 / 25 mm (6.2, 2026-11-23)

- Thử nghiệm ở `docs/results/experiment_v2.md`: huấn luyện lại cho lợi nhỏ nhưng nhất quán; các feature mới chưa đáng triển khai.
- `train_model.py --train-end 2026-10-31 --clim-start 2016-12-01 --clim-name "clim-smooth (long)" --shadow` tạo bản
  `cal-v1-pooled-20261031-a94a2352`. Lệnh này ghi tên bản vào `models/cal-v1-pooled/SHADOW` và **không** đổi `CURRENT`.
  Mọi bản giờ có `heads` cho P(≥ 10 mm), P(≥ 25 mm), cùng feature và cùng scaler. `climatology.json` có thêm `monthly_ge`.
- `streaming_serve_score.py` đọc thêm danh sách bản trong `SHADOW`.
  - Mỗi bản ghi thêm hàng cho hạn 1–5 với `model_version` riêng, và được chấm điểm như mọi nguồn khác (`<bản>_parity`).
  - `brier_clim` của mọi nguồn vẫn tính theo climatology của `CURRENT`, để so được với nhau.
  - Cột mới (tự `ALTER TABLE ADD COLUMNS`, hàng cũ là NULL):
    - `forecast_out`: `p_ge_10`, `p_ge_25`;
    - `scores`: `y_ge_t`, `brier_t`, `p_clim_t`, `brier_clim_t`;
    - `skill_rolling`: `n_pos_t`, `brier_t`, `brier_clim_t`, `bss_t`.
  - Bản `CURRENT` cũ không có `heads`, nên `p_ge_10` và `p_ge_25` lấy từ bản song song. Nguồn `raw_*` dùng P = 1{dự báo ≥ t}.
- Áp lại các ngày đã qua (MERGE chỉ thêm hàng còn thiếu):
  ```
  streaming_serve_score.py --trigger available-now --serve-from 2026-11-01
  ```
  Lần chạy này thêm 10 545 dự báo.
- Kiểm chứng: `verify_model_versions.py --start 2026-11-01 --end 2026-11-21` cho 6/6 PASS (lệch so với numpy ≤ 3e-14);
  `verify_postgres` toàn bộ PASS.
  - Trên cùng khóa, BSS ≥ 1 mm theo hạn 1–5: bản cũ 0,132 / 0,149 / 0,151 / 0,077 / 0,056; bản mới 0,137 / 0,187 / 0,169 /
    0,090 / 0,092.
  - Mẫu mới có 3 tuần, nên **chưa đổi `CURRENT`**. Khi đủ khoảng 2–3 tháng điểm, so `skill_rolling` của hai nguồn rồi mới
    chuyển: ghi tên bản vào `CURRENT` và bỏ nó khỏi `SHADOW`.
  - Ngưỡng 10 / 25 mm trong 3 tuần (đầu mùa gió Đông Bắc) gần như không có kỹ năng (BSS 10 mm 0,02–0,05, 25 mm ≈ 0). Cần
    thêm dữ liệu trước khi dùng cho cảnh báo.

## 11 Selection `latest`, mô hình hạn 6–7, cụm trạm; bỏ analog và met (2026-11-24)

- **`latest` (Q2, chỉ để so sánh).**
  - `streaming_fcst_nwp.recompute_gold` tính cả hai selection. `parity` chỉ lấy bản ghi `prev_runs_visible`. `latest` lấy mọi bản ghi, kể cả Single Runs live.
  - Lịch sử live từ 2026-10-24 đã được replay lại (`replay_to_kafka.py --source fcst-live`, 2,5 triệu bản ghi).
  - Serve áp `CURRENT` (và shrink cho hạn 6–7) lên `latest`. Các nguồn điểm mới: `<CURRENT>_latest`, `raw_<m>_latest`.
- **Hạn 6–7 (`far` trong `model.json` của bản song song).**
  - Logistic trên các hàng hạn 6 của training_set, với feature logit(P_clim), trung bình log1p, tỷ lệ mô hình ≥ 1 mm, tháng và mưa quan trắc.
  - Đánh giá ngoài mẫu (train ≤ 2025-09): BSS 0,054, so với −0,023 của shrink w = 0,3.
  - Ở parity, hạn 6 chỉ có GEM và hạn 7 không có mô hình nào. Hàng loại này có `method = cal-far`, `confidence = low`.
- **Kiểm chứng: `verify_model_versions` toàn bộ PASS.**
  - `cal-far` được tính lại trên chính đầu vào của từng hàng `forecast_out`. Không so với training_set, vì `forecast_out` chỉ ghi một lần còn gold dự báo có thể bị sửa sau đó.
  - gold `latest` được tính lại từ silver trên 3 ngày: 504 khóa, lệch 0.
- **Cụm trạm:** `station_clusters.py` cho k = 3 (yêu cầu mỗi cụm ≥ 3 trạm). Chi tiết ở [station_clusters.md](../design/station_clusters.md); dữ liệu nằm ở `serving.station_cluster`.
- **Analog LSH:** chỉ là thử nghiệm, không đưa vào chu kỳ ([analog_lsh.md](../design/analog_lsh.md)).
- **Met:** ngừng dùng từ 2026-11-24 (producer `--no-met`, chu kỳ bỏ bước `met`, không đồng bộ sang Postgres). Dữ liệu cũ được giữ lại trên server.
- **Sự cố 2026-11-23:**
  - Từ khoảng 18:30 UTC, server mất mạng (DNS và Tailscale) suốt nhiều giờ, cho tới khi khởi động lại lúc 03:28 UTC ngày 24.
  - Chu kỳ dài đang chạy bị cắt ngang. Sau khi máy lên, cron chạy tiếp từ checkpoint, không mất dữ liệu.

## 12 Tổ chức lại codebase (2026-11-24)

- **Cấu trúc mới.**
  - `scripts/` (khoảng 50 file phẳng) → package `src/rainfall/{common,ingest,streaming,batch,model,serving,verify,tools}`. Giữ nguyên tên file và dùng `git mv` để giữ lịch sử.
  - `ops/` gồm `remote.sh`, `spark-submit-*.sh`, `docker/`. Thêm `tests/` (pytest), `pyproject.toml` (ruff, pytest), `.gitattributes` (LF), `Makefile`, `README.md`, `docs/design/architecture.md`, `web/` (chỗ cho Next.js).
- **Import và lệnh chạy.**
  - Import bình thường, không còn `sys.path.insert` hay `load_script`.
  - `ROOT` lấy từ `rainfall.common.paths` (biến `RF_ROOT`; image đặt `/app`).
  - Chạy bằng `python -m rainfall.<nhóm>.<module>`. `ops/remote.sh py` nhận tên module, hoặc tên file cũ `scripts/x.py`.
  - Image đặt `PYTHONPATH=/app/src`. Job Spark chạy bằng `SPARK_APP=/app/src/rainfall/streaming/<job>.py /app/ops/spark-submit-obs-rain.sh`.
  - Cron, `docker-compose.yml` (producer, alert) đã cập nhật; `build` tạo lại cả `rf-alert`.
- **Gom phần lặp.**
  - Hằng số đưa về `common/config.py`: `MODELS`, `LEADS`, `SGT`/`UTC`, `SHRINK_*`, `THRESHOLDS`, `ROLL_DAYS`, `NEA_CUTOFF_H`.
  - `verify/_check.py` (`Checker`) dùng chung cho 8 script verify.
  - `streaming_serve_score` (khoảng 520 dòng) tách thành `serve_model` (`ModelSet`: CURRENT + SHADOW, climatology, biểu thức SQL), `serve_forecast` (Q1) và `serve_scoring` (Q2). Thân hàm được chuyển nguyên văn.
- **Xóa code met** (dữ liệu giữ lại trên server).
- **Lỗi tìm ra trong lúc làm:**
  - `verify_serving` đếm điểm theo nguồn bằng vòng lặp O(n²), treo khi có khoảng 165 nghìn điểm. Đã sửa bằng `Counter`.
  - `verify_model_versions` so bản song song với training_set: sai khi gold dự báo bị sửa sau khi `forecast_out` đã ghi (bảng này chỉ ghi một lần). Nay tính lại từ chính đầu vào của hàng; phần so với training_set chỉ in ra để tham khảo.
- **Kiểm chứng trên server.** Chu kỳ cron `ok`; producer, alert, sync chạy bằng module mới.
  - Các script đều PASS: `verify_gold` 49/49, `verify_streaming_vs_gold` 13/13, `verify_serving` 10/10, `verify_model_versions` 9/9, `verify_nea` 6/6, `verify_postgres`, `verify_qc`, `verify_alerts`.
  - Code `serve`/`score` sau khi tách được chạy lại từ đầu vào một thư mục thử. Kết quả trùng production trên 125 297 hàng có cùng đầu vào (Δp = 0). `verify_serving` và `verify_model_versions` trên thư mục thử đều PASS.
  - Local: `pytest` 26 test (khoảng 10 s), `ruff check` sạch.
- **Sự cố khi tổ chức lại (2026-11-24 04:45–04:52 UTC).**
  - `ruff --fix` (luật UP017) đổi `timezone.utc` thành `datetime.UTC`, nhưng `datetime.UTC` chỉ có từ Python 3.11, còn image Spark chạy Python 3.10. Kết quả là chu kỳ Spark lỗi ngay khi import.
  - Đã đổi lại thành `timezone.utc` và đặt `target-version = "py310"` cho ruff. Mất một chu kỳ, không mất dữ liệu.
  - Bài học: sau mỗi lần build phải chạy thử một chu kỳ thật. Chu kỳ rỗng (không có lô mới) vẫn import đủ mọi module.

## 13 Đổi bản chính sang cal-v1-pooled-20261031-a94a2352 (2026-11-24)

- **Đổi bản.** `CURRENT` = bản huấn luyện tới 2026-10 với climatology dài hạn. Bản này có `heads` 10/25 mm và `far` cho hạn 6–7. `SHADOW` = bản cũ `cal-v1-pooled-20250930-9349ec3e`. File cũ được lưu lại thành `*.bak-20261124`.
- **Thay đổi ở `serve_forecast`.** CURRENT giờ cũng dùng `far` cho hạn 6–7 khi có ít nhất 1 mô hình, `method = cal-far`. Shrink chỉ còn dùng khi không có mô hình nào.
- **Tham chiếu BSS.** Từ thời điểm đổi, tham chiếu BSS (`brier_clim`) của các điểm mới tính theo climatology dài hạn của bản mới. Các điểm đã chấm giữ nguyên tham chiếu cũ cho đến khi được chấm lại.
- **Áp lại từ 2026-10-24.** Thêm 24 753 dự báo `latest` của CURRENT. `verify_model_versions` 9/9 PASS: CURRENT hạn 1–5 và hạn 6–7 khớp numpy, lệch 2e-16.
- **So sánh trên cùng khóa (11/2026):**

  | Hạn | 1 | 2 | 3 | 4 | 5 |
  |---|---|---|---|---|---|
  | BSS CURRENT | 0,116 | 0,151 | 0,114 | 0,057 | 0,073 |
  | BSS bản cũ | 0,105 | 0,127 | 0,096 | 0,049 | 0,052 |

## 14 Lớp dữ liệu cho web (2026-11-24)

- **Mưa 5 phút và theo giờ.** `serving.obs_5min` giữ 7 ngày, `serving.obs_hourly` giữ 90 ngày.
  - Đồng bộ kiểu cửa sổ trượt (`sync_postgres.WINDOW`): mỗi lần đọc lại 2 ngày gần nhất, upsert, xóa dòng quá hạn giữ.
  - `hour_start_sgt` là giờ SGT lưu dạng timestamptz "UTC".
- **Mưa mới nhất theo trạm.** `serving.obs_latest`: `rf-alert` ghi mỗi 30 giây, gồm mưa 5 phút, 1 / 3 / 24 giờ và từ 00:00 SGT (lớp `Latest`).
  - Khi khởi động, `rf-alert` đọc lại 27 giờ của `obs.rain` (trước đây 3 giờ).
  - Lần khởi động đầu đã bắt được 3 cảnh báo `very_heavy` / `heavy` bị lỡ ngày 23/11, ghi đúng trạng thái `late`.
- **Thống kê lịch sử.** `batch.build_history_stats` (cron hằng ngày 22:30 UTC) → `history_station_month` (7 514 dòng) và `history_island_day` (3 477 ngày, 2016-12 → nay). Đồng bộ qua `sync_postgres.PARQUET`: chỉ chép lại khi file đổi.
- **View cho web.** `sql/web.sql` (schema `web`):
  - các view `forecast_current`, `island_forecast`, `alert_recent`, `station_month_clim`, `ops_cycles`, `ops_freshness`;
  - các materialized view `reliability`, `skill_summary`, làm mới cuối mỗi lần đồng bộ;
  - bảng `serving.model_registry` (CURRENT / SHADOW).
- **Thời gian đồng bộ** tăng từ khoảng 1 s lên khoảng 25 s, chủ yếu do làm mới materialized view và upsert bảng cửa sổ.
- **Kiểm chứng.**
  - `verify_postgres` 43/43. Nay so với đúng phiên bản Delta đã đồng bộ, vì chu kỳ cron có thể ghi phiên bản mới ngay sau đó.
  - `verify_web_views` 6/6: tính lại độc lập bằng DuckDB từ Delta / Parquet.
  - pytest 29.

## 15 Dự báo trên web dùng selection `latest`; `parity` live bị thiếu dữ liệu (2026-11-24)

- **Phát hiện khi làm web.** `parity` của CURRENT dừng ở lần phát hành 2026-11-21. Bản ghi Single Runs live vào silver với `prev_runs_visible = false`, nên không bao giờ vào `parity`. Dữ liệu `parity` chỉ có khi chạy backfill Open-Meteo Previous Runs bằng tay (như mục 4.4 trước đây). Kết quả là dự báo hiệu chỉnh `parity` live trễ dần.
- **Quyết định.** Web hiển thị CURRENT áp lên `latest` (`web.forecast_current`). Trên cùng khóa (25/10 → 22/11), `latest` có BSS bằng hoặc tốt hơn `parity` ở 4/6 hạn:

  | Hạn | 1 | 2 | 3 | 4 | 5 | 6 |
  |---|---|---|---|---|---|---|
  | `parity` | 0,163 | 0,164 | 0,124 | 0,106 | 0,092 | 0,053 |
  | `latest` | 0,177 | 0,186 | 0,111 | 0,133 | 0,110 | 0,044 |

  Trang độ tin cậy so mọi nguồn trên cùng giai đoạn với dự báo web.
- **Còn mở.** Để `parity` live chạy lại (cần cho các lần huấn luyện sau và cho so sánh), phải thu Previous Runs định kỳ, ví dụ cron hằng ngày `ingest.backfill_openmeteo_previous_runs` cho vài ngày gần nhất rồi replay `fcst`. Việc này chưa làm.

## 16 Web Next.js (2026-11-24)

- **Ứng dụng.** `web/`: Next.js 15, next-intl Việt / Anh, `pg` (rf_reader), MapLibre 6, uPlot. Có 7 trang công khai và 3 trang `/admin` (Basic Auth). Chi tiết ở `web/README.md`.
- **Chạy trên server.** Container `rf-web` ở `127.0.0.1:3100`, khoảng 80 MB RAM khi rảnh (giới hạn 256 MB). Build bằng `ops/remote.sh build-web`, có giữ khóa chu kỳ.
  - `RF_WEB_ADMIN_PASSWORD` được sinh ngẫu nhiên vào `.env` của server.
  - Tailscale: cổng 10000, cần `sudo tailscale serve` (443 = Kuma, 8443 = Grafana).
- **Kiểm chứng.**
  - `npm run test:data` 6/6: số liệu của web khớp SQL độc lập.
  - e2e Playwright 18/18 trên bản thật ở server: 7 trang × 2 ngôn ngữ, 404, `/admin` 401 / 200, `/api/health`.
  - `verify_web_views` 6/6, typecheck và eslint sạch.
- **Lỗi gặp trong lúc làm.**
  - Alias `"@"` của Vitest khớp cả `@vitest/…`. Vitest vẫn không chạy được trên Node 24 / Windows, nên test số liệu chuyển sang Playwright runner.
  - Matcher của middleware viết `\.` trong chuỗi JS (cần `\.`), làm `/admin` không được bảo vệ khi chạy dev. Đã sửa trước khi deploy, và e2e có kiểm 401.
  - `next build` trong Docker cố render sẵn trang có `generateStaticParams` mà không có database. Đã bỏ: các trang render theo request.

## 17 Cron làm mới Previous Runs để `parity` live chạy lại (2026-11-24)

- **Vấn đề (mục 15).** Bản ghi Single Runs live không vào `parity`, nên `parity` của CURRENT đứng ở lần phát hành 2026-11-21.
- **Cách làm.** Module mới `rainfall.ingest.refresh_previous_runs`, cron hằng ngày lúc 00:20 UTC (sau mốc phát hành 08:00 SGT):
  1. `backfill_openmeteo_previous_runs --refresh-from (hôm nay − 3) --end (hôm nay + 8)` tải lại các tháng giao với khoảng đó và ghi đè bronze `fcst_nwp` (5 mô hình × 24 ô, khoảng 25–50 request).
  2. `replay_to_kafka --source fcst` cùng khoảng ngày. Chu kỳ Spark kế tiếp đánh dấu `prev_runs_visible`, tính lại gold `parity` và áp mô hình cho các ngày phát hành bị chạm.
- **Không lộ thông tin tương lai.** API Previous Runs trả cả giá trị `previous_dayN` cho giờ hiệu lực ở tương lai, kể cả khi lần chạy mô hình tương ứng chưa có (API điền từ lần chạy mới hơn).
  - `normalize` giờ bỏ mọi bản ghi có `issue_time` sau lúc tải. Lần làm mới sau sẽ lấy chúng khi `issue_time` đã qua.
  - Dữ liệu lịch sử (giờ hiệu lực đã qua) không bị ảnh hưởng. Có test `tests/test_previous_runs_future.py`.
- **`--end` được phép ở tương lai**, và có thêm `--refresh-from` để tải lại chunk đã có.
- **Chạy bù lần đầu** từ 2026-11-18 → 2026-12-02: 48 chunk, 0 lỗi, 222 925 bản ghi `fcst.nwp`.

## 18 Blog: bài tự động và trình soạn bài (2026-11-25)

- **Dữ liệu.** Bảng `blog.post` (`sql/blog.sql`, `sync_postgres` chạy cùng `web.sql`). Role mới `rf_blog` (`ops/remote.sh pg-blog-setup`, `RF_PG_BLOG_DSN`) chỉ đọc / ghi bảng này. Web vẫn đọc mọi thứ khác bằng `rf_reader`.
- **Bài tự động** (`rainfall.batch.build_blog_posts`, cron 22:45 UTC sau `build_history_stats`). Song ngữ, viết theo khuôn mẫu:
  - tổng kết tuần (8 tuần gần nhất): so cùng kỳ các năm, ngày và trạm mưa nhiều nhất, BSS hạn 1 ngày của CURRENT;
  - tổng kết tháng (6 tháng): xếp hạng so với cùng tháng các năm, đợt khô dài nhất;
  - ngày mưa lớn diện rộng (cảnh báo ở ≥ 10 trạm): diễn biến theo giờ, bản đồ lượng mưa cả ngày.
  - Upsert theo slug; bài đã sửa tay (`edited`) không bị ghi đè. Lần chạy đầu: 24 bài (7 tuần, 6 tháng, 11 ngày mưa lớn).
- **Web.**
  - `/blog` (lọc theo loại, phân trang), `/blog/[slug]` (biểu đồ theo loại + Markdown), RSS `/api/rss?lang=vi|en`, khối "Bài viết mới" trên trang chủ.
  - Trình soạn `/admin/posts`: song ngữ, thanh công cụ Markdown, xem trước song song, nháp / đăng / hẹn ngày đăng, xóa.
  - Markdown hiển thị bằng `react-markdown` + `remark-gfm`, không cho HTML thô.
  - Server Action tự kiểm Basic Auth (`requireAdmin`), vì action gọi được từ mọi đường dẫn chứ không riêng `/admin`.
- **Kiểm thử.** e2e 26/26, gồm trọn vòng trình soạn (tạo nháp → nháp không công khai → đăng → hiện trên `/blog` → xóa) và RSS.

## 19. Khôi phục sau sự cố server (2026-11-27)

Server treo cứng 12:33 UTC 26/11 → 10:33 UTC 27/11 (nhật ký dừng đột ngột, không OOM, không tắt máy).
- `rainfall.ingest.recover_gap`: khoảng mất = chu kỳ ok cuối − 1 giờ → hiện tại; tải lại mưa NEA của các ngày SGT đó vào
  `data/recover/<mốc>/` (không đụng bronze lịch sử), replay `obs.rain`, rồi `refresh_previous_runs --back N`. Dự báo NEA
  của khoảng mất không lấy lại được.
- Cron khởi động lại server 04:00 và 16:00 UTC (chờ khóa chu kỳ tối đa 30 phút; log `data/logs/reboot.log`, ghi stderr và mã lỗi
  nếu thất bại). Lệnh reboot là script root `/usr/local/sbin/reboot-co-bao.sh` (tự báo Telegram trước khi reboot và khi lỗi);
  sudoers chỉ cho đúng lệnh này, không tham số: `thanhtan ALL=(root) NOPASSWD: /usr/local/sbin/reboot-co-bao.sh ""`. Luật cũ
  `/etc/sudoers.d/rf-reboot` (systemctl reboot) đã xóa, không tạo lại.
- Watchdog phần cứng đã bật trên server: `iTCO_wdt`, `RuntimeWatchdogSec=60`, `RebootWatchdogSec=5min`, `kernel.panic=10`
  → kernel treo hoặc panic thì máy tự khởi động lại, rồi cron `@reboot` nạp bù.
- Cron `@reboot` (chờ 240 s) tự chạy `recover_gap` (bỏ qua nếu chu kỳ ok cuối cách < 45 phút, như sau reboot theo lịch); `ops/remote.sh recover`, `reset` (tạo lại container), `reset --reboot`.
- `alert_heavy_rain`: `obs_latest` chỉ ghi khi `event_time` không cũ hơn → replay không đè mưa hiện tại.
- Đã nạp bù 26–27/11: 26/11 đủ 24 giờ (86/88 trạm có nhãn hợp lệ), 27/11 đủ đến hiện tại; 2.109 dự báo phát hành 27/11.

## 20. Web: tính năng theo weather.gov / WMO / AccuWeather (2026-11-28)

- Trang trạm: dải 7 ngày kiểu NWS (biểu tượng, % mưa, nhãn chữ; ô cảnh báo đứng đầu khi trạm đang có cảnh báo), dự báo
  chi tiết bằng lời (so với khí hậu `p_clim`), câu tóm tắt mưa hôm nay (đợt mưa gộp chỗ ngắt ≤ 30 phút), tab Khí hậu
  (12 tháng: mưa TB, ngày mưa, ngày ≥ 25 mm, ngày kỷ lục; tháng này so với TB), nút Ghim, tải CSV.
- Trang Dự báo: dải 7 ngày và dự báo chi tiết toàn đảo, thẻ nhận định mới nhất, bảng trạm × ngày, CSV.
- Trang chủ: ô tìm khu vực (danh sách chọn khi nhiều trạm khớp), khối "Trạm của tôi" (tối đa 3 trạm, localStorage,
  `/api/my`).
- `/api/csv?type=forecast|daily|5min&station=…`.
- Blog: loại `outlook` (nhận định dự báo hằng ngày, kiểu Area Forecast Discussion), `build_blog_posts --only outlook`,
  cron 02:10 UTC; không lẫn vào "Tất cả" / bài mới ở trang chủ / RSS, chỉ hiện khi lọc loại này. `sql/blog.sql` thay
  ràng buộc `post_kind_check`.
- Nhãn chữ dùng chung ngưỡng giữa web (`lib/narrative.ts`) và Python (`build_blog_posts.category`).

## 21. Bài viết dễ hiểu và dự báo theo vùng (2026-11-29)

**Bài viết (giai đoạn A).**
- Mỗi bài tự động có 2–3 câu "Tóm lại" bằng lời thường, lưu ở `summary_*` và hiện thành khung nổi bật đầu bài.
- Xác suất được diễn đạt bằng lời, cùng ngưỡng ở Python (`chance_word`) và web (`chanceWord`): < 20 % ít khả năng · 20–40 % có thể · 40–70 % khá chắc · ≥ 70 % gần như chắc chắn.
- Bỏ thuật ngữ: "khí hậu" → "mọi năm", "mô hình thô" → "các mô hình thời tiết", "độ tin cậy thấp" → "khó đoán trước". BSS được giải thích bằng lời.
- Ô "Đọc số liệu thế nào?" (`components/HowToRead.tsx`) có ở cuối các bài tự động và trên trang Dự báo.
- Tóm tắt của 3 bài viết tay được viết lại trực tiếp trên DB.

**Dự báo theo vùng `cal-region` (giai đoạn B).** Dự báo xác suất có mưa ≥ 1 / 10 / 25 mm ở *ít nhất một trạm* trong mỗi vùng Bắc / Nam / Đông / Tây / Trung tâm, hạn 1–5.
- Mô hình (`rainfall.model.region_model`): logistic trên feature gộp của trạm trong vùng (trung bình và lớn nhất log1p mưa của từng mô hình, tỷ lệ ≥ 1 / 10 mm, tháng, mưa quan trắc, hạn, vùng).
- Backtest: train ≤ 31/5/2026, test 1/6–21/11/2026, so với tần suất theo (vùng, tháng):

| Ngưỡng | BSS vùng | BSS trạm (cùng kiểu feature) | Vùng, hạn 1 → 5 |
|---|---|---|---|
| ≥ 1 mm | +0,292 | +0,203 | 0,33 → 0,24 |
| ≥ 10 mm | +0,225 | +0,095 | 0,27 → 0,17 |
| ≥ 25 mm | +0,114 | +0,028 | 0,15 → 0,07 |

- Đạt tiêu chí của kế hoạch (BSS vùng ở 25 mm, hạn 1–3, cao hơn mức trạm ≥ 0,05). Bản lưu `cal-region-all-2e450618` huấn luyện trên mọi ngày có nhãn (`--final`).
- Chạy hằng ngày: cron 03:05 UTC `rainfall.serving.region_forecast` → `serving.forecast_region`. Bài nhận định dời sang 03:10 UTC; phần "Tóm lại" nhắc vùng có P(≥ 25 mm) ≥ 35 % ở hạn 1–3.
- Web: bảng vùng × ngày trên trang Dự báo (`components/RegionTable.tsx`), chọn được mức mưa.

**Sửa lỗi: dự báo trên web bị trễ.**
- Từ 28/11, bước áp mô hình cho `selection = 'latest'` không ghi ra hàng nào (0 dự báo mới), dù `gold.fcst_nwp_daily` latest đã đủ. Nguyên nhân chưa rõ.
- Trong khi đó `parity` vẫn có dự báo đến 29/11.
- Biện pháp tạm: `web.forecast_current`, bài nhận định và `region_forecast` lấy ngày phát hành mới nhất trên cả hai bản, ưu tiên `latest` khi cùng ngày.

## 22. Hiệu chỉnh theo mùa và theo dõi sức khỏe mô hình (2026-11-29)

**Thí nghiệm hiệu chỉnh lại** (`rainfall.model.experiment_recal`).
- Chia dữ liệu: mô hình học trên ≤ 31/3/2025; học hiệu chỉnh trên 4/2025–3/2026; kiểm tra từ 4/2026 (90 350 hàng).
- So ba cách: không hiệu chỉnh, Platt chung, Platt theo mùa gió (NE 12–3, SW 6–9, giao mùa 4–5 và 10–11).

| Ngưỡng | ECE gốc → chung → mùa | BSS gốc → chung → mùa |
|---|---|---|
| ≥ 1 mm | 0,085 → 0,048 → 0,045 | +0,161 → +0,183 → +0,178 |
| ≥ 10 mm | 0,042 → 0,051 → 0,045 | +0,087 → +0,080 → +0,083 |
| ≥ 25 mm | 0,020 → 0,019 → 0,014 | +0,038 → +0,040 → +0,042 |

**Kết luận: không đưa vào serving.**
- Theo mùa không hơn Platt chung.
- Ở 10 mm, hiệu chỉnh làm BSS giảm.
- Phần lợi ở 1 mm chủ yếu do mô hình thí nghiệm học từ dữ liệu cũ (≤ 3/2025). Bản chính học đến 31/10/2026, nên lợi ích khi áp lên bản chính nhỏ hơn.
- Đoạn kiểm tra chưa có mùa Đông Bắc. Xét lại khi huấn luyện cal-v2 (giai đoạn D).

**Theo dõi.**
- `web.model_health` tính trực tiếp từ `serving.score`, nên không cần cron: ECE 30 ngày theo ngưỡng và số ngày BSS âm liên tiếp của `<CURRENT>_latest` / `_parity`.
- `/admin/models` hiện bảng này. Cảnh báo khi ECE > 0,05 hoặc BSS âm ≥ 14 ngày liền.
- Lúc bật lên, cảnh báo xuất hiện ngay: 30 ngày tới 28/11 dự báo trung bình quá cao (P ≥ 1 mm 58 % so với thực tế 52 %; ≥ 10 mm 32 % so với 22 %; ≥ 25 mm 17 % so với 10 %). Điều này khớp với tháng 11/2026 khô hơn trung bình 27 %. Theo dõi tiếp và xử lý bằng huấn luyện lại, không vá bằng hiệu chỉnh.

## 23. Sửa lỗi `latest` bị kẹt và đính chính (2026-11-29)

- Nguyên nhân (xác nhận bằng giờ batch trong cycle.log): serve() chỉ chạy khi `gold.fcst_nwp_daily` đổi và bỏ qua khi quan trắc chưa tới giờ cắt 23:50Z; 9 batch chạm 29/11 đều chạy 07:18–22:18Z ngày 28. Sửa: `catch_up()` mỗi chu kỳ; chu kỳ 05:30Z đã tự bù `latest 2026-11-26`.
- Dự báo `latest` 26, 28, 29/11 được ghi MUỘN (xem `created_time`), vẫn nằm trong điểm `_latest`.
- Sự cố tự gây: áp `web.sql` bằng superuser làm đổi owner các view; sync lỗi quyền một lần (chu kỳ 05:15Z). Đã trả về rf_writer; `model_health` thêm vào DROP VIEW. Áp SQL bằng rf_writer, không dùng superuser.
- Đính chính mục 21: BSS vùng và trạm khác mốc tham chiếu và tần suất nền, không so trực tiếp được; số đáng tin là BSS vùng so với khí hậu của vùng. `--final` huấn luyện cả đoạn test nên bản lưu không còn đoạn test độc lập.
- Đính chính mục 22: "do tháng 11 khô" là giả thuyết, chưa kiểm.
- Previous Runs (kiểm 1 điểm, 3 ngày, hạn 1/3/5): RH, điểm sương, mây, áp suất có ở 5 mô hình (AIFS không có ở 3/2024); CAPE chỉ GFS, GEM; 850/700 hPa lỗi 400.
