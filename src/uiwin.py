# -*- coding: utf-8 -*-
"""顶层浮层的圆角收尾（v2.0.12）。

## 问题：圆角外那一圈黑框

QSS 给 `QMenu` / `QDialog` 这类东西写了 `border-radius`，但**它们是顶层窗口**，
而窗口表面（backing store）永远是不透明的。`QStyleSheetStyle` 只把 background
画在圆角路径**里面**，路径外面**没有任何东西去绘制** → 露出窗口表面本身，
在 Windows 上就是**纯黑**。用户看到的就是「圆角外有黑框」。

同一条根因还干掉半透明：`rgba(24, 24, 27, 232)` 会被压在黑底上合成，
整体比设计值暗一大截（这也是「弹层比设计稿黑」的老问题）。

## 修法

给这些窗口开 `WA_TranslucentBackground`：圆角外真的透明，rgba 底也真的叠在
「后面那块界面」上。

三个硬前提（缺一条就白改）：

1. **必须在窗口创建之前设**。Show 之后再 `setAttribute(WA_TranslucentBackground)`
   Qt 不会重建平台窗口，等于没设 → 所以菜单统一走 `uiwin.menu()` 建，
   别在别处直接 `QMenu(parent)`。
2. **必须加 `FramelessWindowHint`**：有系统边框时，边框/标题区仍是实心，圆角被它压住。
3. **必须加 `NoDropShadowWindowHint`**：半透明窗口 + 系统投影时，DWM 按**矩形**外围
   画阴影 → 圆角外又出现一圈更深的方形晕，用户照样会说「有黑框」。
   代价是没有系统投影；界面语言本来就靠 1px 亮描边分隔，观感没差。
4. 顺手关掉 `autoFillBackground`：它会拿调色板把**整个矩形**刷一遍，圆角又变回黑角。

## 不是浮层就别用

主窗（`MainWindow`）**不要**开：它整窗不透明（磨砂是应用内自绘的，见 veil.py），
一旦开成半透明，DWM 会把窗口当图层合成，滚动时反而露黑背。
"""
import sys

from PySide6.QtCore import QEvent, QObject, Qt, QTimer
from PySide6.QtWidgets import QApplication, QComboBox, QMenu


def bare(w):
    """把顶层浮层改成「圆角外真透明」。返回入参，方便链式写。"""
    w.setWindowFlags(w.windowFlags() | Qt.FramelessWindowHint
                     | Qt.NoDropShadowWindowHint)
    w.setAttribute(Qt.WA_TranslucentBackground, True)
    w.setAutoFillBackground(False)
    return w


def menu(parent=None):
    """建一个「圆角外透明」的右键菜单。子菜单要再套一次 `bare()`。"""
    return bare(QMenu(parent))


