# -*- coding: utf-8 -*-
"""复现冒烟里那条「滚一行只新建约一行卡片」为什么变 0 张。"""
import os
import sys
import io

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["LMC_NO_SYSMON"] = "1"
ROOT = r"E:/【01】自研软件/【26-19】本地影视中心"
sys.path.insert(0, os.path.join(ROOT, "src"))
sys.path.insert(0, os.path.join(ROOT, "dev"))

from PySide6.QtWidgets import QApplication, QScrollArea, QWidget, QVBoxLayout, QFrame

app = QApplication(sys.argv)
import main_window as mw

data = [{"id": i, "title": "V%d" % i} for i in range(3000)]


class _Box(QFrame):
    def __init__(self):
        super().__init__()
        self.setFixedSize(200, 120)


sc = QScrollArea(); host = QWidget(); lay = QVBoxLayout(host)
lay.setContentsMargins(0, 0, 0, 0)
g = mw.LazyGrid(lambda o, l: data[o:o + l], lambda it: _Box(), len(data),
                kind="media", virtual=True)
lay.addWidget(g); sc.setWidget(host); sc.setWidgetResizable(True)
sc.resize(900, 700); sc.show()
for _ in range(6):
    app.processEvents()
g.attach_scroll(sc.verticalScrollBar(), sc.viewport())
g._render()
for _ in range(3):
    app.processEvents()

print("row_h=%r  vh=%r  cols=%d  cols_now=%d" % (g._row_h, g._vh, g._cols, g._cols_now))
print("cards=%d  built=%d  window=%s  key=%s" % (len(g._cards), len(g._built),
                                                 g._window, g._win_key))
sb = sc.verticalScrollBar()
print("sb value=%d max=%d page=%d" % (sb.value(), sb.maximum(), sb.pageStep()))

made = []
_orig = g._make
g._make = lambda it: (made.append(1), _orig(it))[1]
want = int(sb.value() + g._row_h)
sb.setValue(want)
print("setValue -> want=%d got=%d" % (want, sb.value()))
for _ in range(3):
    app.processEvents()
g._render()
print("新建 %d 张  cards=%d  window=%s  key_changed=%s"
      % (len(made), len(g._cards), g._window, g._win_key))
print("DONE")
