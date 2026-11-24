"""Đồng bộ bảng gold (Delta) → Postgres `rainfall.serving` cho web/dashboard. Delta vẫn là bản chính.

Cách đồng bộ: thay nguyên các partition THÁNG đã đổi. Với mỗi bảng, so tập file của phiên bản Delta đã đồng bộ
(serving.sync_state) và phiên bản hiện tại; partition có file thêm hoặc bớt → trong một transaction: DELETE các tháng đó
rồi COPY lại toàn bộ dòng của chúng. Đúng cả khi job xóa dòng (gold.scores xóa rồi ghi lại theo (trạm, ngày)) mà không cần
Change Data Feed; chạy lại không tạo dòng trùng; lỗi giữa chừng thì rollback, lần sau làm lại từ phiên bản cũ.

  bảng Postgres          Delta                     partition      khóa chính
  serving.obs_daily      gold/obs_rain_daily       month          station_id, day_sgt
  serving.forecast       gold/forecast_out         issue_month    station_id, issue_time, lead_d, model_version, selection
  serving.score          gold/scores               month          station_id, target_day_sgt, source, lead_d
  serving.skill_rolling  gold/skill_rolling        month          window_end, window_days, source, lead_d
  serving.dim_station    data/gold/station_cell_map (Parquet)     thay toàn bộ mỗi lần
  serving.station_cluster, history_station_month, history_island_day   data/gold/<tên> (Parquet): thay toàn bộ khi file đổi
  serving.pipeline_run   data/logs/cycle.jsonl                    thêm dòng mới

Bảng cửa sổ trượt (WINDOW — dữ liệu mịn, đổi mỗi chu kỳ; thay cả tháng thì quá nặng):
  serving.obs_5min       silver/obs_rain_5min     giữ 7 ngày     station_id, event_time
  serving.obs_hourly     silver/obs_rain_hourly   giữ 90 ngày    station_id, hour_start_sgt
mỗi lần đọc lại `reread` ngày gần nhất (lọc partition event_month), upsert (ON CONFLICT DO UPDATE), xóa dòng cũ hơn hạn giữ;
--full nạp lại cả hạn giữ.

Bảng tạo tự động theo schema Delta (kiểu Arrow → kiểu Postgres); cột mới ở Delta → ALTER TABLE ADD COLUMN.
Kết nối: biến môi trường RF_PG_DSN (file .env trên server, xem ops/remote.sh pg-setup).

  python -m rainfall.serving.sync_postgres [--full] [--tables obs_daily forecast ...]
"""
import argparse
import json
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import unquote

import psycopg
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
from deltalake import DeltaTable

from rainfall.common.paths import ROOT

TABLES = {
    "obs_daily": ("gold/obs_rain_daily", "month", ["station_id", "day_sgt"]),
    "forecast": ("gold/forecast_out", "issue_month", ["station_id", "issue_time", "lead_d", "model_version", "selection"]),
    "score": ("gold/scores", "month", ["station_id", "target_day_sgt", "source", "lead_d"]),
    "skill_rolling": ("gold/skill_rolling", "month", ["window_end", "window_days", "source", "lead_d"]),
    "qc": ("silver/obs_qc", "month", ["station_id", "check", "window_start"]),
    "nea_forecast": ("gold/fcst_nea_daily", "month", ["product", "issue_date_sgt", "target_day_sgt", "region"]),
}


# tên: (bảng Delta, cột partition tháng, khóa chính, cột thời gian, số ngày đọc lại, số ngày giữ)
WINDOW = {
    "obs_5min": ("silver/obs_rain_5min", "event_month", ["station_id", "event_time"], "event_time", 2, 7),
    "obs_hourly": ("silver/obs_rain_hourly", "event_month", ["station_id", "hour_start_sgt"], "hour_start_sgt", 2, 90),
}


