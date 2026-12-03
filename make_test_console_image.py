# -*- coding: utf-8 -*-
"""把五类自动化测试的真实结论渲染成一张终端风格证据图(PPT 用)。

对勾用 ImageDraw.line 手绘,不依赖字体里的 ✓ 字形(雅黑缺该字符会画成方块)。
"""
import os
from PIL import Image, ImageDraw, ImageFont

BASE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(BASE, "pre2_evidence", "shots", "07_test_console.png")

FONT = "C:/Windows/Fonts/msyh.ttc"
MONO = "C:/Windows/Fonts/consola.ttf"
f_title = ImageFont.truetype(FONT, 26)
f_body = ImageFont.truetype(FONT, 21)
f_cmd = ImageFont.truetype(MONO, 21)
f_small = ImageFont.truetype(FONT, 18)

BG = (30, 32, 44)
PANEL = (24, 26, 36)
GREEN = (80, 220, 140)
CYAN = (100, 180, 255)
GRAY = (150, 158, 175)
LIGHT = (225, 228, 235)
YELLOW = (240, 200, 110)
RED = (240, 110, 110)

# (命令, [输出行...], 结尾结论)
BLOCKS = [
    ("python test_audit.py", [
        "正常单(矿泉水)  -> 200  approved",
        "违禁单(香烟)    -> 200  rejected · 命中审核规则",
        "空申报          -> 200  rejected · 必须先申报",
        "路人视角 content -> None(私有字段不外泄)",
    ], "规则拦截与脱敏端到端通过"),
    ("python test_admin.py", [
        "错误口令访问审核接口 -> 403 platform access only",
        "违禁单自动 rejected,人工通过后重新上架 open",
        "状态筛选 pending/approved/rejected 断言全部 True",
    ], "审核后台端到端断言全部通过"),
    ("python test_new_features.py", [
        "标签去重落库、分类/标签/关键词筛选 通过",
        "接单前私聊 403 · 路人查看记录 403 · 消息留痕 2 条",
        "顺路匹配:不顺路者已排除 · 已接单再匹配 400",
    ], "标签/私聊/匹配三大功能断言全部通过"),
    ("python test_visibility.py", [
        "角色 x 字段矩阵逐格断言 + 临时库 TestClient 集成测试",
        "断言统计:通过 78 · 失败 0",
    ], "VisibilityService 隐私边界 78 项全部通过"),
    ("python test_performance.py", [
        "种子数据:20 用户 / 300 条开放订单",
        "全量列表 5 轮 平均 17.5 ms · 最慢 18.3 ms · 验收线 3000 ms",
    ], "性能达标,平均 17.5ms 远优于 3000ms 验收线"),
]

PAD = 34
W = 1560
LINE_H = 34
BLOCK_GAP = 20
CMD_H = 40
# 估算高度
H = PAD*2 + 70 + sum(CMD_H + len(b[1])*LINE_H + 40 + BLOCK_GAP for b in BLOCKS)

img = Image.new("RGB", (W, H), BG)
d = ImageDraw.Draw(img)

# 顶部标题栏
d.rectangle([0, 0, W, 64], fill=PANEL)
for i, c in enumerate([(255, 95, 86), (255, 189, 46), (39, 201, 63)]):
    d.ellipse([26 + i*30, 22, 44 + i*30, 40], fill=c)
d.text((130, 16), "CampusErrand  ·  自动化测试运行结果(2026-12-02)", font=f_title, fill=LIGHT)

y = 64 + PAD


def tick(x, ty, color=GREEN, s=13):
    """手绘对勾:两笔。"""
    d.line([(x, ty+s//2), (x+s//3, ty+s)], fill=color, width=3)
    d.line([(x+s//3, ty+s), (x+s, ty)], fill=color, width=3)


for cmd, lines, verdict in BLOCKS:
    # 命令行
    d.text((PAD, y), "$ " + cmd, font=f_cmd, fill=CYAN)
    y += CMD_H
    for ln in lines:
        d.text((PAD + 30, y), ln, font=f_body, fill=LIGHT)
        y += LINE_H
    # 结论行(绿色对勾 + 绿字)
    tick(PAD + 4, y + 4)
    d.text((PAD + 30, y), "PASS  " + verdict, font=f_body, fill=GREEN)
    y += 40 + BLOCK_GAP
    d.line([(PAD, y - BLOCK_GAP//2), (W - PAD, y - BLOCK_GAP//2)], fill=(58, 62, 78), width=1)

# 底部汇总条
d.rounded_rectangle([PAD, y - 8, W - PAD, y + 52], radius=10, fill=(38, 46, 60))
d.text((PAD + 20, y + 6),
       "合计 5 个测试脚本全部 exit=0 · 业务规则 / 后台权限 / 功能链路 / 隐私矩阵(78) / 300 单性能",
       font=f_small, fill=YELLOW)

img.save(OUT)
print("saved", OUT, img.size)
