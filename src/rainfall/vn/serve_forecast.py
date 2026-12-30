"""Bản tin hằng ngày cho Việt Nam: phát hành 19:00 giờ Việt Nam (12Z) ngày I, dự báo ngày mưa I+1 … I+3.

  1. Tải Previous Runs (cùng biến, mô hình, cách ghép như lúc train) cho 33 trạm, khoảng I−1 … I+3
     → data/vn/live/<I>/<nhóm>/<wmo>.json.gz (giữ lại để chạy lại cho cùng kết quả).
  2. Số đo trạm: Delta data/delta/vn/silver/synop (rainfall.streaming.streaming_vn) gộp với lịch sử
     data/vn/silver/synop.parquet; bản Delta thắng khi trùng (trạm, giờ).
  3. Áp model CURRENT (models/vn-v1) → serving_vn.forecast: xác suất, kết luận rain / dry / uncertain theo ngưỡng
     của miền. Chạy lại cùng I ghi đè (ON CONFLICT), không tạo dòng trùng.
  4. Chấm mọi dự báo đã có số đo mà chưa chấm (→ serving_vn.score); cập nhật serving_vn.obs_daily (mọi ngày từ 2024; chỉ ghi dòng đổi).
  5. Ghi serving_vn.model: meta và kết quả kiểm tra cuối (holdout.json) của model đang dùng, cho trang chấm điểm.

Chỉ dùng thông tin có trước 12Z ngày I: previous_day{k} cho 16 giờ đầu, previous_day{k+1} cho 8 giờ cuối, số đo ≤ 12Z.
Cron trên server: 13:30 UTC hằng ngày (sau khi trạm báo 12Z ~30–60 phút).

  python -m rainfall.vn.serve_forecast [--issue 2026-12-22] [--dry-run]
"""
import argparse
import gzip
import json
import os
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from rainfall.common.config import MODELS
from rainfall.common.paths import DATA
from rainfall.vn.build_training_set import (
    EXTRA,
    EXTRA_GROUP,
    EXTRA_MODELS,
    SILVER,
    SYNOP_COLS,
    labels,
    make_row,
    neighbours,
    station_series,
    synop_obs,
)
from rainfall.vn.config import LEADS, MODEL_DIR, REPORT_HOUR_UTC, VN_DATA, stations
from rainfall.vn.ingest_forecast import API, get
from rainfall.vn.train_model import predict_parts

LIVE = VN_DATA / "live"
DELTA_SILVER = DATA / "delta" / "vn" / "silver" / "synop"
GROUPS = {"precipitation": (["precipitation"], MODELS), EXTRA_GROUP: (list(EXTRA), EXTRA_MODELS)}
SCORE_LOOKBACK_D = 60
OBS_FROM = date(2024, 1, 1)                        # số đo ngày lên Postgres từ đây (lịch sử, khí hậu trạm, cảnh báo)

