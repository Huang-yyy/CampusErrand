# -*- coding: utf-8 -*-
"""deck_kit.py — reusable python-pptx helpers for course/project decks.

Copy next to your build script, `from deck_kit import *`, then build slides.
16:9 canvas, navy header bar with a thin accent rule, cards with a left accent
stripe, zebra tables, screenshot insert with caption.
"""
import os

from pptx import Presentation
from pptx.util import Inches, Pt
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
from pptx.enum.shapes import MSO_SHAPE
from pptx.oxml.ns import qn

# 中文统一走微软雅黑,西文仍用各调用点指定的字体(混排时英文不被拉宽)。
EA_FONT = "Microsoft YaHei"


def _set_ea(run):
    rPr = run._r.get_or_add_rPr()
    ea = rPr.find(qn("a:ea"))
    if ea is None:
        ea = rPr.makeelement(qn("a:ea"), {})
        rPr.append(ea)
    ea.set("typeface", EA_FONT)

NAVY = RGBColor(0x0E, 0x2A, 0x5C)
BLUE = RGBColor(0x1A, 0x4F, 0xB0)
LIGHT = RGBColor(0xE8, 0xEF, 0xF9)
ORANGE = RGBColor(0xF2, 0x7A, 0x1B)
WHITE = RGBColor(0xFF, 0xFF, 0xFF)
GRAY = RGBColor(0x5A, 0x6B, 0x82)
DARK = RGBColor(0x1A, 0x22, 0x2E)


def new_deck():
    """16:9 deck, blank layout only — every slide is laid out by hand."""
    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)
    return prs, prs.slide_layouts[6]


def rect(slide, x, y, w, h, color, line=None):
    sh = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, x, y, w, h)
    sh.fill.solid()
    sh.fill.fore_color.rgb = color
    if line is None:
        sh.line.fill.background()
    else:
        sh.line.color.rgb = line
        sh.line.width = Pt(1)
    sh.shadow.inherit = False
    return sh


def txt(slide, x, y, w, h, text, size=18, bold=False, color=DARK,
        align=PP_ALIGN.LEFT, font="Calibri", anchor=MSO_ANCHOR.TOP,
        spacing=1.0, italic=False):
    """Multi-line textbox. Keep italic/spacing/anchor as real kwargs so a call
    site never raises TypeError partway through a build."""
    tb = slide.shapes.add_textbox(x, y, w, h)
    tf = tb.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = anchor
    for i, ln in enumerate(str(text).split("\n")):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = align
        p.line_spacing = spacing
        r = p.add_run()
        r.text = ln
        r.font.size = Pt(size)
        r.font.bold = bold
        r.font.italic = italic
        r.font.color.rgb = color
        r.font.name = font
        _set_ea(r)
    return tb


def header(slide, title, subtitle=None, num=None, W=None):
    W = W or Inches(13.333)
    rect(slide, 0, 0, W, Inches(0.95), NAVY)
    rect(slide, 0, Inches(0.95), W, Inches(0.06), ORANGE)
    txt(slide, Inches(0.55), Inches(0.18), Inches(10.5), Inches(0.6),
        title, size=26, bold=True, color=WHITE)
    if subtitle:
        txt(slide, Inches(0.55), Inches(1.25), Inches(11), Inches(0.45),
            subtitle, size=13, color=GRAY)
    if num:
        txt(slide, W - Inches(1.3), Inches(0.28), Inches(0.9), Inches(0.4),
            str(num), size=14, bold=True, color=ORANGE, align=PP_ALIGN.RIGHT)


def card(slide, x, y, w, h, title, body, tcolor=BLUE, bsize=13):
    rect(slide, x, y, w, h, LIGHT)
    rect(slide, x, y, Inches(0.08), h, tcolor)
    txt(slide, x + Inches(0.28), y + Inches(0.18), w - Inches(0.45), Inches(0.4),
        title, size=15, bold=True, color=tcolor)
    txt(slide, x + Inches(0.28), y + Inches(0.72), w - Inches(0.45), h - Inches(0.9),
        body, size=bsize, color=DARK, spacing=1.15)


def bullets(slide, x, y, w, items, size=17, gap=0.52, color=DARK, marker="\u2022"):
    for i, it in enumerate(items):
        txt(slide, x, y + Inches(gap * i), w, Inches(gap),
            f"{marker}  {it}", size=size, color=color)


def table(slide, rows, x, y, w, col_w=None, size=11, row_h=0.35):
    """rows: list of equal-length sequences; header row bold, zebra striped.
    Zebra uses enumerate, never list.index() — repeated rows break index()."""
    nrow, ncol = len(rows), len(rows[0])
    for r, row in enumerate(rows):
        if len(row) != ncol:
            raise ValueError(f"row {r} has {len(row)} cells, expected {ncol}")
        rect(slide, x, y + Inches(row_h * r), w, Inches(row_h),
             NAVY if r == 0 else (LIGHT if r % 2 == 0 else WHITE))
        cx = x
        for c, cell in enumerate(row):
            cw = Inches(col_w[c]) if col_w else w / ncol
            txt(slide, cx + Inches(0.1), y + Inches(row_h * r) + Inches(0.03),
                cw - Inches(0.15), Inches(row_h - 0.05), str(cell), size=size,
                bold=(r == 0), color=WHITE if r == 0 else DARK)
            cx += cw


def picture(slide, path, x, y, width=None, height=None, caption=None):
    """Insert a screenshot; caption sits under it in small gray."""
    if not path or not os.path.exists(path):
        txt(slide, x, y, Inches(4), Inches(0.4), f"[missing: {path}]", size=9, color=ORANGE)
        return None
    kw = {}
    if width:
        kw["width"] = width
    if height:
        kw["height"] = height
    pic = slide.shapes.add_picture(path, x, y, **kw)
    if caption:
        txt(slide, x, y + pic.height + Inches(0.06), pic.width, Inches(0.35),
            caption, size=9, color=GRAY)
    return pic


# ---- inside browser_exec: region crops of the running app ----
SHOT_SNIPPET = '''
import base64, os
out = r"C:\\Users\\<user>\\Downloads\\_ppt_shots"
os.makedirs(out, exist_ok=True)
metrics = cdp("Page.getLayoutMetrics")
cs = metrics["cssContentSize"]
print("page size", cs["width"], cs["height"])   # full page is often 3000-5000px tall: too tall for a slide

def shot(name, y, h, w=None, scale=1.6):
    w = w or int(cs["width"])
    res = cdp("Page.captureScreenshot", format="png", captureBeyondViewport=True,
              clip={"x": 0, "y": y, "width": w, "height": h, "scale": scale})
    p = os.path.join(out, name)
    open(p, "wb").write(base64.b64decode(res["data"]))
    print("saved", name)

shot("form.png", 60, 700)      # input / detail area
shot("list.png", 790, 760)     # main list or board
'''

# ---- PowerPoint COM: pptx -> pdf (run via powershell) ----
PDF_SNIPPET = r'''
$ErrorActionPreference='Stop'
$ppt = New-Object -ComObject PowerPoint.Application
$pres = $ppt.Presentations.Open('<abs .pptx>', $true, $false, $false)
$pres.SaveAs('<abs .pdf>', 32)   # 32 = ppSaveAsPDF
$pres.Close(); $ppt.Quit()
Write-Output 'PDF OK'
'''
