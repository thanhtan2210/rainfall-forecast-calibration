"""Thí nghiệm D: biến NWP mới (tải thử một ô mỗi mô hình, rainfall.ingest.pilot_openmeteo_extra) có nâng BSS không?

Giao thức (cố định trước khi xem kết quả):
  train ≤ 2025-06-30 · dev 2025-07-01…2026-03-31 · holdout ≥ 2026-04-01 (chỉ chấm với --holdout, một lần, và chỉ khi dev đạt)
  base = baseline.features + lead one-hot, logistic; nhánh "moist" = base + độ ẩm, điểm sương, mây, áp suất (trung bình
  ngày), log1p CAPE lớn nhất ngày. Mỗi mô hình NWP chuẩn hóa theo train rồi lấy trung bình các mô hình (thiếu → 0).
  Đạt khi CI 95 % (bootstrap theo tuần, 1000 lần) của ΔBSS > 0 ở ít nhất MỘT ngưỡng; ba ngưỡng là ba phép thử nên đọc
  kèm mức Bonferroni (98,3 %). BSS so với tần suất theo tháng của train.
Chọn lần chạy như gold.fcst_nwp_daily: init mới nhất có issue_time ≤ 00:00Z ngày phát hành, đủ 24 giờ.

  python -m rainfall.model.experiment_extra_nwp [--holdout]
"""
import argparse
import sys
from datetime import date
from pathlib import Path

import duckdb
import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler

from rainfall.common.paths import ROOT
from rainfall.model import baseline as B

VARS = ["relative_humidity_2m", "dew_point_2m", "cloud_cover", "surface_pressure", "cape"]


def daily(pilot: Path) -> dict[tuple, float]:
    """(biến, mô hình, ngày mục tiêu epoch, hạn) → giá trị ngày. Biến tức thời tại V: ngày SGT của (V − 1 h) như mưa."""
    con = duckdb.connect()
    con.execute("SET TimeZone='UTC'")
    rows = con.execute(f"""
        WITH b AS (SELECT *, CAST(CAST(event_time AS TIMESTAMP) + INTERVAL 7 HOUR AS DATE) AS td
                   FROM read_parquet('{pilot.as_posix()}/model=*/*.parquet', hive_partitioning=false)),
        p AS (SELECT b.*, l.lead_d, row_number() OVER (PARTITION BY model, variable, event_time, l.lead_d
                                                       ORDER BY init_time DESC, previous_day) rn
              FROM b CROSS JOIN (SELECT CAST(range AS INTEGER) lead_d FROM range(1, 6)) l
              WHERE issue_time <= CAST(CAST(td - l.lead_d AS TIMESTAMP) AS TIMESTAMPTZ))
        SELECT variable, model, CAST(td - DATE '1970-01-01' AS INTEGER), lead_d,
               CASE WHEN variable = 'cape' THEN ln(1 + greatest(max(value), 0)) ELSE avg(value) END
        FROM p WHERE rn = 1 GROUP BY 1, 2, 3, 4 HAVING count(*) = 24""").fetchall()
    return {(v, m, t, ld): x for v, m, t, ld, x in rows}


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-dir", default=str(ROOT / "data"))
    ap.add_argument("--holdout", action="store_true")
    args = ap.parse_args()
    data = Path(args.data_dir)
    i = lambda s: (date.fromisoformat(s) - B.EPOCH).days  # noqa: E731
    d = B.load(data)
    fc = np.column_stack([d[f"fcst_{m}_mm"] for m in B.MODELS])
    t = d["tday"].astype(int)
    train = t <= i("2025-06-30")
    test = t >= i("2026-04-01") if args.holdout else (t >= i("2025-07-01")) & (t <= i("2026-03-31"))
    tab = daily(data / "interim/pilot_nwp")
    key = list(zip(t, d["lead_d"].astype(int), strict=True))
    cols = []
    for v in VARS:
        z = []
        for m in B.MODELS:
            x = np.array([tab.get((v, m, a, b), np.nan) for a, b in key])
            if np.isfinite(x[train]).sum() < 1000:
                continue
            print(f"{v:22} {m:22} phủ train {np.isfinite(x[train]).mean():.0%} test {np.isfinite(x[test]).mean():.0%}")
            z.append((x - np.nanmean(x[train])) / np.nanstd(x[train]))
        zz = np.array(z)
        n = np.isfinite(zz).sum(0)
        cols.append(np.where(n > 0, np.nansum(zz, 0) / np.maximum(n, 1), np.nan))
    extra = np.column_stack(cols)
    ok = np.isfinite(d["rain_mm"]) & ~np.all(np.isnan(fc), axis=1) & np.isfinite(extra).all(axis=1)
    tr, te = np.where(ok & train)[0], np.where(ok & test)[0]
    print(f"{'HOLDOUT' if args.holdout else 'DEV'}: train {len(tr):,} · test {len(te):,}")
    xb, xe = (B.features(d, k, True) for k in (tr, te))
    rng = np.random.default_rng(0)
    wk = t[te] // 7
    uw, wi = np.unique(wk, return_inverse=True)
    draws = rng.integers(0, len(uw), (1000, len(uw)))
    for th in (1, 10, 25):
        y = (d["rain_mm"] >= th).astype(float)
        clim = np.array([y[tr][d["tmonth"][tr] == mo].mean() for mo in range(1, 13)])[d["tmonth"][te].astype(int) - 1]

        def fit(a, b, y=y):
            s = StandardScaler().fit(a)
            return LogisticRegression(max_iter=5000).fit(s.transform(a), y[tr]).predict_proba(s.transform(b))[:, 1]
        p0, p1 = fit(xb, xe), fit(np.hstack([xb, extra[tr]]), np.hstack([xe, extra[te]]))
        yt = y[te]
        w = lambda e, wi=wi: np.bincount(wi, e, len(uw))  # noqa: E731
        e0, e1, er = w((p0 - yt) ** 2), w((p1 - yt) ** 2), w((clim - yt) ** 2)
        dl = ((e0 - e1)[draws].sum(1)) / er[draws].sum(1)
        q = np.percentile(dl, [2.5, 97.5, 0.83, 99.17])
        print(f"≥{th:2} mm  BSS base {1 - e0.sum() / er.sum():+.4f}  moist {1 - e1.sum() / er.sum():+.4f}  Δ {(e0 - e1).sum() / er.sum():+.4f}"
              f"  CI95 [{q[0]:+.4f}, {q[1]:+.4f}]  CI98,3 [{q[2]:+.4f}, {q[3]:+.4f}]")
        for ld in range(1, 6):
            k = d["lead_d"][te] == ld
            r = ((clim - yt) ** 2)[k].sum()
            print(f"    hạn {ld}: base {1 - ((p0 - yt) ** 2)[k].sum() / r:+.3f}  moist {1 - ((p1 - yt) ** 2)[k].sum() / r:+.3f}")


if __name__ == "__main__":
    main()
