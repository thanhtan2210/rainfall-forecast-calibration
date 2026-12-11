"""Dự báo analog bằng LSH (giai đoạn 7): tìm K lần phát hành quá khứ có dự báo giống hôm nay, xác suất = tỷ lệ mưa thật.

Vector của một (trạm, ngày phát hành I): log1p(mưa dự báo ngày) của 5 mô hình × hạn 1–5 (25 chiều, selection parity;
ô thiếu → trung bình các mô hình còn lại cùng hạn, cả hạn thiếu → trung bình cả vector), chuẩn hóa z theo cột thư viện.
  Thư viện: gold.training_set batch (có nhãn mưa cho từng hạn), mọi trạm.
  LSH: --tables bảng băm, mỗi bảng --bits phép chiếu ngẫu nhiên p-stable h(x) = ⌊(a·x + b) / w⌋ (khoảng cách Euclid, như
       BucketedRandomProjectionLSH của Spark ML). Ứng viên = hợp các xô trùng, lọc mùa (|ngày trong năm| ≤ --season-days)
       và chống rò rỉ (I_analog ≤ I − 6 ngày: mọi nhãn hạn ≤ 5 của analog đã có trước I); xếp lại bằng khoảng cách thật,
       lấy K = --k gần nhất. Thiếu ứng viên (< K) → tìm vét cạn trên thư viện đã lọc (đếm `n_fallback`).
  Dự báo hạn d: p_ge_t = tỷ lệ analog có mưa quan trắc hạn d ≥ t (t = 1, 10, 25), pred_mm = trung bình, pred_median_mm =
       trung vị. Nguồn điểm: `analog-lsh-v1` (streaming_serve_score.py, query score_analog).

  --live            ngày phát hành từ Delta gold.fcst_nwp_daily (parity, is_complete) ≥ max đã ghi − 2 ngày (lần đầu:
                    --since) → append Delta gold.fcst_analog (CDF; chỉ thêm khóa (trạm, I, hạn) chưa có). Chạy trong chu
                    kỳ cron trước Spark (ops/remote.sh cycle_cmd).
  --evaluate        thư viện ≤ --train-end, truy vấn = tập test của baseline (≥ --test-start, đủ 5 mô hình): Brier, BSS so với
                    climatology dài hạn, AUC, tỷ lệ dùng phương án vét cạn và độ trùng của LSH với kNN chính xác.

THỬ NGHIỆM, không chạy trong chu kỳ (2026-11-24): trên test 2025-10 → 2026-11, K = 300, w = 8, 20 bảng: BSS 0,093, AUC 0,70
(K = 50: BSS −0,07) so với cal-v1-pooled 0,180 / 0,759 — xem docs/design/analog_lsh.md. --live vẫn giữ để thử lại sau.

  python -m rainfall.model.analog_forecast --evaluate
  python -m rainfall.model.analog_forecast --live [--since 2026-10-01]
"""
import argparse
import io
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import duckdb
import numpy as np
import pyarrow as pa

from rainfall.common.paths import ROOT
from rainfall.model import baseline as B  # noqa: E402

SOURCE = "analog-lsh-v1"
from rainfall.common.config import LEADS

THRESH = (1, 10, 25)


def vectors(F: np.ndarray) -> np.ndarray:
    """F: (n, 5 mô hình, 5 hạn) mưa dự báo (NaN = thiếu) → (n, 25) log1p, thiếu được điền."""
    L = np.log1p(F)
    ok = ~np.isnan(L)
    with np.errstate(invalid="ignore", divide="ignore"):
        lead_mean = np.nansum(L, axis=1, keepdims=True) / ok.sum(axis=1, keepdims=True)   # trung bình mô hình mỗi hạn
        L = np.where(ok, L, lead_mean)
        ok2 = ~np.isnan(L)
        allm = (np.nansum(L, axis=(1, 2)) / ok2.sum(axis=(1, 2)))[:, None, None]
    L = np.where(np.isnan(L), allm, L)
    return L.reshape(len(L), -1)


class LSH:
    def __init__(self, X: np.ndarray, tables: int, bits: int, w: float, seed: int = 0):
        rng = np.random.default_rng(seed)
        self.A = rng.standard_normal((tables, bits, X.shape[1]))
        self.b = rng.uniform(0, w, (tables, bits))
        self.w = w
        self.index = []
        H = self._hash(X)
        for t in range(tables):
            d = {}
            for i, h in enumerate(map(bytes, H[t])):
                d.setdefault(h, []).append(i)
            self.index.append({k: np.array(v) for k, v in d.items()})

    def _hash(self, X):
        return np.floor((np.einsum("tbd,nd->tnb", self.A, X) + self.b[:, None, :]) / self.w).astype(np.int32)

    def candidates(self, Q):
        H = self._hash(Q)
        empty = np.empty(0, dtype=int)
        out = []
        for i in range(len(Q)):
            out.append(np.unique(np.concatenate([self.index[t].get(bytes(H[t][i]), empty) for t in range(len(self.index))])))
        return out


