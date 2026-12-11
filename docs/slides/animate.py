"""Thêm chuyển trang và hiệu ứng xuất hiện cho rainline_slides.pptx bằng PowerPoint (COM, chỉ chạy trên Windows có Office).

Quy tắc:
- Slide mở chương / tiêu đề (layout "Chuong", "Toi"): chuyển trang Push, không có hiệu ứng trong slide.
- Slide nội dung: chuyển trang Fade. Các khối xuất hiện lần lượt (After Previous), mỗi khối gồm hình nền và mọi
  thứ nằm bên trong nó (icon, chữ). Biểu đồ: Wipe từ dưới lên. Ô "QUYẾT ĐỊNH": hiện khi bấm chuột, hiệu ứng Zoom.
- Không động vào tiêu đề, chân trang, huy hiệu góc phải.
Chạy: python animate.py <file.pptx>  (ghi đè file)
"""
import sys
from pathlib import Path

import win32com.client as win32

# hằng số Office
FADE, WIPE, ZOOM = 10, 22, 23
ON_CLICK, WITH_PREV, AFTER_PREV = 1, 2, 3
DIR_UP = 1
PP_FADE_SMOOTH = 3849
PP_PUSH_UP = 3850          # Push (from bottom); nếu bản Office không nhận thì dùng Fade
IN = 72.0


def box(sh):
    return sh.Left / IN, sh.Top / IN, sh.Width / IN, sh.Height / IN


def inside(inner, outer, tol=0.05):
    x, y, w, h = inner
    cx, cy = x + w / 2, y + h / 2
    X, Y, Wd, Hd = outer
    return X - tol <= cx <= X + Wd + tol and Y - tol <= cy <= Y + Hd + tol


def skip(sh):
    x, y, w, h = box(sh)
    if sh.Type == 14:                    # placeholder (tiêu đề)
        return True
    if y > 6.85:                         # chân trang, số trang
        return True
    if y < 1.35 and x > 11.4:            # huy hiệu icon góc phải
        return True
    return False


def transition(slide, effect, dur):
    t = slide.SlideShowTransition
    try:
        t.EntryEffect = effect
    except Exception:
        t.EntryEffect = PP_FADE_SMOOTH
    t.Duration = dur


def animate_slide(slide):
    seq = slide.TimeLine.MainSequence
    while seq.Count:
        seq.Item(1).Delete()
    groups = []                          # [anchor, [members], bbox]
    for sh in slide.Shapes:
        if skip(sh):
            continue
        b = box(sh)
        is_line = sh.Type == 9 or b[3] < 0.02 or b[2] < 0.02
        if groups and (is_line or inside(b, groups[-1][2]) or b[2] * b[3] < 0.12):
            groups[-1][1].append(sh)     # nằm trong khối trước / mũi tên / chấm nhỏ → đi cùng
            continue
        groups.append([sh, [], b])
    for anchor, members, _ in groups:
        name = anchor.Name or ""
        decision = name.startswith("quyet dinh")
        chart = bool(getattr(anchor, "HasChart", 0))
        effect = ZOOM if decision else (WIPE if chart else FADE)
        trig = ON_CLICK if decision else AFTER_PREV
        e = seq.AddEffect(anchor, effect, 0, trig)
        e.Timing.Duration = 0.5 if (decision or chart) else 0.35
        if chart:
            try:
                e.EffectParameters.Direction = DIR_UP
            except Exception:
                pass
        for m in members:
            em = seq.AddEffect(m, FADE if not decision else ZOOM, 0, WITH_PREV)
            em.Timing.Duration = e.Timing.Duration
    return len(groups)


def main(path):
    app = win32.Dispatch("PowerPoint.Application")
    pres = app.Presentations.Open(str(Path(path).resolve()), False, False, False)
    try:
        for slide in pres.Slides:
            layout = slide.CustomLayout.Name
            if layout in ("Chuong", "Toi"):
                transition(slide, PP_PUSH_UP, 0.8)
                continue
            transition(slide, PP_FADE_SMOOTH, 0.5)
            g = animate_slide(slide)
            print(f"slide {slide.SlideIndex}: {g} nhóm")
        pres.Save()
    finally:
        pres.Close()


if __name__ == "__main__":
    main(sys.argv[1])
