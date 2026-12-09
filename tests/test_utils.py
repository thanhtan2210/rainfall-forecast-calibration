"""Tiện ích dùng chung: swap_dir, Checker, ROOT; vector/LSH của analog_forecast."""
import numpy as np

from rainfall.common.paths import ROOT
from rainfall.common.script_utils import fresh_dir, swap_dir
from rainfall.model.analog_forecast import LSH, vectors
from rainfall.verify._check import Checker


def test_swap_dir_replaces_whole_dir(tmp_path):
    out = tmp_path / "table"
    out.mkdir()
    for i in range(3):
        (out / f"part-{i}.parquet").write_text("old")
    tmp = fresh_dir(out)
    tmp.mkdir()
    (tmp / "part-0.parquet").write_text("new")
    swap_dir(tmp, out)
    assert sorted(p.name for p in out.iterdir()) == ["part-0.parquet"]           # không còn part thừa
    assert (out / "part-0.parquet").read_text() == "new"
    assert not tmp.exists() and not out.with_name("table.old").exists()


def test_checker(capsys):
    c = Checker()
    c(True, "a")
    c.named("b", False, "chi tiết")
    assert c.fails == 1 and c.summary() == 1
    out = capsys.readouterr().out
    assert "PASS  a" in out and "FAIL  b  — chi tiết" in out and "Tổng: 1 PASS, 1 FAIL" in out
    assert Checker().summary() == 0


def test_root_is_repo():
    assert (ROOT / "pyproject.toml").exists() and (ROOT / "src/rainfall").is_dir()


def test_vectors_fill_missing():
    F = np.full((2, 5, 5), np.nan)
    F[0, 0, :] = 1.0          # chỉ mô hình đầu có dữ liệu → mọi mô hình cùng hạn lấy giá trị đó
    F[1, :, 0] = 3.0          # chỉ hạn 1 có dữ liệu → hạn khác lấy trung bình cả vector
    V = vectors(F)
    assert np.allclose(V[0], np.log1p(1.0)) and np.allclose(V[1], np.log1p(3.0))


def test_lsh_finds_near_neighbour():
    rng = np.random.default_rng(1)
    X = rng.normal(size=(2000, 25))
    Q = X[:50] + rng.normal(scale=0.01, size=(50, 25))   # truy vấn gần như trùng một điểm thư viện
    lsh = LSH(X, tables=20, bits=4, w=8.0)
    cands = lsh.candidates(Q)
    assert sum(i in c for i, c in enumerate(cands)) >= 48