# ---------- v2.1.6：QComboBox 下拉弹层的圆角黑角 ----------
# 弹层**不是** combo 自己，而是 Qt 内部的 `QComboBoxPrivateContainer`（顶层 Popup
# 窗口），拿不到 Python 子类，所以没法像 QMenu 那样在构造处套 `bare()`。
# 好在它**在 QComboBox 构造时就已创建**（只是还没 show），
# `combo.view().window()` 立刻就能拿到 —— 赶在第一次弹开之前把属性设好即可。
# 它本身就带 FramelessWindowHint + NoDropShadowWindowHint（Qt 源码里设的），
# 唯一缺的就是 WA_TranslucentBackground，这正是圆角外那圈纯黑的来源。
# ---------- v2.1.7 / 0155：DWM 给弹层窗口画的边框 + 投影 ----------
#
# 「黑框」第四次复发后，这一轮改用**用户录屏逐帧量像素**才定案。
# 真机录屏（设置窗「界面语言」弹层，DPR=1.0）底部竖直剖面：
#
#     描边 #3e3d42(62) → #1a191c(26) ×5 → #100f12(16) → #0c0b0e(12)
#     → #111013(17) → #131215(19) → #18171a(24，页面底色)
#
# 也就是描边之外还有 **16px 的暗带（亮度 15~19）**，而页面底色是 37 ——
# 比背景暗 18~22，横向贯穿整个弹层宽度，用户读作「一圈黑框」。
# 0154 的 `padding:0` 修的是**窗口内部**那 6px（确实修掉了），但这圈在窗口**外面**。
#
# 三条排除性证据（`dev/_scratch/probe_dwm2.py`，真 SettingsDialog + 1:1 抓图）：
#   · 窗口类 = `Qt6112QWindowPopupDropShadowSaveBits`，GCL_STYLE 含 CS_DROPSHADOW；
#     但用 SetClassLongPtr 清掉它之后，像素**逐点完全不变** → 不是它在画。
#   · `PrintWindow(PW_RENDERFULLCONTENT)` 抓窗口自身：底部最后 9 行是**纯填充色**、
#     没有任何内衬 → 暗带确实在窗口之外。
#   · 设 DWM 三个属性后：
#       底部 16px 的 15~19  →  3px 的 31/43 → 24（页面底色）
#       顶部 37→32 的渐变    →  恒定 37（阴影彻底消失）
#
# ⚠ 全程只用 `DwmSetWindowAttribute` + `SetWindowPos`，**绝不碰 windowFlags**：
#   0151 用 `setWindowFlags` 把这个「窗口化子控件」重落成普通顶层窗口，
#   结果每切一页多一个空窗口（用户录屏实证，见 polish_combo 的踩坑记录）。
# ⚠ 三个属性都做容错：Win10 不认识 33/34，`DwmSetWindowAttribute` 会返回
#   E_INVALIDARG，忽略即可；非 Windows 平台直接 return False。

DWMWA_NCRENDERING_POLICY = 2
DWMNCRP_DISABLED = 1
DWMWA_WINDOW_CORNER_PREFERENCE = 33
DWMWCP_DONOTROUND = 1
DWMWCP_ROUND = 2
DWMWA_BORDER_COLOR = 34
DWMWA_COLOR_NONE = 0xFFFFFFFE


def win11():
    """Win11（build ≥ 22000）才有 `DWMWA_WINDOW_CORNER_PREFERENCE`。"""
    try:
        return sys.getwindowsversion().build >= 22000
    except Exception:
        return False


def popup_radius():
    """弹层圆角半径（逻辑 px）。Win11 走 DWM 圆角 8px，其它系统退回直角。

    ★ 这个 8 必须和 DWM 的**物理**圆角严格相等：DWM 的半径是 8 物理 px × 缩放，
      而 QSS 的 px 是逻辑 px（Qt 会自己乘 DPR）→ 两边在任意 DPI 下都等于 8 逻辑 px。
      对不上会露出 1~2px 的黑角（见下方 0159 段）。返回 0 表示走直角。
    """
    return 8 if win11() else 0


def no_dwm_frame(hwnd, round_corners=True):
    """关掉 DWM 给这个窗口画的边框 / 非客户区渲染，并按需**打开系统圆角**。

    只作用于**顶层浮层窗口**，不动任何 Qt 属性、不重建窗口。
    `round_corners=True` 时把圆角偏好设成 ROUND（Win11 才认，见 0159 段）。
    """
    if not sys.platform.startswith("win") or not hwnd:
        return False
    try:
        import ctypes
        import ctypes.wintypes as wt
    except Exception:
        return False
    ok = False
    try:
        dwm = ctypes.windll.dwmapi
    except Exception:
        return False
    for attr, val in ((DWMWA_NCRENDERING_POLICY, DWMNCRP_DISABLED),
                      (DWMWA_WINDOW_CORNER_PREFERENCE,
                       DWMWCP_ROUND if (round_corners and win11()) else DWMWCP_DONOTROUND),
                      (DWMWA_BORDER_COLOR, DWMWA_COLOR_NONE)):
        try:
            v = ctypes.c_uint32(val & 0xFFFFFFFF)
            hr = dwm.DwmSetWindowAttribute(wt.HWND(int(hwnd)), attr,
                                           ctypes.byref(v), ctypes.sizeof(v))
            if hr == 0:
                ok = True
        except Exception:
            pass
    # 让 DWM 重算非客户区（不改尺寸/位置/层叠/激活，所以不会闪、不会抢焦点）
    try:
        ctypes.windll.user32.SetWindowPos(
            wt.HWND(int(hwnd)), 0, 0, 0, 0, 0,
            0x0001 | 0x0002 | 0x0004 | 0x0020)
    except Exception:
        pass
    return ok


