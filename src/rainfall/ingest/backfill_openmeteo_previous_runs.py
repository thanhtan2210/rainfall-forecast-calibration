"""Backfill Open-Meteo Previous Runs → bronze Parquet (kèm init_time theo quy tắc B), chạy tiếp được.

Theo docs/design/data_flows.md mục 2: 5 mô hình × 24 ô lưới × previous_day0..7 × biến theo giờ, từ
2024-01-25 đến hôm qua (UTC). Biến: precipitation (mm), wind_speed_10m (m/s), wind_direction_10m (°)
lấy từ API; wind_u_10m, wind_v_10m (m/s) TÍNH từ tốc độ + hướng (API không có hậu tố
`_previous_dayN` cho thành phần u/v): u = −s·sin θ, v = −s·cos θ (θ = hướng gió đến, độ).

Ô lưới: gọi bằng tọa độ **một trạm NEA đại diện** của từng ô (trạm có mã nhỏ nhất ánh xạ vào ô đó),
không phải tọa độ tâm ô — Open-Meteo chọn ô đất liền gần nhất nên tâm ô biển như (1.25, 103.75) của
ECMWF sẽ trả ô khác. Script kiểm tọa độ API trả về đúng ô mong đợi.

init_time (quy tắc B, docs/design/data_flows.md mục 2.2, quyết định Q5): với giờ hiệu lực V và hạn N,
  cutoff = cuối_khối(V) − 24·N giờ; init_time = chu kỳ 00/06/12/18Z mới nhất ≤ cutoff và < V;
  lead_h = V − init_time; issue_time = init_time + 12 h (L, quyết định Q1).
cuối_khối: V làm tròn lên bội số độ phân giải thời gian của mô hình (IFS 3 h, 6 h từ N ≥ 6; GFS
1 h, 3 h từ N ≥ 5; GEM 1 h; JMA, AIFS 6 h). Giá trị độ phân giải lớn hơn thực tế chỉ làm init_time
mới hơn nên chỉ có thể làm issue_time muộn hơn (an toàn). Quy tắc A (có điều kiện hạn) chỉ được
kiểm cho mưa; với gió dùng cùng cutoff vì cutoff lớn hơn hay bằng V − 24·N luôn an toàn.

Đầu ra (mỗi chunk = mô hình × ô × tháng; ghi nguyên tử, tồn tại = đã xong):
  data/bronze/fcst_nwp/model=<m>/event_month=YYYY-MM/cell=<lat>_<lon>.parquet
  data/bronze/_manifest/fcst_nwp_backfill.jsonl, fcst_nwp_progress.json

429: đọc `reason` rồi chờ (phút / giờ / ngày) và thử lại; không bỏ chunk.

Dùng (cần pyarrow: .venv/Scripts/python):
  python -m rainfall.ingest.backfill_openmeteo_previous_runs                       # toàn bộ
  python -m rainfall.ingest.backfill_openmeteo_previous_runs --models gem_global --months 2026-10
"""
import argparse
import http.client
import io
import json
import math
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

URL = "https://previous-runs-api.open-meteo.com/v1/forecast"
from rainfall.common.config import UTC
from rainfall.common.paths import ROOT

START = date(2024, 1, 25)  # mốc chung hạn 1–7 của nhiều mô hình (docs/design/data_sources.md)
LAG_H = 12  # L, quyết định Q1
GRID_H = 6  # lưới chu kỳ bảo thủ, quyết định Q5
# Tháng bắt đầu có dữ liệu của mô hình (AIFS từ 2025-02-18, docs/design/data_sources.md).
FIRST_MONTH = {"ecmwf_aifs025_single": date(2025, 2, 1)}
from rainfall.common.config import MODELS

BASES = {"precipitation": "mm", "wind_speed_10m": "m/s", "wind_direction_10m": "°"}
DERIVED_UNIT = "m/s"


def res_h(model: str, n: int) -> int:
    """Độ phân giải thời gian (giờ) dùng để tính cuối khối — thiên về lớn (an toàn)."""
    if model == "ecmwf_ifs025":
        return 3 if n < 6 else 6
    if model == "gfs_seamless":
        return 1 if n < 5 else 3
    if model in ("jma_seamless", "ecmwf_aifs025_single"):
        return 6
    return 1


