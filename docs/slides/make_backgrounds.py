"""Nền slide nội dung theo chương: màu nhạt của chương + họa tiết ở mép/góc, vùng giữa để trống cho nội dung.

Họa tiết lấy cảm hứng từ các mẫu slide tham khảo: sóng (Market Opportunities), lục giác (Training Plan),
chevron (Roadmap), vòng donut (Market Opportunities), khối màu chéo (Executive Summary), sóng đôi (Q&A).
Chạy: python make_backgrounds.py <thư mục ra>. Tất định, chỉ cần Pillow.
"""
import math
import random
import sys
from pathlib import Path

from PIL import Image, ImageDraw

SS = 2                       # vẽ gấp đôi rồi thu nhỏ để khử răng cưa
W, H = 2400 * SS, 1350 * SS

SECT = {  # tint (nền), pri (chính), dark (đậm) — khớp build.js
    "title": ("E3EFF1", "1F7A8C", "0E3B4A"),
    "s1": ("E4EDF6", "1D5B8F", "123B5E"),
    "s2": ("ECE9F5", "5B4B9A", "3A2F68"),
    "s3": ("E4F2EA", "2E7D5B", "1C5039"),
    "s4": ("FBEDE3", "C4622D", "8A421D"),
    "s5": ("F5E8EF", "8E3B66", "5E2543"),
    "s6": ("E3EFF1", "1F7A8C", "0E3B4A"),
}


def rgb(h):
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def mix(a, b, t):
    return tuple(round(x + (y - x) * t) for x, y in zip(a, b))


def wave_poly(y0, amp, period, phase, bottom=True):
    pts = [(x, y0 + amp * math.sin(2 * math.pi * x / period + phase)) for x in range(0, W + 40, 40)]
    return pts + ([(W, H), (0, H)] if bottom else [(W, 0), (0, 0)])


def waves(d, tint, pri, dark):
    # ba lớp sóng ở đáy, đậm dần
    for k, (y0, amp, per, ph, t) in enumerate([(0.885, 0.025, 1.4, 0.3, 0.28), (0.92, 0.02, 1.1, 1.7, 0.5), (0.955, 0.014, 0.9, 3.1, 0.75)]):
        d.polygon(wave_poly(H * y0, H * amp, W * per, ph), fill=mix(tint, pri, t))


def raindrops(d, tint, pri, seed):
    r = random.Random(seed)
    for _ in range(26):  # giọt mưa ở dải trên-phải, rất nhạt
        x, y = r.uniform(W * 0.62, W * 0.98), r.uniform(H * 0.22, H * 0.7)
        s = r.uniform(10, 26) * SS
        col = mix(tint, pri, r.uniform(0.18, 0.35))
        d.ellipse([x - s, y - s * 0.2, x + s, y + s * 1.6], fill=col)
        d.polygon([(x - s * 0.95, y + s * 0.3), (x, y - s * 2.2), (x + s * 0.95, y + s * 0.3)], fill=col)


def hexagon(cx, cy, r):
    return [(cx + r * math.cos(math.radians(60 * i + 30)), cy + r * math.sin(math.radians(60 * i + 30))) for i in range(6)]


def hexes(d, tint, pri, dark):
    r = 120 * SS
    dx, dy = r * math.sqrt(3), r * 1.5
    rnd = random.Random(5)
    for row in range(-1, 9):
        for col in range(-1, 16):
            cx = col * dx + (dx / 2 if row % 2 else 0)
            cy = row * dy
            # chỉ ở góc dưới phải và góc trên phải, mờ dần vào trong
            u = max((cx / W - 0.74) / 0.26, 0) * max((cy / H - 0.62) / 0.38, 0) ** 0.6
            v = max((cx / W - 0.86) / 0.14, 0) * max((0.16 - cy / H) / 0.16, 0)
            t = max(u, v)
            if t <= 0.05:
                continue
            k = rnd.choice([0.2, 0.35, 0.55]) * min(1, t * 1.4)
            d.polygon(hexagon(cx, cy, r * 0.92), fill=mix(tint, pri if rnd.random() < 0.8 else dark, k))


