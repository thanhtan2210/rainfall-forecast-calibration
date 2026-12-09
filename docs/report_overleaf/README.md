# Báo cáo LaTeX

Báo cáo bài tập lớn theo mẫu báo cáo ĐACN/ĐAKTMT/ĐAMH của Khoa KH&KT Máy tính, ĐH Bách Khoa TP.HCM.

- `main.tex`: cấu hình, trang bìa, đầu/chân trang. **Điền tên thành viên, MSSV, GVHD, mã môn học ở đầu file.**
- `chapters/`: nội dung từng mục (00 trang đầu, 01–08 các mục).
- `references.bib`: tài liệu tham khảo (kiểu IEEEtran).
- `images/`: logo BK (lấy từ file mẫu) và hình chép từ `docs/figures/`.

## Biên dịch

Cần **XeLaTeX** (dùng `fontspec` với font TeX Gyre Termes, có sẵn trong TeX Live và MiKTeX).

- Overleaf: tải cả thư mục `report/` lên, chọn Menu → Compiler → **XeLaTeX**.
- Máy cài TeX Live/MiKTeX: chạy `latexmk` trong thư mục `report/` (file `latexmkrc` đã đặt XeLaTeX + BibTeX).
- Không cài TeX: dùng [Tectonic](https://tectonic-typesetting.github.io/) (một tệp `.exe`, tự tải gói khi cần):
  `tectonic -X compile main.tex` (đã thử, ra `main.pdf` 37 trang, không lỗi, không overfull).
