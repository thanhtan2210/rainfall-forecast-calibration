"""Kiểm Single Runs có đủ hạn tới hết ngày thứ 7 cho từng mô hình không (docs/data_flows.md mục 9.1).

Phát hành 08:00 SGT (00Z ngày I) với L = 12 h dùng lần chạy 12Z ngày I−1 trở về trước, nên lần chạy dùng được
mới nhất là 12Z. Ngày mục tiêu hạn 7 kết thúc lúc 24:00 SGT = 16Z ngày I+7, tức cách lần chạy 12Z ngày I−1 là
8 ngày + 4 giờ = 196 giờ. "Đủ" = mọi giờ hiệu lực có lead 1 … 196 giờ đều khác null.

Với mỗi mô hình và mỗi ngày: gọi Single Runs (run=<ngày>T12:00, forecast_days=16, biến precipitation) tại một ô đại
diện (ô nhiều trạm nhất), ghi số giờ khác null, lead lớn nhất khác null và số giờ null trong 1…196.

  .venv/Scripts/python scripts/check_single_runs_coverage.py --start 2026-04-15 --end 2026-10-25
Kết quả: data/interim/single_runs_coverage.json (+ bảng tóm tắt in ra).
"""
import argparse
import importlib.util
import json
import statistics
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
UTC = timezone.utc
URL = "https://single-runs-api.open-meteo.com/v1/forecast"
NEED_LEAD_H = 196


def load_om():
    spec = importlib.util.spec_from_file_location("om_backfill", ROOT / "scripts/backfill_openmeteo_previous_runs.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def call(params: dict) -> dict:
    url = f"{URL}?{urllib.parse.urlencode(params)}"
    for attempt in range(8):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "rainfall-forecast-calibration/0.1"}),
                                        timeout=120) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            raw = e.read()
            try:
                reason = json.loads(raw).get("reason", "")
            except ValueError:
                reason = raw[:100].decode("utf-8", "replace")
            if e.code == 429:
                time.sleep(65)
                continue
            return {"error": True, "http": e.code, "reason": reason}
        except (urllib.error.URLError, TimeoutError, ValueError):
            time.sleep(10 * (attempt + 1))
    return {"error": True, "reason": "hết lượt thử"}


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--start", default="2026-04-15")
    ap.add_argument("--end", help="mặc định hôm qua (UTC)")
    ap.add_argument("--models", nargs="*")
    ap.add_argument("--out", default=str(ROOT / "data/interim/single_runs_coverage.json"))
    ap.add_argument("--sleep", type=float, default=0.4)
    args = ap.parse_args()
    om = load_om()
    end = date.fromisoformat(args.end) if args.end else datetime.now(UTC).date() - timedelta(days=1)
    start = date.fromisoformat(args.start)
    cells = om.build_cells(ROOT / "docs/samples/openmeteo_station_cells_2026-10-25.json",
                           ROOT / "data/raw/nea/rainfall/date=2026-10-24/page-0001.json")
    out: dict[str, list[dict]] = {}
    for m in args.models or om.MODELS:
        cell = max(cells[m], key=lambda c: c["n_stations"])
        rows = []
        d = start
        while d <= end:
            run = datetime.combine(d, datetime.min.time(), UTC) + timedelta(hours=12)
            body = call({"latitude": cell["req_lat"], "longitude": cell["req_lon"], "hourly": "precipitation",
                         "models": m, "timezone": "GMT", "run": f"{run:%Y-%m-%dT%H:%M}", "forecast_days": 16})
            if body.get("error"):
                rows.append({"run": f"{run:%Y-%m-%d}", "status": "unavailable", "reason": body.get("reason", "")[:80]})
            else:
                h = body["hourly"]
                lead = {int((datetime.fromisoformat(t).replace(tzinfo=UTC) - run).total_seconds() // 3600): v
                        for t, v in zip(h["time"], h["precipitation"])}
                nn = [k for k, v in lead.items() if v is not None]
                miss = [k for k in range(1, NEED_LEAD_H + 1) if lead.get(k) is None]
                rows.append({"run": f"{run:%Y-%m-%d}", "status": "ok", "non_null": len(nn),
                             "max_lead_h": max(nn) if nn else None, "missing_1_196": len(miss),
                             "first_missing": miss[0] if miss else None, "cell": f"{cell['lat']},{cell['lon']}"})
            d += timedelta(days=1)
            time.sleep(args.sleep)
        out[m] = rows
        ok = [r for r in rows if r["status"] == "ok"]
        full = [r for r in ok if r["missing_1_196"] == 0]
        print(f"{m}: {len(rows)} ngày thử, {len(ok)} có dữ liệu, {len(full)} đủ tới {NEED_LEAD_H} h", flush=True)
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")

    print("\nmô hình               ngày đủ đầu tiên  số ngày đủ / số ngày có dữ liệu   lead tối đa (min/median/max)   ngày thiếu giữa chuỗi")
    for m, rows in out.items():
        ok = [r for r in rows if r["status"] == "ok" and r["non_null"] > 0]
        full = [r for r in ok if r["missing_1_196"] == 0]
        first_full = full[0]["run"] if full else "-"
        mx = [r["max_lead_h"] for r in ok]
        print(f"{m:22s}{first_full:17s} {len(full):4d} / {len(ok):<4d}   "
              + (f"{min(mx)}/{int(statistics.median(mx))}/{max(mx)}" if mx else "-")
              + f"   {sum(1 for r in ok if 0 < r['missing_1_196'])} ngày thiếu giờ trong 1…196")


if __name__ == "__main__":
    main()
