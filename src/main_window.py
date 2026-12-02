# -*- coding: utf-8 -*-
"""流明盒 (LumaCrate) 主界面 (PySide6 原生，Emby 风格布局，不依赖浏览器)。"""
import os
import re
import json
import math
import html
import sys                         # v2.1.8：样式自检日志要读 sys.frozen
import time
import base64                      # v1.33.1：联系图标 logo 以 base64 内联
from collections import OrderedDict   # v2.1.2：图片缓存改 LRU（滚动卡顿）
from datetime import datetime

from PySide6.QtCore import (Qt, QThread, Signal, QTimer, QRect, QPoint, QSize, QRectF, QPointF,
                            QUrl, QObject, QEvent, QByteArray)
from PySide6.QtGui import (QPixmap, QKeySequence, QShortcut, QGuiApplication, QPainter,
                           QColor, QPen, QFont, QPainterPath, QPolygonF, QIcon,
                           QDesktopServices, QImage)
from PySide6.QtWidgets import (
    QMainWindow, QWidget, QHBoxLayout, QVBoxLayout, QLabel,
    QPushButton, QLineEdit, QListWidget, QListWidgetItem, QScrollArea,
    QGridLayout, QFrame, QDialog, QTextBrowser, QFileDialog, QMessageBox,
    QStackedWidget, QSizePolicy, QSpacerItem, QMenu, QInputDialog, QApplication,
    QCheckBox, QProgressBar, QComboBox, QLayout, QButtonGroup,
    QGraphicsDropShadowEffect, QDoubleSpinBox, QAbstractScrollArea,
)

import database as db
import version as ver
import scanner as scanner_mod
import player as player_mod
import config as cfg
import backdrop
import veil as veil_mod
import media_meta as mm
import applog
import recommend as rec_mod         # v1.34.0：推荐墙顶部「引导向量」要用来解析 / 取常量
import guide_translate as gt_mod    # v1.36.0：引导向量「中文 → 日文」候选（纯离线词表，叶子模块）
import sysmon                    # v1.27.0：侧栏「实时状态」面板（叶子模块，无循环导入）
from scan_ring import ScanRing   # v1.39.0（需求 3）：抽出到独立模块，工具窗导航复用
import i18n                      # v1.32.0：界面语言（叶子模块，无循环导入；查不到原样返回中文）
import glyphs                    # v2.0.1：QSS 用的 PNG 小图标（箭头 / 对勾），启动时现生成
import uiwin                     # v2.0.12：顶层浮层（菜单/弹层）圆角外要真透明，否则一圈黑框
import editfix                   # v2.0.14：输入框右键菜单走圆角壳 + 右侧清空小叉
import update_check as upd       # v2.2.1（反馈 2）：「关于」页的版本检测（纯标准库 + 一个 Qt 信号）
from ui_hero import (HeroView, circle_pixmap, cover_pixmap, placeholder_pixmap,
                     compact_button, cover_async, avatar_async)
import ui_hero as uhero            # v2.0.3（反馈 8）：卡片小字的身份配色与详情页共用真源
from ui_home import HomeListView
# ★ v2.2.2（0163 路线 2）：`ui_settings` **不再在启动时导入**。
#   实测它 410ms（整个 import 链里最贵的一个 —— 它会连带拉起 scraper /
#   browser_session / duplicates / insight），而主窗只有「工具」「新建/编辑媒体库」
#   才用得到它。启动路径上白等 410ms 毫无意义（用户反馈「优化启动时间」）。
#   改成第一次用到时导入，`main.py` 另在启动完成后用后台线程预热一份。
def _ui_settings():
    """懒取设置窗的两个类。第一次调用会付 410ms 导入成本（之后走 sys.modules）。"""
    from ui_settings import SettingsDialog as _SD, LibraryEditDialog as _LED
    return _SD, _LED

STYLE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "style.qss")
# v1.25.0（反馈 5）：当前「高亮色」的 RGB。由 render_style() 在每次重载样式表时刷新，
# 自绘控件（PosterCard / ActorCard 的选中描边、选中卡的外发光）读它取色 ——
# QSS 那边走令牌替换，两边拿到的必须是同一个值，否则描边和光晕会串色。
ACCENT_RGB = (0, 111, 238)

# v1.34.1 修复：QSpinBox / QDoubleSpinBox 的**最小可用宽度**见 `cfg.SPIN_MIN_W`。
# 此前引导行写 setFixedWidth(72)，比 Qt 实测 minimumSizeHint(131) 少 59px，
# 结果数字与箭头被挤在一格 → 数字贴边、右侧箭头被裁（用户截图红框处）。

POSTER_W, POSTER_H = 158, 236

# 影片卡分区尺寸：四项高度严格相加 = 卡片高，避免此前「内容 342 > 卡片 328」溢出，
# 导致小字区被裁到 21px、「导演」那一行永远看不见（v1.11.0 修复）。
# v1.11.1：副标题（年份/评分/画质）与演员/导演小字都进了「内容卡片」设置，
# 于是卡高必须按「实际渲染了哪些分区」动态算，不能再写死一个常数。
_CARD_PAD = 7
_CARD_SPACING = 4
_TITLE_H = 40        # 标题最多 2 行（#CardTitle 13px，行距约 19px）
_SUB_H = 16          # 评分 / 年份 / 画质
_LINE_H = 16         # 小字单行高（演员 / 导演 各一行）
_CREW_H = _LINE_H * 2
# v2.0.2（反馈 1）：卡片左下「收藏」与右下「播放」统一成**同一尺寸的正圆**。
# 旧实现是两种形状：播放 = QSS 圆角方块（26px 的框里给 border-radius:14px，Qt 裁出来
# 就是「方角 + 小圆角」）、收藏 = **完全没有底**的裸星星 —— 并排放着一个像方块一个像图标，
# 视觉尺寸也对不上。现在圆本体 28px，外面再留 3px 画阴影环，控件边长 34。
# v2.0.3（用户真机反馈「收藏外不需要圆形」）：**圆底只留给播放钮**。收藏钮去掉圆底与
# 圆阴影，只画星形本体（放大到 r*0.80）+ 沿轮廓的柔影；控件尺寸与位置常量不变，
# 所以「两个按钮一样大、底边齐平、左右对称」这几条几何不变式依旧成立。
_CARD_BTN = 34         # 控件边长（= 圆本体 28 + 阴影环 3×2）
_BTN_CIRCLE = 28       # 圆本体直径（收藏钮不画圆，但仍按它折算星形大小）
_BTN_RING = 3          # 阴影环宽（控件边缘到圆本体）
_BTN_INSET = 2         # 控件到海报边的距离（+ 环宽 3 = 圆离海报边 5px，与旧版观感一致）
_PLAY_BTN = _CARD_BTN  # 兼容旧断言 / 旧脚本里的名字
_STAR_BTN = _CARD_BTN
POSTER_CARD_W = POSTER_W + _CARD_PAD * 2


def poster_card_height(crew_lines: int = 2, has_sub: bool = True) -> int:
    """按实际渲染的分区数算卡高（不变式：卡高 == 边距 + 图 + 标题 + 副标题 + 小字行 + 间距）。"""
    children = 2 + (1 if has_sub else 0) + (1 if crew_lines else 0)   # 图 / 标题 / 副标题 / 小字
    return (_CARD_PAD * 2 + POSTER_H + _TITLE_H
            + (_SUB_H if has_sub else 0) + _LINE_H * crew_lines
            + _CARD_SPACING * (children - 1))


POSTER_CARD_H = poster_card_height()      # 全开时的卡高（350），兼容旧断言

# v1.17.0：卡片右下角「直接播放」按钮 —— 只对**确实是视频文件**的条目显示。
# 用扩展名判断而**不做磁盘 I/O**：5 万片规模下每张卡 os.path.isfile() 会拖慢滚动
# （尤其 X:/Y:/ 这类外置/网络盘），扩展名判断是纯字符串运算，零成本且足够准。
_VIDEO_EXTS = {".mp4", ".mkv", ".avi", ".wmv", ".mov", ".ts", ".m2ts", ".iso", ".rmvb",
               ".flv", ".webm", ".mpg", ".mpeg", ".m4v", ".rm", ".3gp", ".vob", ".mts"}


def playable_media(media) -> bool:
    """该条目是否可直接播放（file_path 是视频文件）。"""
    fp = (media or {}).get("file_path") or ""
    return os.path.splitext(fp)[1].lower() in _VIDEO_EXTS


class BusyBus(QObject):
    """v1.46.4（反馈 1）：全局「忙」信号 —— 载入 / 缓存 / 扫描都能上报给状态栏进度条。

    用法：`set_busy(-1)` = 不确定进度（高亮循环），`set_busy(0..100)` = 确定进度，
    `set_busy(None)` = 空闲（灰色常驻）。任何模块都能 import 后直接上报，
    不必去拿 MainWindow 引用。
    """
    changed = Signal(object, str)      # progress: None / -1 / 0..100；text: 说明


BUSY = BusyBus()

# v1.46.8（反馈）：**最短可见时长**。
# 根因：状态栏进度条的高亮只在 `set_busy(-1)` → `set_busy(None)` 之间亮着，而虚拟网格
# 建一屏卡（40~54 张）只要几毫秒 → 朱红还没画出来就被回落成空槽，用户只觉得
# 「载入/缓存时的高亮没了」（截图上永远只看到空槽）。这里给「点亮」一个下限，
# 任何一次上报都保证看得见；仍在 1.5s 无更新时正常回落。
BUSY_MIN_MS = 420


def set_busy(progress=None, text=""):
    try:
        BUSY.changed.emit(progress, text or "")
    except Exception:
        pass


def _qt_alive(*objs) -> bool:
    """这些 Qt 对象的 C++ 实体是否还在。

    v1.24.1：`LazyGrid` 用 `QTimer.singleShot(1, self._pump)` 分批建卡，而定时器的队列项
    持有的是 **Python 端的绑定方法**。页面被 `_replace_current()` / `deleteLater()` 换掉后，
    C++ 那侧已经析构，可定时器仍会触发 → `_pump()` 里访问布局就抛
    「Internal C++ object already deleted」。换页越快越容易撞上（冒烟里直接复现了）。
    """
    for o in objs:
        if o is None:
            continue
        try:
            o.objectName()
        except RuntimeError:
            return False
    return True


# ---------- 卡片角标按钮（v1.21.0） ----------
def _star_path(cx, cy, r_out, r_in=None):
    """五角星路径（尖角朝上，10 个顶点内外交替）。

    r_in 默认取外接半径的 0.42 —— 比正五角星的理论值 0.382 略饱满，
    在 20px 上下的小尺寸里更像「星」而不是齿轮。
    """
    r_in = r_out * 0.42 if r_in is None else r_in
    path = QPainterPath()
    for i in range(10):
        ang = -math.pi / 2 + i * math.pi / 5
        rad = r_out if i % 2 == 0 else r_in
        x, y = cx + rad * math.cos(ang), cy + rad * math.sin(ang)
        if i == 0:
            path.moveTo(x, y)
        else:
            path.lineTo(x, y)
    path.closeSubpath()
    return path


class _CardRoundButton(QPushButton):
    """卡片上「收藏 / 播放」两个浮动按钮的公共基类（v2.0.2 反馈 1）。

    用户反馈：「播放按钮改成圆形，保证收藏和播放按钮大小一致，然后再两个按钮增加阴影」。
    旧实现是两套完全不同的画法（见上面常量处的注释），所以既不同形也不同大。

    现在两者共用这一层画法 —— **全自绘，不调用 `super().paintEvent()`**，因此
    QSS 里**不能**再给 `#CardPlay` 写背景/圆角（会与自绘的圆叠一层，边缘出现双描边）：
      · 阴影：由外向内 alpha 递增的黑色同心圆，整体下沉 1px（同 avatar 柔光那套做法）。
        **刻意不用 QGraphicsDropShadowEffect** —— 每张卡两个 effect，滚动时每帧多两次
        离屏合成（一屏 40+ 卡 = 80+ 个 effect），实测掉帧。
      · 底色：半透明深色实心圆 + 1.3px 亮描边 —— 亮剧照上压得住、暗剧照上不糊。
      · 悬停：底色换高亮色，**懒读模块级 `ACCENT_RGB`**（render_style 每次都刷新它），
        所以换主题色不需要重建卡片。

    v2.0.3（用户真机反馈「收藏外不需要圆形」）：加类属性 `HAS_CIRCLE`，
    **播放钮保持上一版的圆底**，收藏钮置 False —— 只画星形本体 + 沿轮廓的柔影，
    不再套深色圆。两者控件仍是 34×34、共用同一套位置常量，所以视觉尺寸与基线依旧对齐。
    """

    HAS_CIRCLE = True       # 子类可关掉「圆底 + 圆阴影 + 圆描边」

    def __init__(self, parent=None):
        super().__init__("", parent)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(_CARD_BTN, _CARD_BTN)
        self.setAttribute(Qt.WA_StyledBackground, False)
        # 兜底：即使某天全局 QSS 给 QPushButton 加了背景，也别让 Qt 再画一层底
        self.setStyleSheet("background:transparent;border:none;")

    def enterEvent(self, e):
        self.update()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self.update()
        super().leaveEvent(e)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        cx, cy = self.width() / 2.0, self.height() / 2.0
        r = _BTN_CIRCLE / 2.0
        if self.HAS_CIRCLE:
            # ① 外阴影：外圈淡、内圈浓
            p.setPen(Qt.NoPen)
            for i in range(_BTN_RING, 0, -1):
                a = int(round(120 * (1.0 - (i - 1) / float(_BTN_RING)) ** 2))
                if a <= 3:
                    continue
                p.setBrush(QColor(0, 0, 0, a))
                p.drawEllipse(QPointF(cx, cy + 1.0), r + i, r + i)
            # ② 圆本体
            if self.underMouse():
                ar, ag, ab = ACCENT_RGB
                p.setBrush(QColor(ar, ag, ab, 235))
            else:
                p.setBrush(QColor(12, 12, 14, 176))
            p.drawEllipse(QPointF(cx, cy), r, r)
            # ③ 亮描边（压在圆内侧，避免被裁）
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor(255, 255, 255, 175), 1.3))
            p.drawEllipse(QPointF(cx, cy), r - 0.7, r - 0.7)
        # HAS_CIRCLE=False 时这里什么都不画：阴影由子类沿着**自己的轮廓**画，
        # 画成圆影等于又给了一个圆底（用户要的正是「外面不要圆」）。
        self.paint_glyph(p, cx, cy, r)
        p.end()

    def paint_glyph(self, p, cx, cy, r):
        """子类实现：在半径 r 的圆里画图标（画笔 / 画刷由子类自己设）。"""
        raise NotImplementedError


class _PlayGlyphButton(_CardRoundButton):
    """卡片右下角播放按钮：圆底 + **几何绘制**的三角形。

    v1.21.0（反馈 2）：原先用字符「▶」当图标，字形的左右 side bearing 不对称，
    圆圈里永远偏左，怎么调 padding 都对不准圆心。
    改为画多边形，并把三角形的**重心**对齐圆心（重心 = 外接矩形中心向右偏 1/3 半宽，
    这是播放键通行的光学居中做法，纯几何外接框居中的话视觉上会偏左）。
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("CardPlay")

    def paint_glyph(self, p, cx, cy, r):
        sw, sh = r * 0.35, r * 0.42          # 三角形半宽 / 半高（随圆半径缩放）
        dx = sw / 3.0                        # 让重心落在圆心
        tri = QPolygonF([
            QPointF(cx - sw + dx, cy - sh),
            QPointF(cx - sw + dx, cy + sh),
            QPointF(cx + sw + dx, cy),
        ])
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(250, 250, 250))
        p.drawPolygon(tri)


class _FavStarButton(_CardRoundButton):
    """卡片左下角收藏星标（v2.0.3 起**没有圆底**，只有星形本体 + 沿轮廓的柔影）。

    v2.0.2 曾与播放钮同款「深色圆底 + 阴影」，用户看真机后反馈「收藏外不需要圆形」：
    星形本身就是识别符号，外面再套一个圆既显重、又挡住剧照左下那块画面。
    现在：
      · 没有圆底 → 星可以比 v2.0.2 大一圈（`r*0.80` ≈ 22px 见方，原来是内接 16px）；
      · 阴影不走同心圆，改成**沿星形轮廓描粗黑边**（两层递减 alpha）—— 亮剧照上
        白描边才不会糊掉，而轮廓影不会读出「一个圆」；
      · 悬停：未收藏的星由白变成当前高亮色（`ACCENT_RGB`，懒读），已收藏的星提亮一档。
    控件仍是 34×34、位置常量与播放钮共用，所以两个按钮的视觉尺寸与基线完全对齐。
    """

    HAS_CIRCLE = False      # v2.0.3：外面不要圆

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("CardStar")
        self._on = False

    def set_on(self, on):
        on = bool(on)
        if on != self._on:
            self._on = on
            self.update()

    def paint_glyph(self, p, cx, cy, r):
        rad = r * 0.80
        path = _star_path(cx, cy, rad)
        p.setBrush(Qt.NoBrush)
        if self._on:
            # 已收藏：金色实心 + 细暗描边；阴影用「整颗星下沉」的实心黑影两层
            for dy, a in ((1.7, 105), (1.0, 80)):
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(0, 0, 0, a))
                p.drawPath(_star_path(cx, cy + dy, rad))
            p.setBrush(QColor(255, 197, 66) if self.underMouse() else QColor(245, 165, 36))
            p.setPen(QPen(QColor(0, 0, 0, 150), 1.0))
            p.drawPath(path)
        else:
            # 未收藏：只有白描边（悬停换成高亮色）+ 沿轮廓的黑柔影
            for wid, a in ((5.2, 120), (3.4, 90)):
                p.setBrush(Qt.NoBrush)
                p.setPen(QPen(QColor(0, 0, 0, a), wid))
                p.drawPath(path)
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor(*ACCENT_RGB) if self.underMouse() else QColor(255, 255, 255), 1.9))
            p.drawPath(path)

# 扫描模式 -> 菜单文案（文件夹右键 / 媒体库右键共用）
SCAN_MODE_CN = {"new": "扫描新添加和修改的",
                "fill": "扫描全部补充缺失",
                "overwrite": "扫描全部并覆盖",
                "purge": "扫描并删除失效的"}


def _clip_text(s, n: int = 12) -> str:
    """卡片小字限宽：超长按字符数截断加省略号（本机 QLabel 无 setTextElideMode）。"""
    s = (s or "").strip()
    return s if len(s) <= n else s[:n] + "…"


def _esc_html(s):
    """卡片富文本小字里的人名可能含 & < > 等字符，转义后再进 QLabel 富文本。"""
    return html.escape(s or "", quote=True)


#: v2.0.4（反馈 9）：卡片演职员名字的**默认**颜色 —— 与「演员：」/「导演：」标签同色，
#: 未收藏时一律用这个弱化灰，只有收藏了才换成身份色。改 QSS 里 `#CardCrew` 的
#: `color:#a1a1aa` 时这里要一起改（两处必须一致，冒烟有断言）。
#: v2.0.5：真源挪到 `ui_hero.CREW_NAME_DIM`（详情页也要用同一份），这里只留别名 ——
#: 冒烟与旧脚本都还在读 `mw._CREW_NAME_DIM`。
_CREW_NAME_DIM = uhero.CREW_NAME_DIM


def _crew_names_html(crew, fallback_text, role="actor"):
    """把一组 (name, fav, pin[, gender]) 渲染成「 / 」分隔的富文本片段。

    v2.0.3（反馈 8）：名字颜色改由**身份**决定 —— 女演员粉 / 男演员蓝 / 导演黄 /
    未知白（`ui_hero.crew_name_color`，与详情页演职人员同一处真源）。
    v2.0.4（反馈 9，用户澄清「卡片的颜色逻辑不太对」）：**默认是灰的**（与「演员：」
    这行标签同色 `#a1a1aa`），**只有收藏了才高亮成身份色**；置顶只加粗、不换颜色。
    三档语义因此互不重叠：灰 = 普通、彩色 = 收藏、粗体 = 置顶（收藏 + 置顶 = 彩 + 粗）。
    元组长度兼容 3 项（旧调用 / 冒烟）与 4 项（v2.0.3 起的 db.cast_crew_map_ex）。
    无结构化数据(crew 为空)时退回纯文本兜底。
    """
    is_dir = uhero.is_director_role(role)
    chunks = []
    if crew:
        for t in crew:
            nm, fav, pin = t[0], t[1], t[2]
            gender = t[3] if len(t) > 3 else ""
            cn = _clip_text(nm)
            if not cn:
                continue
            esc = _esc_html(cn)
            # 收藏 = 高亮成身份色；没收藏一律用弱化灰（不再按性别铺满整行颜色）
            style = "color:%s;" % (uhero.crew_name_color(gender, is_dir) if fav
                                   else _CREW_NAME_DIM)
            if pin:
                style += "font-weight:bold;"
            chunks.append('<span style="%s">%s</span>' % (style, esc))
    if chunks:
        return " / ".join(chunks)
    return _esc_html(_clip_text(fallback_text) or "—")


def _build_crew_lines(show_actors, show_directors, actor_crew, director_crew,
                      actor_text, director_text):
    """按内容卡片开关，生成卡片小字的两行富文本（演员 / 导演）。"""
    lines = []
    if show_actors:
        lines.append("演员：" + _crew_names_html(actor_crew, actor_text, "actor"))
    if show_directors:
        lines.append("导演：" + _crew_names_html(director_crew, director_text, "director"))
    return lines


def _fit_lines(text, width: int, lines: int, fm) -> str:
    """把文本压进 lines 行以内（超出截断加 …）。

    v1.11.0：标题 QLabel 是定高的，文字需要 3 行时第 3 行会被裁掉一半
    （看着像「异常」）。这里按真实字宽二分找到能放下 2 行的最大长度。
    """
    text = (text or "").strip()
    if not text:
        return ""
    budget = fm.lineSpacing() * lines

    def fits(t):
        return fm.boundingRect(0, 0, width, 100000, Qt.TextWordWrap, t).height() <= budget

    if fits(text):
        return text
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if fits(text[:mid] + "…"):
            lo = mid
        else:
            hi = mid - 1
    return text[:lo] + "…"


# ---------- meta / 尺寸 解析（演员卡 / 详情页共用） ----------
# 老库里残留的「站内样板文案 / HTML 碎片」特征词（v1.11.0 演员卡乱码修复）
_META_JUNK = ("掲載", "情報交換", "無料動画", "アダルトビデオ",
              "property=", "content=", "og:")


def _parse_meta(s):
    """解析 people.meta。老库里有非法 JSON（被截断 / 未转义引号），此时尽力提取键值对。"""
    if not s:
        return {}
    if isinstance(s, dict):
        return s
    try:
        d = json.loads(s)
        return d if isinstance(d, dict) else {}
    except Exception:
        pass
    out = {}
    # 值可以没有收尾引号（老库里有被截断的记录），故用 (?:"|$) 兜底
    for m in re.finditer(r'"([^"]{1,24})"\s*:\s*"([^"]*)(?:"|$)', str(s)):
        out.setdefault(m.group(1), m.group(2))
    return out


def _clean_meta_value(v, limit: int = 60):
    """清洗刮削残留：剥 HTML 标签、断开未闭合标签残片、丢弃站内样板文案。

    真机库里 11 条 meta 的「出身地 / 尺寸 / 事务所」其实是页面
    `<meta property="og:description">` 的样板文案（形如
    `：東京都。AV女優、…"> <meta property="og:description" content="…`）。
    这里尽力抢救出「冒号后的短片段」（東京都），取不到就返回空串（宁缺勿脏）。
    """
    if not v:
        return ""
    s = html.unescape(str(v))
    s = re.sub(r"<[^>]*>", " ", s)
    s = s.split("<", 1)[0]                        # 未闭合标签起的残片一律丢弃
    s = re.sub(r"\s*(?:property|content)\s*=.*$", "", s, flags=re.I)
    s = re.sub(r"\s+", " ", s).strip()
    if any(t in s for t in _META_JUNK):
        m = re.search(r"[：:]\s*([^。、，,｜|\s]{1,20})", s)
        s = m.group(1) if m else ""
    return s.strip("、。，, ｜| ・：: 　")[:limit]


def _parse_size(s):
    """从刮削的「尺寸」串(如 T153/B85/W58/H83 或 B85 W58 H83)解析胸/腰/臀。"""
    s = _clean_meta_value(s, 80)
    if not s:
        return None, None, None
    b = re.search(r"B[\s:：]?(\d{2,3})", s, re.I)
    w = re.search(r"W[\s:：]?(\d{2,3})", s, re.I)
    h = re.search(r"H[\s:：]?(\d{2,3})", s, re.I)
    return (b.group(1) if b else None,
            w.group(1) if w else None,
            h.group(1) if h else None)


#: meta 里可能承载罩杯的键（真机库里 3870 / 5909 位演员有独立的「罩杯」键）
_CUP_META_KEYS = ("罩杯", "カップ", "cup", "CUP")


def _parse_cup(size_str, *extra):
    """解析罩杯字母（`尺寸` 串形如 `T155 / B111( Lカップ ) / W65 / H96 / S`）。

    v1.31.0（反馈 2）：真机库里罩杯信息一直都在，只是 v1.10.0 的 `_parse_size`
    当年只取了 B/W/H 三项，卡片上「三围」因此少了最关键的一档。
    两个来源都试（按可靠性排序）：
      ① `尺寸` 串里 `B111( Lカップ )` 括号内的字母；
      ② 紧随字母的 `カップ`；
      ③ 任意括号里的裸字母；
      ④ 独立键（`meta["罩杯"]`）里就是一个裸字母（L / E / I / H …）。
    取不到一律返回空串（宁缺勿脏，别拿字母瞎凑）。
    """
    for s in (size_str,) + tuple(extra or ()):
        t = _clean_meta_value(s, 60)
        if not t:
            continue
        m = (re.search(r"B\s*\d{2,3}\s*[（(]\s*([A-Za-z]{1,3})", t)
             or re.search(r"([A-Za-z]{1,3})\s*カップ", t)
             or re.search(r"[（(]\s*([A-Za-z]{1,3})\s*[)）]", t))
        if m:
            return m.group(1).upper()
        if re.fullmatch(r"[A-Za-z]{1,3}", t):
            return t.upper()
    return ""


def _person_status(p):
    """演员状态：库里 status 优先；为空时按「作品最新年份」启发式推断。

    真机库 85 位演员 status 全为空 → 卡片一律「未知」看起来像坏了。
    v1.11.0 起：有近两年作品 → 现役；只有更早作品 → 退役；无作品 → 未知。
    详情页可手动改，手动值优先（推断只在 status 为空时生效）。
    """
    st = (p.get("status") or "").strip()
    if st in ("现役", "退役"):
        return st
    try:
        y = int(p.get("last_year"))
    except (TypeError, ValueError):
        return ""
    return "现役" if y >= datetime.now().year - 1 else "退役"


def render_style(appearance: dict = None) -> str:
    """读取 style.qss 并替换透明令牌（磨砂玻璃浓度 / 经典暗色）。"""
    if not os.path.exists(STYLE_FILE):
        return ""
    try:
        with open(STYLE_FILE, encoding="utf-8") as f:
            qss = f.read()
    except Exception:
        return ""
    ap = appearance or cfg.get_settings().appearance
    veil, panel = cfg.appearance_alphas(ap)
    surf = min(255, int(panel) + 30)
    dlg = min(255, max(int(surf), 232))
    for token, val in (("__VEIL__", veil), ("__PANEL__", panel),
                       ("__SURF__", surf), ("__DLG__", dlg)):
        qss = qss.replace(token, str(int(val)))
    # v1.25.0（反馈 5）：高亮色令牌。QSS 的 rgba() 通道位写不了十六进制，
    # 所以这里替换成 "r, g, b" 文本；同时刷新模块级 ACCENT_RGB，让自绘控件同步换色。
    # 先替换长令牌再替换短令牌（__ACCENT_DARK__ 里不含 __ACCENT__，顺序其实无所谓，
    # 但写成从长到短以后再加令牌就不会踩坑）。
    global ACCENT_RGB
    acc_hex = (ap or {}).get("accent")
    ACCENT_RGB = cfg.accent_rgb(acc_hex)
    shades = cfg.accent_shades(acc_hex)
    for token, key in (("__ACCENT_LIGHT__", "light"), ("__ACCENT_DARK__", "dark"),
                       ("__ACCENT_DEEP__", "deep"), ("__ACCENT__", "base")):
        r, g, b = shades[key]
        # 1) `rgba(__TOKEN__, 0.75)`：QSS 的 rgba() 通道位不认十六进制，只能填 "r, g, b"。
        qss = qss.replace(f"rgba({token},", f"rgba({r}, {g}, {b},")
        # 2) 剩下的**裸令牌**（`border-color: __ACCENT_LIGHT__;` 这种直接当颜色值的）：
        #    必须换十六进制 —— 塞 "224, 82, 67" 进去不是合法 CSS，Qt 会把整条声明丢掉，
        #    表现为「换了高亮色但某些描边/选中底没变」，且不报错。
        qss = qss.replace(token, f"#{r:02x}{g:02x}{b:02x}")
    # v2.0.1（反馈 2/3）：数值框上下箭头 + 勾选框对勾。QSS 画不出矢量图形，只能
    # `image: url(...)`，而 url 又只能指向**文件**（不认内存 QPixmap、单文件 exe 也
    # 没有 .qrc）→ 由 glyphs.py 启动时把小图标画成 PNG，这里换成实际路径。
    # 生成失败时 url() 返回 "none"，声明仍合法（界面只是少一个小图形）。
    for token, key in (("__GLYPH_UP__", "arrow_up"),
                       ("__GLYPH_DOWN__", "arrow_down"),
                       ("__GLYPH_CHECK__", "check"),
                       # v2.0.14：输入框右侧的清空小叉（QSS 只能用 qproperty-icon 换它）
                       ("__GLYPH_CLOSE__", "close")):
        try:
            qss = qss.replace(token, glyphs.url(key))
        except Exception:
            qss = qss.replace(token, "none")
    return qss


def load_style(app, appearance: dict = None):
    app.setStyleSheet(render_style(appearance))
    # v2.1.8（反馈 2）：**启动自检**一行日志。
    # 用户反复反馈「打包前正常、打包后有问题」—— 而症状（圆角外一圈黑、1px 描边变粗）
    # 高度指向「真机 DPR / 样式没读到 / 主题令牌没替换」这三类**环境差异**。
    # 这几个量在离屏冒烟里永远是 1 的整数倍、永远读得到文件，唯真机 exe 才可能不同，
    # 所以只能让 exe 自己把它写进 app.log，跟用户的一帧截图对齐看。
    try:
        scr = app.primaryScreen()
        qss = app.styleSheet()
        applog.log("样式自检 frozen=%s dpr=%.3f screen=%dx%d logical=%s qss=%d "
                   "popupRule=%s rgbaLeft=%d"
                   % (bool(getattr(sys, "frozen", False)),
                      float(scr.devicePixelRatio()) if scr else 0.0,
                      scr.geometry().width() if scr else 0,
                      scr.geometry().height() if scr else 0,
                      scr.availableGeometry().size().toTuple() if scr else (),
                      len(qss),
                      "QComboBox QAbstractItemView" in qss,
                      qss.count("__ACCENT__") + qss.count("__VEIL__")
                      + qss.count("__PANEL__") + qss.count("__DLG__")))
    except Exception as e:
        applog.log("样式自检失败：%s" % e, "warning")
    # v2.0.14：输入框的收尾（右键菜单换圆角壳、右侧清空小叉）挂在这里是因为
    # **所有入口**（main.py / 工具窗 / dev 下几十个出图脚本）都会先调它 ——
    # 挂到 main.py 就只覆盖正式启动那条路，冒烟与真机验的不是同一套行为。
    # 幂等，主题/强调色切换时重复调用无副作用。
    try:
        editfix.install(app)
    except Exception as e:
        applog.log("输入框收尾安装失败：%s" % e, "warning")
    # v2.1.6（反馈 1）：下拉弹层圆角外那圈纯黑 —— 弹层是 Qt 内部的顶层 Popup，
    # 只能靠 app 级过滤器在 combo 首次 Show 时补 WA_TranslucentBackground。
    # 挂在 load_style 里的理由同 editfix：所有入口（正式启动 / 工具窗 / 出图脚本）都会走它。
    try:
        import uiwin
        uiwin.install(app)
    except Exception as e:
        applog.log("下拉弹层圆角安装失败：%s" % e, "warning")


# ---------- 删除媒体库确认对话框 ----------
class DeleteLibraryDialog(QDialog):
    """删除媒体库前的确认：明确「不动磁盘文件」，并可选择是否清掉索引记录。"""

    def __init__(self, parent, lib):
        super().__init__(parent)
        self.setWindowTitle("删除媒体库")
        self.resize(520, 300)
        self.lib = lib
        stat = db.count_library(lib["name"])
        self._stat = stat

        v = QVBoxLayout(self)
        v.setContentsMargins(18, 16, 18, 14)
        v.setSpacing(10)
        icon = QLabel("将删除媒体库")
        icon.setStyleSheet("font-size:16px;font-weight:700;color:#d4d4d8;")
        v.addWidget(icon)
        info = QLabel(f"「{lib['name']}」　（已索引 {stat['count']} 项 · "
                      f"{mm.human_size(stat['size'])}）")
        info.setWordWrap(True)
        v.addWidget(info)
        if lib.get("paths"):
            pl = QLabel("关联媒体文件夹：\n" + "\n".join(lib["paths"][:5]))
            pl.setStyleSheet("color:#a1a1aa;font-size:11px;")
            pl.setWordWrap(True)
            v.addWidget(pl)

        # QLabel 不认 Markdown（写 `**` 会原样显示成星号）→ 直接用 <b> 走富文本
        warn = QLabel("⚠ 该操作不可撤销；<b>不会删除磁盘上的任何文件</b>。")
        warn.setStyleSheet("color:#f87171;font-size:12px;")
        warn.setWordWrap(True)
        v.addWidget(warn)

        self.chk_media = QCheckBox("同时删除该媒体库下的媒体索引记录（仅清索引，不动磁盘文件）")
        self.chk_media.setChecked(False)
        if stat["count"] == 0:
            self.chk_media.setEnabled(False)
        v.addWidget(self.chk_media)
        v.addStretch(1)

        btns = QHBoxLayout()
        cancel = QPushButton("取消")
        cancel.setObjectName("Ghost")
        cancel.clicked.connect(self.reject)
        ok = QPushButton("确认删除")
        ok.setObjectName("Primary")
        ok.clicked.connect(self.accept)
        btns.addStretch(1)
        btns.addWidget(cancel)
        btns.addWidget(ok)
        v.addLayout(btns)

    def showEvent(self, e):
        super().showEvent(e)
        try:
            backdrop.auto_apply(self)
        except Exception:
            pass

    def result_data(self):
        return {"delete_media": self.chk_media.isChecked() and self.chk_media.isEnabled(),
                "count": self._stat["count"]}


def _pix(path, w, h):
    pm = cover_pixmap(path, w, h)
    if pm.isNull():
        pm = QPixmap(w, h)
        pm.fill(Qt.transparent)
    return pm


# ---------- 图像缓存（v1.14.0） ----------
# 海报不再是「建卡时现读磁盘 + 缩放」：滚动/重绘同一张卡时直接命中缓存。
# v2.1.2（反馈 30-2）：**淘汰策略由「超限整体清空」改为 LRU**。
# 老写法 `_COVER_CACHE.clear()` 在滚过 800 张之后会周期性把缓存归零，下一次换窗
# （一屏 48 张卡）**全部未命中** → 48 张海报重新读盘+解码。库里海报多在网络盘
# （本机实测单张 10~45ms），这一下就是 **0.5~1s 的整屏冻结**，正是用户说的
# 「滚动过快的时候有时候页面会来回跳」（卡住期间滚动量继续累积，恢复后一次跳一大段）。
# 换成 LRU 后缓存稳定在 _COVER_CACHE_MAX 张，滚动经过的图始终在。
_COVER_CACHE = OrderedDict()
_COVER_CACHE_MAX = 800
_AVATAR_CACHE = OrderedDict()
_AVATAR_CACHE_MAX = 800


def _cover_cached(path, w, h):
    """**只查缓存**，绝不读盘（v2.1.3）。未命中返回 None。

    卡片建骨架时必须走这条：未命中就贴占位图 + 投一个异步请求，
    主线程一秒都不等网络盘。
    """
    if not path:
        return None
    key = (path, w, h)
    pm = _COVER_CACHE.get(key)
    if pm is not None:
        try:
            _COVER_CACHE.move_to_end(key)      # 命中即「最近使用」
        except KeyError:
            pass
    return pm


def _cover_store(path, w, h, pm):
    if not path or pm is None or pm.isNull():
        return
    _COVER_CACHE[(path, w, h)] = pm
    while len(_COVER_CACHE) > _COVER_CACHE_MAX:
        _COVER_CACHE.popitem(last=False)       # 淘汰最久未用


def _cover_async_into(label, path, w, h, token=None):
    """卡片用：后台解码 → 回到主线程贴到 `label` 上（控件已销毁则静默丢弃）。

    v2.1.6（卡片控件池）：新增 `token`。卡片被**复用**给另一部片子后，上一部片子
    的异步解码可能才刚回来 —— 不校验就会把旧封面贴到新内容上（串味）。
    调用方把「这一格现在是谁」写进 label 的 `coverToken` 属性，回调对不上就丢弃。
    """

    def _done(pm, _lb=label, _p=path, _tk=token):
        # v2.1.9（反馈 2）：**先入缓存**，再判「控件还活着 / 是否换过人」。
        #   原来这两个判断在前，卡片一旦被回收复用（控件池）或已经 deleteLater，
        #   好不容易解出来的图就被丢掉 —— 下次进页面还得重新读网络盘。
        #   现在无论本卡还用不用得上，图都留在 `_COVER_CACHE` 里。
        if pm is None or pm.isNull():
            return                          # 读不到就保持占位图
        _cover_store(_p, w, h, pm)
        try:
            if not _qt_alive(_lb):
                return
            if _tk is not None and _lb.property("coverToken") != _tk:
                return                          # 卡片已经换人了，这张图过期
            _lb.setPixmap(pm)
        except RuntimeError:
            return

    try:
        cover_async((path, w, h), path, w, h, _done)
    except Exception:
        pass


def _folder_fetch_cover(path, w, h, on_ready):
    """文件夹拼贴用：**只把结果写进缓存**，然后让卡片自己重拼一次。

    不能复用 `_cover_async_into`：那会把单张图直接贴到控件上，把拼贴画面覆盖掉。
    """
    def _done(pm, _p=path):
        if pm is None or pm.isNull():
            return
        _cover_store(_p, w, h, pm)
        try:
            on_ready()
        except RuntimeError:
            return

    try:
        cover_async((path, w, h), path, w, h, _done)
    except Exception:
        pass


def _avatar_cached(path, size):
    if not path:
        return None
    key = (path, size)
    pm = _AVATAR_CACHE.get(key)
    if pm is not None:
        try:
            _AVATAR_CACHE.move_to_end(key)
        except KeyError:
            pass
    return pm


def _avatar_store(path, size, pm):
    if not path or pm is None or pm.isNull():
        return
    _AVATAR_CACHE[(path, size)] = pm
    while len(_AVATAR_CACHE) > _AVATAR_CACHE_MAX:
        _AVATAR_CACHE.popitem(last=False)


def _avatar_async_into(label, path, size):
    """演员卡用：后台画圆头像 → 回主线程贴。"""

    def _done(pm, _lb=label, _p=path):
        try:
            if not _qt_alive(_lb):
                return
            if pm is None or pm.isNull():
                return
            _lb.setPixmap(pm)
        except RuntimeError:
            return
        _avatar_store(_p, size, pm)

    try:
        avatar_async((path, size), path, size, _done)
    except Exception:
        pass


def _cached_cover(path, w, h):
    if not path:
        return QPixmap()
    pm = _cover_cached(path, w, h)
    if pm is not None:
        return pm
    pm = cover_pixmap(path, w, h)
    _cover_store(path, w, h, pm)
    return pm


def _cached_avatar(path, size):
    if not path:
        return None
    pm = _avatar_cached(path, size)
    if pm is not None:
        return pm
    pm = circle_pixmap(path, size)
    _avatar_store(path, size, pm)
    return pm


def _clear_image_caches():
    _COVER_CACHE.clear()
    _AVATAR_CACHE.clear()


# ---------- 「筛选 + 排序」工具条（v1.14.0，反馈 4 / 5） ----------
# 排序菜单参照 Emby：先列排序字段，分隔线后再给「降序 / 升序」，当前项打勾。
MEDIA_FILTER_SPECS = [
    ("favorite", "收藏情况", [("全部", None), ("已收藏", {"favorite": True}),
                              ("未收藏", {"favorite": False})]),
    ("urating", "用户评分", [("全部", None),
                             ("有评分", {"has_user_rating": True}),
                             ("未评分", {"has_user_rating": False}),
                             ("≥ 3 分", {"min_user_rating": 3}),
                             ("≥ 5 分", {"min_user_rating": 5}),
                             ("≥ 7 分", {"min_user_rating": 7}),
                             ("≥ 9 分", {"min_user_rating": 9})]),
    ("year", "年份", [("全部", None), ("2020 之后", {"year_from": 2020}),
                      ("2010 之后", {"year_from": 2010}), ("2000 之后", {"year_from": 2000}),
                      ("2000 及以前", {"year_to": 2000})]),
    ("kind", "类型", [("全部", None), ("电影", {"kind": "movie"}), ("剧集", {"kind": "tvshow"})]),
    ("quality", "画质", [("全部", None)] + [(q, {"quality": q}) for q, _ in db.QUALITY_FILTERS]),
]

ACTOR_FILTER_SPECS = [
    ("favorite", "收藏情况", [("全部", None), ("已收藏", {"favorite": True}),
                              ("未收藏", {"favorite": False})]),
    ("pinned", "置顶", [("全部", None), ("已置顶", {"pinned": True}), ("未置顶", {"pinned": False})]),
    ("status", "状态", [("全部", None)] + [(s, {"status": s}) for s in db.ACTOR_STATUSES]),
    # v1.45.4（需求 2）：性别筛选（female / male / 空=未知）
    ("gender", "性别", [("全部", None), ("女 ♀", {"gender": "female"}),
                        ("男 ♂", {"gender": "male"}), ("未知", {"gender": ""})]),
    ("photo", "头像", [("全部", None), ("有头像", {"has_photo": True}),
                       ("无头像", {"has_photo": False})]),
]


class FilterSortBar(QWidget):
    """影片墙 / 演员库的「筛选 + 排序」条。

    · 排序：一个按钮弹出菜单（字段列表 + 降序/升序），与 Emby 的排序菜单一致；
    · 筛选：一排紧凑下拉（收藏情况 / 用户评分 / 年份 / 类型 / 画质…），选项直接映射成
      数据库查询条件，**在 SQL 层过滤**而不是把全部数据拉到内存再筛；
    · 变更即回调 `changed`，由页面重查并重载网格（结果全量分页）。
    """

    changed = Signal()

    def __init__(self, kind="media", sort="sort_title", asc=True, filters=None, parent=None):
        super().__init__(parent)
        self.kind = kind
        self._sort = sort
        self._asc = bool(asc)
        self._filters = dict(filters or {})
        self._specs = MEDIA_FILTER_SPECS if kind == "media" else ACTOR_FILTER_SPECS
        self._sorts = db.MEDIA_SORTS if kind == "media" else db.ACTOR_SORTS
        self._combos = {}

        h = QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(6)
        self.sort_btn = QPushButton()
        self.sort_btn.setObjectName("Ghost")
        self.sort_btn.setCursor(Qt.PointingHandCursor)
        self.sort_btn.clicked.connect(self._open_sort_menu)
        h.addWidget(self.sort_btn)

        for key, label, options in self._specs:
            lbl = QLabel(label + "：")
            lbl.setStyleSheet("color:#a1a1aa;font-size:11px;")
            h.addWidget(lbl)
            cb = QComboBox()
            cb.setMinimumWidth(96)
            for text, value in options:
                cb.addItem(text, value)
            cb.currentIndexChanged.connect(self._on_filter_changed)
            self._combos[key] = (cb, options)
            h.addWidget(cb)
            self._select_combo(cb, options)

        reset = QPushButton("重置")
        reset.setObjectName("Ghost")
        reset.setCursor(Qt.PointingHandCursor)
        reset.clicked.connect(self._reset)
        h.addWidget(reset)
        h.addStretch(1)
        self._sync_sort_btn()

    # ------ 内部 ------
    def _select_combo(self, cb, options):
        """按当前 filters 反选下拉项（页面前进/后退时不丢筛选状态）。"""
        target = None
        for i, (_text, value) in enumerate(options):
            if value is None:
                continue
            if all(self._filters.get(k) == v for k, v in value.items()):
                target = i
                break
        cb.blockSignals(True)
        cb.setCurrentIndex(target if target is not None else 0)
        cb.blockSignals(False)

    def _on_filter_changed(self, *_):
        merged = {}
        for key, (cb, options) in self._combos.items():
            idx = cb.currentIndex()
            value = options[idx][1] if 0 <= idx < len(options) else None
            if isinstance(value, dict):
                merged.update(value)
        self._filters = merged
        self.changed.emit()

    def _reset(self):
        for cb, options in self._combos.values():
            cb.blockSignals(True)
            cb.setCurrentIndex(0)
            cb.blockSignals(False)
        self._filters = {}
        self.changed.emit()

    def _sort_label(self) -> str:
        name = next((l for k, l, _e in self._sorts if k == self._sort), self._sort)
        return f"排序：{name} {'↑' if self._asc else '↓'}"

    def _sync_sort_btn(self):
        self.sort_btn.setText(self._sort_label())

    def _open_sort_menu(self):
        menu = uiwin.menu(self)
        for key, label, _expr in self._sorts:
            act = menu.addAction(("✓ " if key == self._sort else "   ") + label)
            act.triggered.connect(lambda _c, k=key: self._set_sort(k))
        menu.addSeparator()
        for asc, label in ((False, "降序"), (True, "升序")):
            act = menu.addAction(("✓ " if asc == self._asc else "   ") + label)
            act.triggered.connect(lambda _c, a=asc: self._set_sort(self._sort, a))
        menu.exec(self.sort_btn.mapToGlobal(self.sort_btn.rect().bottomLeft()))

    def _set_sort(self, key, asc=None):
        self._sort = key
        if asc is not None:
            self._asc = bool(asc)
        self._sync_sort_btn()
        self.changed.emit()

    # ------ 对外 ------
    def sort(self):
        return self._sort

    def asc(self):
        return self._asc

    def filters(self):
        return dict(self._filters)


# ---------- 多维筛选面板（v1.16.0，反馈 1「强化筛选」） ----------
class FlowLayout(QLayout):
    """简易流式布局：一行放不下就自动换行（Qt 官方 FlowLayout 例子精简版）。

    为什么需要它：风格有 17 个 chip、地区有 14 个，窗口一窄单行 HBox 会把它们裁掉。
    用 FlowLayout 让 chip 自然换行，任何窗口宽度下选项都完整可见。
    """

    def __init__(self, parent=None, margin=0, spacing=6):
        super().__init__(parent)
        self._items = []
        self.setContentsMargins(margin, margin, margin, margin)
        self.setSpacing(spacing)

    def addItem(self, item):
        self._items.append(item)

    def count(self):
        return len(self._items)

    def itemAt(self, index):
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index):
        return self._items.pop(index) if 0 <= index < len(self._items) else None

    def expandingDirections(self):
        return Qt.Orientations(Qt.Orientation(0))

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return self._do_layout(QRect(0, 0, width, 0), True)

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._do_layout(rect, False)

    def sizeHint(self):
        return self.minimumSize()

    def minimumSize(self):
        size = QSize()
        for it in self._items:
            size = size.expandedTo(it.minimumSize())
        m = self.contentsMargins()
        return size + QSize(m.left() + m.right(), m.top() + m.bottom())

    def _do_layout(self, rect, test_only):
        m = self.contentsMargins()
        eff = rect.adjusted(m.left(), m.top(), -m.right(), -m.bottom())
        x, y, line_h = eff.x(), eff.y(), 0
        for it in self._items:
            hint = it.sizeHint()
            nx = x + hint.width()
            if nx - 1 > eff.right() and line_h > 0:
                x = eff.x()
                y = y + line_h + self.spacing()
                nx = x + hint.width()
                line_h = 0
            if not test_only:
                it.setGeometry(QRect(QPoint(x, y), hint))
            x = nx + self.spacing()
            line_h = max(line_h, hint.height())
        return y + line_h - rect.y() + m.bottom()


def _year_facet_options():
    """年份维度：近 6 年逐年 → 再按十年分段 → 最后「更早」。"""
    y = datetime.now().year
    opts = [("全部", None)]
    for yy in range(y, y - 6, -1):
        opts.append((str(yy), {"year_from": yy, "year_to": yy}))
    start = y - 6
    while start >= 1990:
        lo = start - 9
        opts.append((f"{start}-{lo}", {"year_from": lo, "year_to": start}))
        start -= 10
    opts.append(("更早", {"year_to": start}))
    return opts


# 每个维度 = (键, 标签, [(chip 文案, 过滤字典)])；「全部」的值为 None（即不筛）。
# v1.17.0：**删除「状态」(ident) 与「进度」(progress) 两类筛选**（用户反馈 2）。
# 它们在 `database._media_where` 里的 SQL 支持仍保留，供其它调用与旧库兼容，只是 UI 不再暴露。
MEDIA_FACETS = [
    ("genre", "风格", [("全部", None)] + [(g, {"genre": g}) for g in db.GENRE_FACETS]
                      + [("其他", {"genre_other": True})]),
    ("country", "地区", [("全部", None)] + [(c, {"country": c}) for c in db.COUNTRY_FACETS]
                        + [("其他", {"country_other": True})]),
    ("year", "年份", _year_facet_options()),
    ("kind", "类型", [("全部", None), ("电影", {"kind": "movie"}),
                      ("剧集", {"kind": "tvshow"}), ("合集", {"has_collection": True})]),
    ("favorite", "收藏", [("全部", None), ("已收藏", {"favorite": True}),
                          ("未收藏", {"favorite": False})]),
    ("urating", "评分", [("全部", None), ("有评分", {"has_user_rating": True}),
                         ("未评分", {"has_user_rating": False}),
                         ("≥ 5 分", {"min_user_rating": 5}),
                         ("≥ 7 分", {"min_user_rating": 7}),
                         ("≥ 9 分", {"min_user_rating": 9})]),
]


class FacetBar(QWidget):
    """影片墙的「**可收缩**多维 chip 筛选 + 排序」面板（v1.16.0 引入，v1.17.0 改为可收缩）。

    平日**收缩**：头部只有右对齐的「排序 / 筛选」两个小按钮，不占版面；
    点「筛选」才展开各维度 chip（每维一行、点一下即筛，无需展开下拉）。
    维度之间是「与」；同一维度内单选（QButtonGroup 互斥）；chip 超宽自动换行（FlowLayout）。
    展开 / 收缩状态由 `wall_prefs.facet_open` 记住（只存偏好，不重建列表）。
    """

    changed = Signal()                 # 筛选 / 排序变化 → 需要重建列表
    toggled = Signal(bool)             # 展开 / 收缩 → 只存偏好，不重建

    def __init__(self, sort="sort_title", asc=True, filters=None, facets=None,
                 open_=False, with_header=True, parent=None):
        super().__init__(parent)
        self._sort = sort
        self._asc = bool(asc)
        self._filters = dict(filters or {})
        self._facets = facets if facets is not None else MEDIA_FACETS
        self._sorts = db.MEDIA_SORTS
        self._groups = {}            # key -> [(btn, value), ...]（QButtonGroup 保互斥）
        self._loading = False
        self._open = bool(open_)

        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(6)

        # ---- 头部按钮（排序 / 筛选）：默认由 FacetBar 自带并右对齐；
        #      with_header=False 时只创建、不挂布局 —— 交给页面自行排到统一工具行。 ----
        self.sort_btn = QPushButton()
        self.sort_btn.setObjectName("Ghost")
        self.sort_btn.setCursor(Qt.PointingHandCursor)
        self.sort_btn.clicked.connect(self._open_sort_menu)
        self.filter_btn = QPushButton()
        self.filter_btn.setObjectName("Ghost")
        self.filter_btn.setCheckable(True)
        self.filter_btn.setCursor(Qt.PointingHandCursor)
        self.filter_btn.clicked.connect(self._toggle_open)
        if with_header:
            top = QHBoxLayout(); top.setContentsMargins(0, 0, 0, 0); top.setSpacing(8)
            top.addStretch(1)
            top.addWidget(self.sort_btn)
            top.addWidget(self.filter_btn)
            v.addLayout(top)

        # ---- 可收缩区域：各维度 chip 行 + 「重置筛选」 ----
        self._panel = QWidget()
        pv = QVBoxLayout(self._panel)
        pv.setContentsMargins(0, 0, 0, 0)
        pv.setSpacing(3)
        for key, label, options in self._facets:
            row = QHBoxLayout(); row.setContentsMargins(0, 0, 0, 0); row.setSpacing(8)
            lbl = QLabel(label)
            lbl.setFixedWidth(44)
            lbl.setStyleSheet("color:#a1a1aa;font-size:11px;")
            row.addWidget(lbl)
            host = QWidget()
            flow = FlowLayout(host, margin=0, spacing=4)
            grp = QButtonGroup(self)
            grp.setExclusive(True)
            pairs = []
            for text, value in options:
                b = QPushButton(text)
                b.setObjectName("Chip")
                b.setCheckable(True)
                b.setCursor(Qt.PointingHandCursor)
                b.clicked.connect(lambda _c, k=key: self._on_chip(k))
                grp.addButton(b)
                flow.addWidget(b)
                pairs.append((b, value))
            self._groups[key] = pairs
            row.addWidget(host, 1)
            pv.addLayout(row)
        foot = QHBoxLayout(); foot.setContentsMargins(0, 0, 0, 0)
        foot.addStretch(1)
        self.reset_btn = QPushButton("重置筛选")
        self.reset_btn.setObjectName("Ghost")
        self.reset_btn.setCursor(Qt.PointingHandCursor)
        self.reset_btn.clicked.connect(self._reset)
        foot.addWidget(self.reset_btn)
        pv.addLayout(foot)
        v.addWidget(self._panel)

        self._sync_sort_btn()
        self._apply_filters_to_chips()
        self.set_open(self._open)

    # ------ 展开 / 收缩 ------
    def set_open(self, on):
        on = bool(on)
        self._open = on
        self._panel.setVisible(on)
        self.filter_btn.setChecked(on)
        self.filter_btn.setText("筛选 ▴" if on else "筛选 ▾")
        self.filter_btn.setToolTip(
            "收起筛选项" if on else
            "展开筛选项：风格 / 地区 / 年份 / 类型 / 收藏 / 评分")

    def is_open(self):
        return bool(self._open)

    def _toggle_open(self):
        self.set_open(not self._open)
        self.toggled.emit(self._open)

    # ------ 内部 ------
    def _on_chip(self, key):
        if self._loading:
            return
        merged = {}
        for pairs in self._groups.values():
            for b, value in pairs:
                if b.isChecked() and isinstance(value, dict):
                    merged.update(value)
                    break
        self._filters = merged
        self.changed.emit()

    def _reset(self):
        self._loading = True
        for pairs in self._groups.values():
            if pairs:
                pairs[0][0].setChecked(True)
        self._loading = False
        self._filters = {}
        self.changed.emit()

    def _apply_filters_to_chips(self):
        """按当前 filters 反选 chip（页面前进/后退不丢筛选状态）。"""
        self._loading = True
        for pairs in self._groups.values():
            target = 0
            for i, (_b, value) in enumerate(pairs):
                if value is None:
                    continue
                if all(self._filters.get(k) == v for k, v in value.items()):
                    target = i
                    break
            pairs[target][0].setChecked(True)
        self._loading = False

    def _sort_label(self):
        name = next((l for k, l, _e in self._sorts if k == self._sort), self._sort)
        suffix = "" if self._sort == "random" else (" ↑" if self._asc else " ↓")
        return f"排序：{name}{suffix}"

    def _sync_sort_btn(self):
        self.sort_btn.setText(self._sort_label())

    def _open_sort_menu(self):
        menu = uiwin.menu(self)
        for key, label, _expr in self._sorts:
            act = menu.addAction(("✓ " if key == self._sort else "   ") + label)
            act.triggered.connect(lambda _c, k=key: self._set_sort(k))
        if self._sort != "random":      # 随机排序无升/降序之分
            menu.addSeparator()
            for asc, label in ((False, "降序"), (True, "升序")):
                act = menu.addAction(("✓ " if asc == self._asc else "   ") + label)
                act.triggered.connect(lambda _c, a=asc: self._set_sort(self._sort, a))
        menu.exec(self.sort_btn.mapToGlobal(self.sort_btn.rect().bottomLeft()))

    def _set_sort(self, key, asc=None):
        self._sort = key
        if asc is not None:
            self._asc = bool(asc)
        self._sync_sort_btn()
        self.changed.emit()

    # ------ 对外 ------
    def sort(self):
        return self._sort

    def asc(self):
        return self._asc

    def filters(self):
        return dict(self._filters)


class LazyGrid(QWidget):
    """**增量渲染**的卡片网格（v1.14.0，反馈 1 / 3 / 8）。

    为什么必须这样：5 万条规模下一次性建 5 万个卡片控件会把 GUI 线程锁死几十秒，
    用户看到的就是「点一下就未响应」。这里改成：
      · 每次只建 `batch` 张卡，建完一批**把控制权交还事件循环**再建下一批；
      · 顶部实时显示「已加载 x / 总数」+ 进度条 —— 加载状态直观可见；
      · 未加载的部分不创建任何控件，也不占内存；
      · 数据本身也按页从数据库取（offset/limit），不把 5 万行一次性读进内存。
    """

    # v1.28.1（反馈）：演员库 / 导演库由每行 5 个改为 **每行 6 个**。
    # 两库共用 kind="actor"（见 _view_actors / _view_directors），所以一处即覆盖两者。
    # 宽度校验：1920 默认窗 − 侧栏 186 − 页面左右边距 40 − 竖滚动条 ≈ 1680；
    # 6 列 = 6×236 + 5×12 = 1476，留有余量，不会把最后一列挤出可视区。
    COLS_BY_KIND = {"media": 8, "actor": 6, "folder": 6}

    # v2.1.4（压测）：窗口外**保留**多少行活卡不销毁（详见 `_render` 里的注释）。
    # 0 = 旧行为（窗口外立即 deleteLater）。3 行 ≈ 24 张卡。
    # ⚠ 只对「来回滚」有效（往下滚时新进入的行本来就必须新建，实测每步仍是 9 张）；
    #   对单向滚动零收益，但成本只是 3 行卡的内存，且能明显减少来回时的删除/重建抖动。
    _KEEP_ROWS = 3

    refresh_requested = Signal()      # v1.16.0：随机排序下点「刷新一下」

    def __init__(self, fetch, make_card, total, kind="media", batch=60, unit="部",
                 refreshable=False, parent=None, virtual=False, count_fn=None,
                 spread=True):
        super().__init__(parent)
        # v2.2.1（反馈 1）：`spread=False` = **不把卡片拉开铺满整行**。
        # 定宽卡片（FolderCard 是 setFixedSize(176, …)）在铺满模式下，列会被
        # 拉成 `可用宽/列数`：1920 窗口、6 列时卡片间距被测出 **87px**，而「文件夹」
        # 页（FlowLayout，spacing=14）是紧凑 14px —— 两页观感完全不像同一种东西。
        # 合集页用它，换来「列数按宽度算 + 左对齐 + 间距恒定 12」。
        self._spread = bool(spread)
        self._fetch = fetch                 # (offset, limit) -> list
        self._make = make_card              # item -> QWidget
        self._total = max(0, int(total))
        # v1.46.13（反馈 2）：扫描中就地刷新时用它重新取总数（拿不到就沿用旧值）
        self._count_fn = count_fn
        self._loaded = 0
        self.batch = max(1, int(batch))
        self.unit = unit
        self._kind = kind
        self._cols = self.COLS_BY_KIND.get(kind, 8)
        self._busy = False
        self._scrollbar = None
        self._error = ""
        self._jump_target = None      # v1.30.0：A-Z 跳转目标下标
        self._jump_cb = None

        # ---- v1.46.0：**窗口化渲染（虚拟化）** ----
        # 通用基础能力：只给「当前可视区 ± overscan 行」建控件，其余用上下两个
        # 固定高度的占位 widget 撑出滚动条高度。10 万条时控件数量恒定（约 30 张），
        # 滚动/跳转时按需换窗口。`virtual=False` 时行为与旧版完全一致（增量建卡）。
        self._virtual = bool(virtual) and self._total > 0
        self._row_h = 0
        # v2.1.2（反馈 30-2）：3 → 2。窗口高 = 可视行 + 2×overscan，一下降 2 行 ≈
        # 18 张卡；滚动时「新建卡数」直接少两成，而 2 行 ≈ 700px 的预渲染余量
        # 对滚轮（每格 60px）完全够用，不会出现拖白。
        self._overscan = 3
        self._window = (-1, -1)
        self._win_key = None
        self._viewport = None
        self._built = []
        self._cards = {}      # 虚拟化：index -> 卡片控件（绝对定位）
        # v2.1.6（需求 3）：**卡片控件池**。滚出窗口的卡不再 `deleteLater()`，
        # 而是 hide 后留在这里，下一格直接 `bind()` 换内容复用 ——
        # 省掉 `QWidget()` 构造 + QSS polish（实测 0.78ms/张，一屏 45 张 ≈ 160ms）。
        # 上限约一屏：池子比窗口还大只是白占内存。
        self._pool = []
        self._POOL_MAX = 56
        self._pool_hit = 0            # 复用次数（调试/冒烟用）
        self._pool_new = 0            # 新建次数
        # v2.1.2（反馈 30-1）：切页返回要回到原位置 —— 由页面把目标偏移塞进来，
        # 首次 `_render` 用它代替滚动条的当前值，并把滚动条同步过去。
        self._restore_value = None
        self._restore_tries = 0
        # v2.1.7：恢复循环是否**已经把位置真正放到位**（`value == want`）。
        # 判「用户是不是自己滚走了」必须依赖它：首次进页 range 还小，`setValue(want)`
        # 会被 `maximum` 夹住，此时 value 偏离 want 是正常的，不能当成用户操作。
        self._restore_landed = False
        # v2.1.6：用户一旦自己滚了滚轮，恢复循环必须**立刻放手**。
        # v2.1.2 的 `_restore_step` 是 25ms × 10 的同步抢位：切回页面后 250ms 内
        # 用户再滚一下，就会被这十次 `setValue(want)` 拉回旧位置 —— 这正是
        # 「向下滚了一下又弹回去」的观感来源。有这个标志就能做到「手一动就交权」。
        self._user_scrolled = False
        # v2.1.2（反馈 30-2）：单次 _render 最多新建多少张卡；剩下的留到下一轮
        # 事件循环（见 `_need_more`）。一张卡要读一张海报（网络盘实测 1~45ms），
        # 一口气建 48 张就是 0.1~1s 的整段卡死 —— 分轮建完，滚动不再「一顿一跳」。
        # ⚠ v2.1.3：**这张预算表是「来回跳」的真正推手，已废**。海报改成后台解码后
        # 建一张卡只要 0.3ms，分轮唯一的后果是「可见行没建完就返回」= 整行空洞。
        # 现在一轮填满整个窗口，`_BUILD_BUDGET` 只留作病态窗口（超高分辨率）的兜底。
        self._BUILD_BUDGET = 400
        self._need_more = False
        self._last_ms = 0.0
        # v2.1.3：取数缓冲 —— 一次多查「窗口 ± 8 行」，滚动一小步就免掉一次 SQL。
        self._buf = None
        self._buf_lo = 0
        self._buf_hi = -1
        self._BUF_PAD_ROWS = 8
        # v2.1.2：快滚降载 —— 慢盘时只建可视行，`_want_full` 由「滚动停下」的
        # 空闲定时器置真，那一轮才把 overscan 行补上。
        self._want_full = False
        self._idle_timer = QTimer(self)
        self._idle_timer.setSingleShot(True)
        self._idle_timer.timeout.connect(self._fill_pad)
        self._body_w = 0
        self._card_h = 0
        self._card_w = 0
        self._card_w_max = 0     # v1.46.6：卡片可伸展到的最大宽（定宽卡片 = 自身）
        self._cell_w = 0         # v1.46.6：当前实际卡片宽
        self._pitch = 0.0        # v1.46.6：每列占的横向格宽（= body 宽 / 列数）
        self._cols_now = 0     # 当前生效列数（虚拟模式按宽度自适应）
        self._scroll_timer = QTimer(self)
        self._scroll_timer.setSingleShot(True)
        self._scroll_timer.setInterval(16)
        self._scroll_timer.timeout.connect(self._render)

        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(8)

        # ⚠ **必须带 parent**（v2.1.8 修）：`self.head` 随后要 `setVisible(False)`，
        #   若无父控件地建出来，任何一次 `setVisible(True)` 都会把它变成**顶层窗口**。
        self.head = QWidget(self)
        hl = QHBoxLayout(self.head)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.setSpacing(10)
        self.count_lbl = QLabel()
        self.count_lbl.setStyleSheet("color:#a1a1aa;font-size:12px;")
        hl.addWidget(self.count_lbl)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(6)
        self.bar.setMaximumWidth(260)
        self.bar.setVisible(False)      # v1.33.0：默认不显示
        hl.addWidget(self.bar, 1)
        # v1.33.0（反馈 2）：**head 必须默认隐藏**。
        # 原缺陷：`_update_head()` 首行是「未接管工具行就 return」，而演员库 / 导演库 /
        # 最近播放 / 合集这四页的 LazyGrid **都没调 `mark_toolbar_placed()`** →
        # 该函数一次都没跑过 → head 保持 QWidget 的默认可见状态 → 里面的
        # QProgressBar（`maximum` 从未设置、也没有任何进度）在工具行右侧画出一条
        # **空槽灰白细条**，就是用户截图里那条「白条」。
        # 影片墙（_wall_page）与智能推荐（_view_smart）调了 mark_toolbar_placed，
        # 所以它们反而是干净的 —— 与用户「只有这四个界面有」的观察完全吻合。
        self.head.setVisible(False)
        v.addWidget(self.head)

        # v1.18.0：加载更多 / 刷新一下 移出网格头部，由页面统一排到工具行
        # （与 排序/筛选 同行、左排序右加载，视觉对齐）。此处只创建并暴露。
        # v1.21.1（反馈 3）：必须以 self 为 parent 且**默认隐藏** —— 页面若没接管
        # （如 _grid 造的「最近播放 / 演员作品 / 合集预览」网格），_update_head() 里的
        # setVisible(True) 会让这个**无父控件**变成独立顶层小窗：切换页面时闪出一个
        # 只有「加载更多」的窗口。加 parent 兜底 + _toolbar_ready 门闩双保险。
        self._refreshable = bool(refreshable)
        self._toolbar_ready = False
        self.more_btn = QPushButton("加载更多", self)
        self.more_btn.setObjectName("Ghost")
        self.more_btn.setCursor(Qt.PointingHandCursor)
        self.more_btn.clicked.connect(lambda: self._pump())
        self.more_btn.setVisible(False)
        self.refresh_btn = QPushButton("刷新一下", self)
        self.refresh_btn.setObjectName("Ghost")
        self.refresh_btn.setCursor(Qt.PointingHandCursor)
        self.refresh_btn.clicked.connect(lambda: self.refresh_requested.emit())
        self.refresh_btn.setVisible(False)

        self._body = QWidget()
        self._grid = QGridLayout(self._body)
        self._grid.setSpacing(12)
        self._grid.setContentsMargins(0, 0, 0, 0)
        v.addWidget(self._body)
        v.addStretch(1)

        if self._total <= 0:
            self.count_lbl.setText("（暂无内容）")
            self.bar.setVisible(False)
            self.more_btn.setVisible(False)
        else:
            self._update_head()
            QTimer.singleShot(0, self._render if self._virtual else self._pump)

    # ------ 对外 ------
    @property
    def total(self):
        """当前总数（扫描中会变，见 live_reload）。"""
        return self._total

    def _upgrade_virtual(self, total):
        """空库时建的页 `_virtual=False`；扫描中新片涌进来 → 就地转成窗口化渲染。

        为什么必须转：`_virtual = virtual and self._total > 0` —— 建页时库是空的
        （「新建媒体库 → 立刻扫描」正是最常见的情形），所以这页天生是**非窗口化**的。
        不转的话，`live_reload()` 第一行 `if not self._virtual: return` 就把自己挡死了，
        用户看到的还是「扫完才出现」。转的时候顺手把滚动条按虚拟模式重挂一次
        （`_page()` 挂的时候 `_virtual` 还是 False，`_viewport` 没记录）。
        """
        self._total = max(0, int(total))
        self._virtual = True
        sb = self._scrollbar
        if sb is not None and _qt_alive(self, sb):
            vp = None
            try:
                p = sb.parentWidget()
                while p is not None:
                    if isinstance(p, QScrollArea):
                        vp = p.viewport()
                        break
                    p = p.parentWidget()
            except RuntimeError:
                vp = None
            self.attach_scroll(sb, vp)
        self._loaded = self._total
        self._cards = {}
        self._win_key = None
        self._update_head()
        try:
            self._render()
        except Exception:
            pass

    def live_reload(self, total=None):
        """v1.46.13（反馈 2）：扫描进行中**就地**刷新可视区的卡片。

        为什么不是重建整页：`_replace_current()` 会换掉整个 stack 页 → 滚动位置归零、
        用户正在看的那屏被顶走。这里只重取「当前窗口」那几十行、原地换卡：
          · 不碰滚动条 → 位置不变；
          · 不复用旧卡（旧卡里装的是**按旧顺序**查到的行，头部插入新片后就会张冠李戴）。
        返回新的总数，取不到时返回 None。
        """
        if total is None and self._count_fn is not None:
            try:
                total = int(self._count_fn())
            except Exception:
                total = None
        if not self._virtual:
            if not total:
                return None            # 还是空的，没什么可刷
            self._upgrade_virtual(total)
            return self._total
        if total is not None and total != self._total:
            self._total = max(0, total)
            self._update_head()
        for w in list(getattr(self, "_cards", {}).values()):
            try:
                w.hide()
                w.deleteLater()
            except RuntimeError:
                pass
        # v2.1.6：池里的卡也必须清 —— 它们绑着旧数据，而这次是「内容变了」
        # （扫描刷新 / 改了内容卡片开关），留着只会让 `bind()` 全部失败后重建。
        for w in list(getattr(self, "_pool", [])):
            try:
                w.setParent(None)
                w.deleteLater()
            except RuntimeError:
                pass
        self._pool = []
        self._cards = {}
        self._drop_buf()              # v2.1.3：内容变了，缓冲必须作废
        self._win_key = None          # 拆掉判重键 → 下次 _render 必重建
        try:
            self._render()
        except Exception:
            pass
        return self._total

    def attach_scroll(self, scrollbar, viewport=None):
        """挂上外层滚动条：滚到接近底部时自动继续加载（虚拟模式下改为换窗口）。"""
        if scrollbar is None:
            return
        # v1.46.7：幂等 —— 页面显式挂一次 + 网格自愈（_adopt_scroll）可能各挂一次，
        # 重复连接会让 valueChanged 回调跑两遍（换卡两次、白费一次查库）。
        if self._scrollbar is scrollbar and self._viewport is not None:
            return
        old = self._scrollbar
        if old is not None and old is not scrollbar and _qt_alive(self, old):
            try:
                old.valueChanged.disconnect(self._on_scroll)
            except (RuntimeError, TypeError):
                pass
        self._scrollbar = scrollbar
        scrollbar.valueChanged.connect(self._on_scroll)
        if self._virtual:
            self._viewport = viewport
            if viewport is None:
                try:
                    viewport = scrollbar.parentWidget()
                except Exception:
                    viewport = None
                self._viewport = viewport
            if self._viewport is not None:
                self._viewport.installEventFilter(self)
                self._vh = max(1, self._viewport.height())
            QTimer.singleShot(0, self._render)
            # 再补一次：首次布局时视口宽度可能还是 0/旧值（列数会算少），
            # 60ms 后布局稳定，再重排一次即可拿到正确列数。
            QTimer.singleShot(60, self._render)

    def _adopt_scroll(self):
        """v1.46.7：没被页面显式 `attach_scroll()` 时，自己沿父链找最近的 QScrollArea。

        为什么必须有这条兜底：虚拟化靠「滚动条 value + 视口高」决定渲染哪几行。
        拿不到滚动条时 `y` 恒为 0、视口高退回 700 兜底 → 只渲染前几行，滚下去空白。
        任何「把网格套进容器再塞给页面」的新写法都会静默触发这个症状，所以在网格
        自己这一层兜住，比要求每个页面都记得传引用可靠（v1.46.7 的「卡在 48 部」）。
        """
        if self._scrollbar is not None or not self._virtual:
            return
        try:
            p = self.parentWidget()
            while p is not None:
                if isinstance(p, QScrollArea):
                    self.attach_scroll(p.verticalScrollBar(), p.viewport())
                    return
                p = p.parentWidget()
        except RuntimeError:
            return

    def _on_scroll(self, value):
        if os.environ.get("LMC_DEBUG_SCROLL"):
            # 排查「向下滚会回退」用（`set LMC_DEBUG_SCROLL=1`）：每来一次 valueChanged
            # 就记下 value / 滚动条上限 / body 高度 / 当前渲染窗口 ——
            # 「上限变小」= range 被压缩导致夹取，「value 变小但没有 SCROLL set」= 用户操作，
            # 有 `SCROLL set` 紧跟其后 = 程序把位置抢回去了。
            # ★ v2.1.6：再补「变化量 + 调用栈」。`setValue` 是**同步**发 valueChanged 的，
            #   所以回退发生时栈顶一定带着真凶（`_restore_step` / `_render` / Qt 内部夹取），
            #   比事后猜「是不是竞态」可靠得多。只在回退或大跳变时才打栈，避免刷屏。
            try:
                _sb = self._scrollbar
                _prev = getattr(self, "_dbg_prev_v", None)
                self._dbg_prev_v = value
                _d = (value - _prev) if _prev is not None else 0
                _extra = ""
                if _prev is None or _d < 0 or abs(_d) >= 300:
                    try:
                        import traceback
                        _st = [f.name for f in traceback.extract_stack()[-8:-1]]
                        _extra = " d=%s stack=%s" % (_d, ">".join(_st))
                    except Exception:
                        _extra = " d=%s" % _d
                applog.log("SCROLL on v=%s max=%s body=%s win=%s rl=%s rv=%s t=%.3f%s"
                           % (value,
                              _sb.maximum() if _qt_alive(self, _sb) else -1,
                              self._body.height() if _qt_alive(self, self._body) else -1,
                              getattr(self, "_window", None),
                              getattr(self, "_restore_left", 0),
                              getattr(self, "_restore_value", None),
                              time.monotonic(), _extra))
            except Exception:
                pass
        if self._virtual:
            if not self._scroll_timer.isActive():
                # v2.1.2（反馈 30-2）：**自适应节流**。上一轮渲染若花了 60ms，
                # 16ms 后就把下一轮排进来也只会让它排队积压，越滚越迟钝；这里按
                # 上一轮实测耗时放大间隔（上限 50ms）。
                # ⚠ 上限别给太大：拖滚动条到某个位置后要 ≤50ms 就出画面，否则像卡住。
                ms = float(getattr(self, "_last_ms", 0.0))
                self._scroll_timer.start(16 if ms < 24 else min(50, int(ms)))
            return
        if self._loaded >= self._total:
            return
        sb = self._scrollbar
        if sb is None or not _qt_alive(self, sb):
            return
        if value >= sb.maximum() - 240:
            self._pump()

    def _fill_pad(self):
        """v2.1.2（反馈 30-2）：滚动停下 250ms 后，把快滚时省掉的 overscan 行补上。

        快滚期间只建可视行；用户一停手就补预取，等到真正继续滚时目标行已在。
        """
        if not self._virtual:
            return
        self._want_full = True
        self._win_key = None           # 强制重算一遍（要建的是「全网窗口」）
        try:
            self._render()
        except Exception:
            pass

    def scroll_to(self, value):
        """v2.1.2（反馈 30-1）：请求恢复滚动位置（切页返回时用）。

        为什么不能由页面直接 `scrollbar.setValue(v)`：`_page()` 刚建好时布局还没跑过，
        滚动条的 `maximum` 还是 0 —— `setValue(3000)` 会被静默夹成 0，位置就丢了。
        所以这里分两件事：
          · `_restore_value` 交给 `_render` 算窗口（卡片一次就位，不闪）；
          · `_restore_step` 在 ~250ms 内反复 `setValue`，等布局把 range 撑开后就落住。
        到期即**交还控制权**（清空 `_restore_value`），之后完全跟随真实滚动条，
        绝不会因为一次恢复而把用户的滚动「粘住」。
        """
        try:
            self._restore_value = max(0, int(value))
        except Exception:
            self._restore_value = None
            return
        self._user_scrolled = False         # v2.1.6：新一轮恢复重新获得掌控权
        self._restore_landed = False        # v2.1.7：本轮还没落到位
        self._restore_left = 10             # ≈ 10 × 25ms = 250ms
        QTimer.singleShot(0, self._restore_step)

    def _release_restore(self):
        """v2.1.7：立刻放弃位置恢复，把控制权还给用户/真实滚动条。

        三处触发（用户滚轮 / 位置被改走 / 次数用尽）共用同一收尾，避免三份
        各写一半 —— 少清一个 `_restore_value` 就会在下一次 `_render` 里继续
        按旧偏移算窗口（卡片整块错位，看起来还是「跳」）。
        """
        self._restore_value = None
        self._restore_left = 0
        self._restore_landed = False
        try:
            self._win_key = None
            self._render()
        except Exception:
            pass

    def _restore_step(self):
        v = getattr(self, "_restore_value", None)
        if v is None:
            return
        # v2.1.6：用户已经自己滚了 → 立刻交权，绝不把他拉回旧位置。
        # 这是「滚一下又弹回去」的直接成因：恢复循环要跑 250ms，
        # 用户在这段窗口里滚动，下一次 `setValue(want)` 就把位置抢走了。
        if getattr(self, "_user_scrolled", False):
            self._release_restore()
            return
        sb = self._scrollbar
        if sb is not None and _qt_alive(self, sb):
            want = int(v)
            try:
                cur = int(sb.value())
                maxv = int(sb.maximum())
            except RuntimeError:
                cur, maxv = want, want
            # ★ v2.1.7（反馈 39-2 / 40-2）：**「快滚回退」的真正病灶就在这里**。
            # `_user_scrolled` 只有 `LazyGrid.wheelEvent` 会置位，但真机上有两条
            # 完全不经过它的路径照样能改 value：
            #   ① 滚轮事件被直接投递给视口（`QApplication.sendEvent(vp, ev)`——探针
            #      就是这么注入的；Qt 也不会把它再冒泡回 `wheelEvent`）；
            #   ② 用户直接拖滚动条滑块，或触摸板惯性滚动。
            # 于是这个 250ms 的循环继续 `setValue(want)`，把刚滚出去的 3840 硬拽回
            # 3600 —— 观感就是「滚快了页面往回跳」。这里不再只信标志位，直接看事实：
            # **已经落到位过（`_restore_landed`）却被改走了** → 只可能是用户，立刻交权。
            # ⚠ 必须先判 landed：首次进页 range 还是 0，`setValue` 被夹住，此时
            #   偏差是正常的，误交权会把「位置记忆」彻底废掉。
            if (self._restore_landed and maxv >= want
                    and abs(cur - want) > 1):
                self._release_restore()
                return
            try:
                sb.setValue(want)
            except RuntimeError:
                pass
            try:
                self._restore_landed = abs(int(sb.value()) - want) <= 1
            except RuntimeError:
                pass
        if os.environ.get("LMC_DEBUG_SCROLL"):
            try:
                applog.log("SCROLL set want=%s now=%s max=%s left=%s t=%.3f"
                           % (v, sb.value() if _qt_alive(self, sb) else -1,
                              sb.maximum() if _qt_alive(self, sb) else -1,
                              getattr(self, "_restore_left", 0),
                              time.monotonic()))
            except Exception:
                pass
        self._restore_left = int(getattr(self, "_restore_left", 0)) - 1
        if self._restore_left <= 0:
            self._restore_value = None      # 交还控制权
            self._restore_landed = False
            # 最后一遍：窗口可能是在「布局还没定型」时算的，按最终位置重画一次
            try:
                self._win_key = None
                self._render()
            except Exception:
                pass
            return
        QTimer.singleShot(25, self._restore_step)

    def mark_toolbar_placed(self):
        """v1.21.1（反馈 3）：页面工具行已接管 more_btn/refresh_btn，解除浮动窗门闩。

        _view_recent / _view_actor_detail / _view_collections 等走 _grid() 造的
        「小列表网格」**没有**工具行，按钮必须一直隐藏；只有 _wall_page 这种带工具行
        的网格才调本方法，让按钮按加载进度正常显隐。门闩未开时 _update_head 不碰
        这两个按钮的可见性，从而杜绝「无父控件凭空变成顶层小窗」的故障。
        """
        self._toolbar_ready = True
        if self._refreshable:
            self.refresh_btn.setVisible(True)
        self._update_head()

    def _update_head(self):
        # v1.18.0（反馈 1）：隐藏加载进度读条「正在读取… 已加载 X / Y 部（Z%）」。
        # 数万部的库下长期停在 0% 显得像卡死；改为加载中不显示计数/进度，
        # 仅在全部载入后给出最终「共 N 部」，卡片本身增量出现即是最直观的进度反馈。
        # v1.21.1（反馈 3）：未 mark_toolbar_placed 的网格（_grid 小列表）其按钮
        # 默认隐藏，这里**不**改可见性，避免它们被 setVisible(True) 后变成浮动窗。
        # v1.33.0（反馈 2）：**这里必须主动把 head 收起来，不能只 return。**
        # 演员库 / 导演库 / 最近播放 / 合集都没调 mark_toolbar_placed → 本函数以前
        # 一次都没执行过，head 就一直是可见的，`bar`（QProgressBar，无进度）画出
        # 一条空槽白条挂在工具行右侧。显式 hide 一次，把这条路径钉死。
        if not self._toolbar_ready:
            self.head.setVisible(False)
            return
        if self._virtual:
            # v1.46.0：窗口化渲染 —— 不再有「加载进度」，直接给总数
            self.head.setVisible(True)
            self.count_lbl.setText(f"共 {self._total} {self.unit}（仅渲染可视区）")
            self.bar.setVisible(False)
            self.more_btn.setVisible(False)
            self.refresh_btn.setVisible(self._refreshable)
            return
        if self._loaded >= self._total:
            self.head.setVisible(True)
            self.count_lbl.setText(f"共 {self._total} {self.unit}（已全部载入）")
            self.bar.setVisible(False)
            self.more_btn.setVisible(False)
        else:
            self.head.setVisible(False)     # 加载中不显示计数/进度读条
            self.more_btn.setVisible(True)

    # ---------- v1.46.0：窗口化渲染（虚拟化） ----------
    def _clear_cards(self):
        if not _qt_alive(self, self._grid):
            return
        while self._grid.count():
            it = self._grid.takeAt(0)
            w = it.widget() if it is not None else None
            if w is not None:
                w.setParent(None)
                w.deleteLater()
        self._built = []
        self._drop_buf()

    def _safe_fetch(self, off, lim):
        try:
            return self._fetch(int(off), int(lim)) or []
        except Exception as e:
            self._error = f"{type(e).__name__}: {e}"
            applog.log(f"读取列表失败：{self._error}", "error")
            return []

    def _drop_buf(self):
        """丢掉取数缓冲（内容可能变了：扫描刷新 / 重建卡片）。"""
        self._buf = None
        self._buf_lo = 0
        self._buf_hi = -1

    def _items_for(self, r0, r1, cols):
        """取 [r0*cols, (r1+1)*cols) 这一段的条目，**优先命中取数缓冲**。

        v2.1.3：原来每换一次窗口就同步查一次库（真机实测 21ms，占一轮渲染的六成）。
        滚动一小步只要新建一行卡，却每次都要付这 21ms，节流间隔被顶到 35ms 以上，
        滚轮量越积越多 —— 用户看到的就是「卡一下、猛跳一段」。
        现在一次多查「窗口 ± 8 行」压进缓冲，连续滚动基本零查询，一轮渲染压到 ~8ms。
        """
        lo = max(0, int(r0) * int(cols))
        hi = min(self._total, (int(r1) + 1) * int(cols))
        if hi <= lo:
            return []
        if self._buf is not None and lo >= self._buf_lo and hi <= self._buf_hi:
            buf = self._buf
            return [buf[i] for i in range(lo, hi) if i in buf]
        pad = max(int(cols), int(cols) * int(self._BUF_PAD_ROWS))
        flo = max(0, lo - pad)
        fhi = min(self._total, hi + pad)
        rows = self._safe_fetch(flo, max(0, fhi - flo))
        self._buf = {flo + k: it for k, it in enumerate(rows)}
        self._buf_lo = flo
        self._buf_hi = flo + len(rows)
        buf = self._buf
        return [buf[i] for i in range(lo, min(hi, self._buf_hi)) if i in buf]

    def _render(self):
        """只渲染「可视区 ± overscan 行」——**绝对定位 + 增量换卡**（v1.46.1）。

        为什么不用 QGridLayout / 先清后建：那样每次换窗口都要**删掉全部卡片再重建**，
        真实显示上会闪一下（用户反馈的「滚轴时页面一闪闪 / 消失」）；高频滚动时
        每 tick 清一次，观感更差。

        现在的做法（通用，任何 `virtual=True` 的网格都适用）：
          1. `_body` 高度 = 总行数 × 行高 → 滚动条由它撑开，不再用上下占位；
          2. 每张卡 `setGeometry(...)` 绝对定位，**不走布局**；
          3. 新进入窗口的卡**先建出来**，再删离开窗口的卡 —— 任何一帧都有内容。
        """
        if not self._virtual or not _qt_alive(self, self._body):
            return
        # v1.46.7：兜底自愈 —— 页面没把滚动条交过来时，先沿着父链自己去认领。
        self._adopt_scroll()
        # v1.46.2：页面已切走（不可见 / body 不再是自己的孩子）时**绝不建卡**，
        # 否则 setParent 失败会让卡片变成顶层窗口（空白小窗的第二个来源）。
        try:
            if not self.isVisible():
                return
            if self._body.parent() is not self:
                return
        except RuntimeError:
            return
        sb, vp = self._scrollbar, self._viewport
        if sb is not None and not _qt_alive(self, sb):
            return
        if vp is not None and not _qt_alive(self, vp):
            return
        vh = max(120, int(getattr(vp, "height", lambda: 700)()) if vp is not None else 700)
        # v2.1.2（反馈 30-1）：位置恢复优先 —— 页面刚建好时滚动条还是 0，
        # 用 `_restore_value` 代替它算窗口，卡片一次就位，_flush_restore 再同步滚动条。
        if self._restore_value is not None:
            y = max(0, int(self._restore_value))
        else:
            y = int(sb.value()) if sb is not None else 0
        if self._row_h <= 0:
            rows = self._safe_fetch(0, 1)
            if not rows:
                return
            probe = self._make(rows[0])
            probe.setParent(self._body)
            probe.hide()
            probe.adjustSize()
            self._row_h = max(1, probe.height() + 12)
            self._card_h = max(1, probe.height())
            # ★ v1.46.6：卡片宽取**最小宽**（`minimumWidth`），不是 `width()` ——
            #   v1.46.6 起演员卡宽度可伸缩（没有 setFixedSize），未布局时的 width()
            #   会返回默认值 640，列数会算成 1 列。`minimumWidth()` 对定宽卡片
            #   （PosterCard 的 setFixedSize）返回的就是那个定宽，两边都正确。
            self._card_w = max(1, probe.minimumWidth() or probe.width())
            self._card_w_max = max(self._card_w, probe.maximumWidth() or self._card_w)
            probe.deleteLater()
            self._window = (-1, -1)
            self._win_key = None
        rh = self._row_h

        # —— 先算宽度 / 列数 / 卡片宽 / 水平偏移 ——
        # ⚠ 顺序至关重要（v1.46.6 修的真缺陷）：`total_rows`、`r0/r1`、`body` 高度
        # 都必须用**最终的列数**。v1.46.5 及以前先用标称列数（actor=6）算出总行数、
        # 再把 cols 换成自适应值（1680 宽下是 5）→ body 高度按 6 列算（990 行），
        # 内容实际需要 1188 行 → **最后 987 位演员永远滚不到**（真机实测：拉到底
        # 索引停在 4949，应为 5936）；同时 r0/r1 的行窗口与摆位坐标系也不自洽。
        # 宽度以**视口**为准（页面左右边距各 20）：body 与"摆卡片用的宽度"永远一致。
        # 再留 20px 余量：页面里的工具条（筛选条）自身最小宽比 body 大 18px
        # （内部滚动区），不留这 20 就会把 host 顶宽 → 底部冒一条横向滚动条（实测 hmax=16）。
        vpw = int(vp.width()) if vp is not None else int(self.width())
        width = max(200, vpw - 40 - 20)
        gap0 = 12
        cw = self._card_w or 217
        cmax = max(cw, getattr(self, "_card_w_max", cw))
        # 能放几列：以**最小卡宽**为准（保证每张卡至少 cw 宽）
        cols_fit = max(1, int((width + gap0) // (cw + gap0)))
        cols_fit = min(cols_fit, 24)
        cols = min(cols_fit, max(1, self._total))
        # 只有「条目足够排满一整行」时才把卡片/间距拉开铺满整行。
        # 条目太少时（如只有 3 张卡）硬铺满会让卡片被拉开到 1/3 屏一格，观感像散了架
        # —— 这种情况下保持常规间距、从左边排起（右侧空白是"东西本来就少"的正常表现）。
        # v2.2.1：`spread=False` 的网格（合集）**永远**走这条分支 —— 定宽卡片铺满
        # 只会把列间距拉到 87px（见 `__init__` 里的量测），与「文件夹」页的 14px 判若两页。
        stretch = (self._total >= cols_fit) and bool(getattr(self, "_spread", True))
        if stretch:
            # 均分：pitch = 每列占的横向格宽；卡片在格内居中，剩余给列间距。
            pitch = width / float(cols)
            cell_w = int(round(pitch - gap0))
            cell_w = max(cw, min(cmax, cell_w))
        else:
            cell_w = cw
            pitch = float(cw + gap0)
        self._cols_now = cols
        self._cell_w = cell_w
        self._pitch = pitch
        self._x_off = 0            # 由 pitch 决定，不再需要整体居中偏移

        total_rows = max(1, (self._total + cols - 1) // cols)
        r0 = max(0, y // rh - self._overscan)
        r1 = min(total_rows - 1, (y + vh) // rh + self._overscan)
        # 真正落在视口里的行（不含 overscan）
        vis0 = max(r0, min(r1, y // rh))
        vis1 = max(vis0, min(r1, (y + vh) // rh))

        # v2.1.2（反馈 30-2）：**快滚降载**。上一次渲染超过 40ms（网络盘 / 慢盘读海报
        # 就是这个量级）时，这一轮只建可视行，overscan 行交给「滚动停下 250ms」后的
        # 补建。理由是滚动途中预取行大概率直接被跳过 —— 建了等于白建，而每张卡都要
        # 读一次海报。实测（1500 张真实海报 / 网络盘）：可视 5 行 vs 全网 9 行，
        # 单次滚动少建四成卡，卡顿总额同步下降。
        # ⚠ v2.1.3：**这一条本身就是「整行空洞」的来源**，已停用。降载期间 overscan
        # 行不建卡，而滚动一步之后那一行就变成可视行 —— 在下一轮 `_render` 建好之前
        # 它是一整条纯空带；上一版的渲染又要 700~1200ms，用户看到的就是那一秒的洞。
        # 海报改后台解码后建一张卡 0.3ms，「省着建」省不到什么，反而制造空洞。
        # 留着这句赋值只为让调试日志里的 skip 字段仍有意义（恒 False）。
        skip_pad = False

        # 判重键必须包含「行窗口 + 列数 + 卡片宽 + 可用宽」：任何一项变化都要重排，
        # 否则窗口拉宽后卡片还停在旧列位。
        # ⚠ 键里用**全网窗口**（r0/r1）而不是「本轮实际要建的范围」：降载与补建
        # 之间只差「建不建预取行」，窗口本身没变，键变了会白重排一次。
        _key = (r0, r1, cols, width, cell_w)
        # v2.1.2（反馈 30-2）：`_need_more` 为真时**不能**提前返回 —— 上一轮被建卡
        # 预算推迟的卡还没补上，必须再来一轮，否则那几格永远是空的。
        if _key == getattr(self, "_win_key", None) and self._cards and not self._need_more:
            return
        if _key != getattr(self, "_win_key", None):
            self._need_more = False
        self._win_key = _key
        self._window = (r0, r1)

        t_start = time.monotonic()
        try:
            self._body.setFixedSize(width, total_rows * rh)
        except RuntimeError:
            return
        # body 尺寸刚定下来，滚动条 range 可能还是旧值 —— 位置落位由 `_restore_step`
        # 的定时器负责（见 scroll_to），这里不重复做。

        # v1.46.8（反馈）：滚动换窗也要点亮状态栏进度条（文案「缓存中」）。
        # 原来只有「首屏首次建卡」会 set_busy(-1)，之后无论滚到哪都不再上报 →
        # 用户在列表里滚动换页时进度条永远是空槽，观感就是「载入/缓存的高亮没了」。
        # 点亮放在**查库之前**：查库（search_media + 演职员批量查询）才是耗时大头，
        # 等建完卡再点亮的话，慢查询期间进度条还是空的。
        _old_idx = set(self._cards)
        set_busy(-1, "载入中" if not _old_idx else "缓存中")
        rows = self._items_for(r0, r1, cols)
        cells = []                       # (row, c, idx, item)
        i = 0
        for row in range(r0, r1 + 1):
            base = row * cols
            if base >= self._total:
                break
            n = min(cols, self._total - base)
            for c in range(n):
                if i >= len(rows):
                    break
                cells.append((row, c, base + c, rows[i]))
                i += 1

        # v2.1.2：建卡顺序 = **可视行优先**（自上而下）→ 下方 overscan → 上方 overscan。
        # 为什么要排：一次 `_render` 只肯建 `budget` 张卡，被推迟的卡必须落在
        # 视口之外，否则用户会看到「上半屏空着」。窗口正常滚动时新增只有一行，
        # 根本用不到预算，排序也不花什么时间。
        def _rank(cell):
            row = cell[0]
            if vis0 <= row <= vis1:
                return (0, row)
            if row > vis1:
                return (1, row)
            return (2, -row)

        # v2.1.2：预算按「一整行」取整 —— 一行是可视上最小的完整单位，按行补给
        # 不会出现「半行占着、另一半空着」的割裂感；`_BUILD_BUDGET` 只作硬上限。
        # v2.1.3：**预算必须 ≥ 本轮要建的全部格子**。原来 `max(4, min(16, cols))`
        # = 一行的量，而可视区有 3 行：第 1 轮只建出最上面一行，下面两行是空的，
        # 剩下的靠 `_need_more` 连着几轮补 —— 每轮还要重查一次库。截图里
        # 「只填了 2 行 + 一整行高的空洞」就是这几轮的中间态。海报后台化之后
        # 建一张骨架卡 ≈ 0.3ms，整窗（45 张）也就十几毫秒，没有分轮的理由。
        budget = max(4, min(int(getattr(self, "_BUILD_BUDGET", 400)), len(cells)))
        ordered = sorted(cells, key=_rank) if len(cells) > budget else cells

        made = {}
        todo = []
        for row, c, idx, item in ordered:
            w = self._cards.get(idx)
            if w is not None:
                made[idx] = w          # 已有就复用（**降载也绝不删已有**，见下）
                continue
            if skip_pad and not (vis0 <= row <= vis1):
                # 快滚降载：预取行这一轮**不新建**。只跳过新建，不删已有 ——
                # 否则「可视窗口 / 全网窗口」来回切会把同一张卡反复删了重建
                # （实测这样反而多建 5 倍卡，越降越卡）。
                continue
            todo.append((row, c, idx, item))

        built = 0
        for row, c, idx, item in todo:
            if built >= budget:
                break                  # 剩下的由 `_need_more` 在下一轮补
            built += 1
            # v2.1.6：先试控件池 —— 拿一张滚出窗口的旧卡，bind() 就地换内容。
            # bind() 返回 False（卡高不同 / 卡片已失效）就回池继续找下一张。
            w = None
            while self._pool:
                cand = self._pool.pop()
                try:
                    if cand.bind(item):
                        w = cand
                        self._pool_hit += 1
                        break
                except (AttributeError, RuntimeError):
                    pass
                # 承接不了：这张卡已经被 hide 且脱离了 _cards，直接回收掉
                try:
                    cand.setParent(None)
                    cand.deleteLater()
                except RuntimeError:
                    pass
            if w is None:
                try:
                    w = self._make(item)
                    self._pool_new += 1
                except Exception as e:
                    # v1.46.2：建卡失败也要留下**等高占位**，否则该格子是一个洞
                    # （用户截图里行与行之间那道"间隙"就是这种洞 + 被裁的高度）
                    applog.log(f"建卡失败 idx={idx}: {e}", "error")
                    w = QFrame()
                    w.setObjectName("CardPlaceholder")
            w.setParent(self._body)
            made[idx] = w
        for row, c, idx, item in cells:
            w = made.get(idx)
            if w is not None:
                try:
                    h = w.height() or (rh - 12)
                    # 高度用于实测行高时可能偏小（还没应用固定尺寸），兜底取 rh-12
                    if h < 20:
                        h = rh - 12
                    # 横向：第 c 列占据 [c*pitch, (c+1)*pitch)，卡片在格内居中 →
                    # 左侧零留白、右侧零留白，且列间距随窗口宽度连续变化。
                    x = int(round(c * pitch + (pitch - cell_w) / 2.0))
                    # ⚠ 必须用**绝对行坐标** row*rh：`_body` 有整个列表那么高，
                    # 滚动条滚的是整页；若按 (row-r0) 摆，卡片会全堆在 body 顶部，
                    # 滚到中间就是一片空白（用户截图的「间隙 / 消失」正是这个）。
                    w.setGeometry(x, row * rh, cell_w, h)
                    w.show()
                except RuntimeError:
                    pass
        keep = {}
        # ⚠ 列数 / 可用宽 / 卡宽任一变化时，`idx` 与「哪一格」的对应关系就变了 ——
        #   此时绝不能保留旧卡（否则会被当成本窗口的卡直接复用 → 显示上一套布局的内容）。
        #   冒烟里那条「滚一行新建 0 张」就是这么翻出来的：列数 8→3 之后，
        #   旧卡 idx=24 原指「第 3 行第 0 列」，新布局里却指「第 8 行第 0 列」。
        _layout_key = (cols, width, cell_w)
        _keep_rows = self._KEEP_ROWS if _layout_key == getattr(
            self, "_keep_layout", _layout_key) else 0
        self._keep_layout = _layout_key
        keep_lo = (r0 - _keep_rows) * cols
        keep_hi = (r1 + _keep_rows + 1) * cols - 1
        for idx, w in self._cards.items():
            if idx in made:
                keep[idx] = w
                continue
            # v2.1.4：**窗口外不立刻销毁**。压测实测（真窗口 1920×1080、45 张/窗）：
            # 单轮 `_render` 中位 162ms，其中绝大部分是逐张 `QWidget.show()`
            # （0.78ms 自身 + QSS polish，45 张 ≈ 160ms）—— 而滚轮一格只走 60px，
            # 窗口才挪 1 行，却要把整窗 45 张全删了重建。结果是「每滚一格卡 150ms」。
            # 保留窗口上下各 `_KEEP_ROWS` 行活卡后，小幅滚动通常 0 新建（只改位置），
            # 只有真正跨出余量才建新卡。余量不放太大：每行 8 张 ≈ 8 个控件树。
            # ⚠ 只影响「销毁时机」，不影响窗口计算与卡片位置 —— 即使某张卡意外
            # 落在保留区外被留下，它也只会被 body 裁掉，不会画到错误的位置上。
            if keep_lo <= idx <= keep_hi:
                keep[idx] = w
                continue
            # v2.1.6：出窗口的卡进控件池（不是销毁）。下一格 `bind()` 直接复用，
            # 省掉重建控件 + QSS polish 的开销。
            try:
                w.hide()
                try:
                    if getattr(w, "_selected", False):
                        w.set_selected(False)      # 停掉隐藏卡上的流光定时器
                except (AttributeError, RuntimeError):
                    pass
                if len(self._pool) < self._POOL_MAX and hasattr(w, "bind"):
                    # v2.1.6：这张卡可能正被 MainWindow 记成「当前选中」。
                    # 它马上要 bind 成另一部片子，引用必须摘掉 —— 否则用户再点
                    # 工具栏的「收藏」会作用到卡片现在显示的那一部上。
                    try:
                        mw = getattr(getattr(w, "_on_select", None), "__self__", None)
                        if mw is not None and getattr(mw, "_selected_card", None) is w:
                            mw._selected_card = None
                    except Exception:
                        pass
                    self._pool.append(w)
                else:
                    w.setParent(None)
                    w.deleteLater()
            except RuntimeError:
                pass
        # ⚠ 必须重建字典：被销毁的项要从 `_cards` 摘掉，否则字典只增不减
        #   （第一版照抄旧代码只 `self._cards = made` 而忘了这里，活卡滚到 369 张）。
        keep.update(made)
        self._cards = keep
        self._built = list(keep.values())
        self._loaded = min(self._total, (r1 + 1) * cols)
        # 滚动换窗：有新卡片要建 → 报「缓存中」，让状态栏进度条点亮
        # （NULL 到 NULL 之间的最短可见时长由 MainWindow._on_busy 保证）。
        set_busy(None)
        self._update_head()
        # v2.1.2（反馈 30-2）：预算用完 → 记下「还有格子没建」，下一轮事件循环接着补。
        # 不清 `_win_key`，所以那一轮只补卡、不重算窗口，也不重新查库（除 fetch 之外）。
        self._need_more = len(todo) > built
        if self._need_more:
            QTimer.singleShot(0, self._render)
        if not skip_pad and not self._need_more:
            self._want_full = False    # 满窗已建完 → 下次滚动重新按需降载
        self._last_ms = (time.monotonic() - t_start) * 1000.0
        # v2.1.8（反馈 4）：**滚动前预取封面**。
        # 症状：「图片只有滚轴到了才渲染」—— 每张卡的封面只在 `bind()` 里发起解码，
        #   而 bind 只对已建出来的卡调用，overscan 行之外的封面一张都没开始读。
        #   用户往下一滚，新一行的卡先出占位图、再等磁盘解码，观感就是「滚到哪读到哪」。
        # 做法：窗口之外**再向下 2 行**的封面，先把解码结果灌进 `_COVER_CACHE`（不建卡）。
        #   等真正滚到那里时 `_cover_cached()` 直接命中 → 卡一出现就是成图。
        # 只预取「向下」：滚轮 99% 是往下走；向上回滚时上一屏多半还在缓存里
        #   （`_COVER_CACHE` 是 800 张的 LRU，约 17 屏）。
        # 代价：一次最多 2×cols 次后台解码，命中缓存则零开销；用 singleShot 错开，
        #   绝不和本轮建卡抢主线程。
        if not self._need_more:
            try:
                QTimer.singleShot(40, lambda: self._prefetch_covers(r0, r1, cols))
            except Exception:
                pass
        if os.environ.get("LMC_DEBUG_GRID"):
            # 只在排查时开（`set LMC_DEBUG_GRID=1`）：把每一轮渲染的窗口、预算、
            # **空洞数**都写进 app.log。真机没有控制台，「滚动时出现一条空白带」
            # 这类问题只能靠「哪一轮窗口里有几格没建出来」来定位。
            _want_idx = set(row * cols + c for (row, c, _i, _it) in cells)
            _holes = len(_want_idx - set(made))
            applog.log("GRID y=%s win=(%s,%s) vis=(%s,%s) cols=%s cw=%s rows=%s "
                       "cells=%s cards=%s built=%s holes=%s need=%s skip=%s "
                       "ph=%s pn=%s pool=%s ms=%.1f"
                       % (y, r0, r1, vis0, vis1, cols, cell_w, len(rows),
                          len(cells), len(made), built, _holes, self._need_more,
                          skip_pad, self._pool_hit, self._pool_new,
                          len(self._pool), self._last_ms))

    #: 视口**下方**预取几行（v2.2.2 由 2 提到 5）。一行 8 张 → 40 张 ≈ 1.6 屏。
    #  为什么敢加大：本机实测「滚一屏」的封面本来就要读，提前读只是把耗时挪到滚动之前；
    #  命中缓存时零开销（`_cover_cached` 只查内存）。5 行 ≈ 40 次后台解码，队列上限 800。
    PREFETCH_DOWN = 5
    #: 视口**上方**预取几行（回滚用）。只留 2 行：滚轮 99% 往下，上方还有 `_KEEP_ROWS`
    #  的活卡与 LRU 缓存兜着（800 张 ≈ 20 屏）。
    PREFETCH_UP = 2

    def _prefetch_covers(self, r0, r1, cols):
        """把视口**上下**几行的封面先解码进缓存（不建卡），滚到那里即可直接命中。

        v2.1.8：只预取下方 2 行（用户反馈「图片只有滚轴到了才渲染」）。
        v2.2.2（0163「加大画面外预加载，做到无缝滚动的感觉」）：下方 2 → 5 行、上方补 2 行。
        判据仍是「缓存里没有才请求」—— 已解过的、正在解的都不会重复读盘。

        只处理有 `_img` 的卡（海报卡）；演员/导演/文件夹卡尺寸不同、各自的
        avatar / 拼贴逻辑本来就带缓存，不在此列 —— 拿错尺寸 `_cover_cached` 永远
        不命中，白读一次盘还占缓存位。
        """
        try:
            if not self._virtual or not self._cards or not self.isVisible():
                return
            if not _qt_alive(self, self._body):
                return
            card = next(iter(self._cards.values()))
            lb = getattr(card, "_img", None)
            if lb is None or not _qt_alive(self, lb):
                return
            w, h = int(lb.width()), int(lb.height())
            if w <= 1 or h <= 1:
                return

            spans = []
            down_lo = (int(r1) + 1) * cols
            if down_lo < self._total:
                spans.append((down_lo, cols * self.PREFETCH_DOWN))
            up_hi = int(r0) * cols                       # 上方：r0 之前那几行
            if up_hi > 0:
                up_lo = max(0, (int(r0) - self.PREFETCH_UP) * cols)
                spans.append((up_lo, up_hi - up_lo))

            for off, lim in spans:
                for it in self._safe_fetch(off, lim) or []:
                    try:
                        p = it.get("poster") or it.get("thumb")
                    except AttributeError:
                        continue
                    if not p or _cover_cached(p, w, h) is not None:
                        continue
                    _folder_fetch_cover(p, w, h, lambda: None)
        except Exception:
            return

    def wheelEvent(self, ev):
        """v1.46.6（反馈 1）：虚拟网格里，滚轮一律转交给页面视口。

        为什么需要：卡片是 `_body` 的子控件，用户在卡片上滚滚轮时事件先到卡片；
        Qt 的「未处理就冒泡给父控件」只在**真实窗口事件**那条链上由
        `QWidgetWindow::handleWheelEvent` 完成，层级一深就容易到不了 QScrollArea
        → 观感就是「只显示第一批，怎么滚都不再载入」。
        这里在网格这一层截住并直接投给视口，行为与「光标停在页面空白处滚动」一致。
        """
        try:
            vp = self._viewport
            if self._virtual and vp is not None and _qt_alive(self, vp):
                # v2.1.6：真实滚轮 → 标记「用户已接管」，让还在跑的恢复循环停手
                self._user_scrolled = True
                QApplication.sendEvent(vp, ev)
                ev.accept()
                return
        except Exception:
            pass
        super().wheelEvent(ev)

    def eventFilter(self, obj, ev):
        # ★ v2.1.7（反馈 39-2 / 40-2）：位置恢复只跑 250ms，但这段时间里任何一次
        # **滚轮 / 触摸板 / 惯性滚动**都必须立刻让恢复循环停手，否则下一拍
        # `setValue(want)` 就把用户刚滚出去的位置抢回去（「滚快了往回跳」）。
        # 为什么必须在**视口**这一层拦：滚轮事件可能被直接投递给视口
        # （`QApplication.sendEvent(vp, ev)`），Qt 不会再冒泡到 `LazyGrid.wheelEvent`，
        # 那里的 `_user_scrolled = True` 就漏掉了。视口是本网格 EventFilter 的订阅方，
        # 事件一定先过我这里。
        et = ev.type()
        if et in (QEvent.Wheel, QEvent.ScrollPrepare, QEvent.Scroll):
            if getattr(self, "_restore_value", None) is not None:
                self._user_scrolled = True
        elif self._virtual and et == QEvent.Resize:
            try:
                self._body_w = max(120, obj.width())   # 视口宽度变了 → 重算列宽
                self._cols_now = 0
                self._window = (-1, -1)
                self._win_key = None
                if not self._scroll_timer.isActive():
                    self._scroll_timer.start(0)
            except Exception:
                pass
        return super().eventFilter(obj, ev)

    def _pump(self):
        if self._virtual:
            self._render()
            return
        if self._busy or self._loaded >= self._total:
            return
        # v1.24.1：页面可能已被换掉（定时器仍会触发），C++ 实体没了就安静退出，
        # 否则会抛「Internal C++ object (QGridLayout) already deleted」。
        if not _qt_alive(self, self._grid):
            return
        self._busy = True
        # v1.46.8（反馈）：每一批都点亮状态栏（原来只有首批 `_loaded <= 0` 会上报，
        # 「加载更多」/ 滚动续载全程是空槽 → 用户以为高亮没了）。
        set_busy(-1, "载入中" if self._loaded <= 0 else "缓存中")
        try:
            rows = self._fetch(self._loaded, self.batch) or []
        except Exception as e:
            self._error = f"{type(e).__name__}: {e}"
            applog.log(f"读取列表失败：{self._error}", "error")
            rows = []
        for item in rows:
            idx = self._loaded
            card = self._make(item)
            self._grid.addWidget(card, idx // self._cols, idx % self._cols)
            self._loaded += 1
        if not rows:
            self._total = self._loaded          # 到底了
        self._busy = False
        if self._loaded >= self._total:
            set_busy(None)
        if self._error:
            self.count_lbl.setText(f"读取出错：{self._error}")
            self.more_btn.setVisible(False)
            return
        self._update_head()
        if self._loaded < self._total and self._should_continue():
            # 关键：不在本轮事件里死循环建卡 —— 交给事件循环，界面全程保持可响应
            QTimer.singleShot(1, self._pump)

    def _should_continue(self):
        """够一屏了吗？够就停下，把控制权交回用户（滚动 / 点「加载更多」再继续）。

        这条规则同时兜住两件事：① 首屏一定会被填满，不会出现空白页面；
        ② 5 万条也不会一口气全建成控件（那正是「未响应」的来源）。
        """
        sb = self._scrollbar
        if sb is None:                       # 没挂滚动条（列表页等）→ 保守分页，不全量建卡
            return self._loaded < 600
        return sb.maximum() <= 0

    # ------ A-Z 字母索引跳转（v1.30.0 反馈 4） ------
    def card_at(self, index):
        """第 index 个条目对应的卡片控件（不在当前窗口 / 还没建到则返回 None）。"""
        if index is None:
            return None
        if self._virtual:
            # v1.46.1：卡片已改为绝对定位（`_cards` 字典），不再挂在 QGridLayout 里
            w = self._cards.get(int(index))
            return w if w is not None and _qt_alive(self, w) else None
        if not (0 <= index < self._loaded):
            return None
        if not _qt_alive(self, self._grid):
            return None
        it = self._grid.itemAtPosition(index // self._cols, index % self._cols)
        return it.widget() if it is not None else None

    def jump_to(self, index, callback=None):
        if self._virtual:
            # 虚拟模式无需补载：直接把滚动条设到目标行，重算窗口即可
            try:
                row = max(0, int(index)) // max(1, int(self._cols_now or self._cols))
                rh = self._row_h or 300
                if self._scrollbar is not None:
                    self._scrollbar.setValue(int(row * rh))
                self._window = (-1, -1)
                self._win_key = None
                self._render()
                if callback is not None:
                    callback(self.card_at(int(index)))
            except Exception:
                pass
            return
        """滚动定位到第 `index` 个条目。

        目标位置如果还没被渲染出来，这里会**分批补载**（每批交还一次事件循环，
        不让 GUI 线程被几万张卡的建设卡死），到位后用 `callback(card)` 回调，
        由页面去调 `scroll.ensureWidgetVisible(card)`。

        为什么不直接 while 补齐：演员库 5909 人时，一路补到 'Z' 要建几千张卡，
        同步跑会有好几秒的「未响应」，正是 v1.14.0 增量渲染要消灭的东西。
        """
        if not self._total or not _qt_alive(self, self._grid):
            return
        self._jump_target = max(0, min(int(index), self._total - 1))
        self._jump_cb = callback
        QTimer.singleShot(0, self._jump_step)

    def _jump_step(self):
        if not _qt_alive(self, self._grid):
            return
        tgt = getattr(self, "_jump_target", None)
        if tgt is None:
            return
        if self._busy:                    # 常规增量渲染正在跑，让一轮，别两边同时加布局
            QTimer.singleShot(8, self._jump_step)
            return
        if self._loaded > tgt:
            cb, card = self._jump_cb, self.card_at(tgt)
            self._jump_target = None
            self._jump_cb = None
            self._update_head()             # 把「正在跳转…」表头还原
            if cb is not None:
                cb(card)
            return
        self._busy = True
        # v1.30.0：批量取 600（普通增量渲染仍是 self.batch）。
        # 实测 5909 位演员跳到 'Z'：每批 240 → 32s、600 → 26s、2400 → 14s。
        # 开销大头是「每批结束后的整表布局激活」，批越少越省；但单批越大 GUI 阻塞
        # 越久（2400 会一次卡 3 秒），折中取 600（单批 ~0.8s，界面还在动）。
        want = min(max(self.batch, 600), max(0, self._total - self._loaded))
        try:
            rows = self._fetch(self._loaded, want) or []
        except Exception as e:
            applog.log(f"字母跳转读取列表失败：{e}", "error")
            rows = []
        try:
            for item in rows:
                idx = self._loaded
                self._grid.addWidget(self._make(item), idx // self._cols, idx % self._cols)
                self._loaded += 1
        except RuntimeError:
            pass                           # 页面已被换掉，C++ 对象没了 → 安静退出
        if not rows:
            self._total = self._loaded     # 到底了
        self._busy = False
        self._update_head()
        if rows:
            if self._jump_target is not None:
                self._show_jump_progress(tgt)
            QTimer.singleShot(0, self._jump_step)
        else:
            cb, card = self._jump_cb, self.card_at(min(tgt, max(0, self._loaded - 1)))
            self._jump_target = None
            self._jump_cb = None
            if cb is not None:
                cb(card)

    def _show_jump_progress(self, tgt):
        """跳转途中给个明确进度（v1.30.0）。

        v1.18.0 刻意把加载中的计数/读条藏了 —— 数万部的库里百分比长期停在 0%，
        看着像卡死。但字母跳转**知道终点**，写「正在跳转… 3200 / 4806」是真进度，
        比一片死寂强；跳转结束 `_update_head()` 会把表头还原成「共 N 位」。
        """
        if not getattr(self, "_toolbar_ready", False):
            return                          # 小列表网格（_grid）没工具行，别碰按钮可见性
        self.head.setVisible(True)
        self.bar.setVisible(False)
        self.more_btn.setVisible(False)
        self.count_lbl.setText("正在跳转… 已载入 %d / %d" % (self._loaded, tgt + 1))


class ScanWorker(QThread):
    """扫描媒体库（v2.0.5 重写进度口径：**按路径逐条「统计 → 扫描」**）。

    四条反馈都落在这个类上：
      ① （v1.46.13）**按媒体库「路径」列表自上而下逐条扫** —— `run()` 就是
         `for i, p in enumerate(roots, 1)`，一条扫完才轮到下一条，顺序与「编辑媒体库」里
         的 ↑↓ 完全一致，不快排、不并发。
      ② （v2.0.5）**统计也跟着路径走** —— 旧版一进 `run()` 就先把**全部路径**数一遍
         （4.8 万片要几十秒），于是分母恒是全局总数：扫到第 5 条路径时底部写着
         `13769/48313`，既看不出这条路径还剩多少，还得在第一条路径开始前先干等一遍。
         现在每条路径先数自己、再扫自己，扫完这条才数下一条。
      ③ 新片 / 变更要**边扫边出现** —— 每个条目落库后按 state 判脏，节流 1.2s 发一次
         `live`；**每条路径扫完再强制发一次**。旧版只认「新增」，于是「全部并覆盖」
         改了标题 / 海报 / 评分也不刷新首页，用户以为没生效。
      ④ 底部要显示扫描情况 + 进度 —— `tick(本条已处理, 本条总数, 文案)` 每 0.25s 一次；
         分子来自 scanner 的 `on_item`（每个处理过的文件都算），与分母同口径。
    """

    progress = Signal(str)
    done = Signal(dict)
    live = Signal()      # v1.22.0（反馈 4）：扫描进行中就地刷新首页 / 侧栏计数
    # v1.24.0（反馈 11）：结构化进度 (已完成条目数, 预估总条目数, 当前消息)
    # —— 侧边栏媒体库名旁的圆形进度环用它显示「正在刷新 + 百分比」；
    # v1.46.13 起底部状态栏的「扫描情况」文字 + 进度条也吃这个信号（total=0 表示不定长）。
    # v2.0.5：分子分母都改成**当前这条路径**的，换路径时从 0 重新起算。
    tick = Signal(int, int, str)

    def __init__(self, paths, library_name=None, mode="overwrite",
                 total_hint=None, precount=True, quiet=False):
        super().__init__()
        self.paths = list(paths) if isinstance(paths, (list, tuple)) else [paths]
        self.library_name = library_name
        self.mode = mode
        self._last_live = 0.0
        self._last_tick = 0.0
        self._done = 0            # 整个任务累计已处理条目数（新增 + 变更 + 未变）
        self._new = 0             # 累计新增
        self._changed = 0         # 累计内容有变（含「全部并覆盖」改写的）
        self._gone = 0            # 累计减少（索引里有、这一遍在磁盘上没见到）
        self._dirty = False       # 上次 live 之后有没有值得重画的变化
        self._path_done = 0       # 本条路径已处理
        self._path_total = 0      # 本条路径的分母（= 索引条数 + 本遍新发现的，只数这一条）
        self._indexed = []        # 本条路径索引里的 file_path（算「减少」的分母，v2.1.0）
        self._path_unreadable = False   # 本条路径整条读不了（盘没插 / 权限不足）
        self._touched = set()     # 本条路径这一遍实际见到的文件（算「减少」用）
        self._i_path = 0
        self._n_paths = 0
        self._root = ""
        self._finished = False    # 全部路径扫完：允许进度报真实的 100%（见 _tick）
        # quiet：后台定时扫描用 —— 它没有界面，别为它算百分比 / 发信号
        self._quiet = bool(quiet)
        # total_hint / precount：v2.0.5 起**不再参与进度计算**（统计已改为逐路径进行），
        # 形参只为兼容既有调用点保留，函数体里不再保存它们，免得又有人拿它当分母。
        _ = (total_hint, precount)

    def _prepare_path(self, root):
        """准备一条路径的分母与「减少」基准 —— **零磁盘遍历**。

        v2.1.0（路线 A）：这里原来是 `_count_path()`，它为了拿到进度条分母
        `os.walk` 把整棵树走了一遍。而 `scan_library()` 马上还要再走一遍 ——
        4 小时里有近 1/3 的时间花在「只为了数个数」上。
        现在分母直接用**索引里这一条路径的条数**（一条 SQL，751 条实测 6ms），
        语义还更贴：进度条数的是「处理完的条目」，索引行就是条目。
        ⚠ 它是**估计值**：这一遍可能扫出新片（`done` 会超过它），首次建库时它甚至是 0。
          这两个情况由 `_tick()`（分母兜到 `done+1`）与 `_finish_progress()`（收尾对齐
          并放开 100%）处理，不在这里补正。

        返回 `(readable, indexed)`；`readable=False`（盘没插 / 网络盘掉线）时
        调用方不统计「减少」，否则会把整库误报成减少。
        """
        readable = os.path.isdir(root)          # 单次 stat(目录)，≈5ms
        try:
            indexed = db.media_paths_under(root)
        except Exception:
            indexed = []
        return readable, indexed

    def _count_gone(self, root):
        """本条路径「索引里有、这一遍却在磁盘上没见到」的条数 → 就是「减少」。

        只对**没被这一遍碰到**的那几个候选做一次 `exists()`，不整库遍历，代价极小。
        路径整条读不了时**不统计**（返回 0）—— 否则盘没插 / 网络盘掉线会把整库
        误报成「减少」，那才是最吓人的假数。

        v2.1.0：用 `_prepare_path()` 已经取到的索引列表，不再重查一遍 SQL。
        """
        if self._path_unreadable:
            return 0
        n = 0
        for fp in self._indexed:
            if not fp or fp in self._touched:
                continue
            try:
                if not os.path.exists(fp):
                    n += 1
            except OSError:
                continue
        return n

    def _finish_progress(self):
        """收尾那一次 tick：分母对齐实际处理数，并且**允许报真实的 100%**。

        v2.1.0：分母是「索引条数」这个估计值，这一遍可能扫出新片（甚至首次建库时是 0）。
        扫的过程中 `_tick` 会把分母兜到 `done+1`（所以最多 99%，不会出现「103%」，
        也不会在新增较多时一直顶在 100%）；到这里才把分母对齐成真实处理数、放开 100%。
        """
        self._finished = True
        self._path_total = max(self._path_total, self._path_done)
        self._tick(force=True)

    def run(self):
        try:
            counts = {"movie": 0, "tvshow": 0, "episode": 0}
            # 只扫真实存在的目录，且**保持配置里的先后顺序**（顺序即扫描优先级）
            roots = [p for p in self.paths if p and os.path.isdir(p)]
            self._n_paths = len(roots)
            for i, p in enumerate(roots, 1):
                self._i_path = i
                self._root = p
                self._touched = set()
                self._path_done = 0
                # ① 先把分母拿到（读目录 1 次 + 查索引 1 次，都是毫秒级）
                readable, self._indexed = self._prepare_path(p)
                self._path_unreadable = not readable
                self._path_total = len(self._indexed)
                self._tick(force=True)
                # ② 再扫这一条，扫完才轮到下一条（v2.1.0：只走这一遍了）
                c = scanner_mod.scan_library(
                    p, lambda m: self._on_progress(m),
                    library_name=self.library_name, mode=self.mode,
                    on_item=self._on_item, path_index=i, path_total=len(roots))
                for k in counts:
                    counts[k] += c.get(k, 0)
                # ③ 这一条扫完：算出「减少」并**立刻刷一次界面**，不等下一条
                self._gone += self._count_gone(p)
                self._tick(force=True)
                self.live.emit()
            counts["new"] = self._new
            counts["changed"] = self._changed
            counts["removed"] = self._gone
            self._finish_progress()   # 收尾这次 tick 才报 100%（并让分母对齐实际处理数）
            self.live.emit()          # 扫完再刷一次，确保界面反映最终结果
            self.live.emit()          # 扫完再刷一次，确保界面反映最终结果
            self.done.emit(counts)
        except Exception as e:
            self.done.emit({"error": str(e)})

    # ---------- 进度上报 ----------
    def _msg(self):
        """底部状态栏那一行文案（尽量短，状态栏右侧空间有限）。"""
        parts = []
        if self.library_name:
            parts.append(f"扫描 {self.library_name}")
        if self._i_path and self._n_paths:
            parts.append(f"路径 {self._i_path}/{self._n_paths}")
        if self._root:
            base = os.path.basename(str(self._root).rstrip("\\/")) or str(self._root)
            parts.append(base)
        if self._path_total:
            parts.append(f"{min(self._path_done, self._path_total)}/{self._path_total}")
        elif self._path_done:
            parts.append(f"已处理 {self._path_done}")
        if self._new:
            parts.append(f"新增 {self._new}")
        if self._changed:
            parts.append(f"变更 {self._changed}")
        if self._gone:
            parts.append(f"减少 {self._gone}")
        return " · ".join(parts)

    def _tick(self, now=None, force=False):
        if self._quiet:
            return
        now = now if now is not None else time.monotonic()
        if not force and now - self._last_tick < 0.25:
            return
        self._last_tick = now
        # v2.1.0：分母现在是「索引里的条数」这个**估计值**，而这一遍可能扫出新片
        # （`_path_done` 超过分母）。做法是上报时把分母兜到 `done+1`：
        # 扫完最后一条之前百分比最多 99%，真正 100% 只在收尾那次 tick 出现 ——
        # 否则新库（分母 0）或一次新增几百片时，进度环会一直顶在 100% 看着像卡死。
        _tot = self._path_total
        if _tot > 0 and not self._finished:
            _tot = max(_tot, self._path_done + 1)
        self.tick.emit(self._path_done, _tot, self._msg())

    def _on_item(self, info):
        """scanner 每处理完一个条目回调一次（在扫描线程里）。"""
        self._done += 1
        self._path_done += 1
        st = info.get("state") or ("new" if info.get("new") else "same")
        if st == "new":
            self._new += 1
        elif st == "changed":
            self._changed += 1
        if st != "same":
            self._dirty = True
        # 记下这一遍在磁盘上真见到的路径 —— 「减少」= 索引里有、这里没见到
        p = info.get("path")
        if p:
            self._touched.add(p)
        now = time.monotonic()
        # 真变了才值得刷界面（一次整页重载不便宜），且节流 1.2s
        if self._dirty and now - self._last_live >= 1.2:
            self._last_live = now
            self._dirty = False
            self.live.emit()
        self._tick(now)

    def _on_progress(self, m):
        # 逐条文字只往日志 / 对话框转发；底部状态栏由 tick 承载（否则几千条消息刷屏）
        self.progress.emit(m)


class CountWorker(QThread):
    """统计媒体库路径下的视频文件数量（供「先确认数量再扫描」用，见 v1.13.0 反馈）。"""
    progress = Signal(str)
    done = Signal(int, int)          # (视频文件数, 命中视频的文件夹数)

    def __init__(self, paths):
        super().__init__()
        self.paths = list(paths or [])

    def run(self):
        vids, folders = 0, 0
        try:
            for root in self.paths:
                if not root or not os.path.isdir(root):
                    continue
                for _dirpath, _dirnames, filenames in os.walk(root):
                    hit = False
                    for f in filenames:
                        if f.lower().endswith(scanner_mod.VIDEO_EXTS):
                            vids += 1
                            hit = True
                    if hit:
                        folders += 1
                    if vids and vids % 200 == 0:
                        self.progress.emit(f"已统计 {vids} 个视频文件…")
        except Exception as e:
            self.progress.emit(f"统计出错：{e}")
        self.done.emit(vids, folders)


class PurgeWorker(QThread):
    """「扫描并删除失效的」：后台检查文件是否还在，删除失效索引（不动磁盘）。"""
    progress = Signal(str)
    done = Signal(dict)

    def __init__(self, library_name, paths):
        super().__init__()
        self.library_name = library_name
        self.paths = paths

    def run(self):
        try:
            res = scanner_mod.prune_missing(
                library_name=self.library_name, roots=self.paths,
                progress=lambda m: self.progress.emit(m))
            self.done.emit(res)
        except Exception as e:
            self.done.emit({"error": str(e)})


class SmartWorker(QThread):
    """智能推荐的后台计算（v1.24.0 反馈 8）。

    普通算法实测 1.5 秒、AI 算法 4.5 秒（4.8 万条索引）—— 放在主线程会**明显卡界面**，
    所以一律丢到线程里跑，完成后再原地换页。
    """

    done = Signal(object)
    progress = Signal(int, int, str)

    def __init__(self, page=1, limit=None, algo=None, library=None, parent=None,
                 guides=None):
        super().__init__(parent)
        self.page = int(page)
        self.limit = limit
        self.algo = algo
        self.library = library
        # v1.34.0（需求 2）：本次临时的引导向量（推荐墙顶部输入框），不落库
        self.guides = list(guides or [])

    def run(self):
        try:
            res = rec_mod.recommend(page=self.page, limit=self.limit, algo=self.algo,
                                    library=self.library,
                                    guides=self.guides,
                                    progress=lambda i, n, m: self.progress.emit(i, n, m))
        except Exception as e:                       # 推荐失败绝不能把界面搞崩
            applog.log(f"智能推荐失败：{type(e).__name__}: {e}", "error")
            res = {"picks": [], "meta": {}, "empty": f"推荐失败：{type(e).__name__}: {e}"}
        self.done.emit(res)


def scan_result_text(c):
    """扫描完成后的结果文案（三处完成对话框共用，v2.0.5）。

    分成两行：第一行是「新增多少（按影片类型拆开）」，第二行是「变更 / 减少」。
    `counts["movie"]` 记的本来就是**本次新增**的电影数（不是库总量），
    所以「新增 N」与括号里的三项是同一件事的两种口径，不会打架。
    """
    c = c or {}
    n_new = c.get("new")
    if n_new is None:                     # 老调用点没带 new → 用三项之和兜底
        n_new = (c.get("movie") or 0) + (c.get("tvshow") or 0) + (c.get("episode") or 0)
    return ("新增 %d（电影 %d / 剧集 %d / 分集 %d）\n变更 %d · 减少 %d"
            % (n_new, c.get("movie") or 0, c.get("tvshow") or 0, c.get("episode") or 0,
               c.get("changed") or 0, c.get("removed") or 0))


class FolderScanDialog(QDialog):
    """文件夹（媒体库）扫描：先统计数量 → 用户确认 → 扫描并显示进度。

    v1.13.0 反馈：「文件夹中可以针对媒体库右键扫描，可以先确认数量再进行扫描，
    然后显示文件夹的扫描进度。」
    """

    def __init__(self, parent, lib, mode, on_tick=None):
        super().__init__(parent)
        self.lib = lib
        self.mode = mode
        self._scanning = False
        self.result = {}
        # v1.24.0（反馈 11）：把 (已完成, 总数, 消息) 回传给主窗口 → 侧栏媒体库旁的进度环
        self._on_tick = on_tick
        self._vids = 0
        self.setWindowTitle("扫描媒体库")
        self.resize(580, 340)

        v = QVBoxLayout(self)
        v.setContentsMargins(18, 16, 18, 14)
        v.setSpacing(10)

        title = QLabel(f"扫描媒体库「{lib['name']}」")
        title.setStyleSheet("font-size:16px;font-weight:700;color:#d4d4d8;")
        v.addWidget(title)

        info = QLabel("模式：" + SCAN_MODE_CN.get(mode, mode) + "\n媒体文件夹：\n"
                      + "\n".join(lib.get("paths", [])[:6]))
        info.setWordWrap(True)
        info.setStyleSheet("color:#a1a1aa;font-size:11px;")
        v.addWidget(info)

        self.count_lbl = QLabel("正在统计要扫描的文件数量…")
        v.addWidget(self.count_lbl)

        self.bar = QProgressBar()
        self.bar.setRange(0, 0)              # 统计阶段：忙碌指示
        v.addWidget(self.bar)

        self.status = QLabel("")
        self.status.setStyleSheet("color:#a1a1aa;font-size:11px;")
        self.status.setWordWrap(True)
        v.addWidget(self.status)
        v.addStretch(1)

        btns = QHBoxLayout()
        self.cancel = QPushButton("取消")
        self.cancel.setObjectName("Ghost")
        self.cancel.clicked.connect(self._on_cancel)
        self.start = QPushButton("开始扫描")
        self.start.setObjectName("Primary")
        self.start.setEnabled(False)
        self.start.clicked.connect(self._start_scan)
        btns.addStretch(1)
        btns.addWidget(self.cancel)
        btns.addWidget(self.start)
        v.addLayout(btns)

        self._counter = CountWorker(lib.get("paths", []))
        self._counter.progress.connect(self.status.setText)
        self._counter.done.connect(self._on_counted)
        self._counter.start()

    def _on_counted(self, vids, folders):
        self._vids = int(vids or 0)
        self.count_lbl.setText(
            f"共发现 {vids} 个视频文件 / {folders} 个文件夹。确认无误后点「开始扫描」。")
        self.bar.setRange(0, 100)
        self.bar.setValue(0)
        self.status.setText("")
        self.start.setEnabled(True)

    def _start_scan(self):
        if self._scanning:
            return
        self._scanning = True
        self.start.setEnabled(False)
        self.start.setText("扫描中…")
        self.cancel.setText("停止")
        self.bar.setRange(0, 0)
        applog.log(f"扫描：{self.lib['name']} mode={self.mode} paths={self.lib.get('paths')}")
        # v2.0.5：进度分母改成「当前这条路径」的片数（ScanWorker 自己逐条数），
        # 上面 CountWorker 数出来的 `self._vids` 只是**给用户确认用**的，不再当分母 ——
        # 否则又回到「路径 5/14 · 13769/48313」，看不出本条路径还剩多少。
        self._worker = ScanWorker(self.lib.get("paths", []),
                                  library_name=self.lib["name"], mode=self.mode)
        self._worker.progress.connect(self.status.setText)
        if self._on_tick:
            self._worker.tick.connect(self._on_tick)
        self._worker.done.connect(self._on_done)
        # v1.38.0 修复反馈：文件夹扫描对话框扫描中实时刷新首页数量
        self._worker.live.connect(self._on_scan_live)
        self._worker.start()

    def _on_done(self, counts):
        self._scanning = False
        self.bar.setRange(0, 1)
        self.bar.setValue(1)
        self.result = counts or {}
        if self.result.get("error"):
            applog.log(f"扫描出错：{self.lib['name']} {self.result['error']}", "error")
            QMessageBox.warning(self, "扫描出错", self.result["error"])
            self.reject()
            return
        applog.log(f"扫描完成：{self.lib['name']} {self.result}")
        self.accept()

    def _on_cancel(self):
        for attr in ("_counter", "_worker"):
            w = getattr(self, attr, None)
            if w is not None and getattr(w, "isRunning", lambda: False)():
                try:
                    w.terminate()
                    w.wait(2000)
                except Exception:
                    pass
        self.reject()

    def closeEvent(self, e):
        for attr in ("_counter", "_worker"):
            w = getattr(self, attr, None)
            if w is not None and getattr(w, "isRunning", lambda: False)():
                try:
                    w.terminate()
                    w.wait(2000)
                except Exception:
                    pass
        super().closeEvent(e)


class PosterCard(QFrame):
    """影片卡片：图片与标题严格分区不重叠；小字固定两行显示「演员 / 导演」；
    单击选中(粉色流光外轮廓)、双击进入详情。底色与边框均自绘。"""

    @staticmethod
    def _calc_parts(media):
        """副信息那一条要显示什么（评分 / 年份 / 画质）。构造与 `bind()` 共用。"""
        cc = cfg.get_settings().content_cards
        parts = []
        if cc.get("show_rating", True) and media.get("rating") is not None:
            parts.append("★ %.1f" % media["rating"])
        if cc.get("show_year", True):
            parts.append(str(media.get("year") or "?"))
        if cc.get("show_quality", True) and media.get("quality"):
            parts.append(media["quality"])
        return parts

    @staticmethod
    def _calc_crew(cc, actor_crew, director_crew, actor_text, director_text):
        """小字（演员 / 导演）要几行。构造与 `bind()` 共用。"""
        return _build_crew_lines(
            cc.get("show_actors", True), cc.get("show_directors", True),
            actor_crew, director_crew, actor_text, director_text)

    def __init__(self, media, on_open, actor_text="", director_text="",
                 on_select=None, parts_count=0, on_play=None, on_fav=None,
                 reason="", actor_crew=None, director_crew=None):
        super().__init__()
        self.media = media
        # v1.24.0（反馈 8）：智能推荐页把「为什么推它」挂到卡片 tooltip 上
        self._reason = reason or media.get("reason") or ""
        if self._reason:
            self.setToolTip(self._reason)
        self._on_open = on_open
        self._on_select = on_select
        self._on_play = on_play
        self._on_fav = on_fav
        self._selected = False
        self._phase = 0.0
        self._timer = None
        self._parts_count = parts_count
        self.setObjectName("PosterCard")
        self.setCursor(Qt.PointingHandCursor)
        # 「内容卡片」设置：评分 / 年份 / 画质 / 演员 / 导演 都可单独开关（v1.11.1）。
        # 先算出到底要渲染哪几块，再定卡高 —— 否则关掉一块就会露出空白或被裁。
        cc = cfg.get_settings().content_cards
        parts = self._calc_parts(media)
        crew_lines = self._calc_crew(cc, actor_crew, director_crew,
                                     actor_text, director_text)
        # v2.1.6（需求 3：卡片控件池）：这四块**一律建出来**，靠 setVisible 控制。
        # 原来 sub/crew/badge/按钮都是「有数据才建」，复用一张卡时就没法凭空变出来。
        # 同网格内 `content_cards` 不变 → 卡高一致 → 池里换内容不用改尺寸。
        self._card_h = poster_card_height(len(crew_lines), bool(parts))
        self.setFixedSize(POSTER_CARD_W, self._card_h)
        self.setAttribute(Qt.WA_StyledBackground, False)   # 自绘底色，避免被样式背景覆盖
        v = QVBoxLayout(self)
        v.setContentsMargins(_CARD_PAD, _CARD_PAD, _CARD_PAD, _CARD_PAD)
        v.setSpacing(_CARD_SPACING)
        img = QLabel()
        self._img = img
        # v2.1.3：**未命中缓存时不再同步读盘**。网络盘冷读一张海报 37ms
        # （p90 64ms），一屏 45 张就是 1.7~3.7 秒的主线程阻塞 —— 首屏「慢半拍」
        # 和快滚「卡住后猛跳」都是它。这里先贴占位图（缓存过的，0.0ms），
        # 真图交给后台线程池，到了再 setPixmap（尺寸不变，不会引起重排）。
        _poster = media.get("poster") or media.get("thumb")
        # v2.1.6：这一格「现在是谁」的令牌 —— 池化复用后用它挡掉迟到的旧封面
        _ctok = (media.get("id"), _poster)
        img.setProperty("coverToken", _ctok)
        _hit = _cover_cached(_poster, POSTER_W, POSTER_H)
        if _hit is not None:
            img.setPixmap(_hit)
        else:
            img.setPixmap(placeholder_pixmap(POSTER_W, POSTER_H,
                                             text=(media.get("title") or "影")[:1]))
            if _poster:
                _cover_async_into(img, _poster, POSTER_W, POSTER_H, token=_ctok)
        img.setFixedSize(POSTER_W, POSTER_H)
        img.setStyleSheet("border-radius:6px;")
        v.addWidget(img, alignment=Qt.AlignCenter)
        title = QLabel()
        title.setObjectName("CardTitle")
        # 字号在代码里定死（#CardTitle 的 QSS 只留颜色），这样 fontMetrics 才是准的，
        # _fit_lines 才能正确地把标题压进 2 行、不露出半截第三行。
        _tf = title.font()
        _tf.setPixelSize(13)
        _tf.setWeight(QFont.DemiBold)
        title.setFont(_tf)
        _full_title = media.get("title", "") or ""
        title.setText(_fit_lines(_full_title, POSTER_W, 2, title.fontMetrics()))
        title.setToolTip(_full_title)
        # v2.0.5（反馈 3）：标题由**居中**改为**靠左**，与下面「演员：/导演：」两行左对齐，
        # 长番号折行后左边缘齐整、也好扫读（居中时每一行的左边缘都是斜的）。
        title.setAlignment(Qt.AlignLeft | Qt.AlignTop)
        title.setWordWrap(True)
        title.setFixedHeight(_TITLE_H)
        v.addWidget(title)
        # v2.0.5（反馈 2）：收藏的影片标题变金黄色，且点星标**就地**改色（不重建卡片）
        self._title = title
        self._title_tinted = False     # v2.1.2：标题当前有没有打「收藏金」（避免每次建卡都 setStyleSheet）
        self._apply_title_color()
        # 副信息：评分 / 年份 / 画质（三项都受内容卡片设置控制；全关则整块隐藏，卡高相应缩短）
        # v2.1.6：一律建出来 —— 池化复用时要能「凭空长出」这块，隐藏时不占高度。
        # ⚠ **必须带 parent**（v2.1.8 修）：下一行就在 `addWidget` **之前** `setVisible`，
        #   无父控件时那一刻它会变成顶层窗口（每建一张卡闪一个小窗，用户看到的
        #   「不停有弹窗 / 一堆窗口」就是它）。构造即给父，顺序就无关了。
        sub = QLabel("  ·  ".join(parts), self)
        sub.setObjectName("CardSub")
        sub.setAlignment(Qt.AlignCenter)
        sub.setFixedHeight(_SUB_H if parts else 0)
        sub.setVisible(bool(parts))
        v.addWidget(sub)
        self._sub = sub
        # 小字：演员 + 导演（按开关逐行生成；缺数据用「—」占位，行数变化时卡高同步变化）
        # ⚠ **必须带 parent**（v2.1.8 修，同 sub）：这一行是「一堆窗口」的主犯 ——
        #   实测每建一张卡都会 `setVisible(bool(crew_lines))`，无父控件 → 4x~130x32
        #   的顶层小窗，视频里那个带系统标题栏、客户区浅灰的小窗就是它。
        crew = QLabel("<br>".join(crew_lines), self)
        crew.setObjectName("CardCrew")
        crew.setTextFormat(Qt.RichText)
        crew.setStyleSheet("font-size:10px;color:#a1a1aa;line-height:1.4;")
        crew.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        crew.setWordWrap(False)
        crew.setFixedHeight(_LINE_H * len(crew_lines) if crew_lines else 0)
        crew.setVisible(bool(crew_lines))
        v.addWidget(crew)
        self._crew = crew
        self._facts = crew if crew_lines else _TextSummary()
        for _c in (img, title, sub, crew):
            if _c is not None:
                _c.setAttribute(Qt.WA_TransparentForMouseEvents, True)

        # v1.15.0：有分片（选集）的影片在卡片右上角加「选集 N」角标
        # v2.1.6：一律建出来，池化复用时按需显示/隐藏
        # ⚠ **必须带 parent**（v2.1.7 修）：v2.1.6 改成「一律建出来」时漏了 parent，
        #   而这行有 `setVisible(True)` —— 对**无父控件**的 QWidget 调 setVisible(True)
        #   等于 `show()`，它会变成一个**真正的顶层窗口**（Windows 还会给它配一个
        #   `_q_titlebar`）。实测每切一次页泄漏 ~45 个 54×16 的可见小窗，任务栏里堆一长串
        #   「只有图标、没有标题」的条目，桌面上就是「不停冒出来的小弹窗」。
        #   真机判据：`QApplication.topLevelWidgets()` 里出现 `QLabel/PartsBadge/parent=None`。
        # v2.1.8（反馈 1）：样式重做。原来是一块**浅蓝实底 #66a9ff + 深色字**
        #   （54×16 固定尺寸），压在海报上既跳脱又像「调试标签」，且「选集 12」会被裁。
        #   改成**半透明黑玻璃胶囊 + 1px 亮描边 + 白色小粗字**：
        #     · 底色 rgba(10,10,12,.72)：海报再亮也能压住，白字对比 ≥ 7:1；
        #     · 描边 rgba(255,255,255,.28)：与全站「玻璃面板」同一语言；
        #     · 高度 18、左右 padding 7、圆角 9（= 胶囊）；宽度按文字自适应，
        #       只在过短时兜一个 46 的下限 —— 不再写死 54，多位数也不裁。
        badge = QLabel(f"选集 {self._parts_count}", self)
        badge.setObjectName("PartsBadge")
        badge.setStyleSheet(
            "background: rgba(10, 10, 12, 0.72);"
            "color: #ffffff; font-size: 10px; font-weight: bold;"
            "border: 1px solid rgba(255, 255, 255, 0.28);"
            "border-radius: 9px; padding: 0px 7px;")
        badge.setFixedHeight(18)
        badge.adjustSize()
        badge.setMinimumWidth(46)
        badge.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        badge.setVisible(bool(self._parts_count))
        self._parts_badge = badge
        self._place_parts_badge()

        # v1.17.0（反馈 3）：右下角圆形播放按钮 —— 不必进详情页即可直接播放。
        # 它是**真控件**（上面那些子标签都设了 WA_TransparentForMouseEvents，它没有），
        # 所以点它只会触发播放，不会穿透到卡片变成「选中 / 双击打开详情」。
        # 只有 file_path 确实是视频文件的条目才建按钮（见 playable_media）。
        # v1.21.0（反馈 2）：三角形改几何绘制居中，不再用字符「▶」。
        # v2.1.6：只要回调在就建按钮，是否显示交给 playable_media —— 池化复用同一张卡时
        # 能从「无按钮」变成「有按钮」。
        # ⚠ `lambda: self._on_play(self.media)` 里的 `self.media` 是**取用时**才求值，
        #   存的是 self 而不是那一刻的 media，所以 bind() 换完 media 回调自动跟着走。
        self.play_btn = None
        if on_play is not None:
            b = _PlayGlyphButton(self)
            b.setToolTip("直接播放（不进详情页）")
            b.clicked.connect(lambda: self._on_play(self.media))
            b.move(_CARD_PAD + POSTER_W - _CARD_BTN - _BTN_INSET,
                   _CARD_PAD + POSTER_H - _CARD_BTN - _BTN_INSET)
            b.setVisible(playable_media(media))
            b.raise_()
            self.play_btn = b

        # v1.21.0（反馈 3）：左下角收藏星标，与右下角播放按钮左右对称。
        # 已收藏 = 金色实心五角星；未收藏 = 白描边 + 内部透明。同样是**真控件**。
        self.fav_btn = None
        if on_fav is not None:
            fb = _FavStarButton(self)
            fav_on = bool(media.get("favorite"))
            fb.set_on(fav_on)
            fb.setToolTip("取消收藏" if fav_on else "加入收藏")
            fb.clicked.connect(self._fav_clicked)
            fb.move(_CARD_PAD + _BTN_INSET, _CARD_PAD + POSTER_H - _CARD_BTN - _BTN_INSET)
            fb.raise_()
            self.fav_btn = fb

        # v2.1.7 兜底：卡片里那些「先建出来、是否显示交给 setVisible」的控件**必须有父**。
        # 只要有一个漏了 parent，`setVisible(True)` 就会让它变成顶层窗口 —— 也就是用户
        # 看到的「不停冒出来的小弹窗」+「任务栏堆一长串只有图标的条目」。
        # 与其靠人记着每个 `QLabel(...)` 都写 self，不如在这里一次治好（幂等、无副作用）。
        for _w in (getattr(self, "_sub", None), getattr(self, "_crew", None),
                   getattr(self, "_parts_badge", None), self.play_btn, self.fav_btn):
            if _w is not None and _w.parent() is not self:
                _w.setParent(self)

    def _place_parts_badge(self):
        """把「选集 N」角标贴到海报右上角（v2.1.8）。

        宽度随文字走（`adjustSize()` 后取 sizeHint），所以必须在**每次 setText 之后**
        再摆一次 —— 否则「选集 1」→「选集 12」时胶囊会按旧宽度裁字。
        锚点用海报右边缘（`_CARD_PAD + POSTER_W`），不是卡片右边缘，
        这样角标永远压在海报上，不会跑到卡片留白里。
        """
        b = getattr(self, "_parts_badge", None)
        if b is None:
            return
        w = max(46, b.sizeHint().width())
        b.resize(w, 18)
        b.move(_CARD_PAD + POSTER_W - w - 6, _CARD_PAD + 2)

    def bind(self, pair):
        """把另一部片子的内容换到这张**已经建好**的卡上（v2.1.6 需求 3：卡片控件池）。

        为什么值得做：压测实测建一张卡 0.78ms，大头是 `QWidget()` 构造 + QSS polish
        （一屏 45 张 ≈ 160ms）；而内容其实只有**几处文字 + 一张封面**要换，
        复用后一轮约 0.05ms/张。

        返回 False = 「这张卡承接不了这一条」，调用方据此新建卡。目前唯一情形是
        **卡高不同**（内容卡片开关让某条少一行小字）：`LazyGrid` 的行高由首张卡
        一次量定，同一网格里混进不同高度的卡会直接压行 / 重叠，宁可新建。

        ⚠ 异步封面必须按令牌判重（见 `_cover_async_into` 的 `token`），
          否则上一部片子迟到的解码结果会盖掉这一部。

        ⚠ 不碰 `_timer` / `_selected`：选中态由网格统一管理（`_cards` 换人时
          网格会先 `set_selected(False)`），这里越权清会打断正在跑的流光动画。
        """
        try:
            m, c, parts_n = pair
        except Exception:
            return False
        cc = cfg.get_settings().content_cards
        parts = self._calc_parts(m)
        crew_lines = self._calc_crew(cc, c.get("actors", []), c.get("directors", []),
                                     "", "")
        if poster_card_height(len(crew_lines), bool(parts)) != self._card_h:
            return False
        try:
            self.media = m
            self._parts_count = parts_n
            self._reason = m.get("reason") or ""
            self.setToolTip(self._reason)

            # 标题（含「收藏 = 金黄」就地重算）
            full = m.get("title", "") or ""
            self._title.setText(_fit_lines(full, POSTER_W, 2, self._title.fontMetrics()))
            self._title.setToolTip(full)
            self._title_tinted = not bool(m.get("favorite"))   # 强制下一次真正落色
            self._apply_title_color()

            # 副信息 / 小字 / 角标
            self._sub.setText("  ·  ".join(parts))
            self._sub.setFixedHeight(_SUB_H if parts else 0)
            self._sub.setVisible(bool(parts))
            self._crew.setText("<br>".join(crew_lines))
            self._crew.setFixedHeight(_LINE_H * len(crew_lines) if crew_lines else 0)
            self._crew.setVisible(bool(crew_lines))
            self._parts_badge.setText(f"选集 {self._parts_count}")
            self._parts_badge.setVisible(bool(self._parts_count))
            self._place_parts_badge()

            # 播放按钮 / 收藏星标
            if self.play_btn is not None:
                self.play_btn.setVisible(playable_media(m))
            if self.fav_btn is not None:
                on = bool(m.get("favorite"))
                self.fav_btn.set_on(on)
                self.fav_btn.setToolTip("取消收藏" if on else "加入收藏")

            # 封面（令牌先行，挡住上一部片子迟到的异步结果）
            poster = m.get("poster") or m.get("thumb")
            ctok = (m.get("id"), poster)
            self._img.setProperty("coverToken", ctok)
            hit = _cover_cached(poster, POSTER_W, POSTER_H)
            if hit is not None:
                self._img.setPixmap(hit)
            else:
                self._img.setPixmap(placeholder_pixmap(
                    POSTER_W, POSTER_H, text=(m.get("title") or "影")[:1]))
                if poster:
                    _cover_async_into(self._img, poster, POSTER_W, POSTER_H, token=ctok)
            return True
        except RuntimeError:
            return False            # 卡片已被 deleteLater
        except Exception as e:
            try:
                applog.log("卡片复用失败：%s: %s" % (type(e).__name__, e), "warning")
            except Exception:
                pass
            return False

    def _apply_title_color(self):
        """收藏的影片标题用金黄色（v2.0.5 反馈 2）。

        未收藏时把内联样式**清空**（回到 `QLabel#CardTitle` 的 #fafafa），
        这样主题相关的那部分仍由 QSS 说了算，代码里只补「收藏」这一种例外。

        v2.1.2（反馈 30-2）：加「状态没变就不动」的短路。每次 `setStyleSheet`
        （哪怕是空串）都会让 Qt 重新解析一遍该控件的样式规则，而建卡时它对每张卡
        都要跑一次 —— 滚动时一屏几十张卡，纯属白烧。未收藏是绝大多数，直接跳过。
        """
        t = getattr(self, "_title", None)
        if t is None:
            return
        want = bool(self.media.get("favorite"))
        if getattr(self, "_title_tinted", False) == want:
            return
        self._title_tinted = want
        try:
            if want:
                t.setStyleSheet("color:%s;" % uhero.FAV_TITLE)
            else:
                t.setStyleSheet("")
        except RuntimeError:          # 卡片已 deleteLater
            pass

    def _fav_clicked(self):
        """点左下角星标：交给回调切库（回调会改写 media['favorite']），再据实刷新星标。"""
        if self._on_fav is None:
            return
        self._on_fav(self.media)
        if self.fav_btn is not None:
            on = bool(self.media.get("favorite"))
            self.fav_btn.set_on(on)
            self.fav_btn.setToolTip("取消收藏" if on else "加入收藏")
        self._apply_title_color()     # v2.0.5：星标点亮的同时标题跟着变金（就地生效）

    # ---------- 选中 / 流光动画 ----------
    def set_selected(self, on):
        if self._selected == on:
            return
        self._selected = on
        # v1.25.0 加固：定时器「只建一次、之后复用」。
        # 原来每次选中都新建一个 QTimer 并覆盖旧引用 —— 旧的那个虽然还挂在卡片下（父对象
        # 是卡片）不泄漏，但只要它被析构，`self._timer` 就成了「已析构的 C++ 对象」，
        # 下一次进来在 `self._timer.stop()` 处抛：
        #   RuntimeError: libshiboken: Internal C++ object (PySide6.QtCore.QTimer) already deleted.
        # 真机 app.log 抓到过（2026-09-21 09:25:33，扫描后 mousePressEvent → _select_card
        # → set_selected）。所以这里 stop 要兜底，真析构了就丢引用、下面按需重建。
        t = self._timer
        if t is not None:
            try:
                t.stop()
            except RuntimeError:
                t = None
                self._timer = None
        if on:
            if self._timer is None:
                self._timer = QTimer(self)
                self._timer.timeout.connect(self._tick)
            self._timer.start(40)
        self.update()

    def _tick(self):
        self._phase += 0.22
        self.update()

    # ---------- 交互：单击选中 / 双击进入 ----------
    def mousePressEvent(self, e):
        # v1.36.0：与 mouseDoubleClickEvent 同一条铁律 —— 基类处理提前、回调放最后，
        # 回调之后不再触碰 self（选中回调目前不会销毁本卡，同构写是为了不给日后留雷）。
        if not _qt_alive(self):
            return
        on_select = self._on_select
        try:
            super().mousePressEvent(e)
        except RuntimeError:
            pass
        if e.button() == Qt.LeftButton and on_select:
            on_select(self)

    def mouseDoubleClickEvent(self, e):
        # v1.24.1：页面被 _replace_current() 换掉后（LazyGrid 刷新 / 换库 / 换筛选），
        # 队列里可能还压着投给本卡的鼠标事件 —— 此时 C++ 对象已析构，
        # 任何 self 的调用（含 super()）都会抛
        # RuntimeError: Internal C++ object (PosterCard) already deleted。
        #
        # v1.36.0：**只在入口判存活是不够的**。真机 app.log 抓到 6 次
        # `main_window.py, line 1756, in mouseDoubleClickEvent` —— 因为
        # `_on_open` → `_open_media()` → `set_backdrop()` + `go(HeroView)` 会**替换当前页面**，
        # 本卡在这一步就没了；紧接着那句 `super()` 才是真正的炸弹（入口判活时它还活着）。
        # 现在改成：**基类处理提前到回调之前**（这中间只有两次局部变量取值，不可能跑嵌套
        # 事件循环），回调放到最后，且**回调之后绝不再触碰 self**。
        if not _qt_alive(self):
            return
        media, on_open = self.media, self._on_open
        try:
            super().mouseDoubleClickEvent(e)
        except RuntimeError:
            pass
        if on_open:
            on_open(media)      # 之后不再访问 self —— 回调可能换页并把本卡销毁

    # ---------- 自绘 ----------
    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        # 内缩 3px：给选中流光留出绘制空间（原先发光画在控件外，被边界裁掉）
        r = self.rect().adjusted(3, 3, -3, -3)
        radius = 12
        p.setBrush(QColor(255, 255, 255, 14))
        p.setPen(Qt.NoPen)
        p.drawRoundedRect(r, radius, radius)
        p.setBrush(Qt.NoBrush)
        if self._selected:
            # v1.25.0（反馈 5）：色相跟「外观 → 高亮色」走，描边加粗、呼吸幅度加大。
            # 这里画的是**内**圈光晕（超出控件边界的会被裁掉）；真正往卡片外扩散的
            # 那层由 _select_card() → _apply_card_glow() 的 QGraphicsDropShadowEffect 负责。
            ar, ag, ab = ACCENT_RGB
            alpha = int(205 + 50 * (0.5 + 0.5 * math.sin(self._phase)))
            p.setPen(QPen(QColor(ar, ag, ab, 95), 7))
            p.drawRoundedRect(r, radius, radius)
            p.setPen(QPen(QColor(ar, ag, ab, alpha), 3.2))
            p.drawRoundedRect(r, radius, radius)
        else:
            p.setPen(QPen(QColor(255, 255, 255, 70), 1.2))
            p.drawRoundedRect(r, radius, radius)
        p.end()


# ---------- 文件夹卡片（v1.17.0，反馈 1） ----------
# 文件夹没有单一海报，封面用该目录下前 2 张海报**拼贴**（Emby 文件夹视图的做法）。
FOLDER_CARD_W = 176
_FOLDER_PAD = 6
FOLDER_COVER_W = FOLDER_CARD_W - _FOLDER_PAD * 2      # 164
FOLDER_COVER_H = 108
FOLDER_CARD_H = _FOLDER_PAD * 2 + FOLDER_COVER_H + 4 + 18 + 4 + 16


def folder_cover_slices(posters, w):
    """把合集 / 文件夹的海报切成拼贴块，返回 `[(path, x, 块宽)]`。

    ⚠ **拼贴与后台取图必须共用这一份切法**（v2.1.3 真机缺陷）：
    单张海报的合集卡，拼贴时按**整宽 164** 取缓存，而后台预取却按**半宽 82** 存缓存，
    键 `(path, 宽, 高)` 永远对不上 → 解码结果写进去了、拼贴却查不到，卡片封面
    **一直空白**（标题和「共 N 部」都在，只有封面是深色底）。
    真机 8254 个合集里有 69/120 是「共 1 部」，也就是过半的合集卡都是空白封面。
    所以改成一份函数产出切法，`folder_cover_pixmap()` 画图与 `FolderCard` 预取都调它。
    """
    paths = [x for x in (posters or []) if x][:2]
    if not paths:
        return []
    if len(paths) == 1:
        return [(paths[0], 0, int(w))]
    half = int(w) // 2
    return [(paths[0], 0, half), (paths[1], half, int(w) - half)]   # 右侧补足余数像素


def folder_cover_pixmap(posters, w, h, cached_only=False):
    """文件夹卡片封面：把最多 2 张海报并排拼成一块（圆角裁剪 + 中缝暗线）。

    `cached_only=True` 时**只查内存缓存、绝不读盘**：文件夹页首屏几十张卡、
    每张拼 2 张海报，同步读网络盘实测要 2.5 秒（v2.1.3 实测「文件夹」是全工程
    首次打开最慢的一页）。卡片先按缓存里已有的拼一张，缺的交给后台线程补，
    到了再重拼一次（见 `FolderCard._repaint_cover`）。
    """
    pm = QPixmap(w, h)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.setRenderHint(QPainter.SmoothPixmapTransform, True)
    clip = QPainterPath()
    clip.addRoundedRect(QRectF(0, 0, w, h), 7, 7)
    p.setClipPath(clip)
    p.fillRect(0, 0, w, h, QColor("#18181b"))
    slices = folder_cover_slices(posters, w)

    def _get(pp, ww, hh):
        if cached_only:
            hit = _cover_cached(pp, ww, hh)
            return hit if hit is not None else QPixmap()
        return _cached_cover(pp, ww, hh)

    if not slices:
        p.drawPixmap(0, 0, placeholder_pixmap(w, h, text="夹"))
    else:
        for pp, x, sw in slices:
            p.drawPixmap(x, 0, _get(pp, sw, h))
        if len(slices) > 1:
            mid = slices[1][1]
            p.setPen(QPen(QColor(0, 0, 0, 130), 2))
            p.drawLine(mid, 0, mid, h)
    p.end()
    return pm


class FolderCard(QFrame):
    """文件夹卡片：拼贴封面 + 目录名 + 「共 N 部」。

    单击进入该目录的影片墙；右键沿用媒体库扫描菜单；目录不存在时封面右上角标红「!」。
    底色 / 边框自绘（与 PosterCard 同一套路：`WA_StyledBackground=False` + paintEvent）。
    """

    def __init__(self, name, path, count, posters, on_open, on_menu=None, missing=False):
        super().__init__()
        self.name = name
        self.path = path
        self._on_open = on_open
        self._on_menu = on_menu
        self._missing = bool(missing)
        self._hover = False
        self.setObjectName("FolderCard")
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(FOLDER_CARD_W, FOLDER_CARD_H)
        self.setAttribute(Qt.WA_StyledBackground, False)

        v = QVBoxLayout(self)
        v.setContentsMargins(_FOLDER_PAD, _FOLDER_PAD, _FOLDER_PAD, _FOLDER_PAD)
        v.setSpacing(4)
        img = QLabel()
        self._img = img
        self._posters = [x for x in (posters or []) if x][:2]
        img.setPixmap(folder_cover_pixmap(self._posters, FOLDER_COVER_W, FOLDER_COVER_H,
                                         cached_only=True))
        img.setFixedSize(FOLDER_COVER_W, FOLDER_COVER_H)
        v.addWidget(img, alignment=Qt.AlignCenter)
        # v2.1.3：缓存里没有的那几张贴图去后台解码，回来再拼一次（最多 2 次）。
        # 切法必须与 `folder_cover_pixmap` 同源 —— 否则单张卡的「整宽 164 / 半宽 82」
        # 会各走一套缓存键，取回来的图查不到（见 `folder_cover_slices` 注释）。
        for _pp, _x, _sw in folder_cover_slices(self._posters, FOLDER_COVER_W):
            if _cover_cached(_pp, _sw, FOLDER_COVER_H) is not None:
                continue
            _folder_fetch_cover(_pp, _sw, FOLDER_COVER_H, self._repaint_cover)
        title = QLabel(name)
        title.setStyleSheet("color:#f87171;font-size:12px;font-weight:600;")
        title.setAlignment(Qt.AlignCenter)
        title.setFixedHeight(18)
        v.addWidget(title)
        sub = QLabel(f"共 {count} 部")
        sub.setStyleSheet("color:#a1a1aa;font-size:11px;")
        sub.setAlignment(Qt.AlignCenter)
        sub.setFixedHeight(16)
        v.addWidget(sub)
        for _c in (img, title, sub):
            _c.setAttribute(Qt.WA_TransparentForMouseEvents, True)

        tip = [name]
        if path:
            tip.append(path)
        else:
            tip.append("（该媒体库未设置媒体文件夹）")
        if self._missing:
            tip.append("⚠ 目录不存在（可能已搬迁或盘符未挂载）")
        self.setToolTip("\n".join(tip))
        title.setToolTip("\n".join(tip))

        if self._missing:
            warn = QLabel("!", self)
            warn.setStyleSheet("background:#b91c1c;color:#ffffff;font-size:11px;"
                               "font-weight:700;border-radius:8px;")
            warn.setAlignment(Qt.AlignCenter)
            warn.setFixedSize(16, 16)
            warn.move(FOLDER_CARD_W - _FOLDER_PAD - 16, _FOLDER_PAD + 2)
            warn.setToolTip("目录不存在（可能已搬迁或盘符未挂载）")
            warn.setAttribute(Qt.WA_TransparentForMouseEvents, True)

    def _repaint_cover(self):
        """后台补到一张海报后重拼封面（v2.1.3）。"""
        if not _qt_alive(self, self._img):
            return
        try:
            self._img.setPixmap(folder_cover_pixmap(
                self._posters, FOLDER_COVER_W, FOLDER_COVER_H, cached_only=True))
        except RuntimeError:
            pass

    def enterEvent(self, e):
        self._hover = True
        self.update()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self._hover = False
        self.update()
        super().leaveEvent(e)

    def mousePressEvent(self, e):
        # 同 PosterCard：合集墙也是 LazyGrid，换页后残留事件可能投给已析构的卡。
        # v1.36.0：`_on_open` 是「进这个合集的影片墙」，会替换当前页面 ——
        # 故基类处理提前、回调放最后，回调之后不再触碰 self。
        if not _qt_alive(self):
            return
        path, name, on_open = self.path, self.name, self._on_open
        try:
            super().mousePressEvent(e)
        except RuntimeError:
            pass
        if e.button() == Qt.LeftButton and on_open:
            on_open(path, name)

    def contextMenuEvent(self, e):
        if not _qt_alive(self):
            return
        if self._on_menu:
            self._on_menu(self, e.pos())
        else:
            super().contextMenuEvent(e)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        r = self.rect().adjusted(1, 1, -1, -1)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(255, 255, 255, 24 if self._hover else 14))
        p.drawRoundedRect(r, 10, 10)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(*ACCENT_RGB, 205) if self._hover else QColor(255, 255, 255, 46),
                      1.4 if self._hover else 1.0))
        p.drawRoundedRect(r, 10, 10)
        p.end()


# 演员卡尺寸与间距（紧凑定高：内容恒满，不再出现 v1.10.0 那样的大片空白）
ACTOR_CARD_W = 236
ACTOR_CARD_H = 160          # v1.22.0（反馈 5）：加高，保证姓名换行 + 六项信息 + 右上角☆/▲ 都不被裁
_ACTOR_PAD = 12
_ACTOR_AVATAR = 56
_ACTOR_BTN = 26
# 六项信息（状态单独做成彩色徽标）：标签 -> (行, 列, 跨列数)
# 「三围」的值形如「胸92·腰58·臀89」，比半边卡宽还长 —— 早期放右列会被硬裁掉尾巴，
# 所以让它**整行跨两列**（可用的整行宽 ≈ 212px，实测文本 ≈ 133px，留足余量）。
# v1.30.0 反馈 1：右列「胸围」换成「作品」（参演片数）。理由：「三围」里已经带了胸围
# （胸92·腰58·臀89），单列出来是冗余；而「作品数」是判断演员是否值得点进去的第一信息。
# 卡片仍是 3 行、高度不变 → 不用动 ACTOR_CARD_H / DirectorCard 那一套定高算式。
_ACTOR_FACTS = (("出生", 0, 0, 1), ("出身地", 0, 1, 1), ("身高", 1, 0, 1),
                ("作品", 1, 1, 1), ("三围", 2, 0, 2))


class _TextSummary:
    """聚合文本片段并提供 .text()：用于演员卡 tooltip 与冒烟断言。"""

    def __init__(self):
        self._parts = []

    def add(self, s):
        if s:
            self._parts.append(str(s))

    def text(self) -> str:
        return "\n".join(self._parts)


class ActorCard(QFrame):
    """演员卡片：头像 + 六项信息平铺；右上角 ☆收藏 / ▲置顶；
    现役绿 / 退役黄；选中粉色流光高亮。底色与边框均自绘。

    v1.11.0 修复两处「卡片异常」：
    - ☆/▲ 看不见 —— 全局 QSS `QPushButton{padding:7px 14px}` 把 26×26 按钮的
      内容区压成负数，字形被完全裁掉。现给按钮补 `padding:0`，并改成卡片右上角
      浮动定位（不参与布局），与需求「右上角小三角」一致。
    - 大片空白 —— 原先固定高 244 而 facts 常为空（真机库 85 位演员无刮削数据）。
      现改为紧凑定高，六项信息**恒显示**，缺数据统一用「—」占位。
    """

    #: 卡面显示哪几项：(标签, 行, 列, 跨列数)。子类 `DirectorCard` 换掉这一组
    #: （导演不显示生日 / 出身地 / 身高 / 胸围 / 三围 —— v1.24.0 反馈 10）。
    FACTS = _ACTOR_FACTS
    #: 卡片定高。子类 `DirectorCard` 的事实区比演员卡少两行，覆盖此值压低卡片
    #: （v1.28.1 反馈：导演去掉「简介」后卡片高度同步收紧）。
    CARD_H = ACTOR_CARD_H
    #: v1.46.6：宽度区间（LazyGrid 在区间内均分，铺满整行）。
    CARD_W_MIN = ACTOR_CARD_W
    CARD_W_MAX = ACTOR_CARD_W + 84

    def __init__(self, person, on_open, on_fav, on_pin, on_select, main_win):
        super().__init__()
        self.person = person
        self._on_open = on_open
        self._on_fav = on_fav
        self._on_pin = on_pin
        self._on_select = on_select
        self._main = main_win
        self._selected = False
        self._phase = 0.0
        self._timer = None
        self.setObjectName("ActorCard")
        # v1.46.6（反馈 2 / 3）：宽度**不再写死**。
        # 演员卡是「头像 + 文字行」的横排卡，没有海报那种固定比例，宽度天然可伸缩；
        # 写死 236 的后果是 LazyGrid 只能按 236 一档一档跳，1920 下 6 列只占 1476
        # 而可用宽 1682 —— 两侧各空 94px（用户截图里那两条红框）。
        # 现在：高度仍然锁死（行高不变），宽度给一个 [236, 320] 的区间，
        # 由 LazyGrid 按可用宽度均分 → 永远铺满整行、两侧零留白。
        self.setFixedHeight(self.CARD_H)
        self.setMinimumWidth(self.CARD_W_MIN)
        self.setMaximumWidth(self.CARD_W_MAX)
        self.resize(self.CARD_W_MIN, self.CARD_H)
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_StyledBackground, False)
        self._build()

    def _place_buttons(self):
        """把 ☆ / ▲ 贴到卡片**当前宽度**的右上角（v1.46.6，卡片宽度可伸缩）。"""
        try:
            w = int(self.width()) or self.CARD_W_MIN
            self._star.move(w - 10 - _ACTOR_BTN, 10)
            self._pin.move(w - 10 - _ACTOR_BTN * 2 - 4, 10)
        except (RuntimeError, AttributeError):
            pass

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        self._place_buttons()

    def _build(self):
        v = QVBoxLayout(self)
        v.setContentsMargins(_ACTOR_PAD, 10, _ACTOR_PAD, 10)
        v.setSpacing(8)
        head = QHBoxLayout()
        head.setSpacing(10)
        self._avatar = QLabel()
        # 头像走缓存：演员库翻页/重绘时不再反复读盘 + 裁剪（v1.14.0）。
        # v1.30.0 再进一步：改成「画到才读」—— 这里只摆占位圆，真正的读盘推迟到
        # 卡片第一次被绘制（= 真的被用户看见）时，见 `_ensure_avatar`。
        self._avatar_path = (self.person.get("thumb")
                             or self.person.get("photo_path") or "").strip()
        self._avatar_pending = bool(self._avatar_path)
        self._avatar.setPixmap(circle_pixmap(None, _ACTOR_AVATAR))
        self._avatar.setFixedSize(_ACTOR_AVATAR, _ACTOR_AVATAR)
        head.addWidget(self._avatar)
        col = QVBoxLayout()
        col.setSpacing(3)
        col.setContentsMargins(0, 2, _ACTOR_BTN * 2 + 10, 0)   # 右侧留给右上角浮动按钮
        self._name = QLabel(self.person.get("name", ""))
        self._name.setStyleSheet("font-size:15px;font-weight:700;color:#ecedee;")
        self._name.setWordWrap(True)
        # v1.45.4（需求 2）：姓名前加性别符号 —— ♂ 蓝 / ♀ 粉；未知不显示，保持卡片干净
        _g = (str(self.person.get("gender") or "")).strip().lower()
        _show_g = bool(cfg.get_settings().appearance.get("show_gender", True))
        _sym, _gc = (("♂", "#338ef7") if _g == "male"
                     else ("♀", "#f31260") if _g == "female" else ("", ""))
        if not _show_g:
            _sym = ""
        if _sym:
            _nm = (self.person.get("name", "") or "").replace("&", "&amp;")                 .replace("<", "&lt;").replace(">", "&gt;")
            self._name.setTextFormat(Qt.RichText)
            self._name.setText(
                '<span style="color:%s;font-size:16px;">%s</span> %s' % (_gc, _sym, _nm))
        col.addWidget(self._name)
        self._status_badge = QLabel()
        self._status_badge.setFixedHeight(16)
        col.addWidget(self._status_badge)
        head.addLayout(col, 1)
        v.addLayout(head)

        # 六项信息：恒显示（缺 → —），两列对齐
        self._fact_cells = {}
        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(9)
        grid.setVerticalSpacing(4)
        for key, r, c, span in self.FACTS:
            cell = QLabel()
            cell.setTextFormat(Qt.RichText)
            cell.setWordWrap(False)
            cell.setFixedHeight(17)
            self._fact_cells[key] = cell
            grid.addWidget(cell, r, c, 1, span)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        v.addLayout(grid)
        v.addStretch(1)

        # ☆ 收藏 / ▲ 置顶：浮在卡片右上角（不参与布局，避免被全局按钮样式挤压）
        # 用 △/▲（GB2312 几何符号，中文字体必有）；不用 ▶ —— 部分字体缺该字形会渲染成方框
        self._pin = QPushButton("△", self)
        self._star = QPushButton("☆", self)
        for b, tip, slot in ((self._pin, "置顶", self._toggle_pin),
                             (self._star, "收藏", self._toggle_fav)):
            b.setFixedSize(_ACTOR_BTN, _ACTOR_BTN)
            b.setCursor(Qt.PointingHandCursor)
            b.setToolTip(tip)
            b.clicked.connect(slot)
        # v1.46.6：☆/▲ 是**绝对定位**的浮动按钮，不能再按写死的 ACTOR_CARD_W 摆 ——
        # 卡片宽度现在会随窗口伸缩（236~320），按老坐标摆会飘到卡片中间。
        # 统一走 `_place_buttons()`：按**当前实际宽度**贴右上角，resize 时重摆。
        self._place_buttons()
        self._star.raise_()
        self._pin.raise_()

        for _c in (self._avatar, self._status_badge, self._name):
            _c.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        for _c in self._fact_cells.values():
            _c.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self._facts = _TextSummary()
        self._update_texts()

    def _fact_values(self) -> dict:
        """卡面各项的取值（缺 → 空串，由 `_set_fact` 统一显示成「—」）。"""
        p = self.person
        meta = _parse_meta(p.get("meta"))       # meta 经清洗，兼容老库里的 HTML 乱码
        size = meta.get("尺寸", "")
        bust, waist, hip = _parse_size(size)
        cup = _parse_cup(size, *(meta.get(k, "") for k in _CUP_META_KEYS))
        bits = []
        if bust:
            bits.append("胸" + str(bust))
        if waist:
            bits.append("腰" + str(waist))
        if hip:
            bits.append("臀" + str(hip))
        # v1.31.0（反馈 2）：罩杯写在三围最前面（`H 胸88·腰56·臀84`），由 `_set_fact`
        # 单独加粗。仅「有字母没尺寸」时也显示字母本身 —— 罩杯本身就是有效信息。
        torso = "·".join(bits)
        if cup:
            torso = (cup + " " + torso) if torso else cup
        # 作品数：SELECT 里用 COUNT(mp.media_id) 聚合出来的左连接计数，没戏就是 0
        works = p.get("works") or p.get("works_n") or 0
        try:
            works_n = int(works)
        except (TypeError, ValueError):
            works_n = 0
        return {
            "出生": (p.get("birthday") or "").strip(),
            "出身地": _clean_meta_value(meta.get("出身地") or meta.get("出生地") or ""),
            "身高": _clean_meta_value(meta.get("身高") or ""),
            "三围": torso,
            "作品": ("%d 部" % works_n) if works_n > 0 else "",
        }

    #: 「三围」值开头的罩杯（`H 胸88·…` 里的 `H`）—— 单独加粗，其余原样
    _CUP_LEAD_RE = re.compile(r"^([A-Za-z]{1,3})\s+(\S.*)$")

    def _set_fact(self, key, value):
        """把一项信息写进单元格（标签暗色 + 值亮色；空值统一「—」）。

        v1.31.0（反馈 2）：「三围」开头的罩杯字母**加粗并提亮**，其余照旧。
        注意富文本里的颜色必须显式写进 `<span style="color:…">`（继承不到 QSS）。
        """
        val = str(value).strip() if value else "—"
        inner = html.escape(val)
        if key == "三围":
            m = self._CUP_LEAD_RE.match(val)
            if m:
                inner = ('<b><span style="color:#ecedee;">%s</span></b>&nbsp;%s'
                         % (html.escape(m.group(1)), html.escape(m.group(2))))
        self._fact_cells[key].setText(
            '<span style="color:#71717a;">%s</span>'
            '&nbsp;<span style="color:#d4d4d8;">%s</span>'
            % (key, inner))

    def _update_texts(self):
        p = self.person
        status = _person_status(p)
        if status == "现役":
            self._status_badge.setText("● 现役")
            self._status_badge.setStyleSheet("color:#45d483;font-size:11px;font-weight:700;")
        elif status == "退役":
            self._status_badge.setText("● 退役")
            self._status_badge.setStyleSheet("color:#8fc0ff;font-size:11px;font-weight:700;")
        else:
            self._status_badge.setText("● 未知")
            self._status_badge.setStyleSheet("color:#a1a1aa;font-size:11px;")
        # padding:0 是关键：全局 QPushButton 有 `padding:7px 14px`，会把 26×26
        # 按钮的内容区压成负数 → 字形被完全裁掉（v1.10.0 ☆/▲ 看不见的根因）
        base = "padding:0;min-width:0;border:none;background:transparent;"
        self._star.setText("★" if p.get("favorite") else "☆")
        self._star.setStyleSheet(base + "font-size:15px;color:%s;"
                                 % ("#f5a524" if p.get("favorite") else "#a1a1aa"))
        self._pin.setText("▲" if p.get("pinned") else "△")
        self._pin.setStyleSheet(base + "font-size:13px;color:%s;"
                                % ("#f5a524" if p.get("pinned") else "#a1a1aa"))
        facts = self._fact_values()
        summ = _TextSummary()
        for key, _r, _c, _span in self.FACTS:
            self._set_fact(key, facts.get(key, ""))
            summ.add("%s %s" % (key, facts.get(key) or "—"))
        self._facts = summ
        self.setToolTip("%s\n%s\n%s" % (p.get("name") or "",
                                        self._status_badge.text(), summ.text()))

    def _ensure_avatar(self):
        """真正把头像读进来（只调一次）。

        为什么要拖到绘制时才读：演员库 5909 人时，A-Z 索引条跳到 'Z' 要一路补建
        4800 张卡；原先在 `_build` 里同步读 NAS 上的 JPEG（冷读实测 ~5.7 ms/张），
        整趟要 59 秒看着像卡死。改成「画到才读」后，没被看见的卡根本不读盘 ——
        跳转、首屏、滚动都一起变快（缓存命中后仍是 0 成本，见 `_cached_avatar`）。
        """
        if not self._avatar_pending:
            return
        self._avatar_pending = False           # 先落闸：读失败也不再重试，避免滚动反复读坏图
        if not _qt_alive(self, self._avatar):
            return
        try:
            # v2.1.3：命中缓存立刻贴；未命中交给后台线程池（占位圆已经在 `_build` 里贴好）。
            # 演员库首屏 36 张卡同步读网络盘 = 1.3 秒，正是「所有界面首次打开变慢」。
            pm = _avatar_cached(self._avatar_path, _ACTOR_AVATAR)
        except Exception as e:                  # 单张图坏了不能拖垮整页
            applog.log("头像读取失败：%s" % e, "warning")
            return
        if pm is not None:
            if _qt_alive(self, self._avatar):
                self._avatar.setPixmap(pm)
            return
        if self._avatar_path:
            _avatar_async_into(self._avatar, self._avatar_path, _ACTOR_AVATAR)

    def _toggle_fav(self):
        self._on_fav(self.person)

    def _toggle_pin(self):
        self._on_pin(self.person)

    # ---------- 选中 / 流光动画 ----------
    def set_selected(self, on):
        if self._selected == on:
            return
        self._selected = on
        # v1.25.0 加固：定时器「只建一次、之后复用」。
        # 原来每次选中都新建一个 QTimer 并覆盖旧引用 —— 旧的那个虽然还挂在卡片下（父对象
        # 是卡片）不泄漏，但只要它被析构，`self._timer` 就成了「已析构的 C++ 对象」，
        # 下一次进来在 `self._timer.stop()` 处抛：
        #   RuntimeError: libshiboken: Internal C++ object (PySide6.QtCore.QTimer) already deleted.
        # 真机 app.log 抓到过（2026-09-21 09:25:33，扫描后 mousePressEvent → _select_card
        # → set_selected）。所以这里 stop 要兜底，真析构了就丢引用、下面按需重建。
        t = self._timer
        if t is not None:
            try:
                t.stop()
            except RuntimeError:
                t = None
                self._timer = None
        if on:
            if self._timer is None:
                self._timer = QTimer(self)
                self._timer.timeout.connect(self._tick)
            self._timer.start(40)
        self.update()

    def _tick(self):
        self._phase += 0.22
        self.update()

    # ---------- 交互：单击选中 / 双击查看 ----------
    def mousePressEvent(self, e):
        # v1.36.0：基类处理提前、回调放最后（同 PosterCard 的铁律）。
        if not _qt_alive(self):
            return
        on_select = self._on_select
        try:
            super().mousePressEvent(e)
        except RuntimeError:
            pass
        if e.button() == Qt.LeftButton and on_select:
            on_select(self)

    def mouseDoubleClickEvent(self, e):
        # 同 PosterCard：换页/重排后队列里残留的鼠标事件可能投给已析构的卡。
        # v1.36.0：`_on_open` 会打开演员/导演详情页（替换当前页面），
        # 故基类处理提前、回调放最后，回调之后不再触碰 self。
        if not _qt_alive(self):
            return
        person, on_open = self.person, self._on_open
        try:
            super().mouseDoubleClickEvent(e)
        except RuntimeError:
            pass
        if on_open:
            on_open(person)

    # ---------- 自绘（现役绿 / 退役黄 / 选中粉） ----------
    def paintEvent(self, e):
        # v1.30.0：头像按需加载 —— 只有真被画出来（= 用户看得见）的卡才读盘。
        # 放在 QPainter 之前：setPixmap 会再触发一次重绘，那时 pending 已落闸，不会递归。
        if self._avatar_pending:
            self._ensure_avatar()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        # 内缩 3px：给选中流光留出绘制空间（原先发光画在控件外被裁掉）
        r = self.rect().adjusted(3, 3, -3, -3)
        radius = 12
        status = _person_status(self.person)
        # 底色/描边给足对比度，让「现役绿 / 退役黄」在小卡上一眼可辨
        if status == "现役":
            # v2.0.0：HeroUI 语义色（翡翠 #17c964）；底色收到 46 通透一点，小卡才不闷
            base, border = QColor(23, 201, 100, 46), QColor(23, 201, 100, 200)
        elif status == "退役":
            # 琥珀 #f5a524
            base, border = QColor(245, 165, 36, 46), QColor(245, 165, 36, 200)
        else:
            base, border = QColor(255, 255, 255, 14), QColor(255, 255, 255, 70)
        p.setBrush(base)
        p.setPen(Qt.NoPen)
        p.drawRoundedRect(r, radius, radius)
        p.setBrush(Qt.NoBrush)
        if self._selected:
            # v1.25.0（反馈 5）：与 PosterCard 同一套规则（高亮色 + 加粗 + 外发光）
            ar, ag, ab = ACCENT_RGB
            alpha = int(205 + 50 * (0.5 + 0.5 * math.sin(self._phase)))
            p.setPen(QPen(QColor(ar, ag, ab, 95), 7))
            p.drawRoundedRect(r, radius, radius)
            p.setPen(QPen(QColor(ar, ag, ab, alpha), 3.2))
            p.drawRoundedRect(r, radius, radius)
        else:
            p.setPen(QPen(border, 1.4))
            p.drawRoundedRect(r, radius, radius)
        p.end()


# 导演卡的两项（**刻意不含** 生日 / 出身地 / 身高 / 胸围 / 三围 —— v1.24.0 反馈 10；
# v1.28.1 反馈：再去掉「简介」——真机 1218 位导演的 bio 几乎全空，只留一排「—」白占高度）
_DIRECTOR_FACTS = (("作品", 0, 0, 1), ("别名", 0, 1, 1))
# 事实区只剩 1 行（演员卡 3 行）→ 卡片压低 2 行：每行 = 单元格高 17 + 网格竖向间距 4。
# 余量核对：上下边距 20 + 头部（最长两行姓名）59 + 间距 8 + 事实行 17 + 间距 8 = 112 < 118。
DIRECTOR_CARD_H = ACTOR_CARD_H - 2 * (17 + 4)     # 160 - 42 = 118


class DirectorCard(ActorCard):
    """导演卡（v1.24.0 反馈 10）：外形与演员卡完全一致（头像 / 姓名 / 状态 / ☆ / ▲），
    但信息区换成 **作品数 / 别名**（v1.28.1 起去掉「简介」，卡片高度随之收紧）。

    为什么不用演员那五项：导演的 nfo 里这些字段基本是空的（实测 1218 位导演几乎全空），
    照搬只会得到五排「—」。导演真正有信息量的是「拍过多少部 / 别名」。
    """

    FACTS = _DIRECTOR_FACTS
    CARD_H = DIRECTOR_CARD_H

    def _fact_values(self) -> dict:
        p = self.person
        works = p.get("works") or p.get("works_n") or ""
        return {
            "作品": (f"{int(works)} 部" if str(works).isdigit() else ""),
            "别名": (p.get("alias") or "").strip(),
        }


class AboutDialog(QDialog):
    """「关于」对话框（v1.32.0 反馈 4：内容重写）。

    设计口径
    --------
    * **只放真源里的东西** —— 名称 / 标语 / 版本 / 版权 / 链接全部从 `version.py` 取，
      这里一个字符串都不硬编码（改品牌只改 version.py，两处一起变）。
    * **把「这个软件能干什么」写清楚** —— 第一次打开的人从「关于」就能看懂八个模块各自
      干什么、数据存在哪、要不要联网。旧版只有三行简介。
    * **免责与隐私如实写明** —— 本软件不联网刮削、不上传任何东西、AI 完全本地；
      「仅供个人已合法持有的本地媒体文件管理使用」这句必须有。
    """

    #: 「关于」里列的功能模块 —— (标题, 一句话说明)。顺序与「工具」导航分组一致。
    SECTIONS = [
        ("媒体库", "海报墙 / 列表双视图，支持多媒体库、文件夹、合集、分页与随机排序；"
                   "5 万片规模下靠 SQL 下推 + 增量渲染保持流畅。"),
        ("演员与导演", "独立 people 表（Emby 模式），可从演员反查全部作品、按作品数排序；"
                       "卡片直接显示三围与罩杯。"),
        ("智能推荐", "本地离线推荐：八维画像 + 可选向量编辑；接入本地 Ollama 时可用 AI 增强。"),
        ("手动修改", "不改 nfo 也能修：17 项字段 + 海报/缩略图/背景图三槽位上传，写回并同步索引。"),
        ("标签优化", "批量清洗标题里的冗余标签（普通算法 / AI 算法二选一），改动前自动备份。"),
        ("重复检测", "跨目录找同一部片子的多份副本，算出可回收空间；AI 复核给保留建议。"),
        ("演员检测", "揪出「不同艺名其实是同一人」，逐簇给判定依据，由你确认后关联合并。"),
        ("图像检测", "找出缺图与截断图（JPEG 缺 EOI / PNG 缺 IEND），逐个上传替换。"),
        ("画像概览与日志", "八维偏好雷达、高频榜、分布与共现分析；索引 / 日志可一键导出。"),
    ]

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("关于 %s" % ver.APP_NAME)
        self.setMinimumWidth(660)
        v = QVBoxLayout(self)
        v.setContentsMargins(18, 16, 18, 16)
        v.setSpacing(8)

        head = QLabel("%s　%s" % (ver.APP_NAME, ver.VERSION))
        head.setStyleSheet("font-size:19px;font-weight:700;color:#fafafa;")
        v.addWidget(head)
        sub = QLabel("%s / %s" % (ver.APP_NAME_EN, ver.FULL_VERSION))
        sub.setStyleSheet("color:#a1a1aa;font-size:12px;")
        v.addWidget(sub)

        # Slogan 走 QLabel#Slogan 的鎏金样式（启动画面共用同一句）
        sl = QLabel("%s　·　%s" % (ver.SLOGAN_CN, ver.SLOGAN_EN))
        sl.setObjectName("Slogan")
        sl.setWordWrap(True)
        v.addWidget(sl)

        # v2.2.1（反馈 2）：版本检测条 —— 状态点 + 文案 + 上次检测时间 + 手动检测按钮。
        # 自动检查由 `MainWindow.schedule_update_check()` 每小时跑一次（后台线程），
        # 这里只负责「显示现状」，打开时立刻读一次已缓存的结论（瞬时，不联网）。
        v.addWidget(self._update_bar())
        self._render_update()

        tb = QTextBrowser()
        tb.setOpenExternalLinks(True)
        tb.setMarkdown(self._body())
        tb.setStyleSheet("background:#18181b;color:#ecedee;"
                         "border:1px solid #27272a;border-radius:6px;")
        tb.setMinimumHeight(380)
        v.addWidget(tb, 1)

        # v1.33.0（反馈 4）：作者联系图标栏 —— 四个**自绘**小图标（不依赖任何外部
        # 图片文件，onefile exe 里最省事），点一下就用系统浏览器 / 邮件客户端打开。
        v.addWidget(self._contact_bar())

        ok = QPushButton("确定")
        ok.setObjectName("Primary")
        ok.setCursor(Qt.PointingHandCursor)
        ok.clicked.connect(self.accept)
        v.addWidget(ok, alignment=Qt.AlignRight)

    # ---------------------------------------------------------------- 版本检测
    #: v2.2.1（反馈 2）：关于页的「版本检测」。自动检查由 `MainWindow` 的定时器
    #: 每小时触发一次（后台线程），本页只负责显示现状 + 手动强制检测。
    def _update_bar(self):
        """状态点 + 文案 + 上次检测时间 + 「检测更新」「前往下载」。

        为什么单独做成一条控件、而不是写进正文 markdown：正文是静态 QTextBrowser，
        而版本状态要**实时刷新**（后台线程出结论 → 信号回主线程）。
        """
        box = QFrame()
        box.setObjectName("UpdateBox")
        box.setStyleSheet(
            "QFrame#UpdateBox{background:#18181b;border:1px solid #27272a;"
            "border-radius:6px;}"
            "QFrame#UpdateBox QLabel{background:transparent;border:none;}")
        h = QHBoxLayout(box)
        h.setContentsMargins(12, 8, 12, 8)
        h.setSpacing(8)

        cap = QLabel("版本检测")
        cap.setStyleSheet("color:#a1a1aa;font-size:12px;")
        h.addWidget(cap)

        self._upd_dot = QLabel("●")
        self._upd_dot.setStyleSheet("color:#71717a;font-size:11px;")
        h.addWidget(self._upd_dot)

        self._upd_text = QLabel("尚未检测")
        self._upd_text.setStyleSheet("color:#e4e4e7;font-size:12px;")
        h.addWidget(self._upd_text)

        self._upd_time = QLabel("")
        self._upd_time.setStyleSheet("color:#71717a;font-size:11px;")
        h.addWidget(self._upd_time)

        h.addStretch(1)

        self._upd_go = compact_button("前往下载", 84, 26, "打开 GitHub 发行版页面")
        self._upd_go.clicked.connect(self._open_releases)
        self._upd_go.setVisible(False)
        h.addWidget(self._upd_go)

        self._upd_btn = compact_button("检测更新", 84, 26, "立即联网检查（忽略缓存）")
        self._upd_btn.clicked.connect(self._check_now)
        h.addWidget(self._upd_btn)

        # 后台线程出结论 → 信号排队回主线程。**必须能被断开**：`AboutDialog` 每次
        # 打开都是新实例（`AboutDialog(self).exec()`），不摘信号会 emit 到已析构对象。
        self._upd_attached = False
        if getattr(upd, "bus", None) is not None:
            try:
                upd.bus.result.connect(self._render_update)
                self._upd_attached = True
            except Exception:
                pass
        return box

    def _detach_upd(self):
        """摘掉信号（幂等）。`done()` / `closeEvent()` 都会走到。"""
        if not getattr(self, "_upd_attached", False):
            return
        self._upd_attached = False
        try:
            upd.bus.result.disconnect(self._render_update)
        except Exception:
            pass

    def done(self, r):
        self._detach_upd()
        super().done(r)

    def closeEvent(self, e):
        self._detach_upd()
        super().closeEvent(e)

    def _render_update(self, d=None):
        """把结论画上去。

        `d` 是信号带过来的**新结论**（此时 `manual_state()` 里可能还是 checking ——
        worker 的 finally 在 emit 之后才执行）；`d` 为空表示「刚打开对话框，读缓存」，
        这时才看 `manual_state()` 决定要不要显示「正在检测…」。
        """
        try:
            if not _qt_alive(self, self._upd_text):
                return
            st = "idle"
            if d is None:
                d = upd.latest_result()
                if not d.get("checked_at"):
                    # 本进程还没查过 → 先把上一条落盘结论读进来（瞬时、不联网），
                    # 否则重启后第一次打开关于页永远是「尚未检测」。
                    d = upd.prime_from_cache(ver.VERSION)
                st = upd.manual_state().get("state") or "idle"
            has = bool(d.get("has_update"))
            err = (d.get("error") or "").strip()
            latest = d.get("latest") or ""
            local = d.get("local") or ver.VERSION
            if st == "checking":
                dot, txt = "#a1a1aa", "正在检测…"
            elif has:
                dot, txt = "#fbbf24", "发现新版本 %s（当前 %s）" % (latest, local)
            elif latest and err:
                dot, txt = "#a1a1aa", "上次检测到 %s，本次未连上" % latest
            elif latest:
                # ⚠ 这里要显示**本机版本**，不是远端 tag。GitHub 上可能还停在
                #   旧 tag（本项目发行版是手动发的），写「已是最新（v2.0.14）」
                #   会让用户以为自己装的是 2.0.14 —— 远端值放 tooltip 里。
                dot, txt = "#4ade80", "已是最新（当前 %s）" % local
            elif err:
                dot, txt = "#a1a1aa", "暂时连不上 GitHub（后台每小时重试）"
            else:
                dot, txt = "#71717a", "尚未检测"
            self._upd_dot.setStyleSheet("color:%s;font-size:11px;" % dot)
            self._upd_text.setText(txt)
            self._upd_text.setStyleSheet(
                "color:%s;font-size:12px;" % ("#fbbf24" if has else "#e4e4e7"))
            ts = d.get("checked_at") or ""
            self._upd_time.setText(("上次检测 " + ts[11:16]) if len(ts) >= 16 else "")
            try:
                self._upd_text.setToolTip(
                    "当前 %s ｜ 远端最新 %s ｜ 上次检测 %s"
                    % (local or "—", latest or "—", ts or "—"))
            except RuntimeError:
                pass
            self._upd_go.setVisible(has)
            self._upd_btn.setEnabled(st != "checking")
            self._upd_btn.setText("检测中…" if st == "checking" else "检测更新")
        except RuntimeError:
            pass
        except Exception as e:
            try:
                applog.log("版本检测刷新失败（忽略）：%s" % e)
            except Exception:
                pass

    def _check_now(self):
        """手动检测：强制联网（忽略缓存）。失败会如实显示，不像自动检查那样静默。"""
        try:
            r = upd.manual_async(ver.VERSION)
        except Exception as e:
            applog.log("版本检测启动失败：%s" % e)
            return
        if not r.get("started"):
            return
        try:
            self._upd_dot.setStyleSheet("color:#a1a1aa;font-size:11px;")
            self._upd_text.setText("正在检测…")
            self._upd_text.setStyleSheet("color:#e4e4e7;font-size:12px;")
            self._upd_btn.setEnabled(False)
            self._upd_btn.setText("检测中…")
        except RuntimeError:
            pass

    def _open_releases(self):
        d = upd.latest_result()
        url = d.get("url") or upd.RELEASES_PAGE
        try:
            QDesktopServices.openUrl(QUrl(url))
        except Exception as e:
            applog.log("打开发行版页面失败（忽略）：%s" % e)

    # ---------------------------------------------------------------- 联系图标
    # v1.33.1（反馈 3）：github / bilibili / weibo 三枚改为**真实品牌图形** ——
    # 用户提供的官方 logo 剪影（RGBA 300×300、填充近白、alpha 为遮罩）以 base64
    # 内联在本文件里，运行时按 `tint` 重新着色（CompositionMode_SourceIn）。
    #
    # 为什么内联 base64 而不是 --add-data 图片：单文件 exe 里 `sys._MEIPASS` 路径
    # 在 v1.23.0 图标链上踩过一次（打包后 404 → 空白图标），内联字符串则**打包与
    # 直接跑源码完全同一条路径**，没有任何资源定位风险。三张图合计约 12KB。
    _CONTACT_LOGO_B64 = {
        # github  (github-1.png)  2266 bytes PNG → 3024 chars b64
        "github": (
            "iVBORw0KGgoAAAANSUhEUgAAAGAAAABgCAYAAADimHc4AAAIoUlEQVR42u2dXYxdVRXHf+vcOzS2"
            "ICXVYGNKi5gAUkD8qK2xRouGB/uAQemb0cQnjR/PDSY1EGPQB6IPxvgVEhNfbMRYEopRqXwMVDSN"
            "lBLEwYoQAoQabJkOc+/Zfx/OOro5mfsxc8+ZOefOWcnJdKYz++61/mutvfZea68DLbXUUksttdRS"
            "Sy211FJLLa0q2Wp8iKSOf5byx8xUR4FIMp9r/sjM0sYi7AwtCYqkpEbz7LiijM1D7S1AkpmZJH0K"
            "uB54GngWOGVmb/jvJABmFtZK8EDILVLSJuBK4N3+zJrZHyQlazXHlTKWSDJJOyX19Wb6m6TvSdpd"
            "0EBbTcuMLVDSPkk/lPRsYa7zkq4o/n4TAOj41585I+clpZJCxFwq6bCkXTFwQwRmDmxnxJODb8Pm"
            "BtDr9falaXq0IPTgSnPev//+sLnV1u9LulTSS85QWhB8L/q+J+k7kjYWwMuF3Z3Ut+fCy8eS9DZJ"
            "PykIvVeYZ/DnOUmbq1gPrCrtN7NU0ieA3wIBGKQ9qf+fAQ8CXzCzuaLPdQF2gcuBy3zMpSgBngfm"
            "gDSOYPIxJX0Y+BHwHh9HQGcEWx8ys+M5b2XJqluxMezMeR/yOznjfWAvMCvpVjN7QNIO/9l7gY8C"
            "m4GtwKYRn3seeAE4J+kYcAo4ZmZPSzoA3A1s8M8cJYNcQT4OHC9babsVR1cfHAOAeC4p8HbgXkl/"
            "Ba5yoRdpVDTyFo9gcPAA5iWdBN7voKdj8i/n55IqBFW1BSyXOs7wRmB3JOzYhdkQdxYLTdHfm4+5"
            "K/r/zjLn1msiAKdXaD2KhJ6MIfClxrBoTaAw5krcyIYmAZBr32xBCMsRYIfy3WJnAnf692W407Ep"
            "qRiAOWA+0uomUg7ao40BwEM9M7OnosghNFD4+ZyfcmVqjAUAJL5p+e4qfFbVAPzCzF73PUBjADCf"
            "7FkaTiGEzVVtXKvaCSduqpuB+z32VoOtIAE+Y2aHy94JV3YUkSRJGkL4ve8gQ0OFH/v8l4A9wD/d"
            "ukMtXZCft6S9Xu/rLvx+g4VPFEC8I4RwV61dUOR6tgEngIsbvAAXrSAAnX6/f9PMzMz9ZbmipKKF"
            "96CfnWgKhP8mRe12uwcjRauPBURHvds8bt64mon/VQ5Lb/TT2omtoEztzMf6PNlxcZgy4ccR0YE6"
            "rwEnyPIA0+J+lgLgX8A1ZnY2LzxYUwuIcqVXk1UUMIXCz3nKg4xry+AzKdmS9gAXNPjgbRxKnb/d"
            "ZXiRsgG4bsyM1TRERdvKOJwrC4DgB29bpzDyGaRsez3uXtsoyBehQJaH3bUOAKBMK0/qOKn1REkr"
            "gukBwNaJ66HMzFhScni2uI4AuKAWAHj5ecfMFoCH1tFa8EwZBbtl7wNemfJNWFz09XiddsK50H9X"
            "UU0PNStTMeDPtdqI+dfHgZcbXgc0ik8jq75+rAx3m5SUhcnXgTPAfdGiPK2br3vM7FwZZSpJBRcz"
            "ftDwJPwwN5u4Yv20rFA0KTEXmXpK8lHgN9Fkpy0X8GvgRFmX9qyCiogg6X1ktZTJBNXIdUzKLwA3"
            "mNkzZQGQVFATmpjZX4BvRBchmk595+U2F36nrLogq+iCXuIa8wDZ1aJ+DS+DLEf4XXc9t+TuqKwa"
            "0aSCglBF13puBh52BvpNFX4I4Shwa35bp8wC3crK0/3rv4H9wLEIhCbsDxRp/pEkST5rZov8v+6p"
            "Obfl/etbJd0X3b8t3pyvE8Vz+6WkmUZd0h5SMUG/3z8o6T/RZe1+zQSf3+J/TdLXRt3er1tfiO6g"
            "DihxnwVJN0i6d4m2AGENhL6UEhyWdG3cHqGRWj8AiE70709KOjpAIGlFgORgFwEPko5I2rfUXKlr"
            "w6aoHc31ZAVZKXDCzObijdlSLin/uaS9ZKV+NwPvHHDKahVeoz0C/NzMHqtD+5yVdkT5aqRNZyTd"
            "LemaYZpUdFeStkj6tKS7JB2XtFCBBbwu6WFJd0raL+mSgtV2aGpHLEkHJL0QMXtW0k2jzHlQpyrv"
            "0XOjpNNR15KVuBw5mPu990StO3dNagnXSXpe0qIzfz4CIRmjgVInbtwkaUPUQCmdAIBzkrYX2td0"
            "GrnADhFgHi/v8b47vYj5K3MBjzlW113CVyYQfjGu/3IerTGNZSlm1pM0Y2azwJ2+i1wENoUQfpwf"
            "UYwLgi+Cl0UnkZPSR3zM6S0YiFqKXSjpSXcBi66BdxQ1fMQ4JumeEnbO+d/OVt0BsW7rweciAeRC"
            "+FXui4vRh4PSjcHx5n5luaA/rhcAcu29WNLLUb+4XIivSLoj320OGWeLpH+UCMCDdQSgqovaXTPr"
            "S7oNuJ2s2dGMb9Q60SbrOHCGrMTjtK9JHwB2+MZue3S0zQQVex3gITPbO+mVoqYA8L9mSSGER5Ik"
            "2RWBoGW0C6OkksnaAlBVPkCHDh0yICwsLNwCPOnC70WNonIgBj1tqXuJ+YCtfrwQ9wkddeAWSj7f"
            "r+UaUOkWPErSvwh8DDgEvOYWkFdLLKX96+WWTfXFUxEI82b2TV9kbweeAN5w/1x8AF4NIYT2/QEl"
            "V0vkl9p8v3A1WVd1RWtEAjwHnAT+BLxrwkq7Wi/Cq3Yu4kynvi4kZtZ3IZ8cAlp/2i1g1Q+m8vOY"
            "6E0VyYD+PMl6WAfW7GQwqh8KA7Js7SLc0voGoGwLqGWFQ1LzcvAyw9BeHava6ghAnjnbAFxYoiVd"
            "7m/BSOqUA64dAGYWzCxN0/RLZM0/ehO6I/MxtgNfNLO0UW9DWoM8wqVpmn57SFFVL0ryDHp6Q6rt"
            "vuW5hlqsCVYnADz8vIjs3OgqsgZQO8lywyvt3z9P1mz1CbJ2+qd8Vzxfh12xNcAyNpJVzF3hzw6y"
            "15xsAS6KgDlP1qf6VbIut6fJOp7PAS/6Tf71exa0kryyv8cxlHg0npBdsAgtABO8XHPEFdG4a0vt"
            "Xx7aUksttdRSSy211FJLLbXU0irTfwG/JlbyM0N/DAAAAABJRU5ErkJggg=="
        ),
        # bilibili  (bilibili-1.png)  3398 bytes PNG → 4532 chars b64
        "bilibili": (
            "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"
        ),
        # weibo  (weibo-1.png)  3417 bytes PNG → 4556 chars b64
        "weibo": (
            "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"
        ),
    }
    _CONTACT_LOGO_CACHE = {}

    @classmethod
    def _contact_logo_pixmap(cls, kind, size, tint):
        """把内联的品牌 logo 剪影按 `tint` 着色成 `size×size` 的 QPixmap。"""
        key = (kind, int(size), tint)
        hit = cls._CONTACT_LOGO_CACHE.get(key)
        if hit is not None:
            return hit
        raw = QByteArray(base64.b64decode(cls._CONTACT_LOGO_B64[kind]))
        img = QImage()
        img.loadFromData(raw, "PNG")
        if img.isNull():
            return None
        # 先按原图长边缩放到目标尺寸（保持比例），再居中贴到 size×size 画布
        img = img.scaled(int(size), int(size),
                         Qt.KeepAspectRatio, Qt.SmoothTransformation)
        pm = QPixmap(int(size), int(size))
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing, True)
        x = (int(size) - img.width()) // 2
        y = (int(size) - img.height()) // 2
        p.drawImage(x, y, img)
        # 关键一步：把颜色**整体替换**为目标色，只保留原图 alpha ——
        # 源 logo 是近白填充，直接画在浅底按钮上会「看不见」。
        p.setCompositionMode(QPainter.CompositionMode_SourceIn)
        p.fillRect(QRect(0, 0, int(size), int(size)), QColor(tint))
        p.end()
        cls._CONTACT_LOGO_CACHE[key] = pm
        return pm

    @classmethod
    def _contact_icon(cls, kind, size=22, tint="#ecedee"):
        """按 `version.CONTACTS` 的 key 生成联系图标（QIcon）。

        - github / bilibili / weibo：用户提供的官方 logo 剪影（内联 base64）着色后出图；
        - mail：仍用 QPainterPath 自绘信封 —— 邮箱没有「官方 logo」，自绘反而是最
          干净的做法（也避免和 Gmail / QQ 邮箱商标混淆）。

        自绘的历史理由仍然成立：用字符图标（"" "✉"）会因字体缺字变方块，且字形
        side bearing 不对称永远不对齐（v1.21.0 播放键同款坑）。
        """
        if kind in cls._CONTACT_LOGO_B64:
            try:
                pm = cls._contact_logo_pixmap(kind, size, tint)
                if pm is not None and not pm.isNull():
                    return QIcon(pm)
            except Exception as e:                       # 兜底：解码失败退回自绘
                applog.log("联系图标加载失败 %s：%s" % (kind, e), "error")
        pm = QPixmap(size, size)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing, True)
        col = QColor(tint)
        s = float(size)
        if kind == "mail":
            # 信封：一个方框 + 一个 V 形折线
            p.setPen(Qt.NoPen); p.setBrush(col)
            p.drawRoundedRect(QRectF(s * 0.08, s * 0.22, s * 0.84, s * 0.58),
                              s * 0.08, s * 0.08)
            pen = QPen(QColor("#18181b")); pen.setWidthF(max(1.4, s * 0.075))
            pen.setJoinStyle(Qt.RoundJoin); p.setPen(pen); p.setBrush(Qt.NoBrush)
            p.drawPolyline(QPolygonF([QPointF(s * 0.14, s * 0.30), QPointF(s * 0.50, s * 0.56),
                                      QPointF(s * 0.86, s * 0.30)]))
        p.end()
        return QIcon(pm)

    def _contact_bar(self):
        """四个联系图标 + 一行说明，居中排一行。"""
        box = QWidget()
        h = QHBoxLayout(box)
        h.setContentsMargins(0, 2, 0, 0)
        h.setSpacing(10)
        lbl = QLabel("联系作者：")
        lbl.setStyleSheet("color:#a1a1aa;font-size:12px;")
        h.addWidget(lbl)
        for kind, name, url in ver.CONTACTS:
            b = QPushButton()
            b.setObjectName("ContactIcon")
            b.setFixedSize(34, 30)
            b.setCursor(Qt.PointingHandCursor)
            b.setIcon(self._contact_icon(kind))
            b.setIconSize(QSize(22, 22))
            # 邮箱显示明文，方便直接抄走；其余显示跳转地址
            shown = ver.CONTACT_MAIL if kind == "mail" else url
            b.setToolTip("%s\n%s" % (name, shown))
            b.clicked.connect(lambda _c, u=url: self._open_contact(u))
            h.addWidget(b)
        mail = QLabel("<a href='mailto:%s' style='color:#66a9ff;text-decoration:none;'>%s</a>"
                      % (ver.CONTACT_MAIL, ver.CONTACT_MAIL))
        mail.setOpenExternalLinks(True)
        mail.setStyleSheet("font-size:12px;")
        mail.setCursor(Qt.PointingHandCursor)
        h.addWidget(mail)
        h.addStretch(1)
        return box

    @staticmethod
    def _open_contact(url):
        """打开外链 —— 失败**只记日志、绝不弹框**（与主窗 open_url 同口径）。"""
        try:
            QDesktopServices.openUrl(QUrl(url))
        except Exception as e:
            applog.log("打开联系链接失败 %s：%s" % (url, e), "error")

    @classmethod
    def _body(cls) -> str:
        lines = []
        lines.append("**%s / %s**" % (ver.APP_NAME, ver.APP_NAME_EN))
        lines.append("")
        # 正文里也要有版本 —— 对话框头部那行只在窗口上，用户复制正文 / 截图时
        # 就丢了版本信息，报 bug 时最常见的就是「你用的哪版」对不上。
        lines.append("版本：`%s`　·　内部构建号 `%s`" % (ver.FULL_VERSION, ver.BUILD))
        lines.append("")
        lines.append("*%s — %s*" % (ver.SLOGAN_CN, ver.SLOGAN_EN))
        lines.append("")
        lines.append("## 这是什么")
        lines.append("")
        lines.append("一个**纯本地**的影视收藏管理桌面软件 —— 不依赖浏览器、不起 Web 服务，"
                     "海报墙、演员关联、批量整理全部在你自己机器上完成。"
                     "设计上借鉴了 Emby 的观影体验与 tinyMediaManager 的本地管理思路，"
                     "但**刮削已阉割**：只读取你已经刮削好的 nfo，不主动联网抓取。")
        lines.append("")
        lines.append("## 功能一览")
        lines.append("")
        for title, desc in cls.SECTIONS:
            lines.append("- **%s**：%s" % (title, desc))
        lines.append("")
        lines.append("## 隐私与联网")
        lines.append("")
        lines.append("- **不联网刮削**：软件本身不会向任何刮削站点发起请求，"
                     "所有资料来自你本地已有的 nfo 文件。")
        lines.append("- **AI 完全本地**：普通算法之外的可选 AI 复核走本机 Ollama（默认端口 11434），"
                     "**全程不出网**；模型没装时自动降级为普通算法。")
        lines.append("- **数据留在本机**：索引是程序目录下 `index_data/media_center.db` 一个 SQLite 文件，"
                     "头像在同目录的图片缓存里；除你手动点「导出」外，任何数据都不会离开这台机器。")
        lines.append("- **AI 收到的内容做过脱敏**：重复检测 / 图像检测送进模型的只有"
                     "体积、时长、画质、槽位这类判定所需的量，**不含盘符、目录名、番号与文件名**。")
        lines.append("")
        lines.append("## 技术栈")
        lines.append("")
        lines.append("- Python 3.13 + PySide6（Qt 6）原生界面，无浏览器内核")
        lines.append("- SQLite 单文件索引；SQL 下推 + 增量渲染支撑 5 万片规模")
        lines.append("- PyInstaller `--onefile --windowed` 打包为**单文件 exe**，免安装、免运行库")
        lines.append("- 首次启动即自动建库，不需要任何配置")
        lines.append("")
        lines.append("## 界面语言")
        lines.append("")
        lines.append("19 种：简体中文（基准）、英语、日语、韩语、西班牙语、印地语、阿拉伯语、"
                     "葡萄牙语、俄语、德语、法语、意大利语、土耳其语、荷兰语、波兰语、"
                     "瑞典语、泰语、越南语、印尼语。在「工具 → 个性化设置 → 外观 → 界面语言」切换，"
                     "**立即生效、无需重启**。")
        lines.append("")
        lines.append("## 使用须知")
        lines.append("")
        lines.append("- 本软件**仅供个人对自己已合法持有的本地媒体文件做整理与浏览**。")
        lines.append("- 软件不提供、不下载、不分发任何影视内容，删除类操作一律由你自己确认后执行。")
        lines.append("- " + ver.LICENSE_NOTE)
        lines.append("- " + ver.COPYRIGHT)
        lines.append("")
        lines.append("## 链接")
        lines.append("")
        lines.append("- 项目主页：<%s>" % ver.REPO_URL)
        lines.append("- 作者主页：<%s>" % ver.AUTHOR_URL)
        lines.append("")
        lines.append("### 联系作者")
        lines.append("")
        # v1.33.0（反馈 4）：正文里也列一遍 —— 图标栏是给「看」的，这里是给「抄」的
        # （用户复制正文 / 截图时链接不会丢）。
        for _kind, _name, _url in ver.CONTACTS:
            if _kind == "mail":
                lines.append("- %s：`%s`" % (_name, ver.CONTACT_MAIL))
            else:
                lines.append("- %s：<%s>" % (_name, _url))
        return "\n".join(lines)

    def showEvent(self, e):
        super().showEvent(e)
        try:
            backdrop.auto_apply(self)
        except Exception:
            pass


def open_url(url: str) -> bool:
    """用系统默认浏览器打开外部链接（v1.28.0 反馈 2 / 3）。

    任何失败都只记一条日志、**绝不弹框报错** —— 用户机器上没装浏览器或关联被改坏时，
    点一下软件不该跳出个错误框。
    """
    if not url:
        return False
    try:
        ok = bool(QDesktopServices.openUrl(QUrl(url)))
    except Exception as e:
        try:
            applog.log(f"打开链接失败：{url}（{e}）")
        except Exception:
            pass
        return False
    try:
        applog.log(f"打开链接：{url}（{'ok' if ok else '系统未接管'}）")
    except Exception:
        pass
    return ok


class LinkFilter(QObject):
    """把「点一下打开外链」挂到任意既有控件上（v1.28.0 反馈 2 / 3）。

    为什么用**事件过滤器**而不是子类化：品牌区是 QWidget、底部是 QStatusBar，
    子类化会改控件类型，而 QSS 里的类型选择器（`QStatusBar{…}`）一旦不命中，
    底部那条背景 / 上边框就会整条消失。过滤器对控件本身零侵入、也不碰任何样式。

    注意：必须有人**持有引用**（本项目里挂成 `self._brand_link` / `self._footer_link`），
    否则 Python 一侧被 GC 后过滤器就失效了。
    """

    def __init__(self, url: str, parent=None):
        super().__init__(parent)
        self.url = url

    def eventFilter(self, obj, ev):
        if (ev.type() == QEvent.MouseButtonPress
                and ev.button() == Qt.LeftButton and self.url):
            open_url(self.url)
            return True                     # 吃掉事件，别再往下传
        return False


class MainWindow(QMainWindow):
    #: v1.44.0：底部临时消息（跨线程安全）
    toast_requested = Signal(str, int)

    def __init__(self, logo_path=None):
        super().__init__()
        self._logo_path = logo_path
        if logo_path and os.path.exists(logo_path):
            self.setWindowIcon(QIcon(logo_path))   # v1.22.0（反馈 3）：logo 作为窗口/任务栏图标
        self.setWindowTitle(f"{ver.APP_NAME}  {ver.FULL_VERSION}")
        # 说明：磨砂是「应用内」实现的（见 veil.py 顶部注释 —— 系统级 Acrylic /
        # Mica 在 Qt 窗口上一律不透出，实测数据记录在那里）。所以这里**不**开
        # WA_TranslucentBackground，窗口保持不透明，可读性可控。
        self._apply_default_geometry()
        self._nav = []
        self._nav_i = -1
        # v2.1.2（反馈 30-1）：**页面滚动位置的记忆**。
        # `_nav` 里存的是构建器闭包（函数不能挂属性），所以位置另存一张表，键是
        # 导航下标；`_shown_nav_i` 是「当前屏幕上这一页对应哪一条」—— 必须单独记，
        # 因为 `_back()` 会**先**把 `_nav_i` 减一再调 `go()`，那时 `_nav_i` 已经指向
        # 上一页了，直接拿它当键会把详情页的位置写进列表页的槽位。
        self._nav_state = {}
        # v2.1.6：**按「页面构建器」记忆滚动位置**（键是构建器身份，不是导航下标）。
        # 为什么必须加这一层：v2.1.2 的 `_nav_state` 只在 `push=False`（前进/后退按钮）
        # 时被读回，而**点侧栏走的是 push=True** —— 于是「滚到 3600 → 点别处 → 点回来」
        # 位置直接归零。真机取证（`LMC_DEBUG_SCROLL=1`）：`SCROLL remember ... 3600`
        # 有记录，`SCROLL restore` 一条都没有，回来时 value 从 60 重新开始。
        # 用户视角就是「向下滚了一段，回来又退回去了」，且 v2.1.2 那次修了等于没修。
        self._scroll_memo = {}
        self._page_builder_key = None
        self._shown_nav_i = -1
        self._backdrop_info = {}
        self._selected_card = None
        self._lib_counts = {}          # 媒体库 -> 影片总数（侧边栏名称后显示，v1.14.0）
        self._settings_dlg = None      # 非模态设置窗口（v1.14.0）
        # v1.24.0（反馈 8/11）：智能推荐缓存 + 侧边栏媒体库圆形进度环
        self._smart_picks = []
        self._smart_algo = None
        self._smart_res = {}
        self._smart_placeholder = None
        self._smart_worker = None
        # v1.34.0（需求 2）：本次临时的引导向量 —— [{"token","weight","dim","key","label"}]。
        # **不落库**，只活在这一次会话里（换一批会沿用，切走别的页再回来也保留）。
        self._smart_guides = []
        # v1.24.1（反馈 3）：当前所在的人物页（演员库 / 导演库）—— 收藏 / 置顶后按它原地重建
        self._people_builder = None
        self._lib_rings = {}
        self._scan_workers = {}
        self._build()
        self._backfill_crew()
        self._refresh_stats()
        self.go(self._view_home)
        self._start_bg_task()
        # v2.2.2：建窗期间**不做** DWM 那一步（要真建 HWND，121ms）—— 交给 showEvent 之后。
        self._apply_appearance(dwm=False)
        # v1.35.0（需求 1）：若用户在「AI引擎设置」开了「自动拉起 Ollama」，
        # 启动后异步尝试拉起本机 Ollama（后台线程，不卡启动；没装则静默失败）。
        QTimer.singleShot(2500, self._maybe_autostart_ollama)

    def _backfill_crew(self):
        """一次性补写 media_people 关联（演员 + 导演）。

        v1.11.0：旧版索引只有 Actor 关联（真机库 Director 关联实测 0 条），
        影片卡的「导演」小字因此永远为空。这里读 nfo 重新解析并补齐；
        scanner.backfill_people_links 幂等（内容一致即跳过写库），可安全反复调用。
        """
        try:
            if db.count_people_links("Director") > 0 or db.count_people_links() == 0:
                return
            stats = scanner_mod.backfill_people_links()
            if stats.get("media"):
                print("[crew] 演职员关联回填：%s" % stats)
        except Exception as e:
            print("[crew] 演职员关联回填失败：%s" % e)

    def _maybe_autostart_ollama(self):
        """v1.35.0（需求 1）：若「AI引擎设置」开了自动拉起，启动后异步拉起本机 Ollama。

        后台线程跑 ``recommend.launch_ollama()``，避免阻塞 UI；没装 Ollama 时
        该函数返回 ``ok=False`` 但不会抛异常，这里只记日志、不弹框、不降级体验。
        """
        try:
            auto = bool(cfg.get_settings().recommend.get("auto_start_ollama"))
        except Exception:
            auto = False
        if not auto:
            return

        def _run():
            try:
                ok, msg = rec_mod.launch_ollama()
                applog.log(f"[Ollama 自动拉起] ok={ok} {msg}")
            except Exception as e:
                applog.log(f"[Ollama 自动拉起] 异常：{type(e).__name__}: {e}", "error")

        import threading
        t = threading.Thread(target=_run, daemon=True)
        t.start()

    def _apply_appearance(self, dwm=True):
        """重载样式表 + 应用/关闭系统模糊（磨砂玻璃）。

        v2.2.2（0163 路线 2）：`dwm=False` 时**跳过** `backdrop.apply_plain_dark`。
        那一步会强制 `winId()` 真建 HWND（实测 **121ms**），而 `__init__` 里做它纯属白花：
        `showEvent` 里已经排了一次 `_apply_appearance`，窗口映射之后再设 DWM 属性效果一样、
        而且更保险（圆角/深色标题栏在 HWND 真实存在后才生效）。
        """

        s = cfg.get_settings()
        load_style(QApplication.instance() or QApplication([]), s.appearance)
        # v1.25.0（反馈 5）：换了高亮色之后，当前已选中卡片的外发光也要立刻跟着换
        # （否则要取消选中再重新点一下才变色）。
        sel = getattr(self, "_selected_card", None)
        if sel is not None:
            self._apply_card_glow(sel)
        self._apply_veil(s.appearance)
        self._apply_opacity()
        if not dwm:
            # 建窗期间跳过（见 docstring）；showEvent 里那次会把 `_backdrop_done` 置真。
            return self._backdrop_info
        if os.environ.get("LMC_NO_BACKDROP") == "1":
            self._backdrop_info = {"ok": False, "method": "none", "detail": "disabled"}
            return self._backdrop_info
        # ★ v1.43.2（反馈 2「查明变黑原因」）：主窗口**不再启用系统级 backdrop**。
        #   根因见 `backdrop.apply_plain_dark()` 的注释：Win11 Mica/Acrylic 由 DWM
        #   在窗口背后合成、并作用于 Qt 不绘制的边框区；窗口失活时切成近黑配色，
        #   底部就会出现一条黑带（点「在资源管理器中显示」后尤其明显）。
        #   而 `veil.py` 的实测早就证明系统级模糊在 Qt 窗口上透不出来 —— 零收益。
        #   ⇒ 保留深色标题栏 + 圆角，清掉所有系统背景材质；磨砂仍由 veil 自绘。
        try:
            self._backdrop_info = backdrop.apply_plain_dark(self)
        except Exception as e:
            self._backdrop_info = {"ok": False, "method": "none", "detail": str(e)}
        return self._backdrop_info

    def _apply_veil(self, appearance):
        """把外观设置灌进磨砂底衬：经典暗色 → 纯色；磨砂玻璃 → 模糊底图 + 压暗。"""
        v = getattr(self, "veil", None)
        if v is None:
            return
        glass = appearance.get("mode", "磨砂玻璃") == "磨砂玻璃"
        scrim, _panel = cfg.appearance_alphas(appearance)
        v.veil.set_enabled(glass)
        v.veil.set_scrim(scrim)
        v.update()

    def set_backdrop(self, path):
        """设置磨砂底衬的背景图（剧照 / 演员照）。传 None 回到兜底底图。"""
        v = getattr(self, "veil", None)
        if v is None:
            return
        try:
            v.set_source(path)
        except Exception:
            pass

    def _apply_opacity(self):
        """整窗透明度（0.2~1.0，1=不透明），由设置驱动；让窗口透出桌面。"""
        op = cfg.get_settings().window_opacity
        try:
            self.setWindowOpacity(max(0.2, min(1.0, float(op))))
        except Exception:
            pass

    def showEvent(self, e):
        super().showEvent(e)
        if not getattr(self, "_backdrop_done", False):
            self._backdrop_done = True
            QTimer.singleShot(0, self._apply_appearance)

    # ---------- v2.1.9（反馈 2）：封面预载入 ----------
    def schedule_prefetch_covers(self, delay_ms=900):
        """把「封面预载入」排到主窗完全露出来之后（不占启动时间）。

        用一个 parent=self 的单次 `QTimer`（窗口关了就不会再触发；也避免
        `QTimer.singleShot` 的 lambda 被 GC 后静默失效）。
        """
        try:
            t = getattr(self, "_cover_prefetch_timer", None)
            if t is None:
                t = QTimer(self)
                t.setSingleShot(True)
                t.timeout.connect(self.prefetch_wall_covers)
                self._cover_prefetch_timer = t
            t.start(max(200, int(delay_ms)))
        except Exception as e:
            try:
                applog.log("[预载入] 排程失败（忽略）：%s" % e)
            except Exception:
                pass

    # ---------- v2.2.1（反馈 2）：每小时查一次新版本 ----------
    def schedule_update_check(self, interval_ms=3600000):
        """启动查一次 + 每小时后台查一次 GitHub 发行版（`zouzuo1994321/LumaCrate`）。

        三条铁律都落在 `update_check` 里，这里只负责「到点了踢一脚」：
        · **主线程永不联网** —— 联网只在模块内的 daemon 线程，定时器本身不做 I/O；
        · **失败静默** —— 连不上是常态，不弹框、不刷日志；关于页打开时若拿不到，
          只显示「暂时连不上 GitHub」；
        · **必须带缓存** —— 成功 1 小时 / 失败 30 分钟，`refresh_async` 自己按挂钟判断，
          所以这里即使被误触发也不会真的去打 API。

        结论只更新模块级缓存 + 推一个 Qt 信号；关于页读缓存渲染，不参与任何请求。
        """
        try:
            upd.prime_async(ver.VERSION)
            t = getattr(self, "_update_timer", None)
            if t is None:
                t = QTimer(self)
                t.timeout.connect(lambda: upd.refresh_async(ver.VERSION))
                self._update_timer = t
            t.start(max(60000, int(interval_ms)))
            applog.log("[版本检测] 已排程：启动查一次，之后每 %d 分钟一次"
                       % max(1, int(interval_ms) // 60000))
        except Exception as e:
            try:
                applog.log("[版本检测] 排程失败（忽略）：%s" % e)
            except Exception:
                pass

    def prefetch_wall_covers(self, per=None):
        """把「全部 / 最近播放 / 我的收藏 / 各媒体库」的**首屏封面**解码进 `_COVER_CACHE`。

        v2.2.2（0163）：整个实现搬到 `preload.py`，因为预载入必须能在 `MainWindow`
        **建出来之前**就开始（见那个模块顶部的实测数据：冷读 22~29 张/秒、加线程没用）。
        这里保留同名方法只作为「外部触发点」（扫描完 / 改完媒体库 / 启动 900ms 后），
        真正干活的是 `preload.start(force=True)`：它会重算计划，**已缓存的跳过**，
        所以重复调用不会重复解码。
        """
        try:
            import preload as preload_mod
            preload_mod.start(force=True)
            _p = preload_mod.progress()
            applog.log("[预载入] 重排：%d/%d 张已就绪（%d 个页面）"
                       % (_p["done"], _p["total"], _p["pages"]))
        except Exception as e:
            try:
                applog.log("[预载入] 失败（忽略）：%s" % e)
            except Exception:
                pass

    # ---------- v2.1.8（反馈 6）：启动画面期间预渲染首屏 ----------
    def _prime_first_screen(self, widget):
        """把新页的**第一批卡片**在切页那个事件里就建好（v2.1.8 反馈 6）。

        网格的首批卡是 `QTimer.singleShot(0, _pump)` 排进事件循环的：页面先以
        「空白网格」上屏、停一下、卡片再跳出来 —— 这就是反馈里「全部 / 媒体库
        首屏有展示延迟」。这里在 `go()` 里同步补一批，全程不让出事件循环，
        Qt 也就没有机会把那一帧空页面画出来，切过去直接是满的。

        只补一批（`_pump` 自己按「够一屏」判断要不要继续），幂等。
        虚拟化网格（「全部」/ 媒体库 / 演员库这些墙页走的正是它）只要滚动区已经挂上，
        就直接算一轮窗口 —— 探针实测挂好之后窗口是 54 张卡、耗时个位数毫秒。
        """
        grid = getattr(widget, "lazy_grid", None)
        if grid is None and widget is not None:
            # 「全部」/ 媒体库这几种墙页返回的是**外层容器**（里面还有筛选条 + 滚动区），
            # `lazy_grid` 挂在内层 —— 真机探针第一版就是在这里拿到 None 而空转。
            found = widget.findChildren(LazyGrid)
            grid = found[0] if found else None
        if grid is None or getattr(grid, "_lmc_primed", False):
            return
        grid._lmc_primed = True
        try:
            if getattr(grid, "_virtual", False):
                # 没有滚动区就没法算窗口（范围全是 0），交给它自己的排队逻辑
                if getattr(grid, "_viewport", None) is not None:
                    grid._render()
            else:
                grid._pump()
        except Exception as e:
            try:
                applog.log("首屏预填充失败（忽略）：%s" % e)
            except Exception:
                pass

    def prewarm_first_screen(self, rounds=2, budget_ms=2000):
        """在启动画面还盖着窗口的时候，把当前页（首屏）的卡片真正建出来。

        为什么需要这么做（用户原话：「启动后 全部 和 媒体库 的首屏会有展示延迟，
        尝试在启动 logo 的时候预渲染首屏，做到无感加载」）：

        卡片首批渲染是 `QTimer.singleShot(0, self._render)` 排进事件循环的，而
        `main.py` 是 `win.show()` 之后**立刻** `fade_out(420ms)`。淡出动画的每一帧
        都要事件循环，可 `_render()` 第一次要跑 SQL + 建 40~50 张卡（4.9 万片真机
        实测 300~600ms），把事件循环整段占死 → 淡出卡在某一帧、窗口先露出来，
        用户看到的就是「首屏先是空的、等一下才刷出来」。

        这里把同一件事提到启动画面**完全不透明**的时候做，分两段：

        ① 当前页挂着网格就同步跑一两轮 `_render()` / `_pump()`（最确定的一条路）；
        ② 然后把事件队列排空 —— 启动页不一定有网格（默认是「首页」的轨道列表），
           它的首次填充、滚动条挂载、换页留下的 `deleteLater` 同样排在队列里。
           排到连续两趟都只花 <3ms 才算空，不白等预算。

        淡出开始时首屏已经画好，用户看到的是「logo 一淡，片子就在那儿」。

        返回做过的轮数（网格轮 + 队列趟；0 = 队列一开始就是空的）。
        """
        grid_rounds = 0
        drained = 0
        t0 = time.monotonic()
        try:
            app = QApplication.instance()
            if app is None:
                return 0
            # ① 当前页挂着网格（「全部」/ 媒体库 / 演员库…）时，同步画两轮最确定。
            page = self.stack.currentWidget()
            grid = getattr(page, "lazy_grid", None)
            if grid is None and page is not None:
                found = page.findChildren(LazyGrid)
                grid = found[0] if found else None
            if grid is not None:
                for _ in range(max(1, int(rounds))):
                    app.processEvents()      # 布局 / 尺寸 / attach_scroll 先落地
                    if grid._virtual:
                        grid._render()
                    else:
                        grid._pump()
                    app.processEvents()      # 把这一批真正画一帧
                    grid_rounds += 1
                    if (time.monotonic() - t0) * 1000.0 > budget_ms:
                        break
            # ② 再把事件队列**排空**。首屏还有别的东西同样是排队的（首页轨道的首次
            #    填充、滚动条挂载、换页留下的 deleteLater）—— 当年卡片就是在这一步
            #    跟淡出动画抢循环的。这一段对「启动页没有网格」的情形同样有效：
            #    连续两趟都只花 <3ms 就算排空了，不会白等满预算。
            idle = 0
            while drained < 400 and (time.monotonic() - t0) * 1000.0 < budget_ms:
                p0 = time.monotonic()
                app.processEvents()
                dt = (time.monotonic() - p0) * 1000.0
                drained += 1
                if dt < 3.0:
                    idle += 1
                    if idle >= 2:
                        break
                else:
                    idle = 0
            applog.log("[预渲染] 首屏 网格 %d 轮 / 队列 %d 趟 %.0f ms"
                       % (grid_rounds, drained, (time.monotonic() - t0) * 1000.0))
        except Exception as e:
            # 预渲染只是「提前做同一件事」，任何异常都不该影响启动
            try:
                applog.log("[预渲染] 首屏失败（忽略）：%s" % e)
            except Exception:
                pass
        return grid_rounds + drained

    def _apply_default_geometry(self):
        """默认 1920×1080，并按可用屏幕钳制 + 居中。"""
        w, h = 1920, 1080
        screen = QGuiApplication.primaryScreen()
        if screen is not None:
            avail = screen.availableGeometry()
            w = min(w, avail.width())
            h = min(h, avail.height())
            self.resize(w, h)
            # v1.46.3（需求 2）：默认 1920×1080，最小 1680×960；
            # 屏幕装不下时按可用区域钳制，避免窗口大于桌面。
            self.setMinimumSize(min(1680, avail.width()), min(960, avail.height()))
            self.move(avail.x() + max(0, (avail.width() - w) // 2),
                      avail.y() + max(0, (avail.height() - h) // 2))
        else:
            self.resize(w, h)
            self.setMinimumSize(1680, 960)

    # ---------- 构建 ----------
    def _build(self):
        central = veil_mod.VeilWidget()          # 自绘磨砂底衬
        self.veil = central
        self.setCentralWidget(central)
        h = QHBoxLayout(central); h.setContentsMargins(0, 0, 0, 0); h.setSpacing(0)
        self.h_layout = h

        self._lib_counts = db.library_counts()   # 侧边栏库名后要显示总数（一次分组统计）
        self.sidebar = self._build_sidebar()
        h.addWidget(self.sidebar)

        right = QVBoxLayout(); right.setContentsMargins(0, 0, 0, 0); right.setSpacing(0)
        right.addWidget(self._topbar())
        self.stack = QStackedWidget()
        right.addWidget(self.stack, 1)
        h.addLayout(right, 1)
        # v1.26.0（反馈 2）：用户要求把开源声明也放到最底部，且要**跟在 Copyright 之后**。
        # v1.28.0（反馈 3）：**整条状态栏可点** → 打开作者 GitHub 主页。
        # 文字是 showMessage 写的普通文本、本身不可点，所以挂事件过滤器接管鼠标；
        # 样式（背景 / 上边框）完全不动，悬停时靠 style.qss 的 QStatusBar:hover 提亮一点。
        sb = self.statusBar()
        sb.setCursor(Qt.PointingHandCursor)
        sb.setToolTip(f"点击访问作者 GitHub 主页\n{ver.AUTHOR_URL}")
        self._footer_link = LinkFilter(ver.AUTHOR_URL, self)   # 留着引用，否则会被 GC
        sb.installEventFilter(self._footer_link)
        # ★ v1.44.0（用户拍板：左下常驻 + 右下临时消息加超时）：
        #   上一版把版权放到**右下**常驻，是为避开 showMessage 的覆盖；用户要求
        #   版权回**左下**、临时消息放**右下**并自动消失。做法：**彻底不用
        #   showMessage**，改成两个常驻 QLabel：
        #     · `_footer_lbl`（stretch=1、左对齐）→ 占满左侧，版权永远在最左；
        #     · `_toast_lbl`（右对齐）→ `_toast()` 写入，QTimer 到点清空。
        #   这样任何操作都顶不掉版权，也不必去给 13 处调用逐个改超时。
        self._footer_lbl = QLabel(
            f"{ver.FULL_VERSION}　|　{ver.COPYRIGHT}　|　{ver.LICENSE_NOTE}")
        self._footer_lbl.setObjectName("FooterNote")
        self._footer_lbl.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self._footer_lbl.setCursor(Qt.PointingHandCursor)
        self._footer_lbl.setToolTip(f"点击访问作者 GitHub 主页\n{ver.AUTHOR_URL}")
        self._footer_lbl.installEventFilter(self._footer_link)
        sb.addPermanentWidget(self._footer_lbl, 1)     # stretch=1 → 左侧铺满、文字靠左

        self._toast_lbl = QLabel("", self)
        self._toast_lbl.setObjectName("ToastNote")
        self._toast_lbl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self._toast_lbl.setVisible(False)
        sb.addPermanentWidget(self._toast_lbl, 0)      # 固定在右下

        # ★ v1.46.13（反馈 3）：底部「扫描情况」的文字行，平时隐藏。
        #   进度条**不再另起一条** —— 用户截图标红的就是右边那条 BusyBar，要求「在进度条
        #   显示扫描进度」。所以扫描期间由扫描**独占**这条条子（见 _scan_own_busy）：
        #   否则影片墙的「载入中 / 缓存中」会和扫描百分比互相覆盖、数字来回跳。
        self._scan_lbl = QLabel("", self)
        self._scan_lbl.setObjectName("ScanNote")
        self._scan_lbl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self._scan_lbl.setVisible(False)
        self._scan_lbl.setToolTip("扫描进度")
        sb.addPermanentWidget(self._scan_lbl, 0)

        # v1.46.4（反馈 1）：信息栏右侧**常驻**灰色进度条；有载入/缓存时高亮
        self._busy_bar = QProgressBar()
        self._busy_bar.setObjectName("BusyBar")
        self._busy_bar.setTextVisible(False)
        self._busy_bar.setFixedSize(110, 6)
        self._busy_bar.setRange(0, 1)
        self._busy_bar.setValue(0)
        self._busy_bar.setProperty("busy", False)
        self._busy_bar.setToolTip("载入 / 缓存进度（空闲时为空槽）")
        sb.addPermanentWidget(self._busy_bar, 0)
        BUSY.changed.connect(self._on_busy)
        self._busy_bus_on = True   # 与上一行成对；扫描期间会临时断开，见 _scan_own_busy
        # v1.46.8：记录「高亮点亮时刻」，用于最短可见时长（否则一闪而过看不见）
        self._busy_on_at = 0.0
        self._busy_idle_timer = QTimer(self)
        self._busy_idle_timer.setSingleShot(True)
        self._busy_idle_timer.timeout.connect(lambda: self._on_busy(None, ""))



        self._toast_timer = QTimer(self)
        self._toast_timer.setSingleShot(True)
        # v2.1.1：走 force=False —— 只清「已经到期」的那条（见 _show_toast 的注释）
        self._toast_timer.timeout.connect(lambda: self._clear_toast(force=False))
        self._toast_deadline = 0.0
        self.toast_requested.connect(self._show_toast)  # 跨线程发信号 → 自动排队回主线程

    # ---------- 状态栏进度条（v1.46.4）----------
    def _on_busy(self, progress, text=""):
        """None=空闲；-1=不确定进度（高亮循环）；0..100=确定进度。"""
        bar = getattr(self, "_busy_bar", None)
        if bar is None:
            return
        try:
            if progress is None:
                # v1.46.8（反馈）：**最短可见时长**。
                # 虚拟网格建一屏卡（40~54 张）只要几毫秒，`set_busy(-1)` 后紧跟
                # `set_busy(None)` → 朱红还没绘制出来就被回落成空槽，用户看到
                # 的永远是「空槽」，就会认为「载入/缓存高亮没了」。点亮不足
                # BUSY_MIN_MS 时推迟回落（定时器到点会再进本函数，那时已够时长）。
                if self._busy_on_at:
                    left = BUSY_MIN_MS - int((time.monotonic() - self._busy_on_at) * 1000)
                    if left > 0:
                        self._busy_idle_timer.start(left)
                        return
                self._busy_on_at = 0.0
                bar.setRange(0, 1)
                bar.setValue(0)
                bar.setToolTip("载入 / 缓存进度（空闲时为空槽）")
                active = False
            elif isinstance(progress, (int, float)) and progress < 0:
                bar.setRange(0, 0)          # 不确定态：Qt 自己画循环块
                bar.setToolTip(text or "载入 / 缓存中…")
                active = True
            else:
                pct = max(0, min(100, int(progress)))
                bar.setRange(0, 100)
                bar.setValue(pct)
                bar.setToolTip("%s %d%%" % (text or "载入 / 缓存中", pct))
                active = True
            if active and not self._busy_on_at:
                self._busy_on_at = time.monotonic()
            if bool(bar.property("busy")) != active:
                bar.setProperty("busy", active)
                bar.style().unpolish(bar)
                bar.style().polish(bar)
            # v1.46.8（反馈，**这是「高亮没了」的第二层根因**）：
            # `update()` 只是往事件队列里排一个重绘请求，要等事件循环回来才画。
            # 而 `LazyGrid._render()` 紧接着就**同步查库**（真库 4.8 万片时实测 >1s），
            # 期间事件循环被完全卡住 → 进度条的高亮根本没机会画出来；等查完再画时，
            # 已经 `set_busy(None)` 回落成空槽了。用户看到的就是「只会显示空槽」。
            # `repaint()` 同步绘制，只刷 110×6 这个小控件（微秒级），代价可忽略，
            # 而且能保证「点亮」在阻塞开始之前就已经落在屏幕上。
            try:
                bar.repaint()
            except Exception:
                bar.update()
            if active:
                # 兜底：1.5s 没有后续更新就自动回落，避免高亮卡住
                self._busy_idle_timer.start(1500)
            else:
                self._busy_idle_timer.stop()
        except Exception:
            pass

    def busy(self, progress=None, text=""):
        set_busy(progress, text)

    # ---------- 底部「扫描情况」（v1.46.13 反馈 3）----------
    # 状态栏右起：扫描文字 | 载入/缓存条（扫描时改由扫描驱动）
    SCAN_TEXT_MAX_W = 520        # 文字的像素上限 —— 超了从中间省略（别把左侧版权挤走）

    def _scan_own_busy(self, on):
        """扫描期间让扫描**独占**底部那条进度条（BusyBus 的其他上报一律不接）。

        不独占会怎样：扫描每 0.25s 报一次百分比，而影片墙每约 2.5s 就地刷新一窗卡时会
        `set_busy(-1,"缓存中")` → 条子在「43%」和「循环块」之间来回跳，看着像坏了。
        """
        on = bool(on)
        if on == getattr(self, "_scan_busy_owned", False):
            return
        self._scan_busy_owned = on
        connected = getattr(self, "_busy_bus_on", False)
        try:
            if on and connected:
                BUSY.changed.disconnect(self._on_busy)
                self._busy_bus_on = False
            elif (not on) and not connected:
                BUSY.changed.connect(self._on_busy)
                self._busy_bus_on = True
        except (RuntimeError, TypeError):
            pass

    def _scan_begin(self, name, n_paths=0, mode_text=""):
        """扫描开始：点亮底部文字 + 把进度条交给扫描（先不定长，等总数回来再转定量）。"""
        lbl = getattr(self, "_scan_lbl", None)
        if lbl is None:
            return
        self._scan_name = name or ""
        self._scan_mode_text = mode_text or ""
        tip = f"扫描「{name}」" if name else "扫描"
        if mode_text:
            tip += f" · {mode_text}"
        if n_paths:
            tip += f" · 共 {n_paths} 个路径"
        self._set_scan_text(tip)
        lbl.setToolTip(tip)
        lbl.setVisible(True)
        self._scan_own_busy(True)
        self._on_busy(-1, "扫描中")

    def _set_scan_text(self, text):
        lbl = getattr(self, "_scan_lbl", None)
        if lbl is None:
            return
        text = str(text or "")
        try:
            text = lbl.fontMetrics().elidedText(text, Qt.ElideMiddle, self.SCAN_TEXT_MAX_W)
        except Exception:
            pass
        lbl.setText(text)

    def _on_scan_tick(self, name, done, total, msg):
        """扫描进度 → 侧栏库名圆环的百分比 + 底部状态栏（文字 + 进度条）。"""
        done, total = int(done or 0), int(total or 0)
        pct = max(0, min(100, int(100 * done / total))) if total > 0 else 0
        if name:
            self._lib_ring(name, True, pct, msg or f"正在扫描「{name}」…")
        lbl = getattr(self, "_scan_lbl", None)
        if lbl is None:
            return
        if total > 0:
            self._on_busy(pct, "扫描")
        else:
            self._on_busy(-1, "扫描中")     # 还没有分母（统计文件数阶段）→ 循环块
        if msg:
            self._set_scan_text(msg)
        mode = getattr(self, "_scan_mode_text", "")
        head = (f"扫描「{name}」" if name else "扫描") + (f" · {mode}" if mode else "")
        lbl.setToolTip(head + (f"\n{pct}%（{done:,}/{total:,}）" if total > 0 else ""))
        lbl.setVisible(True)

    def _scan_end(self):
        """扫描结束（含出错 / 用户中途关窗）：收回文字，进度条还给 BusyBus。"""
        lbl = getattr(self, "_scan_lbl", None)
        if lbl is not None:
            try:
                lbl.setVisible(False)
            except RuntimeError:
                lbl = None
        if getattr(self, "_scan_busy_owned", False):
            self._scan_own_busy(False)
            self._on_busy(None, "")

    def _on_scan_msg(self, m):
        """扫描器的逐条文字消息：正常条目已由底部状态栏承载，这里只弹「异常 / 回退」提示。"""
        m = str(m or "")
        if m.startswith("["):
            self._toast(m)


    # ---------- 底部临时消息（v1.44.0）----------
    def _toast(self, msg: str, ms: int = 4000):
        """右下角临时消息（**永不覆盖左下版权**，到点自动清空）。

        走信号投递：扫描/刮削的进度回调来自工作线程，直接碰控件会崩；
        Signal 的 AutoConnection 会自动排队到主线程执行。
        """
        try:
            self.toast_requested.emit(str(msg or ""), int(ms))
        except Exception:
            pass

    def _show_toast(self, msg: str, ms: int):
        try:
            if not msg:
                self._clear_toast()
                return
            self._toast_lbl.setText(msg)
            self._toast_lbl.setVisible(True)
            life = max(800, int(ms))
            # v2.1.1：记下「这条应该什么时候下线」。单发定时器的 timeout **一旦进了事件
            # 队列就撤不回来** —— `start()` 只能改下一次，已经排队的旧 timeout 照样会投递：
            #   · 上一条 toast 的 timeout 还没被处理（主线程正忙于扫描/建卡）时又弹新的；
            #   · 或者窗口首次 show 后那次 `processEvents()` 一跑就是几百毫秒。
            # 两种情况下，旧 timeout 都会把**刚弹出来的新消息**立刻抹掉，观感是
            # 「消息闪一下就没了」。所以清空要按「到期时间」判，见 `_clear_toast`。
            self._toast_deadline = time.monotonic() + life / 1000.0
            self._toast_timer.start(life)
        except Exception:
            pass

    def _clear_toast(self, force: bool = True):
        """清空右下临时消息。`force=False` 时只清**已经到期**的那条。"""
        try:
            if not force:
                left = getattr(self, "_toast_deadline", 0.0) - time.monotonic()
                if left > 0.05:
                    # 还没到期：说明这是**上一条**留下的陈旧 timeout → 重新武装，
                    # 否则单发定时器已经用掉，这条消息会永远留在状态栏上。
                    self._toast_timer.start(int(left * 1000))
                    return
            self._toast_lbl.setText("")
            self._toast_lbl.setVisible(False)
        except Exception:
            pass

    def _build_sidebar(self):
        side = QFrame(); side.setObjectName("Sidebar"); side.setFixedWidth(186)
        sv = QVBoxLayout(side); sv.setContentsMargins(8, 12, 8, 10); sv.setSpacing(2)
        sv.addWidget(self._brand())
        s = cfg.get_settings()
        builders = self._nav_builders()
        last_group = None
        for item in s.nav:
            if not item.get("visible", True):
                continue
            group = item.get("group", "")
            if group and group != last_group:
                sv.addWidget(self._section(group))
                last_group = group
            # v1.32.0（反馈 3）：`item["label"]` 是**导航身份**（配置里的真源、用于排序与显隐），
            # 显示时才过 i18n —— 否则配置里会存进外语词、老用户升级后导航就串了。
            sv.addWidget(self._nav_btn(i18n.tr(item["label"]), builders[item["key"]]))
        # 媒体库：**只有一个分组**（v1.12.0 合并了旧版的「媒体库/分类」与「命名媒体库」两套），
        # 全部由用户自己命名；右键 编辑 / 重命名 / 扫描 / 删除。
        sv.addWidget(self._section("媒体库"))
        self._lib_btns = {}
        # 注：库名是用户自己起的（身份），**不翻译**；这里只翻「媒体库」这个分组标题。
        self._lib_rings = {}       # v1.24.0（反馈 11）：库名旁的圆形扫描进度环
        for lib in s.libraries:
            btn = self._lib_btn(lib)
            self._lib_btns[lib["name"]] = btn
            sv.addWidget(self._lib_row(lib["name"], btn))
        # 没有内置库，所以「新建」入口必须在侧边栏就够得着（设置页里也有一份）
        new_btn = self._nav_btn(i18n.tr(self._NEW_LIB_TEXT), self._new_library)
        new_btn.setObjectName("NavDim")
        sv.addWidget(new_btn)
        sv.addItem(QSpacerItem(10, 10, QSizePolicy.Minimum, QSizePolicy.Expanding))
        # —— 数据统计（v1.27.0 反馈 2：用户要求「统计信息上移」）——
        # 原来是 4 行光秃秃贴在侧栏最底；现在加一条「数据统计」小标题、正文压成 2 行，
        # 把下面的位置让给新增的「实时状态」面板。原来那句内联 setStyleSheet 挪进
        # style.qss 的 QLabel#SideStats —— 内联样式会和 QSS 抢优先级，也不方便跟主题。
        # v1.28.0（反馈 1）：「数据统计」/「实时状态」两块可在「设置 → 外观」里关掉。
        # 关掉是**整块不建**（不是 hide()）—— 侧栏高度自动收回，不会留一条空白间距；
        # 「实时状态」关掉时连采集线程都不会起（shared_worker 只在有面板订阅时才创建）。
        ap = s.appearance
        if ap.get("show_stats", True):
            sv.addWidget(self._section("数据统计"))
            self.stat_label = QLabel("—")
            self.stat_label.setObjectName("SideStats")
            sv.addWidget(self.stat_label)
        else:
            # 关掉时仍保留一个**已隐藏**的占位标签：`_refresh_stats()` 等多处会直接
            # setText，留个不显示的占位比到处写 None 判断安全（它不进布局，永不显示）。
            self.stat_label = QLabel("—")
            self.stat_label.setObjectName("SideStats")
            self.stat_label.hide()
        if ap.get("show_sysmon", True):
            # —— 实时状态（v1.27.0 反馈 2 新增）——
            # CPU / 内存 / GPU 三条横条 +「网络 · Ollama」+「当前模型」。采样全在工作线程里
            # 跑（nvidia-smi 要起进程、Ollama 探测有 0.4s 超时），详见 src/sysmon.py。
            # 环境变量 LMC_NO_SYSMON=1 也可整个关掉。
            sv.addWidget(self._section("实时状态"))
            self.sysmon = sysmon.SysMonitorPanel()
            sv.addWidget(self.sysmon)
        else:
            self.sysmon = None
        return side

    def _lib_row(self, name, btn):
        """媒体库行 = 按钮 + 右侧圆形进度环（扫描中才出现，v1.24.0 反馈 11）。

        做成**独立一行**而不是把环当成按钮的子控件：库名后面本来就跟了「（12345）」，
        叠在按钮右侧会盖住数字。
        """
        row = QWidget()
        h = QHBoxLayout(row)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(4)
        h.addWidget(btn, 1)
        ring = ScanRing(row)
        self._lib_rings[name] = ring
        h.addWidget(ring, 0, Qt.AlignVCenter)
        return row

    def _lib_ring(self, name, busy, pct=0, tip=""):
        ring = getattr(self, "_lib_rings", {}).get(name)
        if ring is not None:
            ring.set_state(busy, pct, tip)

    def _lib_btn(self, lib):
        # 名称后显示该媒体库的影片总数（v1.14.0 反馈 2）。计数来自一次 GROUP BY 查询，
        # 不做逐个库 COUNT。
        name = lib["name"]
        n = self._lib_counts.get(name)
        b = QPushButton(f"{name}（{n}）" if n is not None else name)
        b.setObjectName("Nav")
        b.setToolTip(f"{name}：{n if n is not None else '—'} 部影片（右键可扫描 / 编辑 / 重命名 / 删除）")
        b.setCursor(Qt.PointingHandCursor)
        b.clicked.connect(lambda: self.go(lambda: self._lib_view(lib)))
        b.setContextMenuPolicy(Qt.CustomContextMenu)
        b.customContextMenuRequested.connect(
            lambda pos, L=lib, B=b: self._lib_menu(L, B, pos))
        return b

    def _lib_menu(self, lib, btn, pos):
        menu = uiwin.menu(self)
        act_edit = menu.addAction("编辑")
        act_rename = menu.addAction("重命名")
        scan_menu = uiwin.bare(menu.addMenu("扫描"))
        a_new = scan_menu.addAction("扫描新添加和修改的")
        a_fill = scan_menu.addAction("扫描全部补充缺失")
        a_over = scan_menu.addAction("扫描全部并覆盖")
        a_purge = scan_menu.addAction("扫描并删除失效的")
        menu.addSeparator()
        act_del = menu.addAction("删除")
        act_edit.triggered.connect(lambda: self._edit_library(lib))
        act_rename.triggered.connect(lambda: self._rename_library(lib))
        a_new.triggered.connect(lambda: self._scan_library_cat(lib, "new"))
        a_fill.triggered.connect(lambda: self._scan_library_cat(lib, "fill"))
        a_over.triggered.connect(lambda: self._scan_library_cat(lib, "overwrite"))
        a_purge.triggered.connect(lambda: self._purge_library(lib))
        act_del.triggered.connect(lambda: self._delete_library(lib))
        menu.exec(btn.mapToGlobal(pos))

    def _delete_library(self, lib):
        dlg = DeleteLibraryDialog(self, lib)
        if dlg.exec() != QDialog.Accepted:
            return
        res = dlg.result_data()
        name = lib["name"]
        removed = 0
        if res.get("delete_media"):
            removed = db.delete_library(name)
        cfg.get_settings().remove_library(name)
        self._apply_settings()
        self.go(self._view_home)
        QMessageBox.information(
            self, "已删除",
            f"媒体库「{name}」已删除。"
            + (f"\n同时清理了 {removed} 条媒体索引记录。" if removed else "")
            + "\n磁盘上的文件未做任何改动。")

    def _new_library(self):
        """新建媒体库：名称 / 类型 / 文件夹全部由用户自己填（软件不再自带任何库）。"""
        _SD, LibraryEditDialog = _ui_settings()
        dlg = LibraryEditDialog(self, {"name": "", "kind": "混合", "paths": []},
                                title="新建媒体库")
        if dlg.exec() != QDialog.Accepted:
            return
        name, kind, paths = dlg.result_data()
        if not name:
            QMessageBox.warning(self, "提示", "请填写媒体库名称。")
            return
        s = cfg.get_settings()
        if s.library(name):
            QMessageBox.warning(self, "提示", f"已存在名为「{name}」的媒体库，请换个名字。")
            return
        s.add_library(name, kind, paths)
        self._apply_settings()
        lib = s.library(name)
        if lib:
            self.go(lambda: self._lib_view(lib))
        tip = ("右键该库 → 扫描，即可索引其中的影片。" if paths
               else "右键该库 → 编辑，可添加媒体文件夹后再扫描。")
        QMessageBox.information(self, "已创建", f"媒体库「{name}」已创建。\n{tip}")

    def _edit_library(self, lib):
        _SD, LibraryEditDialog = _ui_settings()
        dlg = LibraryEditDialog(self, lib)
        if dlg.exec() != QDialog.Accepted:
            return
        name, kind, paths = dlg.result_data()
        if not name:
            QMessageBox.warning(self, "提示", "请填写媒体库名称。")
            return
        old = lib["name"]
        if name != old:
            if cfg.get_settings().library(name):
                QMessageBox.warning(self, "提示", f"已存在名为「{name}」的媒体库，请换个名字。")
                return
            db.rename_library(old, name)        # 同步已有媒体的 library 字段
        cfg.get_settings().update_library(old, name, kind, paths)
        self._apply_settings()

    def _rename_library(self, lib):
        name, ok = QInputDialog.getText(self, "重命名媒体库", "新的名称：", text=lib["name"])
        if not ok or not (name or "").strip():
            return
        name = name.strip()
        if name == lib["name"]:
            return
        if cfg.get_settings().library(name):
            QMessageBox.warning(self, "提示", f"已存在名为「{name}」的媒体库，请换个名字。")
            return
        db.rename_library(lib["name"], name)
        cfg.get_settings().rename_library(lib["name"], name)
        self._apply_settings()

    def _lib_view(self, lib):
        """媒体库页：分页影片墙，标题显示该库影片总数（v1.14.0 反馈 2）。"""
        name = lib["name"]
        base = {"library": name}
        if db.count_media(library=name) == 0 and lib.get("filter"):
            base = dict(lib["filter"])       # 兼容旧版「按条件归类」的库
        return self._wall_page(name, base)

    def _nav_builders(self):
        return {
            "home": lambda: self.go(self._view_home),
            "recent": lambda: self.go(self._view_recent),
            "favorites": lambda: self.go(self._view_favorites),
            # v1.24.0（反馈 8）：智能推荐（按收藏影片的标签 + 收藏的演员推）
            "smart": lambda: self.go(self._view_smart),
            "folders": lambda: self.go(self._view_folders),
            "collections": lambda: self.go(self._view_collections),
            # 「全部」也走分页影片墙 —— 5 万条规模下不能一次性读全库（v1.14.0）
            "all": lambda: self.go(lambda: self._wall_page("全部")),
            "actors": lambda: self.go(self._view_actors),
            # v1.24.0（反馈 10）：导演库（与演员库同款卡片，但不显示生日/出身地/身高/胸围/三围）
            "directors": lambda: self.go(self._view_directors),
        }

    def _brand(self):
        """侧栏品牌区：logo 与「流明盒」**横向平齐**（v1.23.0 反馈 2，原先 logo 竖排在上）。

        v1.28.0（反馈 2）：整块**可点** → 打开项目 GitHub 主页。手型光标 + 悬停提示 +
        `style.qss` 里 `QWidget#BrandBox:hover` 的一层极淡提亮（用户提过「不知道能不能点」）；
        用事件过滤器实现，不给自绘区写任何 background（那是本项目复发过的硬边色带老坑）。
        """
        w = QWidget()
        w.setObjectName("BrandBox")
        w.setCursor(Qt.PointingHandCursor)
        w.setToolTip(f"打开项目主页\n{ver.REPO_URL}")
        w.setAttribute(Qt.WA_Hover, True)          # 让 QSS 的 :hover 生效
        # 普通 QWidget 默认**不绘制** QSS 背景（QWidget::paintEvent 是空的）——
        # 不打开这个属性，style.qss 里 QWidget#BrandBox:hover 的提亮永远画不出来
        # （第一版出图时实测：悬停前后像素一模一样）。开它之后静态态仍是
        # `background: transparent`，只在悬停时多一层极淡白，外观与之前一致。
        w.setAttribute(Qt.WA_StyledBackground, True)
        self._brand_link = LinkFilter(ver.REPO_URL, w)   # 留着引用，否则会被 GC
        w.installEventFilter(self._brand_link)
        h = QHBoxLayout(w); h.setContentsMargins(6, 6, 6, 10); h.setSpacing(8)
        if getattr(self, "_logo_path", None) and os.path.exists(self._logo_path):
            try:
                pm = QPixmap(self._logo_path).scaled(
                    28, 28, Qt.KeepAspectRatio, Qt.SmoothTransformation)
                logo = QLabel(); logo.setPixmap(pm); logo.setObjectName("BrandLogo")
                logo.setFixedSize(28, 28)
                h.addWidget(logo, 0, Qt.AlignVCenter)
            except Exception:
                pass
        col = QVBoxLayout(); col.setSpacing(0); col.setContentsMargins(0, 0, 0, 0)
        t = QLabel(ver.APP_NAME); t.setObjectName("TitleBig")
        s = QLabel(ver.APP_NAME_EN); s.setObjectName("Sub")
        col.addWidget(t); col.addWidget(s)
        h.addLayout(col, 1)
        # 子标签各装一份过滤器：Qt 只对**系统真实事件**做「父级冒泡」，合成事件
        # （自动化测试 / 某些输入法路径）不会冒泡，装一份最稳；不会重复触发 ——
        # 过滤器一旦命中就 return True 把事件吃掉，事件仍是 accepted 状态、不再上浮。
        for _ch in w.findChildren(QLabel):
            _ch.setCursor(Qt.PointingHandCursor)
            _ch.setToolTip(w.toolTip())
            _ch.installEventFilter(self._brand_link)
        return w

    def _section(self, text):
        # v1.32.0（反馈 3）：分组标题只在**显示层**翻译 —— 调用点传的仍是中文原名，
        # 中文键同时也是 i18n 词典的 key，查不到就原样显示。
        l = QLabel(i18n.tr(text))
        l.setObjectName("Section")
        l.setContentsMargins(8, 12, 0, 2)
        return l

    def _nav_btn(self, text, fn):
        b = QPushButton(text)
        b.setObjectName("Nav")
        b.setCursor(Qt.PointingHandCursor)
        b.clicked.connect(fn)
        return b

    def _topbar(self):
        bar = QFrame(); bar.setObjectName("TopBar")
        h = QHBoxLayout(bar); h.setContentsMargins(12, 8, 12, 8); h.setSpacing(8)
        # ← → 用 compact_button：全局 QSS 的 padding:7px 14px 会把 36px 宽按钮的
        # 内容区压到 6px，箭头字形只剩一道残影（v1.11.1 修复「按钮不显示」）
        self.back_btn = compact_button("←", 36, 30, "后退")
        self.back_btn.clicked.connect(self._back)
        self.fwd_btn = compact_button("→", 36, 30, "前进")
        self.fwd_btn.clicked.connect(self._forward)
        h.addWidget(self.back_btn); h.addWidget(self.fwd_btn)

        self.search = QLineEdit()
        # v1.32.0（反馈 3）：搜索框提示语走词典（`COMMON` 里有整句译文），
        # 提示语属于「会引导操作」的文案，值得翻译；业务细节不译。
        self.search.setPlaceholderText(
            i18n.tr("搜索 (Ctrl+K)   片名 / 类型 / 演员 / 标签  （用 @ 指定演员）"))
        self.search.returnPressed.connect(self._do_search)
        h.addWidget(self.search, 1)

        scan = QPushButton("扫描媒体库"); scan.setObjectName("Primary")
        scan.clicked.connect(self._scan)
        refresh = QPushButton("刷新"); refresh.setObjectName("Ghost")
        refresh.clicked.connect(self._refresh_view)
        # v1.24.0（反馈 5）：入口名称由「设置」改为「工具」（内容没变，只是叫法对上了）
        settings = QPushButton("工具"); settings.setObjectName("Ghost")
        settings.setToolTip("工具（原「设置」）：个性化 / 画像概览 / 演员刮削 / 智能推荐 / "
                            "服务管理 / 重复检测 / 元数据管理")
        settings.clicked.connect(self._open_settings)
        about = QPushButton("关于"); about.setObjectName("Ghost")
        about.clicked.connect(lambda: AboutDialog(self).exec())
        h.addWidget(scan); h.addWidget(refresh); h.addWidget(settings); h.addWidget(about)

        QShortcut(QKeySequence("Ctrl+K"), self, self._focus_search)
        return bar

    def _focus_search(self):
        self.search.setFocus(); self.search.selectAll()

    # ---------- 导航 ----------
    #: 这些类的竖向滚动条属于「控件内部编辑区」，不代表用户浏览到哪了。
    _SCROLL_SKIP = ("QComboBox", "QTextEdit", "QPlainTextEdit", "QAbstractItemView")

    def _page_bars(self, page):
        """列出这一页里「用户真有可能在滚」的竖向滚动条（顺序稳定，重建前后一致）。

        为什么不能只用 `page.verticalScrollBar()`：**首页根本不是 QScrollArea** ——
        `_view_home()` 直接把 `HomeListView` 交给 `go()`，真正在滚的是它内部的
        `QTableWidget`。旧写法在那一页上 `page.verticalScrollBar()` 抛 AttributeError
        被 `except` 吞掉 → `_remember_scroll` 静默返回，位置记忆对首页完全没生效
        （v2.1.2 真机验收当场发现：首页是列表视图，恰好是用户最常滚的那一页）。
        影片墙那种 `_page()` 包出来的 QScrollArea 仍是第 0 项，与网格恢复路径一致。
        """
        out = []
        if page is None:
            return out
        cands = []
        try:
            if isinstance(page, QAbstractScrollArea):
                cands.append(page)
            cands += page.findChildren(QAbstractScrollArea)
        except RuntimeError:
            return out
        for w in cands:
            try:
                sb = w.verticalScrollBar()
            except Exception:
                continue
            if sb is None:
                continue
            name = type(w).__name__
            if name in self._SCROLL_SKIP:
                continue
            out.append((name, sb))
        return out

    def _mark_scroll(self, page, key):
        """给页面打上「滚动位置记忆」的**语义键**（v2.1.6）。

        为什么不用构建器身份：`_nav_builders()` 每次点击都会新建一层 lambda，
        `id()` 每次都不同（真机日志实测 ...874016 / ...288224），拿它做键永远命中不了。
        语义键则由页面自己决定 —— 同一个「全部」页永远同一个键，改了排序/筛选键就变
        （那本来就该回到顶部）。
        """
        try:
            page._lmc_scroll_key = key
        except Exception:
            pass
        return page

    def _remember_scroll(self):
        """把**当前显示这一页**的滚动位置记到它对应的导航条目上（v2.1.2 反馈 30-1）。

        用 `_shown_nav_i` 而不是 `_nav_i`：`_back()` 是先减下标再调 `go()` 的，
        那一刻 `_nav_i` 已经指向目标页了。位置为 0 就不占槽位（等于「回到顶部」）。
        """
        i = getattr(self, "_shown_nav_i", -1)
        if i < 0:
            return
        try:
            page = self.stack.currentWidget()
        except Exception:
            return
        if page is None:
            return
        bars = []
        seen = {}
        for name, sb in self._page_bars(page):
            # ⚠ 记账**不能**用「全局下标」：`_page_bars()` 的顺序随对象树漂移 ——
            # 首页一旦选中过一行，右侧详情面板会按需构建出 HeroView / QScrollArea /
            # StillStrip 三个滚动区，表格的下标就从 0 变成 3；返回时新建的页面还没
            # 选中任何行，下标仍是 0/1/2，键对不上 → 一次 setValue 都不会执行
            # （真机实测：`want={3: 600} got={}` 重试 50 次后放弃，位置丢失）。
            # 改用「类名 + 同类内序号」，与树的绝对位置无关。
            ordi = seen.get(name, 0)
            seen[name] = ordi + 1
            try:
                v = int(sb.value())
            except Exception:
                v = 0
            if v > 0:
                bars.append((name, ordi, v))
        try:
            if bars:
                # `v` 保留成最外那根的值：网格页靠它调 `LazyGrid.scroll_to()`
                self._nav_state[i] = {"v": bars[0][2], "bars": bars}
            else:
                self._nav_state.pop(i, None)
        except Exception:
            pass
        # v2.1.6：同时按「页面语义键」记一份 —— 侧栏点击（push=True）回来时靠它还原。
        # ⚠ 不能用 builder 身份做键：`_nav_builders()` 每次点击都**新建** lambda
        #   （真机日志实测两次点击的 id 不同：...874016 / ...288224），键根本不稳。
        try:
            bk = getattr(page, "_lmc_scroll_key", None)
            if bk is not None:
                if bars:
                    self._scroll_memo[bk] = bars
                else:
                    self._scroll_memo.pop(bk, None)
        except Exception:
            pass
        if os.environ.get("LMC_DEBUG_SCROLL"):
            # 只在排查时开：`set LMC_DEBUG_SCROLL=1` 后跑真机，能把「离开时到底记了什么」
            # 写进 app.log（真机没有控制台，位置记忆这类跨页状态只能靠日志取证）。
            applog.log("SCROLL remember i=%s key=%s page=%s bars=%s"
                       % (i, getattr(page, "_lmc_scroll_key", None),
                          type(page).__name__, bars))

    def _restore_scroll(self, page, state):
        """把记下的位置还给刚建好的页面（v2.1.2 反馈 30-1）。"""
        if os.environ.get("LMC_DEBUG_SCROLL"):
            applog.log("SCROLL restore page=%s state=%s"
                       % (type(page).__name__ if page is not None else None, state))
        if not state or page is None:
            return
        bars = list(state.get("bars") or [])
        if not bars:
            v = int(state.get("v") or 0)
            if v > 0:
                bars = [("", 0, v)]
        if not bars:
            return
        grid = None
        try:
            grid = page.findChild(LazyGrid)
        except Exception:
            grid = None
        if grid is not None:
            # 网格页：交给网格 —— 它要用这个偏移算渲染窗口（卡片一次就位不闪），并在
            # 滚动条的 range 就绪后把 value 同步过去（`setValue` 会被夹回 0，见 scroll_to）。
            # 记录里的第一根就是页面那层 QScrollArea（`bars[0]` 取的是遍历序第一根非零）。
            grid.scroll_to(int(bars[0][2]))
            return
        self._restore_bars(page, bars)

    def _restore_bars(self, page, bars):
        """非网格页：反复 `setValue` 直到滚动条的 range 撑开。

        首页表格的行数是**取数之后**才设的（`QTableWidget` 先 0 行，读到总数再撑开
        5 万行），所以一次 `setValue` 必然被夹回 0 —— 与网格是同一个坑。这里在
        ~2.0s 内重试，全部落位就提前收手，绝不粘住用户的滚动。

        目标按「类名 + 同类内序号」匹配（见 `_remember_scroll` 的注释）；万一结构
        变化到一根都对不上，而记录只有一根，就退化为「取 range 最大的那根」——
        首页那种页面上它就是那张表，绝不会错认成表头（max=0）或右侧详情（max 很小）。
        """
        want = [(str(n), int(o), int(v)) for n, o, v in bars]
        _dbg = bool(os.environ.get("LMC_DEBUG_SCROLL"))

        def collect():
            m = {}
            seen = {}
            for name, sb in self._page_bars(page):
                o = seen.get(name, 0)
                seen[name] = o + 1
                m[(name, o)] = sb
            return m

        def step(left):
            if left <= 0:
                if _dbg:
                    applog.log("SCROLL restore GIVEUP left=0 want=%s" % (want,))
                return
            if not _qt_alive(page):
                if _dbg:
                    applog.log("SCROLL restore ABORT page gone want=%s" % (want,))
                return
            avail = collect()
            got = {}
            pairs = [((n, o), v) for n, o, v in want]
            targets = [(k, v) for k, v in pairs if k in avail]
            if not targets and len(want) == 1:
                # 兜底：结构漂移导致一根都对不上 → 取 range 最大的那根
                big = None
                for _k, sb in avail.items():
                    try:
                        mx = int(sb.maximum())
                    except Exception:
                        mx = 0
                    if mx > 0 and (big is None or mx > big[0]):
                        big = (mx, sb)
                if big is not None:
                    targets = [(("~max", 0), want[0][2])]
                    avail = {("~max", 0): big[1]}
            for k, wv in targets:
                try:
                    avail[k].setValue(wv)
                    got[k] = int(avail[k].value())
                except RuntimeError:
                    return
                except Exception:
                    continue
            if all(got.get(k, -1) == wv for k, wv in targets) and len(targets) == len(want):
                if _dbg:
                    applog.log("SCROLL restore OK got=%s left=%s" % (got, left))
                return                      # 全部落位，交还控制权
            if _dbg and left % 10 == 0:
                applog.log("SCROLL restore retry left=%s want=%s got=%s keys=%s"
                           % (left, want, got, sorted(avail.keys())))
            QTimer.singleShot(40, lambda: step(left - 1))

        step(50)                            # ≈ 50 × 40ms = 2.0s

    def _trim_nav_state(self):
        """导航被截断（点了新入口）时，丢掉越界的旧位置记录。"""
        n = len(self._nav)
        for k in [k for k in self._nav_state if k >= n]:
            self._nav_state.pop(k, None)

    def _reactivate_page(self, widget):
        """让「被复用的老页面」自己判断要不要刷新（v2.1.4）。

        页面只要实现 `on_reactivate()` 就会被调用；没实现的（绝大多数页面每次都是
        新建的）走这里直接返回。**异常一律吞掉并记日志** —— 刷新失败绝不能把
        导航搞崩（v1.27.0 的教训：切页路径上抛异常 = 界面卡死在旧页）。
        """
        fn = getattr(widget, "on_reactivate", None)
        if not callable(fn):
            return
        try:
            fn()
        except RuntimeError:
            pass
        except Exception as e:
            try:
                applog.log("页面重新激活失败：%s: %s" % (type(e).__name__, e), "error")
            except Exception:
                pass

    def go(self, builder, push=True):        # v1.46.1：切页时收起残留的悬停提示（tooltip 是独立顶层窗口，
        # 页面被替换后它不会自己消失，看起来就像"切页弹了个窗"）
        try:
            from PySide6.QtWidgets import QToolTip
            QToolTip.hideText()
        except Exception:
            pass
        # v2.1.2（反馈 30-1）：离开之前先把当前页滚到哪了记下来（在旧页被销毁前）。
        self._remember_scroll()
        widget = builder()
        if widget is None:      # 构建器返回空（例如内部已自行跳转）时直接忽略，避免 addWidget(None) 崩溃
            return
        # v2.1.6：页面自己带的「位置记忆键」（语义键，与构建器闭包无关）
        _skey = getattr(widget, "_lmc_scroll_key", None)
        old = self.stack.currentWidget()
        if widget is old:
            # v2.1.4：同一个页面被重新导航（再点一次侧栏「首页」）。
            # 压测发现首页每次重建要 607ms（其中 589ms 是 `search_media(limit=100000)`），
            # 而重建后的内容与上一份**一模一样**。这里直接复用，交给页面自己的
            # `on_reactivate()` 判断要不要刷数据（数据没变时首页只要 ~3ms）。
            self._reactivate_page(widget)
            self.stack.setCurrentWidget(widget)
            if push and not (self._nav and self._nav[self._nav_i] == builder):
                self._nav = self._nav[:self._nav_i + 1]
                self._nav.append(builder)
                self._nav_i = len(self._nav) - 1
                self._trim_nav_state()
            self._shown_nav_i = self._nav_i
            self._update_nav_buttons()
            return
        self.stack.addWidget(widget)
        self.stack.setCurrentWidget(widget)
        self._reactivate_page(widget)   # 复用的老页面 → 让它自己判断是否刷新（新建的无副作用）
        # v2.1.8（反馈 6）：新页**第一次上屏前**就把第一批卡片建出来 ——
        # 否则用户看到的是「空页面 → 停一下 → 卡片跳出来」，正是他说的
        # 「首屏会有展示延迟」。这里全程不让出事件循环，Qt 也就没有机会
        # 把那一帧空页面画出来。
        self._prime_first_screen(widget)
        if old:
            # v1.46.2：removeWidget 只是"摘出栈"，不会隐藏也不会销毁 ——
            # 被摘下的页面会变成**无父顶层窗口**（用户截到的那个空白「流明盒」小窗）。
            self.stack.removeWidget(old)
            try:
                old.hide()
                old.setParent(None)
                # v2.1.4：标了 `_LMC_KEEP` 的页面（首页）**不销毁**，留着下次直接复用。
                # 它已经被 setParent(None) 摘干净，不占 stack、不显示，只是 Python 对象活着。
                if not getattr(old, "_LMC_KEEP", False):
                    old.deleteLater()
            except RuntimeError:
                pass
        if push:
            self._nav = self._nav[:self._nav_i + 1]
            self._nav.append(builder)
            self._nav_i = len(self._nav) - 1
            self._trim_nav_state()
            # v2.1.6：**侧栏点击也要还原位置**。v2.1.2 只在 push=False 那一支
            # 调 `_restore_scroll`，于是用侧栏切来切去时位置永远是 0 —— 用户滚下去
            # 再点回来就"退回去了"，这正是反复报「向下滚动会回退」的真身。
            _memo = self._scroll_memo.get(_skey) if _skey is not None else None
            if _memo:
                self._restore_scroll(widget, {"bars": _memo})
        else:
            # 前进 / 后退：优先用页面语义键的记忆，退化时才用导航下标
            _memo = self._scroll_memo.get(_skey) if _skey is not None else None
            if _memo:
                self._restore_scroll(widget, {"bars": _memo})
            else:
                self._restore_scroll(widget, self._nav_state.get(self._nav_i))
        self._shown_nav_i = self._nav_i
        self._update_nav_buttons()

    def _back(self):
        if self._nav_i > 0:
            self._nav_i -= 1
            self.go(self._nav[self._nav_i], push=False)

    def _forward(self):
        if self._nav_i < len(self._nav) - 1:
            self._nav_i += 1
            self.go(self._nav[self._nav_i], push=False)

    def _update_nav_buttons(self):
        self.back_btn.setEnabled(self._nav_i > 0)
        self.fwd_btn.setEnabled(self._nav_i < len(self._nav) - 1)

    # ---------- 视图 ----------
    def _page(self, title, body_widget):
        scroll = QScrollArea(); scroll.setWidgetResizable(True)
        host = QWidget()
        v = QVBoxLayout(host); v.setContentsMargins(20, 16, 20, 20); v.setSpacing(12)
        if title:
            ttl = self._h1(title)
            # v1.46.13（反馈 2）：扫描中就地刷新时，标题里的「（N 部）」要跟着变
            scroll.title_lbl = ttl
            v.addWidget(ttl)
        v.addWidget(body_widget)
        v.addStretch(1)
        scroll.setWidget(host)
        # v1.14.0：增量网格挂上外层滚动条 → 滚到接近底部自动续载。
        # 页面主体可能是个容器（如「筛选条 + 网格」），此时取容器上的 lazy_grid 引用。
        target = getattr(body_widget, "lazy_grid", None)
        if target is None and hasattr(body_widget, "attach_scroll"):
            target = body_widget
        # v1.46.7（反馈）：页面把网格**又包了一层容器**时，上面两条都取不到 target。
        # "演员/导演详情页 → 全部作品"就是这种写法（`v.addWidget(self._grid(works))`
        # 之后再 `self._page(None, w)`，w 是普通 QWidget，既没有 lazy_grid 属性、
        # 也没有 attach_scroll 方法）→ 滚动条**从未挂上**。虚拟网格拿不到 scrollbar
        # 与 viewport，`y` 恒为 0、视口高退回 700 兜底 → 永远只渲染前 5~6 行
        # （8 列 ≈ 40~48 张），滚下去全是空白 —— 用户看到的「卡在 48 部不显示」。
        # 这里在容器内递归找出网格（一个页面只应有一个）。
        if target is None:
            try:
                found = body_widget.findChildren(LazyGrid)
            except Exception:
                found = []
            if found:
                target = found[0]
        if target is not None:
            # v1.46.3：网格页一律不要横向滚动条 —— 卡片按视口宽重排即可，
            # 出现横向条只会让底部多一条、右侧留白（用户截图）。
            try:
                scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
                # 竖条常驻：否则"无竖条→body 变高→竖条出现→视口窄 18px"，
                # 会把 body 顶出 18px，底部又多一条横向条（v1.46.3 实测）。
                scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOn)
            except Exception:
                pass
            target.attach_scroll(scroll.verticalScrollBar(), scroll.viewport())
        return scroll

    # v2.0.2（反馈 5）：标题颜色**跟着高亮色走**。
    # 原来这里内联写死了一个固定蓝（v2.0.0 迁移时把 v1 的强调金统一成了它），
    # 于是换任何主题色这些大标题都不变色 —— 用户截图里的「最近播放 / 最近添加」。
    # 改成 objectName + QSS 令牌：`render_style()` 重载样式表时它会立刻跟着换，
    # 不需要重建页面（内联 hex 只有重新导航到这一页才会变）。
    # ⚠ 说明「旧值是什么」的注释放**函数外面**：冒烟用 inspect.getsource 断言
    #   函数体里不再出现那个内联声明，写在函数里会被自己的注释判红。
    def _h1(self, text):
        l = QLabel(text)
        l.setObjectName("PageTitle")
        return l

    def _crewed(self, rows):
        """给一批影片补上「演员 / 导演」小字 + 选集数（v1.15.0）。

        v1.14.0：`cast_crew_map` 只查**这批** media_id —— 原来每次渲染都整表扫描
        media_people，5 万片规模下几十万行全进内存，正是「一操作就卡死」的主因。
        v1.15.0：`parts_counts` 同样按 id 批量取「每个顶层条目有几个分片」。
        """
        ids = [r.get("id") for r in rows if r.get("id")]
        crew = db.cast_crew_map_ex(ids)
        parts = db.parts_counts(ids)
        return [(r, crew.get(r.get("id"), {}), parts.get(r.get("id"), 0)) for r in rows]

    def _poster_card(self, pair):
        m, c, parts_n = pair
        return PosterCard(m, self._open_media, "", "",
                          on_select=self._select_card, parts_count=parts_n,
                          on_play=self._play_media, on_fav=self._toggle_favorite_card,
                          reason=m.get("reason", ""),
                          actor_crew=c.get("actors", []), director_crew=c.get("directors", []))

    def _grid(self, items):
        """已备好数据的小列表（最近播放 / 演员全部作品等）：走增量网格。

        v1.45.3（反馈 3）：`_crewed()` 改为**按批**计算 —— 原来先对整份列表跑
        `cast_crew_map_ex(ids)` + `parts_counts(ids)`，演员「全部作品」里像
        「未知演员」这种有 **5,143 部**，两个 IN 查询一次塞 5 千个参数，点开就要等几秒。
        现在每批（LazyGrid 一屏 ~48 部）只查这几个 id，首屏立刻出来。
        """
        items = list(items or [])
        if not items:
            w = QWidget(); v = QVBoxLayout(w)
            v.addWidget(QLabel("（暂无内容。点击右上角「＋ 扫描媒体库」选择含 nfo 的目录）"))
            return w
        # v1.46.0：演员「全部作品」可能有几千部 → 走窗口化渲染（控件数与总数无关）
        return LazyGrid(lambda off, lim: self._crewed(items[off:off + lim]),
                        self._poster_card, len(items), kind="media", virtual=True)

    def _wall_page(self, title, base=None, unit="部", sort=None, asc=None,
                   filters=None, persist=True, on_total=None):
        """影片墙：**分页读取 + 增量渲染 + 筛选 + 排序**（v1.14.0，反馈 1/2/3/4/8）。

        数据在 SQL 层分页/筛选/排序（不再把整库读进内存），标题后缀显示该库总数，
        网格顶部实时显示读取进度。

        v2.1.1（反馈 27）：新增 `sort / asc / filters / persist` 四个可选参数，让**顶栏搜索
        结果页**也复用这套真分页 —— 原来 `_do_search()` 走 `db.search_media(kw, ...)` 不传
        limit，吃的是函数默认 `limit=500`：「パンスト」命中 2339 条，界面只渲染前 500 条且
        没有任何「还有更多」的提示，用户滚到底看到 `DLDSS-484`（正好是第 500 行）就以为
        搜完了。搜索页传 `persist=False`：在搜索页改排序/筛选**不写** `wall_prefs`，
        否则搜一次就把影片墙自己的排序偏好改掉。
        `sort/asc/filters` 为 None 时才读偏好；传了值就以参数为准（搜索页翻排序用）。
        `on_total(total)` 在总数算好后回调一次 —— 搜索页用它报「搜索到 N 条」，
        免得为了一个 toast 在页面里再跑一遍 `count_media`（关键词是 `%kw%` 全表 LIKE，
        5 万片要 ~120ms，白等一次很可惜）。
        """
        self.set_backdrop(None)
        s = cfg.get_settings()
        prefs = s.wall_prefs or {}
        if filters is None:
            filters = prefs.get("filters") or {}
        user_filters = dict(filters)
        # 基础条件（媒体库 / 收藏页 / 合集页 / 搜索关键词）**最后**覆盖，
        # 保证页面语义不被筛选条改写
        filt = dict(user_filters)
        filt.update(base or {})
        if sort is None:
            sort = prefs.get("sort") or "sort_title"
        if asc is None:
            asc = bool(prefs.get("asc", True))

        bar = FacetBar(sort, asc, user_filters,
                       open_=bool(prefs.get("facet_open", False)),
                       with_header=False)
        random_mode = (sort == "random")

        def fetch(off, lim):
            rows = db.search_media(limit=lim, offset=off, sort=sort, asc=asc,
                                    top_only=True, **filt)
            return self._crewed(rows)

        total = db.count_media(top_only=True, **filt)
        if on_total is not None:
            try:
                on_total(total)
            except Exception:
                pass
        # v1.46.0：影片墙走窗口化渲染（10 万条也只建可视区 ±2 行）
        # v1.46.13（反馈 2）：count_fn 供扫描中「就地刷新」重新取总数（新片一进来 N 就变）
        grid = LazyGrid(fetch, self._poster_card, total, kind="media", unit=unit,
                        refreshable=random_mode, virtual=True,
                        count_fn=lambda: db.count_media(top_only=True, **filt))

        if random_mode:
            def reshuffle():
                db.reshuffle()             # 换种子 → 同一筛选条件下重新洗牌
                self._replace_current(lambda: self._wall_page(
                    title, base, unit, sort=sort, asc=asc,
                    filters=user_filters, persist=persist))
            grid.refresh_requested.connect(reshuffle)

        def rebuild():
            if persist:
                cfg.get_settings().set_wall_prefs(bar.sort(), bar.asc(), bar.filters())
            # v2.1.1：把当前排序/筛选**显式**带进新页面 —— persist=False 时（搜索页）
            # 偏好里没有这些值，不带就会「点了排序看上去没反应」。
            self._replace_current(lambda: self._wall_page(
                title, base, unit, sort=bar.sort(), asc=bar.asc(),
                filters=bar.filters(), persist=persist))

        bar.changed.connect(rebuild)
        # v1.17.0：展开 / 收缩筛选面板只记偏好，不重建列表（避免无谓地重新取数）
        bar.toggled.connect(lambda on: cfg.get_settings().set_facet_open(on))

        w = QWidget(); v = QVBoxLayout(w); v.setSpacing(10)
        w.lazy_grid = grid            # 供 _page 挂滚动条（滚到底自动续载）
        w.filter_bar = bar

        # v1.18.0：统一工具行 —— 左侧 排序/筛选，右侧 加载更多/刷新一下（同行对齐）
        tb = QWidget()
        tbl = QHBoxLayout(tb)
        tbl.setContentsMargins(0, 0, 0, 0)
        tbl.setSpacing(8)
        tbl.addWidget(bar.sort_btn)
        tbl.addWidget(bar.filter_btn)
        tbl.addStretch(1)
        tbl.addWidget(grid.more_btn)
        tbl.addWidget(grid.refresh_btn)
        grid.mark_toolbar_placed()      # v1.21.1（反馈 3）：工具行已接管按钮，解锁显隐门闩
        v.addWidget(tb)

        v.addWidget(bar)
        v.addWidget(grid)
        tip = ("筛选与排序在数据库层直接完成，结果按页加载；"
               "滚动到底部或点「加载更多」继续读取。")
        if random_mode:
            tip += "　随机排序下点「刷新一下」可重新洗牌。"
        hint = QLabel(tip); hint.setStyleSheet("color:#71717a;font-size:11px;"); hint.setWordWrap(True)
        v.addWidget(hint)
        page = self._page(f"{title}（{total} {unit}）", w)
        page.title_tpl = (title, unit)     # v1.46.13：扫描中就地更新「（N 部）」用
        # v2.1.6：位置记忆键。**必须带上排序/筛选/基础条件** —— 改了其中任何一项，
        # 页面内容就是另一批片子，还还原旧偏移只会让人看到「莫名其妙的位置」。
        try:
            _kb = json.dumps(base or {}, sort_keys=True, default=str)
            _kf = json.dumps(user_filters or {}, sort_keys=True, default=str)
        except Exception:
            _kb, _kf = repr(base), repr(user_filters)
        return self._mark_scroll(page, ("wall", str(title), _kb, str(sort), bool(asc), _kf))

    def _view_home(self):
        self.set_backdrop(None)
        # v2.1.4：首页实例缓存。压测实测「每次切回首页」要 607ms（589ms 是
        # `search_media(limit=100000)`），而内容往往一模一样。这里留一份复用，
        # 由 `HomeListView.on_reactivate()` 按 db 的写纪元判断要不要真重读。
        # 探活用 `objectName()`（C++ 侧已析构时抛 RuntimeError），不要用 isVisible
        # —— 页面在后台时本来就是 hidden。
        page = getattr(self, "_page_home", None)
        if page is not None:
            try:
                page.objectName()
                return page
            except RuntimeError:
                self._page_home = None
        page = HomeListView(on_open_actor=self._open_actor, on_open_media=self._open_media,
                            on_hover_media=self._backdrop_from_media,
                            on_changed=self._refresh_stats,
                            on_open_actors=lambda: self.go(self._view_actors),
                            on_person_replaced=lambda old, new: self._after_person_replaced(old, new),
                            on_bulk_action=self._home_bulk)
        self._page_home = page
        return page

    def _backdrop_from_media(self, m):
        """鼠标选到哪部作品，磨砂底衬就用它的剧照。"""
        if isinstance(m, dict):
            self.set_backdrop(m.get("fanart") or m.get("poster"))

    # ---------- 首页列表右键批量操作（v1.46.11 反馈 1） ----------
    def _home_bulk(self, action, medias):
        """首页「最近添加」列表右键菜单的落地：播放 / 打开文件夹 / 刷新 / 删索引 / 删文件。

        单选与多选走**同一条链路** —— 菜单那边已经把选中行收成 medias 列表，
        这里只按数量决定文案与确认强度。
        """
        medias = [m for m in (medias or []) if isinstance(m, dict)]
        if not medias:
            return
        n = len(medias)
        page = self.stack.currentWidget()
        if not hasattr(page, "drop_ids"):
            page = None

        if action == "play":
            ok, played, first_err = 0, [], ""
            for m in medias:
                res = player_mod.launch(m.get("file_path") or "")
                if res.get("ok"):
                    ok += 1
                    played.append(m.get("id"))
                    if m.get("id") is not None:
                        try:
                            db.mark_played(m["id"])        # 与卡片播放按钮同口径
                        except Exception:
                            pass
                        m["play_count"] = (m.get("play_count") or 0) + 1
                elif not first_err:
                    first_err = res.get("msg", "")
            if ok:
                self._toast("已开始播放" if ok == 1 else f"已开始播放 {ok} 部")
                if page is not None:
                    page.refresh_ids(played)             # 观看次数列就地刷新
            else:
                QMessageBox.warning(self, "播放失败", first_err or "无法打开播放器")
            return

        if action == "folder":
            dirs, seen = [], set()
            for m in medias:
                d = os.path.dirname(m.get("file_path") or "")
                if d and d not in seen:
                    seen.add(d)
                    dirs.append(d)
            if not dirs:
                QMessageBox.information(self, "打开视频文件夹", "选中的条目没有可用的文件路径。")
                return
            if len(dirs) > 3 and not self._confirm_bulk(
                    medias, "打开视频文件夹",
                    f"选中项分布在 {len(dirs)} 个不同目录，会在资源管理器里打开 {len(dirs)} 个窗口。"):
                return
            bad = 0
            for d in dirs:
                if not os.path.isdir(d) or not QDesktopServices.openUrl(QUrl.fromLocalFile(d)):
                    bad += 1
            if bad:
                QMessageBox.warning(self, "打开视频文件夹",
                                    f"有 {bad} 个目录打不开（可能已被移动或删除）。")
            elif len(dirs) == 1:
                self._toast("已在资源管理器中打开")
            return

        if action == "refresh":
            hit = page.refresh_ids([m.get("id") for m in medias]) if page is not None else 0
            self._refresh_stats()
            if hit:
                self._toast("已刷新" if hit == 1 else f"已刷新 {hit} 项")
            else:
                self._toast("这些条目已不在索引里，列表未变")
            return

        if action == "delete_index":
            if not self._confirm_bulk(
                    medias, "删除数据",
                    "只从**索引库**里移除这些条目，磁盘上的视频文件不会被删除。\n"
                    "以后重新扫描还会把它们加回来。"):
                return
            ids = []
            for m in medias:
                mid = m.get("id")
                if mid is None:
                    continue
                try:
                    db.delete_media(mid)
                    ids.append(mid)
                except Exception:
                    applog.log(f"删除索引失败 id={mid}", "error")
            if page is not None:
                page.drop_ids(ids)
            self._refresh_stats()
            self._toast(f"已删除 {len(ids)} 条索引" if ids else "没有删除任何条目")
            return

        if action == "delete_files":
            # 危险操作：先把要删的文件逐条列出来，默认按钮停在「取消」。
            targets = [m for m in medias if (m.get("file_path") or "")]
            missing = [m for m in medias if not (m.get("file_path") or "")]
            if not targets:
                QMessageBox.information(self, "删除源文件", "选中的条目没有可用的文件路径。")
                return
            names = "\n".join("· " + os.path.basename(m.get("file_path") or "")
                              for m in targets[:8])
            more = "" if len(targets) <= 8 else f"\n… 另外 {len(targets) - 8} 个文件"
            if not self._confirm_bulk(
                    medias, "删除源文件",
                    "⚠️ 会把下列视频文件**移到回收站**（仍可从回收站还原），"
                    "并把它们从索引里移除。\n同目录的 nfo / 图片不会动。\n\n"
                    + names + more):
                return
            ok_paths, failed = self._recycle_paths([m.get("file_path") for m in targets])
            ok_set = set(ok_paths)
            ids = []
            for m in targets:
                fp = m.get("file_path") or ""
                if fp in ok_set or not os.path.exists(fp):
                    mid = m.get("id")
                    if mid is None:
                        continue
                    try:
                        db.delete_media(mid)
                        ids.append(mid)
                    except Exception:
                        applog.log(f"删除索引失败 id={mid}", "error")
            for m in missing:                       # 本来就没有路径，只清索引
                mid = m.get("id")
                if mid is not None:
                    try:
                        db.delete_media(mid)
                        ids.append(mid)
                    except Exception:
                        pass
            if page is not None:
                page.drop_ids(ids)
            self._refresh_stats()
            if failed:
                QMessageBox.warning(
                    self, "删除源文件",
                    "以下文件没能移入回收站（可能不在 NTFS 盘、是网络路径，"
                    "或正被其他程序占用），**没有删除**：\n\n"
                    + "\n".join("· " + os.path.basename(p) for p in failed[:10])
                    + ("" if len(failed) <= 10 else f"\n… 另外 {len(failed) - 10} 个"))
            else:
                self._toast(f"已移入回收站 {len(ok_paths)} 个文件" if ok_paths else "没有文件需要删除")

    def _confirm_bulk(self, medias, title, text):
        """批量操作确认框：列出受影响条目，**默认按钮固定在「取消」**（防手滑）。"""
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Warning)
        box.setWindowTitle(title)
        box.setText(text)
        n = len(medias or [])
        if n > 1:
            box.setInformativeText(f"共 {n} 项。")
        yes = box.addButton("确定", QMessageBox.DestructiveRole)
        no = box.addButton("取消", QMessageBox.RejectRole)
        box.setDefaultButton(no)
        box.exec()
        return box.clickedButton() is yes

    def _recycle_paths(self, paths):
        """把文件**移到回收站**（不是永久删除）。返回 (成功路径, 失败路径)。

        用 SHFileOperationW + FOF_ALLOWUNDO：删错了还能从回收站捞回来。
        网络盘 / FAT 盘没有回收站，调用会返回非 0 → 记进 failed，绝不改成硬删。
        """
        import ctypes
        from ctypes import wintypes as wt

        class SHFILEOPSTRUCTW(ctypes.Structure):
            _fields_ = [("hwnd", wt.HWND),
                        ("wFunc", wt.UINT),
                        ("pFrom", ctypes.c_wchar_p),
                        ("pTo", ctypes.c_wchar_p),
                        ("fFlags", ctypes.c_uint16),
                        ("fAnyOperationsAborted", wt.BOOL),
                        ("hNameMappings", ctypes.c_void_p),
                        ("lpszProgressTitle", ctypes.c_wchar_p)]

        FO_DELETE = 3
        FOF_SILENT = 0x0004
        FOF_NOCONFIRMATION = 0x0010
        FOF_ALLOWUNDO = 0x0040
        FOF_NOERRORUI = 0x0400

        ok, failed = [], []
        for p in (paths or []):
            if not p:
                continue
            if not os.path.exists(p):
                ok.append(p)            # 文件本来就不在了 → 索引可以清
                continue
            # pFrom 必须是**双 null 结尾**：create_unicode_buffer 自带一个结尾 null，
            # 内容里再补一个 → "路径\0\0"。直接把 str 赋给 c_wchar_p 会在第一个 \0 截断。
            keep = ctypes.create_unicode_buffer(p + "\x00")
            op = SHFILEOPSTRUCTW()
            op.hwnd = None
            op.wFunc = FO_DELETE
            op.pFrom = ctypes.cast(keep, ctypes.c_wchar_p)
            op.pTo = None
            op.fFlags = FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_SILENT | FOF_NOERRORUI
            try:
                rc = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
            except Exception:
                rc = -1
            if rc == 0 and not op.fAnyOperationsAborted:
                ok.append(p)
            else:
                applog.log(f"删除源文件失败 rc={rc}：{p}", "error")
                failed.append(p)
        return ok, failed

    def _view_recent(self):
        return self._mark_scroll(
            self._page("最近播放 / 最近添加", self._grid(db.recent(60))), ("recent",))

    def _view_favorites(self):
        return self._wall_page("我的收藏", {"favorite": True})

    def _view_grid(self, items, title):
        self.set_backdrop(None)
        return self._page(title, self._grid(items))

    def _view_folders(self):
        """文件夹页（v1.17.0，反馈 1）：改为 **文件夹卡片网格**（Emby 文件夹视图风格）。

        每张卡 = 一个「已加入的目录」（媒体库在设置里配置的媒体文件夹）：
        封面由该目录下前 2 张海报拼贴，下方是目录名与「共 N 部」。
        点卡片 → 进入该目录的影片墙（按 file_path 前缀在 SQL 层筛）；右键 → 扫描菜单。
        目录不存在时封面右上角标红「!」，原因写进 tooltip。
        """
        self.set_backdrop(None)
        s = cfg.get_settings()
        libs = db.libraries()
        counts = db.library_counts()

        entries, seen = [], set()
        for lib in libs:
            paths = [p for p in ((s.library(lib) or {}).get("paths") or []) if p]
            if not paths:                    # 没配置目录的库 → 仍给一张「无目录」卡片
                entries.append({"lib": lib, "path": None, "name": lib, "missing": False})
                continue
            for p in paths:
                if (lib, p) in seen:
                    continue
                seen.add((lib, p))
                entries.append({"lib": lib, "path": p, "missing": not os.path.isdir(p),
                                "name": os.path.basename(p.rstrip("/\\")) or p})
        if not entries:
            return self._page("文件夹", QLabel(
                "尚未扫描任何媒体库。点击右上角「＋ 扫描媒体库」添加。"))

        # 同名目录（X:/Y:/W: 下都叫「【01】Jav精选」）补**盘符**区分；
        # 同盘同名的再带上父目录名，保证卡片名一定不撞。
        dup = {}
        for e in entries:
            if e["path"]:
                dup[e["name"]] = dup.get(e["name"], 0) + 1
        for e in entries:
            if not e["path"] or dup.get(e["name"], 0) <= 1:
                continue
            p = os.path.abspath(e["path"])
            suffix = " · ".join(x for x in (os.path.splitdrive(p)[0],
                                            os.path.basename(os.path.dirname(p))) if x)
            e["name"] = f"{e['name']}（{suffix or '?'}）"

        stats = db.folder_stats([e["path"] for e in entries if e["path"]])

        w = QWidget(); v = QVBoxLayout(w); v.setSpacing(12)
        host = QWidget()
        fl = FlowLayout(host, margin=0, spacing=14)
        for e in entries:
            st = (stats.get(e["path"]) if e["path"]
                  else {"count": counts.get(e["lib"], 0), "posters": []}) or {}
            card = FolderCard(e["name"], e["path"], int(st.get("count") or 0),
                              st.get("posters") or [], on_open=self._open_folder,
                              on_menu=lambda c, pos, L=e["lib"]: self._folder_menu(L, c, pos),
                              missing=e["missing"])
            fl.addWidget(card)
        v.addWidget(host)
        hint = QLabel("提示：点卡片进入该目录的影片墙；在卡片上点右键，可「扫描新添加和修改的 / "
                      "扫描全部补充缺失 / 扫描全部并覆盖 / 扫描并删除失效的」，扫描前会先统计数量"
                      "供你确认，并显示进度。目录不存在的卡片会在封面右上角标红「!」。")
        hint.setStyleSheet("color:#a1a1aa;font-size:11px;")
        hint.setWordWrap(True)
        v.addWidget(hint)
        return self._mark_scroll(self._page(f"文件夹（{len(entries)}）", w), ("folders",))

    def _open_folder(self, path, name):
        """点文件夹卡片 → 只看该目录下的影片（在 SQL 层按 file_path 前缀筛）。"""
        if not path:
            return
        base = {"path_prefix": path}
        self.go(lambda: self._wall_page(name, base))

    def _folder_menu(self, name, btn, pos):
        """文件夹（媒体库）右键菜单：三种扫描模式。"""
        menu = uiwin.menu(self)
        a_new = menu.addAction(SCAN_MODE_CN["new"])
        a_fill = menu.addAction(SCAN_MODE_CN["fill"])
        a_over = menu.addAction(SCAN_MODE_CN["overwrite"])
        a_purge = menu.addAction(SCAN_MODE_CN["purge"])
        a_new.triggered.connect(lambda: self._scan_folder(name, "new"))
        a_fill.triggered.connect(lambda: self._scan_folder(name, "fill"))
        a_over.triggered.connect(lambda: self._scan_folder(name, "overwrite"))
        a_purge.triggered.connect(lambda: self._purge_folder(name))
        menu.exec(btn.mapToGlobal(pos))

    def _scan_folder(self, name, mode):
        """按媒体库名找到配置（含路径）→ 先统计数量确认 → 扫描并显示进度。"""
        lib = cfg.get_settings().library(name)
        if not lib:
            QMessageBox.information(
                self, "提示",
                f"文件夹「{name}」没有对应的媒体库配置（可能来自旧版索引）。\n\n"
                "请到「设置 → 服务管理 → 媒体库」新建同名媒体库并设置文件夹后再扫描。")
            return
        paths = [p for p in lib.get("paths", []) if p and os.path.isdir(p)]
        if not paths:
            QMessageBox.information(
                self, "提示",
                f"媒体库「{name}」尚未设置有效（存在）的媒体文件夹，请先在设置里编辑路径。")
            return
        dlg = FolderScanDialog(
            self, lib, mode,
            on_tick=lambda d, t, m, N=name: self._lib_ring(
                N, True, (100 * d / t) if t else 0, m))
        if dlg.exec() != QDialog.Accepted:
            self._lib_ring(name, False)
            return
        self._lib_ring(name, False)          # 扫描结束 → 进度环淡出
        c = dlg.result or {}
        QMessageBox.information(
            self, "扫描完成",
            f"媒体库「{name}」\n" + scan_result_text(c))
        self._refresh_stats()
        self.go(self._view_folders)

    def _view_collections(self):
        """合集页（v1.24.0 反馈 3）：**改成影片墙的样式**，参考「我的收藏」。

        原来是一列朴素的文字按钮；现在每个合集一张**卡片**（拼贴封面 + 名称 + 「共 N 部」），
        点卡片进入该合集的影片墙（与我的收藏同款的 `_wall_page` 分页 + 筛选 + 排序）。
        """
        self.set_backdrop(None)
        cols = db.collections()
        if not cols:
            return self._page("合集", QLabel("暂无合集（nfo 中未包含 <set> 节点）。"))

        # **必须分页**：真机有 7000+ 个合集，一次性建 7000 张卡会直接把界面卡死
        # （v1.24.0 离屏冒烟里就是这么被 SIGTERM 掉的）。走 LazyGrid，每批 48 张。
        # v2.2.1（反馈 1）：改成**窗口化渲染 + 不铺满**，与「文件夹」页同一套观感 ——
        #   原来 `virtual=False` + `kind="folder"`（固定 6 列）+ 铺满，实测列间距 **87px**、
        #   一屏只放得下 6 列；文件夹页是 FlowLayout「按宽度算列 + 间距 14」的 9 列。
        #   虚拟化后列数由宽度算（1920 窗口 → 9 列），卡片左对齐、间距 12，
        #   8000 个合集也只建可视区那几十张卡。
        posters = db.collection_posters([n for n, _c in cols])

        def fetch(off, lim):
            return cols[off:off + lim]

        def make(pair):
            name, n = pair
            card = FolderCard(name, None, int(n), posters.get(name) or [],
                              on_open=lambda _p, _n, N=name: self.go(
                                  lambda: self._wall_page(N, {"collection": N})))
            card.setToolTip(f"{name}\n共 {n} 部\n点击进入该合集的影片墙")
            return card

        grid = LazyGrid(fetch, make, len(cols), kind="folder", batch=48, unit="个",
                        virtual=True, spread=False)
        w = QWidget(); v = QVBoxLayout(w); v.setSpacing(12)
        w.lazy_grid = grid
        v.addWidget(grid)
        hint = QLabel("提示：每个合集一张卡片，封面由该合集前 2 部作品的海报拼贴而成；"
                      "点卡片进入该合集的影片墙（与「我的收藏」同一套分页 / 筛选 / 排序）。"
                      "合集较多时只渲染可视区，滚动即可浏览。")
        hint.setStyleSheet("color:#a1a1aa;font-size:11px;")
        hint.setWordWrap(True)
        v.addWidget(hint)
        return self._mark_scroll(self._page(f"合集（{len(cols)}）", w), ("collections",))

    def _view_directors(self):
        """导演库（v1.24.0 反馈 10）：参考演员库，但**不显示**生日 / 出生地 / 身高 / 胸围 / 三围。

        导演的 nfo 里基本没有这些个人资料（实测 1218 位导演，几乎全是空），
        留着那五行只会让每张卡都是「—」。所以导演卡改为显示：作品数 / 收藏 / 置顶 / 状态。
        """
        s = cfg.get_settings()
        prefs = s.actor_prefs or {}
        filt = dict(prefs.get("filters") or {})
        sort = prefs.get("sort") or "works"
        asc = bool(prefs.get("asc", False))

        bar = FilterSortBar("actor", sort, asc, prefs.get("filters") or {})
        total = db.count_people(role_type="Director", **filt)
        if total <= 0 and not filt:
            return self._page("导演库", QLabel("暂无导演（nfo 中未包含 director 节点）。"))

        def fetch(off, lim):
            return db.query_people(role_type="Director", limit=lim, offset=off,
                                   sort=sort, asc=asc, **filt)

        def make(p):
            return DirectorCard(p, on_open=self._open_actor, on_fav=self._toggle_person_fav,
                                on_pin=self._toggle_person_pin, on_select=self._select_card,
                                main_win=self)

        grid = LazyGrid(fetch, make, total, kind="actor", unit="位", virtual=True)

        def rebuild():
            cfg.get_settings().set_actor_prefs(bar.sort(), bar.asc(), bar.filters())
            self._replace_current(self._view_directors)

        bar.changed.connect(rebuild)

        w = QWidget(); v = QVBoxLayout(w); v.setSpacing(10)
        w.lazy_grid = grid
        w.filter_bar = bar
        v.addWidget(bar)
        v.addWidget(grid)
        hint = QLabel("头像+作品数/别名卡片 · 不显示生日/出身地/身高/胸围/三围/简介（导演资料里本就没有） · "
                      "☆收藏 · 右上角▲置顶 · 双击查看作品")
        hint.setStyleSheet("color:#71717a;font-size:11px;")
        v.addWidget(hint)
        # v1.24.1（反馈 3）：记住「当前人物页」是导演库，收藏 / 置顶后原地重建这一页
        self._people_builder = self._view_directors
        page = self._page(f"导演库（共 {total} 位）", w)
        # v1.31.0（反馈 1）：撤销 v1.30.0 的 A-Z 索引条，直接返回原页面
        return self._mark_scroll(page, ("directors", sort, bool(asc), repr(sorted(filt.items()))))

    # ---------- 智能推荐（v1.24.0 反馈 8） ----------
    def _view_smart(self, force=False):
        self.set_backdrop(None)
        rec = dict(cfg.get_settings().recommend or {})
        algo = "ai" if rec.get("algo") == "ai" else "normal"
        if self._smart_picks and not force and self._smart_algo == algo:
            return self._smart_wall()             # 复用上次结果，不重复算

        page = QWidget()
        v = QVBoxLayout(page); v.setSpacing(10)
        self._smart_tip = QLabel("正在按「我的收藏」的标签与「演员库」里收藏的演员生成推荐…")
        self._smart_tip.setStyleSheet("color:#d4d4d8;font-size:12px;")
        self._smart_tip.setWordWrap(True)
        v.addWidget(self._smart_tip)
        self._smart_bar = QProgressBar()
        self._smart_bar.setRange(0, 100)
        self._smart_bar.setValue(0)
        v.addWidget(self._smart_bar)
        v.addStretch(1)
        self._smart_placeholder = page
        self._smart_algo = algo
        self._start_smart(1)
        return self._page("智能推荐", page)

    def _start_smart(self, page_no):
        w = getattr(self, "_smart_worker", None)
        if w is not None and w.isRunning():
            return
        rec = dict(cfg.get_settings().recommend or {})
        self._smart_worker = SmartWorker(
            page=page_no, limit=int(rec.get("count", 24)), algo=self._smart_algo,
            guides=self._smart_guides, parent=self)
        self._smart_worker.progress.connect(self._on_smart_progress)
        self._smart_worker.done.connect(self._on_smart_done)
        self._smart_worker.start()

    def _on_smart_progress(self, i, n, msg):
        # v1.24.1：推荐在后台跑，用户可能已经切走 → 占位页连同这两个控件已被释放。
        # 不判活的话会对着已析构的 QLabel/QProgressBar 调 setText/setValue，
        # 刷出一堆「Internal C++ object already deleted」。setText 必须判活；setValue 同理。
        tip = getattr(self, "_smart_tip", None)
        if tip is not None and _qt_alive(tip):
            tip.setText(msg)
        bar = getattr(self, "_smart_bar", None)
        if bar is not None and n and _qt_alive(bar):
            bar.setValue(int(i * 100 / max(n, 1)))

    @staticmethod
    def _hydrate_picks(picks):
        """把推荐结果的 id 换成**完整 media 行**（v1.24.1 反馈 1，智能推荐墙海报不显示的根因）。

        推荐引擎取数走 `db.media_for_insight()` —— 那是**分析专用投影**，只有
        id/title/genres/year/rating… 这些列，**没有 poster / fanart / thumb / file_path**。
        直接拿去画卡片：海报一律落到 `placeholder_pixmap()` 变成占位图（看起来「照片没有显示」），
        右下角播放按钮也因为 `playable_media()` 查不到 file_path 而不创建。

        这里按 id 回查完整行，并保留推荐专有的 `score` / `reason`，之后渲染路径与「全部」页
        完全一致 —— 左下角 ☆ 收藏、右下角 ▶ 播放自然都会出现。
        """
        picks = [dict(p) for p in (picks or [])]
        ids = []
        for p in picks:
            try:
                ids.append(int(p.get("id")))
            except (TypeError, ValueError):
                continue
        if not ids:
            return picks
        try:
            full = {int(r["id"]): r for r in db.media_by_ids(ids)}
        except Exception as e:                  # 回填失败也不能让推荐页崩掉
            applog.log(f"[智能推荐] 回填完整行失败：{type(e).__name__}: {e}", "error")
            return picks
        out, miss = [], 0
        for p in picks:
            try:
                row = full.get(int(p.get("id")))
            except (TypeError, ValueError):
                row = None
            if not row:
                miss += 1
                out.append(p)                   # 查不到就原样留着，至少不丢条目
                continue
            m = dict(row)
            for k in ("score", "reason"):       # 推荐专有字段，别被完整行覆盖掉
                if p.get(k) is not None:
                    m[k] = p[k]
            out.append(m)
        if miss:
            applog.log(f"[智能推荐] {miss} 条推荐在 media 表中已不存在（回填时跳过）")
        return out

    def _on_smart_done(self, res):
        self._smart_res = res or {}
        # v1.24.1（反馈 1）：必须回填完整行，否则卡片全是占位图（见 _hydrate_picks）
        self._smart_picks = self._hydrate_picks((res or {}).get("picks", []))
        # 只有当前还停在「加载中」那一页时才换页（用户可能已经点去别处了）。
        # 注意：`_page()` 返回的是 **QScrollArea 包装**，占位页是它的后代，不能直接 is 比较。
        # v1.24.1：占位页可能已被 `_replace_current` 释放 → isAncestorOf 会抛 RuntimeError。
        cur = self.stack.currentWidget()
        holder = getattr(self, "_smart_placeholder", None)
        if (holder is not None and _qt_alive(holder, cur)
                and cur is not None and cur.isAncestorOf(holder)):
            self._replace_current(self._smart_wall)
        applog.log(f"[智能推荐] {self._smart_algo} → {len(self._smart_picks)} 部")

    # v1.35.1：引导芯片在独占行里**默认最多铺这么多条**，多出的折进「展开全部（共 N）」。
    # 模糊匹配一次可能命中上百个标签 / 片商 / 系列，全铺出来会把页面撑得很高。
    GUIDE_CHIP_LIMIT = 14

    def _guide_bar(self, row):
        """把「引导向量」控件**接在工具行里**（v1.34.0 需求 2，位置按用户截图定）。

        需求原文：「换一批旁边加入一个输入框，可以手动增加一个高权重引导向量，
        比如我输入一个艺人名，则本次推荐中该艺人智能推荐的占比就会加强。」

        设计（用户确认）：
        - 位置：**与「换一批」同一行**，输入框放在「换一批」**左侧**；
        - 生效：**本次临时**（不进 `vector_overrides` 表，切页保留、重启即忘）；
        - 维度：**自动识别** —— 先查 people 表（演员/导演），再查标签/片商/系列；
        - 认不出来：给一个维度下拉框让用户自己指定，不让输入白白丢掉。

        参数 `row` 是工具行的 QHBoxLayout；本方法只 `addWidget` 进去，不另起一行。
        工具行左侧的 info 标签会被压窄，所以这里给它设了 `setMinimumWidth(0)`
        兜底（见 `_smart_wall`），窄屏下 info 允许省略、输入框优先。
        """
        lb = QLabel("引导向量")
        lb.setStyleSheet("color:#d4d4d8;font-size:12px;")
        row.addWidget(lb)

        self.guide_edit = QLineEdit()
        self.guide_edit.setObjectName("guide_edit")
        self.guide_edit.setPlaceholderText("艺人 / 标签 / 片商 / 系列，如：さつき芽衣")
        self.guide_edit.setToolTip(
            "输入一个词，本次推荐就会明显偏向它（不写入任何设置，只影响这一批）。\n"
            "支持演员、导演、标签、片商、系列名；输入后会自动识别是哪一类。\n"
            "权重越大越偏向（0.5 = 轻微、2 = 明显、5 以上基本霸屏）。")
        self.guide_edit.setMinimumWidth(150)
        self.guide_edit.setMaximumWidth(300)
        self.guide_edit.returnPressed.connect(self._add_guide)
        row.addWidget(self.guide_edit)

        self.guide_w = QDoubleSpinBox()
        self.guide_w.setObjectName("guide_w")
        self.guide_w.setRange(rec_mod.GUIDE_MIN_WEIGHT, rec_mod.GUIDE_MAX_WEIGHT)
        self.guide_w.setSingleStep(0.5)
        self.guide_w.setDecimals(1)
        self.guide_w.setValue(rec_mod.GUIDE_DEFAULT_WEIGHT)
        # ⚠️ v1.34.1 修复：不要再写 setFixedWidth(72)。
        # QSS 的 `padding: 5px 10px` 已经把内容区收窄，`0.5~10.0` + 1 位小数 +
        # 上下箭头后，这台机器上实测 `minimumSizeHint().width()` 是 **131px**。
        # 原来给 72px 比最小需求少 59px → Qt 把数字与箭头挤在一起，
        # 数字贴边、右侧箭头区被裁（用户截图红框里 `[2.0▾]` 的样子）。
        # 正确做法：按 QSS 放行的宽度给足，并提升为**水平方向可伸展**，
        # 这样字体/DPI 变化时是变宽而不是压缩内容。
        self.guide_w.setMinimumWidth(cfg.SPIN_MIN_W)
        self.guide_w.setMaximumWidth(cfg.SPIN_MAX_W)
        self.guide_w.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        self.guide_w.setToolTip(
            "0.5 = 轻微偏向（约 1/6 命中）\n"
            "2.0 = 明显偏向（约 2/3 命中，默认）\n"
            "5.0 以上 = 基本霸屏")
        row.addWidget(self.guide_w)

        b_add = compact_button("加强", 52, 28, "把输入的关键词加进本次推荐（回车同效）")
        b_add.setObjectName("Primary")
        b_add.clicked.connect(self._add_guide)
        row.addWidget(b_add)

        b_clr = compact_button("清空", 52, 28, "去掉全部引导，回到纯画像推荐（不重新计算）")
        b_clr.setObjectName("Ghost")
        b_clr.clicked.connect(self._clear_guides)
        row.addWidget(b_clr)

        # v1.35.1：已生效的引导 chips + 状态文案**不再挂在工具行里**（见 `_guide_row`）。
        # 根因：模糊匹配一次能命中几十上百个标签 / 片商 / 系列，chips 塞进这条单行 QHBox
        # 后，行的最小宽度被撑到远超可视区 → 右端芯片 / 按钮被裁、整页错位。
        # 现在工具行只留「info + 引导输入框 + 权重 + 加强 / 清空」，宽度恒定。

    def _guide_row(self):
        """v1.35.1：引导芯片与状态文案**独占一整行**（用户截图红框区域）。

        这里是「已生效引导」的落地容器：`guide_chips` 用 FlowLayout 自动换行，
        无论命中多少条、窗口多窄都不会再把工具行顶爆；`guide_state` 单独一行放状态。
        只在 `_smart_wall` 建页时调用一次，之后由 `_refresh_guides()` 原地刷新。
        """
        self._guides_expanded = bool(getattr(self, "_guides_expanded", False))
        self.guide_row = QWidget()
        self.guide_row.setObjectName("guide_row")
        rv = QVBoxLayout(self.guide_row)
        rv.setContentsMargins(0, 2, 0, 0)
        rv.setSpacing(4)

        self.guide_chips = QWidget()
        self.guide_chips.setObjectName("guide_chips")
        self.guide_chips_l = FlowLayout(self.guide_chips, margin=0, spacing=6)
        # FlowLayout 靠 heightForWidth() 上报高度，宿主控件**必须同时声明**支持该特性，
        # 否则外层 QVBoxLayout 只会按「一行」给它高度 → 换行的芯片被裁掉。
        sp = self.guide_chips.sizePolicy()
        sp.setHeightForWidth(True)
        self.guide_chips.setSizePolicy(sp)
        rv.addWidget(self.guide_chips)

        self.guide_state = QLabel("—")
        self.guide_state.setObjectName("guide_state")
        self.guide_state.setStyleSheet("color:#71717a;font-size:11px;")
        self.guide_state.setToolTip("引导向量的当前状态")
        self.guide_state.setWordWrap(True)
        rv.addWidget(self.guide_state)
        return self.guide_row

    def _toggle_guides_expand(self):
        """展开 / 收起全部引导芯片（模糊匹配可能一次命中上百条）。"""
        self._guides_expanded = not bool(getattr(self, "_guides_expanded", False))
        self._refresh_guides()

    def _refresh_guides(self):
        """重刷已生效的引导 chips 与状态文案。"""
        box = getattr(self, "guide_chips", None)
        lay = getattr(self, "guide_chips_l", None)
        if box is None or lay is None or not _qt_alive(box):
            return
        while lay.count():
            it = lay.takeAt(0)
            cw = it.widget()
            if cw is not None:
                cw.setParent(None)
                cw.deleteLater()
        guides = self._smart_guides or []
        # 去重：同一个 token 只出一个 chip
        uniq, seen = [], set()
        for g in list(guides):
            tok = g.get("token")
            if tok in seen:
                continue
            seen.add(tok)
            uniq.append(g)
        # v1.35.1：模糊匹配一次可能命中上百条，全铺出来会把页面撑高。
        # 默认只显示前 GUIDE_CHIP_LIMIT 条，其余折进「展开全部（共 N）」；
        # 展开状态由 self._guides_expanded 记住，跨页面重建不丢。
        limit = int(getattr(self, "GUIDE_CHIP_LIMIT", 14) or 14)
        expanded = bool(getattr(self, "_guides_expanded", False))
        shown = uniq if (expanded or len(uniq) <= limit) else uniq[:limit]
        for g in shown:
            tok = g.get("token")
            chip = QWidget()
            chip.setAttribute(Qt.WA_StyledBackground, True)
            chip.setObjectName("GuideChip")
            hl = QHBoxLayout(chip)
            hl.setContentsMargins(8, 3, 6, 3)
            hl.setSpacing(6)
            dim_cn = rec_mod.dim_cn(g.get("dim") or "")
            lb = QLabel(f"{dim_cn}「{g.get('key') or ''}」× {float(g.get('weight') or 0):g}")
            lb.setStyleSheet("color:#8fc0ff;font-size:11px;")
            hl.addWidget(lb)
            x = compact_button("×", 20, 18, "移除这条引导")
            x.clicked.connect(lambda _c=False, t=tok: self._remove_guide(t))
            hl.addWidget(x)
            lay.addWidget(chip)
        if len(uniq) > limit:
            more = QPushButton("收起" if expanded else f"展开全部（共 {len(uniq)}）")
            more.setObjectName("Ghost")
            more.setCursor(Qt.PointingHandCursor)
            more.setToolTip("显示 / 收起全部引导项")
            more.clicked.connect(self._toggle_guides_expand)
            lay.addWidget(more)
        st = getattr(self, "guide_state", None)
        if st is not None and _qt_alive(st):
            if not uniq:
                st.setText("没有引导 —— 当前完全按「我的收藏」的画像推荐。")
            else:
                # v1.36.0（需求 2）：标出其中有多少条是「中文→日文」翻译出来的 ——
                # 否则用户只会看到一堆日文标签，不知道开关到底有没有生效。
                ja_n = len([g for g in uniq if g.get("_ja")])
                ja_tail = f"，其中 {ja_n} 条由中文→日文翻译得到" if ja_n else ""
                hits = [g for g in uniq if g.get("_hit")]
                if hits:
                    st.setText(f"引导已生效（共 {len(uniq)} 条{ja_tail}），点「换一批」可以看效果。")
                else:
                    st.setText(f"引导已就绪（共 {len(uniq)} 条{ja_tail}），点「换一批」生效。")

    def _guide_ja_enabled(self):
        """「引导向量：输入中文时自动翻译成日文再模糊匹配」开关（v1.36.0 需求 2）。

        读设置里的 ``recommend.guide_ja_translate``；任何读取异常都当「关」——
        绝不因为一个偏好项读失败就把「加强」按钮点崩。
        """
        try:
            return bool(cfg.get_settings().recommend.get("guide_ja_translate", False))
        except Exception:
            return False

    def _add_guide(self):
        """解析输入 → 加进 `_smart_guides` → 重算推荐。

        识别不出来的词：弹一个维度下拉框让用户指定（用户确认过「没命中就给下拉框」）。
        """
        ed = getattr(self, "guide_edit", None)
        if ed is None or not _qt_alive(ed):
            return
        text = (ed.text() or "").strip()
        if not text:
            return
        try:
            w = float(self.guide_w.value())
        except Exception:
            w = rec_mod.GUIDE_DEFAULT_WEIGHT

        # v1.35.0（需求 3）：模糊匹配 —— 输入不必精确命中某个 tag，
        # **所有包含该词的标签 / 片商 / 系列**（以及精确 / 前缀命中的演员 / 导演）
        # 都一并加强。resolve_guide_tokens_fuzzy 返回全部命中项（已去重、上限 300）。
        cands = []
        try:
            cands = rec_mod.resolve_guide_tokens_fuzzy(text)
        except Exception as e:
            applog.log(f"[引导向量] 模糊解析失败：{type(e).__name__}: {e}", "error")

        # v1.36.0（需求 2）：中文 → 日文扩展。开关打开时，把输入词翻成若干日文候选，
        # 每个候选**再跑一遍**同样的模糊匹配，结果并进 cands（只增不减）。
        # 典型：输入「轮奸」→ 译文「輪姦」→ 命中库里所有含「輪姦」的标签；
        #      输入「三上悠亚」→ 译文「三上悠亜」→ 命中这位艺人（字形对照表顺手解决了艺人名）。
        ja_tokens = set()      # 由译文贡献出来的 token（用于在状态行里标注来源）
        ja_hits = []           # [(日文候选, 命中条数)]
        if self._guide_ja_enabled():
            try:
                for ja in gt_mod.translate_zh_to_ja(text):
                    got = rec_mod.resolve_guide_tokens_fuzzy(ja) or []
                    if not got:
                        continue
                    ja_hits.append((ja, len(got)))
                    for item in got:
                        ja_tokens.add(item[0])
                        cands.append(item)
            except Exception as e:
                applog.log(f"[引导向量] 中文→日文扩展失败：{type(e).__name__}: {e}", "error")
            if ja_tokens:
                # 合并去重，**保持原顺序**（原命中在前、译文命中在后），沿用 300 上限
                _seen, _uniq = set(), []
                for item in cands:
                    if item[0] in _seen:
                        continue
                    _seen.add(item[0])
                    _uniq.append(item)
                cands = _uniq[:300]

        if not cands:
            # 认不出来 → 让用户指定维度，再在**那个维度**里直接使用
            kinds = [("tag", "标签"), ("actor", "演员"), ("director", "导演"),
                     ("studio", "片商"), ("series", "系列")]
            items = [f"{cn}" for _k, cn in kinds]
            pick, ok = QInputDialog.getItem(
                self, "没认出这个关键词",
                f"没找到「{text}」对应的艺人 / 标签 / 片商 / 系列。\n"
                f"可以把它当成哪一类？（选定后按该维度直接使用）",
                items, 0, False)
            if not ok:
                return
            k = next((kk for kk, cn in kinds if cn == pick), "tag")
            head = rec_mod.GUIDE_HEAD[k]
            cands = [(head + ":" + text, k, text)]

        added = 0
        for tok, dim, name in cands:
            ent = {"token": tok, "dim": dim, "key": name or tok[2:], "weight": w}
            if tok in ja_tokens:
                ent["_ja"] = True      # v1.36.0：标记「这条是中文→日文翻译出来的」
            # 同一个 token 再加 = 覆盖权重（不做多条叠加，避免误点越点越强）
            self._smart_guides = [g for g in (self._smart_guides or [])
                                  if g.get("token") != tok]
            self._smart_guides.append(ent)
            added += 1
        applog.log(f"[引导向量] 模糊命中 {added} 条（{text}），本次生效共 "
                   f"{len(self._smart_guides)} 条")
        if ja_hits:
            # 让「开关到底有没有生效」在日志里也留痕（真机验收/排查时一眼可查）
            applog.log("[引导向量] 中文→日文扩展：" + "；".join(
                f"{ja} → {n} 条" for ja, n in ja_hits))
        ed.clear()
        self._refresh_guides()
        self._replace_current(lambda: self._view_smart(force=True))

    def _remove_guide(self, token):
        self._smart_guides = [g for g in (self._smart_guides or [])
                              if g.get("token") != token]
        applog.log(f"[引导向量] 移除 {token}")
        self._refresh_guides()
        self._replace_current(lambda: self._view_smart(force=True))

    def _clear_guides(self):
        if not self._smart_guides:
            return
        self._smart_guides = []
        applog.log("[引导向量] 清空全部引导")
        self._refresh_guides()
        self._replace_current(lambda: self._view_smart(force=True))

    def _smart_wall(self):
        self.set_backdrop(None)
        picks = self._smart_picks or []
        res = self._smart_res or {}
        meta = res.get("meta") or {}
        algo = res.get("algo", "normal")
        w = QWidget(); v = QVBoxLayout(w); v.setSpacing(10)

        # v1.24.1（反馈 1）：与「全部」页**同一套**卡片与增量网格（`_grid` → PosterCard），
        # 左下角 ☆ 收藏 / 右下角 ▶ 播放 由 PosterCard 自己按数据决定是否创建。
        grid = self._grid(picks) if picks else None

        tb = QWidget(); tbl = QHBoxLayout(tb)
        tbl.setContentsMargins(0, 0, 0, 0); tbl.setSpacing(8)
        engine = {"ollama": "本地 Ollama 扩词", "builtin": "内置离线联想"}.get(
            res.get("engine", ""), "")
        algo_cn = ("AI 智能算法" + (f"（{engine}）" if engine else "")
                   if algo == "ai" else "普通智能算法")
        info = QLabel(
            f"<b>{algo_cn}</b> · 依据 {meta.get('favorites', 0)} 部收藏影片"
            f"（{meta.get('liked', 0)} 部高分） + {meta.get('fav_people_n', 0)} 位收藏的演员/导演"
            f" · 候选 {res.get('pool', 0):,} 部")
        info.setStyleSheet("color:#d4d4d8;font-size:12px;")
        # v1.35.1：摘要 info **独占一行**（原先在工具行里）。
        # 根因：`QLabel.minimumSizeHint()` 恒等于整段文本宽度、不肯缩；而
        # `setMinimumWidth(0)` 在 Qt 里**等于没设**（0 是默认值，函数无法区分
        # 「显式设成 0」与「没设过」）→ info 实测固定占 531px，工具行最小宽
        # 1081px > 可视区 884px → 右侧控件被推出屏幕、整页错位。
        # 独占一行后：摘要（531px）与工具行控件（约 471px）都在 884px 内完整显示。
        info.setMinimumWidth(0)
        info.setWordWrap(False)

        # ---- v1.34.0（需求 2）：引导向量，接在「换一批」**左侧**同一行 ----
        # 用户截图指定的位置：「换一批旁边加入一个输入框」。
        self._guide_bar(tbl)
        tbl.addStretch(1)      # info 已独占上一行 → 用 stretch 把「换一批」顶到最右

        again = QPushButton("换一批")
        again.setObjectName("Ghost")
        again.setToolTip("避开这一批已推荐过的作品，重新推荐一组")
        again.clicked.connect(lambda: self._replace_current(
            lambda: self._view_smart(force=True)))
        tbl.addWidget(again)
        if grid is not None:
            # 与「全部」页同构：加载更多排在工具行右侧，滚动到底也会自动续载
            tbl.addWidget(grid.more_btn)
            w.lazy_grid = grid
            grid.mark_toolbar_placed()
        v.addWidget(info)               # v1.35.1：推荐依据摘要独占一行
        v.addWidget(tb)
        # v1.35.1：引导芯片 / 状态文案独占工具栏下方一整行（用户截图红框位置），
        # 不再挤在工具行里 —— 模糊匹配命中几十上百条 tag 也不会把界面顶错位。
        v.addWidget(self._guide_row())
        self._refresh_guides()          # 建完立即按 _smart_guides 刷 chips / 状态文案

        if grid is not None:
            v.addWidget(grid)
        else:
            tip = res.get("empty") or "暂时没有推荐结果。"
            lb = QLabel(tip); lb.setWordWrap(True)
            lb.setStyleSheet("color:#8fc0ff;font-size:12px;")
            v.addWidget(lb)

        top = res.get("profile_top") or []
        if top:
            dims = {"t": "标签", "a": "演员", "d": "导演", "s": "片商", "x": "系列"}
            bits = [f"{dims.get(t[0], '?')}「{t[2:]}」" for t, _w in top[:14]]
            basis = QLabel("当前偏好向量权重最高的项：" + "、".join(bits))
            basis.setWordWrap(True)
            basis.setStyleSheet("color:#71717a;font-size:11px;")
            v.addWidget(basis)
        hint = QLabel("鼠标悬停在卡片上可以看到「为什么推荐它」。"
                      "想让推荐更准：给更多片子点 ☆，或在「演员库 / 导演库」里收藏你喜欢的演员与导演；"
                      "也可以到「工具 → 智能推荐」切换普通 / AI 算法，或用「向量编辑」手动加权重。")
        hint.setWordWrap(True)
        hint.setStyleSheet("color:#71717a;font-size:11px;")
        v.addWidget(hint)
        return self._page(f"智能推荐（{len(picks)} 部）", w)

    def _view_actors(self):
        """演员库：分页 + 增量渲染 + 筛选（收藏/置顶/状态/头像）+ 排序（v1.14.0 反馈 5）。"""
        s = cfg.get_settings()
        prefs = s.actor_prefs or {}
        filt = dict(prefs.get("filters") or {})
        sort = prefs.get("sort") or "works"
        asc = bool(prefs.get("asc", False))

        bar = FilterSortBar("actor", sort, asc, prefs.get("filters") or {})
        total = db.count_people(role_type="Actor", **filt)
        if total <= 0 and not filt:
            return self._page("演员库", QLabel("暂无演员（nfo 中未包含 actor 节点）。"))

        def fetch(off, lim):
            return db.query_people(role_type="Actor", limit=lim, offset=off,
                                   sort=sort, asc=asc, **filt)

        def make(p):
            return ActorCard(p, on_open=self._open_actor, on_fav=self._toggle_person_fav,
                             on_pin=self._toggle_person_pin, on_select=self._select_card,
                             main_win=self)

        grid = LazyGrid(fetch, make, total, kind="actor", unit="位", virtual=True)

        def rebuild():
            cfg.get_settings().set_actor_prefs(bar.sort(), bar.asc(), bar.filters())
            self._replace_current(self._view_actors)

        bar.changed.connect(rebuild)

        w = QWidget(); v = QVBoxLayout(w); v.setSpacing(10)
        w.lazy_grid = grid
        w.filter_bar = bar
        v.addWidget(bar)
        v.addWidget(grid)
        hint = QLabel("头像+信息卡片 · 现役绿/退役黄 · ☆收藏 · 右上角▲置顶 · 单击选中 / 双击查看")
        hint.setStyleSheet("color:#71717a;font-size:11px;")
        v.addWidget(hint)
        # v1.24.1（反馈 3）：进入演员库 → 收藏/置顶后就重建演员库（别重建到导演库去）
        self._people_builder = self._view_actors
        page = self._page(f"演员库（共 {total} 位）", w)
        # v1.31.0（反馈 1）：撤销 v1.30.0 的 A-Z 索引条，直接返回原页面
        # v2.1.6：位置记忆键（改了排序/筛选就是另一批人，不该还原旧偏移）
        return self._mark_scroll(page, ("actors", sort, bool(asc), repr(sorted(filt.items()))))

    # ---------- 卡片选中（强调色流光 + 外发光，全局唯一） ----------
    def _select_card(self, card):
        if self._selected_card is card:
            # 同一张卡被重复点：活着的直接返回（H33 就是钉这条）；
            # 但它可能**已经析构**（换页 / 扫描刷新后事件队列里残留的鼠标事件），
            # 那就把悬空引用清掉再往下走 —— 保证 `_selected_card` 不改「活的卡 或 None」。
            if card is not None and not _qt_alive(card):
                self._selected_card = None
            else:
                return
        old = self._selected_card
        if old is not None:
            try:
                old.set_selected(False)
                old.setGraphicsEffect(None)     # 摘掉外发光（Qt 会连带删掉旧 effect）
            except RuntimeError:
                pass
        # 目标卡片也可能已被换页 / 刷新析构（事件队列里残留的鼠标事件）——
        # **先判存活再记账**，否则 `_selected_card` 会留下悬空引用。
        if card is None or not _qt_alive(card):
            self._selected_card = None
            return
        self._selected_card = card
        card.set_selected(True)
        self._apply_card_glow(card)

    def _apply_card_glow(self, card):
        """给选中的卡片挂一层真正「向外扩散」的光晕（v1.25.0 反馈 5）。

        卡片 paintEvent 里那圈描边是画在控件内部的，超出边界的部分会被裁掉，
        所以只能算「内发光」；要让光溢到卡片之外，得靠 QGraphicsDropShadowEffect
        （blur radius 撑开模糊半径、offset 归零 = 四周均匀发光）。
        effect 由卡片自己持有（setGraphicsEffect 会转移所有权），页面重建时随卡片一起销毁。
        """
        if not _qt_alive(card):
            return
        r, g, b = ACCENT_RGB
        try:
            eff = QGraphicsDropShadowEffect(card)
            eff.setBlurRadius(38)
            eff.setOffset(0, 0)
            eff.setColor(QColor(r, g, b, 215))
            card.setGraphicsEffect(eff)
            card.raise_()
        except RuntimeError:
            pass

    # ---------- 演员 / 导演收藏 · 置顶 ----------
    def _toggle_person_fav(self, person):
        db.toggle_person_favorite(person["id"])
        QTimer.singleShot(0, self._refresh_people)

    def _toggle_person_pin(self, person):
        db.toggle_person_pinned(person["id"])
        QTimer.singleShot(0, self._refresh_people)

    def _refresh_people(self):
        """收藏 / 置顶后**原地重排当前所在的人物页**（v1.24.1 反馈 3）。

        原来这里硬编码 `_view_actors` —— 在「导演库」点 ☆ 或 ▲ 之后，页面会被整页换成
        演员库，用户看起来就是「点收藏跳到了演员库」。现在记住进入的是哪个页面，原地重建。
        """
        self._replace_current(self._people_builder or self._view_actors)

    # 兼容旧调用点（v1.24.0 及以前的名字）
    _refresh_actors = _refresh_people

    def _replace_current(self, builder):
        """原地替换当前页面（不污染导航历史），用于收藏/置顶后重排。"""
        widget = builder()
        if widget is None:
            return
        old = self.stack.currentWidget()
        self.stack.addWidget(widget)
        self.stack.setCurrentWidget(widget)
        if old:
            # v1.46.2：removeWidget 只是"摘出栈"，不会隐藏也不会销毁 ——
            # 被摘下的页面会变成**无父顶层窗口**（用户截到的那个空白「流明盒」小窗）。
            self.stack.removeWidget(old)
            try:
                old.hide()
                old.setParent(None)
                old.deleteLater()
            except RuntimeError:
                pass
            old.deleteLater()      # v1.14.0：原来只 remove 不回收，切多次会堆积页面
        self._selected_card = None

    def _view_actor_detail(self, pid):
        p = db.get_person(pid)
        if p:
            self.set_backdrop(p.get("photo_path") or p.get("thumb"))
        works = db.person_works(pid)
        w = QWidget(); v = QVBoxLayout(w); v.setSpacing(12)
        hw = QWidget(); head = QHBoxLayout(hw); head.setContentsMargins(0, 0, 0, 0)
        img = QLabel(); img.setPixmap(circle_pixmap(p.get("photo_path") or p.get("thumb"), 150))
        img.setFixedSize(150, 150)
        head.addWidget(img)
        info = QVBoxLayout()
        # v1.23.0（反馈 1）：演员名字旁加 ☆收藏 / ▲置顶（与 people 表 favorite/pinned 同步）
        name_row = QHBoxLayout(); name_row.setSpacing(8)
        name_row.addWidget(self._h1(p["name"]))
        _fav_on = bool(p.get("favorite"))
        _pin_on = bool(p.get("pinned"))
        fav_btn = compact_button("★ 已收藏" if _fav_on else "☆ 收藏", 96, 26,
                                 "加入 / 取消收藏该演员")
        fav_btn.clicked.connect(lambda _c: self._toggle_actor_fav(pid))
        pin_btn = compact_button("▲ 已置顶" if _pin_on else "△ 置顶", 96, 26,
                                 "置顶 / 取消置顶该演员")
        pin_btn.clicked.connect(lambda _c: self._toggle_actor_pin(pid))
        name_row.addWidget(fav_btn); name_row.addWidget(pin_btn)
        name_row.addStretch(1)
        info.addLayout(name_row)
        if p.get("alias"):
            al = QLabel("别名：" + str(p["alias"]))
            al.setWordWrap(True)
            # v2.0.7（反馈 1）：用户原话「别名改成白色」。
            # 原来这里是链接蓝 `#66a9ff`（当年为了在深底上抢眼），但别名不是可点链接，
            # 蓝色会让人误以为能点；而且和上下几行的正文不同色，整块信息看着发散。
            # 用与正文一致的近白 `#fafafa`（与 `NAME_UNKNOWN` 同一个白）。
            al.setStyleSheet("color:#fafafa;")
            info.addWidget(al)
        # 状态（现役 / 退役 / 未知）手动切换；未手动设置的按「作品年份」推断
        st = (p.get("status") or "").strip()
        shown = _person_status(p)
        stat_row = QHBoxLayout()
        stat_row.setSpacing(6)
        stat_lbl = QLabel("状态：")
        stat_lbl.setStyleSheet("color:#a1a1aa;")
        stat_row.addWidget(stat_lbl)
        for val, txt in (("现役", "现役"), ("退役", "退役"), ("", "未知")):
            # v1.23.0（反馈 1）：改用 compact_button。全局 QPushButton{padding:7px 14px} 会把
            # 26px 高的按钮内容区压到 12px，字形上下被裁 —— 即「按钮没用显示全」的根因。
            # ghost=False 高亮「当前判定」（手动值优先，否则按作品年份推断），与卡片配色一致。
            b = compact_button(txt, 60, 26, ghost=(shown != val))
            b.clicked.connect(lambda _c, vv=val: self._set_actor_status(pid, vv))
            stat_row.addWidget(b)
        hint = QLabel("当前判定：%s%s" % (shown or "未知",
                                    "（手动）" if st else "（按作品年份推断）"))
        hint.setStyleSheet("color:#a1a1aa;font-size:11px;")
        stat_row.addWidget(hint)
        stat_row.addStretch(1)
        info.addLayout(stat_row)

        facts = []
        if p.get("birthday"):
            facts.append("出生 " + str(p["birthday"]))
        if p.get("romaji"):
            facts.append(str(p["romaji"]))
        meta = _parse_meta(p.get("meta"))
        addr = _clean_meta_value(meta.get("出身地") or meta.get("出生地") or "")
        if addr:
            facts.append("出身地 " + addr)
        height = _clean_meta_value(meta.get("身高") or "")
        if height:
            facts.append("身高 " + height)
        bust, waist, hip = _parse_size(meta.get("尺寸", ""))
        cup = _parse_cup(meta.get("尺寸", ""), *(meta.get(k, "") for k in _CUP_META_KEYS))
        if bust or waist or hip or cup:
            sz = []
            if bust:
                sz.append(f"胸{bust}")
            if waist:
                sz.append(f"腰{waist}")
            if hip:
                sz.append(f"臀{hip}")
            # v1.31.0（反馈 2）：罩杯写在三围最前面（`三围 H 胸88·腰56·臀84`）
            seg = "·".join(sz)
            facts.append("三围 " + ((cup + " " + seg) if cup and seg else (cup or seg)))
            if bust:
                facts.append(f"胸围 {bust}cm")
        facts.append(f"参演作品 {len(works)} 部")
        info.addWidget(QLabel("　·　".join(facts)))
        if p.get("bio"):
            b = QLabel(str(p["bio"])); b.setWordWrap(True); info.addWidget(b)
        if p.get("source"):
            src = QLabel(f"资料补全：{p.get('source')}　{p.get('scraped_at') or ''}")
            src.setStyleSheet("color:#a1a1aa;font-size:11px;")
            src.setWordWrap(True)
            info.addWidget(src)
        info.addItem(QSpacerItem(10, 10, QSizePolicy.Minimum, QSizePolicy.Expanding))
        head.addLayout(info)
        v.addWidget(hw)
        t = QLabel("全部作品"); t.setStyleSheet("font-size:16px;font-weight:bold;color:#ecedee;")
        v.addWidget(t)
        v.addWidget(self._grid(works))
        return self._page(None, w)

    def _open_media(self, media):
        m = media or {}
        self.set_backdrop(m.get("fanart") or m.get("poster"))
        self.go(lambda: HeroView(media, on_open_actor=self._open_actor,
                                 on_back=self._back, on_changed=self._refresh_stats,
                                 on_open_actors=lambda: self.go(self._view_actors),
                                 on_person_replaced=lambda old, new: self._after_person_replaced(old, new)))

    def _play_media(self, media):
        """卡片右下角播放按钮：**不进详情页**，直接调本地播放器播放（v1.17.0，反馈 3）。"""
        m = media or {}
        res = player_mod.launch(m.get("file_path") or "")
        if res.get("ok"):
            if m.get("id") is not None:
                db.mark_played(m["id"])     # 与详情页播放口径一致：计入「最近播放 / 观看次数」
                m["play_count"] = (m.get("play_count") or 0) + 1
            self._toast(res.get("msg", "已开始播放"))
        else:
            QMessageBox.warning(self, "播放失败", res.get("msg", "无法打开播放器"))

    def _toggle_favorite_card(self, media):
        """卡片左下角星标：切收藏（与详情页同一口径：db.toggle_favorite），
        并就地改写这条 media 的 favorite —— 卡片据此刷新星标，不必重建整个列表。"""
        mid = (media or {}).get("id")
        if mid is None:
            return
        new = db.toggle_favorite(mid)
        media["favorite"] = new
        self._toast("已加入收藏" if new else "已取消收藏")
        self._refresh_stats()          # 只刷新左下角统计与侧边栏计数，不重建当前页

    def _open_actor(self, person):
        pid = person.get("id")
        if pid:
            self.go(lambda: self._view_actor_detail(pid))

    def _after_person_replaced(self, old_person, new_person):
        """详情页右键搜索点选 → 已把本片该位演员/导演替换为所选人（v1.40.14）。

        真正的写库（db.replace_media_person）与「演职人员信息」就地刷新在
        HeroView._apply_person_replace 里完成；这里只做状态栏提示。
        """
        old_name = (old_person or {}).get("name") or "原演员/导演"
        new_name = (new_person or {}).get("name") or "所选人"
        try:
            self._toast(f"已把本片「{old_name}」替换为「{new_name}」")
        except Exception:
            pass

    def _set_actor_status(self, pid, val):
        db.update_person(pid, only_missing=False, status=val)
        self.go(lambda: self._view_actor_detail(pid))

    # v1.23.0（反馈 1）：详情页 ☆收藏 / ▲置顶，与 people 表同步（和演员库卡片同一份数据）
    def _toggle_actor_fav(self, pid):
        db.toggle_person_favorite(pid)
        self.go(lambda: self._view_actor_detail(pid))

    def _toggle_actor_pin(self, pid):
        db.toggle_person_pinned(pid)
        self.go(lambda: self._view_actor_detail(pid))

    # ---------- 动作 ----------
    def _do_search(self):
        """顶栏搜索 → **结果页**（v2.1.1，反馈 27 修「搜不全」）。

        原来的坑：这里调 `db.search_media(kw, person=..., top_only=True)` **不传 limit**，
        吃的是 `database.search_media()` 的默认 `limit=500`，然后 `_grid(items)` 把 500 条
        一次性塞进内存网格 —— 于是：
          · 「パンスト」真实命中 **2339** 条，界面只渲染前 500 条；
          · 没有任何「还有 1315 条」的提示，滚动条也到底了，用户看到最后一张是
            `DLDSS-484`（按标题排序的第 500 行）就以为搜索完成。
        现在改走 `_wall_page()` 那条**真分页**链路：`offset/limit` 下推到 SQL +
        `count_media()` 取真总数写进标题「（N 部）」+ 滚到底自动续载 + 可排序筛选。
        `persist=False` 保证在搜索页调排序不会污染影片墙的偏好。
        """
        raw = self.search.text().strip()
        kw, person = raw, None
        if "@" in raw:
            kw, person = raw.split("@", 1)
            kw = kw.strip()
            person = person.strip() or None
        # keyword / person 都是 search_media() 与 count_media() 的显式形参，
        # 放进 base 后由 _wall_page 的 **filt 直接绑过去，两边条件完全一致。
        base = {"keyword": kw}
        if person:
            base["person"] = person
        title = f"搜索：{raw or '（空）'}"
        # 总数在页面里算（`on_total`）→ 只扫一遍全表；数出来了再报「搜索到 N 条」
        # `filters={}`：搜索**不继承**影片墙上残留的筛选（否则用户在影片墙筛了「2020 年」，
        # 再来搜关键词，结果只出 2020 年的，还会把命中数算成 0 —— 语义与旧版一致：
        # 顶栏搜索就是在**全库**里按关键词找）。
        # `sort/asc` 也**显式给死**：影片墙的偏好可能是「随机」，而搜索结果按随机排
        # 既难找、又让「第几页」变得不可预期。旧版 `search_media()` 用的就是
        # `sort_title` 升序，这里保持同一条；用户仍可在结果页自己换排序（不写偏好）。
        self.go(lambda: self._wall_page(
            title, base, sort="sort_title", asc=True, filters={}, persist=False,
            on_total=lambda n: self._toast(f"搜索到 {n} 条结果")))

    def _scan(self):
        root = QFileDialog.getExistingDirectory(self, "选择媒体库根目录")
        if not root:
            return
        # 顶栏的「扫描媒体库」不指定库名 → 反查这个目录属于哪个媒体库，好把进度环挂到它旁边
        name = self._lib_for_path(root)
        if name:
            self._lib_ring(name, True, 0, f"正在扫描：{root}")
        self._scan_begin(name or os.path.basename(root.rstrip("\\/")), 1)
        self._worker = ScanWorker([root], library_name=name)
        self._worker.progress.connect(self._on_scan_msg)
        self._worker.tick.connect(
            lambda d, t, m, N=name: self._on_scan_tick(N, d, t, m))
        self._worker.live.connect(self._on_scan_live)
        self._worker.done.connect(
            lambda c, N=name: (N and self._lib_ring(N, False), self._scan_end(),
                               self._on_scan_done(c)))
        self._worker.start()

    def _lib_for_path(self, path):
        """目录 → 它所属的媒体库名（没有就返回 None）。"""
        if not path:
            return None
        p = os.path.abspath(path).rstrip("\\/").lower()
        for lib in cfg.get_settings().libraries:
            for q in (lib.get("paths") or []):
                q2 = os.path.abspath(q).rstrip("\\/").lower() if q else ""
                if q2 and (p == q2 or p.startswith(q2 + os.sep)
                           or q2.startswith(p + os.sep)):
                    return lib["name"]
        return None

    _MODE_CN = {"new": "新添加和修改的", "fill": "补充缺失", "overwrite": "全部并覆盖"}
    _NEW_LIB_TEXT = "＋ 新建媒体库"

    def _scan_library_cat(self, lib, mode):
        paths = [p for p in lib.get("paths", []) if p and os.path.isdir(p)]
        if not paths:
            QMessageBox.information(
                self, "提示",
                f"媒体库「{lib['name']}」尚未设置媒体文件夹，请先右键「编辑」添加。")
            return
        # v1.46.13：不再弹「正在扫描：…」的 toast —— 底部状态栏那条常驻文字已经
        # 把库名 + 模式 + 路径数都写上了，两处并排会显得重复，而且 toast 4s 后消失
        # 会让旁边那行文字左右跳一下。
        applog.log(f"扫描：{lib['name']} mode={mode} paths={paths}")
        name = lib["name"]
        self._lib_ring(name, True, 0, f"正在扫描「{name}」…")
        # v1.46.13（反馈 1/2/3）：paths 保持媒体库配置里的原顺序（=「编辑媒体库」里的
        # 「顺序即扫描优先级，自上而下依次扫描」），ScanWorker 逐条串行、一条扫完才下一条。
        self._scan_begin(name, len(paths), self._MODE_CN.get(mode, mode))
        self._worker = ScanWorker(paths, library_name=name, mode=mode)
        # 逐条文字只弹异常/回退（正常条目由底部状态栏显示，不再每秒刷 toast）
        self._worker.progress.connect(self._on_scan_msg)
        # v1.24.0（反馈 11）：进度环跟着扫描走 —— 库名旁边转圈 + 显示百分比
        # v1.46.13：同一个信号顺便驱动底部「扫描情况」文字 + 进度条
        self._worker.tick.connect(
            lambda d, t, m, N=name: self._on_scan_tick(N, d, t, m))
        # v1.38.0 修复反馈：依次扫描过程中也要实时刷新首页数量（侧栏库名（N）/统计/首页列表）
        # v1.46.13（反馈 2）：并且要**边扫边把新片显示出来**，不等某一路径 / 全部扫完
        self._worker.live.connect(self._on_scan_live)
        self._worker.done.connect(
            lambda c, n=name: (self._lib_ring(n, False), self._scan_end(),
                               self._on_cat_scan_done(c, n)))
        self._worker.start()

    def _on_cat_scan_done(self, counts, name):
        if counts.get("error"):
            QMessageBox.warning(self, "扫描出错", counts["error"])
            return
        QMessageBox.information(
            self, "扫描完成",
            f"媒体库「{name}」\n" + scan_result_text(counts))
        self._refresh_stats()
        lib = cfg.get_settings().library(name)
        if lib:
            self.go(lambda: self._lib_view(lib))

    # ---------- 扫描并删除失效的（v1.15.0 反馈 1） ----------
    def _purge_library(self, lib):
        """对媒体库执行「扫描并删除失效的」：删除索引里但磁盘已不存在的记录。"""
        paths = [p for p in lib.get("paths", []) if p and os.path.isdir(p)]
        n = db.count_media(library=lib["name"])
        if QMessageBox.question(
            self, "扫描并删除失效的",
            f"将对媒体库「{lib['name']}」（共 {n} 条索引）执行检查：\n"
            f"任何「索引里存在、但磁盘文件已不存在」的记录都会被删除"
            f"（磁盘上的文件本身不会被改动）。\n\n确定继续？",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        self._toast(f"正在检查失效记录：{lib['name']}")
        # v1.24.0（反馈 11）：失效检查也算「该库正在刷新」→ 进度环转起来（无总数 → 转圈态）
        name = lib["name"]
        self._lib_ring(name, True, 0, f"正在检查失效记录：{name}")
        self._purge_worker = PurgeWorker(name, paths)
        self._purge_worker.progress.connect(
            lambda m, N=name: (self._toast(m),
                               self._lib_ring(N, True, 0, m)))
        self._purge_worker.done.connect(
            lambda c, nm=lib["name"]: self._on_purge_done(c, nm))
        self._purge_worker.start()

    def _purge_folder(self, name):
        lib = cfg.get_settings().library(name)
        if not lib:
            QMessageBox.information(
                self, "提示",
                f"文件夹「{name}」没有对应的媒体库配置（可能来自旧版索引）。\n\n"
                "请到「设置 → 服务管理 → 媒体库」新建同名媒体库并设置文件夹后再扫描。")
            return
        self._purge_library(lib)

    def _on_purge_done(self, res, name):
        self._lib_ring(name, False)            # 失效检查结束 → 进度环淡出
        if res.get("error"):
            QMessageBox.warning(self, "扫描并删除失效的", res["error"])
            return
        removed = res.get("removed", 0)
        QMessageBox.information(
            self, "扫描并删除失效的",
            f"媒体库「{name}」\n已删除 {removed} 条失效记录（磁盘文件未改动）。")
        self._refresh_stats()
        lib = cfg.get_settings().library(name)
        if lib:
            self.go(lambda: self._lib_view(lib))

    def _open_settings(self):
        """打开设置窗口（**非模态**，v1.14.0 反馈 7）。

        原来用 `dlg.exec()` 模态阻塞：设置窗口开着时主界面完全不能操作，
        设置里跑一次扫描也只能干等。现在改为非模态 —— 设置开着的同时仍可正常
        浏览、搜索、切页、播放；重复点「设置」只是把已开的窗口抬到最前。
        """
        dlg = getattr(self, "_settings_dlg", None)
        if dlg is not None:
            try:
                if dlg.isVisible():
                    dlg.raise_()
                    dlg.activateWindow()
                    return
            except RuntimeError:            # C++ 对象已销毁
                pass
        SettingsDialog, _LED = _ui_settings()
        dlg = SettingsDialog(self, on_changed=self._apply_settings)
        dlg.setModal(False)
        dlg.setWindowModality(Qt.NonModal)
        self._settings_dlg = dlg
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()

    def _on_scan_live(self):
        """扫描进行中：就地刷新侧栏计数 + 当前页（首页列表 / 影片墙）。

        v1.22.0（反馈 4）起只刷首页；v1.46.13（反馈 2）补上**影片墙** —— 原来站在媒体库
        页面看扫描，卡片一张都不会动，必须等整条路径扫完（甚至全部扫完）切页才出现。
        """
        self._refresh_stats()          # 左侧媒体库「（N）」实时更新
        cur = self.stack.currentWidget()
        if isinstance(cur, HomeListView):
            cur.live_refresh()
            return
        grid = None
        try:
            inner = cur.widget() if isinstance(cur, QScrollArea) else cur
            grid = getattr(inner, "lazy_grid", None) if inner is not None else None
            # ⚠ 影片墙的网格**不在** scroll.widget() 上：`_page()` 把 body（w，
            # w.lazy_grid = grid）再套进一层 host 放进滚动区 → 从 inner 上取恒为 None
            # （`_apply_settings` 里那段同款判断其实一直是空转）。这里补一条 findChildren，
            # 与 `_page()` 自己挂滚动条用的是同一条找法。
            if grid is None and inner is not None:
                found = inner.findChildren(LazyGrid)
                grid = found[0] if found else None
        except Exception:
            grid = None
        if grid is None or not hasattr(grid, "live_reload"):
            return
        # 影片墙重建一窗卡要查一次库（count + 一屏 54 行 + 建卡），节流到 2.0s ——
        # scanner 的 live 是 1.2s 一次，两者错开成「约每 2.4s 换一窗」，够实时又不抢 CPU
        now = time.monotonic()
        if now - getattr(self, "_wall_live_at", 0.0) < 2.0:
            return
        self._wall_live_at = now
        try:
            grid.live_reload()
        except Exception:
            return
        # 标题里的「（N 部）」跟着走 —— 侧栏计数已经刷了，标题不刷会与它矛盾
        try:
            lbl = getattr(cur, "title_lbl", None)
            tpl = getattr(cur, "title_tpl", None)
            if lbl is not None and tpl:
                lbl.setText(f"{tpl[0]}（{grid.total} {tpl[1]}）")
        except Exception:
            pass

    def _on_scan_done(self, counts):
        if counts.get("error"):
            QMessageBox.warning(self, "扫描出错", counts["error"]); return
        QMessageBox.information(self, "扫描完成", scan_result_text(counts))
        self._refresh_stats()
        self.go(self._view_home)

    def _apply_settings(self):
        # v1.24.0（反馈 8）：工具里改了算法 / 数量 / 维度开关 / 向量权重 → 作废推荐缓存
        self._smart_picks = []
        self._smart_algo = None
        # 重建侧边栏（导航显隐/顺序、媒体库列表）
        self.h_layout.removeWidget(self.sidebar)
        self.sidebar.deleteLater()
        self.sidebar = self._build_sidebar()
        self.h_layout.insertWidget(0, self.sidebar)
        self._refresh_stats()
        # 外观（磨砂玻璃浓度 / 经典暗色）
        self._apply_appearance()
        # 应用内容卡片 / 首页模块设置：刷新首页
        cur = self.stack.currentWidget()
        if isinstance(cur, HomeListView):
            self.go(self._view_home)
        else:
            # v1.46.0：性别符号开关变化 → 当前若是演员/导演库（或影片墙）就地重建
            try:
                inner = cur.widget() if isinstance(cur, QScrollArea) else None
                _lg = getattr(inner, "lazy_grid", None) if inner is not None else None
                if _lg is not None and getattr(_lg, "_kind", "") == "actor":
                    self.go(self._view_actors)
            except Exception:
                pass

    # ---------- 后台扫描任务 ----------
    def _start_bg_task(self):
        self._bg_timer = QTimer(self)
        self._bg_timer.timeout.connect(self._bg_check)
        self._bg_last_run = ""
        s = cfg.get_settings()
        if s.background.get("enabled"):
            self._bg_timer.start(60 * 1000)

    def _bg_check(self):
        s = cfg.get_settings()
        if not s.background.get("enabled"):
            self._bg_timer.stop()
            return
        now = datetime.now()
        if now.strftime("%H:%M") != s.background.get("time", "03:00"):
            return
        freq = s.background.get("frequency", "每天")
        today = now.strftime("%Y-%m-%d")
        last = self._bg_last_run
        if freq == "每天":
            ok = True
        elif freq == "每周":
            ok = (not last) or (now - datetime.strptime(last, "%Y-%m-%d")).days >= 7
        else:  # 每月
            ok = (not last) or (now - datetime.strptime(last, "%Y-%m-%d")).days >= 28
        if not ok or last == today:
            return
        self._bg_last_run = today
        libs = s.libraries
        target = s.background.get("library", "")
        if target:
            libs = [x for x in libs if x["name"] == target]
        if not libs:
            return
        self._bg_queue = list(libs)
        self._bg_scan_next()

    def _bg_scan_next(self):
        if not getattr(self, "_bg_queue", None):
            self._refresh_stats()
            return
        lib = self._bg_queue.pop(0)
        # v1.46.13：后台定时扫描没有界面 → quiet=True，不算百分比、不发 tick（省掉空转）
        w = ScanWorker(lib.get("paths", []), library_name=lib["name"], mode="new",
                       quiet=True)
        w.done.connect(lambda c: self._bg_scan_next())
        # v1.38.0 修复反馈：后台定时扫描也要实时刷新首页数量
        w.live.connect(self._on_scan_live)
        w.start()

    def _refresh_stats(self):
        s = db.stats()
        # v1.27.0（反馈 2）：4 行压成 2 行 —— 侧栏底部的竖向空间要让给「实时状态」面板。
        self.stat_label.setText(f"电影 {s['movies']} · 剧集 {s['tvshows']}\n"
                                f"分集 {s['episodes']} · 演员 {s['people']}")
        # 侧边栏媒体库名称后的总数同步刷新（v1.14.0 反馈 2）
        self._lib_counts = db.library_counts()
        for name, btn in getattr(self, "_lib_btns", {}).items():
            n = self._lib_counts.get(name)
            btn.setText(f"{name}（{n}）" if n is not None else name)

    def _refresh_view(self):
        """顶栏「刷新」：既刷新左下角统计，也重绘当前页面。

        v1.13.0 修复反馈「左下角数量刷新了也没更新」——此前「刷新」只是重载首页，
        `stat_label` 根本没重算，于是数字看着永远不变。
        """
        self._refresh_stats()
        if 0 <= self._nav_i < len(self._nav):
            self.go(self._nav[self._nav_i], push=False)
        else:
            self.go(self._view_home)
        self._toast("已刷新")

    def paintEvent(self, e):
        """v1.43.4（反馈 2 · 彻底修）：先给整窗铺一层**不透明底**，再走默认绘制。

        为什么 QSS 的 `QMainWindow{background:...}` 还不够：状态栏、中央控件之外的
        像素只有在「QSS 样式确实覆盖到」时才有底色；样式表重载瞬间、子控件局部重绘、
        或者某些 DPI / 主题组合下，Qt 可能只重绘子控件区域，**没被覆盖的窗口表面
        就是未初始化的黑**。这里自己 fillRect 一次，任何空隙都落在一个确定的深色上。
        """
        try:
            _p = QPainter(self)
            _p.fillRect(self.rect(), QColor(10, 10, 11))
            _p.end()
        except Exception:
            pass
        super().paintEvent(e)

    def changeEvent(self, e):
        """v1.43.0（反馈 5）：「在资源管理器中显示」后底部变黑。

        根因是 **QMainWindow 原先 `background: transparent` + 窗口不透明** ——
        状态栏那条半透明底色下面根本没有被绘制过的像素；外部窗口（资源管理器）
        盖住再露出来时 Qt 只做局部重绘，未初始化区域就露出黑色。
        QSS 已改成不透明底色，这里再补一道保险：激活状态变化后主动整窗重绘一次
        （只做 update()，不阻塞；事件循环下一轮合并重绘）。
        """
        try:
            if e.type() == QEvent.ActivationChange:
                QTimer.singleShot(0, self._repaint_shell)
        except Exception:
            pass
        super().changeEvent(e)

    def _repaint_shell(self):
        """整窗 + 状态栏 + 底衬一起重绘（v1.43.0）。"""
        for w in (getattr(self, "veil", None), self.centralWidget(),
                  self.statusBar(), self):
            try:
                if w is not None:
                    w.update()
            except Exception:
                pass

    def closeEvent(self, e):
        t = getattr(self, "_bg_timer", None)
        if t is not None:
            try:
                t.stop()
            except Exception:
                pass
        # 非模态设置窗口（v1.14.0）随主窗口一起关闭
        dlg = getattr(self, "_settings_dlg", None)
        if dlg is not None:
            try:
                dlg.close()
            except Exception:
                pass
        # 侧栏「实时状态」的采样线程（v1.27.0）：进程级单例，这里统一停一次。
        # 注意**不要**让面板自己去 stop() —— 侧栏会被 _apply_settings() 反复重建，
        # 线程若挂在面板下，重建时就会「连同运行中的 QThread 一起被销毁」而 abort 进程。
        try:
            sysmon.stop_shared_worker()
        except Exception:
            pass
        # 等待可能正在跑的后台扫描线程结束
        for attr in ("_worker", "_bg_scan_thread"):
            wk = getattr(self, attr, None)
            if wk is not None and getattr(wk, "isRunning", lambda: False)():
                try:
                    wk.wait(3000)
                except Exception:
                    pass
        super().closeEvent(e)

