# -*- coding: utf-8 -*-
"""把三张状态卡片截图纵向拼成一张「订单生命周期」证据图。"""
import os
from PIL import Image, ImageDraw, ImageFont

BASE = os.path.dirname(os.path.abspath(__file__))
SHOTS = os.path.join(BASE, "pre2_evidence", "shots")

STEPS = [
    ("card_open.png", "① 待接 open · 悬赏等待顺路同学接单"),
    ("card_accepted.png", "② 进行中 accepted · 取件码仅对绑定跑腿员可见"),
    ("card_delivered.png", "③ 已完成 delivered · 悬赏自动结算给接单者"),
]

FONT = "C:/Windows/Fonts/msyh.ttc"
font_label = ImageFont.truetype(FONT, 30)
font_badge = ImageFont.truetype(FONT, 26)

GAP = 28
PAD_TOP = 24
LABEL_H = 56
SIDE = 24

imgs = [Image.open(os.path.join(SHOTS, f)).convert("RGB") for f, _ in STEPS]
width = max(i.width for i in imgs) + SIDE * 2
total_h = PAD_TOP + sum(i.height + LABEL_H for i in imgs) + GAP * (len(imgs) - 1) + PAD_TOP

canvas = Image.new("RGB", (width, total_h), (245, 247, 250))
draw = ImageDraw.Draw(canvas)

y = PAD_TOP
for img, (_, label) in zip(imgs, STEPS):
    # 状态标签条
    draw.rounded_rectangle([SIDE, y, width - SIDE, y + LABEL_H - 8], radius=10,
                           fill=(26, 79, 176))
    draw.text((SIDE + 18, y + 8), label, font=font_label, fill=(255, 255, 255))
    y += LABEL_H
    canvas.paste(img, (SIDE, y))
    y += img.height + GAP

out = os.path.join(SHOTS, "03_lifecycle.png")
canvas.save(out)
print("saved", out, canvas.size)
