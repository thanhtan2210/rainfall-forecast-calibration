# Web (sắp làm)

Giao diện Next.js. Nguồn dữ liệu duy nhất: Postgres `rainfall.serving`, kết nối bằng role chỉ đọc `rf_reader`
(DSN `RF_PG_READER_DSN` trong `.env` trên server). Web không import code Python và không đọc Delta trực tiếp.
Bảng và khóa: [docs/architecture.md](../docs/architecture.md) mục 1.
