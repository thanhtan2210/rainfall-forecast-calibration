"""Tóm tắt log RAM dạng `docker stats` ("HH:MM:SS <tên> <dùng> / <giới hạn>" hoặc "<tên> <dùng> / <giới hạn>").

In theo từng container: số mẫu, trung vị, p95, cao nhất (MiB); và tổng các container `rf-` lúc rảnh (khi rf-spark < 100 MiB)
và lúc bận. Đọc từ file hoặc stdin.

  python -m rainfall.tools.mem_summary /tmp/rf_mon.log
  ssh thanhtan@quantumenia cat /tmp/rf_mon.log | python -m rainfall.tools.mem_summary
"""
import re
import statistics
import sys
from collections import defaultdict

UNIT = {"B": 1 / 2**20, "KiB": 1 / 1024, "kB": 1 / 1024, "MiB": 1.0, "MB": 1.0, "GiB": 1024.0, "GB": 1024.0}
ROW = re.compile(r"^(?:(\d\d:\d\d:\d\d)\s+)?(\S+)\s+([\d.]+)([A-Za-z]+)\s*/")


def mib(v: str, u: str) -> float:
    return float(v) * UNIT[u]


def pct(xs: list[float], p: float) -> float:
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(round(p * (len(xs) - 1))))]


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    src = open(sys.argv[1], encoding="utf-8") if len(sys.argv) > 1 else sys.stdin
    per = defaultdict(list)
    by_time = defaultdict(dict)
    for i, line in enumerate(src):
        m = ROW.match(line.strip())
        if not m:
            continue
        t, name, v, u = m.groups()
        x = mib(v, u)
        per[name].append(x)
        by_time[t or i][name] = x
    print(f"{'container':<18}{'mẫu':>6}{'trung vị':>10}{'p95':>8}{'cao nhất':>10}  (MiB)")
    for name, xs in sorted(per.items()):
        print(f"{name:<18}{len(xs):>6}{statistics.median(xs):>10.0f}{pct(xs, .95):>8.0f}{max(xs):>10.0f}")
    idle = [sum(d.values()) for d in by_time.values() if d.get("rf-spark", 0) < 100]
    busy = [sum(d.values()) for d in by_time.values() if d.get("rf-spark", 0) >= 100]
    if idle:
        print(f"tổng rf-* lúc rảnh: trung vị {statistics.median(idle):.0f}, cao nhất {max(idle):.0f} MiB ({len(idle)} mốc)")
    if busy:
        print(f"tổng rf-* lúc chạy chu kỳ: trung vị {statistics.median(busy):.0f}, cao nhất {max(busy):.0f} MiB "
              f"({len(busy)} mốc, ~{len(busy) / max(1, len(idle) + len(busy)):.0%} thời gian)")


if __name__ == "__main__":
    main()
