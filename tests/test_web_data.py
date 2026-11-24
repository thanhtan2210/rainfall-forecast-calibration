"""Lớp dữ liệu cho web: thống kê lịch sử (batch.build_history_stats), cửa sổ đồng bộ, mưa mới nhất (alert_heavy_rain.Latest)."""
from datetime import date, datetime, timedelta

import duckdb
import pytest

from rainfall.batch.build_history_stats import build
from rainfall.common.config import UTC
from rainfall.serving.alert_heavy_rain import Latest
from rainfall.serving.sync_postgres import months_between


def test_months_between():
    assert months_between(datetime(2026, 11, 29), datetime(2027, 1, 2)) == ["2026-11", "2026-12", "2027-01"]
    assert months_between(datetime(2026, 5, 1), datetime(2026, 5, 31)) == ["2026-05"]


def _batch(tmp_path, rows):
    con = duckdb.connect()
    con.execute("CREATE TABLE t (station_id VARCHAR, day_sgt DATE, rain_mm DOUBLE, is_final BOOLEAN, is_label_valid BOOLEAN)")
    con.executemany("INSERT INTO t VALUES (?, ?, ?, ?, ?)", rows)
    out = tmp_path / "gold/obs_rain_daily"
    out.mkdir(parents=True)
    con.execute(f"COPY (SELECT *, strftime(day_sgt, '%Y-%m') AS month FROM t) TO '{out.as_posix()}' "
                "(FORMAT parquet, PARTITION_BY (month))")


def test_build_history_stats(tmp_path):
    d = date(2025, 1, 1)
    rows = [("S1", d + timedelta(days=i), float(v), True, True) for i, v in enumerate([0, 2, 12, 30, 30])]
    rows += [("S1", date(2025, 1, 20), 99.0, True, False),       # nhãn không hợp lệ → bỏ
             ("S2", d, 5.0, True, True), ("S2", date(2025, 2, 1), 0.5, True, True)]
    _batch(tmp_path, rows)
    r = build(tmp_path)
    assert r["history_station_month"] == 3 and r["history_island_day"] == 6
    con = duckdb.connect()
    sm = {(s, m): row for s, m, *row in con.execute(
        f"SELECT station_id, month, n_days, rain_mm, wet_days, days_ge_10, days_ge_25, max_day_mm, max_day "
        f"FROM read_parquet('{(tmp_path / 'gold/history_station_month').as_posix()}/*.parquet')").fetchall()}
    assert sm[("S1", 1)] == [5, 74.0, 4, 3, 2, 30.0, date(2025, 1, 4)]          # max đầu tiên đạt 30 mm
    isl = dict(con.execute(f"SELECT day_sgt, wet_frac FROM read_parquet('{(tmp_path / 'gold/history_island_day').as_posix()}/*.parquet')").fetchall())
    assert isl[d] == pytest.approx(0.5)                                          # S1 0 mm, S2 5 mm


def test_latest_windows_and_revision():
    lt = Latest()
    t0 = datetime(2026, 11, 24, 15, 0, tzinfo=UTC)                               # 23:00 SGT
    for k in range(24):                                                         # 2 giờ, mỗi mốc 1 mm
        lt.update("S1", t0 + timedelta(minutes=5 * k), 1.0)
    lt.update("S1", t0 + timedelta(minutes=5 * 23), 3.0)                         # sửa giá trị mốc cuối: ghi đè, không cộng
    now = t0 + timedelta(minutes=5 * 23, seconds=30)
    r = lt.row("S1", now)
    assert r["rain_5min"] == 3.0 and r["rain_1h"] == 14.0 and r["rain_3h"] == 26.0
    assert r["today_sgt"] == date(2026, 11, 25) and r["rain_today"] == 13.0      # 11 mốc 00:05 … 00:55 SGT (10 × 1 + 3); mốc 00:00 thuộc hôm trước
    assert lt.dirty == {"S1"}
