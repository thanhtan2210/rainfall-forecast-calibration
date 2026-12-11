"""Lấy mẫu `docker stats` và tính đỉnh RAM/CPU theo container (docs/operations/streaming_setup.md mục 8.5, 11.3).

  python -m rainfall.tools.docker_stats run --out logs/stats.log -- docker compose exec -T spark /app/ops/spark-submit-obs-rain.sh --trigger available-now
        chạy lệnh, lấy mẫu song song tới khi lệnh kết thúc, rồi in đỉnh; trả mã thoát của lệnh
  python -m rainfall.tools.docker_stats sample --out logs/stats.log [--interval 2]     lấy mẫu tới khi Ctrl+C
  python -m rainfall.tools.docker_stats peak logs/stats.log                            đỉnh từ log đã có

Mỗi dòng log: "HH:MM:SS <tên> <CPU%> <RAM dùng> / <giới hạn> …" (một bộ cho mỗi container). Một mẫu mất ~2 s (thời gian của
`docker stats --no-stream`), cộng --interval.
"""
import argparse
import io
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

UNIT = {"B": 2 ** -20, "KiB": 1 / 1024, "kB": 1 / 1024, "MiB": 1.0, "MB": 1.0, "GiB": 1024.0, "GB": 1024.0}
FMT = "{{.Name}} {{.CPUPerc}} {{.MemUsage}}"


def mib(x: str) -> float:
    m = re.match(r"([\d.]+)(\w+)", x)
    if m is None:
        raise ValueError(f"không đọc được dung lượng {x!r}")
    return float(m[1]) * UNIT[m[2]]


def sample_once() -> str:
    out = subprocess.run(["docker", "stats", "--no-stream", "--format", FMT], capture_output=True, text=True).stdout
    return f"{time.strftime('%H:%M:%S')} " + " ".join(out.split("\n")).strip()


def sample(out: Path, interval: float, stop: threading.Event) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "a", encoding="utf-8") as f:
        while not stop.is_set():
            f.write(sample_once() + "\n")
            f.flush()
            stop.wait(interval)


def peak(log: Path) -> None:
    best: dict[str, tuple[float, str, float, str]] = {}
    n = 0
    for line in log.read_text(encoding="utf-8").splitlines():
        parts = line.split()
        if not parts:
            continue
        n += 1
        i = 1
        while i + 4 <= len(parts):   # tên, CPU%, dùng, "/", giới hạn
            name, cpu, mem = parts[i], float(parts[i + 1].rstrip("%")), mib(parts[i + 2])
            m, tm, c, tc = best.get(name, (-1.0, "", -1.0, ""))
            if mem > m:
                m, tm = mem, parts[0]
            if cpu > c:
                c, tc = cpu, parts[0]
            best[name] = (m, tm, c, tc)
            i += 5
    print(f"{n} mẫu ({log})")
    for name, (m, tm, c, tc) in best.items():
        print(f"{name}: RAM đỉnh {m:.0f} MiB ({tm}), CPU đỉnh {c:.0f}% ({tc})")


def main() -> None:
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="chạy lệnh và lấy mẫu song song")
    r.add_argument("--out", required=True, type=Path)
    r.add_argument("--interval", type=float, default=2.0)
    r.add_argument("command", nargs=argparse.REMAINDER, help="lệnh, sau dấu --")
    s = sub.add_parser("sample", help="lấy mẫu tới khi Ctrl+C")
    s.add_argument("--out", required=True, type=Path)
    s.add_argument("--interval", type=float, default=2.0)
    p = sub.add_parser("peak", help="đỉnh từ log")
    p.add_argument("log", type=Path)
    args = ap.parse_args()
    if args.cmd == "peak":
        peak(args.log)
        return
    stop = threading.Event()
    if args.cmd == "sample":
        try:
            sample(args.out, args.interval, stop)
        except KeyboardInterrupt:
            pass
        peak(args.out)
        return
    cmd = args.command[1:] if args.command[:1] == ["--"] else args.command
    if not cmd:
        ap.error("run cần lệnh sau --")
    t = threading.Thread(target=sample, args=(args.out, args.interval, stop), daemon=True)
    t.start()
    try:
        code = subprocess.call(cmd)
    finally:
        stop.set()
        t.join()
    peak(args.out)
    sys.exit(code)


if __name__ == "__main__":
    main()
