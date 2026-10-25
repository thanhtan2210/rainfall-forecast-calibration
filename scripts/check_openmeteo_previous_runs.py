"""Xác định `previous_dayN` của Open-Meteo Previous Runs lấy từ lần chạy nào.

So khớp từng giờ (giờ có mưa > 0) của `precipitation_previous_dayN` với các lần chạy lấy từ
Single Runs API (có từ ~05/2026), in ra các lead (giờ) khớp. Chỉ dùng thư viện chuẩn.

Dùng: python scripts/check_openmeteo_previous_runs.py <model> <YYYY-MM-DD UTC> [bước giờ giữa các lần chạy, mặc định 6]
Ví dụ: python scripts/check_openmeteo_previous_runs.py gfs_seamless 2026-10-21
"""
import json, sys, time, urllib.request
from datetime import datetime, timedelta

LAT, LON = 1.3521, 103.8198
model = sys.argv[1]
target = sys.argv[2]  # YYYY-MM-DD (UTC)
step_h = int(sys.argv[3]) if len(sys.argv) > 3 else 6


def get(url):
    for _ in range(5):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "rainfall-forecast-calibration/0.1"}), timeout=60) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code == 429:
                time.sleep(10); continue
            print('HTTP', e.code, url[-60:], e.read()[:150], file=sys.stderr)
            return {}
    raise RuntimeError(url)


vars_ = ",".join(["precipitation"] + [f"precipitation_previous_day{n}" for n in range(1, 8)])
prev = get(f"https://previous-runs-api.open-meteo.com/v1/forecast?latitude={LAT}&longitude={LON}"
           f"&hourly={vars_}&models={model}&timezone=GMT&start_date={target}&end_date={target}")
times = prev["hourly"]["time"]
t0 = datetime.fromisoformat(target)
runs = {}
init = t0 - timedelta(days=8)
while init <= t0 + timedelta(hours=18):
    d = get(f"https://single-runs-api.open-meteo.com/v1/forecast?latitude={LAT}&longitude={LON}"
            f"&hourly=precipitation&models={model}&run={init:%Y-%m-%dT%H:%M}&forecast_days=10")
    h = d.get("hourly", {})
    runs[init] = dict(zip(h.get("time", []), h.get("precipitation", [])))
    init += timedelta(hours=step_h)
    time.sleep(0.3)

out = {}
for n in range(0, 8):
    key = "precipitation" if n == 0 else f"precipitation_previous_day{n}"
    leads = []
    for i, t in enumerate(times):
        v = prev["hourly"][key][i]
        if v is None or v == 0:
            leads.append(None); continue
        cand = [int((datetime.fromisoformat(t) - r).total_seconds() // 3600)
                for r, vals in runs.items() if vals.get(t) is not None and abs(vals[t] - v) < 1e-6
                and datetime.fromisoformat(t) > r]
        leads.append(cand)
    out[n] = leads
    print(f"day{n}:", " ".join(f"{t[11:13]}Z->{c}" for t, c in zip(times, leads) if c is not None))
