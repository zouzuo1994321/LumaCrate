# -*- coding: utf-8 -*-
"""验证 v2.1.2 两处修复（反馈 30-1 / 30-2）。

1. 位置记忆：列表页滚到 3000 → 跳详情 → 后退 → 位置必须回来（±2px），
   且渲染窗口与离开前一致；
2. 建卡预算：一次大幅跳转后，`_need_more` 会分轮补齐，最终窗口内**不留空洞**；
3. 快滚不丢卡：连续灌滚轮后，`_cards` 覆盖整个窗口、卡片坐标都在 body 内。
"""
import os
import sys
import tempfile
import time

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["LMC_NO_SYSMON"] = "1"
ROOT = r"E:/【01】自研软件/【26-19】本地影视中心"
sys.path.insert(0, os.path.join(ROOT, "src"))
OUT = r"C:/Users/zouzu/AppData/Local/Temp/scroll_fix.txt"
TMP = tempfile.mkdtemp(prefix="lmc_fix_")
os.makedirs(os.path.join(TMP, "index_data", "logs"), exist_ok=True)

from PySide6.QtWidgets import QApplication, QLabel, QWidget
from PySide6.QtGui import QFontDatabase, QWheelEvent
from PySide6.QtCore import Qt, QPoint, QPointF

app = QApplication(sys.argv)
for _f in ("C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/msyhbd.ttc"):
    if os.path.exists(_f):
        QFontDatabase.addApplicationFont(_f)

import database as db
import config as cfg
import applog

db.db_path = lambda: os.path.join(TMP, "index_data", "media_center.db")
cfg.config_path = lambda: os.path.join(TMP, "settings.json")
cfg._SETTINGS = None
applog.base_dir = lambda: TMP
db.init_db()

N = 4000
conn = db.get_conn()
conn.executemany(
    "INSERT INTO media (kind,title,sort_title,file_path,library,year) VALUES (?,?,?,?,?,?)",
    [("movie", "测试片%05d" % i, "测试片%05d" % i, "C:/x/%05d.mp4" % i, "全部", 2000 + i % 20)
     for i in range(N)])
conn.commit()

import main_window as mw

L = []
FAIL = []


def say(s=""):
    L.append(str(s))


def check(label, cond, detail=""):
    L.append(("  [OK] " if cond else "  [XX] ") + label + ("  (%s)" % detail if detail else ""))
    if not cond:
        FAIL.append(label)


def pump(ms=0, n=6):
    t0 = time.monotonic()
    while True:
        app.processEvents()
        time.sleep(0.005)
        if time.monotonic() - t0 >= ms / 1000.0 and n <= 0:
            break
        n -= 1


win = mw.MainWindow()
win.resize(1920, 1080)
win.show()
pump(400)


def cur():
    page = win.stack.currentWidget()
    return page, page.verticalScrollBar(), page.findChild(mw.LazyGrid)


win.go(lambda: win._wall_page("全部"))
pump(500)
page, sb, grid = cur()
say("初始：value=%d max=%d cols=%d row_h=%d overscan=%d budget=%d" % (
    sb.value(), sb.maximum(), grid._cols_now, grid._row_h, grid._overscan, grid._BUILD_BUDGET))

# ---------- 1. 位置记忆 ----------
say("")
say("== 1. 位置记忆 ==")
TARGET = 3000
sb.setValue(TARGET)
pump(700)
v_before = sb.value()
w_before = grid._window
n_before = len(grid._cards)


def holes(g):
    r0, r1 = g._window
    out = []
    for row in range(r0, r1 + 1):
        for c in range(g._cols_now):
            idx = row * g._cols_now + c
            if idx >= g._total:
                break
            if idx not in g._cards:
                out.append(idx)
    return out

say("离开前：value=%d window=%s cards=%d 缺=%d" % (
    v_before, w_before, n_before, len(holes(grid))))
check("滚动确实生效（value 接近 3000）", abs(v_before - TARGET) <= 2, "v=%d" % v_before)
check("窗口不在顶部", w_before[0] > 0, "win=%s" % (w_before,))
check("离开前窗口无空洞", not holes(grid), str(holes(grid)[:8]))

# 造一个「详情页」：普通 widget，不参与记忆
n0 = len(win._nav)
win.go(lambda: QLabel("假详情页"))
pump(150)
check("导航推入一条", win._nav_i == n0 and len(win._nav) == n0 + 1,
      "i=%d n=%d (之前 n=%d)" % (win._nav_i, len(win._nav), n0))
say("离开后 _nav_state=%s" % win._nav_state)

win._back()
pump(600)
page2, sb2, grid2 = cur()
v_after = sb2.value()
say("返回后：value=%d window=%s cards=%d restore=%s" % (
    v_after, grid2._window if grid2 else None,
    len(grid2._cards) if grid2 else -1,
    getattr(grid2, "_restore_value", "n/a")))
check("返回后滚动位置恢复（±2px）", abs(v_after - v_before) <= 2,
      "before=%d after=%d" % (v_before, v_after))
