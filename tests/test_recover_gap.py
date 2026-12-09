from datetime import datetime, timezone

from rainfall.ingest.recover_gap import last_ok_cycle


def test_last_ok_cycle_skips_errors_and_junk(tmp_path):
    log = tmp_path / "cycle.jsonl"
    log.write_text(
        '{"started": "2026-11-26T12:00:09+00:00", "status": "ok"}\n'
        '{"started": "2026-11-26T12:15:09+00:00", "status": "ok"}\n'
        '{"started": "2026-11-26T12:30:09+00:00", "status": "error"}\n'
        'not json\n', encoding="utf-8")
    assert last_ok_cycle(log) == datetime(2026, 11, 26, 12, 15, 9, tzinfo=timezone.utc)


def test_last_ok_cycle_missing(tmp_path):
    assert last_ok_cycle(tmp_path / "nope.jsonl") is None
