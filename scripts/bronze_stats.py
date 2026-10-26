"""Thống kê bronze sau backfill: số dòng, khoảng thời gian, tỷ lệ thiếu, dung lượng (in Markdown).

  python scripts/bronze_stats.py nea        # obs_rain: đọc manifest + từng phân vùng ngày
  python scripts/bronze_stats.py openmeteo  # fcst_nwp: đọc manifest (đã đếm giá trị khác null)
  (cần pyarrow: .venv/Scripts/python)

Định nghĩa tỷ lệ thiếu:
  NEA: với mỗi ngày có dữ liệu, kỳ vọng = (số trạm có số liệu trong ngày) × 288 mốc 5 phút.
       Thiếu = 1 − số dòng / kỳ vọng. Trạm-ngày hợp lệ làm đáp án = ≥ 274/288 mốc (≥ 95%, Q3).
  Open-Meteo: với mỗi (mô hình, ô, biến, N), kỳ vọng = số giờ trong các tháng đã tải (từ tháng có
       dữ liệu của mô hình); thiếu = 1 − số giá trị khác null / kỳ vọng.
"""
import argparse
import json
import sys
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

import pyarrow.compute as pc
import pyarrow.parquet as pq

ROOT = Path(__file__).resolve().parents[1]
LABEL_MIN = 274  # ≥ 95% của 288


def dir_size(p: Path) -> int:
    return sum(f.stat().st_size for f in p.rglob("*") if f.is_file())


def human(n: float) -> str:
    for u in ("B", "KB", "MB", "GB"):
        if n < 1024 or u == "GB":
            return f"{n:.1f} {u}" if u != "B" else f"{int(n)} B"
        n /= 1024


def last_entries(jsonl: Path, key) -> dict:
    out = {}
    for line in jsonl.read_text(encoding="utf-8").splitlines():
        e = json.loads(line)
        out[key(e)] = e
    return out


def nea(bronze: Path, raw: Path) -> None:
    ent = last_entries(bronze / "_manifest/obs_rain_backfill.jsonl", lambda e: e["date"])
    ok = {d: e for d, e in ent.items() if e["status"] == "ok"}
    # Một ngày xong nếu có phân vùng bronze; manifest là lần ghi cuối của ngày đó.
    done_dirs = {p.name.split("=", 1)[1]: p for p in (bronze / "obs_rain").glob("event_date_sgt=*")}
    empty = sorted(d for d, p in done_dirs.items() if (p / "_EMPTY").exists())
    have = sorted(d for d, p in done_dirs.items() if (p / "part-0000.parquet").exists())
    errors = sorted(d for d, e in ent.items() if e["status"] == "error" and d not in done_dirs)
    days_all = (date.fromisoformat(max(done_dirs)) - date.fromisoformat(min(done_dirs))).days + 1 if done_dirs else 0
    rows = exp = valid = sd = 0
    by_slots, per_year = Counter(), defaultdict(lambda: [0, 0, 0, 0])  # năm: [trạm-ngày, hợp lệ, dòng, kỳ vọng]
    stations_all, low_stations = set(), defaultdict(lambda: [0, 0])
    nonzero = vmax = 0
    for d in have:
        t = pq.read_table(done_dirs[d] / "part-0000.parquet", columns=["station_id", "event_time", "value_mm"])
        n_st = len(pc.unique(t["station_id"]))
        cnt = Counter(t["station_id"].to_pylist())
        rows += t.num_rows
        exp += n_st * 288
        slots = len(pc.unique(t["event_time"]))
        by_slots["288" if slots == 288 else "<288"] += 1
        stations_all.update(cnt)
        yr = d[:4]
        for s, c in cnt.items():
            sd += 1
            v = c >= LABEL_MIN
            valid += v
            per_year[yr][0] += 1; per_year[yr][1] += v
            low_stations[s][0] += 1; low_stations[s][1] += v
        per_year[yr][2] += t.num_rows; per_year[yr][3] += n_st * 288
        vmax = max(vmax, pc.max(t["value_mm"]).as_py() or 0)
    raw_bytes = sum(e.get("raw_bytes", 0) for e in ok.values())
    size_obs, size_st = dir_size(bronze / "obs_rain"), dir_size(bronze / "ref_stations")
    print(f"### NEA rainfall → `data/bronze/obs_rain` (đo {date.today()})\n")
    print(f"- Khoảng ngày: {min(done_dirs)} → {max(done_dirs)} ({days_all} ngày lịch)")
    print(f"- Ngày có dữ liệu: {len(have)}; ngày 404 code 17 (không có dữ liệu): {len(empty)}"
          + (f" ({', '.join(empty[:8])}{'…' if len(empty) > 8 else ''})" if empty else "")
          + f"; ngày lỗi chưa xong: {len(errors)}" + (f" ({', '.join(errors[:5])})" if errors else ""))
    print(f"- Số dòng: {rows:,}; số trạm khác nhau: {len(stations_all)}; giá trị lớn nhất: {vmax} mm/5 phút")
    print(f"- Thiếu mốc: {by_slots['<288']} ngày có < 288 mốc 5 phút; tỷ lệ thiếu tổng (dòng / (trạm × 288)): "
          f"{100 * (1 - rows / exp):.2f}%" if exp else "")
    print(f"- Trạm-ngày: {sd:,}; hợp lệ làm đáp án (≥ {LABEL_MIN}/288): {valid:,} ({100 * valid / sd:.2f}%)" if sd else "")
    print(f"- Dung lượng: bronze `obs_rain` {human(size_obs)} + `ref_stations` {human(size_st)}; "
          f"raw JSON của các ngày ghi mới {human(raw_bytes)}\n")
    print("| Năm | Trạm-ngày | Hợp lệ (≥ 95%) | Dòng | Thiếu |\n|---|---|---|---|---|")
    for yr in sorted(per_year):
        a, b, r, e = per_year[yr]
        print(f"| {yr} | {a:,} | {100 * b / a:.1f}% | {r:,} | {100 * (1 - r / e):.2f}% |")
    bad = sorted(((1 - v / n, s, n) for s, (n, v) in low_stations.items() if v / n < 0.9), reverse=True)[:8]
    if bad:
        print("\nTrạm có < 90% ngày hợp lệ: " + ", ".join(f"{s} ({100 * (1 - m):.0f}% hợp lệ / {n} ngày)" for m, s, n in bad))