def months_between(t0: datetime, t1: datetime) -> list[str]:
    """Các giá trị partition yyyy-MM từ t0 tới t1 (gồm cả hai đầu)."""
    out, y, m = [], t0.year, t0.month
    while (y, m) <= (t1.year, t1.month):
        out.append(f"{y:04d}-{m:02d}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def sync_window(conn, delta_dir: Path, name: str, full: bool, now: datetime | None = None) -> dict:
    sub, part, pk, tcol, reread, keep = WINDOW[name]
    if not DeltaTable.is_deltatable(str(delta_dir / sub)):
        return {"skipped": "chưa có bảng Delta"}
    now = now or datetime.now(timezone.utc)
    since = now - timedelta(days=keep if full else reread)
    dt = DeltaTable(str(delta_dir / sub))
    tbl = dt.to_pyarrow_table(filters=[(part, "in", months_between(since - timedelta(days=1), now))])
    tbl = tbl.filter(pc.greater_equal(tbl[tcol], pa.scalar(since, type=tbl.schema.field(tcol).type)))
    schema = pa.schema(dt.schema().to_arrow())
    with conn.cursor() as cur:
        cols = ensure_table(cur, name, schema, pk, part)
        q = ", ".join(f'"{c}"' for c in cols)
        cur.execute(f'CREATE TEMP TABLE _w (LIKE serving."{name}") ON COMMIT DROP')
        with cur.copy(f"COPY _w ({q}) FROM STDIN") as cp:
            for batch in tbl.select(cols).to_batches(max_chunksize=20000):
                for row in zip(*(c.to_pylist() for c in batch.columns)):
                    cp.write_row(row)
        upd = ", ".join(f'"{c}" = EXCLUDED."{c}"' for c in cols if c not in pk)
        cur.execute(f'INSERT INTO serving."{name}" ({q}) SELECT {q} FROM _w '
                    f'ON CONFLICT ({", ".join(chr(34) + c + chr(34) for c in pk)}) DO UPDATE SET {upd}')
        n_up = cur.rowcount
        cur.execute(f'DELETE FROM serving."{name}" WHERE "{tcol}" < %s', (now - timedelta(days=keep),))
        n_del = cur.rowcount
        cur.execute("INSERT INTO serving.sync_state (table_name, delta_version, n_rows, synced_at) VALUES (%s, %s, %s, now()) "
                    "ON CONFLICT (table_name) DO UPDATE SET delta_version = EXCLUDED.delta_version, "
                    "n_rows = EXCLUDED.n_rows, synced_at = now()", (name, dt.version(), n_up))
    return {"version": dt.version(), "since": since.isoformat(timespec="minutes"), "upserted": n_up, "deleted": n_del}


def pg_type(t: pa.DataType) -> str:
    if pa.types.is_string(t) or pa.types.is_large_string(t):
        return "text"
    if pa.types.is_boolean(t):
        return "boolean"
    if pa.types.is_int8(t) or pa.types.is_int16(t) or pa.types.is_int32(t):
        return "integer"
    if pa.types.is_int64(t):
        return "bigint"
    if pa.types.is_floating(t):
        return "double precision"
    if pa.types.is_date(t):
        return "date"
    if pa.types.is_timestamp(t):
        return "timestamptz"
    raise TypeError(f"chưa hỗ trợ kiểu {t}")


def partition_months(dt: DeltaTable, col: str) -> set[str]:
    """Tập (giá trị partition, tên file) của phiên bản đang nạp."""
    out = set()
    for uri in dt.file_uris():
        part = next((p for p in uri.split("/") if p.startswith(f"{col}=")), None)
        out.add((unquote(part.split("=", 1)[1]) if part else "", uri.rsplit("/", 1)[-1]))
    return out


def ensure_table(cur, name: str, schema: pa.Schema, pk: list[str], part: str) -> list[str]:
    cols = [f.name for f in schema]
    cur.execute("SELECT column_name FROM information_schema.columns WHERE table_schema = 'serving' AND table_name = %s",
                (name,))
    have = {r[0] for r in cur.fetchall()}
    if not have:
        defs = ", ".join(f'"{f.name}" {pg_type(f.type)}' for f in schema)
        cur.execute(f'CREATE TABLE serving."{name}" ({defs}, PRIMARY KEY ({", ".join(f"{chr(34)}{c}{chr(34)}" for c in pk)}))')
        cur.execute(f'CREATE INDEX ON serving."{name}" ("{part}")')
    else:
        for f in schema:
            if f.name not in have:
                cur.execute(f'ALTER TABLE serving."{name}" ADD COLUMN "{f.name}" {pg_type(f.type)}')
    return cols


def copy_rows(cur, name: str, table: pa.Table) -> None:
    cols = ", ".join(f'"{c}"' for c in table.column_names)
    with cur.copy(f'COPY serving."{name}" ({cols}) FROM STDIN') as cp:
        for batch in table.to_batches(max_chunksize=20000):
            for row in zip(*(c.to_pylist() for c in batch.columns)):
                cp.write_row(row)


def sync_table(conn, delta_dir: Path, name: str, full: bool) -> dict:
    sub, part, pk = TABLES[name]
    if not DeltaTable.is_deltatable(str(delta_dir / sub)):
        return {"skipped": "chưa có bảng Delta"}
    dt = DeltaTable(str(delta_dir / sub))
    ver = dt.version()
    with conn.cursor() as cur:
        cur.execute("SELECT delta_version FROM serving.sync_state WHERE table_name = %s", (name,))
        row = cur.fetchone()
        old_ver = None if (full or row is None) else row[0]
        if old_ver == ver:
            return {"version": ver, "months": [], "rows": 0}
        new_files = partition_months(dt, part)
        if old_ver is None:
            changed = {m for m, _ in new_files}
        else:
            old_files = partition_months(DeltaTable(str(delta_dir / sub), version=old_ver), part)
            changed = {m for m, _ in new_files ^ old_files}
        schema = pa.schema(dt.schema().to_arrow())
        ensure_table(cur, name, schema, pk, part)
        n = 0
        if old_ver is None:
            cur.execute(f'TRUNCATE serving."{name}"')
        elif changed:
            cur.execute(f'DELETE FROM serving."{name}" WHERE "{part}" = ANY(%s)', (sorted(changed),))
        if changed:
            tbl = dt.to_pyarrow_table(filters=[(part, "in", sorted(changed))])
            copy_rows(cur, name, tbl)
            n = tbl.num_rows
        cur.execute("INSERT INTO serving.sync_state (table_name, delta_version, n_rows, synced_at) VALUES (%s, %s, %s, now()) "
                    "ON CONFLICT (table_name) DO UPDATE SET delta_version = EXCLUDED.delta_version, "
                    "n_rows = EXCLUDED.n_rows, synced_at = now()",
                    (name, ver, n))
    return {"version": ver, "from_version": old_ver, "months": sorted(changed), "rows": n}


def sync_stations(conn, cellmap: Path) -> int:
    t = pq.read_table(cellmap, columns=["station_id", "station_name", "station_lat", "station_lon"])
    rows = sorted({tuple(r.values()) for r in t.to_pylist()})
    with conn.cursor() as cur:
        cur.execute("DELETE FROM serving.dim_station")
        with cur.copy("COPY serving.dim_station (station_id, station_name, lat, lon) FROM STDIN") as cp:
            for r in rows:
                cp.write_row(r)
    return len(rows)


# bảng Parquet thay toàn bộ khi file đổi (mtime lớn nhất của thư mục ghi vào sync_state.delta_version):
# tên: (thư mục dưới data/gold, khóa chính, cột lập chỉ mục)
PARQUET = {
    "station_cluster": ("station_cluster", ["station_id"], "cluster"),               # rainfall.model.station_clusters
    "history_station_month": ("history_station_month", ["station_id", "year", "month"], "year"),   # batch.build_history_stats
    "history_island_day": ("history_island_day", ["day_sgt"], "day_sgt"),
}


def sync_parquet(conn, gold: Path, name: str, full: bool) -> dict:
    sub, pk, idx = PARQUET[name]
    path = gold / sub
    files = sorted(path.glob("*.parquet")) if path.exists() else []
    if not files:
        return {"skipped": "chưa có file"}
    stamp = max(int(f.stat().st_mtime) for f in files)
    with conn.cursor() as cur:
        cur.execute("SELECT delta_version FROM serving.sync_state WHERE table_name = %s", (name,))
        row = cur.fetchone()
        if row and row[0] == stamp and not full:
            return {"unchanged": True}
        tbl = pq.read_table(path)
        if name == "station_cluster":                 # bảng có DDL riêng trong sql/serving.sql: chỉ chép các cột đó
            tbl = tbl.select(["station_id", "cluster", "k", "silhouette", "n_days", "wet_freq", "mean_rain_mm", "method"])
        cols = ensure_table(cur, name, tbl.schema, pk, idx)
        cur.execute(f'DELETE FROM serving."{name}"')
        copy_rows(cur, name, tbl.select([c for c in cols if c in tbl.column_names]))
        cur.execute("INSERT INTO serving.sync_state (table_name, delta_version, n_rows, synced_at) VALUES (%s, %s, %s, now()) "
                    "ON CONFLICT (table_name) DO UPDATE SET delta_version = EXCLUDED.delta_version, "
                    "n_rows = EXCLUDED.n_rows, synced_at = now()", (name, stamp, tbl.num_rows))
    return {"rows": tbl.num_rows}


def sync_web(conn, model_dir: Path) -> dict:
    """serving.model_registry (CURRENT / SHADOW từ models/), view web.* (sql/web.sql), làm mới materialized view."""
    cur_v = (model_dir / "CURRENT").read_text(encoding="utf-8").strip()
    shadows = [v for v in ((model_dir / "SHADOW").read_text(encoding="utf-8").split() if (model_dir / "SHADOW").exists() else [])
               if v != cur_v]
    conn.execute((ROOT / "sql/web.sql").read_text(encoding="utf-8"))
    conn.execute((ROOT / "sql/blog.sql").read_text(encoding="utf-8"))  # bảng blog.post (chạy lại được, không xóa bài)
    with conn.cursor() as cur:
        cur.execute("DELETE FROM serving.model_registry")
        cur.executemany("INSERT INTO serving.model_registry (model_version, role) VALUES (%s, %s)",
                        [(cur_v, "current"), *((v, "shadow") for v in shadows)])
        for mv in ("web.reliability", "web.skill_summary"):
            cur.execute(f"REFRESH MATERIALIZED VIEW {mv}")
    return {"current": cur_v, "shadow": shadows}


def sync_runs(conn, log: Path) -> int:
    if not log.exists():
        return 0
    n = 0
    with conn.cursor() as cur:
        for line in log.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            r = json.loads(line)
            cur.execute("INSERT INTO serving.pipeline_run (started, kind, finished, seconds, status, detail) "
                        "VALUES (%s, 'cycle', %s, %s, %s, %s) ON CONFLICT DO NOTHING",
                        (r["started"], r.get("finished"), r.get("seconds"), r["status"], json.dumps(r["steps"])))
            n += cur.rowcount
    return n


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-dir", default=str(ROOT / "data"))
    ap.add_argument("--tables", nargs="+", default=[*TABLES, *WINDOW], choices=[*TABLES, *WINDOW])
    ap.add_argument("--full", action="store_true", help="nạp lại toàn bộ (bỏ qua sync_state)")
    ap.add_argument("--dsn", default=os.environ.get("RF_PG_DSN"))
    ap.add_argument("--model-dir", default=str(ROOT / "models/cal-v1-pooled"))
    ap.add_argument("--no-web", action="store_true", help="bỏ qua bước view web (sql/web.sql)")
    args = ap.parse_args()
    if not args.dsn:
        sys.exit("LỖI: thiếu RF_PG_DSN (file .env trên server; ops/remote.sh pg-setup)")
    data = Path(args.data_dir)
    t0, started = time.time(), datetime.now(timezone.utc)
    detail, status = {}, "ok"
    with psycopg.connect(args.dsn) as conn:
        conn.execute("SET TIME ZONE 'UTC'")
        conn.execute((ROOT / "sql/serving.sql").read_text(encoding="utf-8"))
        conn.commit()
        try:
            for name in args.tables:
                with conn.transaction():
                    detail[name] = (sync_window(conn, data / "delta", name, args.full) if name in WINDOW
                                    else sync_table(conn, data / "delta", name, args.full))
                print(f"{name}: {detail[name]}", flush=True)
            with conn.transaction():
                detail["dim_station"] = sync_stations(conn, data / "gold/station_cell_map")
                for name in PARQUET:
                    detail[name] = sync_parquet(conn, data / "gold", name, args.full)
                detail["pipeline_run_new"] = sync_runs(conn, data / "logs/cycle.jsonl")
            if not args.no_web:
                with conn.transaction():
                    detail["web"] = sync_web(conn, Path(args.model_dir))
        except Exception as e:
            status, detail["error"] = "error", f"{type(e).__name__}: {e}"
            print(f"LỖI: {detail['error']}", file=sys.stderr)
        with conn.transaction():
            conn.execute("INSERT INTO serving.pipeline_run (started, kind, finished, seconds, status, detail) "
                         "VALUES (%s, 'sync', now(), %s, %s, %s)",
                         (started, round(time.time() - t0, 1), status, json.dumps(detail, default=str)))
    print(f"đồng bộ {status} sau {time.time() - t0:.1f} s; trạm {detail.get('dim_station')}, "
          f"chu kỳ mới {detail.get('pipeline_run_new')}")
    return 0 if status == "ok" else 1


if __name__ == "__main__":
    sys.exit(main())
