"""Gom cụm trạm theo chế độ mưa (giai đoạn 7, batch) → data/gold/station_cluster (Parquet) + báo cáo.

Dữ liệu: gold.obs_rain_daily batch (is_final AND is_label_valid) trong [--start, --end] (mặc định 2016-12-01 → 2025-09-30,
cùng khoảng climatology dài hạn). Vector mỗi trạm (chỉ trạm có ≥ --min-days ngày hợp lệ):
  - climatology: tần suất ngày ≥ 1 mm và trung bình log1p(mưa) theo 12 tháng (24 chiều);
  - tương quan: ma trận tương quan Pearson của chỉ báo ngày mưa giữa các trạm (trên các ngày cả hai có nhãn, ≥ 200 ngày
    chung; thiếu → 0), rút còn --pcs thành phần chính (hàng của trạm trong ma trận) — trạm mưa cùng ngày gần nhau.
Hai khối chuẩn hóa z-score theo cột rồi nhân trọng số để mỗi khối đóng góp như nhau; KMeans (n_init = 20, random_state 0)
cho k = 3 … 8, chọn k có silhouette cao nhất trong các nghiệm mà cụm nhỏ nhất có ≥ --min-size trạm (cụm 1 trạm là trạm
lạc, không phải chế độ mưa); --k cố định nếu muốn.

Ra: station_id, station_name, station_lat, station_lon, cluster (0 … k−1, đánh số theo kinh độ tâm cụm tăng dần),
n_days, wet_freq, mean_rain_mm, silhouette (của trạm), k, method. sync_postgres.py chép sang serving.station_cluster.

  python scripts/station_clusters.py [--k 4] [--report data/reports/station_clusters.md]
"""
import argparse
import io
import sys
from datetime import date
from pathlib import Path

import duckdb
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
from sklearn.cluster import KMeans
from sklearn.metrics import silhouette_samples, silhouette_score

sys.path.insert(0, str(Path(__file__).resolve().parent))
from script_utils import swap_dir  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
METHOD = "kmeans-clim12x2-corrpca-v1"


