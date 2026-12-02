# -*- coding: utf-8 -*-
"""验证 v2.1.7 的「位置漂移即交权」判据（不走事件过滤器的那条路径）。

背景：`probe_scroll_fast.py` 证明回退来自 `main_window.py` 的 `_restore_step`
（250ms 内 10 次 `setValue(want)` 抢位）。v2.1.7 加了两道闸：
  ① 视口 EventFilter 拦 `QEvent.Wheel/Scroll/ScrollPrepare`（覆盖「滚轮直投视口」）；
  ② `_restore_step` 里「已落到位却被改走」→ 立刻 `_release_restore()`（覆盖拖滑块/惯性）。

①会被 `sendEvent(viewport, QWheelEvent)` 命中，所以上一个探针其实只验到了 ①。
本探针**完全不发事件**，直接 `sb.setValue(6000)` 模拟「用户拖动滑块」——
只可能由 ② 兜住。判据：value 停在 6000 附近（不被拽回 3600），且
`_restore_value` 变 None（恢复循环已交权）。
"""
import os
import sys
import time

os.environ["LMC_NO_SPLASH"] = "1"
os.environ["LMC_NO_SYSMON"] = "1"
ROOT = r"E:\【01】自研软件\【26-19】本地影视中心"
sys.path.insert(0, os.path.join(ROOT, "src"))
os.chdir(os.path.join(ROOT, "src"))
TMP = r"C:/Users/zouzu/AppData/Local/Temp/lmc_scroll"
os.makedirs(TMP, exist_ok=True)
import applog                                                        # noqa: E402
applog.base_dir = lambda: TMP

from PySide6.QtGui import QFontDatabase                              # noqa: E402
from PySide6.QtWidgets import QApplication, QPushButton, QScrollArea  # noqa: E402

app = QApplication(sys.argv)
if os.path.exists(r"C:/Windows/Fonts/msyh.ttc"):
    QFontDatabase.addApplicationFont(r"C:/Windows/Fonts/msyh.ttc")

import database as db                                                # noqa: E402
import main_window as mw                                             # noqa: E402

db.init_db()
mw.load_style(app)
win = mw.MainWindow(logo_path=None)
win.resize(1920, 1080)
win.show()
app.processEvents()


def log(s):
    print(s, flush=True)


def click(name):
    for b in win.sidebar.findChildren(QPushButton):
        if b.text().strip().startswith(name):
            b.click()
            for _ in range(40):
                app.processEvents()
            return True
    return False


def pump(ms):
    t0 = time.time()
    while (time.time() - t0) * 1000 < ms:
        app.processEvents()


def page_bar():
    page = win.stack.currentWidget() if hasattr(win, "stack") else None
    cands = []
    if page is not None:
        if hasattr(page, "verticalScrollBar"):
            cands.append(page)
        cands.extend(page.findChildren(QScrollArea))
    for sa in cands:
        try:
            sb = sa.verticalScrollBar()
        except Exception:
            continue
        if sb is not None and sb.maximum() > 0:
            return sb, sa
    return None, None


def grid_of(page):
    try:
        return page.findChild(mw.LazyGrid)
    except Exception:
        return None


fails = []


def check(label, cond, detail=""):
    log("  %s %s%s" % ("PASS" if cond else "FAIL", label, (" ｜ " + detail) if detail else ""))
    if not cond:
        fails.append(label)


for nav in ("全部", "Javlibrary"):
    log("\n[%s] 场景：切页触发位置恢复，随后直接拖动滚动条（不发任何事件）" % nav)
    click(nav)
    got, holder = page_bar()
    if got is None:
        log("  SKIP 没拿到滚动条")
        continue
    page = win.stack.currentWidget()
    grid = grid_of(page)
    if grid is None:
        log("  SKIP 页面里没有 LazyGrid")
        continue
    got.setValue(0)
    pump(60)
    # 手动开一轮恢复：目标 3600（= 用户上次浏览到的地方）
    grid.scroll_to(3600)
    pump(60)                      # 让 first step 跑完 → 应已 landed 在 3600
    landed_v = got.value()
    check("恢复已落位在 3600", abs(landed_v - 3600) <= 1, "value=%d" % landed_v)
    # 用户拖滑块到 6000（不经过任何 EventFilter）
    got.setValue(6000)
    pump(350)                     # 越过原本 250ms 的抢位窗口
    end = got.value()
    check("拖走后没有被拽回 3600", abs(end - 6000) <= 240,
          "end=%d 恢复循环=%s" % (end, grid._restore_value))
    check("恢复循环已交权", grid._restore_value is None,
          "_restore_value=%s" % (grid._restore_value,))

log("\n[DONE] 失败项=%s" % (fails or "无",))
print("EXITCODE=%d" % (1 if fails else 0))
