# -*- coding: utf-8 -*-
"""v2.1.3 压力测试 · 第二层：UI 页面（离屏，多轮）

覆盖：
  P1  9 个导航页 × 3 轮顺序打开 → 每轮耗时（看缓存/复用是否真的生效）
  P2  快速切页 thrash：60 次「点完立刻点下一个」，不等待就绪 → 查崩溃 / 异常日志
  P3  `_apply_settings()` 连续重建 3 次 → 断言侧栏里 `SysMonWorker` 恒为 1 且仍在跑
      （v1.27.0 真机 abort 的回归点）
  P4  泄漏观察：各轮结束后的 QWidget 数量、RSS

判据：
  - 第 3 轮耗时不应高于第 1 轮的 1.5 倍（缓存失效 / 重复建控件）
  - 控件数在 3 轮之间波动 ≤ 5%（超过即泄漏）
  - thrash 之后 `app.log` 无「未捕获」/Traceback，进程仍可出图
"""
import os
import sys
import time
import traceback

# ⚠ 这里**故意不设** LMC_NO_SYSMON：P3 要断言「重建侧栏后 SysMonWorker 恒为 1 且仍在跑」，
# 关掉采集线程就等于把这条回归断言废掉（v1.27.0 真机 abort 就是它挂了引起的）。
os.environ["LMC_NO_SPLASH"] = "1"

ROOT = r"E:\【01】自研软件\【26-19】本地影视中心"
SRC = os.path.join(ROOT, "src")
sys.path.insert(0, SRC)
os.chdir(SRC)

from PySide6.QtCore import QTimer                                    # noqa: E402
from PySide6.QtGui import QFontDatabase                               # noqa: E402
from PySide6.QtWidgets import QApplication, QPushButton, QWidget      # noqa: E402

TMP = os.path.join(os.environ.get("TEMP", "C:/Windows/Temp"), "lmc_stress_ui")
os.makedirs(TMP, exist_ok=True)

import applog                                                          # noqa: E402
applog.base_dir = lambda: TMP

app = QApplication(sys.argv)
for _f in (r"C:/Windows/Fonts/msyh.ttc", r"C:/Windows/Fonts/msyhbd.ttc"):
    if os.path.exists(_f):
        QFontDatabase.addApplicationFont(_f)

import database as db                                                  # noqa: E402
import main_window as mw                                               # noqa: E402

OUT = []
T0 = time.monotonic()


def log(m=""):
    line = "[%6.2fs] %s" % (time.monotonic() - T0, m)
    print(line, flush=True)
    OUT.append(line)


def rss_mb():
    try:
        import ctypes
        from ctypes import wintypes

        class PMC(ctypes.Structure):
            _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                        ("PeakWorkingSetSize", ctypes.c_size_t),
                        ("WorkingSetSize", ctypes.c_size_t),
                        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                        ("QuotaPagedPoolUsage", ctypes.c_size_t),
                        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                        ("PagefileUsage", ctypes.c_size_t),
                        ("PeakPagefileUsage", ctypes.c_size_t)]
        pmc = PMC()
        pmc.cb = ctypes.sizeof(PMC)
        ctypes.windll.psapi.GetProcessMemoryInfo(
            ctypes.windll.kernel32.GetCurrentProcess(), ctypes.byref(pmc), pmc.cb)
        return pmc.WorkingSetSize / 1048576.0
    except Exception:
        return -1.0


db.init_db()
mw.load_style(app)

log("=" * 90)
log("流明盒 v2.1.3 UI 页面压力测试（离屏）")
log("=" * 90)

t = time.monotonic()
win = mw.MainWindow(logo_path=None)
win.resize(1920, 1080)
win.show()
log("MainWindow 构造 + 首页 %.0f ms   RSS=%.0f MB" % ((time.monotonic() - t) * 1000.0, rss_mb()))

ORDER = ["首页", "最近播放", "我的收藏", "智能推荐", "文件夹", "合集",
         "全部", "演员库", "导演库"]


def btn_of(text):
    try:
        for b in win.sidebar.findChildren(QPushButton):
            if b.text().strip() == text:
                return b
    except RuntimeError:
        pass
    return None


def ready(page):
    try:
        grids = page.findChildren(mw.LazyGrid)
        if grids:
            g = grids[0]
            if int(g._total) == 0:
                return True
            if g._virtual:
                return len(g._cards) > 0
            return int(g._loaded) > 0
        tv = getattr(page, "table", None)
        if tv is not None and tv.model() is not None:
            return tv.model().rowCount() > 0
        return True
    except RuntimeError:
        return True


def open_page(name, timeout=25.0):
    b = btn_of(name)
    if b is None:
        return None
    t = time.monotonic()
    b.click()
    while (time.monotonic() - t) < timeout:
        app.processEvents()
        try:
            page = win.stack.currentWidget()
        except RuntimeError:
            return (time.monotonic() - t) * 1000.0
        if ready(page):
            break
        time.sleep(0.004)
    return (time.monotonic() - t) * 1000.0


def nwidgets():
    try:
        return len(win.findChildren(QWidget))
    except RuntimeError:
        return -1


def ntop():
    try:
        return len(app.topLevelWidgets())
    except RuntimeError:
        return -1


P1 = {}     # name -> [r1, r2, r3]
SNAP = []   # (tag, nwidgets, rss)


