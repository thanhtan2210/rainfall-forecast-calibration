"""Vẽ ảnh nền cho slide Rainline: mỗi chương một họa tiết, hai biến thể (tối cho slide mở chương, sáng cho slide nội dung).

Chạy: python make_backgrounds.py <thư mục ra>. Tất định (seed cố định), chỉ cần Pillow.
"""
import math
import random
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

W, H = 2400, 1350  # 16:9, đủ nét cho màn chiếu
DARK_TOP, DARK_BOT = (14, 59, 74), (8, 38, 49)
TEAL, ICE, AMBER = (31, 138, 158), (156, 197, 207), (242, 165, 65)


def gradient(top, bot):
    im = Image.new("RGB", (W, H))
    d = ImageDraw.Draw(im)
    for y in range(H):
        t = y / (H - 1)
        d.line([(0, y), (W, y)], fill=tuple(round(a + (b - a) * t) for a, b in zip(top, bot)))
    return im


def layer():
    return Image.new("RGBA", (W, H), (0, 0, 0, 0))


def compose(base, lay, blur=0):
    if blur:
        lay = lay.filter(ImageFilter.GaussianBlur(blur))
    return Image.alpha_composite(base.convert("RGBA"), lay).convert("RGB")


def light_mask():
    """Sáng: họa tiết chỉ hiện ở góc dưới phải, mờ dần về phía nội dung."""
    m = Image.new("L", (W, H), 0)
    px = m.load()
    for y in range(0, H, 2):
        for x in range(0, W, 2):
            dx, dy = (W - x) / W, (H - y) / H
            v = max(0.0, 1 - math.hypot(dx * 1.25, dy * 1.6))
            a = round(255 * min(1.0, 1.3 * v) ** 1.1)
            px[x, y] = a
            if x + 1 < W:
                px[x + 1, y] = a
            if y + 1 < H:
                px[x, y + 1] = a
                if x + 1 < W:
                    px[x + 1, y + 1] = a
    return m


# ---------------- họa tiết (vẽ lên lớp RGBA, màu truyền vào) ----------------
def rain(lay, col, n=900, seed=1):
    r = random.Random(seed)
    d = ImageDraw.Draw(lay)
    for _ in range(n):
        x, y, L = r.uniform(-200, W), r.uniform(-100, H), r.uniform(40, 140)
        a = r.randint(40, 150)
        d.line([(x, y), (x + L * 0.35, y + L)], fill=col + (a,), width=r.choice([2, 2, 3]))


def grid_cells(lay, col, step=150, seed=2):
    r = random.Random(seed)
    d = ImageDraw.Draw(lay)
    for gx in range(0, W, step):
        for gy in range(0, H, step):
            if r.random() < 0.18:
                d.rectangle([gx + 3, gy + 3, gx + step - 3, gy + step - 3], fill=col + (r.randint(18, 45),))
    for gx in range(0, W, step):
        d.line([(gx, 0), (gx, H)], fill=col + (55,), width=2)
    for gy in range(0, H, step):
        d.line([(0, gy), (W, gy)], fill=col + (55,), width=2)


def network(lay, col, accent, n=55, seed=3):
    r = random.Random(seed)
    d = ImageDraw.Draw(lay)
    pts = [(r.uniform(0, W), r.uniform(0, H)) for _ in range(n)]
    for i, p in enumerate(pts):
        near = sorted(pts, key=lambda q: (q[0] - p[0]) ** 2 + (q[1] - p[1]) ** 2)[1:4]
        for q in near:
            d.line([p, q], fill=col + (90,), width=3)
    for i, (x, y) in enumerate(pts):
        rad = r.choice([9, 12, 16])
        d.ellipse([x - rad, y - rad, x + rad, y + rad], fill=(accent if i % 7 == 0 else col) + (200,))


def timeline(lay, col, accent, seed=4):
    r = random.Random(seed)
    d = ImageDraw.Draw(lay)
    for k, y in enumerate(range(140, H, 170)):
        off = r.uniform(-300, 0)
        d.line([(0, y), (W, y)], fill=col + (70,), width=3)
        x = off
        while x < W:
            x += r.uniform(110, 260)
            big = r.random() < 0.15
            rad = 15 if big else 8
            d.ellipse([x - rad, y - rad, x + rad, y + rad], fill=(accent if big else col) + (190 if big else 140,))
        for tx in range(int(off) % 60, W, 60):
            d.line([(tx, y - 8), (tx, y + 8)], fill=col + (60,), width=2)


