# Rainline: hiệu chỉnh dự báo mưa theo trạm bằng kiến trúc xử lý dòng

[![CI](https://github.com/thanhtan2210/rainfall-forecast-calibration/actions/workflows/ci.yml/badge.svg)](https://github.com/thanhtan2210/rainfall-forecast-calibration/actions/workflows/ci.yml)

Hệ thống dự báo mưa 1–3 ngày tới cho 33 trạm khí tượng ở Việt Nam: hiệu chỉnh dự báo của các mô hình thời tiết toàn cầu theo
mưa đo tại trạm, công bố xác suất mưa và tự chấm điểm khi có số đo. Phiên bản đầu làm cho Singapore (khoảng 90 trạm NEA,
5 phút/lần), hiện vẫn chạy như phần thêm. Phần kiến trúc bên dưới mô tả bản Singapore.

Bài tập lớn môn Dữ liệu lớn (CO3137), Trường Đại học Bách Khoa – ĐHQG TP.HCM.

| Sản phẩm | Liên kết |
| --- | --- |
| Báo cáo | [docs/report/main.pdf](docs/report/main.pdf) |
| Slide | [docs/slides/rainline_slides.pptx](docs/slides/rainline_slides.pptx) |
| Web (đang chạy) | <https://quantumenia.taila0fc26.ts.net:10000> |

## Kết quả chính

**Việt Nam** (kiểm tra 5/4–16/12/2026, 17.208 dòng, 33 trạm; [docs/results/vn_holdout.json](docs/results/vn_holdout.json)):

- Mưa ≥ 1 mm, trước 1 ngày: đúng **81,9%** (KTC 95%: 79,7–84,1%), so với 65,6% nếu luôn đoán không mưa và 62,3% của dự báo thô.
- Khi hệ thống đưa ra kết luận (60% trường hợp): đúng 93%.
- Hạn chế: chỉ bắt được 47% số ngày mưa ≥ 10 mm; giai đoạn kiểm tra đã được chấm hơn một lần.

**Singapore:**

- **Dự báo thô không dùng trực tiếp được:** cả 5 mô hình có Brier Skill Score âm (−0,74 đến −1,32) so với khí hậu của trạm.
- **Hiệu chỉnh** (`cal-v1-pooled`, logistic + OLS): BSS **0,180**, ROC AUC **0,759** cho hạn 1–5 ngày trên một năm kiểm
  định (≥ 1 mm). Chi tiết: [docs/results/baseline_results.md](docs/results/baseline_results.md).
- **Tính đúng của pipeline:** streaming trùng từng khóa với một pipeline batch viết độc lập (13/13, 10/10 PASS); kết quả
  không phụ thuộc thứ tự dữ liệu đến; dữ liệu huấn luyện không rò rỉ thông tin tương lai.

## Kiến trúc

```text
NEA mưa 5 phút ─┐                              ┌─ bronze ─ silver ─ gold ─┐
Open-Meteo     ─┼─ Kafka ─ Spark Structured ───┤                           ├─ áp mô hình ─ chấm điểm ─ Postgres ─ web Next.js
NEA bản tin    ─┘          Streaming (Delta)   └─ (lịch sử: replay cùng topic)    (cal-v1)    (Brier, BSS, AUC)
                  └─ rf-alert (đường nhanh): mưa hiện tại 30 s, cảnh báo mưa lớn ─────────────────┘
```

Kappa + lakehouse: dữ liệu lịch sử đi qua đúng đường xử lý của dữ liệu live. Tính đúng dựa vào MERGE lũy đẳng theo khóa tự
nhiên (không dùng watermark). Chi tiết: [docs/design/architecture.md](docs/design/architecture.md).

## Công nghệ

| Lớp | Công nghệ |
| --- | --- |
| Log sự kiện | Apache Kafka 3.8 (KRaft) |
| Xử lý dòng | Apache Spark 3.5 Structured Streaming, Delta Lake 3.2 |
| Batch tham chiếu, kiểm chứng | DuckDB, PyArrow, NumPy |
| Mô hình | scikit-learn (hồi quy logistic, OLS) |
| Phục vụ | PostgreSQL 16, Next.js 15 (next-intl, MapLibre) |
| Hạ tầng | Docker Compose, cron, Tailscale Funnel |

## Cấu trúc thư mục

```text
.
├── src/rainfall/          # package Python
│   ├── common/            #   hằng số, đường dẫn, Kafka, SparkSession, Bloom filter, quy tắc QC
│   ├── ingest/            #   producer live, collector, backfill lịch sử, replay vào Kafka, kiểm tra nguồn
│   ├── streaming/         #   job Spark: obs, fcst, nea, serve (áp mô hình, chấm điểm), streaming_cycle
│   ├── batch/             #   pipeline batch DuckDB, thống kê lịch sử, bài viết tự động
│   ├── model/             #   baseline, train_model, mô hình theo vùng, các thí nghiệm
│   ├── serving/           #   sync_postgres, alert_heavy_rain, region_forecast
│   ├── verify/            #   kiểm chứng độc lập (DuckDB/NumPy so với Spark/Postgres)
│   └── tools/             #   công cụ vận hành
├── tests/                 # pytest cho các hàm thuần (không cần Spark hay server)
├── web/                   # web Next.js song ngữ (xem web/README.md)
├── sql/                   # schema Postgres: serving, web, blog
├── config/                # cảnh báo mưa lớn, ô lưới Open-Meteo
├── ops/                   # remote.sh (điều khiển server), spark-submit, Dockerfile
├── docs/
│   ├── design/            #   phạm vi, kiến trúc, nguồn dữ liệu, luồng dữ liệu
│   ├── results/           #   kết quả baseline và thí nghiệm
│   ├── operations/        #   vận hành streaming, nhật ký thay đổi
│   ├── samples/           #   response API mẫu (dùng trong test)
│   ├── report/main.pdf    #   báo cáo
│   └── slides/            #   slide thuyết trình
├── archive/               # mã cũ không còn chạy (dashboard Streamlit)
├── docker-compose.yml     # Kafka, Spark, producer, rf-alert, web
├── Makefile · pyproject.toml · requirements.txt · .env.example
```

`data/` và `models/` không nằm trong git; bản chính ở server.

## Cài đặt và kiểm thử (local)

Cần Python ≥ 3.12 và Node 24 (tối thiểu 22).

```bash
make setup          # tạo .venv, cài requirements.txt và package ở chế độ editable
make test           # pytest (~10 s); make test-all thêm kiểm thử chậm
make lint           # ruff
make web-install    # npm ci trong web/
make check          # lint + test + web lint + web typecheck (giống CI)
```

Không có `make` (Windows): `python -m venv .venv`, `.venv/Scripts/pip install -r requirements.txt -e .[dev]`,
`.venv/Scripts/python -m pytest`, `.venv/Scripts/python -m ruff check src tests`.

Chạy một module: `python -m rainfall.<nhóm>.<module> --help`. Local không có Spark và dữ liệu thật, nên việc với dữ liệu chạy trên server.

Biến môi trường: chép [.env.example](.env.example) thành `.env` (không commit).

## Vận hành (server)

Mọi lệnh chạy từ máy local (Git Bash). Server chỉ giữ `data/`, `models/`, `.env`; code được đóng thành image khi build.

```bash
ops/remote.sh build                 # build image từ code local, tạo lại spark / producer / alert
ops/remote.sh build-web             # build và chạy web
ops/remote.sh status                # cron, chu kỳ gần nhất, producer, offset Kafka, RAM
ops/remote.sh cycle                 # chạy tay một chu kỳ (Spark + đồng bộ Postgres)
ops/remote.sh py verify.verify_gold # chạy một module trong container Python
ops/remote.sh install-schedule      # cài lịch cron
```

Chi tiết vận hành: [docs/operations/streaming_setup.md](docs/operations/streaming_setup.md). Nhật ký thay đổi:
[docs/operations/changelog.md](docs/operations/changelog.md). Mục lục tài liệu: [docs/README.md](docs/README.md).

## Giấy phép

[LICENSE](LICENSE).