class Analog:
    """Thư viện + truy vấn."""

    def __init__(self, lib_vec, lib_issue, lib_doy, lib_rain, args):
        self.mu, self.sd = lib_vec.mean(axis=0), np.where(lib_vec.std(axis=0) > 0, lib_vec.std(axis=0), 1)
        self.X = (lib_vec - self.mu) / self.sd
        self.issue, self.doy, self.rain = lib_issue, lib_doy, lib_rain          # rain: (n, 5 hạn), NaN = không nhãn
        self.args = args
        self.lsh = LSH(self.X, args.tables, args.bits, args.w)

    def query(self, q_vec, q_issue, q_doy, exact=False):
        a = self.args
        Q = (q_vec - self.mu) / self.sd
        cands = [None] * len(Q) if exact else self.lsh.candidates(Q)
        res, n_fb = [], 0
        for i in range(len(Q)):
            ok_all = (self.issue <= q_issue[i] - 6) & (np.abs((self.doy - q_doy[i] + 183) % 366 - 183) <= a.season_days)
            c = cands[i]
            if c is not None:
                c = c[ok_all[c]]
            if c is None or len(c) < a.k:
                n_fb += c is not None
                c = np.where(ok_all)[0]
            dist = np.sum((self.X[c] - Q[i]) ** 2, axis=1)
            res.append(c[np.argsort(dist)[:a.k]])
        return res, n_fb

    def forecast(self, nn):
        out = []
        for idx in nn:
            R = self.rain[idx]                                                    # (K, 5)
            v = ~np.isnan(R)
            n = v.sum(axis=0)
            with np.errstate(invalid="ignore", divide="ignore"):
                p = {t: ((R >= t) & v).sum(axis=0) / n for t in THRESH}
                mean = np.where(v, R, 0).sum(axis=0) / n
            med = np.array([np.median(R[v[:, j], j]) if n[j] else np.nan for j in range(R.shape[1])])
            out.append((p, mean, med, n))
        return out


def load_library(data: Path, max_issue: int | None):
    """training_set → (station, issue epoch day, F (n,5,5), rain (n,5))."""
    con = duckdb.connect()
    fc = ", ".join(f"fcst_{m}_mm" for m in B.MODELS)
    rows = con.execute(f"""
        SELECT station_id, CAST(issue_date_sgt - DATE '1970-01-01' AS INTEGER) i, lead_d, {fc}, rain_mm
        FROM read_parquet('{(data / 'gold/training_set').as_posix()}/issue_month=*/*.parquet', hive_partitioning=true)
        WHERE lead_d BETWEEN 1 AND 5 {'' if max_issue is None else f"AND issue_date_sgt <= DATE '1970-01-01' + {max_issue}"}
        """).fetchnumpy()
    return pivot(np.asarray(rows["station_id"], dtype=object), rows["i"].astype(int), rows["lead_d"].astype(int),
                  np.column_stack([np.ma.filled(rows[f"fcst_{m}_mm"].astype(float), np.nan) for m in B.MODELS]),
                  np.ma.filled(rows["rain_mm"].astype(float), np.nan))


def pivot(st, iss, lead, fcm, rain):
    keys, inv = np.unique(np.array([f"{s}|{i}" for s, i in zip(st, iss)]), return_inverse=True)
    F = np.full((len(keys), len(B.MODELS), 5), np.nan)
    F[inv, :, lead - 1] = np.ma.filled(fcm, np.nan)
    R = np.full((len(keys), 5), np.nan)
    if rain is not None:
        R[inv, lead - 1] = rain
    ks = [k.split("|") for k in keys]
    return np.array([k[0] for k in ks], dtype=object), np.array([int(k[1]) for k in ks]), F, R


def doy(epoch_days):
    return B.days_to_md(np.asarray(epoch_days))[1]


