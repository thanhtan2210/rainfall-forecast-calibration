"""Kiểm tra tính khả thi nguồn NEA gió / nhiệt / ẩm 1 phút (data.gov.sg), trước khi xây luồng `obs.met` (mục 5.4).

Bốn endpoint `api-open.data.gov.sg/v2/real-time/api/<biến>`: air-temperature, relative-humidity, wind-speed,
wind-direction. Cùng định dạng với rainfall (readings[].data[] theo stationId, `?date=` phân trang 25 mốc/trang, mới
nhất trước). Đo:
  - độ trễ: mốc mới nhất của endpoint "latest" so với lúc gọi (gọi --latency-polls lần, cách 60 s);
  - đầy đủ: --days ngày gần nhất tải trọn (≈ 58 trang/biến/ngày) → số trạm, số phút phân biệt / 1440 theo trạm-ngày,
    mốc trùng, null, mốc lệch phút (giây ≠ 0), khoảng giá trị và giá trị ngoài miền vật lý;
  - lịch sử: trang 1 ngày 01/06 mỗi năm --history-years → có dữ liệu không, bao nhiêu trạm, nhịp mốc;
  - trạm met trùng trạm mưa (data/gold/station_cell_map) và khoảng cách tới trạm mưa gần nhất.
Dữ liệu thô: data/raw/nea/met/<biến>/date=D/page-*.json (chạy lại dùng lại); báo cáo: data/raw/nea/met/_report.json.

  python scripts/check_nea_met.py [--days 3] [--history-years 2016-2026] [--latency-polls 5]
"""
import argparse
import io
import json
import math
import os
import sys
import time
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from script_utils import load_script  # noqa: E402

SGT = timezone(timedelta(hours=8))
UTC = timezone.utc
BASE = "https://api-open.data.gov.sg/v2/real-time/api/"
# biến → (đơn vị mong đợi, miền vật lý hợp lệ). Gió: NEA công bố trung bình 10 phút, cập nhật mỗi phút, đơn vị knot.
VARS = {
    "air-temperature": ("deg C", 15.0, 40.0),
    "relative-humidity": ("percentage", 0.0, 100.0),
    "wind-speed": ("knots", 0.0, 80.0),
    "wind-direction": ("degrees", 0.0, 360.0),
}


def haversine_km(a, b):
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * 6371.0 * math.asin(math.sqrt(h))


def pct(xs, q):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(q * len(xs)))] if xs else None


def analyze_day(day_dir: Path, unit: str, lo: float, hi: float) -> dict:
    vals = defaultdict(dict)                  # trạm → {phút: value}
    stations, types, units = {}, set(), set()
    dup = nulls = off_minute = n = 0
    for p in sorted(day_dir.glob("page-*.json")):
        d = json.loads(p.read_text(encoding="utf-8"))["data"]
        types.add(d.get("readingType"))
        units.add(d.get("readingUnit"))
        for s in d.get("stations", []):
            loc = s.get("location") or {}
            stations[s["id"]] = (loc.get("latitude"), loc.get("longitude"), s.get("name"))
        for r in d["readings"]:
            ts = datetime.fromisoformat(r["timestamp"])
            off_minute += ts.second != 0
            minute = ts.replace(second=0)
            for x in r["data"]:
                n += 1
                if x.get("value") is None:
                    nulls += 1
                    continue
                if minute in vals[x["stationId"]]:
                    dup += 1
                vals[x["stationId"]][minute] = float(x["value"])
    allv = [v for m in vals.values() for v in m.values()]
    return {"stations": stations, "types": types, "units": units, "records": n, "dup": dup, "nulls": nulls,
            "off_minute_readings": off_minute,
            "coverage": {st: len(m) / 1440 for st, m in vals.items()},
            "min": min(allv, default=None), "max": max(allv, default=None), "p01": pct(allv, 0.01), "p99": pct(allv, 0.99),
            "out_of_range": sum(not (lo <= v <= hi) for v in allv), "unit_ok": units == {unit}}


def rain_stations() -> dict:
    try:
        import pyarrow.parquet as pq
        t = pq.read_table(ROOT / "data/gold/station_cell_map").to_pylist()
        return {r["station_id"]: (r["station_lat"], r["station_lon"]) for r in t}
    except Exception as e:                                   # noqa: BLE001
        print(f"  (không đọc được station_cell_map: {e})")
        return {}