def init_time_rule_b(v: datetime, n: int, model: str) -> datetime:
    r = res_h(model, n)
    rem = v.hour % r
    block_end = v if rem == 0 else v + timedelta(hours=r - rem)
    lim = min(block_end - timedelta(hours=24 * n), v - timedelta(microseconds=1))
    lim = lim.replace(minute=0, second=0, microsecond=0)
    return lim - timedelta(hours=lim.hour % GRID_H)


def build_cells(cells_file: Path, stations_file: Path) -> dict[str, list[dict]]:
    """model → danh sách ô {lat, lon, station_id, req_lat, req_lon, n_stations} (24 ô tổng cộng)."""
    maps = json.loads(cells_file.read_text(encoding="utf-8"))
    st = json.loads(stations_file.read_text(encoding="utf-8"))["data"]["stations"]
    coords = {s["id"]: (s["location"]["latitude"], s["location"]["longitude"]) for s in st}
    out: dict[str, list[dict]] = {}
    for m in MODELS:
        by_cell: dict[str, list[str]] = {}
        for sid, cell in maps[f"{m}_map"].items():
            by_cell.setdefault(cell, []).append(sid)
        out[m] = []
        for cell, sids in sorted(by_cell.items()):
            rep = min(sids)
            lat, lon = (float(x) for x in cell.split(","))
            out[m].append({"lat": lat, "lon": lon, "station_id": rep, "req_lat": coords[rep][0],
                           "req_lon": coords[rep][1], "n_stations": len(sids)})
    return out


def api_call(params: dict) -> dict:
    url = f"{URL}?{urllib.parse.urlencode(params)}"
    last = ""
    for attempt in range(12):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "rainfall-forecast-calibration/0.1"}),
                                        timeout=120) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            raw = e.read()
            try:
                reason = json.loads(raw).get("reason", "")
            except ValueError:
                reason = raw[:200].decode("utf-8", "replace")
            if e.code == 429:
                low = reason.lower()
                now = datetime.now(UTC)
                if "minutely" in low:
                    wait = 65
                elif "hourly" in low:
                    wait = int((now.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1, seconds=30) - now).total_seconds())
                elif "daily" in low:
                    wait = int((datetime.combine(now.date() + timedelta(days=1), datetime.min.time(), UTC) + timedelta(minutes=2) - now).total_seconds())
                else:
                    wait = min(3600, 60 * 2 ** min(attempt, 5))
                print(f"  429 ({reason}) → chờ {wait}s", file=sys.stderr, flush=True)
                time.sleep(wait)
                last = f"429 {reason}"
                continue
            if e.code >= 500:
                last = f"HTTP {e.code} {reason}"
                time.sleep(10 * (attempt + 1))
                continue
            raise RuntimeError(f"HTTP {e.code}: {reason}")
        except (urllib.error.URLError, TimeoutError, ConnectionError, http.client.HTTPException, ValueError) as e:
            # ValueError gồm JSONDecodeError: response bị cắt giữa chừng → thử lại
            last = f"{type(e).__name__}: {e}"
            time.sleep(10 * (attempt + 1))
    raise RuntimeError(f"hết lượt thử: {last}")


SCHEMA = pa.schema([
    ("schema_version", pa.int32()), ("source", pa.string()), ("model", pa.string()),
    ("cell_lat", pa.float64()), ("cell_lon", pa.float64()), ("cell_id", pa.string()),
    ("variable", pa.string()), ("unit", pa.string()),
    ("event_time", pa.timestamp("us", tz="UTC")), ("interval_s", pa.int32()), ("value", pa.float64()),
    ("init_time", pa.timestamp("us", tz="UTC")), ("init_time_method", pa.string()),
    ("previous_day", pa.int32()), ("lead_h", pa.int32()),
    ("issue_time", pa.timestamp("us", tz="UTC")), ("issue_time_method", pa.string()),
    ("ingest_time", pa.timestamp("us", tz="UTC")), ("producer_mode", pa.string()), ("fetch_id", pa.string()),
])


def hourly_vars() -> list[str]:
    return [b if n == 0 else f"{b}_previous_day{n}" for b in BASES for n in range(8)]


