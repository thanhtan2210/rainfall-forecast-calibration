"""Kiểm quy tắc gán lần chạy cho `previous_dayN` của Open-Meteo Previous Runs.

Quy tắc cần kiểm (docs/design/data_flows.md mục 2.2): giá trị `previous_dayN` tại giờ hiệu lực V lấy
từ lần chạy mới nhất có `init_time ≤ cuối_khối(V) − 24·N giờ`, trong các lần chạy có giá trị ở V
và có hạn dự báo ≥ 24·(N+1) giờ (phủ trọn "ngày N"; loại các lần chạy ngắn 06/18Z của IFS, JMA).
`cuối_khối(V)` = V làm tròn lên bội số của độ phân giải thời gian (1/3/6 h).
--no-horizon-rule bỏ điều kiện hạn để so sánh.

Hai quy tắc gán `init_time` (dùng tên A và B trong tài liệu):
  A = có điều kiện hạn: dùng để GIẢI THÍCH dữ liệu (khớp 0 vi phạm với hạn của chu kỳ hiện nay);
  B = không dùng thông tin hạn nào (kể cả "lần chạy có giá trị tại V", vốn là điều kiện hạn ngầm):
      chu kỳ mới nhất trên lưới chu kỳ của mô hình có `init_time ≤ mốc cắt`. Pipeline dùng B để tính
      `issue_time = init_time + L`, vì hạn của chu kỳ 06/18Z trong lịch sử có thể khác hiện nay.
      Nếu hạn trong lịch sử dài hơn, nguồn thật là lần chạy mới hơn A và gán A sẽ cho
      `issue_time` sớm hơn thực tế (leakage); B luôn ≥ A nên chỉ có thể làm `issue_time` muộn hơn.
Với --compare-grid-h G (vd. 6) script in thêm bảng "grid_diff": so B trên lưới chu kỳ đo được
(chu kỳ tồn tại hôm nay) với B trên lưới đều G giờ (00/06/12/18Z nếu G = 6) — chi phí của việc
dùng lưới bảo thủ khi chưa biết lưới chu kỳ lịch sử.
Sau bảng khớp, script in bảng "init_diff": số giờ (kể cả giờ giá trị 0) mà A và B cho `init_time`
khác nhau, theo N, kèm độ lệch lớn nhất (giờ) = B − A, và số giờ trong đó A và B cho kết quả
khác nhau về việc giá trị có dùng được tại một mốc phát hành hằng ngày (--issue-hour-utc, --lag-h):
tức tồn tại mốc phát hành I với `A + L ≤ I < B + L`; chỉ ở các giờ này việc chọn A hay B làm đổi
tập huấn luyện (A cho dùng, B không → A rò rỉ nếu hạn lịch sử dài hơn hiện nay).

Cách kiểm: tải Previous Runs (N = 0..7) cho các ngày cần kiểm và tải từng lần chạy qua Single
Runs API (có từ ~05/2026), rồi với mỗi (giờ, N) có giá trị > 0 phân loại:
  - unique:    chỉ lần chạy theo quy tắc khớp giá trị;
  - ambiguous: lần chạy theo quy tắc khớp, nhưng còn lần chạy khác cũng khớp;
  - violation: lần chạy theo quy tắc KHÔNG khớp (in chi tiết).
Giá trị 0 bị bỏ qua vì khớp với gần như mọi lần chạy. Giá trị Single Runs được làm tròn 1 chữ
số thập phân trước khi so (Previous Runs chỉ trả 1 chữ số).

Chỉ dùng thư viện chuẩn. Response được cache ở --cache-dir để chạy lại không gọi API.

Dùng:
  python -m rainfall.ingest.check_openmeteo_previous_runs --model gem_global --start 2026-10-10 --end 2026-10-21
  python -m rainfall.ingest.check_openmeteo_previous_runs --model ecmwf_ifs025 --resolution-h 3 --start ... --end ...
"""
import argparse
import io
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path

