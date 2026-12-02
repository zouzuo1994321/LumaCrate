# -*- coding: utf-8 -*-
"""出预览图：docs/preview/v212_scroll.png —— 用真机三张截图讲「位置记忆」。

① 滚到列表中部 → ② 双击进详情 → ③ 按「←」返回，回到原来那一屏。
底部给出判据数据（表格文字区原分辨率 MAD），不做任何美化修饰。
"""
import os

from PIL import Image, ImageDraw, ImageFont

ROOT = r"E:\【01】自研软件\【26-19】本地影视中心"
SHOT = os.path.join(ROOT, "dev", "screenshots")
OUT = os.path.join(ROOT, "docs", "preview", "v212_scroll.png")

BG = (11, 11, 15)
FG = (236, 236, 240)
DIM = (138, 138, 150)
ACCENT = (245, 182, 66)

PANELS = [
    ("a", "① 滚到列表中部", 0, "首行 CAWB-073（第 90 行）"),
    ("d", "② 双击进详情", 1, "导航压入一层"),
    ("b", "③ 按「←」返回", 2, "首行仍是 CAWB-073（MAD 2.4）"),
]

PW = 600
GAP = 26
PAD = 28
TITLE_H = 46
PANEL_CAP = 60          # 面板下方：标题 + 一行小字
BOTTOM_TOP = 26         # 面板与底部说明之间的留白
LINE_H = 24
BOTTOM_LINES = 3


def font(size, bold=False):
    for f in ((r"C:/Windows/Fonts/msyhbd.ttc" if bold else r"C:/Windows/Fonts/msyh.ttc"),
              r"C:/Windows/Fonts/msyh.ttc"):
        if os.path.exists(f):
            try:
                return ImageFont.truetype(f, size)
            except Exception:
                continue
    return ImageFont.load_default()


f_title = font(21, True)
f_tag = font(20, True)
f_small = font(15)
f_cap = font(16)


def load(tag):
    return Image.open(os.path.join(SHOT, "v212_live_%s.png" % tag)).convert("RGB")


imgs = [(load(t), cap) for t, _lab, _i, cap in PANELS]
ph = int(imgs[0][0].height * PW / float(imgs[0][0].width))
W = PAD * 2 + PW * 3 + GAP * 2
H = PAD + TITLE_H + ph + PANEL_CAP + BOTTOM_TOP + LINE_H * BOTTOM_LINES + PAD

canvas = Image.new("RGB", (W, H), BG)
d = ImageDraw.Draw(canvas)
d.text((PAD, PAD - 6), "流明盒 v2.1.2 · 浏览位置记忆（真机验收 Build 2611300144）",
       font=f_title, fill=FG)

y0 = PAD + TITLE_H
for i, ((img, cap), (_t, label, _idx, _c)) in enumerate(zip(imgs, PANELS)):
    x = PAD + i * (PW + GAP)
    thumb = img.resize((PW, ph), Image.LANCZOS)
    canvas.paste(thumb, (x, y0))
    d.rectangle([x, y0, x + PW - 1, y0 + ph - 1], outline=(54, 54, 64))
    d.text((x + 2, y0 + ph + 8), label, font=f_tag, fill=ACCENT)
    d.text((x + 2, y0 + ph + 32), cap, font=f_small, fill=DIM)

# 连接箭头
for i in range(2):
    ax = PAD + PW + i * (PW + GAP) + (GAP - 12) // 2
    d.text((ax, y0 + ph // 2 - 14), "→", font=font(22, True), fill=(150, 150, 166))

MAD_LINE = ("判据：只裁表格文字区、原分辨率平均绝对差 —— 返回后 vs 离开前 2.4；"
            "vs 首屏 12.1；vs 详情页 47.8（≤4 视为同一屏）")
HINT = ("覆盖影片墙 / 首页列表 / 演员库 / 导演库 / 合集 / 最近播放：位置按导航条目记，"
        "前进后退各自独立；滚回顶部（0）不占槽位。")
Y = y0 + ph + PANEL_CAP + BOTTOM_TOP
d.text((PAD, Y), MAD_LINE, font=f_cap, fill=(198, 198, 210))
d.text((PAD, Y + LINE_H), HINT, font=f_cap, fill=DIM)
d.text((PAD, Y + LINE_H * 2),
       "另修：海报按目标尺寸解码 + 图片缓存改 LRU + 单次渲染按行封顶 → 快滚不再「一顿一跳」。",
       font=f_cap, fill=DIM)

os.makedirs(os.path.dirname(OUT), exist_ok=True)
canvas.save(OUT)
print("saved:", OUT, canvas.size)
