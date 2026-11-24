"""Chuẩn hóa response NEA: mưa 5 phút (kafka_common) và dự báo 24 giờ / 4 ngày (nea_forecast)."""
import json
from datetime import date, datetime

import pytest

from rainfall.common import nea_forecast as nf
from rainfall.common.config import SGT, UTC
from rainfall.common.kafka_common import iso_sgt, nea_station_message, normalize_nea_page
from rainfall.common.paths import ROOT

INGEST = datetime(2026, 10, 25, 1, 0, tzinfo=UTC)


def test_normalize_nea_page_sample():
    body = json.loads((ROOT / "docs/samples/nea_rainfall_date_2026-10-25_page1.json").read_text(encoding="utf-8"))
    msgs, stations = normalize_nea_page(body, "f1", INGEST, "live")
    assert msgs and stations
    keys = [(m["station_id"], m["event_time"]) for m in msgs]
    assert len(keys) == len(set(keys)), "khóa (trạm, mốc) không được trùng"
    ids = {s["id"] for s in stations}
    assert {m["station_id"] for m in msgs} <= ids
    for m in msgs:
        assert m["interval_s"] == 300 and m["source"] == "nea_rainfall" and m["fetch_id"] == "f1"
        assert m["value_mm"] is None or m["value_mm"] >= 0
        assert m["event_time"].endswith("+08:00")


def test_normalize_nea_page_duplicate_key_keeps_first():
    body = {"data": {"readingUnit": "mm", "readingType": "TB1", "stations": [{"id": "S1"}], "readings": [
        {"timestamp": "2026-10-25T08:00:00+08:00", "data": [{"stationId": "S1", "value": 0.2}]},
        {"timestamp": "2026-10-25T00:00:00Z", "data": [{"stationId": "S1", "value": 9.9}]}]}}
    msgs, _ = normalize_nea_page(body, "f", INGEST, "live")
    assert len(msgs) == 1 and msgs[0]["value_mm"] == 0.2


def test_normalize_nea_page_rejects_bad_unit():
    with pytest.raises(ValueError):
        normalize_nea_page({"data": {"readingUnit": "cm", "readings": []}}, "f", INGEST, "live")


def test_station_message_and_iso():
    m = nea_station_message({"id": "S1", "name": "X", "location": {"latitude": 1.3, "longitude": 103.8}}, "2026-10-25",
                            INGEST, "live")
    assert (m["lat"], m["lon"], m["seen_date_sgt"]) == (1.3, 103.8, "2026-10-25")
    assert iso_sgt(datetime(2026, 10, 25, 0, 0, tzinfo=UTC)) == "2026-10-25T08:00:00+08:00"


@pytest.mark.parametrize("text,rain", [("Thundery Showers", True), ("Light Rain", True), ("Partly Cloudy (Day)", False),
                                       (None, False), ("Passing Drizzle", True)])
def test_is_rain(text, rain):
    assert nf.is_rain(text) is rain


def test_overlap_by_day_across_midnight():
    s, e = datetime(2026, 11, 1, 18, tzinfo=SGT), datetime(2026, 11, 2, 6, tzinfo=SGT)
    assert nf._overlap_by_day(s, e) == {date(2026, 11, 1): 6.0, date(2026, 11, 2): 6.0}


def _period(start, end, text):
    return {"timePeriod": {"start": start, "end": end},
            "regions": {r: {"code": "TS" if "Thunder" in text else "PC", "text": text} for r in nf.REGIONS}}


def test_normalize_24h_hours_and_rain():
    body = {"data": {"records": [{
        "timestamp": "2026-11-01T11:30:00+08:00", "updatedTimestamp": "2026-11-01T11:35:00+08:00",
        "general": {"forecast": {"code": "TS"}, "temperature": {"low": 24, "high": 33}},
        "periods": [_period("2026-11-01T12:00:00+08:00", "2026-11-01T18:00:00+08:00", "Thundery Showers"),
                    _period("2026-11-01T18:00:00+08:00", "2026-11-02T06:00:00+08:00", "Partly Cloudy (Night)"),
                    _period("2026-11-02T06:00:00+08:00", "2026-11-02T12:00:00+08:00", "Partly Cloudy (Day)")]}]}}
    rows = nf.normalize(body, "24h", INGEST, "live", "f")
    by = {(r["target_day_sgt"], r["region"]): r for r in rows}
    assert len(rows) == 2 * len(nf.REGIONS)
    d1, d2 = by[("2026-11-01", "west")], by[("2026-11-02", "west")]
    assert d1["hours"] == 12.0 and d1["rain"] is True and d1["codes"] == ["TS", "PC"]
    assert d2["hours"] == 12.0 and d2["rain"] is False
    assert d1["general_code"] == "TS" and d1["t_high"] == 33
    assert d1["issue_time"].startswith("2026-11-01T11:30") and d1["updated_time"].startswith("2026-11-01T11:35")


def test_normalize_4d():
    body = {"data": {"records": [{"timestamp": "2026-11-01T05:30:00+08:00", "forecasts": [
        {"timestamp": "2026-11-02T00:00:00+08:00", "forecast": {"code": "SH", "text": "Showers", "summary": "Showers"},
         "temperature": {"low": 24, "high": 32}},
        {"timestamp": "2026-11-03T00:00:00+08:00", "forecast": {"code": "FW", "text": "Fair & Warm"}}]}]}}
    rows = nf.normalize(body, "4d", INGEST, "live", "f")
    assert [(r["target_day_sgt"], r["region"], r["rain"], r["hours"]) for r in rows] == [
        ("2026-11-02", "all", True, 24.0), ("2026-11-03", "all", False, 24.0)]


def test_normalize_rejects_unexpected():
    with pytest.raises(ValueError):
        nf.normalize({"error": "x"}, "24h", INGEST, "live", "f")