PREV_URL = "https://previous-runs-api.open-meteo.com/v1/forecast"
SINGLE_URL = "https://single-runs-api.open-meteo.com/v1/forecast"
HEADERS = {"User-Agent": "rainfall-forecast-calibration/0.1"}
# Độ phân giải thời gian theo meta.json (temporal_resolution_seconds), đo 2026-10-25.
DEFAULT_RESOLUTION_H = {"ecmwf_ifs025": 3, "ecmwf_aifs025_single": 6, "jma_seamless": 6,
                        "gem_global": 1, "gfs_seamless": 1}


def get_json(url: str, params: dict, cache: Path) -> dict:
    if cache.exists():
        return json.loads(cache.read_text(encoding="utf-8"))
    full = f"{url}?{urllib.parse.urlencode(params)}"
    for attempt in range(6):
        try:
            with urllib.request.urlopen(urllib.request.Request(full, headers=HEADERS), timeout=60) as r:
                body = json.load(r)
            break
        except urllib.error.HTTPError as e:
            if e.code == 429:
                time.sleep(10 * (attempt + 1))
                continue
            body = {"error": True, "http": e.code, "reason": json.loads(e.read() or b"{}").get("reason")}
            break
    else:
        raise RuntimeError(f"429 liên tục: {full}")
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(body), encoding="utf-8")
    time.sleep(0.3)
    return body


def block_end(v: datetime, res_h: int) -> datetime:
    rem = v.hour % res_h
    return v if rem == 0 else v + timedelta(hours=res_h - rem)


