"""Baseline và mô hình hiệu chỉnh đầu tiên cho hạn 1–5 ngày → docs/baseline_results.md.

Dữ liệu: gold.training_set (hạn 1–5). Chia theo thời gian theo NGÀY MỤC TIÊU, không xáo trộn:
train: target_day ≤ --train-end; test: target_day ≥ --test-start. Mọi thống kê/huấn luyện chỉ dùng train.

Phương pháp (mỗi phương pháp cho xác suất P(mưa ≥ 1 mm) và lượng mưa mm):
  raw:<mô hình>   dự báo thô của từng mô hình; xác suất = 1 nếu dự báo ≥ 1 mm, ngược lại 0
  mmean           trung bình 5 mô hình; xác suất = 1 nếu trung bình ≥ 1 mm
  clim            climatology theo (trạm, tháng của ngày mục tiêu), chỉ tính trên train (≥ 20 ngày, nếu không
                  thì theo tháng toàn đảo, rồi trung bình mọi tháng); xác suất = tần suất ngày mưa ≥ 1 mm, lượng = mưa trung bình
  persist         mưa của ngày hôm trước ngày phát hành (đã có trước 08:00 SGT); xác suất = 1 nếu ≥ 1 mm
  cal-v1          hiệu chỉnh đầu tiên, huấn luyện riêng cho từng hạn: hồi quy logistic cho P(≥ 1 mm) và hồi quy
                  tuyến tính trên log(1 + mưa) cho lượng mưa (có và không có hiệu chỉnh smearing của Duan);
                  feature: log(1 + dự báo) của 5 mô hình (thiếu → trung bình các mô hình còn lại), sin/cos của
                  tháng, log(1 + mưa quan trắc 24h/72h/168h) trước giờ phát hành (+ cờ thiếu)
Metric: Brier Skill Score so với clim (cùng tập mẫu), MAE, RMSE, precision/recall/F1 cho ngưỡng 1 mm
(ngưỡng xác suất 0.5; riêng cal-v1 còn có ngưỡng tối ưu F1 chọn trên train), theo hạn, theo mùa gió và hạn × mùa,
kèm số mẫu từng ô. Mùa (theo tháng của ngày mục tiêu): Đông Bắc 12–3, giữa mùa 1 (4–5), Tây Nam 6–9, giữa mùa 2 (10–11).
Tập đánh giá: mẫu test có đủ cả 5 mô hình và mưa hôm trước (để mọi phương pháp so trên cùng tập).

  .venv/Scripts/python scripts/baseline.py [--train-end 2025-09-30] [--test-start 2025-10-01] [--out docs/baseline_results.md]
"""
import argparse
import sys
from datetime import date
from pathlib import Path

import duckdb
import numpy as np
from sklearn.linear_model import LinearRegression, LogisticRegression
from sklearn.preprocessing import StandardScaler

ROOT = Path(__file__).resolve().parents[1]
MODELS = ["ecmwf_ifs025", "gfs_seamless", "gem_global", "jma_seamless", "ecmwf_aifs025_single"]
LEADS = [1, 2, 3, 4, 5]
SEASONS = {"Đông Bắc (12–3)": (12, 1, 2, 3), "Giữa mùa 1 (4–5)": (4, 5), "Tây Nam (6–9)": (6, 7, 8, 9),
           "Giữa mùa 2 (10–11)": (10, 11)}
CLIM_MIN_N = 20
EPOCH = date(1970, 1, 1)