UPSERT_FC = """
INSERT INTO serving_vn.forecast (issue_date, wmo, target_day, lead_d, threshold_mm, model_version, p, p_lr, p_gb,
  conclusion_cut, decision, fcst_mean_mm)
VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
ON CONFLICT (issue_date, wmo, target_day, threshold_mm, model_version) DO UPDATE SET
  lead_d = EXCLUDED.lead_d, p = EXCLUDED.p, p_lr = EXCLUDED.p_lr, p_gb = EXCLUDED.p_gb,
  conclusion_cut = EXCLUDED.conclusion_cut, decision = EXCLUDED.decision, fcst_mean_mm = EXCLUDED.fcst_mean_mm,
  created_at = now()
"""
UPSERT_OBS = """
INSERT INTO serving_vn.obs_daily (wmo, day, rain_mm) VALUES (%s, %s, %s)
ON CONFLICT (wmo, day) DO UPDATE SET rain_mm = EXCLUDED.rain_mm, updated_at = now()
WHERE serving_vn.obs_daily.rain_mm IS DISTINCT FROM EXCLUDED.rain_mm
"""
UPSERT_MODEL = """
INSERT INTO serving_vn.model (version, meta, holdout) VALUES (%s, %s, %s)
ON CONFLICT (version) DO UPDATE SET meta = EXCLUDED.meta, holdout = EXCLUDED.holdout, updated_at = now()
"""
UPSERT_ST = """
INSERT INTO serving_vn.station (wmo, name, lat, lon, elev_m, region) VALUES (%s, %s, %s, %s, %s, %s)
ON CONFLICT (wmo) DO UPDATE SET name = EXCLUDED.name, lat = EXCLUDED.lat, lon = EXCLUDED.lon,
  elev_m = EXCLUDED.elev_m, region = EXCLUDED.region, updated_at = now()
"""
# Chấm lại cả dự báo đã chấm nếu số đo đổi (bản sửa SYNOP); khớp ngày mưa với số đo theo (trạm, ngày).
SCORE = """
INSERT INTO serving_vn.score (issue_date, wmo, target_day, lead_d, threshold_mm, model_version, rain_mm, observed,
  correct, decided, raw_correct)
SELECT f.issue_date, f.wmo, f.target_day, f.lead_d, f.threshold_mm, f.model_version, o.rain_mm,
       o.rain_mm >= f.threshold_mm, (f.p >= 0.5) = (o.rain_mm >= f.threshold_mm), f.decision <> 'uncertain',
       CASE WHEN f.fcst_mean_mm IS NULL THEN NULL ELSE (f.fcst_mean_mm >= f.threshold_mm) = (o.rain_mm >= f.threshold_mm) END
FROM serving_vn.forecast f JOIN serving_vn.obs_daily o ON o.wmo = f.wmo AND o.day = f.target_day
WHERE f.target_day >= %s
ON CONFLICT (issue_date, wmo, target_day, threshold_mm, model_version) DO UPDATE SET
  rain_mm = EXCLUDED.rain_mm, observed = EXCLUDED.observed, correct = EXCLUDED.correct, decided = EXCLUDED.decided,
  raw_correct = EXCLUDED.raw_correct, scored_at = now()
WHERE serving_vn.score.rain_mm IS DISTINCT FROM EXCLUDED.rain_mm
"""


def default_issue(now: datetime) -> date:
    """Bản tin mới nhất đã tới giờ phát hành: trước 12Z thì là của hôm qua."""
    return (now.astimezone(timezone.utc) - timedelta(hours=REPORT_HOUR_UTC)).date()


def fetch(issue: date, root: Path) -> int:
    """Tải Previous Runs I−1 … I+3 cho mọi trạm (đã có file thì bỏ qua); trả số file tải mới."""
    n = 0
    hi = max(LEADS) + 1
    for group, (vars_, models) in GROUPS.items():
        hourly = ",".join(f"{v}_previous_day{d}" for v in vars_ for d in range(1, hi + 1))
        for s in stations():
            f = root / group / f"{s['wmo']}_{issue}.json.gz"
            if f.exists():
                continue
            d = get(f"{API}?latitude={s['lat']}&longitude={s['lon']}&hourly={hourly}&models={','.join(models)}"
                    f"&start_date={issue - timedelta(days=1)}&end_date={issue + timedelta(days=max(LEADS))}"
                    f"&timezone=GMT")
            f.parent.mkdir(parents=True, exist_ok=True)
            tmp = f.with_suffix(".tmp")
            tmp.write_bytes(gzip.compress(json.dumps(d, separators=(",", ":")).encode(), mtime=0))
            os.replace(tmp, f)
            n += 1
    return n


def synop_table(history: Path = SILVER, delta: Path = DELTA_SILVER) -> pa.Table:
    """Lịch sử Parquet + Delta streaming; trùng (trạm, giờ) thì giữ bản Delta."""
    cols = ["wmo", "time", "rain_24h", *SYNOP_COLS]
    schema = pa.schema([("wmo", pa.string()), ("time", pa.timestamp("us", tz="UTC")),
                        *[(c, pa.float64()) for c in cols[2:]]])
    parts = []
    if (delta / "_delta_log").exists():
        from deltalake import DeltaTable
        parts.append(DeltaTable(str(delta)).to_pyarrow_table(columns=cols).cast(schema))
    if history.exists():
        h = pq.read_table(history, columns=cols).cast(schema)
        if parts:
            seen = set(zip(parts[0]["wmo"].to_pylist(), parts[0]["time"].to_pylist()))
            h = h.filter(pa.array([(w, t) not in seen for w, t in zip(h["wmo"].to_pylist(), h["time"].to_pylist())]))
        parts.append(h)
    if not parts:
        raise SystemExit("LỖI: chưa có số đo SYNOP")
    return pa.concat_tables(parts)


