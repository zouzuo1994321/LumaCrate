# -*- coding: utf-8 -*-
"""v2.1.3 压测 · thrash 分解：快速切页为什么每次要 0.5 秒？

上一轮 stress_ui 的 P2 测出「60 次连点 = 539 ms/次」。这里拆开看：
  - 单次 click 本身（同步执行的部分）耗时
  - 按目标页分组
  - 以及「连续点同一页」vs「交替点不同页」的差异
    （前者应命中缓存/复用，后者要重建）
"""
import os
import statistics
import sys
import time

os.environ["LMC_NO_SPLASH"] = "1"
os.environ["LMC_NO_SYSMON"] = "1"

ROOT = r"E:\【01】自研软件\【26-19】本地影视中心"
SRC = os.path.join(ROOT, "src")
sys.path.insert(0, SRC)
os.chdir(SRC)

from PySide6.QtGui import QFontDatabase                             # noqa: E402
from PySide6.QtWidgets import QApplication, QPushButton             # noqa: E402

TMP = os.path.join(os.environ.get("TEMP", "C:/Windows/Temp"), "lmc_thrash")
os.makedirs(TMP, exist_ok=True)
import applog                                                        # noqa: E402
applog.base_dir = lambda: TMP

app = QApplication(sys.argv)
for _f in (r"C:/Windows/Fonts/msyh.ttc", r"C:/Windows/Fonts/msyhbd.ttc"):
    if os.path.exists(_f):
        QFontDatabase.addApplicationFont(_f)

import database as db                                               # noqa: E402
import main_window as mw                                            # noqa: E402

OUT = []


def log(m=""):
    print(m, flush=True)
    OUT.append(str(m))


db.init_db()
mw.load_style(app)
win = mw.MainWindow(logo_path=None)
win.resize(1920, 1080)
win.show()
app.processEvents()

ORDER = ["首页", "最近播放", "我的收藏", "智能推荐", "文件夹", "合集",
         "全部", "演员库", "导演库"]


def btn_of(text):
    for b in win.sidebar.findChildren(QPushButton):
        if b.text().strip() == text:
            return b
    return None


def click(name):
    b = btn_of(name)
    if b is None:
        return -1.0
    t = time.perf_counter()
    b.click()                     # Qt 的 click() 是**同步**的：槽函数跑完才返回
    dt = (time.perf_counter() - t) * 1000.0
    return dt


log("=" * 84)
log("thrash 分解：click() 同步耗时（不含后续事件循环里的续载/解码）")
log("=" * 84)

# ---- 预热：每页走一遍，把能建的都建好
for n in ORDER:
    click(n)
    app.processEvents()
    time.sleep(0.15)
log("预热完成\n")

# ---- A. 同一个页面连点 6 次（应命中「已有页面再激活」的快路径）
log("【A】同一页连点 6 次（页面已建好，应走快路径）")
for n in ORDER:
    xs = [click(n) for _ in range(6)]
    log("  %-8s %s  median=%6.1f ms" %
        (n, " ".join("%6.1f" % x for x in xs), statistics.median(xs)))

# ---- B. 交替点（A→B→A→B），模拟用户在几页之间反复横跳
log("\n【B】两页交替横跳 8 次")
PAIRS = [("全部", "首页"), ("全部", "文件夹"), ("演员库", "合集"), ("最近播放", "智能推荐")]
for a, b in PAIRS:
    xs = []
    for _ in range(4):
        xs.append(click(a))
        xs.append(click(b))
    log("  %-8s ↔ %-8s  %s  median=%6.1f ms" %
        (a, b, " ".join("%6.1f" % x for x in xs), statistics.median(xs)))

# ---- C. 九页轮转 3 圈（模拟快速划过整个侧栏）
log("\n【C】九页轮转 3 圈")
per_page = {n: [] for n in ORDER}
for _ in range(3):
    for n in ORDER:
        per_page[n].append(click(n))
tot = []
for n in ORDER:
    xs = per_page[n]
    tot.extend(xs)
    log("  %-8s %s  median=%6.1f" % (n, " ".join("%6.1f" % x for x in xs),
                                     statistics.median(xs)))
log("  合计：n=%d median=%.1f max=%.1f" % (len(tot), statistics.median(tot), max(tot)))

# ---- D. 极端：完全不 processEvents，连点 30 次
log("\n【D】不跑事件循环，连点 30 次（纯同步栈耗时）")
import random
rnd = random.Random(7)
xs = []
for _ in range(30):
    xs.append(click(rnd.choice(ORDER)))
log("  median=%.1f p90=%.1f max=%.1f ms" %
    (statistics.median(xs), sorted(xs)[int(0.9 * (len(xs) - 1))], max(xs)))

log("\n【E】单页首次构建成本（把页面从 stack 里拿掉再切回来）")
for n in ("首页", "文件夹", "全部", "演员库"):
    b = btn_of(n)
    # 切到别的页
    click("合集")
    app.processEvents()
    xs = []
    for _ in range(3):
        click("合集")
        app.processEvents()
        xs.append(click(n))
        app.processEvents()
    log("  %-8s %s  median=%6.1f ms" % (n, " ".join("%6.1f" % x for x in xs),
                                       statistics.median(xs)))

p = r"C:/Users/zouzu/AppData/Local/Temp/probe_thrash_v213.log"
open(p, "w", encoding="utf-8").write("\n".join(OUT))
print("WROTE", p)
