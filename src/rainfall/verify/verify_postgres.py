"""Kiểm chứng Postgres `rainfall.serving` khớp bảng gold Delta (sau rainfall.serving.sync_postgres).

Với mỗi bảng: cùng số dòng, cùng số dòng theo từng partition tháng, và tổng các cột số (p_ge_1, rain_mm, brier, …)
lệch < --tol — so với ĐÚNG phiên bản Delta đã đồng bộ (serving.sync_state), vì chu kỳ cron có thể ghi tiếp ngay sau đó. Kèm: rf_reader không ghi được (nếu có RF_PG_READER_DSN), sync_state = phiên bản Delta hiện tại.

  python -m rainfall.verify.verify_postgres [--tol 1e-6]
Thoát mã 1 nếu có FAIL.
"""
import argparse
import os
import sys
from collections import Counter
from datetime import timedelta
from pathlib import Path

import psycopg
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
from deltalake import DeltaTable

from rainfall.serving.sync_postgres import PARQUET, ROOT, TABLES, WINDOW, months_between
from rainfall.verify._check import Checker

SUM_COLS = {"obs_daily": ["rain_mm", "n_readings"], "forecast": ["p_ge_1", "pred_mm", "pred_median_mm", "p_clim"],
            "score": ["p_ge_1", "obs_mm", "brier"], "skill_rolling": ["brier", "bss", "auc", "n"],
            "qc": ["value", "n"],
            "nea_forecast": ["p_ge_1", "lead_d", "hours"]}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-dir", default=str(ROOT / "data"))
    ap.add_argument("--tol", type=float, default=1e-6)
    args = ap.parse_args()
    check = Checker()

    with psycopg.connect(os.environ["RF_PG_DSN"]) as conn:
        for name, (sub, part, _) in TABLES.items():
            if not DeltaTable.is_deltatable(str(Path(args.data_dir) / "delta" / sub)):
                print(f"(bỏ qua) {name}: chưa có bảng Delta")
                continue
            # so với đúng phiên bản đã đồng bộ (chu kỳ cron có thể ghi phiên bản mới ngay sau đó)
            ver_now = DeltaTable(str(Path(args.data_dir) / "delta" / sub)).version()
            v, = conn.execute("SELECT delta_version FROM serving.sync_state WHERE table_name = %s", (name,)).fetchone()
            dt = DeltaTable(str(Path(args.data_dir) / "delta" / sub), version=v)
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
            check(v <= ver_now, f"{name}: sync_state", f"đã đồng bộ v{v}, Delta hiện tại v{ver_now}"
                  + (" (chu kỳ mới ghi sau lần đồng bộ, lần sau sẽ chép)" if v < ver_now else ""))
        # bảng cửa sổ trượt: so trên [đầu hạn giữ + 1 ngày, mốc lớn nhất trong Postgres] (hai đầu cửa sổ dịch theo thời gian)
        for name, (sub, part, _, tcol, _, keep) in WINDOW.items():
            row = conn.execute(f'SELECT min("{tcol}"), max("{tcol}") FROM serving."{name}"').fetchone()
            if row[1] is None:
                check(False, f"{name}: có dữ liệu", "bảng rỗng")
                continue
            lo, hi = row[1] - timedelta(days=keep - 1), row[1]
            ver, = conn.execute("SELECT delta_version FROM serving.sync_state WHERE table_name = %s", (name,)).fetchone()
            t = DeltaTable(str(Path(args.data_dir) / "delta" / sub), version=ver).to_pyarrow_table(   # đúng phiên bản đã đồng bộ
                filters=[(part, "in", months_between(lo - timedelta(days=1), hi))])
            sc = t.schema.field(tcol).type
            t = t.filter(pc.and_(pc.greater_equal(t[tcol], pa.scalar(lo, type=sc)), pc.less_equal(t[tcol], pa.scalar(hi, type=sc))))
            vcol = "value_mm" if "value_mm" in t.column_names else "rain_mm"
            pn, ps = conn.execute(f'SELECT count(*), coalesce(sum("{vcol}"), 0)::float8 FROM serving."{name}" '
                                  f'WHERE "{tcol}" BETWEEN %s AND %s', (lo, hi)).fetchone()
            ds = pc.sum(t[vcol].cast(pa.float64())).as_py() or 0.0
            check(pn == t.num_rows and abs(ds - ps) <= args.tol * max(1.0, abs(ds)), f"{name}: số dòng và tổng {vcol} trong cửa sổ",
                  f"{lo:%Y-%m-%d %H:%M} → {hi:%Y-%m-%d %H:%M}: Delta {t.num_rows:,} / {ds:.3f}, Postgres {pn:,} / {ps:.3f}")
        # bảng Parquet thay toàn bộ
        for name, (sub, _, _) in PARQUET.items():
            path = Path(args.data_dir) / "gold" / sub
            if not path.exists():
                print(f"(bỏ qua) {name}: chưa có file")
                continue
            t = pq.read_table(path)
            pn, = conn.execute(f'SELECT count(*) FROM serving."{name}"').fetchone()
            pg_cols = {r[0] for r in conn.execute("SELECT column_name FROM information_schema.columns WHERE table_schema = "
                                                  "'serving' AND table_name = %s", (name,)).fetchall()}
            num = [f.name for f in t.schema if (pa.types.is_floating(f.type) or pa.types.is_integer(f.type))
                   and f.name in pg_cols][:3]
            sums = [(c, pc.sum(t[c].cast(pa.float64())).as_py() or 0.0,
                     conn.execute(f'SELECT coalesce(sum("{c}"), 0)::float8 FROM serving."{name}"').fetchone()[0]) for c in num]
            check(pn == t.num_rows and all(abs(a - b) <= args.tol * max(1.0, abs(a)) for _, a, b in sums),
                  f"{name}: số dòng và tổng cột số", f"Parquet {t.num_rows:,}, Postgres {pn:,}; "
                  + ", ".join(f"{c} {a:.3f}/{b:.3f}" for c, a, b in sums))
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
            conn.rollback()
            views = ["forecast_current", "island_forecast", "alert_recent", "reliability", "skill_summary", "station_month_clim",
                     "ops_cycles", "ops_freshness"]
            counts = {v: conn.execute(f"SELECT count(*) FROM web.{v}").fetchone()[0] for v in views}
            check(counts["forecast_current"] > 0 and counts["reliability"] > 0, "rf_reader: đọc được mọi view web.*",
                  ", ".join(f"{v} {n:,}" for v, n in counts.items()))
    return check.summary()


if __name__ == "__main__":
    sys.exit(main())