def main() -> int:
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-dir", default=str(ROOT / "data"))
    ap.add_argument("--start", default="2016-12-01")
    ap.add_argument("--end", default="2025-09-30")
    ap.add_argument("--min-days", type=int, default=730)
    ap.add_argument("--pcs", type=int, default=6)
    ap.add_argument("--min-size", type=int, default=3)
    ap.add_argument("--k", type=int, help="số cụm cố định (mặc định chọn theo silhouette trong 3…8)")
    ap.add_argument("--report", default=str(ROOT / "data/reports/station_clusters.md"))
    args = ap.parse_args()
    data = Path(args.data_dir)
    con = duckdb.connect()
    obs = con.execute(f"""
        SELECT station_id, CAST(day_sgt - DATE '1970-01-01' AS INTEGER) d, month(day_sgt) m, rain_mm
        FROM read_parquet('{(data / 'gold/obs_rain_daily').as_posix()}/month=*/*.parquet', hive_partitioning=true)
        WHERE is_final AND is_label_valid AND rain_mm IS NOT NULL AND day_sgt BETWEEN ? AND ?""",
                      [date.fromisoformat(args.start), date.fromisoformat(args.end)]).fetchnumpy()
    meta = {r["station_id"]: r for r in pq.read_table(data / "gold/station_cell_map",
                                                      columns=["station_id", "station_name", "station_lat", "station_lon"]).to_pylist()}
    sid = np.asarray(obs["station_id"], dtype=object)
    cnt = {s: n for s, n in zip(*np.unique(sid, return_counts=True))}
    stations = sorted(s for s, n in cnt.items() if n >= args.min_days and s in meta)
    si = {s: i for i, s in enumerate(stations)}
    keep = np.array([s in si for s in sid])
    st_i = np.array([si[s] for s in sid[keep]])
    d, m, r = obs["d"][keep].astype(int), obs["m"][keep].astype(int), obs["rain_mm"][keep].astype(float)
    S = len(stations)
    # khối 1: climatology theo tháng
    clim = np.zeros((S, 24))
    for k in range(1, 13):
        sel = m == k
        n = np.bincount(st_i[sel], minlength=S)
        clim[:, k - 1] = np.bincount(st_i[sel], (r[sel] >= 1).astype(float), minlength=S) / np.maximum(n, 1)
        clim[:, 12 + k - 1] = np.bincount(st_i[sel], np.log1p(r[sel]), minlength=S) / np.maximum(n, 1)
    # khối 2: tương quan chỉ báo ngày mưa
    days = np.unique(d)
    di = np.searchsorted(days, d)
    W = np.full((len(days), S), np.nan)
    W[di, st_i] = (r >= 1).astype(float)
    C = np.zeros((S, S))
    valid = ~np.isnan(W)
    for a in range(S):
        both = valid[:, a][:, None] & valid
        nb = both.sum(axis=0)
        for b in range(a, S):
            if nb[b] < 200:
                continue
            x, y = W[both[:, b], a], W[both[:, b], b]
            if x.std() > 0 and y.std() > 0:
                C[a, b] = C[b, a] = np.corrcoef(x, y)[0, 1]
    Cc = C - C.mean(axis=0)
    U, sv, _ = np.linalg.svd(Cc, full_matrices=False)
    pcs = U[:, :args.pcs] * sv[:args.pcs]
    z = lambda X: (X - X.mean(axis=0)) / np.where(X.std(axis=0) > 0, X.std(axis=0), 1)  # noqa: E731
    X = np.column_stack([z(clim) / np.sqrt(clim.shape[1]), z(pcs) / np.sqrt(pcs.shape[1])])

    ks = [args.k] if args.k else list(range(3, 9))
    res = {}
    for k in ks:
        lab = KMeans(n_clusters=k, n_init=20, random_state=0).fit_predict(X)
        res[k] = (silhouette_score(X, lab), lab)
        print(f"k = {k}: silhouette {res[k][0]:.3f}, cỡ cụm {np.bincount(lab).tolist()}", flush=True)
    ok = [q for q in res if np.bincount(res[q][1]).min() >= args.min_size] or list(res)
    k = max(ok, key=lambda q: res[q][0])
    sil, lab = res[k]
    lon = np.array([meta[s]["station_lon"] for s in stations])
    order = np.argsort([lon[lab == c].mean() for c in range(k)])      # đánh số cụm từ tây sang đông
    lab = np.argsort(order)[lab]
    ss = silhouette_samples(X, lab)
    n_days = np.bincount(st_i, minlength=S)
    wet = np.bincount(st_i, (r >= 1).astype(float), minlength=S) / n_days
    mean_r = np.bincount(st_i, r, minlength=S) / n_days
    tbl = pa.table({"station_id": stations, "station_name": [meta[s]["station_name"] for s in stations],
                    "station_lat": [meta[s]["station_lat"] for s in stations], "station_lon": lon.tolist(),
                    "cluster": lab.astype("int32"), "n_days": n_days.astype("int64"), "wet_freq": wet,
                    "mean_rain_mm": mean_r, "silhouette": ss, "k": pa.array([k] * S, pa.int32()),
                    "method": [METHOD] * S})
    out = data / "gold/station_cluster"
    tmp = out.with_name(out.name + ".tmp")
    tmp.mkdir(parents=True, exist_ok=True)
    pq.write_table(tbl, tmp / "part-0.parquet")
    swap_dir(tmp, out)

    L = [f"# Cụm trạm theo chế độ mưa ({METHOD})\n",
         f"{S} trạm có ≥ {args.min_days} ngày hợp lệ trong {args.start} → {args.end}; chọn k = {k} (silhouette {sil:.3f}).\n",
         "| k | silhouette |", "|---|---|"] + [f"| {q} | {res[q][0]:.3f} |" for q in sorted(res)]
    L += ["\n| Cụm | Số trạm | Tâm (lat, lon) | Tỷ lệ ngày ≥ 1 mm | Mưa TB (mm/ngày) | Tháng ướt nhất | Tương quan trong cụm | Ví dụ trạm |",
          "|---|---|---|---|---|---|---|---|"]
    lat = np.array([meta[s]["station_lat"] for s in stations])
    for c in range(k):
        idx = np.where(lab == c)[0]
        inside = C[np.ix_(idx, idx)][~np.eye(len(idx), dtype=bool)]
        wm = np.argmax(clim[idx, :12].mean(axis=0)) + 1
        L.append(f"| {c} | {len(idx)} | {lat[idx].mean():.3f}, {lon[idx].mean():.3f} | {wet[idx].mean():.3f} | "
                 f"{mean_r[idx].mean():.2f} | {wm} | {inside.mean() if len(inside) else float('nan'):.2f} | "
                 + ", ".join(meta[stations[i]]["station_name"] for i in idx[:3]) + " |")
    off = C[~np.eye(S, dtype=bool)]
    L.append(f"\nTương quan trung bình giữa mọi cặp trạm: {off.mean():.2f}.")
    Path(args.report).parent.mkdir(parents=True, exist_ok=True)
    Path(args.report).write_text("\n".join(L) + "\n", encoding="utf-8")
    print("\n".join(L[-k - 3:]))
    print(f"đã ghi {out} ({S} trạm) và {args.report}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
