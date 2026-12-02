# -*- coding: utf-8 -*-
"""静态审计 v2：按各类控件实参语义判断是「文本」还是「parent」。

Qt 构造签名：
  QLabel(text, parent)            → parent 是第 2 个位置参数
  QPushButton(text, parent)       → 第 2 个
  QCheckBox(text, parent)         → 第 2 个
  QToolButton(parent)             → 第 1 个
  QWidget / QFrame / QGroupBox / QLineEdit / QComboBox / QScrollArea / QSlider
                                  → 第 1 个
判定：构造时 parent 缺失，且在**被 addWidget / setParent 之前**就 setVisible/show → 高危。
"""
import ast
import io
import os

SRC = r"E:/【01】自研软件/【26-19】本地影视中心/src"

# 类名 → parent 所在的位置参数下标（0 表示第一个位置参数就是 parent；1 表示第一个是文本）
PARENT_IDX = {
    "QLabel": 1, "QPushButton": 1, "QCheckBox": 1, "QRadioButton": 1,
    "QToolButton": 0, "QWidget": 0, "QFrame": 0, "QGroupBox": 0,
    "QLineEdit": 0, "QComboBox": 0, "QScrollArea": 0, "QSlider": 0,
    "QHBoxLayout": -1, "QVBoxLayout": -1,     # 布局不是控件，忽略
}
REPARENT = {"addWidget", "addLayout", "setParent", "insertWidget", "addTab",
            "setWidget", "addItem"}
SHOWERS = {"setVisible", "show", "setHidden", "raise_"}

rows = []


def key_of(node):
    """把赋值目标转成可比较的键：Name(id) 或 Attribute(self._x)。"""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        inner = node.value
        if isinstance(inner, ast.Name):
            return "%s.%s" % (inner.id, node.attr)
        return node.attr
    return None


for fn in sorted(os.listdir(SRC)):
    if not fn.endswith(".py"):
        continue
    path = os.path.join(SRC, fn)
    src = io.open(path, encoding="utf-8", errors="ignore").read()
    try:
        tree = ast.parse(src)
    except SyntaxError as e:
        rows.append((fn, 0, "PARSE-FAIL %s" % e))
        continue

    for func in ast.walk(tree):
        if not isinstance(func, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        created = {}
        for node in ast.walk(func):
            if not isinstance(node, ast.Assign) or not isinstance(node.value, ast.Call):
                continue
            call = node.value
            cls = getattr(call.func, "id", None) or getattr(call.func, "attr", None)
            if cls not in PARENT_IDX or PARENT_IDX[cls] < 0:
                continue
            idx = PARENT_IDX[cls]
            has_parent = len(call.args) > idx
            for kw in call.keywords:
                if kw.arg == "parent":
                    has_parent = True
            if has_parent:
                continue
            for t in node.targets:
                k = key_of(t)
                if k:
                    created.setdefault(k, (node.lineno, cls))
        if not created:
            continue

        events = []
        for node in ast.walk(func):
            if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
                continue
            k = key_of(node.func.value)
            if k is None:
                continue
            # 允许 self._crew 与 _crew 混用（局部别名）
            base = k.split(".")[-1]
            candidates = [x for x in created if x == k or x.split(".")[-1] == base]
            if not candidates:
                continue
            events.append((node.lineno, candidates[0], node.func.attr))
        events.sort()

        state = set()
        for lineno, base, attr in events:
            if base in state:
                continue
            if attr in REPARENT:
                state.add(base)
            elif attr in SHOWERS:
                rows.append((fn, created[base][0],
                             "%s = %s() 无 parent，却在被加入布局前 line %d 调了 .%s()"
                             % (base, created[base][1], lineno, attr)))

seen = set()
uniq = []
for r in rows:
    if r in seen:
        continue
    seen.add(r)
    uniq.append(r)

out = ["=== 无父控件「先显示后入布局」高危点 %d 处 ===" % len(uniq), ""]
for fn, lineno, msg in uniq:
    out.append("%s:%d  %s" % (fn, lineno, msg))
io.open(r"C:/Users/zouzu/AppData/Local/Temp/audit_parentless2.log", "w", encoding="utf-8").write("\n".join(out))
print("DONE", len(uniq))
