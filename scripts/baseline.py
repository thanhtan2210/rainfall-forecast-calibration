"""Baseline và mô hình hiệu chỉnh đầu tiên cho hạn 1–5 ngày → docs/baseline_results.md.

Dữ liệu: gold.training_set (hạn 1–5) cho dự báo/feature; gold.obs_rain_daily cho climatology. Chia theo thời gian
theo NGÀY MỤC TIÊU, không xáo trộn: train: target_day ≤ --train-end; test: target_day ≥ --test-start. Mọi thống kê và
mô hình chỉ dùng dữ liệu ≤ --train-end.

Phương pháp (mỗi phương pháp cho xác suất P(mưa ≥ 1 mm) và lượng mưa mm):
  raw:<mô hình>   dự báo thô của từng mô hình; xác suất = 1 nếu dự báo ≥ 1 mm, ngược lại 0
  mmean           trung bình các mô hình; xác suất = 1 nếu trung bình ≥ 1 mm
  clim-month      climatology theo (trạm, tháng của ngày mục tiêu); ít hơn 20 ngày thì dùng tháng gộp mọi trạm
  clim-smooth     climatology làm mượt theo trạm: cửa sổ ±15 ngày theo ngày trong năm (vòng tròn, lịch năm nhuận);
                  ít hơn 20 ngày trong cửa sổ thì dùng cùng cửa sổ gộp mọi trạm
  clim-pooled     climatology gộp mọi trạm theo tháng
  Mỗi climatology tính cho hai độ dài dữ liệu, chỉ trên ngày có nhãn hợp lệ (final, ≥ 274/288 mốc) và ≤ --train-end:
  (short) từ --clim-short-start (mặc định 2024-01-25, trùng giai đoạn có dự báo); (long) từ --clim-long-start
  (mặc định 2016-12-01); (long) bị bỏ nếu dữ liệu NEA trước 2023 chưa được tải.
  frac-models     xác suất thô = tỷ lệ mô hình (trong số các mô hình dùng) dự báo ≥ 1 mm; lượng mưa = trung bình mô hình
  persist         mưa của ngày hôm trước ngày phát hành (đã có trước 08:00 SGT); xác suất = 1 nếu ≥ 1 mm
  cal-v1          hiệu chỉnh đầu tiên, huấn luyện RIÊNG TỪNG HẠN: hồi quy logistic cho P(≥ 1 mm) và hồi quy tuyến tính
                  trên log(1 + mưa) cho lượng mưa (có và không có smearing của Duan)
  mos-min         MOS tối giản: logistic một biến duy nhất là log(1 + trung bình các mô hình), riêng từng hạn;
                  lượng mưa từ hồi quy tuyến tính trên log(1 + mưa) cùng biến đó
  cal-v1-pooled   cùng mô hình nhưng MỘT mô hình gộp mọi hạn 1–5 với lead_d làm feature (one-hot)
  Feature: log(1 + dự báo) của các mô hình (thiếu → trung bình các mô hình còn lại), sin/cos của tháng, log(1 + mưa
  quan trắc 24h/72h/168h) trước giờ phát hành (+ cờ thiếu).
Quy ước metric: MAE dùng dự báo TRUNG VỊ (mô hình log1p không smearing = exp(trung vị của log) − 1), RMSE dùng dự báo
TRUNG BÌNH (có smearing của Duan). Phương pháp khác (raw, mmean, climatology, persist) dùng cùng một lượng mưa cho cả hai.
Metric: Brier Skill Score so với một climatology tham chiếu (--bss-ref), ROC AUC, MAE, RMSE, precision/recall/F1 cho ngưỡng
1 mm (ngưỡng xác suất 0.5; riêng cal-v1 còn có ngưỡng tối ưu F1 chọn trên train), theo hạn, theo mùa gió và hạn × mùa,
kèm số mẫu từng ô. Mùa (theo tháng của ngày mục tiêu): Đông Bắc 12–3, giữa mùa 1 (4–5), Tây Nam 6–9, giữa mùa 2 (10–11).
Tập đánh giá: mẫu test có đủ các mô hình và mưa hôm trước (để mọi phương pháp so trên cùng tập).

Biểu đồ reliability (cal-v1-pooled, frac-models, climatology) lưu vào docs/figures/. Nhận xét tóm tắt đầu báo cáo lấy từ
docs/baseline_notes.md nếu có.

  .venv/Scripts/python scripts/baseline.py [--train-end 2025-09-30] [--test-start 2025-10-01] [--out docs/baseline_results.md]
"""
import argparse
import io
import sys
from datetime import date, timedelta
from pathlib import Path

