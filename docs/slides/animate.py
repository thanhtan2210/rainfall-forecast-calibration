"""Chuyển trang, animation kiểu "Executive Callout" và Morph làm nổi thẻ cho rainline_slides.pptx (PowerPoint COM, Windows).

Quy tắc (mọi hiệu ứng ≤ 0,5 s, không âm thanh, không làm mờ sau khi hiện):
- Slide tiêu đề / mở chương (layout "Toi", "Chuong"): chuyển trang Push từ dưới lên 0,75 s; không animation trong slide.
- Slide nội dung: chuyển trang Fade 0,5 s. Mỗi khối (thẻ + mọi thứ nằm trong nó) Float In (Float Up) 0,40 s,
  Smooth end 0,2 s, Start = With Previous, delay so le 0,12 s → cả slide trồi lên một nhịp, không cần bấm.
  Biểu đồ: Wipe từ dưới 0,45 s. Ô QUYẾT ĐỊNH: Fade 0,35 s, Start = On Click.
- Slide có đúng 3 thẻ lớn ngang hàng: gom mỗi thẻ thành nhóm "!!CardN", thêm 3 bản sao; mỗi bản sao phóng to một
  thẻ 110 %, làm mờ hai thẻ còn lại 50 %, chuyển bằng Morph (theo đối tượng) 0,75 s.
Chạy: python animate.py <file.pptx>  (ghi đè file)
"""
import sys
from pathlib import Path

import win32com.client as win32

# Mã đã dò trên chính bản PowerPoint này (đọc lại XML): 39 → presetID 42 "Float In"; 3855 → push dir="u"; 3954 → p159:morph byObject
FLOAT_IN, FADE, WIPE = 39, 10, 22
ON_CLICK, WITH_PREV = 1, 2
DIR_UP = 1
TR_FADE, TR_PUSH_UP, TR_MORPH = 3849, 3855, 3954
SCALE_FROM_MIDDLE = 1
IN = 72.0
STAGGER = 0.12


def box(sh):
    return sh.Left / IN, sh.Top / IN, sh.Width / IN, sh.Height / IN


def inside(inner, outer, tol=0.05):
    x, y, w, h = inner
    cx, cy = x + w / 2, y + h / 2
    X, Y, Wd, Hd = outer
    return X - tol <= cx <= X + Wd + tol and Y - tol <= cy <= Y + Hd + tol


def skip(sh):
    x, y, w, h = box(sh)
    return sh.Type == 14 or y > 6.85 or (y < 1.35 and x > 11.4)   # tiêu đề, chân trang, huy hiệu góc


def groups_of(slide):
    """[(chỉ số anchor, [chỉ số thành viên], bbox)] theo thứ tự z."""
    out = []
    for i in range(1, slide.Shapes.Count + 1):
        sh = slide.Shapes(i)
        if skip(sh):
            continue
        b = box(sh)
        small = sh.Type == 9 or b[3] < 0.02 or b[2] < 0.02 or b[2] * b[3] < 0.12
        if out and (small or inside(b, out[-1][2])):
            out[-1][1].append(i)
            continue
        out.append((i, [], b))
    return out


def three_cards(slide):
    """Ba thẻ lớn ngang hàng (cùng top, cùng chiều cao, cao ≥ 1,8")."""
    gs = [g for g in groups_of(slide) if slide.Shapes(g[0]).Name.startswith("the ")]
    rows = {}
    for g in gs:
        x, y, w, h = g[2]
        if h >= 1.8:
            rows.setdefault((round(y, 1), round(h, 1)), []).append(g)
    for row in rows.values():
        if len(row) == 3:
            return sorted(row, key=lambda g: g[2][0])
    return None


def set_transition(slide, effect, dur):
    t = slide.SlideShowTransition
    t.EntryEffect = effect
    t.Duration = dur


def clear(slide):
    seq = slide.TimeLine.MainSequence
    while seq.Count:
        seq.Item(1).Delete()


