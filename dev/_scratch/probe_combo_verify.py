# -*- coding: utf-8 -*-
"""验证下拉弹层「圆角外」是否真透明：比**角点**与**弹层外 4px 处的页面**。

判据（同一个方向、同一条边，避免底色差异）：
  角点亮度 ≈ 弹层外页面亮度 → 圆角外透出的是页面 → 修好了
  角点明显更暗（≈0）→ 还是黑角
只取左上 / 右上两个角：弹层贴屏底时下半截会落到桌面，颜色不可比。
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
from PySide6.QtWidgets import QApplication                            # noqa: E402
from PySide6.QtGui import QFontDatabase                               # noqa: E402

app = QApplication(sys.argv)
for f in (r"C:/Windows/Fonts/msyh.ttc",):
    if os.path.exists(f):
        QFontDatabase.addApplicationFont(f)

import main_window as mw                                              # noqa: E402
import uiwin                                                          # noqa: E402
import ui_settings                                                    # noqa: E402

mw.load_style(app)
FIXED = uiwin.polish_combo


def measure(tag):
    dlg = ui_settings.SettingsDialog()
    dlg.resize(1200, 640)
    dlg.move(140, 40)
    dlg.show()
    for _ in range(20):
        app.processEvents()
    dlg._show("服务管理")
    for _ in range(25):
        app.processEvents()
    combo = dlg.cb_thumb_q
    page = dlg.stack.currentWidget()
    if hasattr(page, "ensureWidgetVisible"):
        page.ensureWidgetVisible(combo, 30, 30)
        for _ in range(10):
            app.processEvents()
    popup = combo.view().window()
    combo.showPopup()
    for _ in range(40):
        app.processEvents()

    gp = popup.mapToGlobal(QPoint(0, 0))
    w, h = popup.width(), popup.height()
    scr = app.primaryScreen()
    # pad 必须比「系统投影」更宽：阴影只有 ~8~10px，取 16 会把角点和参照点**都**罩进阴影里，
    # 两边一样暗 → Δ 很小 → 误判成「已修好」（本轮实际踩到）。
    pad = 60
    dpr = float(scr.devicePixelRatio() or 1.0)
    big = scr.grabWindow(0, gp.x() - pad, gp.y() - pad, w + 2 * pad, h + 2 * pad)
    path = os.path.join(TMP, "verify_%s.png" % tag)
    big.save(path)
    img = big.toImage()

    def lum(x, y):
        # ⚠ grabWindow 的入参是**逻辑坐标**，返回的 pixmap 是**物理像素**（本机 150% 缩放）。
        # 不乘 dpr 的话采样点会整体偏到 2/3 处，量出来的全是错的（本轮先踩了这一步）。
        xi, yi = int(round(x * dpr)), int(round(y * dpr))
        c = img.pixelColor(xi, yi)
        return (c.red() + c.green() + c.blue()) / 3.0, (c.red(), c.green(), c.blue())

    print("\n[%s] popup %dx%d @(%d,%d) 屏幕 %dx%d dpr=%.2f 图 %dx%d"
          % (tag, w, h, gp.x(), gp.y(), scr.size().width(), scr.size().height(),
             dpr, img.width(), img.height()), flush=True)
    ok = True
    for name, cx, cy in (("LT", pad + 1, pad + 1), ("RT", pad + w - 2, pad + 1)):
        cl, crgb = lum(cx, cy)
        # 参照：同一行、弹层左/右外侧 22px（页面上没有文字的位置）
        rx = pad - 22 if name == "LT" else pad + w + 22
        rl, rrgb = lum(rx, cy + 12)
        ok = ok and abs(cl - rl) <= 6
        print("   %s 角 rgb%s lum=%.1f ｜ 同排页外 rgb%s lum=%.1f ｜ Δ=%.1f"
              % (name, crgb, cl, rrgb, rl, abs(cl - rl)), flush=True)
    print("   -> %s（%s）" % ("圆角外无黑晕/真透明" if ok else "仍有黑角或黑晕",
                              path), flush=True)
    combo.hidePopup()
    app.processEvents()
    dlg.close()
    dlg.deleteLater()
    for _ in range(10):
        app.processEvents()
    return ok


uiwin.polish_combo = lambda c: None        # 基线：完全不处理
measure("A_无处理")
uiwin.polish_combo = FIXED                 # 现状（v2.1.7 修法）
measure("B_v217修法")
print("\n[DONE]", flush=True)
