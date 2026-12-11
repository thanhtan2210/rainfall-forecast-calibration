# Hiệu chỉnh dự báo mưa trạm Singapore

Hệ thống lấy dự báo mưa của 5 mô hình thời tiết toàn cầu (Open-Meteo: ECMWF IFS, ECMWF AIFS, GFS, GEM, JMA), hiệu chỉnh
theo mưa quan trắc thật ở khoảng 110 trạm NEA (5 phút/lần), rồi tự chấm điểm mọi dự báo khi có số đo. Chạy live trên một
server, chu kỳ 15 phút.

```
NEA mưa 5 phút ─┐                         ┌─ bronze ─ silver ─ gold ─┐
Open-Meteo     ─┼─ Kafka ─ Spark (Delta) ─┤                           ├─ áp mô hình ─ chấm điểm ─ Postgres ─ web
NEA dự báo     ─┘                         └─ (lịch sử: batch DuckDB)  ┘   (cal-v1)     (Brier, BSS, AUC)
```

- **Đầu ra:** P(mưa ≥ 1 / 10 / 25 mm), lượng mưa trung vị và kỳ vọng cho mỗi trạm, hạn 1–7 ngày. Kèm điểm cuộn 30 ngày cho
  mọi nguồn (mô hình hiệu chỉnh, từng mô hình thô, dự báo NEA).
- **Kỹ năng hiện tại** (tập đánh giá 2025-10 → 2026-11, ≥ 1 mm): `cal-v1-pooled` có BSS 0,18 và AUC 0,76. Mọi mô hình thô
  đều có BSS âm. Chi tiết ở [docs/results/baseline_results.md](docs/results/baseline_results.md) và [docs/results/experiment_v2.md](docs/results/experiment_v2.md).

## Cấu trúc

| Thư mục | Nội dung |
|---|---|
| `src/rainfall/common/` | hằng số dùng chung (`config.py`), đường dẫn (`paths.py`), Kafka, SparkSession, Bloom filter, chuẩn hóa dự báo NEA, quy tắc QC |
| `src/rainfall/ingest/` | producer NEA live, collector Open-Meteo / NEA forecast, backfill lịch sử, kiểm tra nguồn (`check_*`), replay vào Kafka |
| `src/rainfall/streaming/` | job Spark: `streaming_obs_rain` (+ `obs_qc`), `streaming_fcst_nwp`, `streaming_fcst_nea`, `streaming_serve_score` (`serve_model`, `serve_forecast`, `serve_scoring`), `streaming_cycle` (cả chu kỳ trong một JVM) |
| `src/rainfall/batch/` | lớp batch DuckDB: `transform_*`, `build_station_cell_map`, `build_training_set` |
| `src/rainfall/model/` | `baseline` (so sánh phương pháp), `train_model` (→ `models/`), `experiment_v2`, `station_clusters`, `analog_forecast` (thử nghiệm) |
| `src/rainfall/serving/` | `sync_postgres` (Delta → Postgres), `alert_heavy_rain`, `dashboard` (Streamlit) |
| `src/rainfall/verify/` | kiểm chứng độc lập: tính lại bằng DuckDB/numpy và so với kết quả của Spark/Postgres |
| `src/rainfall/tools/` | công cụ vận hành (đo RAM, gộp bronze, chụp dashboard…) |
| `tests/` | pytest cho các hàm thuần (chạy local, không cần Spark hay server) |
| `ops/` | `remote.sh` (điều khiển server), `spark-submit-*.sh`, `docker/` (Dockerfile) |
| `sql/`, `config/` | schema Postgres `serving`; cấu hình cảnh báo và ô lưới Open-Meteo |
| `docs/` | phạm vi, nguồn dữ liệu, luồng dữ liệu, vận hành, kết quả mô hình, nhật ký |
| `web/` | web Next.js song ngữ (người dân + `/admin`), đọc Postgres bằng `rf_reader` — xem `web/README.md` |

`data/` và `models/` không nằm trong git: bản chính ở server.

## Chạy local (phát triển)

```bash
python -m venv .venv && .venv/Scripts/pip install -r requirements.txt -e .[dev]   # Linux/macOS: .venv/bin/pip
.venv/Scripts/python -m pytest          # ~10 s; pytest -m slow thêm mô phỏng 24 giờ của Bloom filter (~5 phút)
.venv/Scripts/python -m ruff check src tests
```

Hoặc dùng `make test`, `make lint`. Module chạy bằng `python -m rainfall.<nhóm>.<module> --help`. Local không có Spark và dữ liệu thật,
nên mọi việc với dữ liệu đều chạy trên server.

## Vận hành (server `quantumenia`)

Mọi lệnh chạy từ máy local bằng Git Bash. Server chỉ giữ `data/`, `models/`, `.env`, không giữ code:

```bash
ops/remote.sh build                 # build image từ code local (kể cả chưa commit), tạo lại spark / producer / alert
ops/remote.sh status                # cron, chu kỳ gần nhất, producer, offset Kafka, RAM
ops/remote.sh cycle                 # chạy tay một chu kỳ (Spark + đồng bộ Postgres)
ops/remote.sh py verify.verify_gold # chạy một module trong container Python
ops/remote.sh install-schedule      # cron: chu kỳ 15 phút, Open-Meteo mỗi giờ, dự báo NEA mỗi giờ
```

Chi tiết: [docs/design/architecture.md](docs/design/architecture.md) (kiến trúc, bảng, mô hình, kiểm chứng) và
[docs/operations/streaming_setup.md](docs/operations/streaming_setup.md) (vận hành). Nhật ký thay đổi: [docs/operations/changelog.md](docs/operations/changelog.md).
