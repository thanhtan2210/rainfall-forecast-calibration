# Web: Mưa Singapore (Next.js)

Trang web cho người dân, song ngữ Việt / Anh (`/vi/…`, `/en/…`). Dữ liệu duy nhất lấy từ Postgres `rainfall`: các view `web.*` và bảng `serving.*`, kết nối bằng role chỉ đọc `rf_reader` (`RF_PG_READER_DSN`). Web không đọc Delta và không import code Python.

| Trang | Nội dung |
|---|---|
| `/` | Tổng quan hôm nay: số trạm đang mưa, cảnh báo, bản đồ mưa 1 giờ, 7 ngày tới, tìm trạm |
| `/now` | Bản đồ mưa 5 phút / 1 giờ / 3 giờ / từ 00:00, tự làm mới mỗi 60 giây (`/api/live` ← `serving.obs_latest`) |
| `/forecast` | Bản đồ P(≥ 1 / 10 / 25 mm) hoặc lượng mưa, ngày +1…+7 |
| `/station/[id]` | Mưa hôm nay (5 phút), 48 giờ, dự báo 7 ngày, 30 ngày, dự báo trước đây so với thực tế |
| `/alerts` | Cảnh báo mưa lớn đang diễn ra và trong 7 ngày |
| `/history` | Theo tháng so với trung bình nhiều năm; bản đồ tổng mưa năm; xếp hạng trạm; những ngày mưa lớn nhất (từ 2016) |
| `/accuracy` | Biểu đồ reliability; BSS so với NEA và mô hình thô trên cùng giai đoạn; cách hoạt động |
| `/admin/{ops,models,data}` | Nội bộ, Basic Auth (`RF_WEB_ADMIN_PASSWORD`): vận hành, so sánh CURRENT / SHADOW, chất lượng dữ liệu |

**Dự báo hiển thị là CURRENT áp lên `selection = latest`** (lần chạy mô hình mới nhất). Lý do ở `docs/operations/changelog.md` mục 15.

## Chạy

```bash
npm ci
npm run dev                  # cần RF_PG_READER_DSN (ssh -L 15432:127.0.0.1:5432 thanhtan@quantumenia, sửa cổng trong DSN)
npm run typecheck && npm run lint
npm run test:data            # số liệu của web = SQL độc lập (Postgres thật, RF_PG_READER_DSN)
npm run e2e                  # 10 trang × 2 ngôn ngữ (WEB_URL, WEB_ADMIN_PASSWORD), cần chromium của Playwright
```

**Trên server:**
- `ops/remote.sh build-web` build image `rf-web:local` (giữ khóa chu kỳ, vì `next build` cần khoảng 1 GB RAM) rồi tạo lại container `rf-web`, chạy ở `127.0.0.1:3100`, giới hạn 256 MB.
- Truy cập qua Tailscale: `sudo tailscale serve --bg --https=10000 http://127.0.0.1:3100` (cổng 443 dành cho Kuma, 8443 cho Grafana).

**Ghi chú kỹ thuật:**
- MapLibre 6 (ESM) cần file worker: `npm run copyworker` (tự chạy trước `dev` / `build`) copy vào `public/`.
- Bảng màu theo skill dataviz: thang xanh tuần tự cho xác suất và lượng mưa; màu trạng thái luôn đi kèm nhãn.
