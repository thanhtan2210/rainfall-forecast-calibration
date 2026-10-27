# Hạ tầng streaming tối thiểu

Phạm vi: Kafka một broker (KRaft) và Spark Structured Streaming `local[2]` có Delta Lake, đủ để chạy luồng NEA rainfall
(`obs.rain`) từ producer tới bảng ngày SGT, theo `docs/data_flows.md`. Chưa làm: ghép dự báo với quan trắc trong streaming,
chấm điểm liên tục, bản đồ, LightGBM. Thiết kế nhẹ vì máy dùng chung (16 GB RAM, thường chỉ trống 4–5 GB).

## 1. Thành phần và phiên bản (ghim)

| Thành phần | Phiên bản | Ghi chú |
|---|---|---|
| Kafka | `apache/kafka:3.8.0` | 1 broker, KRaft (broker + controller cùng nhóm), không ZooKeeper, không Kafka UI. `KAFKA_HEAP_OPTS=-Xmx512m -Xms256m`, giới hạn container 1 GB |
| Spark | `apache/spark:3.5.3-scala2.12-java17-python3-ubuntu` | một container, `local[2]`, `spark.driver.memory=1536m`, giới hạn container 2300 MB |
| Delta Lake | `io.delta:delta-spark_2.12:3.2.1` | dòng 3.2.x dành cho Spark 3.5.x |
| Kafka connector | `org.apache.spark:spark-sql-kafka-0-10_2.12:3.5.3` | trùng phiên bản Spark và Scala 2.12 |
| Python (host) | `confluent-kafka`, `deltalake`, `duckdb` | producer, script kiểm chứng (`requirements.txt`) |

Ba phiên bản Spark ↔ delta-spark ↔ connector phải cùng họ: Spark 3.5.x đi với delta-spark 3.2.x (Delta 3.2 cần Spark 3.5)
và connector có cùng `3.5.3` và hậu tố Scala `_2.12`. Đổi một thứ thì kiểm lại hai thứ kia. Jar tải bằng `--packages` ở lần
chạy đầu (cần mạng), lưu trong volume `spark-ivy` nên các lần sau không tải lại. Phiên bản ghi một chỗ ở
`scripts/spark-submit-obs-rain.sh` và `docker-compose.yml`.

Bảng Delta nằm ở `data/delta/` trên máy host (bind mount vào `/data/delta`):
`bronze/obs_rain`, `silver/obs_rain_5min`, `silver/obs_rain_hourly`, `gold/obs_rain_daily`, và `_checkpoints/obs_rain`.
Dữ liệu Kafka nằm trong volume Docker `kafka-data` (không nằm trong thư mục repo). `data/` bị gitignore.

## 2. Vì sao `local[2]` và cách chuyển sang cluster

Máy chỉ cấp cho WSL2 3,5 GB (`%UserProfile%\.wslconfig`: `memory=3584MB`, `processors=2`). Một cụm master + worker cần thêm
hai JVM và một executor riêng (mỗi JVM tối thiểu vài trăm MB) mà workload này nhỏ (~26 nghìn bản ghi/ngày ở live, ~750 nghìn
cho một tháng replay), nên chạy driver và executor trong **một** JVM với hai luồng (`local[2]`) tiết kiệm bộ nhớ và không đổi
code. Hai luồng là đủ vì chỉ có hai nhiệm vụ song song (đọc Kafka và MERGE); nhiều hơn chỉ tranh CPU với WSL2 (2 vCPU).

Chuyển sang cluster chỉ cần đổi `--master`: dựng thêm dịch vụ `spark-master` (`apache/spark` với
`/opt/spark/sbin/start-master.sh`, cổng 7077) và `spark-worker`, rồi chạy:

```powershell
docker compose exec -e SPARK_MASTER=spark://spark-master:7077 -d spark /app/spark-submit-obs-rain.sh
```

Script đọc biến `SPARK_MASTER` (mặc định `local[2]`) và truyền cho `--master`; không cần sửa `streaming_obs_rain.py`. Khi chạy
cluster cần thêm `--conf spark.executor.memory=...` và đường dẫn `/data/delta` phải thấy được từ worker (cùng volume).

## 3. Khởi động, dừng, kiểm tra

Một lần: `%UserProfile%\.wslconfig` đã được tạo (`[wsl2] memory=3584MB, processors=2`). Để áp dụng chạy `wsl --shutdown`
trong PowerShell khi Docker Desktop đang tắt (lệnh này tắt MỌI bản phân phối WSL, nên chỉ chạy khi không có việc quan trọng
trong WSL), rồi bật Docker Desktop (backend WSL2).

```powershell
# từ gốc repo
docker compose up -d                                   # kéo image lần đầu ~1 GB
docker compose ps                                      # kafka phải ở trạng thái healthy
.venv\Scripts\python scripts\create_topics.py          # tạo / cập nhật 4 topic, chạy lại được

# job streaming (nền); --trigger available-now = xử lý hết dữ liệu đang có rồi thoát
docker compose exec -d spark /app/spark-submit-obs-rain.sh --trigger "10 seconds"
docker compose logs --tail 20 kafka
docker compose exec spark sh -c "ps aux | grep -c [s]park-submit"   # job còn chạy?

# kiểm tra
.venv\Scripts\python scripts\create_topics.py --describe
docker stats --no-stream
docker compose exec kafka /opt/kafka/bin/kafka-get-offsets.sh --bootstrap-server localhost:19092 --topic obs.rain

# dừng (giữ dữ liệu); xóa hẳn dữ liệu Kafka: thêm -v
docker compose down
```

