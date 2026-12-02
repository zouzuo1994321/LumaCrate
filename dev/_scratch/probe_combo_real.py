# -*- coding: utf-8 -*-
"""用**真实工具窗**量下拉弹层四角在屏幕上的实际颜色（不是 grab，是合成后的屏幕像素）。

为什么必须屏幕抓：`popup.grab()` 只反映「控件自己画了什么」。用户看到的黑角来自
**窗口表面**（backing store）——控件没画 = 那里露出的是窗口底衬。实测四角 alpha 全 0，
屏幕上却是 `#1f1f22`（比身后的组框更深）→ 视觉上就是黑角。

变体（每个变体都新建一个 SettingsDialog，保证弹层容器是全新的、属性在首次 show 前设好）：
  A 现状（只 WA_TranslucentBackground）
  B + 容器自身 `background:transparent; border:none`
  C + 容器内 QFrame 也透明
判据：角点颜色 ≈ 身后页面颜色 → 成功；明显更暗 → 仍有黑角。
"""
import os
import sys

os.environ["LMC_NO_SPLASH"] = "1"
os.environ["LMC_NO_SYSMON"] = "1"
ROOT = r"E:\【01】自研软件\【26-19】本地影视中心"
sys.path.insert(0, os.path.join(ROOT, "src"))
os.chdir(os.path.join(ROOT, "src"))
TMP = r"C:/Users/zouzu/AppData/Local/Temp/lmc_combo"
os.makedirs(TMP, exist_ok=True)
import applog                                                        # noqa: E402
applog.base_dir = lambda: TMP

from PySide6.QtCore import Qt, QPoint                                 # noqa: E402
from PySide6.QtWidgets import QApplication, QFrame                    # noqa: E402
from PySide6.QtGui import QFontDatabase                               # noqa: E402

app = QApplication(sys.argv)
for f in (r"C:/Windows/Fonts/msyh.ttc",):
    if os.path.exists(f):
        QFontDatabase.addApplicationFont(f)

import main_window as mw                                              # noqa: E402
import uiwin                                                          # noqa: E402
import ui_settings                                                    # noqa: E402

mw.load_style(app)
SHOT = os.path.join(TMP, "real")
os.makedirs(SHOT, exist_ok=True)

ORIG_POLISH = uiwin.polish_combo


def polish_b(combo):
    ORIG_POLISH(combo)
    try:
        w = combo.view().window()
        if w is not None and w is not combo:
            w.setStyleSheet("background: transparent; border: none;")
    except Exception:
        pass


def polish_c(combo):
    polish_b(combo)
    try:
        w = combo.view().window()
        for fr in w.findChildren(QFrame):
            fr.setStyleSheet("background: transparent; border: none;")
    except Exception:
        pass


def polish_d(combo):
    """变体 D：**动一次 windowFlags**。

    参照物是 `uiwin.bare()` —— QMenu 的黑角用它修好了。它比 polish_combo 多了
    `setWindowFlags(FramelessWindowHint | NoDropShadowWindowHint)`，
    而**改 windowFlags 会销毁并重建平台窗口**，`WA_TranslucentBackground` 才会真正生效。
    combo 的弹层容器只设了属性、没动旗标 → 平台窗口若已创建，属性等于没设。
    """
    try:
        w = combo.view().window()
        if w is None or w is combo:
            return
        w.setWindowFlags(w.windowFlags() | Qt.FramelessWindowHint
                         | Qt.NoDropShadowWindowHint)
        w.setAttribute(Qt.WA_TranslucentBackground, True)
        w.setAutoFillBackground(False)
        w.setStyleSheet("background: transparent; border: none;")
    except Exception:
        pass


def probe(name, shot_name):
    """开一个新工具窗 → 服务管理页 → 打开「缩略图质量」下拉 → 屏幕抓该区域。"""
    dlg = ui_settings.SettingsDialog()
    dlg.resize(1200, 860)
    dlg.move(120, 30)          # ⚠ 默认位置会落到 1080 屏外，弹层跟着出屏 → 屏幕抓取全是垃圾
    dlg.show()
    for _ in range(20):
        app.processEvents()
    dlg._show("服务管理")
    for _ in range(30):
        app.processEvents()
    combo = dlg.cb_thumb_q
    # 「缩略图质量」在页面底部，弹层会掉到屏幕外 → 把它滚进视口再弹
    try:
        page = dlg.stack.currentWidget()
        if hasattr(page, "ensureWidgetVisible"):
            page.ensureWidgetVisible(combo, 30, 30)
            for _ in range(10):
                app.processEvents()
            print("   [滚动] 已把目标下拉框滚进视口", flush=True)
        else:
            print("   [滚动] 当前页不是滚动区：%s" % type(page).__name__, flush=True)
    except Exception as e:
        print("   [warn] 滚动失败：%s" % e, flush=True)
    popup = combo.view().window()
    combo.showPopup()
    for _ in range(40):
        app.processEvents()

    gp = popup.mapToGlobal(QPoint(0, 0))
    w, h = popup.width(), popup.height()
    scr = app.primaryScreen()
    # 整块（含弹层外一圈）一起抓，便于把「角点」与「身后页面」对比
    pad = 24
    big = scr.grabWindow(0, gp.x() - pad, gp.y() - pad, w + 2 * pad, h + 2 * pad)
    path = os.path.join(SHOT, shot_name + ".png")
    big.save(path)
    img = big.toImage()

    def at(x, y):
        c = img.pixelColor(x, y)
        return "(%d,%d,%d)" % (c.red(), c.green(), c.blue())

    def lum(x, y):
        c = img.pixelColor(x, y)
        return (c.red() + c.green() + c.blue()) / 3.0

    corners = {"LT": (pad + 2, pad + 2), "RT": (pad + w - 3, pad + 2),
               "LB": (pad + 2, pad + h - 3), "RB": (pad + w - 3, pad + h - 3)}
    ref = (2, 2)                       # 弹层外、左上角（= 身后页面）
    print("\n[%s] popup %dx%d @(%d,%d)" % (name, w, h, gp.x(), gp.y()), flush=True)
    print("   身后页面 ref=%s lum=%.1f" % (at(*ref), lum(*ref)), flush=True)
    for k, (x, y) in corners.items():
        print("   角 %s %s lum=%.1f" % (k, at(x, y), lum(x, y)), flush=True)
    print("   图 %s" % path, flush=True)
    combo.hidePopup()
    app.processEvents()
    dlg.close()
    dlg.deleteLater()
    for _ in range(10):
        app.processEvents()


probe("A 现状", "A_baseline")
uiwin.polish_combo = polish_b
probe("B 容器 stylesheet", "B_container_css")
uiwin.polish_combo = polish_d
probe("D 动 windowFlags + 透明", "D_flags")
uiwin.polish_combo = ORIG_POLISH
print("\n[DONE]", flush=True)
