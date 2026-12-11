# archive/

Mã không còn chạy trong hệ thống hiện tại, giữ lại để tham khảo lịch sử (không xóa, không import từ `src/`).

| Thư mục | Nội dung | Thay bằng |
|---|---|---|
| `streamlit_dashboard/` | Dashboard Streamlit của bản MVP (`dashboard.py`), công cụ chụp màn hình (`dashboard_screenshot.py`) và ảnh mẫu | Web Next.js trong `web/` (`ops/remote.sh build-web`) |

Chạy lại dashboard cũ (cần `pip install streamlit pydeck` và dữ liệu Delta local):
`PYTHONPATH=src streamlit run archive/streamlit_dashboard/dashboard.py`