def polish_combo(combo):
    """★ v2.1.7 / 0158：给 combo 的**弹层容器**上皮肤（见下方长注释）。

    只做一件事：`paint_combo_popup(combo.view().window())`。
    ⚠ v2.1.6 的两条老路仍然是禁忌（实测翻车，别回退）：
      · 设 `WA_TranslucentBackground` + 关 autoFillBackground → 弹层整块纯黑；
      · 改 `setWindowFlags` → 每切一页多一个带标题栏的空窗口。
    """
    try:
        return paint_combo_popup(combo.view().window())
    except Exception:
        return False


# ---------- v2.1.7 / 0158：「黑框」**真因**（用户第六次反馈后定案） ----------
#
# 前四轮（0154 padding / 0155 DWM / 0156 样式自检 / 探针矩阵）全在 QSS、DWM、
# 容器 layout 上找原因，全部证伪。这轮换了个入口，才把因果链接上：
#
# **病根是 `main.py` 把全局 QStyle 设成了 Fusion。**
#   `QFusionStyle::styleHint(SH_ComboBox_Popup)` 返回 **1**（模仿 macOS 的
#   「菜单式弹层」），Qt 于是走 `QComboBoxPrivateContainer` 的 popup 分支：
#   给容器上下各留 6px 当**滚动箭头（QComboBoxPrivateScroller）**的槽位 ——
#   列表撑满时箭头隐藏，但那 6px 槽位照样留着，露出容器自己的底色 #1a1a1d(26)。
#
# 实测（同一台机、同一段代码，只换 style，1:1 屏幕抓图逐像素比对）：
#   原生 style（SH_ComboBox_Popup=0）
#       view.geometry = (0, 0, 1028×477)   view 与容器同尺寸 → 无环
#       y=+0 #3f3f44 描边 → +1..+2 面板 → 条目
#   Fusion（SH_ComboBox_Popup=1）
#       view.geometry = (0, 6, 1028×477)   ← 上下各让出 6px
#       y=+0 #101012(16) → +1..+5 #1a1a1d(26) ×5 → +6 描边 #3e3e43(62)
#       → +7 #222225 → +8..+30 首项高亮 #29292e → +32 条目区 #2e2e37
#   **最后这段与用户裁图（1028×489，DPR=1.0）逐像素完全一致**，因果链闭合。
#   之前所有离屏探针都自建 QApplication、没设 style，所以永远落在「没问题」的分支
#   —— 这正是用户反复说「你们测试和打包前都正常，真机就有问题」的由来：
#   不是 frozen 的锅，是 **探针没复刻 `main.py` 的 style**。
#
# 修法取舍（四条路都实测过，像素级对比见 docs/优化报告-v2.1.7.md 第十四节）：
#   A `QProxyStyle` 把 SH_ComboBox_Popup 改回 0 —— 环没了，但弹层改走普通列表分支：
#     行高 25→17、`maxVisibleItems`（默认 10）开始生效，19 项被压成 10 行 + 滚动条，
#     观感明显变差。否决。
#   B **让 view 撑满容器** —— 视觉上最理想（环消失、圆角与行高全保留），但
#     `QComboBoxPrivateContainer` 在 view 的 Resize 里会立刻把 6px 重排回去，
#     时机会撞上 `showPopup()` 的收尾，实测会把 view **销毁重建**
#     （`RuntimeError: Internal QListView already deleted`）。否决。
#   C 只改容器 palette + autoFillBackground —— 叠完那一层 4% 白得到 #32323b(50)，
#     与面板 #2e2e37(46) 仍有色差，等于把「黑框」换成「灰框」。否决。
#   D **给容器上样式**（本函数）—— 容器刷成 #2e2e37、描边挪到窗口边缘、view 的
#     圆角描边取消（否则 6px 内缩会出现第二道弧线）。实测剖面：
#        y=+0 #47474f(71) 描边（贴边） → +1..+6 #2e2e37(46) ×6 → +7 首项
#     全幅同色、四角无黑、行高 25 与 19 项全展开都不变。✔ 采用。
#
# ⚠ 用 **widget 级 `setStyleSheet` + ID 选择器**，不要走 app 级 QSS：
#   实测 app 级 `QFrame#ComboPopup{…}` 对这个容器**逐像素无效**（内部窗口不走
#   应用样式表的 background 分支），而 widget 级一次就生效。
# ⚠ 选择器必须带 ID（`#LmcComboPopup`）。早期写成裸 `QFrame{…}` 会连带命中
#   view（QListView 也是 QFrame 子孙），把它的描边整条抹掉 —— 这次是**故意**
#   在第二条规则里只针对 view 抹掉，其它 QFrame 一律不碰。
# ---------- v2.1.8 / 0159：方案 D 丢了圆角 → 用「DWM 系统圆角 + QSS 对齐」补回来 ----------
#
# 用户的验收只有一句：「黑框没了，但是圆角也没了」。原因很直白：方案 D 为了让那 6px
# 槽位不露黑，把 view 的圆角描边整条取消、容器自己只留 1px 直角描边 → 弹层变矩形。
#
# 这一轮把「圆角」当成一个**窗口级**问题重做（容器是顶层窗口，QSS 的 border-radius
# 只把背景画在圆角路径**里面**，路径以外没有任何像素被画 → 仍然露出窗口表面本身）。
# 四条路，全部 1:1 屏幕抓图逐像素实测（`dev/_scratch/probe_round*.py`）：
#
#   R5 容器 QSS 写 border-radius:10 但不开半透明
#      → 四角仍是 46(面板色) 直角：圆角路径外的像素被容器的自动填充补上了，等于没写。
#   R8 开 WA_TranslucentBackground（哪怕赶在首次弹开之前就设）
#      → 角上出现 #000000 的**黑弧**（AA 混合的落点是窗口表面而不是后面的界面）——
#        这正是 v2.1.6 那次「弹层整块纯黑」的同一条死路，永久否决。
#   R2/R4 用 setMask(QRegion 圆角) 做窗口级裁剪
#      → 窗口外确实是页面底色（无黑框），但 QRegion 是**二值**的：弧线是 1px 台阶，
#        且角内会留一块 #252525 的暗斑（实测 8×8），比直角更难看。否决。
#   R1 **让 DWM 画圆角**（DWMWA_WINDOW_CORNER_PREFERENCE = ROUND）
#      → Win11 用系统级抗锯齿裁窗口，弧线平滑、角外只有 6px 的柔和阴影（31→25 缓变）。
#        ✔ 采用。
#
# ⚠ 但只开 DWM 圆角时，容器那圈 1px 描边是**直角**多边形，会被圆角裁掉 → 弧线上没描边。
#   修法是把 QSS 的 `border-radius` 设成 **8px**，和 DWM 的圆角半径严格相等：
#   DWM 的半径 = 8 物理 px × 缩放，QSS 的 px 是逻辑 px（Qt 乘 DPR）→ 任意 DPI 下重合。
#   实测（`probe_round5.py`）：
#     radius 7  → 弧线内侧多出 1px 面板色环（描边缩在圆角里面）
#     radius 8  → 描边严丝合缝贴着弧线，四角无黑       ✔
#     radius 9  → 描边有 1px 探出裁剪区，极角上露黑点
#
# ⚠ DWM 圆角只在 Win11 有（build ≥ 22000）。Win10 上属性被拒 + 不裁剪，此时 QSS 若还写
#   8px 就会在直角窗口里留下 4 个黑角 → 所以半径由 `popup_radius()` 按系统给，非 Win11
#   返回 0（回到 0158 的直角，但绝不带黑框）。
#
# ⚠ 圆角属性**必须在窗口映射之后再设**：`probe_round4.py` 里 w6 在 `showPopup()` 之前
#   预设三个 DWM 属性，抓图与未设时逐像素完全一致（DWM 在映射时把它们重置了）。
def paint_combo_popup(cont, radius=None):
    """把弹层容器刷成面板色、描边贴到窗口边缘、四角跟随系统圆角。返回是否首次生效。"""
    try:
        if cont.property("lmcPopupPainted"):
            return False
        r = popup_radius() if radius is None else int(radius)
        cont.setObjectName("LmcComboPopup")
        cont.setStyleSheet(
            "#LmcComboPopup { background: #2e2e37;"
            " border: 1px solid rgba(255, 255, 255, 0.12);"
            + (" border-radius: %dpx;" % r if r > 0 else "") +
            " }"
            "#LmcComboPopup QAbstractItemView { border: 0px; border-radius: 0px; }")
        cont.setProperty("lmcPopupPainted", True)
        return True
    except Exception:
        return False


