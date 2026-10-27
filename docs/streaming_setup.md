# Hạ tầng streaming tối thiểu

Phạm vi: Kafka một broker (KRaft) và Spark Structured Streaming `local[2]` có Delta Lake, đủ để chạy luồng NEA rainfall
(`obs.rain`) từ producer tới bảng ngày SGT và luồng dự báo (`fcst.nwp`) tới `gold.fcst_nwp_daily` (mục 9), theo
`docs/data_flows.md`. Chưa làm: ghép dự báo với quan trắc trong streaming, áp mô hình, chấm điểm liên tục, bản đồ, LightGBM. Thiết kế nhẹ vì máy dùng chung (16 GB RAM, thường chỉ trống 4–5 GB).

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
`scripts/spark-submit-obs-rain.sh` và `docker-compose.yml`.

Bảng Delta nằm ở `data/delta/` trên máy host (bind mount vào `/data/delta`):
`bronze/obs_rain`, `silver/obs_rain_5min`, `silver/obs_rain_hourly`, `gold/obs_rain_daily`, `bronze/fcst_nwp`,
`silver/fcst_nwp_hourly`, `gold/fcst_nwp_daily`, và `_checkpoints/{obs_rain,fcst_nwp}`. File trong đó do container (root)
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
Kafka obs.rain → from_json (event_time từ bản ghi)
  → foreachBatch:
      1. append bronze.obs_rain (kèm topic/partition/offset/timestamp, processed_time), partition event_date_sgt
      2. khử trùng lặp trong lô (bản mới nhất theo ingest_time) → MERGE silver.obs_rain_5min ON (station_id, event_time):
         thêm mới; đổi giá trị và ingest_time không cũ hơn → revision_count + 1
      3. khóa bị chạm → tính lại từ silver 5 phút → MERGE silver.obs_rain_hourly (station_id, hour_start_sgt)
         và gold.obs_rain_daily (station_id, day_sgt), is_label_valid = n_readings ≥ 274
```

- Event time lấy từ bản ghi; ngày/giờ SGT tính theo đầu khoảng (`event_time − interval_s`), cùng quy ước với batch.
- **Không dùng watermark/`dropDuplicatesWithinWatermark`** (bỏ ngày 2026-10-27, xem mục 10.3): dedup stateful theo watermark
  trên `event_time` LOẠI mọi bản ghi có `event_time` cũ hơn watermark, nên replay hay lấp khoảng trống chạy chồng với live
  bị rơi âm thầm, trái `docs/data_flows.md` mục 0.4. Tính đúng dựa vào MERGE idempotent và tính lại toàn bộ khóa bị chạm;
  dedup trong lô bỏ bản trùng cùng micro-batch; điều kiện `ingest_time` ngăn bản cũ (replay) ghi đè bản mới hơn (live).
  Job không còn state nên bộ nhớ không phụ thuộc lượng dữ liệu đã qua. Bảng bronze cũ được thêm cột `processed_time` tự
  động (`mergeSchema`).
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
   `scripts/spark-submit-obs-rain.sh`: `spark.driver.memory=1g`, `-XX:MaxMetaspaceSize=256m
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

## 9. Luồng dự báo: job Spark `scripts/streaming_fcst_nwp.py`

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

Chạy: `docker compose exec spark /app/spark-submit-fcst-nwp.sh [--reset] --trigger available-now` (cùng cấu hình bộ nhớ, gói
như obs.rain qua `SPARK_APP`). **Không chạy song song với job obs.rain trong cùng container**: hai JVM (~1,6 GiB mỗi cái)
vượt giới hạn 2300 MB. Silver có thêm `target_day_sgt`, `source_rank`, `prev_runs_visible`, `revision_count`,
`first/last_ingest_time`; partition `model`, `event_month` như batch. Gold đọc silver theo `event_month` của D và D − 1.

Giới hạn: `selection = latest` chưa làm; bản ghi live (`open_meteo_single_runs`) vào silver với `prev_runs_visible = false`
(cờ cần các lần chạy đã về silver, mục 6.2 data_flows) nên chưa vào gold parity. Một khóa có cả bản live lẫn Previous Runs
lấy giá trị của bản live (hạng cao hơn) và vẫn giữ `prev_runs_visible = true` (data_flows 2.6 cho rằng hai giá trị bằng nhau;
chưa kiểm vì chưa có live trong Kafka). Không có dedup stateful (lý do như mục 6).

### 9.1 Kết quả replay tháng 9/2026 (2026-10-27, Codespace mục 8.1)

```bash
python scripts/replay_to_kafka.py --source fcst --start 2026-09-01 --end 2026-09-30   # 691 200 bản ghi, 34,6 s, 0 lỗi
docker compose exec spark /app/spark-submit-fcst-nwp.sh --reset --trigger available-now   # 7 lô × ≤ 100 000, 2 phút 27 s
python scripts/verify_streaming_vs_gold.py --start 2026-09-01 --end 2026-09-30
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
