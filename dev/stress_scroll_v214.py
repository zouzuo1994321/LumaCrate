# -*- coding: utf-8 -*-
"""v2.1.4 全量压测 · #286 滚动 / 快滚（真窗口、真渲染、真实滚轮式步进）

为什么要单独一份（而不是 offscreen 冒烟）：
  · offscreen 平台**不做真正的栅格化**，`grab()` 之外的绘制开销被抹掉，测不出「卡」；
  · 滚动条范围、viewport 高度、行高要先 `show()` 才成立（只 resize 时全是 0/480）；
  · 快滚症状（来回跳 / 空行）只在「值与渲染不同步」时出现，必须让事件循环真跑。

指标（每轮都记，出报告直接用）：
  · 建卡数 / 单轮 _render 耗时（LazyGrid._last_ms）
  · **回退次数**：setValue 之后立刻回读，值被布局改回 > 2px 记一次（「来回跳」的直接量化）
  · **空行（holes）**：滚动停稳后，可视行里没有卡片的行数（虚拟化的缺口）
  · **事件循环最大卡顿**：16ms 心跳定时器的实际间隔最大值（UI 冻结的硬指标）
  · 海报解码张数 / 秒（ui_hero.decode_cover 计数）
  · RSS 峰值
  · SQL 次数（db.search_media 计数）

⚠ 用**库副本**跑：`db.db_path` 指向 temp 拷贝，绝不动真实索引。
  `LMC_CONFIG` 指向 settings.json 拷贝，跑完不污染用户偏好。
"""
import os
import shutil
import sys
import tempfile
import time
import traceback

ROOT = r"E:/【01】自研软件/【26-19】本地影视中心"
LOG = r"C:/Users/zouzu/AppData/Local/Temp/lmc_scroll_v214.log"
_f = open(LOG, "w", encoding="utf-8", buffering=1)
sys.stdout = sys.stderr = _f

sys.path.insert(0, os.path.join(ROOT, "src"))

TMP = tempfile.mkdtemp(prefix="lmc_scroll_v214_")
print("TMP:", TMP)

# ---- 库与配置都用副本 ----
REAL_DB = os.path.join(ROOT, "index_data", "media_center.db")
COPY_DB = os.path.join(TMP, "media_center.db")
t = time.time()
shutil.copy2(REAL_DB, COPY_DB)
print("copy db %.1fs  %.1f MB" % (time.time() - t, os.path.getsize(COPY_DB) / 1048576))
REAL_CFG = os.path.join(ROOT, "index_data", "settings.json")
COPY_CFG = os.path.join(TMP, "settings.json")
if os.path.exists(REAL_CFG):
    shutil.copy2(REAL_CFG, COPY_CFG)
os.environ["LMC_CONFIG"] = COPY_CFG
os.environ["LMC_NO_SYSMON"] = "1"          # 排除 1s 采集线程对卡顿指标的噪声

from PySide6.QtWidgets import QApplication, QScrollArea, QTableWidget
from PySide6.QtGui import QFontDatabase
from PySide6.QtCore import Qt, QTimer, QEvent, QCoreApplication

app = QApplication(sys.argv)
for _p in ("C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/msyhbd.ttc"):
    if os.path.exists(_p):
        QFontDatabase.addApplicationFont(_p)

import database as db
import config as cfg

db.db_path = lambda: COPY_DB
cfg.config_path = lambda: COPY_CFG
cfg._SETTINGS = None

try:
    import backdrop
    backdrop.auto_apply = lambda w, *a, **k: None
except Exception:
    pass

import ui_hero as uh
import main_window as mw

# ---- 计数器：海报解码 / SQL ----
DEC = {"n": 0, "bytes": 0}
_orig_decode = uh.decode_cover


def _count_decode(path, w, h):
    r = _orig_decode(path, w, h)
    DEC["n"] += 1
    return r


uh.decode_cover = _count_decode
SQLN = {"n": 0}
_orig_search = db.search_media


def _count_search(*a, **k):
    SQLN["n"] += 1
    return _orig_search(*a, **k)


db.search_media = _count_search

# ---- RSS ----
try:
    import psutil
    _proc = psutil.Process()
except Exception:
    _proc = None


def rss_mb():
    if _proc is None:
        return -1.0
    try:
        v = _proc.memory_info().rss
        return float(v) / 1048576.0
    except Exception:
        return -1.0


# ---- 心跳：量化「事件循环被堵多久」 ----
BEAT = {"last": time.perf_counter(), "max": 0.0, "n": 0}


def _beat():
    now = time.perf_counter()
    gap = (now - BEAT["last"]) * 1000.0
    if gap > BEAT["max"]:
        BEAT["max"] = gap
    BEAT["last"] = now
    BEAT["n"] += 1


hb = QTimer()
hb.setInterval(16)
hb.timeout.connect(_beat)
hb.start()