class ComboPolishFilter(QObject):
    """在 combo / 弹层窗口**显示时**做三件事：

    1. `polish_combo(combo)`：给弹层容器上皮肤（0158，见上方长注释）；
    2. `no_dwm_frame()`：关掉 DWM 画在窗口之外的边框 + 投影（0155）；
    3. 容器 Show 时补一次上皮肤 —— 兜住「没 show 过 combo 就直接 showPopup」的路径。

    为什么不直接拿 `combo.view().window()` 提前设：
    弹层容器确实是 combo 构造时就创建了，但那时它的 HWND 还没 `winId()` 出来，
    `DwmSetWindowAttribute` 拿不到有效句柄；等 `QEvent.Show` 到达时窗口已映射，
    句柄一定存在。而且 Qt 复用同一个容器窗口，**只需命中第一次**。
    """

    def eventFilter(self, obj, ev):
        if ev.type() != QEvent.Show:
            return False
        try:
            if isinstance(obj, QComboBox):
                polish_combo(obj)
            elif obj.isWindow() and isinstance(obj.parent(), QComboBox):
                # 命中 QComboBoxPrivateContainer（父是 combo、自身是顶层窗口）
                paint_combo_popup(obj)
                no_dwm_frame(obj.winId())
                # ★ 0159：圆角属性必须在窗口**映射之后**才认（Show 里设会被 DWM 重置），
                #   所以再排一次 0ms 后的补设；捕获 widget 而不是 hwnd，控件没了会抛
                #   RuntimeError 被吞掉，绝不会误伤复用了同一句柄的别的窗口。
                QTimer.singleShot(0, lambda w=obj: _reinforce_dwm(w))
        except Exception:
            pass
        return False


_FILTER = None       # 模块级持有引用，否则被 GC 后过滤器静默失效


def _reinforce_dwm(w):
    """弹层映射完成后再补一次 DWM 属性（Show 里设的会被映射重置，见 0159 段）。"""
    try:
        no_dwm_frame(w.winId())
    except Exception:
        pass


def install(app=None):
    """装上 combo 弹层修正过滤器（在 QApplication 建好之后调一次）。"""
    global _FILTER
    if _FILTER is not None:
        return _FILTER
    if app is None:
        app = QApplication.instance()
    if app is None:
        return None
    try:
        _FILTER = ComboPolishFilter(app)
        app.installEventFilter(_FILTER)
    except Exception:
        _FILTER = None
    return _FILTER
