"""Dự báo NEA (data.gov.sg): 24 giờ theo vùng và 4 ngày toàn đảo → bản ghi phẳng cho topic `fcst.nea` (mục 5.5).

Endpoint `v2/real-time/api/twenty-four-hr-forecast` và `four-day-outlook`, `?date=D` trả MỌI lần phát hành trong ngày D
(24 giờ ~6–12 lần, 4 ngày ~2–3 lần; một trang). Dự báo là MÃ/CHỮ thời tiết (không có xác suất):
  - 24h: 3–4 khoảng (6 giờ/12 giờ) × 5 vùng (north, south, east, west, central) + phần `general` cho 24 giờ;
  - 4 ngày: một dự báo cho mỗi ngày D+1..D+4 (toàn đảo, region = 'all'), kèm nhiệt/ẩm/gió.
Chuẩn hóa: mỗi (sản phẩm, lần phát hành, ngày mục tiêu SGT, vùng) một bản ghi; `codes` = mã các khoảng giao với ngày mục tiêu,
`hours` = số giờ của ngày mục tiêu được phủ; `rain` = có khoảng nào báo mưa (chữ chứa shower/rain/thunder/drizzle).
Chọn lần phát hành và chấm điểm: rainfall.streaming.streaming_fcst_nea, rainfall.streaming.streaming_serve_score.
"""
import json
from datetime import date, datetime, timedelta, timezone

SGT = timezone(timedelta(hours=8))
UTC = timezone.utc
BASE = "https://api-open.data.gov.sg/v2/real-time/api/"
PRODUCTS = {"24h": "twenty-four-hr-forecast", "4d": "four-day-outlook"}
REGIONS = ("north", "south", "east", "west", "central")
# tâm vùng theo metadata vùng của data.gov.sg (PSI region_metadata); trạm → vùng gần nhất
REGION_CENTROIDS = {"west": (1.35735, 103.7), "east": (1.35735, 103.94), "central": (1.35735, 103.82),
                    "south": (1.29587, 103.82), "north": (1.41803, 103.82)}
RAIN_WORDS = ("shower", "rain", "thunder", "drizzle")


def is_rain(text: str | None) -> bool:
    t = (text or "").lower()
    return any(w in t for w in RAIN_WORDS)


def _t(s: str) -> datetime:
    return datetime.fromisoformat(s).astimezone(SGT)


def _overlap_by_day(start: datetime, end: datetime) -> dict[date, float]:
    out, cur = {}, start
    while cur < end:
        nxt = min(end, datetime.combine(cur.date() + timedelta(days=1), datetime.min.time(), SGT))
        out[cur.date()] = out.get(cur.date(), 0.0) + (nxt - cur).total_seconds() / 3600
        cur = nxt
    return out


def _common(rec: dict, product: str, ingest: datetime, mode: str, fetch_id: str) -> dict:
    return {"schema_version": 1, "source": "nea_forecast", "product": product,
            "issue_time": _t(rec["timestamp"]).isoformat(),
            "updated_time": _t(rec.get("updatedTimestamp") or rec["timestamp"]).isoformat(),
            "ingest_time": ingest.astimezone(UTC).isoformat(), "producer_mode": mode, "fetch_id": fetch_id}


def _wx(x: dict) -> dict:
    temp, rh, wind = x.get("temperature") or {}, x.get("relativeHumidity") or {}, x.get("wind") or {}
    sp = wind.get("speed") or {}
    return {"t_high": temp.get("high"), "t_low": temp.get("low"), "rh_high": rh.get("high"), "rh_low": rh.get("low"),
            "wind_dir": wind.get("direction"), "wind_low_kmh": sp.get("low"), "wind_high_kmh": sp.get("high")}


def normalize(body: dict, product: str, ingest: datetime, mode: str, fetch_id: str) -> list[dict]:
    recs = (body.get("data") or {}).get("records")
    if recs is None:
        raise ValueError(f"response NEA forecast không như dự kiến, keys={list(body)}")
    out = []
    for rec in recs:
        c = _common(rec, product, ingest, mode, fetch_id)
        if product == "4d":
            for f in rec.get("forecasts", []):
                fc = f.get("forecast") or {}
                out.append({**c, "target_day_sgt": _t(f["timestamp"]).date().isoformat(), "region": "all",
                            "codes": [fc.get("code")], "texts": [fc.get("summary") or fc.get("text")], "hours": 24.0,
                            "rain": is_rain(fc.get("text")) or is_rain(fc.get("summary")), **_wx(f)})
            continue
        gen = rec.get("general") or {}
        per_day: dict[tuple[date, str], dict] = {}
        for p in rec.get("periods", []):
            tp = p["timePeriod"]
            for day, h in _overlap_by_day(_t(tp["start"]), _t(tp["end"])).items():
                for reg in REGIONS:
                    r = (p.get("regions") or {}).get(reg) or {}
                    k = per_day.setdefault((day, reg), {"codes": [], "texts": [], "hours": 0.0, "rain": False})
                    k["codes"].append(r.get("code"))
                    k["texts"].append(r.get("text"))
                    k["hours"] += h
                    k["rain"] |= is_rain(r.get("text"))
        for (day, reg), k in sorted(per_day.items()):
            out.append({**c, "target_day_sgt": day.isoformat(), "region": reg, **k,
                        "general_code": (gen.get("forecast") or {}).get("code"), **_wx(gen)})
    return out


def fetch(nb, throttle, api_key, product: str, day: date) -> dict:
    """Một ngày phát hành (mọi lần phát hành trong ngày D, một trang). nb = rainfall.ingest.backfill_nea_rainfall."""
    return nb.http_get_json({"date": day.isoformat()}, api_key, throttle, BASE + PRODUCTS[product])


def dumps(body: dict) -> str:
    return json.dumps(body, ensure_ascii=False)