def evaluate(args, data):
    day_i = lambda s: (date.fromisoformat(s) - B.EPOCH).days  # noqa: E731
    tr_end, te0 = day_i(args.train_end), day_i(args.test_start)
    st, iss, F, R = load_library(data, None)
    full = ~np.isnan(F).any(axis=(1, 2))
    lib = np.where(iss + 5 <= tr_end)[0]                         # mọi nhãn hạn ≤ 5 ≤ train_end
    te = np.where((iss >= te0) & full)[0]
    t0 = time.time()
    an = Analog(vectors(F[lib]), iss[lib], doy(iss[lib]), R[lib], args)
    nn, n_fb = an.query(vectors(F[te]), iss[te], doy(iss[te]))
    t_lsh = time.time() - t0
    nn_ex, _ = an.query(vectors(F[te][:2000]), iss[te][:2000], doy(iss[te][:2000]), exact=True)
    overlap = np.mean([len(np.intersect1d(a, b)) / args.k for a, b in zip(nn[:2000], nn_ex)])
    fc = an.forecast(nn)
    cs, ct, cr = B.load_clim_source(data, day_i("2016-12-01"), tr_end)
    clim = B.Clim(cs, ct, cr)
    print(f"thư viện {len(lib):,} (trạm, ngày phát hành), test {len(te):,}; LSH {t_lsh:.0f} s, vét cạn {n_fb} "
          f"({100 * n_fb / len(te):.1f} %), trùng với kNN chính xác {100 * overlap:.1f} %")
    lines = [f"# Analog LSH ({SOURCE})\n", f"Thư viện ≤ {args.train_end} ({len(lib):,}), test ≥ {args.test_start} "
             f"({len(te):,} lần phát hành × trạm, đủ 5 mô hình); K = {args.k}, {args.tables} bảng × {args.bits} phép chiếu, "
             f"w = {args.w}, mùa ±{args.season_days} ngày. Vét cạn {100 * n_fb / len(te):.1f} %; trùng kNN chính xác "
             f"{100 * overlap:.1f} % (2 000 truy vấn).\n", "| Hạn | n | Brier | BSS (clim dài) | AUC |", "|---|---|---|---|---|"]
    from sklearn.metrics import roc_auc_score
    allp, ally, allc = [], [], []
    for l in LEADS:
        y = R[te, l - 1]
        p = np.array([f[0][1][l - 1] for f in fc])
        ok = ~np.isnan(y) & ~np.isnan(p)
        pc = clim.predict("smooth", st[te][ok], iss[te][ok] + l)[0]
        yy = (y[ok] >= 1).astype(float)
        bs, bc = np.mean((p[ok] - yy) ** 2), np.mean((pc - yy) ** 2)
        lines.append(f"| {l} | {ok.sum():,} | {bs:.3f} | {1 - bs / bc:.3f} | {roc_auc_score(yy, p[ok]):.3f} |")
        allp.append(p[ok]); ally.append(yy); allc.append(pc)
    p, y, pc = (np.concatenate(v) for v in (allp, ally, allc))
    lines.append(f"| 1–5 | {len(y):,} | {np.mean((p - y) ** 2):.3f} | {1 - np.mean((p - y) ** 2) / np.mean((pc - y) ** 2):.3f} | "
                 f"{roc_auc_score(y, p):.3f} |")
    lines.append("\nSo sánh: cal-v1-pooled trên cùng tập test có BSS 0,180, AUC 0,759 (docs/results/baseline_results.md).")
    Path(args.report).parent.mkdir(parents=True, exist_ok=True)
    Path(args.report).write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines[3:]))
    print(f"đã ghi {args.report}")


