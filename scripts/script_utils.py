"""Tiện ích dùng chung cho các script chạy trực tiếp (`python scripts/<tên>.py`)."""
import importlib.util
import shutil
from pathlib import Path
from types import ModuleType


def load_script(name: str, path: Path) -> ModuleType:
    """Nạp một file .py làm module (không cần package / sys.path), ví dụ các hàm của script backfill."""
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"không nạp được module '{name}' từ {path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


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