def pump(ms):
    """真跑事件循环 ms 毫秒（QTimer/绘制/异步回调都会执行）。"""
    end = time.perf_counter() + ms / 1000.0
    while time.perf_counter() < end:
        app.processEvents()
        time.sleep(0.002)
    app.processEvents()


def drain():
    """把 DeferredDelete 也处理掉（processEvents 不处理它）。"""
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    app.processEvents()


def beat_reset():
    BEAT["max"] = 0.0
    BEAT["last"] = time.perf_counter()


# ======================================================================
# 启动主窗
# ======================================================================
import main_window as _mw

mw.load_style(app)
t0 = time.perf_counter()
win = _mw.MainWindow()
t_build = (time.perf_counter() - t0) * 1000
win.resize(1920, 1080)
win.show()
pump(300)
print("MainWindow() 构建 %.0fms   RSS %.0fMB" % (t_build, rss_mb()))

RESULTS = []


def rec(name, **kw):
    kw["name"] = name
    REC = kw
    RESULTS.append(REC)
    print("[%s] " % name + "  ".join("%s=%s" % (k, v) for k, v in kw.items() if k != "name"))


# ----------------------------------------------------------------------
# 工具：找到页面里的滚动条（LazyGrid 用 _scrollbar；列表页用 .table）
# ----------------------------------------------------------------------
def sb_of(page):
    g = page.findChild(mw.LazyGrid) if page is not None else None
    if g is not None:
        return g._scrollbar, g
    tbl = page.findChild(QTableWidget) if page is not None else None
    if tbl is not None:
        return tbl.verticalScrollBar(), None
    return None, None


def holes_of(g, sb):
    """可视范围内没有卡片的行数。"""
    if g is None or sb is None or not g._virtual or not g._cards:
        return -1
    vh = max(1, g._vh if getattr(g, "_vh", 0) else g._viewport.height() if g._viewport else 1)
    rh = max(1, g._row_h)
    v = sb.value()
    r0 = v // rh
    r1 = (v + vh - 1) // rh
    cols = max(1, int(g._cols_now or g._cols))
    miss = 0
    total = 0
    for r in range(int(r0), int(r1) + 1):
        total += 1
        if all((r * cols + c) not in g._cards for c in range(cols)):
            miss += 1
    return miss, total


def thrash(label, page, rounds=6, step_frac=0.5, settle=380):
    """来回快滚：底↔顶，量化回退 / 卡顿 / 空行 / 建卡。"""
    sb, g = sb_of(page)
    if sb is None:
        rec(label, ERROR="no-scrollbar")
        return
    lo, hi = sb.minimum(), sb.maximum()
    cards0 = len(g._cards) if g is not None else -1
    rewinds = 0
    renders = 0
    holes_bad = 0
    holes_seen = 0
    dec0, sql0 = DEC["n"], SQLN["n"]
    beat_reset()
    t_all = time.perf_counter()
    for r in range(rounds):
        targets = (hi, lo) if r % 2 == 0 else (lo, hi)
        for tv in targets:
            # 分 8 步走，模拟真滚轮连拨
            cur = sb.value()
            for k in range(1, 9):
                want = int(cur + (tv - cur) * k / 8.0)
                sb.setValue(want)
                app.processEvents()
                if abs(sb.value() - want) > 2:
                    rewinds += 1
                time.sleep(0.004)
            pump(settle)
            if abs(sb.value() - tv) > 2:
                rewinds += 1
            if g is not None:
                renders += 1
                h = holes_of(g, sb)
                if isinstance(h, tuple):
                    holes_seen += h[1]
                    holes_bad += h[0]
    dt = (time.perf_counter() - t_all) * 1000
    rec(label,
        rounds=rounds, ms="%.0f" % dt,
        rewinds=rewinds,
        beat_max="%.0fms" % BEAT["max"],
        cards=("+%d" % (len(g._cards) - cards0)) if g is not None else "n/a",
        holes=("%d/%d" % (holes_bad, holes_seen)) if holes_seen else "n/a",
        decodes=DEC["n"] - dec0,
        sql=SQLN["n"] - sql0,
        rss="%.0fMB" % rss_mb())


def jump(label, page, n=3, settle=600):
    """一次跳到底（拖拽滚动条到底的手感）：最容易触发「空窗 + 回跳」。"""
    sb, g = sb_of(page)
    if sb is None:
        rec(label, ERROR="no-scrollbar")
        return
    lo, hi = sb.minimum(), sb.maximum()
    rewinds = 0
    holes_bad = holes_seen = 0
    dec0 = DEC["n"]
    beat_reset()
    t_all = time.perf_counter()
    for i in range(n):
        sb.setValue(hi if i % 2 == 0 else lo)
        app.processEvents()
        pump(settle)
        if abs(sb.value() - (hi if i % 2 == 0 else lo)) > 2:
            rewinds += 1
        if g is not None:
            h = holes_of(g, sb)
            if isinstance(h, tuple):
                holes_seen += h[1]
                holes_bad += h[0]
    rec(label, jumps=n, ms="%.0f" % ((time.perf_counter() - t_all) * 1000),
        rewinds=rewinds, beat_max="%.0fms" % BEAT["max"],
        holes=("%d/%d" % (holes_bad, holes_seen)) if holes_seen else "n/a",
        decodes=DEC["n"] - dec0, rss="%.0fMB" % rss_mb())


