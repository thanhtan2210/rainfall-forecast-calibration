"""Chụp tab (a) của dashboard bằng Playwright + Chromium headless (WebGL qua SwiftShader), để tự kiểm giao diện.

Mỗi --view là chuỗi query của dashboard (issue=YYYY-MM-DD&lead=N). Một view → một ảnh; nhiều view → ghép ngang thành một
ảnh. --crop map chỉ lấy từ dòng tóm tắt tới đáy bản đồ (như archive/streamlit_dashboard/dashboard_map.png), --crop page lấy cả trang.
--tooltip rê chuột trên bản đồ của view cuối cho tới khi hiện tooltip và in nội dung (kiểm lớp chấm còn pickable).

  pip install playwright pillow && playwright install --with-deps chromium     # một lần (không có trong requirements.txt)
  streamlit run archive/streamlit_dashboard/dashboard.py --server.port 8501 --server.headless true  # dashboard phải đang chạy
  python archive/streamlit_dashboard/dashboard_screenshot.py --view "issue=2026-09-29&lead=1" --view "issue=2026-09-05&lead=1" \\
      --crop map --tooltip --out archive/streamlit_dashboard/dashboard_map.png
  python archive/streamlit_dashboard/dashboard_screenshot.py --view "issue=2026-09-23&lead=6" --crop page --out logs/lead6.png
"""
import argparse
import io
import sys
import time
from pathlib import Path

from PIL import Image
from playwright.sync_api import Page, sync_playwright

CHROMIUM_ARGS = ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"]


def box(page: Page, selector: str) -> dict[str, float]:
    b = page.locator(selector).first.bounding_box()
    if b is None:
        raise RuntimeError(f"không thấy phần tử {selector!r} trên trang")
    return {"x": b["x"], "y": b["y"], "width": b["width"], "height": b["height"]}


def grab(page: Page, url: str, out: Path, crop: str, wait_s: float) -> dict[str, float]:
    page.goto(url, wait_until="load", timeout=120_000)        # Streamlit giữ websocket: không bao giờ "networkidle"
    page.wait_for_selector("canvas", timeout=120_000)
    time.sleep(wait_s)                                          # chờ deck.gl và nền bản đồ vẽ xong
    cv = box(page, "canvas")
    if crop == "map":
        top = box(page, "text=trung bình toàn đảo")["y"] - 8
        page.screenshot(path=str(out), clip={"x": cv["x"] - 8, "y": top, "width": cv["width"] + 16,
                                             "height": cv["y"] + cv["height"] - top + 8})
    else:
        page.screenshot(path=str(out), full_page=True)
    return cv


def find_tooltip(page: Page, cv: dict[str, float]) -> str | None:
    for fy in range(35, 76, 1):
        for fx in range(35, 66, 1):
            page.mouse.move(cv["x"] + cv["width"] * fx / 100, cv["y"] + cv["height"] * fy / 100)
            time.sleep(0.03)
            tip = page.locator(".deck-tooltip")
            if tip.count() and tip.first.is_visible():
                text = tip.first.inner_text().strip()
                if text:
                    return text
    return None


def main() -> None:
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--url", default="http://localhost:8501/")
    ap.add_argument("--view", action="append", default=[], help="query, vd 'issue=2026-09-29&lead=1' (lặp được)")
    ap.add_argument("--crop", choices=["map", "page"], default="map")
    ap.add_argument("--width", type=int, default=1250)
    ap.add_argument("--height", type=int, default=1300)
    ap.add_argument("--wait", type=float, default=7.0, help="giây chờ bản đồ vẽ xong")
    ap.add_argument("--tooltip", action="store_true")
    ap.add_argument("--out", required=True, type=Path)
    args = ap.parse_args()
    views = args.view or [""]
    args.out.parent.mkdir(parents=True, exist_ok=True)
    parts = [args.out] if len(views) == 1 else [args.out.with_name(f"{args.out.stem}_{k}.png") for k in range(len(views))]
    with sync_playwright() as p:
        browser = p.chromium.launch(args=CHROMIUM_ARGS)
        page = browser.new_page(viewport={"width": args.width, "height": args.height})
        cv = {}
        for v, out in zip(views, parts):
            url = args.url.rstrip("/") + "/" + (f"?{v}" if v else "")
            cv = grab(page, url, out, args.crop, args.wait)
            print("đã chụp", url, "→", out)
        if args.tooltip:
            tip = find_tooltip(page, cv)
            print("tooltip:", repr(tip) if tip else "KHÔNG hiện tooltip")
        browser.close()
    if len(parts) > 1:
        imgs = [Image.open(f) for f in parts]
        gap = 24
        canvas = Image.new("RGB", (sum(i.width for i in imgs) + gap * (len(imgs) - 1), max(i.height for i in imgs)), "white")
        x = 0
        for im in imgs:
            canvas.paste(im, (x, 0))
            x += im.width + gap
        canvas.save(args.out, optimize=True)
        for f in parts:
            f.unlink()
        print("đã ghép", len(imgs), "ảnh →", args.out, canvas.size)


if __name__ == "__main__":
    main()