def forecast_rows(issue: date, root: Path, syn: pa.Table) -> tuple[list[dict], dict]:
    lab, obs, st = labels(syn), synop_obs(syn), stations()
    near = neighbours(st)
    rows = []
    for s in st:
        t0, F, E = station_series(s["wmo"], root)
        if t0 is None:
            continue
        for k in LEADS:
            r = make_row(s, issue + timedelta(days=k), k, t0, F, E, lab, obs, near, None)
            if r is not None:
                rows.append(r)
    return rows, lab


def decide(p: np.ndarray, cut: np.ndarray) -> list[str]:
    return ["uncertain" if max(x, 1 - x) < c else ("rain" if x >= 0.5 else "dry") for x, c in zip(p, cut)]


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--issue", type=date.fromisoformat, default=None)
    ap.add_argument("--dsn", default=os.environ.get("RF_PG_DSN"))
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    started = datetime.now(timezone.utc)
    issue = a.issue or default_issue(started)
    version = (MODEL_DIR / "CURRENT").read_text(encoding="utf-8").strip()
    mdir = MODEL_DIR / version
    meta = json.loads((mdir / "meta.json").read_text(encoding="utf-8"))
    root = LIVE / str(issue)
    n_new = fetch(issue, root)
    syn = synop_table()
    rows, lab = forecast_rows(issue, root, syn)
    if not rows:
        raise SystemExit(f"LỖI: không dựng được dòng nào cho bản tin {issue}")
    d = {c: np.array([r[c] for r in rows], dtype=object if c in ("wmo", "day", "region") else float)
         for c in rows[0] if c != "rain_mm"}
    raw = np.nanmean(np.column_stack([d[f"fcst_{m}_mm"] for m in MODELS]), 1)
    out = []
    for mm, (plr, pgb) in predict_parts(mdir, d).items():
        p = (plr + pgb) / 2
        cut = np.array([meta["conclusion_cut"][str(mm)][g] for g in d["region"]])
        for i, dec in enumerate(decide(p, cut)):
            out.append((issue, d["wmo"][i], d["day"][i], int(d["lead_d"][i]), mm, version, float(p[i]), float(plr[i]),
                        float(pgb[i]), float(cut[i]), dec, None if np.isnan(raw[i]) else float(raw[i])))
    n_st = len(set(d["wmo"]))
    dec1 = [r[10] for r in out if r[4] == 1 and r[3] == 1]
    print(f"bản tin {issue} ({version}): {len(rows)} dòng, {n_st} trạm, tải mới {n_new} file | ≥1 mm ngày mai: "
          f"mưa {dec1.count('rain')}, không mưa {dec1.count('dry')}, chưa chắc {dec1.count('uncertain')}")
    if a.dry_run:
        return 0
    if not a.dsn:
        raise SystemExit("LỖI: thiếu RF_PG_DSN")
    import psycopg
    since = issue - timedelta(days=SCORE_LOOKBACK_D)
    keep = OBS_FROM
    obs_rows = [(w, day, mm) for w, days in lab.items() for day, mm in days.items() if day >= keep]
    hold = mdir / "holdout.json"
    with psycopg.connect(a.dsn) as conn, conn.cursor() as cur:
        cur.executemany(UPSERT_ST, [(s["wmo"], s["name"], s["lat"], s["lon"], s["elev_m"], s["region"])
                                    for s in stations()])
        cur.executemany(UPSERT_OBS, obs_rows)
        cur.execute(UPSERT_MODEL, (version, json.dumps(meta), hold.read_text(encoding="utf-8") if hold.exists() else None))
        cur.executemany(UPSERT_FC, out)
        cur.execute(SCORE, (since,))
        scored = cur.rowcount
        cur.execute("INSERT INTO serving_vn.run (started, finished, status, detail) VALUES (%s, now(), 'ok', %s)",
                    (started, json.dumps({"issue": str(issue), "version": version, "rows": len(out), "stations": n_st,
                                          "new_files": n_new, "obs_rows": len(obs_rows), "scored": scored})))
        conn.commit()
    print(f"đã ghi {len(out)} dự báo, {len(obs_rows)} số đo, chấm {scored} dòng", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
