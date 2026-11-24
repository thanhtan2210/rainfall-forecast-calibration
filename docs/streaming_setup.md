# Hạ tầng streaming tối thiểu

Phạm vi: Kafka một broker (KRaft) và Spark Structured Streaming `local[2]` có Delta Lake, đủ để chạy luồng NEA rainfall
(`obs.rain`) từ producer tới bảng ngày SGT và luồng dự báo (`fcst.nwp`) tới `gold.fcst_nwp_daily` (mục 9), áp mô hình đã
lưu `cal-v1-pooled` → `gold.forecast_out`, chấm điểm liên tục → `gold.scores`, `gold.skill_rolling` và dashboard Streamlit
(mục 11), theo `docs/data_flows.md`. Chưa làm: `selection = latest`, LightGBM, huấn luyện lại tự động. Thiết kế nhẹ vì máy
dùng chung (16 GB RAM, thường chỉ trống 4–5 GB).

## 1. Thành phần và phiên bản (ghim)

| Thành phần | Phiên bản | Ghi chú |
|---|---|---|
| Kafka | `apache/kafka:3.8.0` | 1 broker, KRaft (broker + controller cùng nhóm), không ZooKeeper, không Kafka UI. `KAFKA_HEAP_OPTS=-Xmx512m -Xms256m`, giới hạn container 1 GB |
| Spark | `apache/spark:3.5.3-scala2.12-java17-python3-ubuntu` | một container, `local[2]`, `spark.driver.memory=1g` (+ chặn trên metaspace, code cache, direct memory; xem mục 8), giới hạn container 2300 MB |
| Delta Lake | `io.delta:delta-spark_2.12:3.2.1` | dòng 3.2.x dành cho Spark 3.5.x |
| Kafka connector | `org.apache.spark:spark-sql-kafka-0-10_2.12:3.5.3` | trùng phiên bản Spark và Scala 2.12 |
| Python (host) | `confluent-kafka`, `deltalake`, `duckdb` | producer, script kiểm chứng (`requirements.txt`) |

Ba phiên bản Spark ↔ delta-spark ↔ connector phải cùng họ: Spark 3.5.x đi với delta-spark 3.2.x (Delta 3.2 cần Spark 3.5)
và connector có cùng `3.5.3` và hậu tố Scala `_2.12`. Đổi một thứ thì kiểm lại hai thứ kia. Jar tải bằng `--packages` ở lần
chạy đầu (cần mạng), lưu trong volume `spark-ivy` nên các lần sau không tải lại. Phiên bản ghi một chỗ ở
`ops/spark-submit-obs-rain.sh` và `docker-compose.yml`.

Bảng Delta nằm ở `data/delta/` trên máy host (bind mount vào `/data/delta`):
`bronze/obs_rain`, `silver/obs_rain_5min`, `silver/obs_rain_hourly`, `gold/obs_rain_daily`, `bronze/fcst_nwp`,
`silver/fcst_nwp_hourly`, `gold/fcst_nwp_daily`, `gold/forecast_out`, `gold/scores`, `gold/skill_rolling` và
`_checkpoints/{obs_rain,fcst_nwp,serve,score}`; `gold/obs_rain_daily`, `gold/fcst_nwp_daily`, `gold/forecast_out` bật Change
Data Feed (nguồn của job áp mô hình / chấm điểm). Container Spark còn mount chỉ đọc `./models` → `/models` (mô hình đã lưu)
và `./data/gold/station_cell_map` → `/data/ref/station_cell_map`. File trong đó do container (root)
ghi, nên sửa/xóa dòng thì chạy qua Spark trong container (`deltalake` trên host chỉ đọc được).
Dữ liệu Kafka nằm trong volume Docker `kafka-data` (không nằm trong thư mục repo). `data/` bị gitignore.

## 2. Vì sao `local[2]` và cách chuyển sang cluster

Máy chỉ cấp cho WSL2 3,5 GB (`%UserProfile%\.wslconfig`: `memory=3584MB`, `processors=2`). Một cụm master + worker cần thêm
hai JVM và một executor riêng (mỗi JVM tối thiểu vài trăm MB) mà workload này nhỏ (~26 nghìn bản ghi/ngày ở live, ~750 nghìn
cho một tháng replay), nên chạy driver và executor trong **một** JVM với hai luồng (`local[2]`) tiết kiệm bộ nhớ và không đổi
code. Hai luồng là đủ vì chỉ có hai nhiệm vụ song song (đọc Kafka và MERGE); nhiều hơn chỉ tranh CPU với WSL2 (2 vCPU).

Chuyển sang cluster chỉ cần đổi `--master`: dựng thêm dịch vụ `spark-master` (`apache/spark` với
`/opt/spark/sbin/start-master.sh`, cổng 7077) và `spark-worker`, rồi chạy:

```powershell
docker compose exec -e SPARK_MASTER=spark://spark-master:7077 -d spark /app/ops/spark-submit-obs-rain.sh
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
docker compose exec -d spark /app/ops/spark-submit-obs-rain.sh --trigger "10 seconds"
docker compose logs --tail 20 kafka
docker compose exec spark sh -c "ps aux | grep -c [s]park-submit"   # job còn chạy?

# kiểm tra
.venv\Scripts\python scripts\create_topics.py --describe
docker stats --no-stream
docker compose exec kafka /opt/kafka/bin/kafka-get-offsets.sh --bootstrap-server localhost:19092 --topic obs.rain

# dừng (giữ dữ liệu); xóa hẳn dữ liệu Kafka: thêm -v
docker compose down
```

Xem tiến trình job: chạy ở foreground `docker compose exec spark /app/ops/spark-submit-obs-rain.sh --trigger available-now`
(mỗi micro-batch in `[batch N] … bản ghi → silver … khóa`). Chạy lại từ đầu: thêm `--reset` (xóa checkpoint và bốn bảng Delta).

## 4. Topic

Tạo bằng `rainfall.ingest.create_topics` (chạy lại nhiều lần được: chỉ tạo topic thiếu, cập nhật cấu hình topic đã có).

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
| `rainfall.ingest.produce_nea_live` | poll trang 1 của `date=<hôm nay SGT>` mỗi 60 s (30 phút đầu sau 00:00 SGT thêm ngày hôm qua), chỉ gửi bản ghi mới/đổi giá trị vào `obs.rain`; trạm vào `ref.stations` khi lần đầu thấy trong ngày hoặc đổi. `--once`, `--dry-run`, `--save-raw` |
| `rainfall.ingest.collect_openmeteo_live --kafka` | như trước (bronze Parquet) và gửi cùng message vào `fcst.nwp` (key `cell_id`), thêm một bản ghi `fcst.nwp.runs` (key `model`). Đánh dấu đã gửi ở `data/live/kafka_sent/`; Kafka tắt thì chỉ cảnh báo và gửi bù ở lượt sau (cửa sổ 48 giờ). Task Scheduler hiện **chưa** có `--kafka` |
| `rainfall.ingest.replay_to_kafka` | đọc bronze Parquet gửi lại vào cùng topic theo thứ tự `event_time`; `--source ref obs fcst fcst-live runs`, `--start/--end`, `--speed N` (N× thời gian thực) hoặc `--max-rate`, mặc định nhanh nhất |

Live và replay dùng cùng hàm dựng message (`rainfall.common.kafka_common`) và cùng quy ước schema; chỉ khác `ingest_time` và
`producer_mode`. `verify_streaming_vs_gold.py --check-normalize <ngày>` kiểm hàm chuẩn hóa live cho cùng kết quả với hàm chuẩn
hóa của backfill (đạt trên ngày 2026-09-15: 24 832 bản ghi giống hệt).

Bật `--kafka` cho Task Scheduler (khi stack Kafka chạy thường xuyên):

```powershell
$t = Get-ScheduledTask -TaskName RainfallForecast-OpenMeteoLive
$t.Actions[0].Arguments += ' --kafka'
Set-ScheduledTask -TaskName RainfallForecast-OpenMeteoLive -Action $t.Actions[0]
```

## 6. Job Spark `rainfall.streaming.streaming_obs_rain`

```
Kafka obs.rain → from_json (event_time từ bản ghi)
  → foreachBatch:
      1. append bronze.obs_rain (kèm topic/partition/offset/timestamp, processed_time), partition event_date_sgt
      2. khử trùng lặp trong lô (bản mới nhất theo ingest_time) → MERGE silver.obs_rain_5min ON (station_id, event_time):
         thêm mới; đổi giá trị và ingest_time không cũ hơn → revision_count + 1
      3. khóa bị chạm → tính lại từ silver 5 phút → MERGE silver.obs_rain_hourly (station_id, hour_start_sgt)
         và gold.obs_rain_daily (station_id, day_sgt), is_label_valid = n_readings ≥ 274
      4. chốt ngày: is_final = true, finalized_time = giờ chốt cho mọi ngày D chưa chốt mà max event_time của silver
         5 phút ≥ 06:00 SGT ngày D+1 (data_flows mục 1.7; mốc 24:00 của D đã qua 6 giờ)
```