def normalize(model: str, cell: dict, body: dict, ingest: datetime, fetch_id: str) -> tuple[pa.Table, dict]:
    h = body["hourly"]
    times = [datetime.fromisoformat(t).replace(tzinfo=UTC) for t in h["time"]]
    cell_id = f"{model}|{cell['lat']:.4f}|{cell['lon']:.4f}"
    cols = {f.name: [] for f in SCHEMA}
    counts: dict[str, int] = {}

    def add(variable, unit, v_time, value, n, init):
        cols["schema_version"].append(1); cols["source"].append("open_meteo_previous_runs")
        cols["model"].append(model); cols["cell_lat"].append(cell["lat"]); cols["cell_lon"].append(cell["lon"])
        cols["cell_id"].append(cell_id); cols["variable"].append(variable); cols["unit"].append(unit)
        cols["event_time"].append(v_time); cols["interval_s"].append(3600); cols["value"].append(value)
        cols["init_time"].append(init); cols["init_time_method"].append("inferred_previous_day")
        cols["previous_day"].append(n); cols["lead_h"].append(int((v_time - init).total_seconds() // 3600))
        cols["issue_time"].append(init + timedelta(hours=LAG_H))
        cols["issue_time_method"].append("init_plus_assumed_lag_12h")
        cols["ingest_time"].append(ingest); cols["producer_mode"].append("replay"); cols["fetch_id"].append(fetch_id)
        counts[f"{variable}|{n}"] = counts.get(f"{variable}|{n}", 0) + 1

    for n in range(8):
        sfx = "" if n == 0 else f"_previous_day{n}"
        series = {b: h.get(b + sfx) for b in BASES}
        for i, vt in enumerate(times):
            init = init_time_rule_b(vt, n, model)
            if init + timedelta(hours=LAG_H) > ingest:
                # issue_time chưa tới: lần chạy mô hình tương ứng chưa có, API điền giá trị từ lần chạy mới hơn (lộ thông tin
                # tương lai) → bỏ; lần làm mới sau sẽ lấy khi issue_time đã qua. Lịch sử (giờ hiệu lực đã qua) không bị ảnh hưởng.
                continue
            for b, unit in BASES.items():
                v = series[b][i] if series[b] is not None else None
                if v is not None:
                    add(b, unit, vt, float(v), n, init)
            sp, di = series["wind_speed_10m"][i], series["wind_direction_10m"][i]
            if sp is not None and di is not None:
                rad = math.radians(di)
                add("wind_u_10m", DERIVED_UNIT, vt, -sp * math.sin(rad), n, init)
                add("wind_v_10m", DERIVED_UNIT, vt, -sp * math.cos(rad), n, init)
    table = pa.Table.from_arrays([pa.array(cols[f.name], type=f.type) for f in SCHEMA], schema=SCHEMA)
    return table, {"hours": len(times), "counts": counts}


def month_ranges(first: date, last: date, only: set[str] | None):
    d = date(first.year, first.month, 1)
    while d <= last:
        nxt = date(d.year + (d.month == 12), d.month % 12 + 1, 1)
        s, e = max(d, first), min(nxt - timedelta(days=1), last)
        if only is None or f"{d:%Y-%m}" in only:
            yield f"{d:%Y-%m}", s, e
        d = nxt


def main() -> None:
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--models", nargs="*", default=MODELS)
    ap.add_argument("--months", nargs="*", help="chỉ các tháng YYYY-MM này")
    ap.add_argument("--end", help="YYYY-MM-DD UTC (mặc định hôm qua; được phép ở tương lai — bản ghi có issue_time chưa tới bị bỏ)")
    ap.add_argument("--refresh-from", help="YYYY-MM-DD: tải lại (ghi đè) mọi chunk của các tháng giao với [ngày này, --end] dù đã có")
    ap.add_argument("--cells-file", default=str(ROOT / "docs/samples/openmeteo_station_cells_2026-10-25.json"))
    ap.add_argument("--stations-file", default=str(ROOT / "data/raw/nea/rainfall/date=2026-10-24/page-0001.json"))
    ap.add_argument("--bronze-dir", default=str(ROOT / "data/bronze"))
    ap.add_argument("--sleep", type=float, default=0.5, help="nghỉ giữa request (s)")
    args = ap.parse_args()

    end = date.fromisoformat(args.end) if args.end else datetime.now(UTC).date() - timedelta(days=1)
    cells = build_cells(Path(args.cells_file), Path(args.stations_file))
    bronze = Path(args.bronze_dir)
    mdir = bronze / "_manifest"
    mdir.mkdir(parents=True, exist_ok=True)
    only = set(args.months) if args.months else None
    jobs = []
    for m in args.models:
        for cell in cells[m]:
            for ym, s, e in month_ranges(max(START, FIRST_MONTH.get(m, START)), end, only):
                path = bronze / "fcst_nwp" / f"model={m}" / f"event_month={ym}" / f"cell={cell['lat']}_{cell['lon']}.parquet"
                jobs.append((m, cell, ym, s, e, path))
    refresh = date.fromisoformat(args.refresh_from) if args.refresh_from else None
    todo = [j for j in jobs if not j[5].exists() or (refresh is not None and j[4] >= refresh)]  # j[4] = ngày cuối của chunk
    print(f"{len(jobs)} chunk (mô hình × ô × tháng), {len(jobs) - len(todo)} đã xong, {len(todo)} cần làm; "
          f"{sum(len(v) for k, v in cells.items() if k in args.models)} ô", file=sys.stderr, flush=True)

    t0, errors = time.time(), 0
    for i, (m, cell, ym, s, e, path) in enumerate(todo, 1):
        t_c = time.time()
        entry = {"model": m, "cell": f"{cell['lat']},{cell['lon']}", "month": ym}
        try:
            params = {"latitude": cell["req_lat"], "longitude": cell["req_lon"], "hourly": ",".join(hourly_vars()),
                      "models": m, "timezone": "GMT", "wind_speed_unit": "ms",
                      "start_date": s.isoformat(), "end_date": e.isoformat()}
            body = api_call(params)
            if abs(body["latitude"] - cell["lat"]) > 1e-4 or abs(body["longitude"] - cell["lon"]) > 1e-4:
                raise RuntimeError(f"API trả ô {body['latitude']},{body['longitude']}, mong đợi {cell['lat']},{cell['lon']}")
            ingest = datetime.now(UTC)
            table, st = normalize(m, cell, body, ingest, f"omprev-{m}-{cell['lat']}_{cell['lon']}-{ym}")
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_name(path.name + ".tmp")
            pq.write_table(table, tmp, compression="zstd")
            os.replace(tmp, path)
            entry |= {"status": "ok", "rows": table.num_rows, "hours": st["hours"], "bytes": path.stat().st_size,
                      "non_null": st["counts"]}
        except Exception as ex:  # noqa: BLE001 — ghi lại, đi tiếp; lần chạy sau thử lại
            entry |= {"status": "error", "error": f"{type(ex).__name__}: {ex}"}
            errors += 1
        entry["elapsed_s"] = round(time.time() - t_c, 1)
        entry["at"] = datetime.now(UTC).isoformat(timespec="seconds")
        with (mdir / "fcst_nwp_backfill.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        eta_h = (time.time() - t0) / i * (len(todo) - i) / 3600
        (mdir / "fcst_nwp_progress.json").write_text(json.dumps({
            "updated": entry["at"], "total_chunks": len(jobs), "already_done_before_run": len(jobs) - len(todo),
            "done_this_run": i - errors, "errors_this_run": errors, "remaining": len(todo) - i,
            "last": f"{m} {entry['cell']} {ym}", "eta_hours": round(eta_h, 2)}), encoding="utf-8")
        print(f"[{i}/{len(todo)}] {m} {entry['cell']} {ym} {entry['status']} rows={entry.get('rows')} "
              f"{entry['elapsed_s']}s ETA {eta_h:.2f}h" + (f" LỖI {entry['error']}" if entry["status"] == "error" else ""),
              file=sys.stderr, flush=True)
        time.sleep(args.sleep)
    print(f"xong: {len(todo) - errors} chunk ghi mới, {errors} lỗi", file=sys.stderr)
    sys.exit(1 if errors else 0)


if __name__ == "__main__":
    main()