def main() -> None:
    for s in (sys.stdout, sys.stderr):
        if isinstance(s, io.TextIOWrapper):
            s.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--days", type=int, default=3, help="số ngày gần nhất (tới hôm qua SGT) tải trọn")
    ap.add_argument("--history-years", default="2016-2026")
    ap.add_argument("--latency-polls", type=int, default=5)
    ap.add_argument("--data-dir", default=str(ROOT / "data"))
    args = ap.parse_args()
    nb = load_script("nea_backfill", ROOT / "scripts/backfill_nea_rainfall.py")
    api_key = os.environ.get("DATA_GOV_SG_API_KEY") or None
    throttle = nb.Throttle(base=1.8 if not api_key else 0.6, floor=1.8 if not api_key else 0.6)
    raw = Path(args.data_dir) / "raw/nea/met"
    report: dict = {"checked_at": datetime.now(UTC).isoformat(), "vars": {}}

    # 1. độ trễ của "latest"
    lat = defaultdict(list)
    for i in range(args.latency_polls):
        for v in VARS:
            body = nb.http_get_json({}, api_key, throttle, BASE + v)
            ts = datetime.fromisoformat(body["data"]["readings"][0]["timestamp"])
            lat[v].append((datetime.now(UTC) - ts).total_seconds())
        if i + 1 < args.latency_polls:
            time.sleep(60)
    print("== Độ trễ endpoint latest (giây, lúc gọi − mốc mới nhất)")
    for v, xs in lat.items():
        print(f"  {v:18s} min {min(xs):5.0f}  trung vị {sorted(xs)[len(xs) // 2]:5.0f}  max {max(xs):5.0f}")
        report["vars"].setdefault(v, {})["latency_s"] = xs

    # 2. đầy đủ trên các ngày gần nhất
    today = datetime.now(SGT).date()
    days = [today - timedelta(days=k) for k in range(args.days, 0, -1)]
    rs = rain_stations()
    print(f"\n== Đầy đủ {days[0]} → {days[-1]}")
    for v, (unit, lo, hi) in VARS.items():
        per_day = []
        for d in days:
            nb.fetch_day(raw / v, d, api_key, throttle, BASE + v)
            per_day.append((d, analyze_day(raw / v / f"date={d}", unit, lo, hi)))
        sts = {}
        for _, a in per_day:
            sts.update(a["stations"])
        cov = [c for _, a in per_day for c in a["coverage"].values()]
        silent = sorted({st for _, a in per_day for st in a["stations"] if st not in a["coverage"]})
        print(f"  {v}: {len(sts)} trạm khai báo; readingType {sorted(set().union(*(a['types'] for _, a in per_day)))}, "
              f"đơn vị đúng {all(a['unit_ok'] for _, a in per_day)}")
        for d, a in per_day:
            c = sorted(a["coverage"].values())
            print(f"    {d}: {a['records']:,} bản ghi, {len(a['coverage'])} trạm có số, phủ phút trung vị "
                  f"{c[len(c) // 2]:.1%} (min {c[0]:.1%}), trùng {a['dup']}, null {a['nulls']}, mốc lệch phút "
                  f"{a['off_minute_readings']}, ngoài miền {a['out_of_range']}, giá trị [{a['min']}, {a['max']}] "
                  f"p01 {a['p01']} p99 {a['p99']}")
        near = {}
        for st, (la, lo_, _) in sts.items():
            if la is not None and rs:
                best = min(rs.items(), key=lambda kv: haversine_km((la, lo_), kv[1]))
                near[st] = (best[0], round(haversine_km((la, lo_), best[1]), 2))
        same = sorted(st for st in sts if st in rs)
        print(f"    trạm trùng mã với trạm mưa: {len(same)}/{len(sts)}; khoảng cách tới trạm mưa gần nhất trung vị "
              f"{pct([x[1] for x in near.values()], 0.5)} km; không có số cả ngày: {silent}")
        report["vars"][v].update({
            "stations": {st: {"lat": a[0], "lon": a[1], "name": a[2], "nearest_rain": near.get(st)} for st, a in sts.items()},
            "days": {str(d): {k: a[k] for k in ("records", "dup", "nulls", "off_minute_readings", "out_of_range",
                                                 "min", "max", "p01", "p99")} | {"coverage": a["coverage"]}
                     for d, a in per_day},
            "coverage_median": pct(cov, 0.5)})

    # 3. lịch sử
    y0, y1 = map(int, args.history_years.split("-"))
    print(f"\n== Lịch sử: trang 1 của ngày 01/06 mỗi năm {y0}–{y1}")
    for v in VARS:
        hist = {}
        for y in range(y0, y1 + 1):
            d = date(y, 6, 1)
            if d >= today:
                continue
            try:
                body = nb.http_get_json({"date": d.isoformat()}, api_key, throttle, BASE + v)
                r = body["data"]["readings"]
                ts = [datetime.fromisoformat(x["timestamp"]) for x in r]
                step = sorted({round((a - b).total_seconds()) for a, b in zip(ts, ts[1:])})
                hist[y] = {"readings": len(r), "stations": len(body["data"].get("stations", [])), "step_s": step[:3],
                           "paged": bool(body["data"].get("paginationToken"))}
            except nb.NoData:
                hist[y] = None
        print(f"  {v}: " + ", ".join(f"{y}: " + ("—" if h is None else f"{h['stations']} trạm, nhịp {h['step_s']} s"
                                                 + ("" if h["paged"] else " (1 trang)")) for y, h in hist.items()))
        report["vars"][v]["history"] = hist

    (raw / "_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    print(f"\nBáo cáo: {raw / '_report.json'}")


if __name__ == "__main__":
    main()