check("返回后渲染窗口与离开前一致", grid2 is not None and grid2._window == w_before,
      "before=%s after=%s" % (w_before, grid2._window if grid2 else None))
check("返回后控制权已交还（_restore_value 为空）",
      grid2 is not None and grid2._restore_value is None,
      str(getattr(grid2, "_restore_value", "n/a")))
check("返回后卡片与离开前一致（无新增空洞）",
      grid2 is not None and not holes(grid2) and len(grid2._cards) >= n_before,
      "%d vs %d，缺 %d" % (len(grid2._cards) if grid2 else -1, n_before,
                           len(holes(grid2)) if grid2 else -1))

# ---------- 2. 建卡预算：大跳转后补齐 ----------
say("")
say("== 2. 建卡预算：一次大跳转 ==")
# 2a. 预算确实限流：直接同步调一次 _render，不许给事件循环机会
sb2.setValue(min(sb2.maximum(), 200000))
app.processEvents()                      # 让滚动条 range 就绪，但别让 16ms 定时器跑完
grid2._cards = {}                        # 清空 → 本次 _render 全是新卡
grid2._win_key = None
grid2._need_more = False
grid2._render()
say("同步单次 _render 后：cards=%d need_more=%s budget=%d" % (
    len(grid2._cards), grid2._need_more, grid2._BUILD_BUDGET))
check("单次 _render 建卡数被预算卡住", len(grid2._cards) <= grid2._BUILD_BUDGET,
      "建了 %d 张，预算 %d" % (len(grid2._cards), grid2._BUILD_BUDGET))
check("未建满时标记了 need_more", grid2._need_more is True, str(grid2._need_more))

# 2b. 补齐后不留空洞，且被推迟的卡都在视口之外
pump(600)
r0, r1 = grid2._window
cols = grid2._cols_now
need = 0
missing = []
for row in range(r0, r1 + 1):
    for c in range(cols):
        idx = row * cols + c
        if idx >= grid2._total:
            break
        need += 1
        if idx not in grid2._cards:
            missing.append(idx)
say("窗口 %s cols=%d 应有 %d 格，实际 %d 张，缺 %d" % (
    grid2._window, cols, need, len(grid2._cards), len(missing)))
check("预算分轮补齐后窗口无空洞", not missing, "缺 %d 个：%s" % (len(missing), missing[:8]))
check("补齐后 _need_more 为假", grid2._need_more is False, str(grid2._need_more))

# 首批建出来的卡必须都是「可视行」—— 否则用户会看到半屏空白
y_now = sb2.value()
vis0 = max(r0, min(r1, y_now // grid2._row_h))
vis1 = max(vis0, min(r1, (y_now + grid2._viewport.height()) // grid2._row_h))
first_rows = sorted({i // cols for i in list(grid2._cards)[:grid2._BUILD_BUDGET]})
say("视口行 = %d..%d；首批 16 张落在行 %s" % (vis0, vis1, first_rows))
check("首批建卡全部落在视口行内（被推迟的一定在视口外）",
      all(vis0 <= r <= vis1 for r in first_rows) or len(first_rows) > (vis1 - vis0 + 1),
      "视口 %d..%d 首批 %s" % (vis0, vis1, first_rows))

# 卡片坐标必须落在 body 内
bad_geo = []
for idx, w in grid2._cards.items():
    try:
        g = w.geometry()
        if g.y() < 0 or g.y() >= grid2._body.height():
            bad_geo.append((idx, g.y()))
    except RuntimeError:
        pass
check("所有卡片都在 body 范围内", not bad_geo, str(bad_geo[:5]))

# ---------- 3. 快滚不丢卡 ----------
say("")
say("== 3. 连续快滚 120 格 ==")
vp = page2.viewport()
center = QPointF(vp.width() / 2.0, vp.height() / 2.0)
for i in range(120):
    QApplication.sendEvent(grid2, QWheelEvent(
        center, center, QPoint(0, 0), QPoint(0, -120),
        Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False))
    app.processEvents()
pump(500)
r0, r1 = grid2._window
cols = grid2._cols_now
missing = []
for row in range(r0, r1 + 1):
    for c in range(cols):
        idx = row * cols + c
        if idx >= grid2._total:
            break
        if idx not in grid2._cards:
            missing.append(idx)
say("滚动后：value=%d window=%s cards=%d 缺 %d last_ms=%.1f" % (
    sb2.value(), grid2._window, len(grid2._cards), len(missing), grid2._last_ms))
check("快滚后窗口依然完整", not missing, "缺 %d：%s" % (len(missing), missing[:8]))
check("窗口行数与 value 对应", grid2._window[0] == max(0, sb2.value() // grid2._row_h - grid2._overscan),
      "r0=%d y//rh-2=%d" % (grid2._window[0], sb2.value() // grid2._row_h - grid2._overscan))

say("")
say("失败项 = %d" % len(FAIL))
for f in FAIL:
    say("  - %s" % f)
with open(OUT, "w", encoding="utf-8") as f:
    f.write("\n".join(L) + "\n")
print("written", OUT, "fails=%d" % len(FAIL))
