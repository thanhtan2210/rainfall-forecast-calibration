"""Ghép nhãn mưa 24 giờ (SYNOP 12Z) với mưa dự báo (Previous Runs) → data/vn/gold/training_set.parquet.

Một dòng cho mỗi (trạm, ngày mưa D, hạn k). Phát hành lúc 12Z ngày D−k. Giờ thứ h (1…24) của ngày mưa:
  h ≤ 16: previous_day{k}   — lần chạy khởi tạo ≤ phát hành − 8 giờ, đã công bố khi phát hành
  h > 16: previous_day{k+1} — nếu dùng previous_day{k} thì có thể là lần chạy chưa công bố lúc phát hành (rò rỉ)
Mô hình thiếu bất kỳ giờ nào → tổng của mô hình đó là NaN, không coi giờ thiếu là 0.

  python -m rainfall.vn.build_training_set
"""
import gzip
import json
import os
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from rainfall.common.config import MODELS
from rainfall.vn.config import FRESH_HOURS, LEADS, RAW, REPORT_HOUR_UTC, VN_DATA, stations

SILVER = VN_DATA / "silver" / "synop.parquet"
# Thông số phụ đã chốt (rainfall-forecast-calibration, 21/12/2026): bức xạ, độ ẩm, điểm sương dự báo.
EXTRA_GROUP = "radiation_humidity"
EXTRA_MODELS = ["gfs_seamless", "icon_seamless", "ecmwf_ifs025", "gem_global"]
EXTRA = {"shortwave_radiation": ("mean",), "relative_humidity_2m": ("mean", "min"), "dew_point_2m": ("mean",)}
SYNOP_COLS = ["temp", "dewpoint", "slp", "wind_speed", "wind_dir", "cloud_okta"]
N_NEIGHBOURS = 4
GOLD = VN_DATA / "gold" / "training_set.parquet"


def compose(fresh: np.ndarray, older: np.ndarray, end: int) -> np.ndarray:
    """24 giá trị theo giờ của ngày mưa kết thúc tại chỉ số `end` (gồm cả end); NaN nếu ngoài khoảng dữ liệu."""
    if end < 23 or end >= len(fresh):
        return np.full(24, np.nan)
    w = fresh[end - 23:end + 1].copy()
    w[FRESH_HOURS:] = older[end - 23 + FRESH_HOURS:end + 1]
    return w


