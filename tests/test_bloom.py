"""Kiểm thử Bloom filter (rainfall.common.bloom) và Dedup hai tầng của producer NEA (rainfall.ingest.produce_nea_live).

  1. không có âm tính giả; tỉ lệ dương tính giả đo được ≈ p thiết kế (n = BLOOM_N, p = BLOOM_P);
  2. trang NEA mẫu (docs/samples): poll lần 2 cùng trang không gửi gì; đổi một giá trị → gửi đúng bản ghi đó;
  3. 24 giờ poll mô phỏng (65 trạm, mỗi phút một poll trả 25 mốc gần nhất, có sửa giá trị, có mốc đến muộn):
     Dedup có Bloom gửi ĐÚNG cùng chuỗi bản ghi với Dedup chỉ dùng cache — kể cả với Bloom cố tình quá nhỏ
     (nhiều dương tính giả) để chứng minh dương tính giả chỉ tốn một lần tra cache, không làm mất bản ghi.

  pytest tests/test_bloom.py           (hoặc python tests/test_bloom.py: in từng dòng, thoát mã 1 nếu có FAIL)
"""
import json
import random
import sys
from datetime import datetime, timedelta, timezone

import pytest

from rainfall.common.bloom import BloomFilter  # noqa: E402
from rainfall.common.kafka_common import nea_obs_message, normalize_nea_page  # noqa: E402
from rainfall.common.paths import ROOT
from rainfall.ingest import produce_nea_live as pnl  # noqa: E402

fails = 0


def check(ok, what, info=""):
    """In PASS/FAIL và assert — pytest báo lỗi đúng chỗ; chạy trực tiếp thì đếm FAIL."""
    global fails
    fails += not ok
    print(f"{'PASS' if ok else 'FAIL'}  {what}  — {info}")
    assert ok, f"{what} — {info}"


def test_fp_rate():
    f = BloomFilter(pnl.BLOOM_N, pnl.BLOOM_P)
    keys = [f"S{i}|x" for i in range(pnl.BLOOM_N)]
    for k in keys:
        f.add(k)
    check(all(k in f for k in keys), "không có âm tính giả", f"{len(keys)} khóa; m={f.m} bit ({f.m // 8} byte), k={f.k}")
    q = 200_000
    fp = sum(f"Q{i}|y" in f for i in range(q)) / q
    check(fp < 2 * pnl.BLOOM_P, "tỉ lệ dương tính giả ≈ thiết kế", f"đo {fp:.4%}, thiết kế {pnl.BLOOM_P:.2%}, lấp {f.fill_ratio():.1%} bit")


def test_sample_page():
    body = json.loads((ROOT / "docs/samples/nea_rainfall_date_2026-10-25_page1.json").read_text(encoding="utf-8"))
    body = body.get("response", body) if "data" not in body else body
    now = datetime(2026, 10, 25, 14, tzinfo=timezone.utc)
    d = pnl.Dedup()
    m1, _ = normalize_nea_page(body, "f1", now, "live")
    n1 = sum(d.is_new(m) for m in m1)
    m2, _ = normalize_nea_page(body, "f2", now, "live")
    n2 = sum(d.is_new(m) for m in m2)
    m2[0]["value_mm"] = (m2[0]["value_mm"] or 0) + 0.2
    n3 = sum(d.is_new(m) for m in m2)
    check(n1 == len(m1) and n2 == 0 and n3 == 1, "trang mẫu: lần 1 gửi hết, lần 2 không gửi, đổi 1 giá trị gửi 1",
          f"{n1}/{len(m1)}, {n2}, {n3}")


def simulate(dedup, seed=7):
    rnd = random.Random(seed)
    t0 = datetime(2026, 11, 1, tzinfo=timezone.utc)
    stations = [f"S{i:03d}" for i in range(65)]
    truth: dict[tuple, float] = {}
    sent = []
    for minute in range(24 * 60):
        now = t0 + timedelta(minutes=minute)
        latest = now - timedelta(minutes=now.minute % 5 + 5)          # mốc mới nhất đã công bố
        for j in range(25):
            et = latest - timedelta(minutes=5 * j)
            for st in stations:
                if j == 0 and rnd.random() < 0.1:                       # mốc đến muộn: chưa có ở poll này
                    continue
                k = (st, et)
                if k not in truth or rnd.random() < 0.002:              # giá trị mới hoặc NEA sửa giá trị
                    truth[k] = round(rnd.choice([0, 0, 0, 0.2, 0.4, 1.2, 5.0]) * rnd.random() * 5, 1)
                m = nea_obs_message(st, et, truth[k], "TB1 Rainfall 5 Minute Total F", now, "live", "f")
                if dedup.is_new(m):
                    sent.append((minute, st, m["event_time"], m["value_mm"]))
        dedup.evict(now)
    return sent


@pytest.mark.slow   # ~5 phút: chạy bằng pytest -m slow
def test_equivalence():
    base = simulate(pnl.Dedup(bloom=False))
    d = pnl.Dedup()
    got = simulate(d)
    s = d.stats
    check(got == base, "24 giờ mô phỏng: Bloom + cache gửi giống hệt chỉ cache",
          f"{len(base):,} bản ghi gửi; tra cache {s['bloom_maybe']:,} lần, bỏ qua tra cache cho "
          f"{s['bloom_new']:,} bản ghi mới; dương tính giả/hết hạn {s['bloom_fp']}")
    old = pnl.BLOOM_N
    pnl.BLOOM_N = 200                                                   # Bloom quá nhỏ → rất nhiều dương tính giả
    try:
        d = pnl.Dedup()
        got = simulate(d)
    finally:
        pnl.BLOOM_N = old
    check(got == base and d.stats["bloom_fp"] > 100, "Bloom quá nhỏ (n=200): vẫn giống hệt, chỉ thêm lần tra cache",
          f"dương tính giả {d.stats['bloom_fp']:,}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    for t in (test_fp_rate, test_sample_page, test_equivalence):
        try:
            t()
        except AssertionError:
            pass
    print(f"Tổng: {'FAIL' if fails else 'tất cả PASS'} ({fails} FAIL)")
    sys.exit(1 if fails else 0)
