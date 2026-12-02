# -*- coding: utf-8 -*-
"""复核：用「表格区域裁剪 + 高分辨率 MAD」重新判定 v2.1.2 真机四张截图。

为什么要换指标：64×36 灰度 z-score 余弦对**海报墙**够用（色彩块差异大），
对**文字列表**几乎无分辨力 —— 实测「同一屏」只给 0.15、而「列表顶部 vs 第 90 行」
反而给 0.97（两者都是深色底 + 密集小字，缩略图后结构长得一样）。指标选错会把
通过判成失败，比 bug 本身更费时间。

新指标：只裁表格文字区（去掉侧栏/顶栏/右侧详情），缩到 200×120 后算平均绝对差。
同一屏 → < 3；不同位置 → 一屏字全换了 → 20 以上。
"""
import os

from PIL import Image

ROOT = r"E:\【01】自研软件\【26-19】本地影视中心"
SHOT = os.path.join(ROOT, "dev", "screenshots")

# 表格文字区（窗口图 1936×1119 内的实际像素坐标，按真机截图量的）
BOX = (120, 270, 980, 1050)


def load(tag):
    p = os.path.join(SHOT, "v212_live_%s.png" % tag)
    return Image.open(p).convert("L")


def crop(img):
    return img.crop(BOX).resize((200, 120), Image.BILINEAR)


def mad(a, b):
    da = list(crop(a).getdata())
    db = list(crop(b).getdata())
    return sum(abs(x - y) for x, y in zip(da, db)) / float(len(da))


S0, A, D, B = load("s0"), load("a"), load("d"), load("b")
print("表格区域裁剪 = %s（窗口图 %s）" % (BOX, S0.size))
print()
print("MAD(B,A)  = %6.2f   ← 返回后 vs 离开前（同一屏应 < 3）" % mad(B, A))
print("MAD(B,S0) = %6.2f   ← 返回后 vs 首屏（回到顶部会 < 3）" % mad(B, S0))
print("MAD(B,D)  = %6.2f   ← 返回后 vs 详情页（← 没点中会 < 3）" % mad(B, D))
print("MAD(A,S0) = %6.2f   ← 离开前 vs 首屏（真滚动了应 > 15）" % mad(A, S0))
print()
ba, bs, bd = mad(B, A), mad(B, S0), mad(B, D)
if bd < 3:
    v = "UNDECIDED_BACK_NOT_CLICKED"
elif ba < 3 and ba < bs:
    v = "OK_POSITION_RESTORED"
elif bs < 3:
    v = "FAIL_BACK_TO_TOP"
else:
    v = "UNDECIDED"
print("verdict:", v)
