# -*- coding: utf-8 -*-
"""把三份讲稿 md 转成 docx:雅黑、1.5 倍行距、**加粗**转橙色加粗。"""
import glob
import os
import re
from docx import Document
from docx.shared import Pt, RGBColor
from docx.oxml.ns import qn

BASE = os.path.dirname(os.path.abspath(__file__))
OUTDIR = os.path.join(BASE, "pre2_evidence")


def add_rich(p, text):
    for i, seg in enumerate(re.split(r"\*\*(.+?)\*\*", text)):
        if not seg:
            continue
        r = p.add_run(seg)
        if i % 2 == 1:
            r.bold = True
            r.font.color.rgb = RGBColor(0xC0, 0x50, 0x00)


for md_path in sorted(glob.glob(os.path.join(OUTDIR, "script-*.md"))):
    md = open(md_path, encoding="utf-8").read()
    doc = Document()
    st = doc.styles["Normal"]
    st.font.name = "Microsoft YaHei"
    st.font.size = Pt(13)
    st.element.rPr.rFonts.set(qn("w:eastAsia"), "Microsoft YaHei")

    for raw in md.split("\n"):
        line = raw.rstrip()
        if not line.strip() or line.strip() == "---":
            continue
        if line.startswith("# "):
            h = doc.add_heading(level=0)
            add_rich(h, line[2:])
        elif line.startswith("## "):
            h = doc.add_heading(level=2)
            h.paragraph_format.space_before = Pt(14)
            add_rich(h, line[3:])
        elif line.startswith(">"):
            p = doc.add_paragraph()
            p.paragraph_format.line_spacing = 1.3
            r = p.add_run(line.lstrip("> ").strip())
            r.font.size = Pt(10.5)
            r.font.color.rgb = RGBColor(0x70, 0x70, 0x70)
            r.italic = True
        else:
            p = doc.add_paragraph()
            p.paragraph_format.line_spacing = 1.5
            p.paragraph_format.space_after = Pt(8)
            add_rich(p, line)

    out = md_path.replace(".md", ".docx")
    doc.save(out)
    print("saved", os.path.basename(out))
