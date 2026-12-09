"""Bloom filter xoay vòng (2 thế hệ) cho khử trùng lặp trong producer NEA live (rainfall.ingest.produce_nea_live).

Bloom filter: mảng m bit, k hàm băm. add(x) bật k bit; `x in f` = mọi k bit đều bật. Không có âm tính giả
(đã thêm thì chắc chắn trả True); có dương tính giả với xác suất p ≈ (1 − e^(−k·n/m))^k khi đã thêm n phần tử.
Kích thước tối ưu cho n phần tử và p mục tiêu: m = −n·ln p / (ln 2)², k = (m/n)·ln 2.

Bloom filter không xóa được phần tử → xoay vòng: hai filter (cur, prev); rotate() bỏ prev, cur thành prev, tạo cur
mới. Truy vấn hỏi cả hai, nên một khóa được nhớ ít nhất một chu kỳ xoay và nhiều nhất hai chu kỳ.
Băm: blake2b 16 byte tách thành h1, h2; vị trí thứ i = (h1 + i·h2) mod m (double hashing, Kirsch–Mitzenmacher).
"""
import hashlib
import math


class BloomFilter:
    def __init__(self, n: int, p: float):
        self.m = max(8, math.ceil(-n * math.log(p) / math.log(2) ** 2))
        self.k = max(1, round(self.m / n * math.log(2)))
        self.bits = bytearray((self.m + 7) // 8)
        self.count = 0

    def _pos(self, key: str):
        d = hashlib.blake2b(key.encode("utf-8"), digest_size=16).digest()
        h1, h2 = int.from_bytes(d[:8], "little"), int.from_bytes(d[8:], "little") | 1
        return ((h1 + i * h2) % self.m for i in range(self.k))

    def add(self, key: str) -> None:
        for b in self._pos(key):
            self.bits[b >> 3] |= 1 << (b & 7)
        self.count += 1

    def __contains__(self, key: str) -> bool:
        return all(self.bits[b >> 3] >> (b & 7) & 1 for b in self._pos(key))

    def fill_ratio(self) -> float:
        return sum(bin(x).count("1") for x in self.bits) / self.m


class RotatingBloom:
    def __init__(self, n: int, p: float):
        self.n, self.p = n, p
        self.cur, self.prev = BloomFilter(n, p), BloomFilter(n, p)

    def add(self, key: str) -> None:
        self.cur.add(key)

    def __contains__(self, key: str) -> bool:
        return key in self.cur or key in self.prev

    def rotate(self) -> None:
        self.prev, self.cur = self.cur, BloomFilter(self.n, self.p)

    @property
    def nbytes(self) -> int:
        return len(self.cur.bits) + len(self.prev.bits)
