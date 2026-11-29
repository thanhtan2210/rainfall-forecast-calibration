"""Áp cal-region (rainfall.model.region_model) lên bản tin mới nhất của bản chính trong serving.forecast → serving.forecast_region.

Gom trạm theo vùng (tâm vùng gần nhất, cùng hàm với lúc huấn luyện), mỗi (vùng, ngày mục tiêu, hạn 1–5) một vector
feature (region_model.group_features), áp model.json bằng numpy. Ghi đè hàng cùng khóa (chạy lại được). Mặc định
phát hành mới nhất; --issue YYYY-MM-DD để chạy bù.

  python -m rainfall.serving.region_forecast [--issue 2026-11-28] [--dry-run]
"""
import argparse
import io
import json
import os
import sys
from datetime import date
from pathlib import Path

import numpy as np
import psycopg

from rainfall.batch.build_blog_posts import latest_issue
from rainfall.common.config import MODELS
from rainfall.common.paths import ROOT
from rainfall.model.region_model import METHOD, apply, group_features, region_of

UPSERT = """
INSERT INTO serving.forecast_region (issue_date_sgt, target_day_sgt, lead_d, region, model_version, n_stations,
  p_ge_1, p_ge_10, p_ge_25, clim_ge_1, clim_ge_10, clim_ge_25)
VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
ON CONFLICT (issue_date_sgt, target_day_sgt, region, model_version) DO UPDATE SET
  lead_d = EXCLUDED.lead_d, n_stations = EXCLUDED.n_stations, p_ge_1 = EXCLUDED.p_ge_1, p_ge_10 = EXCLUDED.p_ge_10,
  p_ge_25 = EXCLUDED.p_ge_25, clim_ge_1 = EXCLUDED.clim_ge_1, clim_ge_10 = EXCLUDED.clim_ge_10,
  clim_ge_25 = EXCLUDED.clim_ge_25, created_at = now()
"""


def load_model(model_dir: Path) -> dict:
    version = (model_dir / "CURRENT").read_text(encoding="utf-8").strip()
    return json.loads((model_dir / version / "model.json").read_text(encoding="utf-8"))


def region_rows(m: dict, rows: list[tuple]) -> list[tuple]:
    """rows: (target_day, lead_d, lat, lon, fcst_* theo MODELS…, obs_24h, obs_72h) → hàng ghi forecast_region (chưa có
    issue). Hàm thuần — kiểm ở tests/test_region_model.py."""
    groups: dict[tuple, list[tuple]] = {}
    for r in rows:
        if r[1] in m["leads"]:
            groups.setdefault((r[0], r[1], region_of(r[2], r[3])), []).append(r)
    out = []
    for (day, lead, reg), g in sorted(groups.items()):
        fc = np.array([[np.nan if v is None else v for v in x[4:4 + len(MODELS)]] for x in g], dtype=float)
        o = np.array([[np.nan if v is None else v for v in x[4 + len(MODELS):]] for x in g], dtype=float)
        X = group_features(fc, o[:, 0], o[:, 1], day.month, lead, reg)[None, :]
        p = apply(m, X)
        clim = [m["clim"][str(t)].get(f"{reg}|{day.month}") for t in (1, 10, 25)]
        out.append((day, lead, reg, m["model_version"], len(g), *(float(p[t][0]) for t in (1, 10, 25)), *clim))
    return out


def main() -> None:
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dsn", default=os.environ.get("RF_PG_DSN"))
    ap.add_argument("--model-dir", default=str(ROOT / "models" / METHOD))
    ap.add_argument("--issue", default=None)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    if not args.dsn:
        sys.exit("LỖI: thiếu RF_PG_DSN")
    m = load_model(Path(args.model_dir))
    with psycopg.connect(args.dsn) as conn, conn.cursor() as cur:
        issue, sel = latest_issue(cur)
        if args.issue:
            issue = date.fromisoformat(args.issue)
            cur.execute("""SELECT f.selection FROM serving.forecast f JOIN serving.model_registry r
                           ON r.model_version = f.model_version AND r.role = 'current'
                           WHERE f.issue_date_sgt = %s AND f.selection IN ('latest', 'parity')
                           ORDER BY (f.selection = 'latest') DESC LIMIT 1""", (issue,))
            sel = (cur.fetchone() or (sel,))[0]
        if issue is None:
            sys.exit("chưa có bản tin")
        base = f"""FROM serving.forecast f JOIN serving.model_registry r ON r.model_version = f.model_version AND r.role = 'current'
                  WHERE f.selection = '{sel}'"""
        cols = ", ".join(f"f.fcst_{x}_mm" for x in MODELS)
        cur.execute(f"""SELECT f.target_day_sgt, f.lead_d, f.station_lat, f.station_lon, {cols}, f.obs_rain_24h, f.obs_rain_72h
                        {base} AND f.issue_date_sgt = %s""", (issue,))
        out = region_rows(m, cur.fetchall())
        for r in out:
            print(f"{r[0]} hạn {r[1]} {r[2]:8} {r[4]:3} trạm  ≥1 {r[5]:.0%}  ≥10 {r[6]:.0%}  ≥25 {r[7]:.0%}")
        if args.dry_run or not out:
            return
        cur.executemany(UPSERT, [(issue, *r) for r in out])
        conn.commit()
        print(f"đã ghi {len(out)} hàng cho bản tin {issue} ({m['model_version']})", file=sys.stderr)


if __name__ == "__main__":
    main()