def first_screen(label, builder):
    """首次打开一页：耗时 + 首屏卡数 + 空行。"""
    drain()
    beat_reset()
    dec0 = DEC["n"]
    sql0 = SQLN["n"]
    t0 = time.perf_counter()
    win.go(builder)
    pump(700)
    ms = (time.perf_counter() - t0) * 1000
    page = win.stack.currentWidget()
    sb, g = sb_of(page)
    h = holes_of(g, sb) if g is not None else -1
    rec(label, ms="%.0f" % ms,
        cards=(len(g._cards) if g is not None else -1),
        holes=("%d/%d" % h) if isinstance(h, tuple) else "n/a",
        beat_max="%.0fms" % BEAT["max"],
        decodes=DEC["n"] - dec0, sql=SQLN["n"] - sql0,
        rss="%.0fMB" % rss_mb())
    return page


# ======================================================================
# A. 首页（列表视图 QTableWidget）—— 用户最常停留的一页
# ======================================================================
print()
print("== A 首页列表 ==")
pg_home = first_screen("A0 首页首屏", lambda: win._view_home())
thrash("A1 首页 来回 6 轮", win.stack.currentWidget(), rounds=6)
jump("A2 首页 跳底/跳顶 3 次", win.stack.currentWidget(), n=3)

# ======================================================================
# B. 影片墙（LazyGrid 虚拟化，8 列，49912 条）
# ======================================================================
print()
print("== B 影片墙（虚拟化网格）==")
pg_wall = first_screen("B0 影片墙首屏", lambda: win._wall_page("滚动压测"))
thrash("B1 影片墙 来回 6 轮", win.stack.currentWidget(), rounds=6)
jump("B2 影片墙 跳底/跳顶 4 次", win.stack.currentWidget(), n=4)
thrash("B3 影片墙 再 4 轮（热态）", win.stack.currentWidget(), rounds=4)

# ======================================================================
# C. 演员库（LazyGrid，6 列，7029 位）
# ======================================================================
print()
print("== C 演员库 ==")
first_screen("C0 演员库首屏", lambda: win._view_actors())
thrash("C1 演员库 来回 4 轮", win.stack.currentWidget(), rounds=4)
jump("C2 演员库 跳底/跳顶 3 次", win.stack.currentWidget(), n=3)

# ======================================================================
# D. 首页反复进出（复用路径）—— 顺带确认内存不涨
# ======================================================================
print()
print("== D 首页反复进出 8 次 ==")
beat_reset()
dec0 = DEC["n"]
rss_series = []
t_all = time.perf_counter()
for i in range(8):
    win.go(lambda: win._view_home())
    pump(220)
    rss_series.append(rss_mb())
    drain()
ms = (time.perf_counter() - t_all) * 1000
live = len([w for w in app.allWidgets() if type(w).__name__ == "HomeListView"])
rec("D1 首页进出 8 次", ms="%.0f" % ms, avg="%.0fms/次" % (ms / 8),
    rss_first="%.0fMB" % rss_series[0], rss_last="%.0fMB" % rss_series[-1],
    rss_peak="%.0fMB" % max(rss_series), live_home=live,
    beat_max="%.0fms" % BEAT["max"], decodes=DEC["n"] - dec0)

# ======================================================================
# 汇总
# ======================================================================
print()
print("=" * 70)
print("汇总（%d 项）" % len(RESULTS))
print("=" * 70)
bad_rewind = [r for r in RESULTS if int(r.get("rewinds", 0) or 0) > 0]
bad_holes = [r["name"] for r in RESULTS
             if isinstance(r.get("holes"), str) and r["holes"].startswith(tuple("123456789"))
             and "/" in r["holes"] and int(r["holes"].split("/")[0]) > 0]
stall = [(r["name"], r.get("beat_max")) for r in RESULTS
         if isinstance(r.get("beat_max"), str) and float(r["beat_max"].rstrip("ms")) > 250]
print("回退(rewind) 非零项:", [r["name"] for r in bad_rewind] or "无")
print("空行(holes) 非零项:", bad_holes or "无")
print("单次卡顿 >250ms:", stall or "无")
print("RSS 峰值: %.0fMB" % max([rss_mb()] + [float(r["rss"].rstrip("MB"))
                                            for r in RESULTS if "rss" in r]))
print("SCROLL_V214_DONE")