def openmeteo(bronze: Path) -> None:
    ent = last_entries(bronze / "_manifest/fcst_nwp_backfill.jsonl",
                       lambda e: (e["model"], e["cell"], e["month"]))
    done = {k: e for k, e in ent.items() if e["status"] == "ok"}
    files = {(m.name.split("=", 1)[1], c.stem.split("=", 1)[1], mo.name.split("=", 1)[1])
             for m in (bronze / "fcst_nwp").glob("model=*") for mo in m.glob("event_month=*") for c in mo.glob("cell=*.parquet")}
    errors = [k for k, e in ent.items() if e["status"] == "error" and (k[0], k[1].replace(",", "_"), k[2]) not in files]
    print(f"### Open-Meteo Previous Runs → `data/bronze/fcst_nwp` (đo {date.today()})\n")
    tot_rows = sum(e["rows"] for e in done.values())
    print(f"- Chunk (mô hình × ô × tháng) xong: {len(done)}; lỗi chưa xong: {len(errors)}; tổng dòng: {tot_rows:,}; "
          f"dung lượng: {human(dir_size(bronze / 'fcst_nwp'))}\n")
    print("| Mô hình | Ô | Tháng | Dòng | Giờ/ô | Thiếu: mưa N=0 / N=1 / N=7 | Thiếu: gió N=0 / N=1 / N=7 | Dung lượng |\n|---|---|---|---|---|---|---|---|")
    models = sorted({k[0] for k in done})
    for m in models:
        ch = [(k, e) for k, e in done.items() if k[0] == m]
        cells = {k[1] for k, _ in ch}
        months = sorted({k[2] for k, _ in ch})
        hours = defaultdict(int)  # kỳ vọng theo (biến, N): tổng giờ qua mọi chunk
        got = defaultdict(int)
        for _, e in ch:
            for b in ("precipitation", "wind_speed_10m", "wind_direction_10m"):
                for n in range(8):
                    hours[(b, n)] += e["hours"]
                    got[(b, n)] += e["non_null"].get(f"{b}|{n}", 0)

        def miss(b, n):
            return f"{100 * (1 - got[(b, n)] / hours[(b, n)]):.2f}%" if hours[(b, n)] else "-"
        size = dir_size(bronze / "fcst_nwp" / f"model={m}")
        print(f"| `{m}` | {len(cells)} | {months[0]} → {months[-1]} ({len(months)}) | {sum(e['rows'] for _, e in ch):,} | "
              f"{sum(e['hours'] for _, e in ch) // len(cells):,} | "
              f"{miss('precipitation', 0)} / {miss('precipitation', 1)} / {miss('precipitation', 7)} | "
              f"{miss('wind_speed_10m', 0)} / {miss('wind_speed_10m', 1)} / {miss('wind_speed_10m', 7)} | {human(size)} |")
    print("\nThiếu theo N (mưa), tính trên mọi ô của mô hình:\n")
    print("| Mô hình | " + " | ".join(f"N={n}" for n in range(8)) + " |\n|---|" + "---|" * 8)
    for m in models:
        ch = [e for k, e in done.items() if k[0] == m]
        h = sum(e["hours"] for e in ch)
        print(f"| `{m}` | " + " | ".join(
            f"{100 * (1 - sum(e['non_null'].get(f'precipitation|{n}', 0) for e in ch) / h):.2f}%" for n in range(8)) + " |")


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("what", choices=["nea", "openmeteo"])
    ap.add_argument("--bronze-dir", default=str(ROOT / "data/bronze"))
    ap.add_argument("--raw-dir", default=str(ROOT / "data/raw/nea/rainfall"))
    a = ap.parse_args()
    (nea if a.what == "nea" else openmeteo)(*((Path(a.bronze_dir), Path(a.raw_dir)) if a.what == "nea" else (Path(a.bronze_dir),)))


if __name__ == "__main__":
    main()
