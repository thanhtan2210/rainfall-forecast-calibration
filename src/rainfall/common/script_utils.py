"""Tiện ích dùng chung cho các module chạy bằng `python -m rainfall.<nhóm>.<module>`."""
import shutil
from pathlib import Path


def swap_dir(tmp: Path, out: Path) -> None:
    """Thay thư mục `out` bằng `tmp` vừa ghi xong. Dùng cho bảng ghi lại toàn bộ bằng DuckDB COPY: OVERWRITE_OR_IGNORE chỉ
    ghi đè file CÙNG TÊN, nên khi lần trước tạo nhiều file part-{i} hơn (số luồng khác) file thừa còn lại và nhân đôi dòng
    (sự cố 2026-11-23: 73 613 khóa trùng ở silver/obs_rain_hourly)."""
    old = out.with_name(out.name + ".old")
    shutil.rmtree(old, ignore_errors=True)
    if out.exists():
        out.rename(old)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp.rename(out)
    shutil.rmtree(old, ignore_errors=True)


def fresh_dir(path: Path) -> Path:
    """Thư mục tạm rỗng `<path>.tmp` để ghi trước khi swap_dir."""
    tmp = path.with_name(path.name + ".tmp")
    shutil.rmtree(tmp, ignore_errors=True)
    return tmp
