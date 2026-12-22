"""Đối chiếu mưa 24 giờ Ogimet với NOAA GHCNh (data/vn/raw/ghcnh/ob_VMM000<wmo>_<năm>.csv) và in độ phủ trạm × tháng.

Khớp = lệch ≤ 0,05 mm, hoặc hai số bằng nhau sau khi làm tròn tới mm (GHCNh có lúc chỉ giữ số nguyên).

  python -m rainfall.vn.verify_obs      # thoát mã 1 nếu tỷ lệ khớp < 95%
"""
import sys
from collections import Counter
from datetime import date

from rainfall.vn.build_training_set import labels
from rainfall.vn.config import RAW, stations


def same(a: float, b: float) -> bool:
    return abs(a - b) <= 0.0501 or (float(b).is_integer() and abs(a - b) <= 0.5001)


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    lab, n, ok, exact, only_g, bad, flip = labels(), 0, 0, 0, 0, [], 0
    for s in stations():
        for f in sorted((RAW / "ghcnh").glob(f"ob_VMM000{s['wmo']}_*.csv")):
            for ln in f.read_text(encoding="utf-8").splitlines():
                t, v = ln.split(",")[:2]
                if t[11:13] != "12":
                    continue
                D, g = date.fromisoformat(t[:10]), float(v)
                o = lab.get(s["wmo"], {}).get(D)
                if o is None:
                    only_g += 1
                    continue
                n += 1
                exact += abs(o - g) <= 0.0501
                flip += (o >= 1) != (g >= 1)
                if same(o, g):
                    ok += 1
                else:
                    bad.append((s["wmo"], str(D), o, g))
    print(f"so được {n:,} cặp: khớp {ok / max(n, 1):.2%} (đúng từng 0,1 mm: {exact / max(n, 1):.2%}); "
          f"khác kết luận ≥ 1 mm: {flip}; chỉ có ở GHCNh: {only_g}")
    print("lệch nhiều nhất:", sorted(bad, key=lambda b: -abs(b[2] - b[3]))[:10])
    ms = sorted({(d.year, d.month) for v in lab.values() for d in v})
    print("độ phủ (số ngày có số đo) theo tháng:", " ".join(f"{y % 100}-{m:02d}" for y, m in ms))
    for s in stations():
        c = Counter((d.year, d.month) for d in lab.get(s["wmo"], {}))
        print(f"{s['wmo']} {s['name']:14} {sum(c.values()):5}  " + " ".join(f"{c[x]:2}" for x in ms))
    return 0 if n and ok / n >= 0.95 else 1


if __name__ == "__main__":
    sys.exit(main())