def load(data: Path) -> dict[str, np.ndarray]:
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
        WHERE t.lead_d BETWEEN 1 AND 5
    """)
    names = [d[0] for d in cur.description]
    raw = cur.fetchnumpy()
    out = {}
    for n in names:
        a = raw[n]
        out[n] = np.asarray(a, dtype=object) if n == "station_id" else np.ma.filled(a.astype(float), np.nan)
    return out


def build_clim(d, train):
    """Climatology (trạm × tháng ngày mục tiêu) từ train, mỗi (trạm, ngày mục tiêu) đếm một lần."""
    idx = np.where(train)[0]
    _, first = np.unique(np.char.add(d["station_id"][idx].astype(str), "|" + d["tday"][idx].astype(int).astype(str)),
                         return_index=True)
    idx = idx[first]
    y, amt = (d["rain_mm"][idx] >= 1).astype(float), d["rain_mm"][idx]
    sm = {}
    for s, m, yy, aa in zip(d["station_id"][idx], d["tmonth"][idx].astype(int), y, amt):
        v = sm.setdefault((s, m), [0, 0.0, 0.0])
        v[0] += 1; v[1] += yy; v[2] += aa
    mm = {}
    for (s, m), (n, sy, sa) in sm.items():
        v = mm.setdefault(m, [0, 0.0, 0.0])
        v[0] += n; v[1] += sy; v[2] += sa
    tot = [len(idx), float(y.sum()), float(amt.sum())]
    p = np.zeros(len(d["tday"])); a = np.zeros(len(d["tday"])); fb = 0
    for i, (s, m) in enumerate(zip(d["station_id"], d["tmonth"].astype(int))):
        n, sy, sa = sm.get((s, m), (0, 0, 0))
        if n < CLIM_MIN_N:
            n, sy, sa = mm.get(m, tot) if mm.get(m, (0,))[0] >= CLIM_MIN_N else tot; fb += 1
        p[i], a[i] = (sy / n, sa / n) if n else (np.nan, np.nan)
    return p, a, len(idx), fb


def features(d, idx):
    fc = np.column_stack([np.log1p(d[f"fcst_{m}_mm"][idx]) for m in MODELS])
    rowmean = np.nanmean(np.where(np.isnan(fc), np.nan, fc), axis=1)
    fc = np.where(np.isnan(fc), rowmean[:, None], fc)
    mo = d["tmonth"][idx] / 12 * 2 * np.pi
    obs = np.column_stack([d["obs_rain_24h"][idx], d["obs_rain_72h"][idx], d["obs_rain_168h"][idx]])
    miss = np.isnan(obs).any(axis=1).astype(float)
    return np.column_stack([fc, np.sin(mo), np.cos(mo), np.log1p(np.nan_to_num(obs, nan=0.0)), miss])


def best_f1_threshold(p, y):
    best, thr = -1, 0.5
    for t in np.arange(0.05, 0.96, 0.01):
        pred = p >= t
        tp = np.sum(pred & (y == 1)); fp = np.sum(pred & (y == 0)); fn = np.sum(~pred & (y == 1))
        f1 = 2 * tp / (2 * tp + fp + fn) if (2 * tp + fp + fn) else 0
        if f1 > best:
            best, thr = f1, t
    return thr


def metrics(p, amt, y, yamt, p_clim, thr):
    n = len(y)
    if n == 0:
        return None
    brier, brier_c = np.mean((p - y) ** 2), np.mean((p_clim - y) ** 2)
    pred = p >= thr
    tp = int(np.sum(pred & (y == 1))); fp = int(np.sum(pred & (y == 0))); fn = int(np.sum(~pred & (y == 1)))
    prec = tp / (tp + fp) if tp + fp else float("nan")
    rec = tp / (tp + fn) if tp + fn else float("nan")
    f1 = 2 * prec * rec / (prec + rec) if tp else (0.0 if (tp + fp + fn) else float("nan"))
    return {"n": n, "bss": 1 - brier / brier_c if brier_c > 0 else float("nan"), "brier": brier,
            "mae": float(np.mean(np.abs(amt - yamt))), "rmse": float(np.sqrt(np.mean((amt - yamt) ** 2))),
            "prec": prec, "rec": rec, "f1": f1, "event_rate": float(np.mean(y))}


def fmt(v, k):
    if v is None:
        return "–"
    x = v[k]
    return "–" if x != x else (f"{x:.3f}" if k in ("bss", "brier", "prec", "rec", "f1", "event_rate") else f"{x:.2f}")


def main() -> None:
    global MODELS
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-dir", default=str(ROOT / "data"))
    ap.add_argument("--train-end", default="2025-09-30")
    ap.add_argument("--test-start", default="2025-10-01")
    ap.add_argument("--out", default=str(ROOT / "docs/baseline_results.md"))
    ap.add_argument("--models", nargs="*", default=MODELS,
                    help="mô hình dùng làm feature/baseline và bắt buộc có trong tập đánh giá (mặc định cả 5; "
                         "AIFS chỉ có từ 2025-02, nên chạy thử giai đoạn 2024 phải bỏ AIFS)")
    args = ap.parse_args()
    MODELS = args.models
    tr_end = (date.fromisoformat(args.train_end) - EPOCH).days
    te_start = (date.fromisoformat(args.test_start) - EPOCH).days

    d = load(Path(args.data_dir))
    n_all = len(d["tday"])
    has_label = ~np.isnan(d["rain_mm"])
    has_fc = ~np.all(np.isnan(np.column_stack([d[f"fcst_{m}_mm"] for m in MODELS])), axis=1)
    train = has_label & has_fc & (d["tday"] <= tr_end)
    test_all = has_label & has_fc & (d["tday"] >= te_start)
    all_fc = np.all(np.column_stack([~np.isnan(d[f"fcst_{m}_mm"]) for m in MODELS]), axis=1)
    ev0 = test_all & all_fc & ~np.isnan(d["prev_rain_mm"])
    y = (d["rain_mm"] >= 1).astype(float)
    clim_p, clim_a, n_clim, n_fb = build_clim(d, train)
    ev = ev0 & np.isfinite(clim_p)  # tháng của ngày mục tiêu phải có trong train để có climatology
    dropped = {"thiếu một trong các mô hình": int((test_all & ~all_fc).sum()),
               "thiếu mưa hôm trước": int((test_all & all_fc & np.isnan(d["prev_rain_mm"])).sum()),
               "tháng không có trong train (không có climatology)": int((ev0 & ~np.isfinite(clim_p)).sum())}
    print(f"hàng: {n_all:,}; train {train.sum():,}; test {test_all.sum():,}; tập đánh giá {ev.sum():,}", flush=True)
    if ev.sum() == 0 or train.sum() == 0:
        print("thiếu mẫu train hoặc test: kiểm tra --train-end/--test-start, --models và dữ liệu gold.training_set")
        sys.exit(1)

    methods: dict[str, tuple[np.ndarray, np.ndarray, float]] = {}
    fcst = {m: d[f"fcst_{m}_mm"] for m in MODELS}
    for m in MODELS:
        methods[f"raw:{m}"] = ((fcst[m] >= 1).astype(float), fcst[m], 0.5)
    mean_fc = np.nanmean(np.column_stack([fcst[m] for m in MODELS]), axis=1)
    methods["mmean"] = ((mean_fc >= 1).astype(float), mean_fc, 0.5)
    methods["clim"] = (clim_p, clim_a, 0.5)
    methods["persist"] = ((d["prev_rain_mm"] >= 1).astype(float), d["prev_rain_mm"], 0.5)

    p_lr = np.full(n_all, np.nan); a_sm = np.full(n_all, np.nan); a_ns = np.full(n_all, np.nan)
    thr_f1 = {}
    fit_info = []
    for lead in LEADS:
        tri = np.where(train & (d["lead_d"] == lead))[0]
        tei = np.where((d["lead_d"] == lead) & (test_all | train))[0]
        if len(tri) < 200:
            continue
        sc = StandardScaler().fit(features(d, tri))
        Xtr = sc.transform(features(d, tri))
        lr = LogisticRegression(max_iter=3000).fit(Xtr, y[tri])
        ols = LinearRegression().fit(Xtr, np.log1p(d["rain_mm"][tri]))
        smear = float(np.mean(np.exp(np.log1p(d["rain_mm"][tri]) - ols.predict(Xtr))))
        X = sc.transform(features(d, tei))
        p_lr[tei] = lr.predict_proba(X)[:, 1]
        pred_log = ols.predict(X)
        a_ns[tei] = np.maximum(np.expm1(pred_log), 0)
        a_sm[tei] = np.maximum(np.exp(pred_log) * smear - 1, 0)
        thr_f1[lead] = best_f1_threshold(lr.predict_proba(Xtr)[:, 1], y[tri])
        fit_info.append((lead, len(tri), smear, thr_f1[lead]))
    thr_arr = np.array([thr_f1.get(int(l), 0.5) for l in d["lead_d"]])
    methods["cal-v1 (logistic + OLS log1p, smearing)"] = (p_lr, a_sm, 0.5)
    methods["cal-v1 (không smearing)"] = (p_lr, a_ns, 0.5)
    methods["cal-v1 (ngưỡng F1 tối ưu trên train)"] = (p_lr, a_sm, thr_arr)

    def run(mask):
        out = {}
        for name, (p, a, thr) in methods.items():
            t = thr[mask] if isinstance(thr, np.ndarray) else thr
            if isinstance(t, np.ndarray):  # ngưỡng theo hạn → tính F1 theo từng phần tử
                pr = p[mask] >= t
                yy = y[mask]
                tp = int(np.sum(pr & (yy == 1))); fp = int(np.sum(pr & (yy == 0))); fn = int(np.sum(~pr & (yy == 1)))
                m = metrics(p[mask], a[mask], yy, d["rain_mm"][mask], clim_p[mask], 0.5)
                if m is None:
                    out[name] = None
                    continue
                m["prec"] = tp / (tp + fp) if tp + fp else float("nan")
                m["rec"] = tp / (tp + fn) if tp + fn else float("nan")
                m["f1"] = 2 * tp / (2 * tp + fp + fn) if (2 * tp + fp + fn) else float("nan")
                out[name] = m
            else:
                out[name] = metrics(p[mask], a[mask], y[mask], d["rain_mm"][mask], clim_p[mask], t)
        return out

    groups_lead = {f"d={l}": ev & (d["lead_d"] == l) for l in LEADS} | {"1–5": ev}
    groups_season = {s: ev & np.isin(d["tmonth"], m) for s, m in SEASONS.items()} | {"cả năm": ev}
    res_lead = {k: run(m) for k, m in groups_lead.items()}
    res_season = {k: run(m) for k, m in groups_season.items()}

    L: list[str] = []
    w = L.append
    t_lo, t_hi = int(d["tday"][ev].min()), int(d["tday"][ev].max())
    from datetime import timedelta
    day = lambda x: (EPOCH + timedelta(days=int(x))).isoformat()  # noqa: E731
    w("# Kết quả baseline hạn 1–5 ngày\n")
    w(f"Sinh bởi `scripts/baseline.py` ({date.today()}). Dữ liệu: `gold.training_set` (hạn 1–5; hạn 6–7 xem `docs/data_flows.md` mục 9.1).\n")
    w("## Thiết lập\n")
    w(f"- **Chia theo thời gian (theo ngày mục tiêu), không xáo trộn:** train ≤ {args.train_end}; test ≥ {args.test_start}. "
      f"Ngày mục tiêu đã dùng trong train: {day(d['tday'][train].min())} → {day(d['tday'][train].max())}; "
      f"trong test: {day(t_lo)} → {day(t_hi)}.")
    w(f"- **Số mẫu:** train {int(train.sum()):,} (trạm × ngày phát hành × hạn), test {int(test_all.sum()):,}; "
      f"**tập đánh giá** (có đủ 5 mô hình và mưa hôm trước) **{int(ev.sum()):,}**, {len(set(d['station_id'][ev]))} trạm, "
      f"tần suất ngày mưa ≥ 1 mm = {float(np.mean(y[ev])):.3f}.")
    w("- **Mẫu test bị loại khỏi tập đánh giá:** " + "; ".join(f"{k}: {v:,}" for k, v in dropped.items()) + ".")
    w(f"- **Climatology:** tính trên {n_clim:,} (trạm, ngày) duy nhất của train; {n_fb:,} hàng ({100 * n_fb / n_all:.1f}%) "
      f"dùng climatology theo tháng toàn đảo vì (trạm, tháng) có < {CLIM_MIN_N} ngày (nếu cả tháng toàn đảo cũng < {CLIM_MIN_N} ngày thì dùng trung bình mọi tháng của train).")
    w("- **Hiệu chỉnh cal-v1** huấn luyện riêng từng hạn (số mẫu train / hệ số smearing / ngưỡng F1 trên train): "
      + "; ".join(f"d={l}: {n:,} / {sm:.3f} / {th:.2f}" for l, n, sm, th in fit_info) + ".")
    w("- Xác suất của mô hình tất định (raw, mmean, persist) là 0/1 nên Brier = tỷ lệ phân loại sai và BSS thường âm; "
      "BSS tính so với climatology trên cùng tập mẫu. Precision/recall/F1 cho biến cố mưa ≥ 1 mm, ngưỡng xác suất 0.5 "
      "(trừ dòng ghi ngưỡng F1 tối ưu).")
    w("- Các hạn của cùng một ngày mục tiêu không độc lập nên khoảng tin cậy chưa tính; số mẫu từng ô ghi ở dòng *n*.")
    w("- Lưu ý chia tập: hàng train có ngày mục tiêu ≤ ngày cắt nhưng ngày phát hành trong tuần cuối của train có thể sau "
      "ngày phát hành của hàng test sớm nhất; không rò rỉ nhãn (nhãn test chưa dùng), chỉ là mô hình đã thấy nhãn tới ngày cắt.\n")

    def table(title, res, cols, metric_keys):
        w(f"### {title}\n")
        for mk, lab in metric_keys:
            w(f"**{lab}**\n")
            w("| Phương pháp | " + " | ".join(cols) + " |\n|---|" + "---|" * len(cols))
            for name in methods:
                w(f"| {name} | " + " | ".join(fmt(res[c][name], mk) for c in cols) + " |")
            w("| *n* | " + " | ".join(f"{res[c][next(iter(methods))]['n']:,}" if res[c][next(iter(methods))] else "0" for c in cols) + " |\n")

    mk = [("bss", "Brier Skill Score (so với climatology, cao hơn là tốt)"), ("mae", "MAE (mm/ngày)"),
          ("rmse", "RMSE (mm/ngày)"), ("f1", "F1 cho mưa ≥ 1 mm"), ("prec", "Precision"), ("rec", "Recall")]
    w("## Theo hạn\n")
    table("Mọi mùa", res_lead, list(groups_lead), mk)
    w("## Theo mùa gió\n")
    table("Mọi hạn 1–5", res_season, list(groups_season), mk)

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
    for name in ["mmean", "raw:ecmwf_ifs025", "cal-v1 (logistic + OLS log1p, smearing)"]:
        for k, lab in [("bss", "BSS"), ("mae", "MAE (mm)")]:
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