import duckdb
import matplotlib
import numpy as np
from sklearn.linear_model import LinearRegression, LogisticRegression
from sklearn.metrics import roc_auc_score
from sklearn.preprocessing import StandardScaler

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
MODELS = ["ecmwf_ifs025", "gfs_seamless", "gem_global", "jma_seamless", "ecmwf_aifs025_single"]
LEADS = [1, 2, 3, 4, 5]
SEASONS = {"Đông Bắc (12–3)": (12, 1, 2, 3), "Giữa mùa 1 (4–5)": (4, 5), "Tây Nam (6–9)": (6, 7, 8, 9),
           "Giữa mùa 2 (10–11)": (10, 11)}
CLIM_MIN_N = 20
CLIM_HALF_WINDOW = 15
CLIM_MIN_COVERAGE = 0.9  # climatology (long) chỉ dùng khi ≥ 90% ngày lịch có dữ liệu
EPOCH = date(1970, 1, 1)
# (tháng, ngày) → chỉ số 0…365 trong năm nhuận 2000 (29/2 có chỉ số riêng)
MD_TABLE = np.zeros((13, 32), dtype=int)
for _d in range(366):
    _x = date(2000, 1, 1) + timedelta(days=_d)
    MD_TABLE[_x.month, _x.day] = _d


def day_str(x) -> str:
    return (EPOCH + timedelta(days=int(x))).isoformat()


