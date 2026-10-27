"""Tiện ích dùng chung cho các script chạy trực tiếp (`python scripts/<tên>.py`)."""
import importlib.util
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
