"""Thống kê bronze sau backfill: số dòng, khoảng thời gian, tỷ lệ thiếu, dung lượng (in Markdown).

  python -m rainfall.batch.bronze_stats nea        # obs_rain: đọc manifest + từng phân vùng ngày
  python -m rainfall.batch.bronze_stats openmeteo  # fcst_nwp: đọc từng file Parquet (manifest chỉ để liệt kê lỗi)
  (cần pyarrow, duckdb: .venv/Scripts/python)

Cả hai chế độ đếm khóa trùng trên toàn bộ file (kể cả giữa các file) và số dòng nằm sai phân vùng:
  NEA khóa (station_id, event_time), phân vùng = ngày SGT của event_time;
  Open-Meteo khóa (model, cell_id, variable, event_time, previous_day), phân vùng = model, tháng UTC của event_time.

Định nghĩa tỷ lệ thiếu:
  NEA: với mỗi ngày có dữ liệu, kỳ vọng = (số trạm có số liệu trong ngày) × 288 mốc 5 phút.
       Thiếu = 1 − số dòng / kỳ vọng. Trạm-ngày hợp lệ làm đáp án = ≥ 274/288 mốc (≥ 95%, Q3).
  Open-Meteo: với mỗi (mô hình, ô, biến, N), kỳ vọng = số giờ trong các tháng đã tải (từ tháng có
       dữ liệu của mô hình); thiếu = 1 − số giá trị khác null / kỳ vọng.
"""
import argparse
import io
import json
import sys
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

import duckdb
import pyarrow.compute as pc
import pyarrow.parquet as pq

from rainfall.common.paths import ROOT
LABEL_MIN = 274  # ≥ 95% của 288


def dir_size(p: Path) -> int:
    return sum(f.stat().st_size for f in p.rglob("*") if f.is_file())


def human(n: float) -> str:
    for u in ("B", "KB", "MB", "GB"):
        if n < 1024 or u == "GB":
            return f"{n:.1f} {u}" if u != "B" else f"{int(n)} B"
        n /= 1024


def key_check(glob: str, keys: str, part_ok: str) -> str:
    """Một dòng Markdown: số dòng, số khóa trùng (dòng thừa), số dòng sai phân vùng (đọc mọi file khớp glob)."""
    n, dup, bad = duckdb.sql(f"""
        WITH t AS (SELECT *, count(*) OVER (PARTITION BY {keys}) AS c
                   FROM read_parquet('{glob}', hive_partitioning = true, hive_types_autocast = false))
        SELECT count(*), count(*) FILTER (WHERE c > 1) - count(DISTINCT ({keys})) FILTER (WHERE c > 1),
               count(*) FILTER (WHERE NOT ({part_ok}))
        FROM t""").fetchall()[0]
    return f"- Khóa ({keys}): {n:,} dòng, trùng khóa {dup:,} dòng thừa, sai phân vùng {bad:,} dòng"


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
    print(key_check((bronze / "obs_rain/event_date_sgt=*/part-0000.parquet").as_posix(), "station_id, event_time",
                    "CAST(timezone('Asia/Singapore', event_time) AS DATE) = CAST(event_date_sgt AS DATE)") + "\n")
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
    files = {(m.name.split("=", 1)[1], c.stem.split("=", 1)[1], mo.name.split("=", 1)[1])
             for m in (bronze / "fcst_nwp").glob("model=*") for mo in m.glob("event_month=*") for c in mo.glob("cell=*.parquet")}
    errors = [k for k, e in ent.items() if e["status"] == "error" and (k[0], k[1].replace(",", "_"), k[2]) not in files]
    # Thống kê từ chính các file (kể cả file chép từ máy khác, không có trong manifest): mỗi file = một chunk
    # (mô hình × ô × tháng); giờ = số event_time khác nhau; non_null theo (biến, N) như manifest.
    glob = (bronze / "fcst_nwp/model=*/event_month=*/cell=*.parquet").as_posix()
    con = duckdb.connect()
    con.execute(f"CREATE TEMP VIEW t AS SELECT * FROM read_parquet('{glob}', hive_partitioning = true, "
                "hive_types_autocast = false, filename = true)")
    done = {}
    for fn, m, mo, rows, hours, first, last in con.execute(
            "SELECT filename, model, event_month, count(*), count(DISTINCT event_time), min(timezone('UTC', event_time)), "
            "max(timezone('UTC', event_time)) "
            "FROM t GROUP BY ALL").fetchall():
        done[fn] = {"model": m, "cell": Path(fn).stem.split("=", 1)[1], "month": mo, "rows": rows, "hours": hours,
                    "first": first, "last": last, "non_null": {}}
    for fn, var, n, nn in con.execute("SELECT filename, variable, previous_day, count(value) FROM t GROUP BY ALL").fetchall():
        done[fn]["non_null"][f"{var}|{n}"] = nn
    done = {(e["model"], e["cell"], e["month"]): e for e in done.values()}
    print(f"### Open-Meteo Previous Runs → `data/bronze/fcst_nwp` (đo {date.today()})\n")
    tot_rows = sum(e["rows"] for e in done.values())
    print(f"- File: {len(files)}, trong đó rỗng (0 dòng): {len(files) - len(done)}; chunk (mô hình × ô × tháng) có dữ liệu: "
          f"{len(done)} (trong manifest: "
          f"{sum(1 for k, e in ent.items() if e['status'] == 'ok')}); lỗi chưa xong: {len(errors)}; tổng dòng: {tot_rows:,}; "
          f"số ô: {len({(k[0], k[1]) for k in done})}; dung lượng: {human(dir_size(bronze / 'fcst_nwp'))}")
    print(key_check(glob, "model, cell_id, variable, event_time, previous_day",
                    "strftime(timezone('UTC', event_time), '%Y-%m') = event_month") + "\n")
    print("| Mô hình | Ô | Tháng | event_time (UTC) | Dòng | Giờ/ô | Thiếu: mưa N=0 / N=1 / N=7 | Thiếu: gió N=0 / N=1 / N=7 | Dung lượng |\n|---|---|---|---|---|---|---|---|---|")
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
        print(f"| `{m}` | {len(cells)} | {months[0]} → {months[-1]} ({len(months)}) | "
              f"{min(e['first'] for _, e in ch):%Y-%m-%d %H} → {max(e['last'] for _, e in ch):%Y-%m-%d %H} | "
              f"{sum(e['rows'] for _, e in ch):,} | "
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
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("what", choices=["nea", "openmeteo"])
    ap.add_argument("--bronze-dir", default=str(ROOT / "data/bronze"))
    ap.add_argument("--raw-dir", default=str(ROOT / "data/raw/nea/rainfall"))
    a = ap.parse_args()
    (nea if a.what == "nea" else openmeteo)(*((Path(a.bronze_dir), Path(a.raw_dir)) if a.what == "nea" else (Path(a.bronze_dir),)))


if __name__ == "__main__":
    main()