def isobars(lay, col, accent, seed=5):
    r = random.Random(seed)
    d = ImageDraw.Draw(lay)
    centers = [(r.uniform(0.2, 0.9) * W, r.uniform(0.2, 0.9) * H, r.choice([1, -1])) for _ in range(5)]

    def f(x, y):
        return sum(s * 1.0 / (1 + ((x - cx) ** 2 + (y - cy) ** 2) / 260000) for cx, cy, s in centers) + 0.0005 * x + 0.35 * math.sin(y / 260.0)

    # vạch đường đồng mức bằng cách dò cạnh trên lưới thô
    step = 6
    levels = [i * 0.12 for i in range(-10, 14)]
    for lv_i, lv in enumerate(levels):
        c = (accent if lv_i % 6 == 0 else col) + (210 if lv_i % 6 == 0 else 150,)
        for y in range(0, H, step):
            for x in range(0, W, step):
                a, b = f(x, y) - lv, f(x + step, y) - lv
                e = f(x, y + step) - lv
                if a * b < 0 or a * e < 0:
                    d.ellipse([x - 3, y - 3, x + 3, y + 3], fill=c)


def radar(lay, col, accent, seed=6):
    r = random.Random(seed)
    d = ImageDraw.Draw(lay)
    cx, cy = W * 0.78, H * 0.62
    for rad in range(120, 2200, 150):
        d.ellipse([cx - rad, cy - rad, cx + rad, cy + rad], outline=col + (85,), width=3)
    for ang in range(0, 360, 30):
        a = math.radians(ang)
        d.line([(cx, cy), (cx + 2400 * math.cos(a), cy + 2400 * math.sin(a))], fill=col + (45,), width=2)
    for _ in range(40):  # "tiếng vọng" mưa
        a, rr = r.uniform(0, 2 * math.pi), r.uniform(150, 1300)
        x, y, s = cx + rr * math.cos(a), cy + rr * math.sin(a), r.uniform(10, 34)
        d.ellipse([x - s, y - s, x + s, y + s], fill=(accent if r.random() < 0.25 else col) + (130,))


def skyline(lay, col, seed=7):
    r = random.Random(seed)
    d = ImageDraw.Draw(lay)
    base = H * 0.86
    x = 0
    while x < W:
        w = r.uniform(60, 190)
        h = r.uniform(80, 420) * (1.6 if r.random() < 0.12 else 1)
        d.rectangle([x, base - h, x + w - 10, H], fill=col + (90,))
        x += w
    d.rectangle([0, base, W, H], fill=col + (110,))


SECTIONS = {
    "title": lambda L, c, a: (rain(L, c, 700, 11), skyline(L, c)),
    "s1": lambda L, c, a: (grid_cells(L, c), rain(L, c, 650, 12)),
    "s2": lambda L, c, a: network(L, c, a),
    "s3": lambda L, c, a: timeline(L, c, a),
    "s4": lambda L, c, a: isobars(L, c, a),
    "s5": lambda L, c, a: radar(L, c, a),
}


def main(out: Path):
    out.mkdir(parents=True, exist_ok=True)
    mask = light_mask()
    for key, draw in SECTIONS.items():
        # tối: họa tiết màu xanh băng trên nền xanh đậm
        lay = layer()
        draw(lay, ICE, AMBER)
        dark = compose(gradient(DARK_TOP, DARK_BOT), Image.eval(lay, lambda v: v) , blur=1)
        # làm tối nửa trái để chữ tiêu đề đọc rõ
        shade = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        sd = ImageDraw.Draw(shade)
        for x in range(W):
            t = max(0.0, 1 - x / (W * 0.62))
            sd.line([(x, 0), (x, H)], fill=(8, 38, 49, round(200 * t)))
        dark = Image.alpha_composite(dark.convert("RGBA"), shade).convert("RGB")
        dark.save(out / f"bg_{key}_dark.png", optimize=True)
        # sáng: họa tiết xanh ngọc rất nhạt, chỉ ở góc dưới phải
        lay = layer()
        draw(lay, TEAL, AMBER)
        r, g, b, a = lay.split()
        a = Image.eval(a, lambda v: round(v * 0.42))
        a = Image.composite(a, Image.new("L", (W, H), 0), mask)
        lay = Image.merge("RGBA", (r, g, b, a))
        light = compose(Image.new("RGB", (W, H), (255, 255, 255)), lay, blur=1)
        light.save(out / f"bg_{key}_light.png", optimize=True)
        print("ok", key)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