- Event time lấy từ bản ghi; ngày/giờ SGT tính theo đầu khoảng (`event_time − interval_s`), cùng quy ước với batch.
- **Không dùng watermark/`dropDuplicatesWithinWatermark`** (bỏ ngày 2026-10-27, xem mục 10.3): dedup stateful theo watermark
  trên `event_time` LOẠI mọi bản ghi có `event_time` cũ hơn watermark, nên replay hay lấp khoảng trống chạy chồng với live
  bị rơi âm thầm, trái `docs/data_flows.md` mục 0.4. Tính đúng dựa vào MERGE idempotent và tính lại toàn bộ khóa bị chạm;
  dedup trong lô bỏ bản trùng cùng micro-batch; điều kiện `ingest_time` ngăn bản cũ (replay) ghi đè bản mới hơn (live).
  Job không còn state nên bộ nhớ không phụ thuộc lượng dữ liệu đã qua. Bảng bronze cũ được thêm cột `processed_time` tự
  động (`mergeSchema`).
- Chốt ngày dựa trên dữ liệu đã đến (không theo đồng hồ), nên replay cho cùng kết quả với live; replay tháng 9 khớp
  `is_final` của batch ở 3 365 / 3 365 (trạm, ngày) (mục 11.3). Ngày đã chốt mà có bản ghi sửa vẫn được tính lại
  (`revision_count`) và đẩy qua Change Data Feed để chấm lại điểm.
- Giới hạn của bước này: bronze ghi at-least-once (một micro-batch
  được thử lại có thể ghi hai lần vào bronze, silver/gold không bị ảnh hưởng nhờ MERGE); `ref.stations` mới chỉ có
  producer, chưa có job dựng `silver.ref_stations`; chưa có `qc_stuck`.

## 7. Kiểm chứng streaming = batch

Quy trình (xem kết quả ở mục 8):

```powershell
docker compose exec spark /app/ops/spark-submit-obs-rain.sh --reset --trigger available-now   # tạo bảng rỗng; hoặc để job chạy nền
.venv\Scripts\python scripts\replay_to_kafka.py --source obs --start 2026-09-01 --end 2026-10-01
docker compose exec spark /app/ops/spark-submit-obs-rain.sh --trigger available-now
.venv\Scripts\python scripts\verify_streaming_vs_gold.py --start 2026-09-01 --end 2026-09-30
```

`--end 2026-10-01` vì mốc 24:00 SGT của ngày 30/9 nằm ở phân vùng bronze ngày 1/10. Script so từng (trạm, ngày): cùng tập khóa,
`|Δ rain_mm| < 0,01`, cùng `n_readings`, cùng `is_label_valid`; kèm silver 5 phút (không trùng khóa, cùng số dòng) và silver giờ.
Từ mục 9 script so cả luồng dự báo (`--skip-obs` / `--skip-fcst` để chạy riêng một phần).

## 8. Kết quả kiểm chứng và tài nguyên

Chạy ngày 2026-10-27 trên GitHub Codespace (không phải máy Windows/WSL2 ở mục 2), tháng 9/2026.

### 8.1 Cấu hình máy

| Mục | Giá trị |
|---|---|
| CPU | 4 vCPU (2 nhân × 2 luồng), AMD EPYC 7763, hypervisor Microsoft |
| RAM | 15,6 GiB, không swap (lúc bắt đầu: dùng 3,0 GiB, khả dụng 12 GiB) |
| Đĩa | `/workspaces` 32 GB (trống 15 GB) |
| OS / kernel | Ubuntu 24.04.5 LTS (containerized), 6.8.0-1064-azure |
| Docker | Engine 29.8.0, Compose v5.5.1, cgroup v2, storage overlayfs |
| Python (host) | 3.14.2; pyarrow 26.0.0, duckdb 2.0.0, confluent-kafka 2.16.0, deltalake 1.6.6 |
| Image | `apache/kafka:3.8.0`, `apache/spark:3.5.3-scala2.12-java17-python3-ubuntu`: cả hai tag ghim đều có, không phải đổi |

Giới hạn container giữ nguyên như thiết kế (Kafka 1 GB, Spark 2300 MB), dù Codespace có nhiều RAM hơn, để kết quả
tài nguyên áp dụng được cho máy 3,5 GB.

### 8.2 Dữ liệu nguồn (dựng trong Codespace)

| Bước | Kết quả |
|---|---|
| `backfill_nea_rainfall.py --start 2026-08-31 --end 2026-10-01` | 32 ngày, 0 lỗi, ~25,5 nghìn bản ghi/ngày (không API key, ~65 s/ngày) |
| `backfill_openmeteo_previous_runs.py --months 2026-09 --end 2026-09-30 --stations-file data/raw/nea/rainfall/date=2026-09-01/page-0001.json` | 5 mô hình × 24 ô; `--stations-file` mặc định (2026-10-24) không có trong khoảng backfill, file ngày 1/9 có đủ 9 trạm đại diện |
| `transform_obs_rain.py` | silver 5 phút 812 269 dòng, silver giờ 67 889, gold 2 919 (trạm, ngày) |
| `transform_fcst_nwp.py`, `build_station_cell_map.py`, `build_training_set.py` | silver mưa 138 240 dòng; training_set 15 246 dòng, 89 trạm |
| `verify_gold.py` | **51 PASS, 0 FAIL** |

### 8.3 Vấn đề gặp và cách sửa

1. **Spark bị OOM-kill** (lỗi cấu hình, có trên mọi máy). Lần chạy đầu container `rf-spark` bị kernel kill ở lô 13/16
   (`OOMKilled=true`, đỉnh 2,08 GiB / 2,25 GiB). Đo bằng `-XX:NativeMemoryTracking=summary`: ngoài heap, JVM dùng
   ~550 MB (metaspace ~170, code cache ~100, GC ~80, thread ~40, symbol/arena ~70), RSS cao hơn NMT ~150 MB (native của
   codec/thư viện), Python driver ~85 MB. Heap 1536m + ~800 MB vượt 2300 MB ngay khi G1 commit đủ heap. Sửa trong
   `ops/spark-submit-obs-rain.sh`: `spark.driver.memory=1g`, `-XX:MaxMetaspaceSize=256m
   -XX:ReservedCodeCacheSize=160m -XX:MaxDirectMemorySize=256m`, `MALLOC_ARENA_MAX=2`. Sau khi sửa: đỉnh 1,64 GiB, thời
   gian mỗi lô không đổi (~12–13 s).
2. **Volume Kafka không được dùng.** Image `apache/kafka` mặc định ghi log vào `/tmp/kafka-logs`, nên volume
   `kafka-data` (mount `/var/lib/kafka/data`) rỗng và topic mất mỗi khi container được tạo lại. Thêm
   `KAFKA_LOG_DIRS: /var/lib/kafka/data` vào `docker-compose.yml` (đã kiểm: topic còn sau `docker compose restart kafka`).
3. **`create_topics.py` lỗi lần chạy đầu**: khi mọi topic đều mới thì danh sách cập nhật cấu hình rỗng và
   `incremental_alter_configs([])` ném `ValueError`. Bỏ qua lời gọi khi danh sách rỗng.
4. **`spark-submit-obs-rain.sh` thiếu bit thực thi** (repo tạo trên Windows): `docker compose exec` báo
   `permission denied`. Đã đặt `100755` trong git.
5. **Mạng Docker trong Codespace** (riêng môi trường này). iptables-legacy còn chain `FORWARD` policy DROP chỉ cho
   phép `docker0`, nên bridge của compose không ra Internet (Spark không tải được jar `--packages`) và hai container không
   nối được nhau (`Timed out waiting for a node assignment`). Không sửa firewall; dùng `docker-compose.codespace.yml`
   (mạng host, `kafka` → 127.0.0.1, `SPARK_LOCAL_IP=127.0.0.1`), và tải jar trước vào volume `spark-ivy` bằng container
   tạm trên bridge mặc định:

   ```bash
   export COMPOSE_FILE=docker-compose.yml:docker-compose.codespace.yml
   docker compose up -d
   docker run --rm --user root -e HOME=/tmp -v rainfall_spark-ivy:/ivy apache/spark:3.5.3-scala2.12-java17-python3-ubuntu \
     /opt/spark/bin/spark-submit --master 'local[1]' --conf spark.jars.ivy=/ivy \
     --packages io.delta:delta-spark_2.12:3.2.1,org.apache.spark:spark-sql-kafka-0-10_2.12:3.5.3 \
     /opt/spark/examples/src/main/python/pi.py 1
   ```

### 8.4 Thời gian (lần chạy chính thức, sau khi sửa)

Quy trình mục 7 từ trạng thái sạch (topic `obs.rain` tạo lại, `--reset`):

| Bước | Thời gian |
|---|---|
| `replay_to_kafka.py --source obs --start 2026-09-01 --end 2026-10-01` | **21,7 s** cho 786 935 bản ghi (~36 nghìn bản ghi/s), 0 lỗi giao nhận; offset 3 partition 231 979 / 227 083 / 327 873 |
| Job Spark `--trigger available-now` | **4 phút 04 s** tổng (gồm ~40 s khởi động JVM/Spark); 16 micro-batch × ≤ 50 000 bản ghi, lô đầu 27,5 s, các lô sau 12–16 s |

