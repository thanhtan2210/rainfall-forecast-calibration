"""Giải mã bản tin SYNOP (FM-12) dạng dòng CSV của Ogimet — hàm thuần, kiểm ở tests/test_vn_synop.py.

Dòng: <mã WMO>,<năm>,<tháng>,<ngày>,<giờ>,<phút>,<bản tin>. Mưa 24 giờ là nhóm 7RRRR của mục 333 (phần mười mm;
9999 = vết mưa → 0; 9998 = ≥ 999,8 mm). Thiếu nhóm hoặc NIL = không có số đo (None), KHÔNG coi là 0.
"""
import re
from datetime import datetime, timezone

KNOT = 0.514444
FIELDS = ["wmo", "time", "rain_24h", "trace", "temp", "dewpoint", "rh", "slp", "wind_speed", "wind_dir", "cloud_okta"]


def _signed(g: str) -> float | None:
    return (-1 if g[1] == "1" else 1) * int(g[2:]) / 10 if re.fullmatch(r"[12][01]\d{3}", g) else None


def decode(text: str) -> dict | None:
    """Nội dung bản tin → dict trường đã giải mã; None nếu NIL hoặc không phải AAXX."""
    tok = text.replace("=", " ").split()
    if "NIL" in tok or len(tok) < 5 or tok[0] != "AAXX":
        return None
    iw, body = tok[1][-1], tok[3:]
    out: dict = dict.fromkeys(FIELDS[2:])
    cut = next((i for i, g in enumerate(body) if g in ("222", "333", "444", "555")), len(body))
    main = body[:cut]
    if len(main) >= 2 and re.fullmatch(r"[\d/]\d{4}", main[1]):
        n, dd, ff = main[1][0], int(main[1][1:3]), int(main[1][3:])
        out["cloud_okta"] = int(n) if n.isdigit() and n != "9" else None
        if ff != 99 and iw in "0134":
            out["wind_speed"] = round(ff * (KNOT if iw in "34" else 1.0), 2)
            out["wind_dir"] = float(dd * 10) if 1 <= dd <= 36 else None    # 00 = lặng, 99 = đổi hướng
    last = 0
    for g in main[2:]:                      # các nhóm mục 1 đi theo thứ tự chữ số đầu tăng dần
        if not g[0].isdigit() or int(g[0]) <= last:
            continue
        last = int(g[0])
        if last == 1:
            out["temp"] = _signed(g)
        elif last == 2:
            if re.fullmatch(r"29\d{3}", g):
                out["rh"] = float(g[2:])
            else:
                out["dewpoint"] = _signed(g)
        elif last == 4 and re.fullmatch(r"4[09]\d{3}", g):     # 4 8xx / 4 7xx là độ cao thế vị của trạm núi
            p = int(g[1:]) / 10
            out["slp"] = p + 1000 if p < 500 else p
    if "333" in body:
        for g in body[body.index("333") + 1:]:
            if g in ("444", "555") or g[0] in "89":
                break
            if re.fullmatch(r"7\d{4}", g):
                v = int(g[1:])
                out["trace"] = v == 9999
                out["rain_24h"] = 0.0 if v == 9999 else v / 10
                break
    return out


def parse_line(line: str) -> dict | None:
    p = line.strip().split(",", 6)
    if len(p) != 7 or not p[0].isdigit():
        return None
    d = decode(p[6])
    if d is None:
        return None
    try:
        t = datetime(*map(int, p[1:6]), tzinfo=timezone.utc)
    except ValueError:
        return None
    return {"wmo": p[0], "time": t, **d}


def parse_lines(lines) -> list[dict]:
    """Mỗi (trạm, giờ) một dòng; bản tin sau (sửa) ghi đè trường có giá trị của bản tin trước."""
    out: dict = {}
    for ln in lines:
        r = parse_line(ln)
        if r is None:
            continue
        k = (r["wmo"], r["time"])
        out[k] = {**out[k], **{a: b for a, b in r.items() if b is not None}} if k in out else r
    return [out[k] for k in sorted(out)]