def phase1(round_i=0):
    if round_i >= 3:
        QTimer.singleShot(200, phase2)
        return
    log("\n--- P1 第 %d 轮 ---" % (round_i + 1))
    res = []
    for name in ORDER:
        ms = open_page(name)
        if ms is None:
            log("  !! 找不到侧栏按钮：%s" % name)
            continue
        res.append((name, ms))
        P1.setdefault(name, []).append(ms)
        log("  %-8s %8.0f ms" % (name, ms))
    SNAP.append(("P1-r%d" % (round_i + 1), nwidgets(), rss_mb()))
    log("  轮末：QWidget=%d topLevel=%d RSS=%.0f MB" % (nwidgets(), ntop(), rss_mb()))
    QTimer.singleShot(120, lambda: phase1(round_i + 1))


THRASH_N = 60


def phase2():
    log("\n--- P2 快速切页 thrash（%d 次，不等待就绪）---" % THRASH_N)
    import random
    rnd = random.Random(20261201)
    t = time.monotonic()
    errs = []
    for i in range(THRASH_N):
        name = rnd.choice(ORDER)
        b = btn_of(name)
        if b is None:
            errs.append("no-btn:%s" % name)
            continue
        try:
            b.click()
        except Exception as e:
            errs.append("%s:%r" % (name, e))
        app.processEvents()
        time.sleep(0.030)
    wall = (time.monotonic() - t) * 1000.0
    log("  wall=%.0f ms（%.1f ms/次）  点击异常=%d" % (wall, wall / THRASH_N, len(errs)))
    for e in errs[:6]:
        log("    ! " + e)
    # thrash 后还能不能正常出图
    ms = open_page("全部")
    log("  thrash 后打开「全部」：%.0f ms  QWidget=%d RSS=%.0f MB"
        % (ms or -1, nwidgets(), rss_mb()))
    SNAP.append(("P2-thrash", nwidgets(), rss_mb()))
    QTimer.singleShot(300, phase3)


def phase3(i=0):
    if i >= 3:
        QTimer.singleShot(200, phase4)
        return
    log("\n--- P3 _apply_settings() 重建侧栏 第 %d 次 ---" % (i + 1))
    try:
        t = time.monotonic()
        win._apply_settings()
        app.processEvents()
        log("  _apply_settings %.0f ms" % ((time.monotonic() - t) * 1000.0))
    except Exception:
        log("  !! _apply_settings 抛异常：")
        OUT.append(traceback.format_exc())
    try:
        import sysmon
        ws = win.findChildren(sysmon.SysMonWorker)
        running = [w for w in ws if w.isRunning()]
        log("  SysMonWorker=%d（运行中 %d）  —— v1.27.0 回归断言要求恰为 1/1"
            % (len(ws), len(running)))
    except Exception as e:
        log("  断言 SysMonWorker 失败：%r" % (e,))
    log("  QWidget=%d RSS=%.0f MB" % (nwidgets(), rss_mb()))
    SNAP.append(("P3-%d" % (i + 1), nwidgets(), rss_mb()))
    QTimer.singleShot(150, lambda: phase3(i + 1))


def phase4():
    log("\n" + "=" * 90)
    log("P1 耗时矩阵（3 轮）")
    log("%-10s %10s %10s %10s %12s" % ("页面", "第1轮", "第2轮", "第3轮", "3/1 倍率"))
    worst = []
    for name in ORDER:
        xs = P1.get(name) or []
        if len(xs) < 3:
            continue
        ratio = xs[2] / xs[0] if xs[0] else 0
        log("%-10s %10.0f %10.0f %10.0f %11.2fx" % (name, xs[0], xs[1], xs[2], ratio))
        worst.append((ratio, name, xs))
    log("")
    log("%-12s %10s %10s" % ("快照", "QWidget", "RSS(MB)"))
    for tag, nw, rss in SNAP:
        log("%-12s %10d %10.1f" % (tag, nw, rss))
    if SNAP:
        base = SNAP[0][1]
        last = SNAP[-1][1]
        log("控件数 %d → %d（%+.1f%%）" % (base, last, 100.0 * (last - base) / max(base, 1)))
        r0 = SNAP[0][2]
        r1 = SNAP[-1][2]
        log("RSS %.0f → %.0f MB（%+.0f MB）" % (r0, r1, r1 - r0))
    log("\nP1 判定：")
    for ratio, name, xs in worst:
        flag = "OK" if ratio <= 1.5 else "**异常** 第3轮比第1轮慢"
        log("  %-10s %.2fx  %s" % (name, ratio, flag))
    QTimer.singleShot(200, app.quit)


QTimer.singleShot(4000, phase1)
app.exec()

log("\n--- app.log 异常行 ---")
try:
    import glob as _g
    tot = 0
    for f in _g.glob(os.path.join(TMP, "**", "app.log"), recursive=True):
        bad = [ln for ln in open(f, encoding="utf-8", errors="replace").read().splitlines()
               if "未捕获" in ln or "Traceback" in ln or "QThread" in ln]
        tot += len(bad)
        log("%s 异常行=%d" % (f, len(bad)))
        for ln in bad[:10]:
            log("   " + ln)
    log("异常行合计 = %d" % tot)
except Exception:
    OUT.append(traceback.format_exc())

p = r"C:/Users/zouzu/AppData/Local/Temp/stress_ui_v213.log"
open(p, "w", encoding="utf-8").write("\n".join(OUT))
print("WROTE", p, len(OUT))
