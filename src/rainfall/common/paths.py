"""Gốc dự án: nơi có data/, models/, config/, docs/, sql/.

RF_ROOT nếu đặt; không thì gốc repo khi chạy từ mã nguồn (src/rainfall/common/paths.py → lên 3 cấp có pyproject.toml);
còn lại là thư mục hiện tại (image Docker: WORKDIR /app chứa data/, config/, docs/, sql/).
"""
import os
from pathlib import Path

_repo = Path(__file__).resolve().parents[3]
ROOT = Path(os.environ["RF_ROOT"]) if os.environ.get("RF_ROOT") else (
    _repo if (_repo / "pyproject.toml").exists() else Path.cwd())
DATA = ROOT / "data"