def animate(slide):
    clear(slide)
    seq = slide.TimeLine.MainSequence
    k = 0
    for anchor_i, members, _ in groups_of(slide):
        anchor = slide.Shapes(anchor_i)
        decision = anchor.Name.startswith("quyet dinh")
        chart = bool(getattr(anchor, "HasChart", 0))
        if decision:
            effect, trig, dur, delay = FADE, ON_CLICK, 0.35, 0.0
        else:
            effect, trig, dur, delay = (WIPE if chart else FLOAT_IN), WITH_PREV, (0.45 if chart else 0.40), k * STAGGER
            k += 1
        e = seq.AddEffect(anchor, effect, 0, trig)
        t = e.Timing
        t.Duration, t.TriggerDelayTime = dur, delay
        t.Decelerate = 0.2 / dur if effect != FADE else 0       # Smooth end 0,2 s
        if chart:
            e.EffectParameters.Direction = DIR_UP
        for m in members:
            em = seq.AddEffect(slide.Shapes(m), effect, 0, WITH_PREV)
            em.Timing.Duration, em.Timing.TriggerDelayTime = dur, delay
            em.Timing.Decelerate = t.Decelerate
            if chart:
                em.EffectParameters.Direction = DIR_UP
        # lần bấm kế tiếp sau ô Quyết định lại chạy theo nhịp mới
        if decision:
            k = 0
    return k


def fade_group(g, amount):
    items = g.GroupItems
    for j in range(1, items.Count + 1):
        it = items.Item(j)
        try:
            if it.Fill.Visible:
                it.Fill.Transparency = amount
            if it.Line.Visible:
                it.Line.Transparency = amount
            it.Shadow.Visible = False
        except Exception:
            pass
        try:
            if it.HasTextFrame and it.TextFrame2.HasText:
                it.TextFrame2.TextRange.Font.Fill.Transparency = amount
        except Exception:
            pass


def morph_focus(pres, slide):
    cards = three_cards(slide)
    if not cards:
        return 0
    # gom từng thẻ thành một nhóm có tên cố định (Morph ghép theo tên "!!")
    idx_sets = [[a] + m for a, m, _ in cards]
    names = []
    for n, idxs in enumerate(idx_sets, 1):
        for i in idxs:
            slide.Shapes(i).Name = f"tmp_{n}_{i}"
        names.append([f"tmp_{n}_{i}" for i in idxs])
    for n, nm in enumerate(names, 1):
        grp = slide.Shapes.Range(nm).Group()
        grp.Name = f"!!Card{n}"
    animate(slide)
    pos = slide.SlideIndex
    for focus in (1, 2, 3):
        dup = slide.Duplicate().Item(1)
        dup.MoveTo(pos + focus)
        clear(dup)
        set_transition(dup, TR_MORPH, 0.75)
        for n in (1, 2, 3):
            g = dup.Shapes(f"!!Card{n}")
            if n == focus:
                k = 1.1 if g.Height / IN < 3 else 1.05      # thẻ cao: phóng ít hơn để không tràn chân trang
                g.ScaleWidth(k, 0, SCALE_FROM_MIDDLE)
                g.ScaleHeight(k, 0, SCALE_FROM_MIDDLE)
            else:
                fade_group(g, 0.5)
    return 3


def main(path):
    app = win32.Dispatch("PowerPoint.Application")
    pres = app.Presentations.Open(str(Path(path).resolve()), False, False, False)
    try:
        originals = [pres.Slides(i) for i in range(1, pres.Slides.Count + 1)]
        for slide in originals:
            if slide.CustomLayout.Name in ("Chuong", "Toi"):
                clear(slide)
                set_transition(slide, TR_PUSH_UP, 0.75)
                continue
            set_transition(slide, TR_FADE, 0.5)
            added = morph_focus(pres, slide)
            if not added:
                animate(slide)
            print(f"slide {slide.SlideIndex}: {'Morph +3' if added else 'callout'}")
        pres.Save()
        print("tổng số slide:", pres.Slides.Count)
    finally:
        pres.Close()


if __name__ == "__main__":
    main(sys.argv[1])