def live(args, data):
    import pyarrow.parquet as pq
    from deltalake import DeltaTable, write_deltalake
    out = data / "delta/gold/fcst_analog"
    exists = DeltaTable.is_deltatable(str(out))
    con = duckdb.connect()
    con.execute("SET TimeZone='UTC'")
    since = date.fromisoformat(args.since)
    if exists:
        con.register("a", DeltaTable(str(out)).to_pyarrow_table(columns=["issue_date_sgt"]))
        last = con.execute("SELECT max(issue_date_sgt) FROM a").fetchone()[0]
        if last:
            since = max(since, last - timedelta(days=2))
    con.register("fd", DeltaTable(str(data / "delta/gold/fcst_nwp_daily")).to_pyarrow_dataset())
    con.register("cm", pq.read_table(data / "gold/station_cell_map", columns=["model", "cell_id", "station_id", "has_forecast_data"]))
    q = con.execute("""
        SELECT cm.station_id, CAST(fd.issue_date_sgt - DATE '1970-01-01' AS INTEGER) i, fd.lead_d, fd.model, max(fd.rain_mm) r
        FROM fd JOIN cm ON fd.model = cm.model AND fd.cell_id = cm.cell_id AND cm.has_forecast_data
        WHERE fd.selection = 'parity' AND fd.is_complete AND fd.lead_d BETWEEN 1 AND 5 AND fd.issue_date_sgt >= ?
        GROUP BY ALL""", [since]).fetchnumpy()
    if len(q["i"]) == 0:
        print(f"không có ngày phát hành mới từ {since}")
        return
    mi = {m: k for k, m in enumerate(B.MODELS)}
    fcm = np.full((len(q["i"]), len(B.MODELS)), np.nan)
    fcm[np.arange(len(q["i"])), [mi[m] for m in q["model"]]] = np.ma.filled(q["r"].astype(float), np.nan)
    st, iss, F, _ = pivot(np.asarray(q["station_id"], dtype=object), q["i"].astype(int), q["lead_d"].astype(int), fcm, None)
    keep = ~np.all(np.isnan(F), axis=(1, 2))
    if exists:                     # bỏ (trạm, I) đã có đủ hạn → thường không còn gì: thoát trước khi dựng thư viện
        con.register("o2", DeltaTable(str(out)).to_pyarrow_table(columns=["station_id", "issue_date_sgt", "lead_d"]))
        done = {(s_, (d_ - B.EPOCH).days): n_ for s_, d_, n_ in con.execute(
            "SELECT station_id, issue_date_sgt, count(*) FROM o2 GROUP BY ALL").fetchall()}
        have_leads = (~np.isnan(F).all(axis=1)).sum(axis=1)
        keep &= np.array([done.get((s_, int(i_)), 0) < h_ for s_, i_, h_ in zip(st, iss, have_leads)])
    st, iss, F = st[keep], iss[keep], F[keep]
    if len(st) == 0:
        print(f"analog: không có (trạm, ngày phát hành) mới từ {since}")
        return
    lst, liss, lF, lR = load_library(data, None)
    lib = np.where(~np.all(np.isnan(lR), axis=1))[0]
    an = Analog(vectors(lF[lib]), liss[lib], doy(liss[lib]), lR[lib], args)
    nn, n_fb = an.query(vectors(F), iss, doy(iss))
    fc = an.forecast(nn)
    now = datetime.now(timezone.utc)
    recs = []
    for s, i, (p, mean, med, n) in zip(st, iss, fc):
        ni = B.EPOCH + timedelta(days=int(i))
        for l in LEADS:
            if n[l - 1] == 0:
                continue
            recs.append((s, ni, ni + timedelta(days=l), l, float(p[1][l - 1]), float(p[10][l - 1]), float(p[25][l - 1]),
                         float(mean[l - 1]), float(med[l - 1]), int(n[l - 1])))
    tbl = pa.table({"station_id": [r[0] for r in recs], "issue_date_sgt": pa.array([r[1] for r in recs], pa.date32()),
                    "target_day_sgt": pa.array([r[2] for r in recs], pa.date32()),
                    "lead_d": pa.array([r[3] for r in recs], pa.int32()),
                    "p_ge_1": [r[4] for r in recs], "p_ge_10": [r[5] for r in recs], "p_ge_25": [r[6] for r in recs],
                    "pred_mm": [r[7] for r in recs], "pred_median_mm": [r[8] for r in recs],
                    "n_analogs": pa.array([r[9] for r in recs], pa.int32()), "source": [SOURCE] * len(recs),
                    "created_time": pa.array([now] * len(recs), pa.timestamp("us", tz="UTC")),
                    "month": [r[1].strftime("%Y-%m") for r in recs]})
    if exists:                     # chỉ thêm khóa chưa có (bản đã phát hành không bị ghi đè)
        con.register("old", DeltaTable(str(out)).to_pyarrow_table(columns=["station_id", "issue_date_sgt", "lead_d"]))
        con.register("new", tbl)
        tbl = con.execute("SELECT n.* FROM new n ANTI JOIN old o USING (station_id, issue_date_sgt, lead_d)").to_arrow_table()
    if tbl.num_rows:
        write_deltalake(str(out), tbl, mode="append", partition_by=["month"],
                        configuration=None if exists else {"delta.enableChangeDataFeed": "true"})
    print(f"analog: {len(st):,} (trạm, ngày phát hành) từ {since}, vét cạn {n_fb}; ghi {tbl.num_rows:,} dòng mới → {out}")


def main() -> int:
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--evaluate", action="store_true")
    g.add_argument("--live", action="store_true")
    ap.add_argument("--data-dir", default=str(ROOT / "data"))
    ap.add_argument("--train-end", default="2025-09-30")
    ap.add_argument("--test-start", default="2025-10-01")
    ap.add_argument("--since", default="2026-10-01", help="--live lần đầu: ngày phát hành đầu tiên")
    ap.add_argument("--k", type=int, default=300)
    ap.add_argument("--tables", type=int, default=20)
    ap.add_argument("--bits", type=int, default=4)
    ap.add_argument("--w", type=float, default=8.0, help="độ rộng xô (đơn vị z)")
    ap.add_argument("--season-days", type=int, default=45)
    ap.add_argument("--report", default=str(ROOT / "data/reports/analog_lsh.md"))
    args = ap.parse_args()
    (evaluate if args.evaluate else live)(args, Path(args.data_dir))
    return 0


if __name__ == "__main__":
    sys.exit(main())