### 8.5 `docker stats` lúc cao nhất

Lấy mẫu `docker stats --no-stream` liên tục (~2 s/mẫu, 137 mẫu) trong suốt replay và job:

| Container | RAM đỉnh | CPU đỉnh |
|---|---|---|
| `rf-kafka` | 435 MiB / 1 GiB (42,5%) | 193% (lúc replay) |
| `rf-spark` | 1,643 GiB / 2,246 GiB (73,1%) | 352% |
| Tổng hai container | 2 118 MiB (cùng thời điểm, cuối job) | 365% |

CPU vượt 200% dù `local[2]`: hai luồng task cộng GC và các luồng nền của JVM; trên WSL2 2 vCPU sẽ bị giới hạn ở 200% và
chạy chậm hơn. RAM đỉnh 2,1 GiB nằm trong 3,5 GiB của WSL2.

### 8.6 Kết quả kiểm chứng

`verify_streaming_vs_gold.py --start 2026-09-01 --end 2026-09-30`: **8 PASS, 0 FAIL**.

| Kiểm | Kết quả |
|---|---|
| Tập khóa (trạm, ngày) | 2 654 ở cả hai phía; chỉ ở streaming 0, chỉ ở batch 0 |
| `rain_mm` | 0 / 2 654 lệch ≥ 0,01 mm; lệch lớn nhất 0,0 mm |
| `n_readings` | 0 khác |
| `is_label_valid` | 0 khác; hợp lệ 2 629 ở cả hai phía |
| Silver 5 phút | 761 446 dòng ở cả hai phía, 0 khóa trùng |
| Silver giờ | 63 564 giờ ở cả hai phía, 0 lệch |
| Bronze Delta | 786 935 dòng (bằng số đã gửi); `revision_count > 0`: 0 |

Không phải sửa logic streaming để khớp. Lần chạy chẩn đoán trước đó (heap 1536m, chạy được hết nhờ may) cũng cho cùng kết
quả 8/8 PASS.

## 9. Luồng dự báo: job Spark `rainfall.streaming.streaming_fcst_nwp`

```
Kafka fcst.nwp → from_json (event_time, init_time, issue_time từ bản ghi)
  → foreachBatch:
      1. append bronze.fcst_nwp (kèm topic/partition/offset/timestamp, processed_time), partition model, event_month
      2. khử trùng lặp trong lô → MERGE silver.fcst_nwp_hourly ON (model, cell_id, variable, init_time, event_time)
           bản thắng: hạng nguồn (single_run > meta_json > inferred_previous_day, data_flows 2.6), rồi previous_day nhỏ nhất
           (= `row_number() … ORDER BY previous_day` của batch); cùng hạng mà giá trị đổi, ingest_time không cũ hơn → cập nhật
      3. (model, cell_id, target_day_sgt) bị chạm → tính lại gold.fcst_nwp_daily (selection = parity) cho hạn d = 1..7:
           issue_time = 00:00Z ngày D − d; mỗi giờ V ∈ (D 00:00, D+1 00:00] SGT chỉ xét bản ghi issue_time ≤ issue_time của
           hàng, lấy init_time mới nhất; rain_mm = round(tổng 24 giờ, 3), NULL nếu n_hours < 24 → MERGE
```

Chạy: `docker compose exec spark /app/ops/spark-submit-fcst-nwp.sh [--reset] --trigger available-now` (cùng cấu hình bộ nhớ, gói
như obs.rain qua `SPARK_APP`). **Không chạy song song với job obs.rain trong cùng container**: hai JVM (~1,6 GiB mỗi cái)
vượt giới hạn 2300 MB. Silver có thêm `target_day_sgt`, `source_rank`, `prev_runs_visible`, `revision_count`,
`first/last_ingest_time`; partition `model`, `event_month` như batch. Gold đọc silver theo `event_month` của D và D − 1.

Giới hạn: `selection = latest` chưa làm; bản ghi live (`open_meteo_single_runs`) vào silver với `prev_runs_visible = false`
(cờ cần các lần chạy đã về silver, mục 6.2 data_flows) nên chưa vào gold parity. Một khóa có cả bản live lẫn Previous Runs
lấy giá trị của bản live (hạng cao hơn) và vẫn giữ `prev_runs_visible = true` (data_flows 2.6 cho rằng hai giá trị bằng nhau;
chưa kiểm vì chưa có live trong Kafka). Không có dedup stateful (lý do như mục 6).

### 9.1 Kết quả replay tháng 9/2026 (2026-10-27, Codespace mục 8.1)

```bash
python -m rainfall.ingest.replay_to_kafka --source fcst --start 2026-09-01 --end 2026-09-30   # 691 200 bản ghi, 34,6 s, 0 lỗi
docker compose exec spark /app/ops/spark-submit-fcst-nwp.sh --reset --trigger available-now   # 7 lô × ≤ 100 000, 2 phút 27 s
python -m rainfall.verify.verify_streaming_vs_gold --start 2026-09-01 --end 2026-09-30
```

| Kiểm (dự báo, ngày mục tiêu 1–30/9) | Kết quả |
|---|---|
| Silver: tập khóa (model, cell_id, variable, init_time, event_time) | 684 480 ở cả hai phía, 0 trùng, 0 chỉ ở một phía |
| Silver: value, previous_day, lead_h, issue_time | 0 lệch |
| Gold: tập khóa (model, cell_id, issue_time, target_day_sgt, selection) | 4 494 ở cả hai phía, 0 chỉ ở một phía |
| Gold: lead_d, issue_date_sgt, n_hours, is_complete, rain_mm (kể cả NULL), min/max_init_time, max_issue_time, n_inits | **giống hệt** (`IS DISTINCT FROM` = 0 ở mọi cột); 3 654 hàng đủ 24 giờ; lệch rain_mm lớn nhất 0,0 mm |
| Gold streaming: max_issue_time ≤ issue_time | 0 vi phạm |

Kèm 8 kiểm quan trắc: **13 PASS, 0 FAIL**. Kiểm thêm:
- **Idempotent:** replay tháng 9 lần thứ hai (bronze 1 382 400 dòng) — silver/gold không đổi, `revision_count > 0` = 0.
- **Ưu tiên previous_day không phụ thuộc thứ tự đến:** bronze tháng 9 không có khóa trùng (theo quy tắc B mỗi (init, event)
  chỉ đến từ một N), nên thử bằng model giả `zz_test`, ba micro-batch: pd=3 (9 mm) → pd=1 (1 mm) → pd=5 (7 mm). Silver
  giữ pd=1, 1 mm, `revision_count` 1; gold hạn 1 đúng một giờ, hạn ≥ 2 không có (issue_time 12Z > 00Z). Đã xóa dòng thử.
- Tài nguyên: Spark đỉnh 1,634 GiB / 2,246 GiB, CPU 367%; Kafka 444 MiB.

## 10. Chạy live thử 30 phút (2026-10-27 08:27:25 → 08:57:25Z)

Job obs.rain `--trigger "1 minute"` (chạy nền, trên bảng đã có tháng 9) cùng `produce_nea_live.py --save-raw` (poll trang 1
mỗi 60 s, lưu response thô để biết lần poll đầu tiên thấy từng bản ghi). Phân tích bằng response thô + bronze Delta
(`processed_time`). Lúc 08:42:01 replay chồng ngày 15/9 (`--source obs --start 2026-09-15 --end 2026-09-15`).

### 10.1 Lưu lượng

30 lần poll, 0 lỗi; lượt đầu gửi cửa sổ 2 giờ (2 123 bản ghi, 89 trạm), sau đó chỉ bản ghi mới: 445 bản ghi ở 5 lượt
(08:31, 08:37, 08:41, 08:46, 08:51; mốc 16:50 SGT mới có 4 trạm khi dừng). 7 micro-batch có dữ liệu (lô 16–22, 9,5–23 s/lô;
lô replay 24 832 bản ghi 14,2 s). Bronze live 2 568 dòng = 2 568 khóa trong response thô.

### 10.2 Độ trễ

Mỗi mốc 5 phút đến thành **hai đợt** (khớp data_flows 1.5): 4–5 trạm có mặt ở lần poll ~1,5–2,5 phút sau mốc, 84–85 trạm còn
lại ~6,5–7,5 phút sau mốc.

| Đoạn (445 bản ghi công bố trong lúc chạy) | Thời gian |
|---|---|
| event_time → NEA công bố (lần poll đầu thấy) | đợt sớm 86–146 s; đợt chính 386–446 s (p50 386 s, max 446 s = 7,4 phút) |
| NEA công bố → producer nhận | ≤ 60 s (chu kỳ poll; không biết chính xác giờ công bố trong khoảng giữa hai lần poll) |
| producer nhận → Kafka | < 1 s |
| producer nhận → bắt đầu ghi Delta (`processed_time` của lô) | 35 s ở mọi bản ghi (poll ở giây :26, trigger 1 phút ở giây ~:01; tối đa 60 s nếu lệch pha) |
| → silver/gold ngày đã MERGE | thêm 9,5–23 s (thời gian lô) |
| **NEA công bố → bronze Delta** | **≤ 95 s** (cận trên: lần poll trước → `processed_time`); → gold ngày ≤ ~2 phút |
| event_time → bronze Delta | p50 421 s, max 481 s (8 phút) |

