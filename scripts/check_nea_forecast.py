"""Kiểm tra nguồn dự báo NEA 24 giờ / 4 ngày (scripts/nea_forecast.py) trước khi đưa vào chấm điểm (mục 5.5).

Lấy mẫu ngày phát hành: ngày 1 và 15 mỗi quý từ --start-year tới nay, cộng --recent ngày gần nhất. Đo cho mỗi sản phẩm:
có dữ liệu không, số lần phát hành/ngày, giờ phát hành (SGT), độ trễ công bố (updatedTimestamp − timestamp), có bản phát
hành trước mốc so sánh (4d: 08:00, 24h: 18:00 SGT) không, số giờ ngày mục tiêu được phủ, bộ mã thời tiết, tỉ lệ báo mưa.
Dữ liệu thô: data/raw/nea/forecast/<sản phẩm>/date=D.json (dùng chung với scripts/collect_nea_forecast.py).

  python scripts/check_nea_forecast.py [--start-year 2017] [--recent 14]
"""
import argparse
import io
import json
import os
import sys
from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import nea_forecast as nf  # noqa: E402
from script_utils import load_script  # noqa: E402

CUTOFF_H = {"4d": 8, "24h": 18}


def get(nb, throttle, key, raw: Path, product: str, d: date):
    f = raw / product / f"date={d}.json"
    if f.exists() and d < datetime.now(nf.SGT).date():
        return json.loads(f.read_text(encoding="utf-8"))
    try:
        body = nf.fetch(nb, throttle, key, product, d)
    except nb.NoData:
        return None
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(nf.dumps(body), encoding="utf-8")
    return body


def main() -> None:
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--start-year", type=int, default=2017)
    ap.add_argument("--recent", type=int, default=14)
    ap.add_argument("--data-dir", default=str(ROOT / "data"))
    args = ap.parse_args()
    nb = load_script("nea_backfill", ROOT / "scripts/backfill_nea_rainfall.py")
    key = os.environ.get("DATA_GOV_SG_API_KEY") or None
    throttle = nb.Throttle(base=1.8 if not key else 0.6, floor=1.8 if not key else 0.6)
    raw = Path(args.data_dir) / "raw/nea/forecast"
    today = datetime.now(nf.SGT).date()
    days = sorted({date(y, m, dd) for y in range(args.start_year, today.year + 1) for m in (1, 4, 7, 10) for dd in (1, 15)
                   if date(y, m, dd) < today} | {today - timedelta(days=k) for k in range(1, args.recent + 1)})
    report = {}
    for product in nf.PRODUCTS:
        n_iss, hours, delays, codes, missing, no_cut, per_year = [], [], [], Counter(), [], [], Counter()
        rain = []
        cover = []
        for d in days:
            body = get(nb, throttle, key, raw, product, d)
            recs = (body or {}).get("data", {}).get("records") or []
            if not recs:
                missing.append(str(d))
                continue
            per_year[d.year] += 1
            n_iss.append(len(recs))
            for r in recs:
                t, u = nf._t(r["timestamp"]), nf._t(r.get("updatedTimestamp") or r["timestamp"])
                hours.append(t.hour)
                if u.date() == t.date():                       # updatedTimestamp cũ đôi khi là lần sửa cuối của cả ngày
                    delays.append((u - t).total_seconds() / 60)
            rows = nf.normalize(body, product, datetime.now(nf.UTC), "check", "check")
            for x in rows:
                codes.update(c for c in x["codes"] if c)
            cut = [x for x in rows if nf._t(x["issue_time"]).date() == d and nf._t(x["issue_time"]).hour < CUTOFF_H[product]]
            if not cut:
                no_cut.append(str(d))
                continue
            last = max(x["issue_time"] for x in cut)
            sel = [x for x in cut if x["issue_time"] == last and date.fromisoformat(x["target_day_sgt"]) > d]
            cover += [x["hours"] for x in sel]
            rain += [x["rain"] for x in sel]
        print(f"== {product} ({nf.PRODUCTS[product]}): {len(days) - len(missing)}/{len(days)} ngày có dữ liệu")
        print(f"   năm có dữ liệu: {dict(sorted(per_year.items()))}; thiếu: {missing[:8]}{' …' if len(missing) > 8 else ''}")
        print(f"   lần phát hành/ngày: min {min(n_iss)}, trung vị {sorted(n_iss)[len(n_iss) // 2]}, max {max(n_iss)}; "
              f"giờ phát hành SGT: {dict(sorted(Counter(hours).items()))}")
        print(f"   độ trễ công bố (phút): trung vị {sorted(delays)[len(delays) // 2]:.0f}, p90 {sorted(delays)[int(len(delays) * .9)]:.0f}")
        print(f"   không có bản phát hành trước {CUTOFF_H[product]}:00 SGT: {len(no_cut)} ngày {no_cut[:5]}")
        print(f"   bản được chọn: giờ phủ ngày mục tiêu {dict(sorted(Counter(cover).items()))}, báo mưa {sum(rain)}/{len(rain)}")
        print(f"   mã: {dict(codes.most_common())}")
        report[product] = {"days": len(days), "missing": missing, "no_cutoff_issue": no_cut, "codes": dict(codes),
                           "issues_per_day": n_iss, "issue_hours": dict(Counter(hours)), "coverage_hours": dict(Counter(cover))}
    (raw / "_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"Báo cáo: {raw / '_report.json'}")


if __name__ == "__main__":
    main()
