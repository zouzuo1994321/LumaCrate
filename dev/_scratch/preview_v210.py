# -*- coding: utf-8 -*-
"""出 v2.1.0 的说明图 `docs/preview/v210_scan_speed.png`。

这一版没有界面改动，所以不出截图对照，而是把「扫描一条片子到底发了几次磁盘调用」
画成账单对比 —— 数据全部来自 `dev/_scratch/probe_routea_real.py` 的实测。

纯 PIL 绘制（不走 Qt 的 `grab()`，避免透明底图被 `convert("RGB")` 显示成纯白）。
"""
import os

from PIL import Image, ImageDraw, ImageFont

ROOT = r"E:\【01】自研软件\【26-19】本地影视中心"
OUT = os.path.join(ROOT, "docs", "preview", "v210_scan_speed.png")

W, H = 1320, 780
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

img = Image.new("RGB", (W, H), BG)
d = ImageDraw.Draw(img)

d.text((PAD, PAD - 10), "流明盒 v2.1.0 · 扫描提速（路线 A）", font=F_TITLE, fill=TXT)
d.text((PAD, PAD + 34),
       "一条「没变」的片子，旧版要发 24 次磁盘调用；现在 1 次。库里 51,444 条。",
       font=F_BODY, fill=DIM)

# ---------- 左卡片：单条片子的账单 ----------
CX, CY, CW, CH = PAD, 150, 600, 386
d.rounded_rectangle([CX, CY, CX + CW, CY + CH], 14, fill=CARD, outline=LINE)

d.text((CX + 26, CY + 20), "每条片子的磁盘往返（实测）", font=F_H2, fill=TXT)

ROWS = [
    ("os.scandir（每目录一次）", 1, 1, True),
    ("os.stat（重复取同一份元数据）", 0, 4, False),
    ("getsize / getmtime", 0, 3, False),
    ("os.path.exists（找海报）", 0, 12, False),
    ("os.listdir（walk 刚枚举过）", 0, 1, False),
    ("nfo 解析里的 poster/fanart 探测", 0, 2, False),
    ("os.walk（另两遍整盘遍历）", 0, 1, False),
]
y = CY + 62
d.text((CX + 26, y), "调用点", font=F_SMALL, fill=DIM)
d.text((CX + 380, y), "旧", font=F_SMALL, fill=DIM)
d.text((CX + 460, y), "新", font=F_SMALL, fill=DIM)
y += 26
d.line([CX + 22, y, CX + CW - 22, y], fill=LINE)
y += 12
for label, new, old, keep in ROWS:
    d.text((CX + 26, y), label, font=F_BODY, fill=TXT if keep else DIM)
    d.text((CX + 392, y), str(old), font=F_MONO, fill=RED if old else DIM)
    d.text((CX + 472, y), str(new), font=F_MONO, fill=GREEN if new else DIM)
    y += 30

d.line([CX + 22, y, CX + CW - 22, y], fill=LINE)
y += 12
d.text((CX + 26, y), "合计", font=F_H2, fill=GOLD)
d.text((CX + 386, y), "24", font=F_NUM, fill=RED)
d.text((CX + 466, y), "1.0", font=F_NUM, fill=GREEN)

# ---------- 右卡片：真实库实测 ----------
RX = CX + CW + 26
RW = W - RX - PAD
d.rounded_rectangle([RX, CY, RX + RW, CY + CH], 14, fill=CARD, outline=LINE)
d.text((RX + 26, CY + 20), "真实库实测（Y:\\【01】Jav精选-14 / 751 片）", font=F_H2, fill=TXT)

STATS = [
    ("磁盘调用 / 条", "24 → 1.0", GREEN),
    ("stat / exists / getsize / getmtime", "→ 0 次", GREEN),
    ("每条耗时", "80~320ms → 28ms", GOLD),
    ("整条路径", "15~25min → 0.35min", GOLD),
    ("元数据正确性", "751/751 与旧库逐列相同", BLUE),
]
y = CY + 66
for k, v, col in STATS:
    d.text((RX + 26, y), k, font=F_SMALL, fill=DIM)
    d.text((RX + 26, y + 20), v, font=F_H2, fill=col)
    y += 56

# ---------- 底部：三遍遍历 → 一遍 ----------
BY = CY + CH + 30
d.rounded_rectangle([PAD, BY, W - PAD, BY + 190], 14, fill=CARD, outline=LINE)
d.text((PAD + 26, BY + 18), "顺便砍掉的两笔整盘开销", font=F_H2, fill=TXT)

d.text((PAD + 26, BY + 58), "① 进度条的分母不再预走一遍整盘",
       font=F_BODY, fill=TXT)
d.text((PAD + 46, BY + 84),
       "旧：ScanWorker._count_path() 为「数文件」把整棵树 os.walk 一遍（≈ 20~28 分钟）",
       font=F_SMALL, fill=DIM)
d.text((PAD + 46, BY + 106),
       "新：db.media_paths_under() 一条 SQL，751 条 6 毫秒",
       font=F_SMALL, fill=GREEN)

d.text((PAD + 26, BY + 132), "② 归组不再对每一行各问一次磁盘",
       font=F_BODY, fill=TXT)
d.text((PAD + 46, BY + 158),
       "旧：group_cd_sets() 对索引里 4.9 万行逐个 os.path.exists；新：用这一遍真枚举到的路径判断",
       font=F_SMALL, fill=DIM)

os.makedirs(os.path.dirname(OUT), exist_ok=True)
img.save(OUT)
print("saved", OUT, img.size)