### 10.3 Đến muộn và watermark

- **Đến muộn:** 424 / 445 bản ghi (đợt chính của 5 mốc) đến ở lần poll sau lần đầu mốc đó xuất hiện và vào Delta ở
  micro-batch **sau** micro-batch đầu tiên của mốc; trễ nhất 7,4 phút sau event_time. Không bản ghi nào công bố > 10 phút sau
  event_time; không có giá trị bị sửa (`revision_count > 0` = 0). Các bản đến muộn được MERGE và ngày được tính lại.
- **Watermark cũ (`withWatermark(event_time, 2 giờ)` + `dropDuplicatesWithinWatermark`) làm rơi bản ghi hợp lệ.** Thử trước
  khi sửa: gửi một bản ghi trạm `TEST1`, event 15/9, khi watermark đã ở 30/9 → không vào bronze lẫn silver (Spark bỏ âm thầm,
  không log). Mô phỏng watermark cũ trên các lô của lần live (watermark = max event_time các lô trước − 2 giờ): **live: 0 bản
  ghi bị loại** (mọi bản ghi live ≤ 7,4 phút trễ, cách xa 2 giờ), nhưng **replay chồng: 24 832 / 24 832 bị loại**. Với job đã
  sửa (mục 6, không còn watermark), 24 832 bản ghi replay vào bronze ở lô 20 trong lúc live chạy, và `TEST1` cũng được xử lý.
  Cũng vì vậy, producer khởi động lại sau > 2 giờ mất kết nối rồi lấp khoảng trống bằng replay sẽ bị mất dữ liệu với job cũ.
- **Đầy đủ:** 2 568 khóa trong response thô đều có trong silver, cùng giá trị (0 thiếu, 0 khác).
- Sau live và replay chồng, `verify_streaming_vs_gold.py --start 2026-09-01 --end 2026-09-30` vẫn **13 PASS, 0 FAIL** (bronze
  obs 814 335 dòng: 786 935 + 24 832 replay + 2 568 live).

### 10.4 Tài nguyên lúc live

`docker stats` mỗi ~2 s (940 mẫu): Spark đỉnh RAM 1,552 GiB / 2,246 GiB (08:47:15), CPU đỉnh 324% (08:28:16, lô live đầu
2 123 bản ghi). Kafka đỉnh RAM 481 MiB / 1 GiB (08:57), CPU 228% (08:41:38). Dưới mức của replay tháng 9 (mục 8.5).

## 11. Mô hình đã lưu, áp mô hình, chấm điểm, dashboard

### 11.1 Mô hình `cal-v1-pooled` (`rainfall.model.train_model`)

```bash
python -m rainfall.model.train_model            # --train-end 2025-09-30 (như baseline), --clim-short-start 2024-01-25
```

Dùng chính `baseline.load`, `baseline.fit_cal` (tách ra cấp module từ `baseline.py`, không đổi hành vi), `baseline.features`
và `baseline.Clim`; train = hàng `gold.training_set` có nhãn, ≥ 1 mô hình đủ 24 giờ, ngày mục tiêu ≤ 2025-09-30, hạn 1–5
gộp, `lead_d` one-hot. Lưu JSON (không pickle) để job Spark (không có numpy) áp bằng biểu thức SQL:

```
models/cal-v1-pooled/
  CURRENT                                   tên phiên bản mặc định cho job áp mô hình
  cal-v1-pooled-20250930-b904873f/
    model.json        model_version, method, leads, models, features (thứ tự), feature_doc, scaler_mean/scale,
                      logit_coef/intercept, ols_coef/intercept (log1p), smear, threshold_f1, train_end,
                      train_fingerprint (số hàng, trạm, khoảng ngày, tổng mưa), phiên bản sklearn/numpy, created_utc
    climatology.json  clim-smooth (short) của baseline: (trạm × 366 ngày) n / số ngày mưa / tổng mưa trong cửa sổ ±15 ngày,
                      bản gộp trạm, min_n, khoảng ngày nguồn
```

Phiên bản = `cal-v1-pooled-<train_end yyyymmdd>-<8 ký tự sha256 của tham số>`, tất định: `baseline.load` sắp hàng theo
(issue_time, station_id, lead_d). Trước khi sửa, LEFT JOIN song song của DuckDB trả hàng theo thứ tự khác nhau giữa các lần
chạy, hệ số lệch ~1e-14 và mã sha đổi mỗi lần huấn luyện (các phiên bản `c7ae11d8`, `c0ba4ceb` cũ là cùng một mô hình; kết
quả `baseline.py` in ra không đổi). 14 feature: `log1p_fcst_<m>` cho 5 mô hình
(thiếu → trung bình các log1p còn lại), `sin_month`, `cos_month`, `log1p_obs_rain_{24,72,168}h`, `obs_missing`,
`lead_d_{1..5}`.

**Dựng lại mô hình.** `models/` nằm trong `.gitignore` và không có trong git (commit `4226811` từng thêm vào, commit sau
đã gỡ bằng `git rm -r --cached models`). Mô hình là sản phẩm tất định của dữ liệu, nên mỗi máy tự dựng:

```bash
# cần data/gold/training_set và data/gold/obs_rain_daily (mục 11.3: transform_obs_rain, transform_fcst_nwp,
# build_station_cell_map, build_training_set)
python -m rainfall.model.train_model            # ~3 s → models/cal-v1-pooled/CURRENT, models/cal-v1-pooled/<phiên bản>/
cat models/cal-v1-pooled/CURRENT         # cal-v1-pooled-20250930-b904873f với dữ liệu ở mục 11.3
```

Cùng dữ liệu thì cho **cùng mã phiên bản** (`model.json` giống hệt trừ `created_utc`, `climatology.json` giống từng byte; đã
kiểm bằng cách dựng vào thư mục mới `--out-dir` và so). Mã khác nghĩa là `gold.training_set` khác (dữ liệu nguồn hoặc code
batch đã đổi). Chạy `train_model.py` **trước** `docker compose up`: nếu `./models` chưa có, Docker tạo thư mục bind mount
rỗng thuộc root và `train_model.py` trên host không ghi được. Khi đó `docker compose down`, `sudo rm -rf models`, dựng lại
mô hình rồi `up`. Thiếu mô hình thì `streaming_serve_score.py` và `verify_serving.py` dừng ngay (mã 1) với thông báo
`LỖI: không thấy …/CURRENT` kèm lệnh trên; dashboard tab (a) hiện thông báo lỗi và các lệnh cần chạy khi chưa có
`gold.forecast_out` và chưa có mô hình.

Kiểm (2026-10-27, dữ liệu mục 11.3):

| Kiểm | Kết quả |
|---|---|
| `train_model.py`: đọc lại `model.json`, áp bằng numpy so với `fit_cal` trên 310 245 hàng train + test | max \|Δp\| = 0, max \|Δ lượng\| = 0 |
| `baseline.py` trước và sau khi tách `fit_cal` (13e46a1 và bản mới, cùng dữ liệu, `--out logs/…`) | file kết quả **giống hệt** |
| Huấn luyện hai lần liên tiếp | cùng phiên bản `b904873f`, `model.json` giống hệt (trừ `created_utc`) |
| `baseline.py` mới so với `docs/baseline_results.md` đã commit | chỉ khác một dòng ghi chú clim-long (19% so với 23% ngày có dữ liệu trước 2025-09-30; cả hai đều bỏ qua clim-long); mọi số liệu giống |
| `model.json` áp trên tập đánh giá test (2025-10-01 → 2026-10-25, 128 926 hàng) | BSS hạn 1–5: 0,236 / 0,219 / 0,199 / 0,184 / 0,171, gộp 0,202; AUC 0,776 / 0,767 / 0,748 / 0,745 / 0,738, gộp 0,755; MAE gộp 5,43 mm, đúng bằng dòng `cal-v1-pooled` của `docs/baseline_results.md` |

#### Mã phiên bản ổn định giữa các máy (2026-10-27)

Cùng dữ liệu và cùng code vẫn có thể cho hệ số lệch ~1e-13 giữa hai môi trường (Codespace: numpy 2.5.4; máy Windows lúc
đó: numpy 2.4.6; hệ điều hành và thư viện BLAS khác nhau đổi thứ tự cộng số thực), nên băm nguyên văn các hệ số cho mã
`sha` khác nhau dù dấu vân tay tập train giống hệt. Sửa hai việc:

1. **Chỉ khi tính hash**, `train_model.py` làm tròn mọi hệ số đến **10 chữ số có nghĩa** (`round_sig`, `-0.0` thành `0.0`) rồi
   mới băm JSON (`sort_keys`, UTF-8). `model.json` vẫn lưu hệ số đầy đủ, nên dự báo không đổi (bước đọc lại và áp bằng numpy
   vẫn đòi `|Δp| < 1e-9`). Làm tròn 10 chữ số xóa sai khác cỡ 1e-13 mà vẫn phân biệt hai mô hình thật sự khác nhau; giới hạn:
   hệ số rơi sát ranh giới làm tròn có thể vẫn cho hai mã khác nhau (rất hiếm), khi đó so `model.json` bằng `|Δ|`.
2. **Ghim phiên bản** thư viện tính toán bằng `==` trong `requirements.txt` (numpy 2.5.4, scikit-learn 1.9.1, pyarrow 26.0.0,
   duckdb 2.0.0, scipy, joblib, threadpoolctl, pandas, matplotlib…; cần Python ≥ 3.12). Dòng nào đã đo trong Codespace và dòng
   nào chưa đối chiếu được ghi chú ngay trong file.

Đổi cách băm nên mã phiên bản đổi một lần: bản cũ `cal-v1-pooled-20250930-b904873f` (Codespace, hash chưa làm tròn) →
`cal-v1-pooled-20250930-9349ec3e` (hash làm tròn). Kết quả đo trên máy Windows với dữ liệu cục bộ (train 177 745 hàng,
2024-01-26 → 2025-09-30): chạy bằng Python 3.11/numpy 2.4.6 và bằng Python 3.14/numpy 2.5.4 cho **cùng mã `9349ec3e`**, hệ số
giống hệt nhau (sai khác 0.0 ở mọi hệ số). Chạy lại `train_model.py` ở Codespace phải ra cùng mã này; nếu không, so `model.json`
(`scaler_*`, `logit_*`, `ols_*`, `smear`, `train_fingerprint`) giữa hai bên để xem khác ở đâu (dữ liệu hay hệ số).

### 11.2 Job `rainfall.streaming.streaming_serve_score`

```
Q1 áp mô hình   CDF gold.fcst_nwp_daily (parity) → ngày phát hành I bị chạm
                → lưới (mọi trạm station_cell_map × hạn 1..7) + station_active (có mốc 5 phút trong 30 ngày trước mốc cắt)
                → feature như build_training_set + baseline.features:
                    fcst_<m>_mm = gold.fcst_nwp_daily (is_complete) qua station_cell_map;
                    obs_rain_{24,72,168}h = tổng silver.obs_rain_hourly kết thúc 07:00 SGT ngày I (mốc cắt 07:50 SGT)
                → hạn 1–5 có ≥ 1 mô hình: cal-v1-pooled (confidence normal)
                  hạn 6–7 hoặc 0 mô hình: raw-clim-shrink-v1, P = 0,3·tỷ lệ mô hình ≥ 1 mm + 0,7·P_clim (confidence low)
                → MERGE chỉ insert gold.forecast_out (đã phát hành thì không ghi đè; mô hình mới = hàng mới)
Q2 chấm điểm    CDF gold.obs_rain_daily ∪ CDF gold.forecast_out → (trạm, ngày mục tiêu D) bị chạm
                → nhãn is_final AND is_label_valid → ghép forecast_out (source <model_version>_parity) và dự báo thô
                  (source raw_<m>_parity, P = 1 nếu ≥ 1 mm) → xóa rồi ghi lại gold.scores của các khóa
                → gold.skill_rolling (window_end, source, hạn): n, Brier, Brier climatology, BSS, ROC AUC (hạng trung bình,
                  như sklearn), MAE (trung vị), cửa sổ 30 ngày mục tiêu, mọi window_end ∈ [D, D + 29] bị chạm
```

```bash
docker compose exec -T -e SPARK_APP=/app/src/rainfall/streaming/streaming_serve_score.py spark /app/ops/spark-submit-obs-rain.sh \
  [--reset] --trigger available-now          # hoặc --trigger "1 minute" (chạy nền: exec -d)
#   --model-version <tên>  (mặc định models/cal-v1-pooled/CURRENT), --model-dir /models/cal-v1-pooled
```

- Cột `gold.forecast_out`: trạm (tên, lat/lon), `issue_time`, `issue_date_sgt`, `target_day_sgt`, `lead_d`, `selection`,
  `model_version`, `method`, `p_ge_1`, `pred_mm` (kỳ vọng, smearing), `pred_median_mm`, `p_clim`, `pred_clim_mm`,
  `confidence`, `n_models`, `station_active`, `fcst_<m>_mm`, `obs_rain_{24,72,168}h`, `created_time`; partition
  `issue_month`. `gold.scores`: khóa (trạm, ngày mục tiêu, source, hạn) + p, lượng, `obs_mm`, `y_ge_1`, `err`, `abs_err`,
  `brier`, `p_clim`, `brier_clim`.
- Một hàng chỉ được ghi khi đủ dữ liệu: max `event_time` của silver dự báo ≥ cuối ngày mục tiêu và của silver 5 phút ≥ mốc
  cắt. Hai query trong một SparkSession; với `available-now` Q1 xong mới chạy Q2. Như mục 9, **không chạy song song** với job
  obs.rain hoặc fcst.nwp (mỗi JVM ~1,5–1,9 GiB, giới hạn 2300 MB): chạy lần lượt, hoặc nâng `mem_limit`.
- Trạm không hoạt động vẫn có dự báo (`station_active = false`, `obs_missing = 1`): ở thời điểm phát hành không biết trạm có
  báo số liệu lại trước ngày mục tiêu hay không, và batch (`gold.training_set`) không lọc theo trạm hoạt động (mục 11.3,
  vấn đề 4). Dashboard mặc định ẩn các trạm này.
- Hạn 6 chỉ `gem_global` đủ 24 giờ (180/720 hàng tháng 9 của `gold.fcst_nwp_daily` hạn 6 đủ, đều của gem), hạn 7 không mô
  hình nào đủ, nên hạn 7 = climatology (BSS = 0). `w = 0,3` chưa tinh chỉnh.

### 11.3 Kiểm chứng: replay tháng 9/2026 (2026-10-27, Codespace mục 8.1)

Số liệu dưới đây là lần chạy lại toàn bộ sau khi Codespace khởi động lại (dữ liệu `data/`, `models/` còn nguyên; chỉ log tạm
mất), từ batch tới kiểm chứng, với mô hình `b904873f`. Log từng bước ở `logs/` (gitignore): `00_merge_fcst.log`,
`01_bronze_stats_*.log`, `1_<script>.log`, `2_baseline_*.{md,log}` và `2_baseline_diff.log`, `3_train_model.log`,
`3_test_metrics.log`, `4_replay_*.log`, `4_job_*.log`, `4_docker_stats*.log`, `5_verify_*.log`, `6_*.log`. Công cụ dùng lại
được (gộp bronze, lấy mẫu `docker stats`, chỉ số test của mô hình, chụp dashboard) ở `scripts/tools/` (mục 11.6).

**Dữ liệu nguồn.** Bronze từ máy chính, gộp vào bản trong Codespace (bản đã có thì giữ): `bronze_raw.zip` (raw JSON NEA
2016-12 → 2026-10-26; gộp theo ngày, ngày đã hoàn tất giữ nguyên, 3 ngày dở dang do backfill bị ngắt thay bằng bản zip) rồi
`backfill_nea_rainfall.py --start 2024-01-25 --end 2026-10-26` dựng bronze từ raw (không gọi API, 701 ngày, 0 lỗi);
`fcst_nwp.zip` (bronze Open-Meteo, 764 file, 526 chép mới, 238 giữ bản Codespace — giống bản zip trừ `wind_u/v_10m` lệch
≤ 1,8e-15 do làm tròn số thực khác nền tảng). `bronze_stats.py` (thêm kiểm trùng khóa và sai phân vùng trên toàn bộ file;
phần Open-Meteo đọc từng file thay vì manifest):

| Bronze | Kết quả |
|---|---|
| NEA `obs_rain` | 2024-01-25 → 2026-10-26, **1006 / 1006 ngày**, 0 ngày lỗi, 18 305 974 dòng, 95 trạm; **0 trùng khóa** (station_id, event_time), 0 sai phân vùng |
| Open-Meteo `fcst_nwp` | 5 mô hình × **24 ô** (ifs 4, gfs 7, gem 6, jma 3, aifs 4), 764 file (4 file ifs 2024-01 rỗng); event_time gfs/gem/jma 2024-01-25 00Z → 2026-10-25 23Z, ifs từ 2024-02-02 22Z, aifs từ 2025-02-16 19Z (đúng ngày có dữ liệu ở `docs/data_sources.md`); 21 569 846 dòng, **0 trùng khóa** (model, cell_id, variable, event_time, previous_day), 0 sai phân vùng |

Batch: `transform_obs_rain.py` (gold 64 322 (trạm, ngày), 62 111 is_final và hợp lệ), `transform_fcst_nwp.py` (silver mưa
4 310 612 dòng), `build_station_cell_map.py` (95 trạm × 5 mô hình), `build_training_set.py` (372 294 dòng), `verify_gold.py`
**50 PASS, 0 FAIL**.

