# -*- coding: utf-8 -*-
"""在真桌面进程内复现：**真鼠标点击侧栏媒体库行**，抓「谁被 show 成了 119x31 小窗」。

完整启动路径（含启动画面）+ 真实点击 + 全量 Show 钩子（带调用栈）。
"""
import ctypes
import io
import os
import sys
import time
import traceback

ROOT = r"E:\【01】自研软件\【26-19】本地影视中心"
SRC = os.path.join(ROOT, "src")
sys.path.insert(0, SRC)
os.chdir(SRC)

LOG = io.open(r"C:/Users/zouzu/AppData/Local/Temp/click_lib.log", "w", encoding="utf-8", buffering=1)
u32 = ctypes.windll.user32


def log(*a):
    LOG.write(" ".join(str(x) for x in a) + "\n")


from PySide6.QtCore import QEvent, QObject, QTimer          # noqa: E402
from PySide6.QtWidgets import QApplication, QWidget          # noqa: E402

SEEN = set()
HITS = []


def describe(w):
    try:
        par = w.parent()
        par_s = (type(par).__name__ + "/" + (par.objectName() or "?")) if par is not None else "None"
    except Exception:
        par_s = "?"
    try:
        return ("class=%s obj=%r size=%dx%d title=%r parent=%s"
                % (type(w).__name__, w.objectName(), w.width(), w.height(),
                   w.windowTitle(), par_s))
    except Exception as e:
        return "describe-fail %r" % (e,)


def is_window_like(w):
    """真正的「顶层窗口」= parent 为 None 且 isWindow()"""
    try:
        return w.isWindow() and w.parent() is None
    except Exception:
        return False


def record(tag, w):
    k = id(w)
    if k in SEEN:
        return
    SEEN.add(k)
    st = traceback.format_stack()[:-3]
    keep = [ln.rstrip() for ln in st if ("src" + os.sep) in ln or ("src/" in ln)]
    HITS.append((tag, describe(w), keep))
    log("")
    log("=== HIT [%s] %s" % (tag, describe(w)))
    for ln in keep[-18:]:
        log("    " + ln)


_orig_show = QWidget.show
_orig_setvis = QWidget.setVisible


def show_hook(self, *a, **kw):
    try:
        if is_window_like(self) and self.width() <= 340 and self.height() <= 240:
            record("show()", self)
    except Exception:
        pass
    return _orig_show(self, *a, **kw)


def setvis_hook(self, v, *a, **kw):
    try:
        if v and is_window_like(self) and self.width() <= 340 and self.height() <= 240:
            record("setVisible(True)", self)
    except Exception:
        pass
    return _orig_setvis(self, v, *a, **kw)


QWidget.show = show_hook
QWidget.setVisible = setvis_hook


class ShowWatch(QObject):
    def eventFilter(self, obj, ev):
        try:
            if (ev.type() == QEvent.Show and isinstance(obj, QWidget)
                    and is_window_like(obj)
                    and obj.width() <= 340 and obj.height() <= 240):
                record("QEvent.Show", obj)
        except Exception:
            pass
        return False


WATCH = None


def dump(tag):
    log("")
    log("--- 顶层可见快照 [%s] ---" % tag)
    n = 0
    for w in QApplication.topLevelWidgets():
        try:
            if not w.isVisible():
                continue
            n += 1
            sus = "  <== 可疑" if (w.parent() is None and w.width() <= 340
                                   and w.height() <= 240) else ""
            log("  %s%s" % (describe(w), sus))
        except Exception:
            pass
    log("  可见顶层 %d 个" % n)


def click_at(x, y):
    u32.SetCursorPos(int(x), int(y))
    time.sleep(0.12)
    u32.mouse_event(2, 0, 0, 0, 0)
    u32.mouse_event(4, 0, 0, 0, 0)


def find_win():
    app = QApplication.instance()
    for w in app.topLevelWidgets():
        if type(w).__name__ == "MainWindow":
            return w
    return None


def phase_click_lib():
    win = find_win()
    if win is None:
        log("!! 没有 MainWindow")
        return
    log("")
    log("[phase] 真鼠标点击侧栏媒体库行")
    try:
        rows = []
        for w in win.sidebar.findChildren(QWidget):
            txt = ""
            try:
                txt = w.text() or ""
            except Exception:
                pass
            if "Javlibrary" in txt:
                rows.append((w, txt))
        log("  找到含 Javlibrary 的控件 %d 个：%s"
            % (len(rows), [(type(a).__name__, b[:24], a.width(), a.height()) for a, b in rows]))
        target = None
        for a, b in rows:
            if type(a).__name__ == "QPushButton":
                target = a
                break
        if target is None and rows:
            target = rows[0][0]
        if target is None:
            log("  !! 没找到目标")
            return
        g = target.mapToGlobal(target.rect().center())
        log("  目标 %s @global (%d,%d)" % (type(target).__name__, g.x(), g.y()))
        click_at(g.x(), g.y())
    except Exception as e:
        log("  异常 %r" % (e,))
    QTimer.singleShot(2500, lambda: (dump("点击媒体库后"), phase_tools()))


def phase_tools():
    win = find_win()
    log("")
    log("[phase] 点「工具」再关掉")
    try:
        btns = [b for b in win.findChildren(QWidget)
                if type(b).__name__ == "QPushButton" and (b.text() or "").strip() == "工具"]
        if btns:
            g = btns[0].mapToGlobal(btns[0].rect().center())
            log("  工具按钮 @(%d,%d)" % (g.x(), g.y()))
            click_at(g.x(), g.y())
    except Exception as e:
        log("  异常 %r" % (e,))
    QTimer.singleShot(2200, phase_close)


def phase_close():
    app = QApplication.instance()
    log("")
    log("[phase] 关闭工具窗")
    for w in app.topLevelWidgets():
        if type(w).__name__ == "SettingsDialog":
            log("  close %s" % describe(w))
            try:
                w.close()
            except Exception:
                pass
    QTimer.singleShot(1500, finish)


def finish():
    app = QApplication.instance()
    dump("final")
    log("")
    log("=== 命中 %d 条（真正无父顶层小窗）===" % len(HITS))
    for tag, d, _ in HITS:
        log("  [%s] %s" % (tag, d))
    log("CLICK_LIB_DONE")
    LOG.flush()
    app.quit()


def drive():
    app = QApplication.instance()
    global WATCH
    WATCH = ShowWatch(app)
    app.installEventFilter(WATCH)
    QTimer.singleShot(4200, phase_click_lib)
    QTimer.singleShot(14000, finish)


_orig_exec = QApplication.exec


def exec_hook(self=None, *a, **kw):
    drive()
    try:
        return _orig_exec()
    except TypeError:
        return _orig_exec(self)


QApplication.exec = exec_hook

import runpy                                                  # noqa: E402
try:
    runpy.run_path(os.path.join(SRC, "main.py"), run_name="__main__")
except SystemExit:
    pass
except Exception:
    log("EXC " + traceback.format_exc())
LOG.flush()
print("DONE")