def chevrons(d, tint, pri, dark):
    # dải chevron chạy chéo ở góc dưới phải
    n, w, h = 7, 200 * SS, 100 * SS
    for i in range(n):
        x0 = W * 0.52 + i * w * 0.92
        y0 = H * 0.925
        t = 0.25 + 0.6 * i / (n - 1)
        col = mix(tint, mix(pri, dark, i / (n - 1) * 0.6), t)
        tip = 60 * SS
        d.polygon([(x0, y0), (x0 + w, y0), (x0 + w + tip, y0 + h / 2), (x0 + w, y0 + h), (x0, y0 + h), (x0 + tip, y0 + h / 2)], fill=col)
    # vài chevron nhỏ ở góc trên phải
    for i in range(4):
        x0, y0, s = W * 0.84 + i * 70 * SS, H * 0.05, 46 * SS
        d.line([(x0, y0), (x0 + s, y0 + s), (x0, y0 + 2 * s)], fill=mix(tint, pri, 0.35 + 0.12 * i), width=16 * SS, joint="curve")


def donut(d, tint, pri, dark):
    # vòng donut chia đoạn lấp ló ở góc dưới phải (kiểu biểu đồ vòng)
    cx, cy, ro, ri = W * 1.03, H * 1.1, H * 0.34, H * 0.23
    segs = [(180, 215, 0.35), (217, 248, 0.55), (250, 272, 0.8), (274, 300, 0.45)]
    for a0, a1, t in segs:
        d.pieslice([cx - ro, cy - ro, cx + ro, cy + ro], a0, a1, fill=mix(tint, pri, t))
    d.ellipse([cx - ri, cy - ri, cx + ri, cy + ri], fill=tint)
    # vòng nhỏ góc trên trái... đặt ở góc trên phải cạnh huy hiệu để không đụng tiêu đề
    cx2, cy2, r2 = W * 0.9, -H * 0.06, H * 0.2
    d.ellipse([cx2 - r2, cy2 - r2, cx2 + r2, cy2 + r2], outline=mix(tint, pri, 0.3), width=26 * SS)


def blocks(d, tint, pri, dark):
    # khối màu chéo bên phải (kiểu Executive Summary)
    d.polygon([(W * 0.88, H), (W * 0.985, 0), (W, 0), (W, H)], fill=mix(tint, pri, 0.28))
    d.polygon([(W * 0.94, H), (W * 1.0, H * 0.45), (W, H)], fill=mix(tint, pri, 0.5))
    d.polygon([(0, H), (W * 0.12, H), (W * 0.2, H * 0.9), (0, H * 0.9)], fill=mix(tint, pri, 0.18))


def dual_wave(d, tint, pri, dark):
    # sóng đôi uốn lượn (kiểu Q&A) dọc đáy
    for k, (y0, ph, t, wd) in enumerate([(0.90, 0.0, 0.45, 40), (0.93, 2.2, 0.7, 26)]):
        pts = [(x, H * y0 + H * 0.04 * math.sin(2 * math.pi * x / (W * 0.8) + ph)) for x in range(0, W + 20, 20)]
        d.line(pts, fill=mix(tint, pri, t), width=wd * SS, joint="curve")
    d.polygon(wave_poly(H * 0.965, H * 0.012, W * 0.6, 1.0), fill=mix(tint, pri, 0.25))


MOTIF = {
    "title": dual_wave, "s6": dual_wave,
    "s1": lambda d, a, b, c: (waves(d, a, b, c), raindrops(d, a, b, 11)),
    "s2": hexes, "s3": chevrons, "s4": donut, "s5": blocks,
}


def main(out: Path):
    out.mkdir(parents=True, exist_ok=True)
    for key, (tint, pri, dark) in SECT.items():
        t, p, k = rgb(tint), rgb(pri), rgb(dark)
        im = Image.new("RGB", (W, H), t)
        MOTIF[key](ImageDraw.Draw(im), t, p, k)
        im = im.resize((W // SS, H // SS), Image.LANCZOS)
        im.save(out / f"bg_{key}.png", optimize=True)
        print("ok", key)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