def days_to_md(tday: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Ngày epoch → (tháng 1…12, chỉ số ngày trong năm 0…365)."""
    dt = tday.astype("int64").astype("datetime64[D]")
    mon = dt.astype("datetime64[M]")
    m = mon.astype("int64") % 12 + 1
    dom = (dt - mon).astype("int64") + 1
    return m, MD_TABLE[m, dom]


def load(data: Path, lead_max: int = 5) -> dict[str, np.ndarray]:
    con = duckdb.connect()
    con.execute("SET TimeZone='UTC'")
    g = data / "gold"
    fc = ", ".join(f"t.fcst_{m}_mm" for m in MODELS)
    cur = con.execute(f"""
        SELECT t.station_id, t.lead_d, CAST(t.target_day_sgt - DATE '1970-01-01' AS INTEGER) AS tday,
               month(t.target_day_sgt) AS tmonth, {fc},
               t.obs_rain_24h, t.obs_rain_72h, t.obs_rain_168h, t.rain_mm, p.rain_mm AS prev_rain_mm
        FROM read_parquet('{(g / 'training_set').as_posix()}/issue_month=*/part-*.parquet') t
        LEFT JOIN read_parquet('{(g / 'obs_rain_daily').as_posix()}/month=*/part-*.parquet', hive_partitioning=true) p
          ON p.station_id = t.station_id AND p.day_sgt = t.issue_date_sgt - 1 AND p.is_final AND p.is_label_valid
        WHERE t.lead_d BETWEEN 1 AND {lead_max}
        ORDER BY t.issue_time, t.station_id, t.lead_d   -- join song song không giữ thứ tự: cố định để fit tất định
    """)
    names = [d[0] for d in cur.description]
    raw = cur.fetchnumpy()
    return {n: (np.asarray(raw[n], dtype=object) if n == "station_id" else np.ma.filled(raw[n].astype(float), np.nan))
            for n in names}


def load_clim_source(data: Path, start: int, end: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Ngày có nhãn hợp lệ của mọi trạm trong [start, end] (epoch days): station_id, tday, rain_mm."""
    con = duckdb.connect()
    con.execute("SET TimeZone='UTC'")
    raw = con.execute(f"""
        SELECT station_id, CAST(day_sgt - DATE '1970-01-01' AS INTEGER) AS tday, rain_mm
        FROM read_parquet('{(data / 'gold/obs_rain_daily').as_posix()}/month=*/part-*.parquet', hive_partitioning=true)
        WHERE is_final AND is_label_valid AND rain_mm IS NOT NULL
          AND CAST(day_sgt - DATE '1970-01-01' AS INTEGER) BETWEEN {start} AND {end}
    """).fetchnumpy()
    return np.asarray(raw["station_id"], dtype=object), raw["tday"].astype(int), raw["rain_mm"].astype(float)


class Clim:
    """Ba kiểu climatology từ một tập (trạm, ngày, mưa); dự báo cho (trạm, ngày mục tiêu) bất kỳ."""

    def __init__(self, stations, tday, rain):
        self.names = {s: i for i, s in enumerate(sorted(set(stations)))}
        S = len(self.names)
        si = np.array([self.names[s] for s in stations], dtype=int)
        m, md = days_to_md(tday)
        y = (rain >= 1).astype(float)
        self.n_days, self.n_stations = len(tday), S
        sd = np.zeros((3, S, 366)); sm = np.zeros((3, S, 12))
        for k, w in enumerate((np.ones_like(y), y, rain)):  # đếm, số ngày mưa, tổng mưa
            np.add.at(sd[k], (si, md), w)
            np.add.at(sm[k], (si, m - 1), w)
        self.sm = sm
        self.pm = sm.sum(axis=1)               # gộp mọi trạm theo tháng: (3, 12)
        self.total = sm.sum(axis=(1, 2))       # (3,)
        win = np.zeros_like(sd)
        for off in range(-CLIM_HALF_WINDOW, CLIM_HALF_WINDOW + 1):
            win += np.roll(sd, off, axis=2)
        self.win, self.pwin = win, win.sum(axis=1)  # (3, S, 366), (3, 366)

    @staticmethod
    def _pick(n, sy, sa, fb_n, fb_sy, fb_sa):
        use = n >= CLIM_MIN_N
        n, sy, sa = np.where(use, n, fb_n), np.where(use, sy, fb_sy), np.where(use, sa, fb_sa)
        with np.errstate(invalid="ignore", divide="ignore"):
            return sy / n, sa / n, ~use

    def predict(self, kind: str, stations, tday):
        si = np.array([self.names.get(s, -1) for s in stations], dtype=int)
        m, md = days_to_md(tday)
        known = si >= 0
        s0 = np.where(known, si, 0)
        ok_m = self.pm[0, m - 1] >= CLIM_MIN_N  # tháng gộp đủ ngày; không thì trung bình mọi tháng
        pm_n, pm_y, pm_a = (np.where(ok_m, self.pm[k, m - 1], self.total[k]) for k in range(3))
        if kind == "pooled":
            p, a, _ = self._pick(pm_n, pm_y, pm_a, pm_n, pm_y, pm_a)
            return p, a, np.zeros(len(p), bool)
        if kind == "month":
            n, sy, sa = (np.where(known, self.sm[k, s0, m - 1], 0) for k in range(3))
            return self._pick(n, sy, sa, pm_n, pm_y, pm_a)
        if kind == "smooth":
            n, sy, sa = (np.where(known, self.win[k, s0, md], 0) for k in range(3))
            return self._pick(n, sy, sa, self.pwin[0, md], self.pwin[1, md], self.pwin[2, md])
        raise ValueError(kind)


def features(d, idx, lead_onehot=False):
    fc = np.column_stack([np.log1p(d[f"fcst_{m}_mm"][idx]) for m in MODELS])
    rowmean = np.nanmean(fc, axis=1)
    fc = np.where(np.isnan(fc), rowmean[:, None], fc)
    mo = d["tmonth"][idx] / 12 * 2 * np.pi
    obs = np.column_stack([d["obs_rain_24h"][idx], d["obs_rain_72h"][idx], d["obs_rain_168h"][idx]])
    miss = np.isnan(obs).any(axis=1).astype(float)
    cols = [fc, np.sin(mo), np.cos(mo), np.log1p(np.nan_to_num(obs, nan=0.0)), miss]
    if lead_onehot:
        cols.append(np.column_stack([(d["lead_d"][idx] == l).astype(float) for l in LEADS]))
    return np.column_stack(cols)


def fit_cal(d, y, rows_tr, rows_te, lead_onehot):
    """cal-v1 / cal-v1-pooled: logistic cho P(≥ 1 mm) + OLS trên log1p(mưa), feature chuẩn hóa. Trả (xác suất, lượng
    trung vị, lượng trung bình có smearing, ngưỡng F1 trên train, hệ số smearing, (scaler, logistic, ols)) cho rows_te.
    Dùng chung cho báo cáo baseline và scripts/train_model.py (mô hình lưu ra models/)."""
    sc = StandardScaler().fit(features(d, rows_tr, lead_onehot))
    Xtr = sc.transform(features(d, rows_tr, lead_onehot))
    lr = LogisticRegression(max_iter=5000).fit(Xtr, y[rows_tr])
    ols = LinearRegression().fit(Xtr, np.log1p(d["rain_mm"][rows_tr]))
    smear = float(np.mean(np.exp(np.log1p(d["rain_mm"][rows_tr]) - ols.predict(Xtr))))
    X = sc.transform(features(d, rows_te, lead_onehot))
    pl = ols.predict(X)
    return (lr.predict_proba(X)[:, 1], np.maximum(np.expm1(pl), 0), np.maximum(np.exp(pl) * smear - 1, 0),
            best_f1_threshold(lr.predict_proba(Xtr)[:, 1], y[rows_tr]), smear, (sc, lr, ols))


FEATURE_NAMES = ([f"log1p_fcst_{m}" for m in MODELS] + ["sin_month", "cos_month", "log1p_obs_rain_24h",
                 "log1p_obs_rain_72h", "log1p_obs_rain_168h", "obs_missing"])  # + lead_d_1..5 khi gộp hạn


def best_f1_threshold(p, y):
    best, thr = -1, 0.5
    for t in np.arange(0.05, 0.96, 0.01):
        pred = p >= t
        tp = np.sum(pred & (y == 1)); fp = np.sum(pred & (y == 0)); fn = np.sum(~pred & (y == 1))
        f1 = 2 * tp / (2 * tp + fp + fn) if (2 * tp + fp + fn) else 0
        if f1 > best:
            best, thr = f1, t
    return thr


def prf(pred, y):
    tp = int(np.sum(pred & (y == 1))); fp = int(np.sum(pred & (y == 0))); fn = int(np.sum(~pred & (y == 1)))
    prec = tp / (tp + fp) if tp + fp else float("nan")
    rec = tp / (tp + fn) if tp + fn else float("nan")
    f1 = 2 * tp / (2 * tp + fp + fn) if (2 * tp + fp + fn) else float("nan")
    return prec, rec, f1


def metrics(p, amt_med, amt_mean, y, yamt, p_ref, thr):
    """thr: ngưỡng xác suất (số hoặc mảng theo từng mẫu)."""
    n = len(y)
    if n == 0:
        return None
    brier, brier_r = np.mean((p - y) ** 2), np.mean((p_ref - y) ** 2)
    prec, rec, f1 = prf(p >= thr, y)
    return {"n": n, "bss": 1 - brier / brier_r if brier_r > 0 else float("nan"), "brier": brier,
            "auc": float(roc_auc_score(y, p)) if 0 < y.sum() < n else float("nan"),
            "mae": float(np.mean(np.abs(amt_med - yamt))), "rmse": float(np.sqrt(np.mean((amt_mean - yamt) ** 2))),
            "prec": prec, "rec": rec, "f1": f1}


def fmt(v, k):
    if v is None:
        return "–"
    x = v[k]
    return "–" if x != x else (f"{x:.3f}" if k in ("bss", "brier", "auc", "prec", "rec", "f1") else f"{x:.2f}")


def reliability(ev, y, probs: dict, outdir: Path) -> str:
    """Reliability diagram (10 khoảng đều) + histogram; trả đường dẫn tương đối tính từ docs/."""
    outdir.mkdir(parents=True, exist_ok=True)
    edges = np.linspace(0, 1, 11)
    fig, (ax, ah) = plt.subplots(2, 1, figsize=(6, 7.5), gridspec_kw={"height_ratios": [3, 1]}, sharex=True)
    ax.plot([0, 1], [0, 1], color="grey", lw=1, ls="--")
    for (name, p), mk in zip(probs.items(), "osD"):
        pe, ye = p[ev], y[ev]
        b = np.clip(np.digitize(pe, edges[1:-1]), 0, 9)
        n = np.bincount(b, minlength=10)
        mp = np.bincount(b, weights=pe, minlength=10) / np.maximum(n, 1)
        fo = np.bincount(b, weights=ye, minlength=10) / np.maximum(n, 1)
        ok = n > 0
        ax.plot(mp[ok], fo[ok], marker=mk, ms=5, lw=1.2, label=name)
        ah.step(edges[:-1] + 0.05, n, where="mid", lw=1.2)
    ax.set_ylabel("Tần suất mưa ≥ 1 mm quan trắc")
    ax.set_title("Reliability, hạn 1–5, tập đánh giá")
    ax.legend(fontsize=8, loc="upper left")
    ax.grid(alpha=0.3)
    ah.set_yscale("log")
    ah.set_xlabel("Xác suất dự báo (trung bình mỗi khoảng)")
    ah.set_ylabel("n")
    ah.grid(alpha=0.3)
    fig.tight_layout()
    path = outdir / "reliability_lead1-5.png"
    fig.savefig(path, dpi=130)
    plt.close(fig)
    return "figures/" + path.name


def main() -> None:
    global MODELS
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-dir", default=str(ROOT / "data"))
    ap.add_argument("--train-end", default="2025-09-30")
    ap.add_argument("--test-start", default="2025-10-01")
    ap.add_argument("--clim-short-start", default="2024-01-25")
    ap.add_argument("--clim-long-start", default="2016-12-01")
    ap.add_argument("--bss-ref", help="climatology làm tham chiếu cho BSS (mặc định clim-smooth (long) nếu có, "
                                      "ngược lại clim-smooth (short))")
    ap.add_argument("--out", default=str(ROOT / "docs/baseline_results.md"))
    ap.add_argument("--fig-dir", default=str(ROOT / "docs/figures"),
                    help="thư mục hình (trên server: data/reports/figures, vì /app/docs trong image chỉ đọc)")
    ap.add_argument("--models", nargs="*", default=MODELS,
                    help="mô hình dùng làm feature/baseline và bắt buộc có trong tập đánh giá (mặc định cả 5; "
                         "AIFS chỉ có từ 2025-02, nên chạy thử giai đoạn 2024 phải bỏ AIFS)")
    args = ap.parse_args()
    MODELS = args.models
    day_i = lambda s: (date.fromisoformat(s) - EPOCH).days  # noqa: E731
    tr_end, te_start = day_i(args.train_end), day_i(args.test_start)
    data = Path(args.data_dir)

    d = load(data)
    n_all = len(d["tday"])
    has_label = ~np.isnan(d["rain_mm"])
    fc_mat = np.column_stack([d[f"fcst_{m}_mm"] for m in MODELS])
    has_fc = ~np.all(np.isnan(fc_mat), axis=1)
    all_fc = ~np.any(np.isnan(fc_mat), axis=1)
    train = has_label & has_fc & (d["tday"] <= tr_end)
    test_all = has_label & has_fc & (d["tday"] >= te_start)
    ev = test_all & all_fc & ~np.isnan(d["prev_rain_mm"])
    dropped = {"thiếu một trong các mô hình": int((test_all & ~all_fc).sum()),
               "thiếu mưa hôm trước": int((test_all & all_fc & np.isnan(d["prev_rain_mm"])).sum())}
    print(f"hàng: {n_all:,}; train {train.sum():,}; test {test_all.sum():,}; tập đánh giá {ev.sum():,}", flush=True)
    if ev.sum() == 0 or train.sum() == 0:
        print("thiếu mẫu train hoặc test: kiểm tra --train-end/--test-start, --models và dữ liệu gold.training_set")
        sys.exit(1)
    y = (d["rain_mm"] >= 1).astype(float)

    # ---- climatology (chỉ ngày ≤ train_end) -------------------------------------------------------------
    clim_info: list[str] = []
    climP: dict[str, np.ndarray] = {}
    climA: dict[str, np.ndarray] = {}
    for tag, start in (("short", args.clim_short_start), ("long", args.clim_long_start)):
        st, td, rr = load_clim_source(data, day_i(start), tr_end)
        span = tr_end - day_i(start) + 1
        coverage = len(np.unique(td)) / span if len(td) else 0.0  # tỷ lệ ngày lịch có ít nhất một trạm hợp lệ
        if len(td) == 0 or coverage < CLIM_MIN_COVERAGE:
            clim_info.append(f"  - **({tag})**: bỏ qua — chỉ {100 * coverage:.0f}% số ngày lịch từ {start} đến {args.train_end} có "
                             f"dữ liệu hợp lệ (cần ≥ {100 * CLIM_MIN_COVERAGE:.0f}%; NEA trước 2024 chưa tải xong).")
            continue
        c = Clim(st, td, rr)
        clim_info.append(f"  - **({tag})** từ {day_str(td.min())} đến {args.train_end}: {c.n_days:,} (trạm, ngày) hợp lệ, "
                         f"{c.n_stations} trạm, phủ {100 * coverage:.0f}% số ngày lịch.")
        for kind in ("month", "smooth", "pooled"):
            p, a, fb = c.predict(kind, d["station_id"], d["tday"].astype(int))
            climP[f"clim-{kind} ({tag})"], climA[f"clim-{kind} ({tag})"] = p, a
            if kind != "pooled":
                clim_info.append(f"    - clim-{kind} ({tag}): {100 * fb[ev].mean():.1f}% mẫu đánh giá phải dùng phương án "
                                 f"dự phòng (< {CLIM_MIN_N} ngày)")
    if not climP:
        print("không dựng được climatology")
        sys.exit(1)
    ref_name = args.bss_ref or ("clim-smooth (long)" if "clim-smooth (long)" in climP else "clim-smooth (short)")
    p_ref = climP[ref_name]

    # ---- các phương pháp ------------------------------------------------------------------------------
    methods: dict[str, tuple[np.ndarray, np.ndarray, np.ndarray, float | np.ndarray]] = {}
    for m in MODELS:
        methods[f"raw:{m}"] = ((d[f"fcst_{m}_mm"] >= 1).astype(float), d[f"fcst_{m}_mm"], d[f"fcst_{m}_mm"], 0.5)
    mean_fc = np.nanmean(fc_mat, axis=1)
    methods["mmean"] = ((mean_fc >= 1).astype(float), mean_fc, mean_fc, 0.5)
    frac = np.nanmean((fc_mat >= 1).astype(float), axis=1)  # tỷ lệ mô hình dự báo ≥ 1 mm
    methods["frac-models"] = (frac, mean_fc, mean_fc, 0.5)
    for k in climP:
        methods[k] = (climP[k], climA[k], climA[k], 0.5)
    methods["persist"] = ((d["prev_rain_mm"] >= 1).astype(float), d["prev_rain_mm"], d["prev_rain_mm"], 0.5)

    def fit(rows_tr, rows_te, lead_onehot):
        return fit_cal(d, y, rows_tr, rows_te, lead_onehot)[:5]

    def fit_min(rows_tr, rows_te):
        x = np.log1p(mean_fc).reshape(-1, 1)
        lr = LogisticRegression(max_iter=5000).fit(x[rows_tr], y[rows_tr])
        ols = LinearRegression().fit(x[rows_tr], np.log1p(d["rain_mm"][rows_tr]))
        smear = float(np.mean(np.exp(np.log1p(d["rain_mm"][rows_tr]) - ols.predict(x[rows_tr]))))
        pl = ols.predict(x[rows_te])
        return lr.predict_proba(x[rows_te])[:, 1], np.maximum(np.expm1(pl), 0), np.maximum(np.exp(pl) * smear - 1, 0)

    p0 = np.full(n_all, np.nan); a0n = np.full(n_all, np.nan); a0s = np.full(n_all, np.nan)
    for lead in LEADS:
        tri = np.where(train & (d["lead_d"] == lead))[0]
        tei = np.where((d["lead_d"] == lead) & (test_all | train))[0]
        if len(tri) >= 200:
            p0[tei], a0n[tei], a0s[tei] = fit_min(tri, tei)
    methods["mos-min (logistic chỉ trên trung bình mô hình)"] = (p0, a0n, a0s, 0.5)

    p1 = np.full(n_all, np.nan); a1s = np.full(n_all, np.nan); a1n = np.full(n_all, np.nan); thr1 = np.full(n_all, 0.5)
    info1 = []
    for lead in LEADS:  # cal-v1: riêng từng hạn
        tri = np.where(train & (d["lead_d"] == lead))[0]
        tei = np.where((d["lead_d"] == lead) & (test_all | train))[0]
        if len(tri) < 200:
            continue
        pp, an, asm, thr, smear = fit(tri, tei, False)
        p1[tei], a1n[tei], a1s[tei], thr1[tei] = pp, an, asm, thr
        info1.append((lead, len(tri), smear, thr))
    tri, tei = np.where(train)[0], np.where(test_all | train)[0]  # cal-v1-pooled: một mô hình, lead_d là feature
    pp, an, asm, thr_pool, smear_pool = fit(tri, tei, True)
    p2 = np.full(n_all, np.nan); a2s = np.full(n_all, np.nan); a2n = np.full(n_all, np.nan)
    p2[tei], a2n[tei], a2s[tei] = pp, an, asm
    cal1 = "cal-v1 (từng hạn; logistic + OLS log1p)"
    cal2 = "cal-v1-pooled (gộp hạn)"
    methods[cal1] = (p1, a1n, a1s, 0.5)
    methods["cal-v1 (từng hạn; ngưỡng F1 tối ưu trên train)"] = (p1, a1n, a1s, thr1)
    methods[cal2] = (p2, a2n, a2s, 0.5)
    methods["cal-v1-pooled (gộp hạn; ngưỡng F1 tối ưu trên train)"] = (p2, a2n, a2s, thr_pool)

    def run(mask, ref=p_ref):
        out = {}
        for name, (p, am, ame, thr) in methods.items():
            t = thr[mask] if isinstance(thr, np.ndarray) else thr
            out[name] = metrics(p[mask], am[mask], ame[mask], y[mask], d["rain_mm"][mask], ref[mask], t)
        return out

    groups_lead = {f"d={l}": ev & (d["lead_d"] == l) for l in LEADS} | {"1–5": ev}
    groups_season = {s: ev & np.isin(d["tmonth"], m) for s, m in SEASONS.items()} | {"cả năm": ev}
    res_lead = {k: run(m) for k, m in groups_lead.items()}
    res_season = {k: run(m) for k, m in groups_season.items()}

    L: list[str] = []
    w = L.append
    t_lo, t_hi = int(d["tday"][ev].min()), int(d["tday"][ev].max())
    w("# Kết quả baseline hạn 1–5 ngày\n")
    w(f"Sinh bởi `scripts/baseline.py` ({date.today()}). Dữ liệu: `gold.training_set` (hạn 1–5; hạn 6–7 xem "
      "`docs/data_flows.md` mục 9.1) và `gold.obs_rain_daily` (climatology).\n")
    notes = ROOT / "docs/baseline_notes.md"
    if notes.exists():
        w(notes.read_text(encoding="utf-8").strip() + "\n")
    w("## Thiết lập\n")
    w(f"- **Chia theo thời gian (theo ngày mục tiêu), không xáo trộn:** train ≤ {args.train_end}; test ≥ {args.test_start}. "
      f"Ngày mục tiêu đã dùng trong train: {day_str(d['tday'][train].min())} → {day_str(d['tday'][train].max())}; "
      f"trong tập đánh giá: {day_str(t_lo)} → {day_str(t_hi)}.")
    w(f"- **Số mẫu:** train {int(train.sum()):,} (trạm × ngày phát hành × hạn), test {int(test_all.sum()):,}; "
      f"**tập đánh giá** (đủ {len(MODELS)} mô hình và mưa hôm trước) **{int(ev.sum()):,}**, {len(set(d['station_id'][ev]))} trạm, "
      f"tần suất ngày mưa ≥ 1 mm = {float(np.mean(y[ev])):.3f}. Mẫu test bị loại: "
      + "; ".join(f"{k}: {v:,}" for k, v in dropped.items()) + ".")
    w(f"- **Climatology** (chỉ ngày có nhãn hợp lệ ≤ {args.train_end}; cửa sổ ±{CLIM_HALF_WINDOW} ngày cho clim-smooth; "
      f"≥ {CLIM_MIN_N} ngày mới dùng thống kê của trạm):")
    L.extend(clim_info)
    w(f"- **BSS** tính so với **{ref_name}** trên cùng tập mẫu (bảng \"BSS theo climatology tham chiếu\" cho các tham chiếu khác).")
    w("- **cal-v1 từng hạn** (hạn: số mẫu train / hệ số smearing / ngưỡng F1 trên train): "
      + "; ".join(f"d={l}: {n:,} / {sm:.3f} / {th:.2f}" for l, n, sm, th in info1) + ".")
    w(f"- **cal-v1-pooled**: {int(train.sum()):,} mẫu train / smearing {smear_pool:.3f} / ngưỡng F1 {thr_pool:.2f}.")
    w("- **Quy ước metric:** MAE dùng dự báo trung vị (mô hình log1p không smearing), RMSE dùng dự báo trung bình (có "
      "smearing của Duan); raw, mmean, climatology và persist dùng cùng một lượng mưa cho cả hai nên MAE của climatology "
      "(trung bình, không phải trung vị) không phải mốc tối ưu cho MAE.")
    w("- **Xác suất thô** (`frac-models`) = tỷ lệ mô hình dự báo ≥ 1 mm (các giá trị 0, 0,2, …, 1). `mos-min` = logistic chỉ "
      "dùng log(1 + trung bình các mô hình), riêng từng hạn.")
    w("- Xác suất của mô hình tất định (raw, mmean, persist) là 0/1 nên Brier = tỷ lệ phân loại sai và BSS thường âm. "
      "Precision/recall/F1 cho biến cố mưa ≥ 1 mm, ngưỡng xác suất 0.5 (trừ các dòng ghi ngưỡng F1 tối ưu).")
    w("- Các hạn của cùng một ngày mục tiêu không độc lập nên khoảng tin cậy chưa tính; số mẫu từng ô ghi ở dòng *n*.")
    w("- Lưu ý chia tập: hàng train có ngày mục tiêu ≤ ngày cắt nhưng ngày phát hành trong tuần cuối của train có thể sau "
      "ngày phát hành của hàng test sớm nhất; không rò rỉ nhãn test, chỉ là mô hình đã thấy nhãn tới ngày cắt.\n")

    def table(title, res, cols, keys):
        w(f"### {title}\n")
        first = next(iter(methods))
        for mk, lab in keys:
            w(f"**{lab}**\n")
            w("| Phương pháp | " + " | ".join(cols) + " |\n|---|" + "---|" * len(cols))
            for name in methods:
                w(f"| {name} | " + " | ".join(fmt(res[c][name], mk) for c in cols) + " |")
            w("| *n* | " + " | ".join(f"{res[c][first]['n']:,}" if res[c][first] else "0" for c in cols) + " |\n")

    keys = [("bss", f"Brier Skill Score (so với {ref_name}; cao hơn là tốt)"), ("auc", "ROC AUC (0,5 = ngẫu nhiên)"),
            ("mae", "MAE (mm/ngày; dự báo trung vị)"), ("rmse", "RMSE (mm/ngày; dự báo trung bình, smearing)"), ("f1", "F1 cho mưa ≥ 1 mm"), ("prec", "Precision"), ("rec", "Recall")]
    w("## Theo hạn\n")
    table("Mọi mùa", res_lead, list(groups_lead), keys)
    w("## Theo mùa gió\n")
    table("Mọi hạn 1–5", res_season, list(groups_season), keys)

    w("## BSS theo climatology tham chiếu (hạn 1–5, mọi mùa)\n")
    show = ["mmean", "frac-models", "raw:" + MODELS[0], cal1, cal2]
    w("| Phương pháp | " + " | ".join(climP) + " |\n|---|" + "---|" * len(climP))
    for name in show:
        pm_, am_, ame_, _ = methods[name]
        w(f"| {name} | " + " | ".join(fmt(metrics(pm_[ev], am_[ev], ame_[ev], y[ev], d["rain_mm"][ev], cp[ev], 0.5), "bss")
                                       for cp in climP.values()) + " |")
    w("")

    fig_rel = reliability(ev, y, {cal2: p2, "frac-models": frac, ref_name: p_ref}, Path(args.fig_dir))
    w("## Biểu đồ reliability (hạn 1–5, mọi mùa, tập đánh giá)\n")
    w(f"![reliability]({fig_rel})\n")
    w("Hình dưới là số mẫu mỗi khoảng xác suất (thang log). Đường chéo = hiệu chỉnh hoàn hảo.\n")

    w("## Hạn × mùa (số mẫu từng ô)\n")
    w("**n (tập đánh giá)**\n")
    w("| Hạn | " + " | ".join(SEASONS) + " |\n|---|" + "---|" * len(SEASONS))
    cells = {}
    for l in LEADS:
        row = []
        for s, mo in SEASONS.items():
            mask = ev & (d["lead_d"] == l) & np.isin(d["tmonth"], mo)
            cells[(l, s)] = run(mask)
            row.append(f"{int(mask.sum()):,}")
        w(f"| d={l} | " + " | ".join(row) + " |")
    w("")
    for name in ["frac-models", cal1, cal2]:
        for k, lab in [("bss", "BSS"), ("auc", "ROC AUC"), ("mae", "MAE (mm; trung vị)")]:
            w(f"**{name} — {lab}**\n")
            w("| Hạn | " + " | ".join(SEASONS) + " |\n|---|" + "---|" * len(SEASONS))
            for l in LEADS:
                w(f"| d={l} | " + " | ".join(
                    (fmt(cells[(l, s)][name], k) + f" (n={cells[(l, s)][name]['n']:,})") if cells[(l, s)][name] else "–"
                    for s in SEASONS) + " |")
            w("")
    Path(args.out).write_text("\n".join(L) + "\n", encoding="utf-8")
    print(f"đã ghi {args.out}")


if __name__ == "__main__":
    main()
