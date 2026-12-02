# -*- coding: utf-8 -*-
"""定位「滚动过快页面回退」的真凶：进程内监听滚动条 value 变化并打印**调用栈**。

为什么换这个思路：前几版都在外面看「画面跳了没有」，只能证明现象、证不出调用者。
这里直接给滚动条挂 `valueChanged`，当 value 变小（=回退）时打 `traceback.extract_stack()`，
谁改的一目了然；同时按 20ms 采样记录 (value, maximum, 内容高)，用来看 range 有没有被压缩。

滚轮注入：直接给视口 `sendEvent(QWheelEvent)`，速率可任意快（真实鼠标到不了这么快）。
"""
import os
import sys
import time
import traceback

os.environ["LMC_NO_SPLASH"] = "1"
os.environ["LMC_NO_SYSMON"] = "1"
ROOT = r"E:\【01】自研软件\【26-19】本地影视中心"
sys.path.insert(0, os.path.join(ROOT, "src"))
os.chdir(os.path.join(ROOT, "src"))
TMP = r"C:/Users/zouzu/AppData/Local/Temp/lmc_scroll"
os.makedirs(TMP, exist_ok=True)
import applog                                                        # noqa: E402
applog.base_dir = lambda: TMP

from PySide6.QtCore import QPoint, QPointF, Qt, QTimer                # noqa: E402
from PySide6.QtGui import QFontDatabase, QWheelEvent                  # noqa: E402
from PySide6.QtWidgets import QApplication, QPushButton               # noqa: E402

app = QApplication(sys.argv)
for f in (r"C:/Windows/Fonts/msyh.ttc",):
    if os.path.exists(f):
        QFontDatabase.addApplicationFont(f)

import database as db                                                # noqa: E402
import main_window as mw                                             # noqa: E402

db.init_db()
mw.load_style(app)
win = mw.MainWindow(logo_path=None)
win.resize(1920, 1080)
win.show()
app.processEvents()

LOG = []


def log(s):
    print(s, flush=True)
    LOG.append(s)


def click(name):
    for b in win.sidebar.findChildren(QPushButton):
        if b.text().strip().startswith(name):
            b.click()
            for _ in range(30):
                app.processEvents()
            return True
    return False


def bar_of():
    """当前页里「最大值 > 0」的那个竖直滚动条（连同它的宿主，用来投滚轮）。"""
    from PySide6.QtWidgets import QScrollArea
    page = None
    for attr in ("stack", "_stack", "_pages"):
        w = getattr(win, attr, None)
        if w is not None and hasattr(w, "currentWidget"):
            page = w.currentWidget()
            break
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
    return None


def wheel(widget, notches=1, delta=-120, step=0):
    """给 widget 发一次滚轮事件。notches 次、每次间隔 step 毫秒（0 = 连续轰炸）。"""
    for _ in range(notches):
        pos = QPointF(widget.width() / 2.0, widget.height() / 2.0)
        gp = widget.mapToGlobal(QPoint(int(pos.x()), int(pos.y())))
        ev = QWheelEvent(pos, QPointF(gp), QPoint(0, 0), QPoint(0, delta),
                         Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False)
        QApplication.sendEvent(widget, ev)
        if step:
            t0 = time.time()
            while (time.time() - t0) * 1000 < step:
                app.processEvents()


def watch(sb, tag):
    """挂 valueChanged + 20ms 采样，返回 (日志列表, 采样列表)。"""
    downs = []
    samples = []
    prev = [sb.value()]
    t_start = time.time()

    def on_change(v):
        if v < prev[0]:
            stack = [f"{os.path.basename(f.filename)}:{f.lineno} {f.name}"
                     for f in traceback.extract_stack()[-7:-1]]
            downs.append((round(time.time() - t_start, 3), prev[0], v, stack))
        prev[0] = v

    sb.valueChanged.connect(on_change)

    def sample():
        samples.append((round(time.time() - t_start, 3), sb.value(), sb.minimum(),
                        sb.maximum()))

    timer = QTimer()
    timer.timeout.connect(sample)
    timer.start(20)
    return downs, samples, timer, on_change


def run_case(label, nav, notches, delta, step_ms):
    click(nav)
    for _ in range(80):
        app.processEvents()
    got = bar_of()
    if not got:
        log("[%s] 没拿到滚动条" % label)
        return
    sb, holder = got
    sb.setValue(0)
    for _ in range(10):
        app.processEvents()
    downs, samples, timer, cb = watch(sb, label)
    log("\n[%s] 起点 value=%d max=%d 每次 %d 格 delta=%d 间隔=%dms"
        % (label, sb.value(), sb.maximum(), notches, delta, step_ms))
    wheel(holder.viewport() if hasattr(holder, "viewport") else holder,
          notches=notches, delta=delta, step=step_ms)
    for _ in range(60):
        app.processEvents()
    timer.stop()
    try:
        sb.valueChanged.disconnect(cb)
    except Exception:
        pass
    log("  末端 value=%d max=%d" % (sb.value(), sb.maximum()))
    log("  采样点数=%d 回退次数=%d" % (len(samples), len(downs)))
    for t, a, b, stack in downs[:8]:
        log("    回退 t=%.3fs %d -> %d ｜ %s" % (t, a, b, " <- ".join(stack)))
    # range 是否变过
    maxes = sorted({s[3] for s in samples})
    log("  maximum 取值集合=%s" % (maxes[:6],))
    # 采样里 value 的单调性
    vals = [s[1] for s in samples]
    bad = [(samples[i - 1][0], vals[i - 1], samples[i][0], vals[i])
           for i in range(1, len(vals)) if vals[i] < vals[i - 1]]
    log("  20ms 采样里的下降点=%d %s" % (len(bad), bad[:5]))


run_case("全部-极快", "全部", 60, -120, 2)
run_case("全部-高精度滚轮", "全部", 40, -480, 2)
run_case("媒体库-极快", "Javlibrary", 60, -120, 2)
print("\n[DONE]", flush=True)
