"""normalize bỏ bản ghi có issue_time sau lúc tải (lần chạy mô hình chưa có) — làm mới Previous Runs không lộ tương lai."""
from datetime import datetime, timedelta

from rainfall.common.config import UTC
from rainfall.ingest.backfill_openmeteo_previous_runs import normalize


def test_drop_records_whose_issue_time_is_after_ingest():
    ingest = datetime(2026, 11, 24, 0, 20, tzinfo=UTC)
    times = [ingest.replace(minute=0) + timedelta(hours=h) for h in range(-48, 24 * 8)]
    hourly = {"time": [t.strftime("%Y-%m-%dT%H:%M") for t in times]}
    for n in range(8):
        sfx = "" if n == 0 else f"_previous_day{n}"
        hourly["precipitation" + sfx] = [0.1] * len(times)
        hourly["wind_speed_10m" + sfx] = [None] * len(times)
        hourly["wind_direction_10m" + sfx] = [None] * len(times)
    table, _ = normalize("gem_global", {"lat": 1.35, "lon": 103.65}, {"hourly": hourly}, ingest, "t")
    rows = table.to_pylist()
    assert rows, "phải còn bản ghi"
    assert max(r["issue_time"] for r in rows) <= ingest
    # quy tắc B: previous_day1 ở giờ hiệu lực V ứng với lần chạy ≤ V − 24 h (lưới 6 giờ).
    # V = 12Z hôm nay → lần chạy 12Z hôm qua, phát hành 00Z hôm nay ≤ lúc tải → còn
    ok = ingest.replace(hour=12, minute=0)
    assert any(r["previous_day"] == 1 and r["event_time"] == ok and r["issue_time"] == ingest.replace(minute=0) for r in rows)
    # V = 18Z hôm nay → lần chạy 18Z hôm qua, phát hành 06Z hôm nay > lúc tải → bỏ
    assert not any(r["previous_day"] == 1 and r["event_time"] == ok + timedelta(hours=6) for r in rows)
    # previous_day7 ở V = 12Z sau 6 ngày → lần chạy 12Z hôm qua → còn; ở V sau 7 ngày cần lần chạy 12Z hôm nay → bỏ
    assert any(r["previous_day"] == 7 and r["event_time"] == ok + timedelta(days=6) for r in rows)
    assert not any(r["previous_day"] == 7 and r["event_time"] == ok + timedelta(days=7) for r in rows)