Xem tiến trình job: chạy ở foreground `docker compose exec spark /app/spark-submit-obs-rain.sh --trigger available-now`
(mỗi micro-batch in `[batch N] … bản ghi → silver … khóa`). Chạy lại từ đầu: thêm `--reset` (xóa checkpoint và bốn bảng Delta).

## 4. Topic

Tạo bằng `scripts/create_topics.py` (chạy lại nhiều lần được: chỉ tạo topic thiếu, cập nhật cấu hình topic đã có).

| Topic | Key | Partition | Cleanup |
|---|---|---|---|
| `obs.rain` | `station_id` | 3 | delete, 7 ngày |
| `ref.stations` | `station_id` | 1 | compact |
| `fcst.nwp` | `cell_id` | 3 | delete, 30 ngày |
| `fcst.nwp.runs` | `model` | 1 | compact |

Timestamp của message **không** đặt theo `event_time`: retention tính theo timestamp message, nên dữ liệu lịch sử replay phải
mang giờ gửi, nếu không broker xóa ngay khi quá hạn.

## 5. Producer

| Script | Việc |
|---|---|
| `scripts/produce_nea_live.py` | poll trang 1 của `date=<hôm nay SGT>` mỗi 60 s (30 phút đầu sau 00:00 SGT thêm ngày hôm qua), chỉ gửi bản ghi mới/đổi giá trị vào `obs.rain`; trạm vào `ref.stations` khi lần đầu thấy trong ngày hoặc đổi. `--once`, `--dry-run`, `--save-raw` |
| `scripts/collect_openmeteo_live.py --kafka` | như trước (bronze Parquet) và gửi cùng message vào `fcst.nwp` (key `cell_id`), thêm một bản ghi `fcst.nwp.runs` (key `model`). Đánh dấu đã gửi ở `data/live/kafka_sent/`; Kafka tắt thì chỉ cảnh báo và gửi bù ở lượt sau (cửa sổ 48 giờ). Task Scheduler hiện **chưa** có `--kafka` |
| `scripts/replay_to_kafka.py` | đọc bronze Parquet gửi lại vào cùng topic theo thứ tự `event_time`; `--source ref obs fcst fcst-live runs`, `--start/--end`, `--speed N` (N× thời gian thực) hoặc `--max-rate`, mặc định nhanh nhất |

Live và replay dùng cùng hàm dựng message (`scripts/kafka_common.py`) và cùng quy ước schema; chỉ khác `ingest_time` và
`producer_mode`. `verify_streaming_vs_gold.py --check-normalize <ngày>` kiểm hàm chuẩn hóa live cho cùng kết quả với hàm chuẩn
hóa của backfill (đạt trên ngày 2026-09-15: 24 832 bản ghi giống hệt).

Bật `--kafka` cho Task Scheduler (khi stack Kafka chạy thường xuyên):

```powershell
$t = Get-ScheduledTask -TaskName RainfallForecast-OpenMeteoLive
$t.Actions[0].Arguments += ' --kafka'
Set-ScheduledTask -TaskName RainfallForecast-OpenMeteoLive -Action $t.Actions[0]
```

## 6. Job Spark `scripts/streaming_obs_rain.py`

```
Kafka obs.rain → from_json (event_time từ bản ghi) → withWatermark(2 giờ) → dropDuplicatesWithinWatermark(station_id, event_time)
  → foreachBatch:
      1. append bronze.obs_rain (kèm topic/partition/offset/timestamp), partition event_date_sgt
      2. MERGE silver.obs_rain_5min ON (station_id, event_time): thêm mới; đổi giá trị → revision_count + 1
      3. khóa bị chạm → tính lại từ silver 5 phút → MERGE silver.obs_rain_hourly (station_id, hour_start_sgt)
         và gold.obs_rain_daily (station_id, day_sgt), is_label_valid = n_readings ≥ 274
```

- Event time lấy từ bản ghi; ngày/giờ SGT tính theo đầu khoảng (`event_time − interval_s`), cùng quy ước với batch.
- Watermark chỉ giới hạn state của bước dedup; tính đúng dựa vào MERGE idempotent và tính lại toàn bộ khóa bị chạm, nên
  replay chạy chồng với live, hay gửi lại nhiều lần, đều cho cùng kết quả.
- Giới hạn của bước này: `is_final` luôn false (job chốt 06:00 SGT D+1 chưa làm); bronze ghi at-least-once (một micro-batch
  được thử lại có thể ghi hai lần vào bronze, silver/gold không bị ảnh hưởng nhờ MERGE); `ref.stations` mới chỉ có
  producer, chưa có job dựng `silver.ref_stations`; chưa có `qc_stuck`.

## 7. Kiểm chứng streaming = batch

Quy trình (xem kết quả ở mục 8):

```powershell
docker compose exec spark /app/spark-submit-obs-rain.sh --reset --trigger available-now   # tạo bảng rỗng; hoặc để job chạy nền
.venv\Scripts\python scripts\replay_to_kafka.py --source obs --start 2026-09-01 --end 2026-10-01
docker compose exec spark /app/spark-submit-obs-rain.sh --trigger available-now
.venv\Scripts\python scripts\verify_streaming_vs_gold.py --start 2026-09-01 --end 2026-09-30
```

`--end 2026-10-01` vì mốc 24:00 SGT của ngày 30/9 nằm ở phân vùng bronze ngày 1/10. Script so từng (trạm, ngày): cùng tập khóa,
`|Δ rain_mm| < 0,01`, cùng `n_readings`, cùng `is_label_valid`; kèm silver 5 phút (không trùng khóa, cùng số dòng) và silver giờ.

## 8. Kết quả kiểm chứng và tài nguyên

(Điền sau khi chạy.)