def main() -> None:
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--model", required=True)
    ap.add_argument("--start", required=True, help="YYYY-MM-DD (UTC)")
    ap.add_argument("--end", required=True, help="YYYY-MM-DD (UTC)")
    ap.add_argument("--lat", type=float, default=1.3521)
    ap.add_argument("--lon", type=float, default=103.8198)
    ap.add_argument("--resolution-h", type=int, help="độ phân giải thời gian của mô hình (giờ)")
    ap.add_argument("--run-step-h", type=int, default=6, help="khoảng cách giữa các lần chạy thử")
    ap.add_argument("--cache-dir", default="data/raw/openmeteo/check_previous_runs")
    ap.add_argument("--show", type=int, default=20, help="số vi phạm in chi tiết")
    ap.add_argument("--shift-h", type=int, default=0,
                    help="phép thử phản chứng: dời mốc cắt thêm N giờ (vd. -6, 6); quy tắc đúng thì "
                         "dời phải sinh nhiều vi phạm")
    ap.add_argument("--lag-h", type=int, default=12, help="độ trễ phát hành giả định L (giờ)")
    ap.add_argument("--issue-hour-utc", type=int, default=0, help="giờ UTC của mốc phát hành hằng ngày")
    ap.add_argument("--compare-grid-h", type=int,
                    help="so B trên lưới chu kỳ đo được với B trên lưới đều G giờ (vd. 6)")
    ap.add_argument("--no-horizon-rule", action="store_true",
                    help="không đòi lần chạy có hạn ≥ 24·(N+1) giờ")
    args = ap.parse_args()

    res_h = args.resolution_h or DEFAULT_RESOLUTION_H.get(args.model, 1)
    cache = Path(args.cache_dir) / args.model
    start, end = date.fromisoformat(args.start), date.fromisoformat(args.end)
    loc = {"latitude": args.lat, "longitude": args.lon, "hourly": "precipitation",
           "models": args.model, "timezone": "GMT"}

    prev_vars = ["precipitation"] + [f"precipitation_previous_day{n}" for n in range(1, 8)]
    prev = get_json(PREV_URL, loc | {"hourly": ",".join(prev_vars), "start_date": args.start,
                                     "end_date": args.end},
                    cache / f"prev_{args.start}_{args.end}.json")
    if prev.get("error"):
        sys.exit(f"Previous Runs lỗi: {prev}")

    runs: dict[datetime, dict[str, float]] = {}
    horizon_h: dict[datetime, int] = {}
    cycles: set[datetime] = set()  # lưới chu kỳ B: mọi lần chạy có dữ liệu, bất kể hạn
    empty_runs: list[datetime] = []  # lần chạy tồn tại nhưng toàn null (khoảng trống dữ liệu)
    init = datetime.combine(start, datetime.min.time()) - timedelta(days=8)
    last = datetime.combine(end, datetime.min.time()) + timedelta(hours=23)
    while init <= last:
        body = get_json(SINGLE_URL, loc | {"run": f"{init:%Y-%m-%dT%H:%M}", "forecast_days": 10},
                        cache / f"run_{init:%Y%m%dT%H}.json")
        if not body.get("error"):
            h = body["hourly"]
            runs[init] = {t: v for t, v in zip(h["time"], h["precipitation"]) if v is not None}
            if runs[init]:
                cycles.add(init)
                horizon_h[init] = int((datetime.fromisoformat(max(runs[init])) - init).total_seconds() // 3600)
            else:
                empty_runs.append(init)
                del runs[init]
        init += timedelta(hours=args.run_step_h)
    print(f"{args.model}: ô {prev['latitude']}, {prev['longitude']}; độ phân giải {res_h} h; "
          f"{len(runs)} lần chạy tải được; hạn theo chu kỳ (giờ): "
          + ", ".join(f"{h:02d}Z={sorted({horizon_h[r] for r in runs if r.hour == h})}"
                      for h in sorted({r.hour for r in runs}))
          + (f"; lần chạy rỗng: {', '.join(f'{r:%m-%dT%HZ}' for r in empty_runs)}" if empty_runs else ""),
          file=sys.stderr)

    times = prev["hourly"]["time"]
    stats = {n: Counter() for n in range(8)}
    violations = []
    for n, var in enumerate(prev_vars):
        for i, t in enumerate(times):
            v = prev["hourly"][var][i]
            if v is None:
                stats[n]["null"] += 1
                continue
            if v == 0:
                stats[n]["zero"] += 1
                continue
            vt = datetime.fromisoformat(t)
            have = {r: vals[t] for r, vals in runs.items() if t in vals and r < vt}
            cutoff = block_end(vt, res_h) - timedelta(hours=24 * n - args.shift_h)
            eligible = [r for r in have if r <= cutoff
                        and (args.no_horizon_rule or horizon_h[r] >= 24 * (n + 1))]
            if not eligible:
                stats[n]["no_run"] += 1
                continue
            rule = max(eligible)
            # Previous Runs trả 1 chữ số thập phân, Single Runs có thể trả 2 (vd. 0.13 khi khối
            # 3 h được chia đều) → so sau khi làm tròn.
            matches = sorted(r for r, x in have.items() if abs(round(x, 1) - v) < 1e-6)
            if rule in matches:
                stats[n]["unique" if len(matches) == 1 else "ambiguous"] += 1
            else:
                stats[n]["violation"] += 1
                violations.append((n, t, v, rule, have[rule], matches))

    # Số giờ A và B cho init_time khác nhau. Tính trên mọi giờ có giá trị (kể cả 0) vì việc gán
    # init_time không phụ thuộc giá trị.
    diff = {n: Counter() for n in range(8)}
    for n, var in enumerate(prev_vars):
        for i, t in enumerate(times):
            if prev["hourly"][var][i] is None:
                continue
            vt = datetime.fromisoformat(t)
            cutoff = block_end(vt, res_h) - timedelta(hours=24 * n - args.shift_h)
            ok = [r for r in cycles if r < vt and r <= cutoff]
            if not ok:
                diff[n]["no_run"] += 1
                continue
            b = max(ok)
            a_ok = [r for r in ok if t in runs.get(r, {}) and horizon_h[r] >= 24 * (n + 1)]
            diff[n]["total"] += 1
            if not a_ok:
                diff[n]["a_none"] += 1
            elif max(a_ok) != b:
                diff[n]["diff"] += 1
                # mốc phát hành đầu tiên ≥ A + L; vượt mốc nếu nó còn < B + L
                first_issue = (max(a_ok) + timedelta(hours=args.lag_h)).replace(
                    hour=args.issue_hour_utc, minute=0, second=0)
                while first_issue < max(a_ok) + timedelta(hours=args.lag_h):
                    first_issue += timedelta(days=1)
                if first_issue < b + timedelta(hours=args.lag_h):
                    diff[n]["cross"] += 1
                diff[n]["max_shift_h"] = max(diff[n]["max_shift_h"],
                                             int((b - max(a_ok)).total_seconds() // 3600))

    print("N  unique ambiguous violation  zero null no_run")
    for n in range(8):
        s = stats[n]
        print(f"{n}  {s['unique']:6d} {s['ambiguous']:9d} {s['violation']:9d} {s['zero']:5d} "
              f"{s['null']:4d} {s['no_run']:6d}")
    print("init_diff (A ≠ B): N  giờ_xét  khác  %  a_không_có  lệch_tối_đa_h  vượt_mốc_phát_hành")
    for n in range(8):
        d = diff[n]
        pct = 100 * (d["diff"] + d["a_none"]) / d["total"] if d["total"] else 0
        print(f"init_diff {n} {d['total']:5d} {d['diff'] + d['a_none']:5d} {pct:5.1f}% "
              f"{d['a_none']:5d} {d['max_shift_h']:4d} {d['cross']:5d}")
    if args.compare_grid_h:
        g = args.compare_grid_h
        gd = {n: Counter() for n in range(8)}
        for n, var in enumerate(prev_vars):
            for i, t in enumerate(times):
                if prev["hourly"][var][i] is None:
                    continue
                vt = datetime.fromisoformat(t)
                cutoff = block_end(vt, res_h) - timedelta(hours=24 * n - args.shift_h)
                ok = [r for r in cycles if r < vt and r <= cutoff]
                if not ok:
                    continue
                lim = min(cutoff, vt - timedelta(microseconds=1))
                lim = lim.replace(minute=0, second=0, microsecond=0)
                grid_init = lim - timedelta(hours=lim.hour % g)
                own = max(ok)
                gd[n]["total"] += 1
                if grid_init != own:
                    gd[n]["diff"] += 1
                    gd[n]["max_shift_h"] = max(gd[n]["max_shift_h"],
                                               int((grid_init - own).total_seconds() // 3600))
                    first = (own + timedelta(hours=args.lag_h)).replace(
                        hour=args.issue_hour_utc, minute=0, second=0)
                    while first < own + timedelta(hours=args.lag_h):
                        first += timedelta(days=1)
                    if first < grid_init + timedelta(hours=args.lag_h):
                        gd[n]["cross"] += 1
        print(f"grid_diff (lưới đo được vs lưới {g} h): N  giờ_xét  khác  %  lệch_tối_đa_h  vượt_mốc_phát_hành")
        for n in range(8):
            d = gd[n]
            pct = 100 * d["diff"] / d["total"] if d["total"] else 0
            print(f"grid_diff {n} {d['total']:5d} {d['diff']:5d} {pct:5.1f}% {d['max_shift_h']:4d} {d['cross']:5d}")
    for n, t, v, rule, rv, matches in violations[:args.show]:
        lead = lambda r: int((datetime.fromisoformat(t) - r).total_seconds() // 3600)  # noqa: B023
        print(f"  vi phạm N={n} V={t}Z giá trị={v}: theo quy tắc run {rule:%m-%dT%HZ} "
              f"(lead {lead(rule)}) = {rv}; khớp: "
              + (", ".join(f"{r:%m-%dT%HZ}(lead {lead(r)})" for r in matches) or "không run nào"))


if __name__ == "__main__":
    main()
