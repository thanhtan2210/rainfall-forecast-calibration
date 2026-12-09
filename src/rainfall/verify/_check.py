"""Ghi nhận kết quả PASS/FAIL cho các script kiểm chứng: in từng dòng, tổng kết, mã thoát."""


class Checker:
    def __init__(self) -> None:
        self.results: list[tuple[str, bool, str]] = []

    def __call__(self, ok, what: str, info: str = "") -> bool:
        ok = bool(ok)
        self.results.append((what, ok, info))
        print(f"{'PASS' if ok else 'FAIL'}  {what}" + (f"  — {info}" if info else ""), flush=True)
        return ok

    def named(self, name: str, ok, detail: str = "") -> bool:
        """Thứ tự đối số (tên, ok, chi tiết) của verify_serving / verify_streaming_vs_gold."""
        return self(ok, name, detail)

    @property
    def fails(self) -> int:
        return sum(not ok for _, ok, _ in self.results)

    def summary(self) -> int:
        """In tổng kết; trả mã thoát (1 nếu có FAIL)."""
        print(f"\nTổng: {len(self.results) - self.fails} PASS, {self.fails} FAIL")
        return 1 if self.fails else 0
