"""Kiểm chứng Postgres `rainfall.serving` khớp bảng gold Delta (sau scripts/sync_postgres.py).

Với mỗi bảng: cùng số dòng, cùng số dòng theo từng partition tháng, và tổng các cột số (p_ge_1, rain_mm, brier, …)
lệch < --tol. Kèm: rf_reader không ghi được (nếu có RF_PG_READER_DSN), sync_state = phiên bản Delta hiện tại.

  python scripts/verify_postgres.py [--tol 1e-6]
Thoát mã 1 nếu có FAIL.
"""
import argparse
import os
import sys
from collections import Counter
from pathlib import Path

import psycopg
import pyarrow as pa
import pyarrow.compute as pc
from deltalake import DeltaTable

from sync_postgres import ROOT, TABLES

SUM_COLS = {"obs_daily": ["rain_mm", "n_readings"], "forecast": ["p_ge_1", "pred_mm", "pred_median_mm", "p_clim"],
            "score": ["p_ge_1", "obs_mm", "brier"], "skill_rolling": ["brier", "bss", "auc", "n"],
            "qc": ["value", "n"], "met_hourly": ["t_mean", "ws_mean_ms", "n_t"],
            "met_daily": ["t_mean", "rh_mean", "ws_mean_ms", "n_wind"],
            "nea_forecast": ["p_ge_1", "lead_d", "hours"]}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-dir", default=str(ROOT / "data"))
    ap.add_argument("--tol", type=float, default=1e-6)
    args = ap.parse_args()
    fails = 0

    def check(ok: bool, what: str, info: str) -> None:
        nonlocal fails
        fails += not ok
        print(f"{'PASS' if ok else 'FAIL'}  {what}  — {info}", flush=True)

    with psycopg.connect(os.environ["RF_PG_DSN"]) as conn:
        for name, (sub, part, _) in TABLES.items():
            if not DeltaTable.is_deltatable(str(Path(args.data_dir) / "delta" / sub)):
                print(f"(bỏ qua) {name}: chưa có bảng Delta")
                continue
            dt = DeltaTable(str(Path(args.data_dir) / "delta" / sub))
            t = dt.to_pyarrow_table()
            pg_n, = conn.execute(f'SELECT count(*) FROM serving."{name}"').fetchone()
            check(pg_n == t.num_rows, f"{name}: số dòng", f"Delta {t.num_rows:,}, Postgres {pg_n:,}")
            d_parts = Counter(t.column(part).to_pylist())
            p_parts = Counter(dict(conn.execute(f'SELECT "{part}", count(*) FROM serving."{name}" GROUP BY 1').fetchall()))
            diff = sorted(k for k in d_parts.keys() | p_parts.keys() if d_parts[k] != p_parts[k])
            check(not diff, f"{name}: số dòng theo {part}", f"{len(d_parts)} partition, lệch {diff[:5]}")
            for c in SUM_COLS[name]:
                if c not in t.column_names:
                    continue
                d = pc.sum(t.column(c).cast(pa.float64())).as_py() or 0.0
                p = conn.execute(f'SELECT coalesce(sum("{c}")::float8, 0) FROM serving."{name}"').fetchone()[0]
                check(abs(d - p) <= args.tol * max(1.0, abs(d)), f"{name}: tổng {c}", f"Delta {d:.6f}, Postgres {p:.6f}")
            v, = conn.execute("SELECT delta_version FROM serving.sync_state WHERE table_name = %s", (name,)).fetchone()
            check(v == dt.version(), f"{name}: sync_state", f"đã đồng bộ v{v}, Delta v{dt.version()}")
    reader = os.environ.get("RF_PG_READER_DSN")
    if reader:
        with psycopg.connect(reader) as conn:
            n, = conn.execute("SELECT count(*) FROM serving.forecast").fetchone()
            try:
                conn.execute("DELETE FROM serving.forecast WHERE false")
                denied = False
            except psycopg.errors.InsufficientPrivilege:
                denied = True
            check(n > 0 and denied, "rf_reader: đọc được, không ghi được", f"đọc {n:,} dòng, ghi bị từ chối: {denied}")
    print(f"Tổng: {'FAIL' if fails else 'tất cả PASS'} ({fails} FAIL)")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
