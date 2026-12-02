# -*- coding: utf-8 -*-
"""出 v2.1.1 的说明图 `docs/preview/v211_search_paging.png`。

这一版没有界面视觉改动（只是搜索结果页从「500 条内存切片」换成「真 SQL 分页」），
所以不出截图对照，而是把**取证链路**画成一张图：
关键词真实命中多少 → 旧实现为什么停在第 500 条 → 用户看到的最后一张为什么正好是 DLDSS-484。

纯 PIL 绘制（不走 Qt 的 `grab()`，避免透明底图被 `convert("RGB")` 显示成纯白）。
数据全部来自 dev/_scratch/probe_search_limit.py 与 probe_search_paging.py 的实测。
"""
import os

from PIL import Image, ImageDraw, ImageFont

ROOT = r"E:\【01】自研软件\【26-19】本地影视中心"
OUT = os.path.join(ROOT, "docs", "preview", "v211_search_paging.png")

W, H = 1320, 736
PAD = 46
BG = (16, 16, 20)
CARD = (24, 24, 27)
LINE = (48, 48, 54)
TXT = (237, 237, 238)
DIM = (150, 150, 158)
ACCENT = (228, 88, 124)
GOLD = (232, 189, 110)
RED = (232, 106, 106)
GREEN = (126, 200, 140)
BLUE = (96, 168, 246)


def font(size, bold=False):
    f = r"C:\Windows\Fonts\msyhbd.ttc" if bold else r"C:\Windows\Fonts\msyh.ttc"
    if not os.path.exists(f):
        f = r"C:\Windows\Fonts\msyh.ttc"
    return ImageFont.truetype(f, size)


F_TITLE = font(34, True)
F_H2 = font(21, True)
F_BODY = font(17)
F_SMALL = font(15)
F_NUM = font(30, True)
F_MONO = font(16)
F_BIG = font(40, True)

img = Image.new("RGB", (W, H), BG)
d = ImageDraw.Draw(img)

d.text((PAD, PAD - 10), "流明盒 v2.1.1 · 搜索不再只给 500 条", font=F_TITLE, fill=TXT)
d.text((PAD, PAD + 34),
       "「搜索 パンスト 只到 DLDSS，感觉没搜完」—— 查实：有两层上限，本版一起拆掉。",
       font=F_BODY, fill=DIM)

# ---------- 左卡片：关键词真实命中 ----------
CX, CY, CW, CH = PAD, 150, 588, 330
d.rounded_rectangle([CX, CY, CX + CW, CY + CH], 14, fill=CARD, outline=LINE)
d.text((CX + 26, CY + 20), "关键词「パンスト」的真实命中（只读真实库 51,515 行）", font=F_H2, fill=TXT)

ROWS = [
    ("title（片名）", "1067", DIM),
    ("plot（简介）", "1356", DIM),
    ("tags（标签，被搜到过）", "1793", DIM),
    ("genres（风格）", "1793", DIM),
]
y = CY + 62
d.text((CX + 26, y), "单列命中", font=F_SMALL, fill=DIM)
d.text((CX + 470, y), "条", font=F_SMALL, fill=DIM)
y += 26
d.line([CX + 22, y, CX + CW - 22, y], fill=LINE)
y += 12
for label, val, col in ROWS:
    d.text((CX + 26, y), label, font=F_BODY, fill=TXT)
    d.text((CX + 458, y), val, font=F_MONO, fill=col)
    y += 30

d.line([CX + 22, y, CX + CW - 22, y], fill=LINE)
y += 14
d.text((CX + 26, y), "title|plot|tags 并集", font=F_BODY, fill=TXT)
d.text((CX + 442, y), "2381", font=F_MONO, fill=GOLD)
y += 30
d.text((CX + 26, y), "其中顶层条目（parent_id IS NULL）", font=F_BODY, fill=TXT)
d.text((CX + 442, y), "2339", font=F_MONO, fill=GOLD)

# ---------- 右卡片：旧 vs 新 ----------
RX = CX + CW + 26
RW = W - RX - PAD
d.rounded_rectangle([RX, CY, RX + RW, CY + CH], 14, fill=CARD, outline=LINE)
d.text((RX + 26, CY + 20), "界面实际显示", font=F_H2, fill=TXT)

d.text((RX + 26, CY + 62), "旧 · v2.1.0", font=F_SMALL, fill=DIM)
d.text((RX + 26, CY + 82), "500", font=F_BIG, fill=RED)
d.text((RX + 120, CY + 96), "条（search_media 默认 limit）", font=F_SMALL, fill=DIM)

d.text((RX + 26, CY + 138), "新 · v2.1.1", font=F_SMALL, fill=DIM)
d.text((RX + 26, CY + 158), "2339", font=F_BIG, fill=GREEN)
d.text((RX + 148, CY + 172), "条（SQL 分页取全 + 滚到底续载）", font=F_SMALL, fill=DIM)

d.line([RX + 22, CY + 218, RX + RW - 22, CY + 218], fill=LINE)
d.text((RX + 26, CY + 232), "你滚到底看到的最后一张", font=F_SMALL, fill=DIM)
d.text((RX + 26, CY + 254), "DLDSS-484", font=F_MONO, fill=RED)
d.text((RX + 190, CY + 254), "= 第 500 行（不是最后一行）", font=F_SMALL, fill=DIM)
d.text((RX + 26, CY + 282), "改后末条", font=F_SMALL, fill=DIM)
d.text((RX + 106, CY + 282), "ZOZO-245", font=F_MONO, fill=GREEN)

# ---------- 底部：根因两行 ----------
BY = CY + CH + 24
BH = H - BY - PAD
d.rounded_rectangle([PAD, BY, W - PAD, BY + BH], 14, fill=CARD, outline=LINE)
d.text((PAD + 26, BY + 18), "两层上限", font=F_H2, fill=ACCENT)
lines = [
    "① 查询层：_do_search() 调 db.search_media(kw, person=…, top_only=True) 不传 limit → 吃默认 limit=500。",
    "② 渲染层：500 条一次性塞进 LazyGrid（len(items) 当总数）→ 没有 SQL 分页、没有「还有更多」，滚动条真的到底了。",
    "修法：搜索页复用影片墙那条真分页链路（offset/limit 下推 SQL + count_media 真总数 + 滚到底自动续载），",
    "　　　标题直接写「（2339 部）」，并在搜索页调排序时 persist=False —— 不污染影片墙自己的排序偏好。",
]
y = BY + 52
for i, t in enumerate(lines):
    col = TXT if i < 2 else BLUE
    d.text((PAD + 26, y), t, font=F_SMALL, fill=col)
    y += 26

img.save(OUT, quality=95)
print("saved", OUT, img.size)