**Phạm vi replay.** Kiểm chứng các cửa sổ skill kết thúc trong tháng 9, nên ngày mục tiêu cần đúng từ s0 = 2026-08-03
(30 ngày trước 30/9 tính cả hai đầu); ngày phát hành sớm nhất s0 − 7 = 27/7. Replay phải đủ đầu vào cho các ngày đó:

```bash
python -m rainfall.ingest.create_topics                       # sau khi xóa obs.rain, fcst.nwp (kafka-topics.sh --delete)
python -m rainfall.ingest.replay_to_kafka --source obs  --start 2026-06-27 --end 2026-10-01   # 27/7 − 30 ngày: cửa sổ 168 giờ, trạm hoạt động
python -m rainfall.ingest.replay_to_kafka --source fcst --start 2026-08-02 --end 2026-09-30   # ngày UTC; ngày mục tiêu 3/8 SGT bắt đầu 2/8 16Z
docker compose exec -T spark /app/ops/spark-submit-obs-rain.sh --reset --trigger available-now
docker compose exec -T spark /app/ops/spark-submit-fcst-nwp.sh --reset --trigger available-now
docker compose exec -T -e SPARK_APP=/app/src/rainfall/streaming/streaming_serve_score.py spark /app/ops/spark-submit-obs-rain.sh --reset --trigger available-now
python -m rainfall.verify.verify_streaming_vs_gold --start 2026-09-01 --end 2026-09-30
python -m rainfall.verify.verify_serving --start 2026-09-01 --end 2026-09-30                 # --tol 1e-6
```

| Bước | Thời gian / khối lượng |
|---|---|
| Replay obs / fcst | 2 287 847 bản ghi 60 s; 1 382 400 bản ghi 64 s; 0 lỗi giao nhận |
| Job obs.rain | 11 phút 00 s, 46 lô × ≤ 50 000 (lô 11,7–26,8 s) |
| Job fcst.nwp | 4 phút 07 s, 14 lô × ≤ 100 000 (14,0–26,7 s) |
| Job serve/score | 1 phút 01 s: serve 66 ngày phát hành, 41 230 dự báo, 27,2 s; score 8 724 (trạm, ngày), 166 287 điểm, 2 113 cửa sổ skill, 13,7 s |
| `docker stats` (mỗi ~4 s, 239 mẫu) | Spark đỉnh 1 829 MiB / 2 300 MB (cuối job obs), CPU 377%; Kafka 539 MiB / 1 GiB, CPU 193% |

`verify_streaming_vs_gold.py`: **13 PASS, 0 FAIL** (8 quan trắc + 5 dự báo, như mục 9.1; bronze 2 287 847 / 1 382 400 dòng,
`revision_count > 0` = 0).

`verify_serving.py` (ngưỡng 1e-6; kiểm 2–4 trên ngày mục tiêu 2026-08-03 → 2026-09-30, kiểm 5 trên cửa sổ kết thúc tháng 9):

| Kiểm | Kết quả |
|---|---|
| 1. `model.json` = `baseline.fit_cal` huấn luyện lại (train + test, 310 245 hàng) | max \|Δ\| 0 |
| 2. Mọi hàng `training_set` hạn 1–5 (ngày mục tiêu 3/8 → 30/9) có trong `forecast_out` | 24 950 / 24 950, thiếu 0 |
| 2. `forecast_out` hạn 1–5 = `baseline.fit_cal` | max \|Δp\| 2,2e-16, \|Δ lượng kỳ vọng\| 8,9e-15, \|Δ trung vị\| 3,6e-15 |
| 2. confidence normal, đúng `model_version` | 0 sai |
| 3. `raw-clim-shrink-v1` (hạn 6–7, 11 210 hàng) = dự báo thô batch kéo về `baseline.Clim` | \|Δp\| 0, \|Δ lượng\| 0; số mô hình / confidence sai 0 |
| 3. `p_clim` = `baseline.Clim('smooth')` (39 235 hàng) | \|Δ\| 0 |
| 4. `scores`: tập khóa (trạm, ngày, source, hạn) | 164 670 ở cả hai phía, 0 chỉ ở một phía (7 source) |
| 4. `scores`: p = baseline, `y_ge_1` / `obs_mm` = nhãn batch | max \|Δp\| 2,2e-16; nhãn sai 0 |
| 5. `skill_rolling`: tập cửa sổ (kết thúc 1–30/9) | 990 ở cả hai phía |
| 5. Brier, BSS, AUC (`sklearn.roc_auc_score`), n | max \|Δ\| Brier 7,2e-16, BSS 8,4e-15, AUC 2,2e-16; n sai 0 |

**10 PASS, 0 FAIL** (16 phút: tính lại bằng numpy từng hàng).

Kỹ năng trên cả tháng 9 (cửa sổ 30 ngày kết thúc 30/9, 2 629 (trạm, ngày) mỗi hạn; BSS so với clim-smooth short / AUC):

| Nguồn | d=1 | d=2 | d=3 | d=4 | d=5 | d=6 | d=7 |
|---|---|---|---|---|---|---|---|
| `cal-v1-pooled` (d1–5) / `raw-clim-shrink-v1` (d6–7) | +0,335 / 0,813 | +0,342 / 0,826 | +0,314 / 0,792 | +0,301 / 0,788 | +0,290 / 0,771 | +0,111 / 0,702 | 0,000 / 0,565 |
| thô `gem_global` | −0,295 / 0,618 | −0,191 / 0,718 | −0,557 / 0,613 | −0,300 / 0,719 | −0,501 / 0,677 | −0,394 / 0,674 | – |

Một tháng (mùa gió mùa Tây Nam) nên không so được với `docs/baseline_results.md` (13 tháng test); chỉ để minh họa.

**Vấn đề gặp và cách sửa** (không nới ngưỡng):

1. *fcst thiếu đầu ngày 1/9.* Replay fcst `--start 2026-09-01` lọc theo ngày UTC của `event_time`, nhưng ngày mục tiêu 1/9 SGT
   bắt đầu 31/8 16Z → silver thiếu 6 720 khóa, gold ngày 1/9 thiếu giờ (3 FAIL ở `verify_streaming_vs_gold`). Lần chạy mục 9.1
   không lộ vì bronze batch khi đó cũng chỉ có tháng 9. Sửa phạm vi replay (bắt đầu từ ngày UTC trước ngày mục tiêu đầu).
2. *`obs_rain_168h` lệch ở ngày phát hành 27–28/8* (4 hàng, \|Δp\| 1,5e-3): cửa sổ 168 giờ cần quan trắc từ 7 ngày trước
   ngày phát hành sớm nhất. Sửa phạm vi replay obs.
3. *skill_rolling thừa 145 cửa sổ, 29 cửa sổ sai n.* Cửa sổ 30 ngày kết thúc trong tháng 9 dùng cả điểm của ngày mục tiêu cuối
   tháng 8, khi đó được tính từ đầu vào bị cắt ở biên replay; `verify_serving` chỉ kỳ vọng điểm của tháng 9. Sửa: kiểm 2–4 xét
   ngày mục tiêu [start − 29, end] (chặt hơn: kiểm nhiều hàng hơn) và replay đủ sớm cho các ngày đó.
4. *177 hàng `training_set` không có dự báo* (ngày phát hành 15–21/8): 10 trạm (S80, S100, S114, S121, S224, S300, S302,
   S305, S306, S307) chỉ có số liệu từ 19–21/8/2026, nên không "đang hoạt động" ở các ngày phát hành đó và bị loại khỏi lưới,
   trong khi batch có hàng cho ngày mục tiêu ≥ 19/8. Sửa `streaming_serve_score.py`: lưới gồm mọi trạm của
   `station_cell_map`, thêm cột `station_active`; dashboard mặc định ẩn trạm không hoạt động.

Biên replay: dự báo có ngày mục tiêu trước s0 (cuối 7/2026) dựng từ đầu vào bị cắt (thiếu quan trắc đầu cửa sổ, thiếu dự
báo → `raw-clim-shrink-v1` cả ở hạn 1–5); không dùng để kiểm và không ảnh hưởng các cửa sổ tháng 9. Với job chạy liên tục
(live) không có biên này.

### 11.4 Dashboard Streamlit (`rainfall.serving.dashboard`)

Đọc bảng Delta bằng `deltalake` trên host (chỉ đọc, không cần Spark; cache 60 s, nút "Tải lại"). Ba tab:

- **(a) Bản đồ P(mưa ≥ 1 mm)**: chọn ngày phát hành (mặc định mới nhất), thanh trượt ngày mục tiêu ghi rõ ngày và hạn
  ("Thứ Năm 24/09 – hạn 1 ngày"; hạn 6–7 thêm "(độ tin cậy thấp)" và một dòng cảnh báo). Dòng tóm tắt trên bản đồ: ngày mục
  tiêu, P trung bình toàn đảo, số trạm P ≥ 50 %, giờ phát hành. Mỗi trạm là một chấm cố định ~12 px (bán kính theo pixel,
  không đổi theo zoom), viền trắng 1 px, độ mờ 0,85, quầng xám mảnh để màu nhạt nổi trên nền CARTO sáng; màu theo thang
  tuần tự YlGnBu (ColorBrewer, an toàn với người mù màu) vàng nhạt → xanh dương đậm, **cố định 0–100 %** (chú giải không co
  giãn theo ngày). Chấm đặc = confidence normal (cal-v1-pooled), chấm rỗng = low (hạn 6–7 hoặc không có mô hình). Khung mặc
  định vừa các trạm (zoom 10,15). Tooltip như cũ (trạm, P, lượng kỳ vọng, độ tin cậy, phiên bản); bảng theo trạm. Ô "Hiện cả
  trạm không có số liệu 30 ngày…" hiện thêm trạm `station_active = false`. Link trực tiếp `?issue=2026-09-29&lead=1`.

  ![Tab (a): ngày P cao (phát hành 29/9, hạn 1) và ngày P thấp (5/9, hạn 1)](figures/dashboard_map.png)

  *Lỗi cũ "vòng tròn khổng lồ"*: (1) `get_radius=650` tính bằng **mét** (`radius_units` mặc định), nên chấm phóng to theo zoom:
  650 m ≈ 5 px ở zoom 10 nhưng ≈ 40 px ở zoom 13, trong khi các trạm chỉ cách nhau 1–2 km, nên chồng lên nhau thành mảng
  lớn; (2) pydeck dịch mọi tham số chuỗi thành biểu thức JS, nên `line_width_units="pixels"` thành `"@@=pixels"` (accessor
  đọc biến `pixels` không tồn tại) thay vì hằng `'pixels'`; với Chromium headless lớp này không vẽ được gì. Sửa: bán kính và
  viền theo pixel với chuỗi có nháy (`radius_units="'pixels'"`, `line_width_units="'pixels'"`), bán kính cố định 4,5 px.
  Kiểm bằng ảnh chụp Playwright/Chromium headless (SwiftShader) ở ngày P cao, P thấp và hạn 6 cho tới khi chấm tách bạch,
  đọc được màu (`rainfall.tools.dashboard_screenshot`, mục 11.6).
- **(b) Mưa 5 phút mới nhất** (silver.obs_rain_5min): mốc mới nhất của từng trạm; xanh dương đang mưa (bán kính theo
  mm/5 phút), xanh lá 0 mm, xám = mốc cuối cũ hơn 15 phút so với mốc mới nhất.
- **(c) Kỹ năng cuộn** (gold.skill_rolling): chọn nguồn, BSS hoặc AUC theo cuối cửa sổ, mỗi hạn một đường; lọc n tối thiểu.

Chạy trong Codespace:

```bash
pip install -r requirements.txt                     # streamlit, pydeck, altair, deltalake
streamlit run src/rainfall/serving/dashboard.py --server.port 8501 --server.address 0.0.0.0 --server.headless true
curl -s localhost:8501/_stcore/health               # → ok
```

Mở qua cổng được chuyển tiếp: VS Code (web hoặc desktop) tự phát hiện cổng 8501 và hiện thông báo "Open in Browser"; nếu
không, mở tab **Ports** (bảng dưới, cạnh Terminal) → **Forward a Port** → `8501` → bấm biểu tượng quả cầu ở cột Forwarded
Address. Địa chỉ có dạng `https://<CODESPACE_NAME>-8501.app.github.dev` (`echo $CODESPACE_NAME`), mặc định **Private**
(chỉ tài khoản GitHub sở hữu Codespace mở được; đổi Port Visibility sang Public nếu cần chia sẻ, rồi đổi lại). Bằng
`gh`: `gh codespace ports -c $CODESPACE_NAME` và `gh codespace ports forward 8501:8501 -c <tên>` để mở ở
`http://localhost:8501` trên máy mình. Trên máy Windows: `.venv\Scripts\streamlit run scripts\dashboard.py`, mở
`http://localhost:8501`. Dashboard cập nhật khi các job ghi bảng (bấm "Tải lại" hoặc chờ 60 s).

Tab (b) có dữ liệu hiện tại khi chạy producer live và job obs.rain (mục 5, 10), ví dụ
`python -m rainfall.ingest.produce_nea_live --once` rồi chạy job obs.rain `--trigger available-now`.

### 11.5 Giới hạn

- Chỉ `selection = parity`; `latest` (mục 6.2 data_flows) chưa làm. Mô hình không tự huấn luyện lại; đổi `CURRENT` (hoặc
  `--model-version`) rồi chạy lại job thì phiên bản mới được ghi thêm hàng (bản cũ giữ nguyên) và được chấm điểm thành
  source riêng.
- Chốt ngày dùng max `event_time` của toàn bộ silver, không theo từng trạm: sau khoảng trống dữ liệu (ví dụ replay tới 1/10
  rồi chạy live 27/10) ngày cuối trước khoảng trống bị chốt dù thiếu mốc 24:00 (ở đây 1/10: 287/288 mốc, vẫn hợp lệ). Trạm
  bị trễ riêng lẻ hơn 6 giờ cũng bị chốt theo các trạm khác; bản ghi đến sau vẫn được MERGE và chấm lại.
- `raw-clim-shrink-v1` với `w = 0,3` chỉ là phương án tạm cho hạn 6–7 (chưa tinh chỉnh, hạn 7 = climatology).
- skill_rolling tính lại toàn bộ cửa sổ bị chạm từ `gold.scores` mỗi micro-batch (đọc cả bảng); đủ nhanh ở quy mô này
  (~100 ngày, 166 nghìn điểm, 15 s) nhưng cần lọc theo `month` khi bảng lớn.

### 11.6 Công cụ `scripts/tools/`

Script hỗ trợ vận hành và kiểm tra, chạy từ gốc repo (`python scripts/tools/<tên>.py --help` cho đủ tham số). Log và file
tạm của chúng nên ghi vào `logs/` (gitignore). Script chỉ dùng một lần (ví dụ script vá hàng loạt) không đưa vào đây.