def load_hourly(group: str, wmo: str, days, models, var: str | None = None,
                root: Path = RAW / "previous_runs") -> tuple[date | None, dict]:
    """Nối các file của một trạm (root/<group>/<wmo>_*.json.gz) → (ngày đầu, {(n, mô hình): mảng theo giờ liên tục})."""
    parts = []
    for f in sorted((root / group).glob(f"{wmo}_*.json.gz")):
        h = json.loads(gzip.decompress(f.read_bytes()))["hourly"]
        parts.append((datetime.fromisoformat(h["time"][0]), h))
    if not parts:
        return None, {}
    t0 = min(p[0] for p in parts)
    n = max(int((t - t0).total_seconds() // 3600) + len(h["time"]) for t, h in parts)
    out = {(d, m): np.full(n, np.nan) for d in days for m in models}
    for t, h in parts:
        o = int((t - t0).total_seconds() // 3600)
        for d, m in out:
            v = h.get(f"{var or group}_previous_day{d}_{m}")
            if v is not None:
                out[d, m][o:o + len(v)] = np.array(v, dtype=float)   # None → nan
    return t0.date(), out


def labels(t: pa.Table | None = None) -> dict[str, dict[date, float]]:
    """Mưa 24 giờ báo lúc 12Z: {trạm: {ngày mưa: mm}}. t: bảng SYNOP (mặc định silver Parquet)."""
    t = (t if t is not None else pq.read_table(SILVER)).select(["wmo", "time", "rain_24h"])
    t = t.filter(pc.and_(pc.is_valid(t["rain_24h"]), pc.equal(pc.hour(t["time"]), REPORT_HOUR_UTC)))
    out: dict = {}
    for w, ts, r in zip(t["wmo"].to_pylist(), t["time"].cast(pa.timestamp("us")).to_pylist(), t["rain_24h"].to_pylist()):
        out.setdefault(w, {})[ts.date()] = r
    return out


def labels_filled() -> dict[str, dict[date, float]]:
    """labels() + GHCNh ở những ngày Ogimet thiếu (hai nguồn khớp 99% ở ngày chung: rainfall.vn.verify_obs)."""
    out = labels()
    for f in sorted((RAW / "ghcnh").glob("ob_VMM000*_*.csv")):
        d = out.setdefault(f.name[9:14], {})
        for ln in f.read_text(encoding="utf-8").splitlines():
            t, v = ln.split(",")[:2]
            if t[11:13] == f"{REPORT_HOUR_UTC:02d}" and 0 <= float(v) < 900:
                d.setdefault(date.fromisoformat(t[:10]), float(v))
    return out


def synop_obs(t: pa.Table | None = None) -> dict[tuple[str, datetime], dict]:
    """(trạm, giờ UTC) → quan trắc SYNOP (nhiệt độ, điểm sương, khí áp, gió, mây)."""
    t = (t if t is not None else pq.read_table(SILVER)).select(["wmo", "time", *SYNOP_COLS])
    rows = t.cast(pa.schema([("wmo", pa.string()), ("time", pa.timestamp("us")),
                             *[(c, pa.float64()) for c in SYNOP_COLS]])).to_pylist()
    return {(r["wmo"], r["time"]): r for r in rows}


def station_features(obs: dict, wmo: str, issue: datetime) -> dict:
    """Quan trắc tại trạm lúc phát hành và thay đổi so với 24 giờ trước; chỉ dùng số đo ≤ giờ phát hành."""
    now, ago = obs.get((wmo, issue), {}), obs.get((wmo, issue - timedelta(hours=24)), {})
    g = lambda r, c: r.get(c) if r.get(c) is not None else np.nan  # noqa: E731
    ws, wd = g(now, "wind_speed"), np.deg2rad(g(now, "wind_dir"))
    past = [obs.get((wmo, issue - timedelta(hours=h)), {}) for h in range(0, 24, 3)]
    dep = [g(r, "temp") - g(r, "dewpoint") for r in past]
    out = {f"st_{c}": g(now, c) for c in ("temp", "dewpoint", "slp", "wind_speed", "cloud_okta")}
    out |= {"st_u": -ws * np.sin(wd), "st_v": -ws * np.cos(wd),
            "st_dep_mean24": float(np.nanmean(dep)) if np.isfinite(dep).any() else np.nan,
            "st_cloud_mean24": float(np.nanmean([g(r, "cloud_okta") for r in past]))
            if any(r.get("cloud_okta") is not None for r in past) else np.nan}
    out |= {f"st_d{c}_24h": g(now, c) - g(ago, c) for c in ("temp", "dewpoint", "slp")}
    return {k: (None if not np.isfinite(v) else float(v)) for k, v in out.items()}


def extra_features(E: dict, k: int, end: int) -> dict:
    """Bức xạ, độ ẩm, điểm sương dự báo của ngày mưa (ghép k / k+1 như mưa), trung bình các mô hình."""
    out = {}
    for var, stats in EXTRA.items():
        w = np.array([compose(E[var][k, m], E[var][k + 1, m], end) for m in EXTRA_MODELS])
        w = w[np.isfinite(w).sum(1) >= 20]
        for st in stats:
            v = [np.nanmean(x) if st == "mean" else np.nanmin(x) for x in w]
            out[f"{var}_{st}"] = float(np.mean(v)) if v else None
    return out


def neighbours(st: list[dict]) -> dict[str, list[str]]:
    d = lambda a, b: (a["lat"] - b["lat"]) ** 2 + (a["lon"] - b["lon"]) ** 2  # noqa: E731
    return {a["wmo"]: [b["wmo"] for b in sorted((b for b in st if b is not a), key=lambda b: d(a, b))[:N_NEIGHBOURS]]
            for a in st}


def station_series(wmo: str, root: Path = RAW / "previous_runs") -> tuple[date | None, dict, dict]:
    """(gốc thời gian, mưa {(n, mô hình): mảng giờ}, thông số phụ {biến: {(n, mô hình): mảng giờ}}) cùng gốc."""
    days = range(1, max(LEADS) + 2)
    t0, F = load_hourly("precipitation", wmo, days, MODELS, root=root)
    E = {}
    for var in EXTRA:
        e0, E[var] = load_hourly(EXTRA_GROUP, wmo, days, EXTRA_MODELS, var, root=root)
        if t0 is not None and e0 is not None:
            shift = (t0 - e0).days * 24                      # đưa về cùng gốc thời gian với mưa
            E[var] = {key: a[shift:] if shift >= 0 else np.concatenate([np.full(-shift, np.nan), a])
                      for key, a in E[var].items()}
        if not E[var]:
            E[var] = {(d, m): np.full(0, np.nan) for d in days for m in EXTRA_MODELS}
    return t0, F, E


def make_row(s: dict, D: date, k: int, t0: date, F: dict, E: dict, lab: dict, obs: dict, near: dict,
             rain: float | None) -> dict | None:
    """Một dòng (trạm s, ngày mưa D, hạn k) chỉ từ thông tin có lúc phát hành 12Z ngày D−k; None nếu thiếu dự báo mưa."""
    end = (D - t0).days * 24 + REPORT_HOUR_UTC
    w = np.array([compose(F[k, m], F[k + 1, m], end) for m in MODELS])
    ok = np.isfinite(w).all(1)
    if not ok.any():
        return None
    mean = w[ok].mean(0)
    older = np.array([F[k + 1, m][end - 23:end + 1] for m in MODELS if F[k + 1, m].size > end])
    older = older[np.isfinite(older).all(1)] if older.size else older
    issue = datetime(D.year, D.month, D.day, REPORT_HOUR_UTC) - timedelta(days=k)
    own = lab.get(s["wmo"], {})
    nb = [lab.get(w_, {}).get(D - timedelta(days=k)) for w_ in near[s["wmo"]]]
    nb = [x for x in nb if x is not None]
    return {"wmo": s["wmo"], "day": D, "lead_d": k, "rain_mm": rain, "region": s["region"],
            "lat": s["lat"], "lon": s["lon"], "elev_m": s["elev_m"],
            **{f"fcst_{m}_mm": float(w[i].sum()) if ok[i] else None for i, m in enumerate(MODELS)},
            "hour_max": float(mean.max()), "h01_08": float(mean[:8].sum()),
            "h09_16": float(mean[8:16].sum()), "h17_24": float(mean[16:].sum()),
            "wet_hours": float((mean >= .1).sum()),
            # số đo trạm đã có lúc phát hành: ngày mưa kết thúc đúng giờ phát hành và hai ngày trước đó
            **{f"obs_d{j}": own.get(D - timedelta(days=k + j)) for j in range(3)},
            # độ ổn định: tổng 24 giờ của lần chạy cũ hơn một ngày (previous_day{k+1})
            "older_mm": float(older.sum(1).mean()) if len(older) else None,
            "nb_rain_log": float(np.mean(np.log1p(nb))) if nb else None,
            "nb_wet_frac": float(np.mean(np.array(nb) >= 1)) if nb else None,
            **extra_features(E, k, end), **station_features(obs, s["wmo"], issue)}


def build() -> pa.Table:
    lab, rows, obs, st = labels_filled(), [], synop_obs(), stations()
    near = neighbours(st)
    for s in st:
        t0, F, E = station_series(s["wmo"])
        if t0 is None:
            continue
        for D, rain in lab.get(s["wmo"], {}).items():
            for k in LEADS:
                r = make_row(s, D, k, t0, F, E, lab, obs, near, rain)
                if r is not None:
                    rows.append(r)
    rows.sort(key=lambda r: (r["day"], r["wmo"], r["lead_d"]))
    return pa.Table.from_pylist(rows)


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    t = build()
    GOLD.parent.mkdir(parents=True, exist_ok=True)
    tmp = GOLD.with_suffix(".tmp")
    pq.write_table(t, tmp)
    os.replace(tmp, GOLD)
    print(f"{t.num_rows:,} dòng, {len(pc.unique(t['wmo']))} trạm, {pc.min(t['day'])} … {pc.max(t['day'])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
