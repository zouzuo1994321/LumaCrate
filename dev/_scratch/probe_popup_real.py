# -*- coding: utf-8 -*-
"""真桌面：打开设置窗「外观 → 主题模式」的下拉弹层，抓 1:1 像素并解剖弹层容器。"""
import io
import os
import sys

ROOT = r"E:\【01】自研软件\【26-19】本地影视中心"
sys.path.insert(0, os.path.join(ROOT, "src"))
os.chdir(os.path.join(ROOT, "src"))
os.environ["LMC_NO_SYSMON"] = "1"

OUT = r"C:/Users/zouzu/AppData/Local/Temp/v217c"
os.makedirs(OUT, exist_ok=True)

from PySide6.QtCore import Qt, QTimer                          # noqa: E402
from PySide6.QtGui import QFontDatabase, QGuiApplication        # noqa: E402
from PySide6.QtWidgets import (QApplication, QComboBox, QWidget,  # noqa: E402
                               QListWidget, QStackedWidget)

LOG = io.open(r"C:/Users/zouzu/AppData/Local/Temp/popup_real.log", "w", encoding="utf-8", buffering=1)


def log(*a):
    LOG.write(" ".join(str(x) for x in a) + "\n")


app = QApplication(sys.argv)
QFontDatabase.addApplicationFont("C:/Windows/Fonts/msyh.ttc")

import main_window as mw                                        # noqa: E402
import ui_settings                                              # noqa: E402

mw.load_style(app)

sq = None


def start():
    global sq
    log("=== 建造真实 SettingsDialog ===")
    dlg = ui_settings.SettingsDialog(None)
    dlg.resize(1320, 960)
    dlg.show()
    for _ in range(40):
        app.processEvents()

    combo = getattr(dlg, "ap_mode", None)
    log("ap_mode =", type(combo).__name__ if combo else None)
    if combo is None:
        combos = dlg.findChildren(QComboBox)
        log("  退回：全部 combo %d 个，items 示例 %s"
            % (len(combos), [[c.itemText(i) for i in range(min(3, c.count()))] for c in combos[:8]]))
        for c in combos:
            txts = [c.itemText(i) for i in range(c.count())]
            if any(t in ("深色", "浅色", "跟随系统") for t in txts):
                combo = c
                log("  选中有主题项的 combo，items=%s" % txts)
                break
    if combo is None:
        log("!! 没找到主题 combo")
        return finish()

    # 让 combo 所在页可见
    try:
        stack = dlg.findChild(QStackedWidget)
        page = combo
        while page is not None and page.parent() is not None and page.parent() is not stack:
            page = page.parent()
        if stack is not None and page is not None:
            stack.setCurrentWidget(page)
            log("  已切到 combo 所在页 %s" % type(page).__name__)
        for _ in range(20):
            app.processEvents()
    except Exception as e:
        log("  切页异常 %r" % (e,))

    g = combo.mapToGlobal(combo.rect().center())
    log("combo @global (%d,%d)  size=%dx%d  items=%d"
        % (g.x(), g.y(), combo.width(), combo.height(), combo.count()))

    # 解剖弹层容器
    view = combo.view()
    cont = view.window()
    pal = cont.palette()
    log("")
    log("--- 弹层容器 ---")
    log("  view      class=%s size=%dx%d" % (type(view).__name__, view.width(), view.height()))
    log("  container class=%s size=%dx%d isWindow=%s flags=%s"
        % (type(cont).__name__, cont.width(), cont.height(), cont.isWindow(), int(cont.windowFlags())))
    log("  WA_TranslucentBackground = %s" % cont.testAttribute(Qt.WA_TranslucentBackground))
    log("  autoFillBackground       = %s" % cont.autoFillBackground())
    log("  palette Window  = %s" % pal.color(pal.ColorRole.Window).name())
    log("  palette Base    = %s" % pal.color(pal.ColorRole.Base).name())
    log("  palette Text    = %s" % pal.color(pal.ColorRole.Text).name())
    log("  container.styleSheet = %r" % cont.styleSheet())
    log("  view.styleSheet      = %r" % view.styleSheet())
    log("  view.palette Base    = %s" % view.palette().color(view.palette().ColorRole.Base).name())

    # 打开弹层
    combo.showPopup()
    for _ in range(60):
        app.processEvents()
    import time
    time.sleep(0.45)
    for _ in range(20):
        app.processEvents()

    fg = cont.frameGeometry()
    log("")
    log("  弹层 frameGeometry = (%d,%d) %dx%d" % (fg.x(), fg.y(), fg.width(), fg.height()))
    pad = 36
    img = QGuiApplication.primaryScreen().grabWindow(
        0, fg.x() - pad, fg.y() - pad, fg.width() + pad * 2, fg.height() + pad * 2).toImage()
    img.save(os.path.join(OUT, "popup_1x.png"))
    img.scaled(img.width() * 4, img.height() * 4, Qt.IgnoreAspectRatio,
               Qt.FastTransformation).save(os.path.join(OUT, "popup_4x.png"))
    log("  已存 popup_1x.png / popup_4x.png  (%dx%d)" % (img.width(), img.height()))

    # 量像素：把 frame 左上角映射回抓图坐标
    dpr = img.width() / float(fg.width() + pad * 2) if fg.width() else 1.0
    log("  devicePixelRatio ~ %.2f" % dpr)

    def px(dx, dy):
        """dx/dy 相对弹层左上角（逻辑 px）。"""
        x = int((pad + dx) * dpr)
        y = int((pad + dy) * dpr)
        x = max(0, min(img.width() - 1, x))
        y = max(0, min(img.height() - 1, y))
        c = img.pixelColor(x, y)
        return "(%3d,%3d) = #%02x%02x%02x a=%d" % (x, y, c.red(), c.green(), c.blue(), c.alpha())

    log("")
    log("--- 关键点位（相对弹层左上角）---")
    pts = [("外 3px 左上", -3, -3), ("外 1px 左上", -1, -1),
           ("角 (0,0)", 0, 0), ("角 (1,1)", 1, 1), ("角 (3,3)", 3, 3), ("角 (6,6)", 6, 6),
           ("上边中点外侧", fg.width() // 2, -3), ("上边中点", fg.width() // 2, 0),
           ("左边中点 (0,h/2)", 0, fg.height() // 2),
           ("内部 (12,12)", 12, 12), ("内部中点", fg.width() // 2, fg.height() // 2)]
    for name, dx, dy in pts:
        log("  %-18s %s" % (name, px(dx, dy)))

    # 角上 12x12 的亮度矩阵（判断圆角外是黑还是透）
    log("")
    log("--- 左上 10x10 像素（灰度）---")
    for dy in range(10):
        row = []
        for dx in range(10):
            x = int((pad + dx) * dpr)
            y = int((pad + dy) * dpr)
            c = img.pixelColor(x, y)
            row.append("%3d" % ((c.red() + c.green() + c.blue()) // 3))
        log("  " + " ".join(row))
    QTimer.singleShot(400, finish)


def finish():
    log("POPUP_REAL_DONE")
    LOG.flush()
    app.quit()


QTimer.singleShot(700, start)
app.exec()
LOG.close()
print("DONE")