| Script | Việc |
|---|---|
| `merge_bronze.py` | Gộp bronze Parquet từ máy khác (file `.zip` hoặc thư mục) vào `data/bronze/<bảng>`, **không ghi đè** file đã có; nhận ra bảng `fcst_nwp` / `obs_rain`, so nội dung file chồng nhau theo khóa (khóa chỉ ở một phía, số giá trị khác theo cột, lệch lớn nhất), `--dry-run` chỉ đếm. Zip từ Windows (dấu `\`) được chuẩn hóa; mục có `..` hoặc đường dẫn tuyệt đối bị từ chối |
| `docker_stats.py` | `run --out logs/x.log -- <lệnh>`: chạy lệnh và lấy mẫu `docker stats` song song, in đỉnh RAM/CPU theo container, trả mã thoát của lệnh; `sample --out …` lấy mẫu tới Ctrl+C; `peak <log>` tính đỉnh từ log đã có |
| `model_test_metrics.py` | Áp `models/cal-v1-pooled/CURRENT` (hoặc `--model-version`) lên tập đánh giá test của `baseline.py`, in bảng BSS / AUC / MAE theo hạn để so dòng `cal-v1-pooled (gộp hạn)` của `docs/baseline_results.md` |
| `dashboard_screenshot.py` | Chụp tab (a) bằng Playwright + Chromium headless (WebGL qua SwiftShader): mỗi `--view "issue=…&lead=…"` một ảnh, nhiều view thì ghép ngang; `--crop map` (dòng tóm tắt → đáy bản đồ) hoặc `page`; `--tooltip` rê chuột và in nội dung tooltip |

```bash
# đồng bộ bronze từ máy chính rồi kiểm
python -m rainfall.tools.merge_bronze fcst_nwp.zip --dry-run && python -m rainfall.tools.merge_bronze fcst_nwp.zip
python -m rainfall.batch.bronze_stats openmeteo

# đo tài nguyên của một job streaming
python -m rainfall.tools.docker_stats run --out logs/job_obs_stats.log -- \
  docker compose exec -T spark /app/ops/spark-submit-obs-rain.sh --trigger available-now

# sau khi huấn luyện lại
python -m rainfall.model.train_model && python -m rainfall.tools.model_test_metrics

# ảnh docs/figures/dashboard_map.png (dashboard đang chạy ở cổng 8501)
pip install playwright pillow && playwright install --with-deps chromium     # một lần, không có trong requirements.txt
python -m rainfall.tools.dashboard_screenshot --view "issue=2026-09-29&lead=1" --view "issue=2026-09-05&lead=1" \
  --crop map --tooltip --out docs/figures/dashboard_map.png
```

Đã kiểm (2026-10-27): `model_test_metrics.py` cho đúng các số của `docs/baseline_results.md` (BSS 0,202, AUC 0,755, MAE
5,43 gộp hạn); `docker_stats.py peak` trên log lần chạy mục 11.3 ra lại Spark 1 829 MiB / Kafka 539 MiB; `merge_bronze.py`
trên zip thử kiểu Windows nhận đúng 1 file mới, 1 file giống, 1 file sửa 5 giá trị (lệch 0,5), chạy lại không chép thêm, zip
có `..\` bị từ chối; `dashboard_screenshot.py` tạo lại `docs/figures/dashboard_map.png` trùng từng pixel. pyright: 0 lỗi.

## 12. Chạy trên server `quantumenia` (từ 2026-11-22)

Server (Linux, i3-3217U 4 luồng, 5,8 GB RAM, dùng chung với dự án khác) là **bản dữ liệu chính**; trên đó chỉ có
`~/projects/rainfall-forecast-calibration/{data,models,.env}`, không có code. Code ở máy local, đóng vào image khi build.

### 12.1 Điều khiển: `ops/remote.sh` (Git Bash, từ máy local)

| Lệnh | Việc |
|---|---|
| `build` | gửi mã nguồn qua ssh (bỏ `data/`, `models/`, `.git`, `.venv`) → image `rf-spark:local` (`ops/docker/Dockerfile.spark`), `rf-py:local` (`ops/docker/Dockerfile.py`, Python 3.12). Sửa code xong phải build lại |
| `up` / `down` / `ps` / `logs` | `docker-compose.yml` gửi qua stdin, đường dẫn `./data` tính theo thư mục project trên server |
| `py <script> …` | chạy script Python trong container `py` (thay cho `.venv` local) |
| `spark <cmd> …` | chạy trong `rf-spark`, giữ khóa `/tmp/rf-cycle.lock` (không chạy chồng với chu kỳ cron) |
| `cycle` | một chu kỳ: `streaming_cycle.py` rồi `sync_postgres.py` |
| `pg-setup` | một lần: database `rainfall`, role `rf_writer` / `rf_reader`, mật khẩu vào `.env` (600) |
| `install-schedule` / `uninstall-schedule` | crontab của `thanhtan`, các dòng có nhãn `# rainfall` |
| `status` | cron, 3 chu kỳ gần nhất (cảnh báo nếu > 45 phút), đồng bộ, producer, offset Kafka, RAM |
| `dashboard`, `tunnel` | Streamlit ở `127.0.0.1:8501` của server, xem qua `ssh -L` |

Không chạy script bằng `.venv` local: chúng đọc/ghi `data/` local (bản cũ).

**CPU không có AVX2**: `duckdb` 2.0.x crash (SIGILL) → ghim `duckdb==1.5.6` (kết quả `verify_gold`, `verify_streaming_vs_gold`,
`verify_serving` vẫn 100 % PASS).

### 12.2 Chạy live theo chu kỳ thay vì job liên tục

| Thành phần | Cách chạy | RAM đo được |
|---|---|---|
| Kafka (`rf-kafka`) | luôn bật, heap 256 MB, `mem_limit` 640 MB | 250–320 MB |
| Producer NEA (`rf-nea-producer`) | luôn bật, 60 s/lần, `mem_limit` 160 MB | |
| Open-Meteo | cron `7 * * * *`, `collect_openmeteo_live.py --kafka` | tạm thời |
| Spark | cron `*/15`: `streaming_cycle.py` = obs → fcst → serve, mỗi bước `available-now`, **một JVM**, rồi thoát | 0 khi rảnh; chu kỳ rỗng ~0,8 GB / 56 s; replay 3 ngày ~1,6 GB / 284 s |
| Đồng bộ Postgres | ngay sau Spark trong cùng dòng cron | tạm thời, < 1 s khi không đổi |

`streaming_cycle.py` gọi `run()` của chính ba job (đã tách `parse_args` / `run`, cấu hình SparkSession chung ở
`rainfall.common.spark_common`), nên kết quả giống hệt chạy riêng; kiểm 2026-11-23: replay 29/9–1/10 qua một chu kỳ →
`verify_streaming_vs_gold` 13/13, `verify_serving` 10/10 PASS. Mỗi chu kỳ ghi một dòng `data/logs/cycle.jsonl`; log đầy đủ ở
`data/logs/{cycle,sync,openmeteo}.log` (cắt còn 20 000 dòng mỗi Chủ nhật). Bước lỗi → thoát mã 1, chu kỳ sau chạy tiếp từ
checkpoint; Kafka giữ bản ghi 7 ngày (`obs.rain`) / 30 ngày (`fcst.nwp`). `SPARK_DRIVER_MEMORY` (mặc định `1g`) đổi heap driver.

### 12.3 Lớp phục vụ Postgres

Postgres 16 có sẵn trên server (stack `databases`, `127.0.0.1:5432`), database riêng `rainfall`. Delta vẫn là bản chính;
`rainfall.serving.sync_postgres` đẩy các bảng nhỏ sang schema `serving` (schema `web` để dành cho web):

| Bảng | Nguồn | Khóa chính |
|---|---|---|
| `obs_daily` | `gold/obs_rain_daily` | `station_id, day_sgt` |
| `forecast` | `gold/forecast_out` | `station_id, issue_time, lead_d, model_version, selection` |
| `score` | `gold/scores` | `station_id, target_day_sgt, source, lead_d` |
| `skill_rolling` | `gold/skill_rolling` | `window_end, window_days, source, lead_d` |
| `dim_station` | `data/gold/station_cell_map` | `station_id` |
| `pipeline_run` | `cycle.jsonl` + mỗi lần đồng bộ | `kind, started` |
| `sync_state` | phiên bản Delta đã đồng bộ | `table_name` |

Đồng bộ = thay nguyên partition tháng có file thêm/bớt giữa phiên bản đã đồng bộ và phiên bản hiện tại (DELETE + COPY trong một
transaction): đúng cả khi job xóa dòng (`gold.scores`), không cần Change Data Feed, chạy lại không trùng. Bảng tạo theo schema
Delta; cột mới → `ALTER TABLE ADD COLUMN`. `rf_reader` chỉ `SELECT` (cho web). Kiểm: `remote.sh py rainfall.verify.verify_postgres`
(số dòng, số dòng theo tháng, tổng các cột số, `sync_state`, quyền `rf_reader`) — 2026-11-23: 26/26 PASS.

### 12.4 QC trực tuyến (`rainfall.streaming.obs_qc`, từ 2026-11-23)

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

### 12.5 Cảnh báo mưa lớn (`rainfall.serving.alert_heavy_rain`, service `rf-alert`)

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

### 12.6 Bloom filter khử trùng lặp ở producer NEA (2026-11-23)

`rainfall.common.bloom` (Bloom filter + bản xoay vòng 2 thế hệ) là tầng lọc đầu của `Dedup` trong `rainfall.ingest.produce_nea_live`:
khóa `trạm|mốc|giá trị`; "chưa thấy" → chắc chắn mới, gửi không cần tra cache; "có thể đã thấy" → tra cache 2,5 giờ
(giữ để phát hiện bản ghi NEA sửa giá trị). Kích thước n = 5 000, p = 0,1 % → m = 71 888 bit (~9 KB), k = 10; xoay mỗi
2,5 giờ (= cửa sổ cache) nên Bloom không bao giờ quên một khóa cache còn giữ → kết quả gửi giống hệt chỉ dùng cache.

Kiểm thử `ops/remote.sh py scripts/test_bloom.py` (5/5 PASS): không âm tính giả; dương tính giả đo 0,0985 % (thiết kế
0,1 %); 24 giờ poll mô phỏng gửi giống hệt bản chỉ cache, kể cả Bloom cố tình quá nhỏ (23 090 dương tính giả). Log mỗi poll
in số "bloom mới / có thể / dương tính giả hoặc hết hạn". RAM producer không đổi (~35 MB).

### 12.7 Gió / nhiệt / ẩm 1 phút: `obs.met` (2026-11-23)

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

### 12.8 Dự báo NEA 24 giờ / 4 ngày làm nguồn so sánh (2026-11-23)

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

### 12.9 Lịch sử NEA 2016–2026 cho lớp batch (6.1, 2026-11-23)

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

### 12.10 Mô hình chạy song song và ngưỡng 10 / 25 mm (6.2, 2026-11-23)

- Thử nghiệm ở `docs/experiment_v2.md`: huấn luyện lại cho lợi nhỏ nhưng nhất quán; các feature mới chưa đáng triển khai.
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

### 12.11 Selection `latest`, mô hình hạn 6–7, cụm trạm; bỏ analog và met (2026-11-24)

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
- **Cụm trạm:** `station_clusters.py` cho k = 3 (yêu cầu mỗi cụm ≥ 3 trạm). Chi tiết ở [station_clusters.md](station_clusters.md); dữ liệu nằm ở `serving.station_cluster`.
- **Analog LSH:** chỉ là thử nghiệm, không đưa vào chu kỳ ([analog_lsh.md](analog_lsh.md)).
- **Met:** ngừng dùng từ 2026-11-24 (producer `--no-met`, chu kỳ bỏ bước `met`, không đồng bộ sang Postgres). Dữ liệu cũ được giữ lại trên server.
- **Sự cố 2026-11-23:**
  - Từ khoảng 18:30 UTC, server mất mạng (DNS và Tailscale) suốt nhiều giờ, cho tới khi khởi động lại lúc 03:28 UTC ngày 24.
  - Chu kỳ dài đang chạy bị cắt ngang. Sau khi máy lên, cron chạy tiếp từ checkpoint, không mất dữ liệu.
