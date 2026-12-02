# -*- coding: utf-8 -*-
"""Emby 风格详情页：全宽 fanart 横幅 + 元数据 + 操作按钮 + 圆形演员行 + 文件信息。"""
import os
from collections import OrderedDict      # v2.3.0：封面加载的两级优先队列

from PySide6.QtCore import (Qt, QRectF, QRect, QPoint, QPointF, QSize, QTimer, QEvent,
                            QObject, Signal, QThreadPool, QRunnable, QBuffer, QByteArray)
from PySide6.QtGui import (QPixmap, QPainter, QColor, QPen, QLinearGradient, QFont,
                           QTextLayout, QFontMetrics, QPainterPath, QAction, QCursor,
                           QImage, QImageReader)
from PySide6.QtWidgets import (
    QWidget, QLabel, QVBoxLayout, QHBoxLayout, QPushButton, QScrollArea,
    QFrame, QMenu, QMessageBox, QApplication, QDialog, QDoubleSpinBox,
    QGridLayout, QLayout, QSizePolicy, QLineEdit, QListWidget,
    QListWidgetItem, QInputDialog, QAbstractSpinBox, QAbstractButton,
)


def accent_rgb():
    """当前主题高亮色（默认 #e4587c）。

    `ui_hero` 不 import `main_window`（会成环），直接问 config —— 与
    `style.qss` 里 `__ACCENT__` 用的是同一个真源。
    """
    try:
        a = (cfg.get_settings().appearance or {}).get("accent")
        return QColor(str(a)) if a else QColor("#e4587c")
    except Exception:
        return QColor("#e4587c")

import database as db
import media_meta as mm
import player as player_mod
import nfo_parser as nfo_mod
import scanner as scanner_mod
import config as cfg            # v2.0.2：数值框最小宽度统一走 cfg.SPIN_MIN_W（叶子模块，不成环）
import uiwin                    # v2.0.12：右键菜单圆角外要真透明（否则一圈黑框）


# ---------- 图像辅助 ----------
def _decode_from_bytes(data, w, h):
    """从内存字节解码到目标尺寸（**纯 CPU，不碰磁盘**）。"""
    if not data:
        return QImage()
    ba = QByteArray(data)
    buf = QBuffer(ba)
    if not buf.open(QBuffer.ReadOnly):
        return QImage()
    try:
        r = QImageReader(buf)
        sz = r.size()
        if sz.isValid() and sz.width() > 0 and sz.height() > 0:
            s = max(w / float(sz.width()), h / float(sz.height()))
            r.setScaledSize(QSize(max(1, int(round(sz.width() * s))),
                                  max(1, int(round(sz.height() * s)))))
        return r.read()
    except Exception:
        return QImage()
    finally:
        buf.close()


def decode_cover(path, w, h):
    """把 `path` 按 cover 语义解码成 **w×h 的 QImage**：能省一次「整图解码」。

    v2.1.2（反馈 30-2）：这是「滚动过快页面来回跳」的**主因之一**。
    老写法 `QPixmap(path)` 会把整张海报**按原尺寸**解到内存（本库多为 4K 竖图，
    单张 ≈ 4000×6000×4B ≈ 90MB 的临时位图），再用 `SmoothTransformation` 缩到
    158×236。用户在 5 万片库里快速滚动时，每换一屏要这么做几十次 —— 实测（60 张
    真实海报，库在 `X:\\` 网络盘上）单张中位 10.5ms、最大 45ms，一屏 48 张卡
    **≈ 740ms 全程卡死**，录屏里能直接量到 0.73s 的零更新区间。

    改用 `QImageReader.setScaledSize()` 让解码器直接按目标尺寸出图（JPEG 走
    DCT 缩放），同一批样本中位 1.5ms、最大 4ms（**8.4×**），与老结果的像素差
    仅 2.2/255（肉眼不可分辨）。

    v2.1.3（**本轮最关键的一条**）：**先自己把文件读成 bytes，再从内存解码。**
    网络盘上 `QImageReader(path)` 冷读中位 **37ms**（一次 open + 多次 seek 往返），
    拆开量是「Python `open().read()` 5.1ms + 内存解码 1.2ms」= **6ms，快 6 倍**；
    更重要的是 CPython 在 `read()` 的 syscall 期间**释放 GIL**，而 PySide 在
    `QImageReader.read()` 里**全程不释放** —— 实测 6 个后台线程读网络盘时，
    主线程建一个控件的耗时从 0.03ms 涨到 **80.89ms（2700 倍）**。
    也就是说「把解码丢到后台线程」这个方向，只有配合「Python 自己读字节」才成立：
    换过之后同样 6 线程并发，主线程只慢 1.36 倍（0.04ms）。

    `autoTransform` 保持默认 False —— 必须与老行为一致，否则带 EXIF 方向的图会
    突然转向。取不到尺寸（少见的插件）时退回整图解码，结果不变。
    """
    if not path or w <= 0 or h <= 0:
        return QImage()
    # ---- v2.1.5（P1-1）：先查落盘缩略图缓存 ----
    # 命中就只剩「读一个 8~20KB 本地小文件 + 解 JPEG」，实测 0.3ms 量级；
    # 未命中照旧解码，解完顺手落一份（不阻塞：写的是本地盘，且失败一律忽略）。
    try:
        import thumbs
        _hit = thumbs.lookup(path, w, h)
        if _hit is not None and not _hit.isNull():
            return _hit
    except Exception:
        _hit = None
    try:
        with open(path, "rb") as _f:
            data = _f.read()          # ← 网络 I/O，期间释放 GIL（关键）
    except Exception:
        data = None
    img = _decode_from_bytes(data, w, h) if data else QImage()
    if img.isNull():
        # 兜底：极少数格式（或内存解码失败）仍走原路；慢，但不会渲染成空。
        try:
            _r = QImageReader(path)
            _sz = _r.size()
            if _sz.isValid() and _sz.width() > 0 and _sz.height() > 0:
                _s = max(w / float(_sz.width()), h / float(_sz.height()))
                _r.setScaledSize(QSize(max(1, int(round(_sz.width() * _s))),
                                       max(1, int(round(_sz.height() * _s)))))
            img = _r.read()
        except Exception:
            img = QImage()
    if img.isNull():
        return QImage()
    if img.width() != w or img.height() != h:
        img = img.scaled(w, h, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
    x = max(0, (img.width() - w) // 2)
    y = max(0, (img.height() - h) // 2)
    out = img.copy(x, y, w, h)
    # 落盘缓存（v2.1.5）。这里必须用 **裁好之后** 的图，缓存里存的就是「卡片最终画面」，
    # 命中时不再需要任何缩放/裁剪 —— 这也是它能做到 0.3ms 的原因。
    try:
        if _hit is None:
            import thumbs
            thumbs.store(path, w, h, out)
    except Exception:
        pass
    return out


def cover_pixmap(path, w, h):
    """按 cover 方式缩放并居中裁剪到 w×h。

    v2.1.2：**不再先 `os.path.exists()`**。海报库常挂在网络盘上，一次 stat 实测
    0.5~1.3ms（`getsize` 3ms），而 `QImageReader` 自己就会在文件不存在时返回空图 ——
    多这一次探测等于每张卡白等半毫秒，滚动时整屏加起来是实打实的几十毫秒。
    """
    if not path or w <= 0 or h <= 0:
        return QPixmap()
    img = decode_cover(path, w, h)
    return QPixmap.fromImage(img) if not img.isNull() else QPixmap()


def _part_thumb_path(p):
    """选集片源同目录下的横版缩略图 `<番号>-thumb.jpg`（v1.18.0 反馈 95）。

    优先用它而非竖版海报：横版缩略图按 KeepAspectRatio 完整显示，更贴近片源内容。
    """
    fp = (p or {}).get("file_path")
    if not fp:
        return None
    d = os.path.dirname(fp)
    s = os.path.splitext(os.path.basename(fp))[0]
    cand = os.path.join(d, s + "-thumb.jpg")
    return cand if os.path.exists(cand) else None


#: v2.0.1（反馈 4）：性别流光向外扩出的像素（画布因此比头像大 2×GLOW_W）
GLOW_W = 6
#: 女 → 粉、男 → 蓝（与演员卡 ♀/♂ 同一套语义色）
#: v2.0.2（反馈 2）：粉色由 #ff7fa1 换成 #e4587c，流光跟着一起换（同一个「粉」）。
GLOW_FEMALE = "#e4587c"
GLOW_MALE = "#338ef7"

#: v2.0.3（反馈 8）：**演职员名字**按身份着色 —— 女演员粉 / 男演员蓝 / 导演黄 / 未知白。
#: 卡片小字（`main_window._crew_names_html`）与详情页演职人员（`CastAvatar`）共用这一处，
#: 两边永远同色。导演优先于性别判定（导演就是导演，不分男女）。
NAME_DIRECTOR = "#f5a524"
NAME_UNKNOWN = "#fafafa"

#: v2.0.4（反馈 9）：**默认**（未收藏）名字的颜色 —— 与卡片「演员：/导演：」标签、
#: 详情页角色小字（Actor / 导演）同色。身份色只在**收藏后**才亮起来。
#: v2.0.5：详情页也改走这套三档规则，所以常量挪到这里当**唯一真源**
#: （`main_window._CREW_NAME_DIM` 只是别名，别再各写一份）。
CREW_NAME_DIM = "#a1a1aa"

#: v2.0.5（反馈 2）：**收藏**的影片，名称用金黄色。
#: 详情页大标题（`HeroView`）与影片卡标题（`PosterCard`）共用这一个真源，
#: 且刻意与卡片左下角那颗金色星标（`_FavStarButton` 的 #f5a524）同色 ——
#: 「亮起的星 → 亮起的标题」是同一件事的两种提示，不该是两种黄。
FAV_TITLE = "#f5a524"

#: v2.0.6（反馈 1）：「评分」按钮的**文字**用金色 —— 与收藏标题同一种黄，
#: 但**只染字**（按钮底仍是 `#HeroAct` 的深底 + 鎏金描边），不再是一枚纯白字按钮。
RATE_GOLD = "#f5a524"
#: v2.0.6（反馈 1）：当按钮上显示的是**用户自己的评分**时，改橙色加粗的「用户评分 X.X」。
#: 橙色刻意比金色更暖更亮一档（#ff8c3a vs #f5a524），这样「我打的分」与
#: 「站点评分 / 收藏金」在同一个横幅里一眼能分开。
RATE_USER = "#ff8c3a"


def is_director_role(role_text):
    """角色串是不是「导演」。数据里可能是 `Director`（大写）/ `导演` / 其它写法。"""
    t = str(role_text or "").strip().lower()
    return t in ("director", "导演") or "导演" in t or "director" in t


#: v2.0.7（反馈 2）：职务名中文化 —— nfo 里存的是英文 `Actor` / `Director`，
#: 导演那条 `_parse_directors` 又写成中文「导演」，于是同一排头像下面
#: 一半「Actor」一半「导演」，看着像两种东西。统一翻成中文再显示。
#: 注意**只翻已知职务**：认不出来的原样显示（翻成「其他」等于把信息抹掉）。
ROLE_ZH = {
    "actor": "演员", "actress": "演员", "演员": "演员", "女優": "演员", "女优": "演员",
    "director": "导演", "导演": "导演",
    "writer": "编剧", "编剧": "编剧",
    "producer": "制片", "制片": "制片",
    "composer": "音乐", "音乐": "音乐",
    "cinematographer": "摄影", "摄影": "摄影",
    "editor": "剪辑", "剪辑": "剪辑",
}

#: v2.0.7（反馈 2）：排序档位 —— 「演员 > 导演 > 其他」。
ROLE_RANK = {"演员": 0, "导演": 1}
#: v2.0.7（反馈 2）：排序档位 —— 「女 > 男 > 未知」。
GENDER_RANK = {"female": 0, "male": 1}


def role_label(person):
    """把一条演职人员的「职务」翻成中文（认不出来就原样返回，绝不吞掉）。"""
    p = person or {}
    raw = str(p.get("char_role") or p.get("role_type") or "").strip()
    if not raw:
        return ""
    low = raw.lower()
    if low in ROLE_ZH:
        return ROLE_ZH[low]
    # 带附加信息的写法（`演員 / 主演`、`Director (監督)`）按关键词归一到两档
    if "导演" in raw or "director" in low:
        return "导演"
    if "演员" in raw or "演員" in raw or "actor" in low or "女優" in raw or "女优" in raw:
        return "演员"
    return raw


def cast_sort_key(person):
    """演职人员排序键（v2.0.7 反馈 2）：**女 > 男 > 未知**，再**演员 > 导演 > 其他**。

    用户原话：「然后一次是 女>男>未知，演员>导演>其他 的顺序」→ 性别是主序、
    职务是次序；同档内保留 nfo 里的 `person_order`（原编排顺序），最后用姓名兜底，
    保证排序**稳定**（同一份数据刷两次顺序不会跳）。

    ⚠ 性别取 `people.gender`（female / male / 空）。没有性别记录的（大多是导演）
    自然落到最后一档 —— 这是对的：导演本来就不按性别排。
    """
    p = person or {}
    g = str(p.get("gender") or "").strip().lower()
    zh = role_label(p)
    try:
        order = int(p.get("person_order") or 0)
    except (TypeError, ValueError):
        order = 0
    return (GENDER_RANK.get(g, 2), ROLE_RANK.get(zh, 2), order,
            str(p.get("name") or ""))


def crew_name_color(gender, is_director=False):
    """演职员名字的颜色：导演黄 > 女粉 > 男蓝 > 未知白。"""
    if is_director:
        return NAME_DIRECTOR
    g = str(gender or "").strip().lower()
    if g == "female":
        return GLOW_FEMALE
    if g == "male":
        return GLOW_MALE
    return NAME_UNKNOWN


def _paint_glow(p, cx, cy, r, color, w):
    """在半径 r 的圆外画一圈柔光（由外向内叠圆，越靠边越亮）＋ 一圈细亮环。

    - 柔光**必须**画在圆形照片之前、且画布比照片大 w 像素，否则会被照片裁掉；
    - 细环放在最外层 +1px：深色底上只有柔光会「发糊」，有环才像「流光」。
    """
    c = QColor(color)
    p.save()
    p.setPen(Qt.NoPen)
    for i in range(int(w), 0, -1):
        t = 1.0 - (i - 1) / float(w)          # i=w → 0（最外、最淡）；i=1 → 1（贴边、最亮）
        a = int(round(112 * (t ** 2.0)))
        if a <= 2:
            continue
        p.setBrush(QColor(c.red(), c.green(), c.blue(), min(255, a)))
        p.drawEllipse(QPointF(cx, cy), r + i - 0.35, r + i - 0.35)
    pen = QPen(QColor(c.red(), c.green(), c.blue(), 168))
    pen.setWidthF(1.4)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    p.drawEllipse(QPointF(cx, cy), r + 1.0, r + 1.0)
    p.restore()


#: v2.1.3：「无头像」占位圆只画一次。演员库首屏 36 张卡各画一遍纯属白花。
_EMPTY_AVATAR_CACHE = {}


def circle_image(path, size, bg="#27272a", glow=None, glow_w=0):
    """圆形头像的 **QImage** 版本（v2.1.3）。

    为什么不能直接画到 QPixmap：**QPixmap 只能在 GUI 线程使用**，而头像解码已经
    挪到后台线程池（见文件末尾的 `_CoverLoader`）。画在 QImage 上不挑线程，
    回到主线程再 `QPixmap.fromImage()` 贴给控件即可。
    """
    g = int(glow_w) if glow else 0
    W = size + g * 2
    _ekey = (int(W), str(bg)) if (not path and g == 0) else None
    if _ekey is not None:
        _hit = _EMPTY_AVATAR_CACHE.get(_ekey)
        if _hit is not None:
            return _hit
    # v2.1.2（反馈 30-2）：头像原图也常有 1000px+，整图解码再缩到 64~120px 纯属浪费；
    # 按目标尺寸解码后演员库滚动同样受益。也不 `os.path.exists()`（网络盘一次 stat
    # 就是 0.5ms+，`decode_cover` 自己会兜）。
    src = decode_cover(path, size, size) if path else QImage()
    out = QImage(W, W, QImage.Format_ARGB32_Premultiplied)
    out.fill(Qt.transparent)
    p = QPainter(out)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.setRenderHint(QPainter.SmoothPixmapTransform, True)
    if g > 0:
        _paint_glow(p, W / 2.0, W / 2.0, size / 2.0, glow, g)
    clip = QPainterPath()
    clip.addEllipse(QRectF(g, g, size, size))
    p.setClipPath(clip)
    if not src.isNull():
        # decode_cover 已按 size×size 裁好，直接贴，不再二次平滑缩放
        p.drawImage(g, g, src)
    else:
        p.fillRect(g, g, size, size, QColor(bg))
        p.setPen(QColor("#a1a1aa"))
        f = QFont(); f.setPointSize(int(size / 3)); p.setFont(f)
        p.drawText(QRectF(g, g, size, size), Qt.AlignCenter, "人")
    p.end()
    if _ekey is not None:
        _EMPTY_AVATAR_CACHE[_ekey] = out
    return out


def circle_pixmap(path, size, bg="#27272a", glow=None, glow_w=0):
    """圆形头像；无图时返回占位圆。

    v2.0.1（反馈 4）：`glow` 给一个颜色时，在圆外画一圈柔光 —— 画布因此变成
    `size + 2×glow_w`，调用方要用 `pixmap.size()` 而不是原来的 size 来定控件尺寸。

    v2.1.3：画法整体搬到 `circle_image()`（同一套像素，只是换成 QImage），
    这样后台线程也能出图，这里只做一次 `fromImage`。
    """
    return QPixmap.fromImage(circle_image(path, size, bg, glow, glow_w))


# ---------- 小控件辅助 ----------
def compact_button(text, width, height=26, tooltip="", ghost=True):
    """窄按钮（← → ↑ ↓ 测试 复制 …）：规避全局 QSS 的 `QPushButton{padding:7px 14px}`。

    坑（v1.11.0 已踩、v1.11.1 系统性收口）：全局内边距是按常规按钮给的 7px 14px，
    窄按钮宽度只有 28~48px，减掉 28px 横向内边距后内容区为负 → 字形被完全裁掉，
    界面上表现为「按钮框在，但里面什么都没有」（顶栏 ← →、设置里 ↑ ↓ 都是这个原因）。
    这里统一打 `compact` 属性，由 style.qss 的 `QPushButton[compact="1"]` 把内边距压成 0。
    """
    b = QPushButton(text)
    b.setObjectName("Ghost" if ghost else "Primary")
    b.setProperty("compact", "1")
    b.setFixedSize(width, height)
    if tooltip:
        b.setToolTip(tooltip)
    b.setCursor(Qt.PointingHandCursor)
    # 属性是在样式表已加载之后才设的，重新 polish 一次确保选择器立即生效
    b.style().unpolish(b)
    b.style().polish(b)
    return b


#: v2.1.3：占位图**必须缓存**。现在每张卡都先贴占位图再等真图，
#: 45 张卡各画一次渐变+描边+文字是白花的几十毫秒（实测单张 0.3~0.6ms）。
#: 键里带首字，所以是「同款卡片共用一张」，不会串味。
_PLACEHOLDER_CACHE = {}


def placeholder_pixmap(w, h, text="影", bg="#27272a"):
    """无图时生成占位图：渐变底 + 首字，避免详情/卡片出现空白。"""
    key = (int(w), int(h), str(text), str(bg))
    hit = _PLACEHOLDER_CACHE.get(key)
    if hit is not None:
        return hit
    pm = QPixmap(w, h)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    g = QLinearGradient(0, 0, 0, h)
    g.setColorAt(0.0, QColor("#3f3f46"))
    g.setColorAt(1.0, QColor("#18181b"))
    p.fillRect(0, 0, w, h, g)
    p.setPen(QColor("#52525b"))
    p.drawRect(0, 0, w - 1, h - 1)
    p.setPen(QColor("#66a9ff"))
    f = QFont()
    f.setBold(True)
    f.setPointSize(max(12, int(min(w, h) / 4)))
    p.setFont(f)
    ch = (text or "影").strip()[:1].upper() or "影"
    p.drawText(QRectF(0, 0, w, h), Qt.AlignCenter, ch)
    p.end()
    if len(_PLACEHOLDER_CACHE) > 400:
        _PLACEHOLDER_CACHE.clear()
    _PLACEHOLDER_CACHE[key] = pm
    return pm


# ---------- 异步封面加载（v2.1.3） ----------
# 为什么必须有：海报/头像都在网络盘上，**冷读一张 37ms（p90 64ms、最坏 81ms）**，
# 而命中系统文件缓存后只要 1.5ms（本机实测 24 张：冷 968ms / 热 38ms）。
# 也就是说「一屏 45 张卡」在第一次看到时，主线程要同步等 **1.7~3.7 秒** ——
# 这正是用户反馈的两件事的同一个根因：
#   · 「所有界面首次打开明显变慢」= 首屏建卡全在同步读盘；
#   · 「快滚来回跳」= 每换一次窗口就把整窗卡片删掉重建，每张卡 60~120ms，
#     一次渲染 700~1200ms，滚轮量在这期间继续累积，恢复后画面猛跳一大段。
# 做法：卡片先建骨架（占位图 0.3ms），图交给后台线程池去读；主线程只在回调里
# `QPixmap.fromImage` 贴上去。QPixmap 只能在 GUI 线程用，所以后台一律出 QImage。
_COVER_THREADS = 6          # 网络盘是 I/O 等待型；再多并行会让 SMB 排队反而更慢
_COVER_MAX_WAIT = 800       # 队列上限（见 `_trim`）
# v2.1.9（反馈 2）：200 → 500。启动后的「封面预载入」一次会排进 ~190 个请求
# （全部 + 各媒体库首屏各 48 条），叠加当前页自己的几十个就超过 200 —— 而
# `_trim()` 丢的是**最老的一半**，正好会丢掉「用户正看着的那一页」的请求，
# 表现就是首页/当前页的封面反而一直不出来。上限放大到 500 后两条队列都装得下。
# v2.2.0（反馈 3）：500 → 800。预载入的页面从 4 个增到 6 个
# （全部 / 我的收藏 / 各媒体库 / 最近播放），60 × 6 = 360 个请求，加当前页
# 自己的一屏 + 下方预取，峰值在 500~560 之间；留一半余量，避免又踩到
# 「_trim 丢掉当前页」那条老坑。


class _LoadTask(QRunnable):
    """后台解码一张图。绝不碰 QPixmap、绝不碰控件。"""

    def __init__(self, loader, key, kind, path, w, h, extra):
        super().__init__()
        self._loader = loader
        self._key = key
        self._kind = kind
        self._path = path
        self._w = int(w)
        self._h = int(h)
        self._extra = extra or {}
        self.setAutoDelete(True)

    def run(self):
        try:
            if self._loader.is_stale(self._key):
                self._loader.publish(self._key, QImage(), False)
                return
            if self._kind == "avatar":
                img = circle_image(self._path, self._w, **self._extra)
            else:
                img = decode_cover(self._path, self._w, self._h)
        except Exception:
            img = QImage()
        self._loader.publish(self._key, img, True)


class _CoverLoader(QObject):
    """进程级单例（父对象给 QApplication，见项目内存里「Qt 生命周期」那条铁律）。

    线程池挂在 QApplication 下，**任何页面/侧栏重建都不会把它带走** ——
    挂在会被 `deleteLater()` 的容器里就会重演 v1.27.0 的
    「QThread: Destroyed while thread is still running → 进程直接 abort」。
    """

    # ⚠ 三个参数全用 `object`：key 是 `(path, w, h)` 元组，声明成 `str` 会让 PySide
    # 尝试把 tuple 转成 QString，刷屏 "Cannot copy-convert (tuple) to C++" 且信号失效。
    ready = Signal(object, object, bool)      # (key, QImage, ok)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(_COVER_THREADS)
        #: key -> [回调]。**同一个 key 只解码一次**，多张卡共用一次结果。
        self._waiting = {}
        # ★ v2.3.0（0163「无缝滚动」）：**两级队列**。`_waiting` 只是登记表，
        #   真正决定先解谁的是下面两个有序 dict：
        #     · `_urgent` —— 用户**正看着 / 马上要看到**的（卡片 bind、视口外 5 行预取）
        #     · `_normal` —— 后台慢慢补的（启动预载入的深层档）
        #   为什么必须分：启动时深层档一上来就排 190 张（≈8 秒），用户一滚屏，
        #   新卡的请求只能排在它们后面 —— 实测「跳一屏后 800ms」仍是 **0/27** 命中，
        #   也就是用户说的「滚到哪读到哪」。分两级后滚动请求插到队首，最多等一张的时长。
        self._urgent = OrderedDict()
        self._normal = OrderedDict()
        self._inflight = 0
        self._dead = False
        # worker 里 emit、主线程执行槽（跨线程自动走队列连接）→ 真图在主线程贴。
        self.ready.connect(self._on_ready)

    # --- 供 worker 线程调用 ---
    def is_stale(self, key):
        return self._dead

    def publish(self, key, img, ok):
        if self._dead:
            return
        try:
            self.ready.emit(key, img, bool(ok))
        except RuntimeError:
            # 退出流程里 loader 的 C++ 实体可能已被析构（Qt 报
            # `Signal source has been deleted`）。worker 是 detached 的，
            # 这里必须自己收口，否则每次退出都刷一串 "Error calling Python
            # override of QRunnable::run()"。
            self._dead = True

    # --- 主线程 ---
    def request(self, key, kind, path, w, h, extra, cb, urgent=False):
        """登记一个请求。`urgent=True` 进「马上要看到」那一级（卡片 / 视口外预取）。

        v2.3.0：`urgent` 的默认值在 **公开 API**（`cover_async`）里是 True，
        这里默认 False 只是为了不破坏老调用点的语义。
        """
        if self._dead or not path:
            return
        lst = self._waiting.get(key)
        if lst is not None:
            lst.append(cb)
            if urgent and key in self._normal:
                # 还在排队 → 直接提级（已在跑就没法插队，等它跑完即可）
                self._normal.pop(key, None)
                self._urgent[key] = (kind, path, w, h, extra)
            return
        if len(self._waiting) > _COVER_MAX_WAIT:
            self._trim()
        self._waiting[key] = [cb]
        (self._urgent if urgent else self._normal)[key] = (kind, path, w, h, extra)
        self._pump()

    def _pump(self):
        """按优先级把任务喂给线程池：并发固定，先喂 `_urgent`，再喂 `_normal`。

        QThreadPool 本身**没有优先级**（`start()` 就是 FIFO 入队），所以这里自己管
        在飞数量 `_inflight`，只在有空闲线程时才把下一个任务交出去 —— 这样「先喂谁」
        才真的说了算。
        """
        while not self._dead and self._inflight < _COVER_THREADS:
            if self._urgent:
                key = next(iter(self._urgent))
                kind, path, w, h, extra = self._urgent.pop(key)
            elif self._normal:
                key = next(iter(self._normal))
                kind, path, w, h, extra = self._normal.pop(key)
            else:
                return
            self._inflight += 1
            self.pool.start(_LoadTask(self, key, kind, path, w, h, extra))

    def _trim(self):
        """队列太长时丢掉**最老的一半**请求。

        快滚时每换一窗就新建一整行卡片，几秒钟能排上千个请求；老请求对应的卡片
        基本已经被 `deleteLater()`（画面早滚过去了），就算解码出来也是贴给死控件，
        还会把真正可见的那几张挤到队尾。直接给空图让它们保持占位图即可。

        v2.3.0：**只丢 `_normal`**（后台深层档）—— `_urgent` 是用户眼睛正盯着的那一屏，
        丢它等于丢画面。
        """
        keys = list(self._normal.keys())
        for key in keys[:max(1, len(keys) // 2)]:
            self._normal.pop(key, None)
            cbs = self._waiting.pop(key, None) or []
            for cb in cbs:
                try:
                    cb(QPixmap())
                except (RuntimeError, TypeError):
                    pass

    def _on_ready(self, key, img, ok):
        self._inflight = max(0, self._inflight - 1)
        cbs = self._waiting.pop(key, None) or []
        self._pump()                    # 空出一个线程 → 立刻喂下一张（优先 urgent）
        if not ok or not cbs:
            return
        pm = QPixmap.fromImage(img) if not img.isNull() else QPixmap()
        for cb in cbs:
            try:
                cb(pm)
            except (RuntimeError, TypeError):
                pass

    def shutdown(self):
        self._dead = True
        try:
            self.pool.clear()               # 排队中的直接清掉
        except Exception:
            pass
        try:
            self.pool.waitForDone(1500)     # 单张解码 ~37ms，正常立刻返回
        except Exception:
            pass


_LOADER = None


def cover_loader():
    global _LOADER
    if _LOADER is None:
        app = QApplication.instance()
        _LOADER = _CoverLoader(app)
        try:
            app.aboutToQuit.connect(_LOADER.shutdown)
        except Exception:
            pass
    return _LOADER


def cover_async(key, path, w, h, cb, urgent=True):
    """异步取海报：解码完成后在主线程回调 `cb(QPixmap)`（失败给空图）。

    `urgent` 默认 **True** —— 走这条的几乎都是「用户马上要看到的图」（卡片 bind、
    视口外几行预取）。只有启动预载入的**深层档**传 False：它在后台慢慢补，
    用户一滚屏就自动让路（见 `_CoverLoader` 里的两级队列）。
    """
    cover_loader().request(key, "cover", path, w, h, None, cb, urgent=urgent)


def avatar_async(key, path, size, cb, bg="#27272a", glow=None, glow_w=0):
    """异步取圆形头像：回调 `cb(QPixmap)`，画布是 `size + 2×glow_w`。"""
    cover_loader().request(key, "avatar", path, size, size,
                           {"bg": bg, "glow": glow, "glow_w": glow_w}, cb, urgent=True)


def _label(text, size=12, bold=False, color="#ecedee", wrap=False, shadow=False):
    l = QLabel(text)
    l.setStyleSheet(f"font-size:{size}px;color:{color};" + ("font-weight:bold;" if bold else ""))
    l.setWordWrap(wrap)
    if shadow:
        _apply_text_shadow(l)
    return l


def _apply_text_shadow(widget, blur=18, dy=2, alpha=200):
    """给压在图上的文字加投影，替代整块黑色底框，保证可读性。"""
    from PySide6.QtWidgets import QGraphicsDropShadowEffect
    eff = QGraphicsDropShadowEffect(widget)
    eff.setBlurRadius(blur)
    eff.setOffset(0, dy)
    eff.setColor(QColor(0, 0, 0, alpha))
    widget.setGraphicsEffect(eff)
    return widget


class ElidedLabel(QLabel):
    """最多显示 N 行，超出部分用「 ...」结尾（v1.45.3）。

    为什么不用按**字数**截断（原 220 字）：详情面板宽度随窗口变化，同样 220 字
    在宽屏 2 行、在窄屏能折成 6 行。QLabel 自己也不会多行省略。

    实现：**paintEvent 里按当前像素宽度折行**（`_shown(width)`），只画前 N 行、
    末行补「 ...」；高度固定 N 行。不在 resize 时改 text —— 首次布局控件还是默认
    宽度，算出的省略结果会偏短（真机会只显示半行）。
    """

    def __init__(self, text="", max_lines=2, parent=None, px=12):
        super().__init__(parent)
        self._max_lines = max(1, int(max_lines))
        #: v1.45.5：**逻辑像素**字号。QSS 的 `px` 会按 devicePixelRatio 放大，而
        #: `QFont.setPixelSize()` **不随 DPI 缩放** —— 上一版直接 setPixelSize(34)，
        #: 在 125%/150% 缩放的屏幕上标题明显变小。这里存逻辑值，绘制/度量时乘 dpr。
        self._px = max(1, int(px))
        self._full = (text or "").replace(chr(10), " ")
        self.setTextFormat(Qt.PlainText)
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        self.setToolTip(self._full)          # 悬停看全文
        # v1.46.9（反馈 1）：高度 = **实际占用的行数**，不是恒定的 N 行。
        # 1 行标题就只占 1 行 —— 否则标题与简介之间会多出一整行空白。
        self._lines = self._max_lines
        self.setFixedHeight(self._height_for(self._max_lines))

    # ---------- 高度（按实际行数，v1.46.9 反馈 1） ----------
    def _height_for(self, n):
        return int(self._eff_font_metrics().lineSpacing() * max(1, int(n)) + 6)

    def _apply_lines(self):
        """按当前宽度重算「实际几行」，把高度收到 n 行。

        为什么不在 `__init__` 里算：构造时控件还是默认宽度（QScrollArea 里通常是 640），
        算出来的行数和真实布局无关 —— 与 `_shown()` 文档里记的是同一个坑；
        真实宽度只有在 resize / show 之后才确定，所以两处都挂上重算。
        """
        self.ensurePolished()          # QSS 字体在 polish 阶段才写进控件，先确认真实字体
        w = max(60, self.width() - 2)
        n = self._count_lines(self._full, w) if self._full else 1
        n = max(1, min(self._max_lines, n))
        if n == self._lines and self.height() == self._height_for(n):
            return
        self._lines = n
        self.setFixedHeight(self._height_for(n))    # setFixedHeight 同时设 min/max，避免布局再拉伸

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._apply_lines()

    def showEvent(self, e):
        super().showEvent(e)
        self._apply_lines()

    # ---------- 字号（随 DPI） ----------
    def _eff_font(self):
        f = QFont(self.font())
        dpr = float(self.devicePixelRatioF() or 1.0)
        f.setPixelSize(max(1, int(round(self._px * dpr))))
        return f

    def _eff_font_metrics(self):
        return QFontMetrics(self._eff_font())

    def setText(self, text):
        self._full = (text or "").replace(chr(10), " ")
        self.setToolTip(self._full)
        self._apply_lines()
        self.update()

    def full_text(self):
        return self._full

    def _shown(self, width):
        """按给定像素宽度返回「最多 N 行 + 省略号」的字符串（纯函数，便于断言）。

        先 `ensurePolished()`：QSS 的 `font-size` 是在 polish 阶段才写进控件字体的，
        不调用的话 `font()` 还是默认字号，折行算出来会短一半（实测 454px 只排 20 字）。
        """
        fm = self._eff_font_metrics()
        width = max(60, int(width) - 2)
        text = self._full
        if not text:
            return ""
        tl = QTextLayout(text, self.font())
        tl.beginLayout()
        lines = []
        while True:
            ln = tl.createLine()
            if not ln.isValid():
                break
            ln.setLineWidth(width)
            lines.append(ln)
        tl.endLayout()
        if len(lines) <= self._max_lines:
            return text
        last = lines[self._max_lines - 1]
        keep = text[: last.textStart() + last.textLength()]
        suffix = " ..."
        cand = keep.rstrip() + suffix
        # 只在「加省略号后**行数**仍超 N」时才丢字：不能按单行宽度判，
        # 否则两行文本会被当成一行、砍掉一半（实测 454px 只剩 37 字）。
        while keep and self._count_lines(cand, width) > self._max_lines:
            keep = keep[:-1]
            cand = keep.rstrip() + suffix
        return cand

    def _count_lines(self, text, width):
        tl = QTextLayout(text, self._eff_font())
        tl.beginLayout()
        n = 0
        while True:
            ln = tl.createLine()
            if not ln.isValid():
                break
            ln.setLineWidth(width)
            n += 1
        tl.endLayout()
        return n

    def paintEvent(self, e):
        p = QPainter(self)
        try:
            p.setFont(self._eff_font())
            p.setPen(self.palette().color(self.foregroundRole()))
            p.drawText(self.rect(), int(Qt.AlignLeft | Qt.AlignTop | Qt.TextWordWrap),
                       self._shown(self.width()))
        finally:
            p.end()


# ---------- 流式布局（v1.19.1 反馈 1/2：详情面板随窗口宽度自适应，避免横向滚动条） ----------
class FlowLayout(QLayout):
    """子项按可用宽度自动换行（超一行自动折到下一行）。

    用途：详情面板里的「元数据行」「选集缩略卡网格」原先用固定横向布局，
    内容宽度会撑出一个**最小宽度**，在首页右侧较窄的详情栏里撑出横向滚动条
    （用户必须拖动底部滚轴才能看全信息）。改用流式布局后，元素会随容器宽度换行，
    面板宽度完全跟随窗口，不再需要横向滚动。`addStretch` 提供为 no-op，
    以兼容既有按「横向布局」写的调用点。
    """

    def __init__(self, parent=None, margin=0, spacing=8):
        super().__init__(parent)
        self._items = []
        self.setContentsMargins(margin, margin, margin, margin)
        self.setSpacing(spacing)

    def addItem(self, item):
        self._items.append(item)

    def addStretch(self, *args):      # 横向布局的占位调用，流式布局下无意义 → no-op
        return None

    def count(self):
        return len(self._items)

    def itemAt(self, i):
        return self._items[i] if 0 <= i < len(self._items) else None

    def takeAt(self, i):
        return self._items.pop(i) if 0 <= i < len(self._items) else None

    def expandingDirections(self):
        return Qt.Orientations()          # 不主动扩张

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
        x, y = eff.x(), eff.y()
        line_h = 0
        for it in self._items:
            hint = it.sizeHint()
            if x + hint.width() > eff.right() + 1 and line_h > 0:
                x = eff.x()
                y += line_h + self.spacing()
                line_h = 0
            if not test_only:
                it.setGeometry(QRect(QPoint(x, y), hint))
            x += hint.width() + self.spacing()
            line_h = max(line_h, hint.height())
        return y + line_h - rect.y() + m.bottom()


# ---------- 剧照（extrafanart） ----------
#: 剧照目录名（Emby / Kodi 约定，全部按小写比较）
_STILL_DIRS = ("extrafanart", "extrafanarts", "extrafanarts2", "extrathumbs", "thumbs")
_IMG_EXT = (".jpg", ".jpeg", ".png", ".webp", ".bmp", ".gif")
#: 剧照缩略图尺寸（16:9，横向条里一屏约 5~6 张，窄窗口也能划）
_STILL_W, _STILL_H = 240, 135


def _natural_key(name):
    """自然排序：`fanart10` 排在 `fanart9` 之后（而不是字典序的 `fanart10` < `fanart9`）。"""
    import re as _re
    return [int(t) if t.isdigit() else t.lower() for t in _re.split(r"(\d+)", str(name))]


def find_extrafanart(media):
    """扫描片源目录下的 `extrafanart` 剧照目录，返回图片绝对路径列表（v1.46.9 反馈 2）。

    从 `file_path` 与 `nfo_path` 所在目录分别找一层子目录（大小写不敏感），
    命中 `extrafanart` / `extrafanarts` / `extrathumbs` / `thumbs` 即收集其中的图片。
    不去递归更深层：Emby 的约定就是「同目录下 extrafanart/ 平铺一堆 jpg」，
    深挖既慢又容易把别的影片的图卷进来。
    """
    roots = []
    for key in ("file_path", "nfo_path"):
        p = (media or {}).get(key)
        if not p:
            continue
        d = p if os.path.isdir(p) else os.path.dirname(p)
        if d and d not in roots:
            roots.append(d)
    out = []
    for d in roots:
        try:
            names = os.listdir(d)
        except OSError:
            continue
        for name in sorted(names, key=_natural_key):
            sub = os.path.join(d, name)
            if name.lower() not in _STILL_DIRS or not os.path.isdir(sub):
                continue
            try:
                files = os.listdir(sub)
            except OSError:
                continue
            for f in sorted(files, key=_natural_key):
                if not f.lower().endswith(_IMG_EXT):
                    continue
                fp = os.path.join(sub, f)
                if fp not in out:
                    out.append(fp)
    return out


class StillStrip(QScrollArea):
    """横向剧照条：滚轮 = 左右滑（v1.46.9 反馈 2）。

    竖向滚动区里塞一个横向 `QScrollArea`，滚轮事件会被它自己吃掉 —— 用户以为「划不动」。
    这里把竖向滚轮转成横向位移，触摸板横向滑动也照常可用。
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setStyleSheet("QScrollArea{background:transparent;border:none;}"
                           "QScrollArea>QWidget>QWidget{background:transparent;}")

    def wheelEvent(self, e):
        d = e.angleDelta().x() or e.angleDelta().y()
        bar = self.horizontalScrollBar()
        bar.setValue(bar.value() - d)
        e.accept()

    def page(self, direction):
        bar = self.horizontalScrollBar()
        bar.setValue(bar.value() + direction * max(160, int(bar.pageStep() * 0.9)))


class StillViewer(QDialog):
    """剧照大图查看（点剧照打开；← → 或按钮翻页，Esc 关闭）。"""

    def __init__(self, paths, index=0, parent=None):
        super().__init__(parent)
        self._paths = list(paths or [])
        self._i = max(0, min(len(self._paths) - 1, int(index)))
        self.setWindowTitle("剧照")
        self.setStyleSheet("QDialog{background:#0a0a0b;}")
        v = QVBoxLayout(self)
        v.setContentsMargins(10, 10, 10, 10)
        v.setSpacing(8)
        self._img = QLabel()
        self._img.setAlignment(Qt.AlignCenter)
        v.addWidget(self._img, 1)
        row = QHBoxLayout()
        self._prev = compact_button("‹", 32, 28, "上一张")
        self._next = compact_button("›", 32, 28, "下一张")
        self._prev.clicked.connect(lambda: self._step(-1))
        self._next.clicked.connect(lambda: self._step(1))
        self._cap = _label("", 12, False, "#d4d4d8")
        row.addWidget(self._prev)
        row.addWidget(self._next)
        row.addSpacing(8)
        row.addWidget(self._cap, 1)
        v.addLayout(row)
        scr = QApplication.primaryScreen()
        g = scr.availableGeometry() if scr is not None else None
        self.resize(int(g.width() * 0.72) if g else 1100,
                    int(g.height() * 0.78) if g else 700)
        self._show_current()

    def _show_current(self):
        if not self._paths:
            return
        path = self._paths[self._i]
        pm = QPixmap(path)
        if not pm.isNull():
            pm = pm.scaled(max(320, self.width() - 40), max(240, self.height() - 90),
                           Qt.KeepAspectRatio, Qt.SmoothTransformation)
            self._img.setPixmap(pm)
        else:
            self._img.setText("（图片无法读取）")
        self._cap.setText(f"{self._i + 1} / {len(self._paths)}  ·  {os.path.basename(path)}")
        self._prev.setEnabled(self._i > 0)
        self._next.setEnabled(self._i < len(self._paths) - 1)

    def _step(self, d):
        self._i = max(0, min(len(self._paths) - 1, self._i + d))
        self._show_current()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Left:
            self._step(-1)
        elif e.key() == Qt.Key_Right:
            self._step(1)
        elif e.key() == Qt.Key_Escape:
            self.close()
        else:
            super().keyPressEvent(e)


# ---------- 横幅(带渐变遮罩) ----------
class HeroBanner(QWidget):
    def __init__(self, height=430):
        super().__init__()
        self._src = None
        self._pm = QPixmap()
        self.setMinimumHeight(height)
        # 注意：此处不可用 setStyleSheet 设背景色 —— 带 WA_StyledBackground 的父控件在子控件
        # 区域会被样式背景覆盖，导致标题/简介位置出现一块硬边黑底（即用户反馈的「黑色底框」）。
        # 底色由 paintEvent 自行绘制。
        self.setAttribute(Qt.WA_StyledBackground, False)

    def set_image(self, path):
        self._src = path
        self._reload()

    def _reload(self):
        w = max(self.width(), 1)
        h = max(self.height(), 1)
        if self._src and os.path.exists(self._src):
            self._pm = cover_pixmap(self._src, w, h)
        else:
            # 无 fanart 时显示鎏金占位图，避免详情页空白
            self._pm = placeholder_pixmap(w, h, text="影视")

    def resizeEvent(self, e):
        self._reload()
        super().resizeEvent(e)

    def paintEvent(self, e):
        p = QPainter(self)
        r = self.rect()
        if not self._pm.isNull():
            p.drawPixmap(0, 0, self._pm)
        else:
            p.fillRect(r, QColor("#18181b"))
        # 底部柔和压暗：全程半透明（不再压成整块黑底），仅最后 6% 轻微过渡到页面底色以消除接缝
        h = max(r.height(), 1)
        g = QLinearGradient(0, h * 0.30, 0, h)
        g.setColorAt(0.00, QColor(10, 10, 11, 0))
        g.setColorAt(0.45, QColor(10, 10, 11, 52))
        g.setColorAt(0.70, QColor(10, 10, 11, 104))
        g.setColorAt(0.92, QColor(10, 10, 11, 150))
        g.setColorAt(1.00, QColor(17, 17, 19, 255))
        p.fillRect(r, g)
        # 左侧轻压暗（保证标题可读），比底部更弱
        g2 = QLinearGradient(0, 0, r.width() * 0.70, 0)
        g2.setColorAt(0.0, QColor(10, 10, 11, 120))
        g2.setColorAt(0.55, QColor(10, 10, 11, 34))
        g2.setColorAt(1.0, QColor(10, 10, 11, 0))
        p.fillRect(r, g2)
        p.end()


# ---------- 演员头像 ----------
class CastAvatar(QFrame):
    def __init__(self, person, on_click, on_context=None, size=96, on_remove=None):
        super().__init__()
        self.person = person
        self.on_click = on_click
        self.on_context = on_context
        # v2.0.6（反馈 4）：给了回调就在头像右上角挂一枚「×」，点它把这个人从**本片**移除
        self.on_remove = on_remove
        # v2.0.1（反馈 4）：卡片宽度按「头像 + 两侧流光」定，有无流光都一样宽，
        # 一排头像的姓名才对得齐。8 = 布局左右各 4px 内边距。
        self.setFixedWidth(size + 2 * GLOW_W + 8)
        self.setCursor(Qt.PointingHandCursor)
        v = QVBoxLayout(self)
        v.setContentsMargins(4, 4, 4, 4)
        v.setSpacing(4)
        img = QLabel()
        # 演职人员头像按性别加流光：女 → 粉、男 → 蓝、未知 → 不显示（保持干净）
        _g = str(person.get("gender") or "").strip().lower()
        _glow = GLOW_FEMALE if _g == "female" else (GLOW_MALE if _g == "male" else None)
        pm = circle_pixmap(person.get("photo_path") or person.get("thumb"), size,
                           glow=_glow, glow_w=GLOW_W if _glow else 0)
        img.setPixmap(pm)
        # ⚠ 控件尺寸**恒按外扩后的画布**定（108），不随有无流光变 —— 否则同一排里
        # 「有流光的头像」比「未知性别」高 12px，姓名/角色会上下错位（第一版就是这样）。
        # 没流光的头像在框内居中，照片直径仍是 size，视觉大小一致。
        img.setAlignment(Qt.AlignCenter)
        img.setFixedSize(size + 2 * GLOW_W, size + 2 * GLOW_W)
        v.addWidget(img, alignment=Qt.AlignHCenter)
        # v2.0.3（反馈 8）：名字按身份着色 —— 女演员粉 / 男演员蓝 / 导演黄 / 未知白。
        # v2.0.5（反馈 10）：用户要求「详细页中演职人员信息也沿用这套逻辑」→ 与卡片完全一致：
        #   **默认灰（CREW_NAME_DIM）→ 收藏才上身份色 → 置顶只加粗**。
        fav = person.get("favorite")
        pin = person.get("pinned")
        _is_dir = is_director_role(person.get("char_role") or person.get("role_type"))
        _nc = crew_name_color(person.get("gender"), _is_dir) if fav else CREW_NAME_DIM
        _nw = "bold" if pin else "normal"
        name = QLabel(person.get("name", ""))
        name.setAlignment(Qt.AlignHCenter)
        name.setStyleSheet(f"font-size:12px;color:{_nc};font-weight:{_nw};")
        name.setToolTip(person.get("name", ""))
        v.addWidget(name)
        # v2.0.7（反馈 2）：职务名中文化（Actor → 演员、Director/导演 → 导演），
        # 认不出来的原样显示 —— 见 `role_label()`。
        role = QLabel(role_label(person))
        role.setAlignment(Qt.AlignHCenter)
        role.setStyleSheet("font-size:11px;color:%s;" % CREW_NAME_DIM)
        v.addWidget(role)
        # v1.40.12：让子控件（圆形头像/姓名/角色）上的右键也归到本框的 contextMenuEvent
        # （否则 QLabel 默认 DefaultContextMenu 会把事件吃在自己身上，父框收不到）。
        for _c in self.findChildren(QWidget):
            _c.setContextMenuPolicy(Qt.NoContextMenu)
        self.setContextMenuPolicy(Qt.DefaultContextMenu)
        # v2.0.6（反馈 4）：右上角的「×」—— 绝对定位叠在圆形头像的右上角（不进布局，
        # 否则会占掉一行、把这一排头像的高度整体顶起来）。见 `_place_remove()`。
        # v2.0.9（反馈 2）：换成自绘的 `RoundClose` —— 原来这里是 `QPushButton("×")`，
        # 18px 圆里塞 13px 字形，实测叉号偏左上约 1.5px（用户截图圈出来的就是这处）。
        # 两条线自绘后交点恒等于圆心。
        self._rm = None
        if on_remove is not None:
            rm = RoundClose(18, on_click=lambda: self.on_remove(self.person),
                            parent=self,
                            tip="把「%s」从本片演职人员里移除" % (person.get("name") or ""))
            rm.raise_()
            self._rm = rm
            self._place_remove()

    def _place_remove(self):
        """把「×」贴到圆形头像的右上角（随控件宽度变，故单独抽出来给 resizeEvent 复用）。"""
        rm = getattr(self, "_rm", None)
        if rm is None:
            return
        try:
            rm.move(max(0, self.width() - rm.width() - 8), 0)
        except RuntimeError:
            pass

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._place_remove()

    def mousePressEvent(self, e):
        # 左键单击 → 进入详情（与双击同一动作）
        if e.button() == Qt.LeftButton and self.on_click:
            self.on_click(self.person)

    def mouseDoubleClickEvent(self, e):
        # 双击也进入详情（用户需求：左键单击与双击都进入演员/导演）
        if e.button() == Qt.LeftButton and self.on_click:
            self.on_click(self.person)

    def contextMenuEvent(self, e):
        # 右键 → 弹「输入框 + 演员/导演库实时联想」搜索框；点选/回车即把**本片该位**替换为该人
        # （v1.40.14：不再跳工具界面，而是改变影片内演员/导演信息）。
        if not self.on_context:
            e.ignore()
            return
        _name = (self.person or {}).get("name")
        # v1.46.10：给 parent（主窗）—— 无边框 Dialog 有了属主才不会在任务栏多出一个条目，
        # 也才能稳定地被激活（输入法需要前台窗口）。
        dlg = PersonSearchDialog(initial=_name, old_name=_name,
                                 on_pick=lambda p: self.on_context(self.person, p),
                                 parent=self.window())
        dlg.move_to(e.globalPos())
        dlg.exec()
        e.accept()


# ---------- 右键搜索框（输入框 + 演员/导演库联想，v1.40.13/14） ----------
class ClickOutsideCloser(QObject):
    """无边框对话框「点外面就关」（v1.46.10 反馈 2）。

    原来这个弹层用 `Qt.Popup`：它能自动「点外面关闭」，但 **Popup 窗口在 Windows 上
    不会被激活** —— 输入法要靠前台窗口的输入上下文才能挂上，于是弹层里根本切不了中文
    （只能打英文）。改成真正的 `Qt.Dialog`（可激活、能挂输入法）后，
    「点外面关闭」就得自己实现：在 QApplication 上装事件过滤器，点到面板外就 reject。
    """

    def __init__(self, dlg):
        super().__init__(dlg)
        self._dlg = dlg

    def eventFilter(self, obj, ev):
        try:
            if ev.type() == QEvent.MouseButtonPress and self._dlg.isVisible():
                if not self._dlg.geometry().contains(ev.globalPosition().toPoint()):
                    self._dlg.reject()
        except (RuntimeError, AttributeError):
            return False
        return False


class PersonSearchDialog(QDialog):
    """右键演员/导演头像弹出：输入框 + 跨「演员库 / 导演库」实时联想。

    外观（v1.40.15）：面板无边框、无系统标题栏；标题「替换「XX」」位于正文首行，
    右侧是明确的「放弃修改」按钮（= 取消，不改动本片，等同 Esc / 点击面板外）。

    交互：
    - 顶部输入框每键入即在两库按 name / alias / romaji 子串联想，列表实时刷新；
    - 空输入 → 默认推荐两库作品数最高的若干位；
    - 单击列表项，或在输入框按回车（自动选中当前顶部项）→ 选中该人并回调 on_pick(person_dict)；
    - 列表为空时回车无动作（必须点选联想结果）。

    v1.40.14：点选结果即把**当前影片该位**演员/导演替换为所选人（`on_context(old, new)` →
    HeroView._apply_person_replace → db.replace_media_person + 就地刷新演职人员信息），
    不再跳到「工具」界面。
    """

    def __init__(self, initial=None, old_name=None, on_pick=None, parent=None,
                 title=None, hint=None):
        super().__init__(parent)
        self._on_pick = on_pick
        self._old_name = old_name or ""
        # v2.0.6（反馈 3）：同一个弹层兼作「添加」（详情页演职人员旁的「＋」）用 ——
        # 只有标题与提示语不同，输入法/联想/点选那套逻辑完全复用，别复制第二份。
        self._hint_base = hint or ""
        # v1.46.10（反馈 2）：**不能再用 Qt.Popup** —— Popup 窗口在 Windows 上不激活，
        # 输入法挂不上，弹层里切不了中文（用户截图里的「输入框打不出中文」就是这个）。
        # 改成一个**能激活的无边框对话框**：输入法正常、Esc 照旧关闭；
        # 「点面板外面关闭」由 `ClickOutsideCloser` 补回来（原来 Popup 是白送的）。
        # v2.0.12（用户反馈「圆角外有黑框」）：无边框 + QSS 圆角还不够 —— 顶层窗口的
        # 表面不透明，圆角外没人绘制就是纯黑。交给 `uiwin.bare()` 开半透明 + 去系统投影。
        uiwin.bare(self)
        self._outside = None
        # 输入法相关：显式打开输入法事件，别让自绘/无边框链路把它关掉
        self.setAttribute(Qt.WA_InputMethodEnabled, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, False)
        self.setFocusPolicy(Qt.StrongFocus)
        # 弹层标题：给了 title 就用它（「添加演员 / 导演」），否则沿用「替换『XX』」
        _tt = title or (f"替换「{self._old_name}」" if self._old_name else "搜索演员 / 导演")
        self._title_text = _tt
        self.setWindowTitle(_tt)
        self.setMinimumWidth(380)
        self.setMaximumHeight(470)
        # 弹层自身不透明底色（避免离屏/真机透明），不走全局 QWidget 背景规则。
        # v2.0.12（用户反馈「圆角外有黑框」）：**半透明顶层窗口的根控件不画 QSS 底色**
        # —— 实测 `self.grab()` 整块 alpha=0（只有子控件在画）。所以圆角 + 底色必须交给
        # 一个**内层容器**（#PSDBody），根控件只留 0 margin 的外层布局。
        self.setStyleSheet(
            "QFrame#PSDBody{background:#18181b;border:1px solid #3f3f46;"
            "border-radius:10px;}"
        )
        _outer = QVBoxLayout(self)
        _outer.setContentsMargins(0, 0, 0, 0)
        _outer.setSpacing(0)
        self._body = QFrame()
        self._body.setObjectName("PSDBody")
        _outer.addWidget(self._body)
        lay = QVBoxLayout(self._body)
        lay.setContentsMargins(12, 10, 12, 12)
        lay.setSpacing(8)

        # —— 原顶部关闭栏「融入下方」：标题贴着正文放，右侧是明确的「放弃修改」按钮 ——
        head = QHBoxLayout()
        head.setContentsMargins(1, 0, 1, 0)
        head.setSpacing(8)
        self._title = QLabel(self._title_text)
        self._title.setStyleSheet(
            "font-size:13px;font-weight:bold;color:#ecedee;background:transparent;")
        head.addWidget(self._title)
        head.addStretch(1)
        self._cancel_btn = QPushButton("放弃修改")
        self._cancel_btn.setObjectName("Ghost")      # 复用全局次级按钮样式
        self._cancel_btn.setProperty("compact", "1")  # 窄按钮去 padding（见 style.qss）
        self._cancel_btn.setFixedHeight(26)
        self._cancel_btn.setCursor(Qt.PointingHandCursor)
        self._cancel_btn.setToolTip("不改动本片，直接关闭（Esc）")
        self._cancel_btn.clicked.connect(self.reject)
        head.addWidget(self._cancel_btn)
        lay.addLayout(head)

        self._edit = QLineEdit()
        self._edit.setPlaceholderText("输入姓名 / 别名 / 罗马音，自动联想…")
        self._edit.setClearButtonEnabled(True)
        # v1.46.10：确保输入框本身接收输入法事件（中文/日文均可直接输入）
        self._edit.setAttribute(Qt.WA_InputMethodEnabled, True)
        self._edit.setFocusPolicy(Qt.StrongFocus)
        self._edit.setInputMethodHints(Qt.ImhNone)
        lay.addWidget(self._edit)
        self._hint = QLabel(self._hint_base or "点选即替换本片该位 · 演员库 + 导演库 联想")
        self._hint.setStyleSheet("font-size:11px;color:#a1a1aa;background:transparent;")
        lay.addWidget(self._hint)
        self._list = QListWidget()
        self._list.setUniformItemSizes(True)
        lay.addWidget(self._list, 1)
        self._edit.textChanged.connect(self._on_text)
        self._edit.returnPressed.connect(self._on_return)
        self._list.itemClicked.connect(self._on_item_clicked)
        if initial:
            self._edit.setText(initial)
        else:
            self._refresh("")
        # 弹层显示后立即抢焦点，方便直接键入
        QTimer.singleShot(0, self._edit.setFocus)

    # ---------- 显示/关闭：保证能激活（输入法） + 点外面关闭 ----------
    def showEvent(self, e):
        super().showEvent(e)
        # 无边框对话框必须自己抢前台，否则 Windows 不把输入法上下文交给它
        self.raise_()
        self.activateWindow()
        self._edit.setFocus(Qt.OtherFocusReason)
        app = QApplication.instance()
        if app is not None and self._outside is None:
            self._outside = ClickOutsideCloser(self)
            app.installEventFilter(self._outside)

    def done(self, r):
        app = QApplication.instance()
        if app is not None and self._outside is not None:
            app.removeEventFilter(self._outside)
            self._outside = None
        super().done(r)

    def keyPressEvent(self, e):
        # Esc 关闭（Qt.Dialog 默认也支持，这里显式兜住无边框场景）
        if e.key() == Qt.Key_Escape:
            self.reject()
            return
        super().keyPressEvent(e)

    @staticmethod
    def _role_label(p):
        return "导演" if (p.get("role_type") or "") == "Director" else "演员"

    def _format(self, p):
        return f"{p.get('name', '')}　（{self._role_label(p)}）· {p.get('works') or 0} 部作品"

    def _refresh(self, kw):
        rows = db.search_people(kw, limit=60)
        self._list.blockSignals(True)
        self._list.clear()
        for p in rows:
            it = QListWidgetItem(self._format(p))
            it.setData(Qt.UserRole, p)
            self._list.addItem(it)
        self._list.blockSignals(False)
        if self._list.count():
            self._list.setCurrentRow(0)
        _pre = (self._hint_base + " · ") if self._hint_base else ""
        self._hint.setText(f"{_pre}联想结果：{self._list.count()} 位（演员库 + 导演库）")

    def _on_text(self, text):
        self._refresh(text)

    def _on_return(self):
        it = self._list.currentItem() or (self._list.item(0) if self._list.count() else None)
        if it is not None:
            self._pick(it.data(Qt.UserRole))

    def _on_item_clicked(self, item):
        self._pick(item.data(Qt.UserRole))

    def _pick(self, person):
        cb = self._on_pick
        self.accept()
        if cb and person:
            cb(person)

    def move_to(self, global_pos):
        """按光标位置放置弹层，并夹紧到屏幕可视区内。"""
        self.adjustSize()
        r = self.rect()
        r.moveTopLeft(global_pos)
        screen = QApplication.screenAt(global_pos) or QApplication.primaryScreen()
        avail = screen.availableGeometry() if screen else QRect()
        if avail.isNull():
            self.move(r.topLeft())
            return
        if r.right() > avail.right():
            r.moveRight(avail.right())
        if r.bottom() > avail.bottom():
            r.moveTop(max(avail.top(), global_pos.y() - r.height()))
        if r.left() < avail.left():
            r.moveLeft(avail.left())
        if r.top() < avail.top():
            r.moveTop(avail.top())
        self.setGeometry(r)


# ---------- 详情页 ----------
class RoundClose(QWidget):
    """圆形「×」小按钮（v2.0.8 反馈 1）：圆与叉**全部自绘**。

    为什么不再用 `QPushButton("×")`：16px 的圆里塞一个 13px 的「×」字形，
    字形的位置由字体的行高/侧承（ascent/descent、左边距）决定，不是由控件中心决定 ——
    实测叉号整体偏左上约 1.5px，用户反馈「× 没有处在圆心」。改成画两条线后，
    两条线的交点恒等于 `self.rect().center()`，任何字号 / DPI / 缩放下都不会偏。

    颜色（与全局暗色面板一致）：
      · 常态：灰底 `#3f3f46` + 亮灰叉；
      · 悬停 / 按下：红底 `#f87171` + 纯白叉（危险动作用红，一眼知道点了会删东西）。

    v2.0.9（反馈 1）：「圆里那个 × 太大」→ 叉的半臂长由 `d*0.225` 收到 **`d*0.18`**
    （= 原来的 80%，`K_RATIO` 一处改、标签与演员头像两处徽章同时生效）。
    `cross` 留给个别位置微调（1.0 = 标准，0.8 = 再小一档）。
    """

    K_RATIO = 0.18           # 叉的半臂长 / 直径（v2.0.8 是 0.225，v2.0.9 缩到 80%）

    def __init__(self, d=14, on_click=None, parent=None, tip="", cross=1.0):
        super().__init__(parent)
        self._d = int(d)
        self._hover = False
        self._down = False
        self._on_click = on_click
        self._cross = float(cross)
        self.setFixedSize(self._d, self._d)
        self.setCursor(Qt.PointingHandCursor)
        if tip:
            self.setToolTip(tip)
        # 提示框要能弹在这枚小圆上（父控件是自绘芯片，默认吃不到 hover 事件）
        self.setMouseTracking(True)

    # 外部偶尔要换回调（标签重建时）
    def set_callback(self, fn):
        self._on_click = fn

    def enterEvent(self, e):
        self._hover = True
        self.update()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self._hover = False
        self._down = False
        self.update()
        super().leaveEvent(e)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._down = True
            self.update()
            e.accept()
            return
        super().mousePressEvent(e)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton and self._down:
            self._down = False
            self.update()
            inside = self.rect().contains(e.position().toPoint())
            e.accept()
            if inside and self._on_click is not None:
                self._on_click()
            return
        super().mouseReleaseEvent(e)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        hot = self._hover or self._down
        r = self._d / 2.0
        c = QPointF(r, r)
        # 常态：近黑底 + 一圈细描边（和演职人员头像右上角那枚 × 同一套视觉，不抢标签的字）
        # 悬停：整枚转红 —— 删除是危险动作，指上去必须一眼看出来
        p.setBrush(QColor("#f87171" if hot else "#18181b"))
        p.setPen(Qt.NoPen if hot else QPen(QColor("#3f3f46"), 1.0))
        p.drawEllipse(c, r - 0.5, r - 0.5)
        pen = QPen(QColor("#ffffff" if hot else "#d4d4d8"),
                   max(1.35, self._d * 0.115))
        pen.setCapStyle(Qt.RoundCap)
        p.setPen(pen)
        k = self._d * self.K_RATIO * self._cross    # 14px → 2.52px 半臂长（v2.0.9：缩到 80%）
        p.drawLine(QPointF(c.x() - k, c.y() - k), QPointF(c.x() + k, c.y() + k))
        p.drawLine(QPointF(c.x() - k, c.y() + k), QPointF(c.x() + k, c.y() - k))
        p.end()


class RoundPlus(QAbstractButton):
    """胶囊/圆形「＋」小按钮（v2.0.9 反馈 3）：框与加号**全部自绘**。

    原来是 `compact_button("＋", 28, 24)` —— QPushButton 里塞一个全角「＋」字形。
    真机截图像素实测（`docs/preview` 的同一批图）：
      · 框包围盒 x58..85 / y6..29 → 28×24，几何中心 **(71.5, 17.5)**；
      · 「＋」墨迹 x68..72 / y17..22 → 中心 **(70.0, 19.5)**。
    即**偏左 1.5px、偏下 2px**，用户反馈的「+ 不在图形正中央」就是这 2.5px。
    根因与 `RoundClose` 同一条：字形落点由字体度量（ascent/descent/侧承）决定，
    不由控件中心决定。改成两条线后，交点恒为 `(w/2, h/2)`，任何 DPI 都不偏。

    外观对齐 `#Ghost`：透明底 + `rgba(255,255,255,.14)` 细边；悬停转主题高亮色。
    """

    def __init__(self, w=28, h=24, parent=None, tip="", radius=None):
        super().__init__(parent)
        self.setFixedSize(int(w), int(h))
        self.setCursor(Qt.PointingHandCursor)
        if tip:
            self.setToolTip(tip)
        self.setAttribute(Qt.WA_Hover, True)
        # None → 取 min(w,h)/2，即原来 `border-radius` 被 Qt 钳到的高度一半（胶囊形）
        self._radius = radius
        self._arm = 3.0          # 加号半臂长（原字形实测约 5×6px，这里 6×6px）

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        hot = self.underMouse() or self.isDown()
        acc = accent_rgb()
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        rad = self._radius if self._radius is not None else min(r.width(), r.height()) / 2.0
        if hot:
            bgc = QColor(acc)
            bgc.setAlphaF(0.16 if not self.isDown() else 0.26)
            p.setBrush(bgc)
            bd = QColor(acc)
            bd.setAlphaF(0.55)
            p.setPen(QPen(bd, 1.0))
        else:
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor(255, 255, 255, 36), 1.0))
        p.drawRoundedRect(r, rad, rad)
        pen = QPen(QColor("#fafafa" if hot else "#ecedee"), 1.35)
        pen.setCapStyle(Qt.RoundCap)
        p.setPen(pen)
        c = QPointF(self.width() / 2.0, self.height() / 2.0)
        a = self._arm
        p.drawLine(QPointF(c.x() - a, c.y()), QPointF(c.x() + a, c.y()))
        p.drawLine(QPointF(c.x(), c.y() - a), QPointF(c.x(), c.y() + a))
        p.end()

    def enterEvent(self, e):
        self.update()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self.update()
        super().leaveEvent(e)

    def mousePressEvent(self, e):
        super().mousePressEvent(e)
        self.update()

    def mouseReleaseEvent(self, e):
        super().mouseReleaseEvent(e)
        self.update()


class TagChip(QWidget):
    """标签胶囊 + 右上角圆形「×」（v2.0.8 反馈 1，重写 v2.0.6 的版本）。

    v2.0.6 用「QWidget + QSS + QHBoxLayout(QLabel, QPushButton)」拼，出了两个问题：
      ① **圆角丢失**：QSS 写 `border-radius:11px`，但芯片被布局压到只有 18px 高 ——
         Qt 在「圆角半径 > 高度/2」时会**静默放弃圆角**，退化成直角矩形。
         用户看到的「标签变方了」就是这个（半径本身没写错，是高度不够了）。
      ② **× 不在圆心**：见 `RoundClose` 的说明。

    现在整枚芯片自绘（圆角按高度算 = 永远是个胶囊），只有那枚「×」是子控件：

        ┌───────────────┐
        │             (×)│   ← 徽章圆心正好压在胶囊的右上角上（探出 OVER 像素）
        └───┴───────────┘
      · 胶囊矩形 = (0, OVER, W-OVER, PILL_H)，半径 = PILL_H/2 → 药丸形，不可能变方；
      · 徽章是**容器内**的绝对定位子控件，不参与布局，所以探出去的部分不会被裁掉，
        也不会把胶囊顶高（v2.0.6 的 `AlignTop` 就是被布局改高度的元凶）。
    """

    PILL_H = 20          # 胶囊净高
    PAD_L = 10
    PAD_R = 10
    BADGE = 14           # 圆形「×」直径
    OVER = 7             # 徽章圆心压在胶囊右上角 → 向上/向右各探出 7px

    def __init__(self, text, on_delete=None, parent=None):
        super().__init__(parent)
        self.setObjectName("TagChip")        # 探针 / 冒烟按这个名字找芯片
        self._text = str(text)
        self._hover = False
        f = QFont(self.font())
        f.setPixelSize(12)
        self.setFont(f)
        self._tw = QFontMetrics(f).horizontalAdvance(self._text)
        self.setFixedSize(self.PAD_L + self._tw + self.PAD_R + self.OVER,
                          self.PILL_H + self.OVER)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip("标签：%s" % self._text)
        self.setMouseTracking(True)
        self._dot = RoundClose(self.BADGE, on_delete, self,
                               tip="删除标签「%s」" % self._text)
        self._dot.move(self.width() - self.BADGE, 0)     # 中心 = (W-7, 7) = 胶囊右上角

    # ---------- 外观 ----------
    def enterEvent(self, e):
        self._hover = True
        self.update()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self._hover = False
        self.update()
        super().leaveEvent(e)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        pill = QRectF(0.5, self.OVER + 0.5, self.width() - self.OVER - 1.0,
                      self.PILL_H - 1.0)
        rad = pill.height() / 2.0                       # = 9.5 → 永远是药丸
        p.setPen(QPen(QColor("#52525b" if self._hover else "#3f3f46"), 1.0))
        p.setBrush(QColor("#2f2f34" if self._hover else "#27272a"))
        p.drawRoundedRect(pill, rad, rad)
        p.setPen(QColor("#ecedee" if self._hover else "#d4d4d8"))
        p.drawText(QRectF(self.PAD_L, self.OVER, self._tw + 2, self.PILL_H),
                   int(Qt.AlignLeft | Qt.AlignVCenter), self._text)
        p.end()


class HeroView(QScrollArea):
    def __init__(self, media, on_open_actor=None, on_back=None, on_changed=None,
                 on_person_replaced=None, on_open_actors=None):
        super().__init__()
        self.media = media
        self.on_open_actor = on_open_actor
        self.on_back = on_back
        self.on_changed = on_changed
        self.on_person_replaced = on_person_replaced   # (old_person, new_person) → 通知主窗
        # v1.43.0（反馈 6）：「更多 → 查看演员库」。此前该菜单项是空占位
        # （`lambda: self.on_back and None`），点了没有任何反应。
        self.on_open_actors = on_open_actors
        self._cast_box = None
        self._cast_layout = None      # v1.46.10：演职人员信息所在的横向布局（就地重建用）
        self._body_layout = None
        self.setWidgetResizable(True)
        self._build()

    def _build(self):
        m = self.media
        content = QWidget()
        root = QVBoxLayout(content)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # 顶部返回行（v1.37.0 反馈 3）：仅在确实需要返回按钮时才建这一行。
        # 首页右侧详情 on_back=None，原本仍建一个空 topbar（上边距 10px）会露出一条
        # 顶部空白带，看起来像「少了几个像素」。on_back 为 None 时直接不建，让横幅顶到顶端。
        if self.on_back is not None:
            topbar = QWidget()
            tl = QHBoxLayout(topbar)
            tl.setContentsMargins(18, 10, 18, 0)
            back = QPushButton("← 返回")
            back.setObjectName("Ghost")
            back.clicked.connect(self.on_back)
            tl.addWidget(back)
            tl.addStretch(1)
            root.addWidget(topbar)

        # 横幅
        banner = HeroBanner(430)
        fanart = m.get("fanart") or m.get("poster")
        banner.set_image(fanart)
        bl = QVBoxLayout(banner)
        bl.setContentsMargins(28, 0, 28, 22)
        bl.addStretch(1)

        # 操作按钮（v1.19.1 反馈 2：播放 / 收藏 / 评分 / 更多 统一移到「标题上方」）
        bl.addLayout(self._action_row(m))
        # 标题（v1.45.4 反馈 1）：与简介同规则 —— **最多 2 行**，放不下「 ...」，高度锁 2 行。
        # 长番号标题在窄面板会折 3~4 行，把下面的元数据挤走，所以这里也用 ElidedLabel。
        # v2.0.5（反馈 2）：收藏的影片标题走金黄色（见 FAV_TITLE），颜色只在
        # `_apply_title_color()` 一处算 —— 收藏按钮是就地改状态、不重建页面，
        # 所以 `_toggle_fav()` 里要再调它一次，否则金币色要等下次进详情页才生效。
        _t = ElidedLabel(m.get("title", ""), max_lines=2, px=34)
        _apply_text_shadow(_t)
        bl.addWidget(_t)
        self._title_lbl = _t
        self._apply_title_color()
        # 元数据行（流式：窄面板自动换行 —— v1.19.1 反馈 1）
        meta = FlowLayout(spacing=12)
        self._meta = meta          # v1.18.0 反馈 97：评分写回后即时刷新此行
        # v2.0.8（反馈 2）：本行**第一个「★ 5.0」改成金色**（RATE_GOLD = #f5a524）。
        # 原来它是链接蓝 `#66a9ff` —— 用户圈出的「下面蓝色框里的评分」就是这处。
        # 另一处同规则染色在 `_refresh_meta()`（打完分即时重刷这一行），两处必须同改。
        rating = f"★ {m.get('rating')}" if m.get("rating") else "★ —"
        year = m.get("year") or "—"
        country = f"({m.get('country')})" if m.get("country") else ""
        kind_cn = {"movie": "电影", "tvshow": "剧集", "episode": "分集"}.get(m.get("kind"), "")
        parts = [rating, f"{year}{country}", m.get("genres") or "—"]
        if m.get("runtime"):
            parts.append(m["runtime"])
        if m.get("certification"):
            parts.append(m["certification"])
        if isinstance(m.get("user_rating"), (int, float)):
            parts.append(f"我评 {m['user_rating']:.1f}★")
        for i, t in enumerate(parts):
            meta.addWidget(_label(str(t), 12, False, "#d4d4d8" if i else RATE_GOLD, shadow=True))
        meta.addWidget(_label(kind_cn, 12, False, "#d4d4d8", shadow=True))
        meta.addStretch(1)
        bl.addLayout(meta)
        # 简介（v1.45.3 反馈 1）：**最多 2 行**，放不下用「 ...」收尾。
        # 之前按**字数**截断（>220 字才截），窄面板照样折成 6 行 —— 用户截图就是这种情况；
        # 现在按像素折行取前 2 行，且高度固定 2 行，面板不再抖动。
        plot = (m.get("plot") or "（无简介）").strip()
        _pl = ElidedLabel(plot, max_lines=2, px=12)
        _pl.setStyleSheet("color:#d4d4d8;")
        _apply_text_shadow(_pl)
        bl.addWidget(_pl)
        # 徽章
        badges = [b for b in (m.get("quality") or "").split(",") if b]
        if badges:
            bl.addLayout(self._badge_row(badges))

        root.addWidget(banner)

        # 主体
        body = QWidget()
        bv = QVBoxLayout(body)
        bv.setContentsMargins(28, 18, 28, 24)
        bv.setSpacing(14)
        self._body_layout = bv
        bv.addWidget(self._intro_section(m))
        # v1.46.9 反馈 3：标签行（紧挨「基本信息」，方便一起改）
        bv.addWidget(self._tag_section(m))
        # v1.46.9 反馈 2：extrafanart 剧照横条（没有这个目录时整块不建）
        still_box = self._extrafanart_section(m)
        if still_box is not None:
            bv.addWidget(still_box)
        # v1.46.10（反馈 1）：演职人员信息已并入 `_intro_section`（贴「基本信息」右侧），
        # 这里不再整块独占一行；文件信息仍在底部。
        bv.addWidget(self._file_section(m))
        parts_box = self._parts_section(m)
        if parts_box is not None:
            bv.addWidget(parts_box)
        bv.addWidget(self._links_section(m))
        bv.addStretch(1)
        root.addWidget(body, 1)

        self.setWidget(content)

    def _apply_title_color(self):
        """收藏的影片标题用金黄色（v2.0.5 反馈 2）；未收藏保持近白。

        单独抽出来是因为收藏按钮**不重建页面**（`_toggle_fav` 只改 `self.media` 与按钮
        文字），颜色必须跟着就地重算，否则要退出再进才变色。
        """
        lbl = getattr(self, "_title_lbl", None)
        if lbl is None:
            return
        col = FAV_TITLE if self.media.get("favorite") else "#ecedee"
        try:
            lbl.setStyleSheet("color:%s;font-weight:bold;" % col)
        except RuntimeError:          # 页面已换掉，C++ 对象没了
            pass

    def _intro_section(self, m):
        """海报 + 基本信息 + 演职人员信息（v1.46.10 反馈 1：三栏并排，左图右文）。

        此前「演职人员信息」独占一整行（海报/基本信息的**右侧**大片空白没人用），
        用户要求把它挪到「基本信息」旁边。现在：
            [海报 150] [基本信息 230] [演职人员信息 —— 占满剩余宽度]
        演员行本来就是横向可滚的 `QScrollArea`，放进窄栏后自动按需出横向滚动条，
        窄面板（首页右侧详情栏）下也不会撑出页面级横向滚动条。
        文件信息仍留在主体底部（`_build` 里单独一行）。
        """
        box = QWidget()
        h = QHBoxLayout(box)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(16)
        # v1.46.10：右键替换演员后要**就地重建**这一块，故记住它所在的布局
        self._cast_layout = h

        poster = QLabel()
        pm = cover_pixmap(m.get("poster") or m.get("fanart"), 150, 225)
        if pm.isNull():
            pm = placeholder_pixmap(150, 225, text=(m.get("title") or "影")[:1] or "影")
        poster.setPixmap(pm)
        poster.setFixedSize(150, 225)
        poster.setStyleSheet("border-radius:4px;background:#18181b;")
        h.addWidget(poster)

        # 基本信息：**定宽**容器。不能像原来那样给 stretch —— 它有 stretch 时会把
        # 右侧全部宽度吃掉，演员栏就没地方站了；而定宽后 `_kv` 的值列本身是
        # `QSizePolicy.Ignored`（可取用剩余宽度），不会因为收窄而塌成 0。
        facts_host = QWidget()
        facts_host.setFixedWidth(230)
        facts = QVBoxLayout(facts_host)
        facts.setContentsMargins(0, 0, 0, 0)
        facts.setSpacing(4)
        facts.addWidget(_label("基本信息", 15, True))
        rows = [
            ("类型", mm.kind_cn(m.get("kind")) or "—"),
            ("年份", str(m.get("year")) if m.get("year") else "—"),
            ("分级", m.get("certification") or "—"),
            ("时长", m.get("runtime") or "—"),
            ("画质", m.get("quality") or "—"),
            ("制片", m.get("studio") or "—"),
            ("媒体库", m.get("library") or "—"),
            ("系列", m.get("collection") or "—"),
        ]
        for k, v in rows:
            facts.addWidget(self._kv(k, v))
        facts.addStretch(1)
        h.addWidget(facts_host)

        # 演职人员信息（原 `_build` 里的独立一行）：占满右侧剩余宽度，顶部对齐
        self._cast_box = self._cast_section(m)
        h.addWidget(self._cast_box, 1, Qt.AlignTop)
        return box

    # ---------- 标签行（v1.46.9 反馈 3） ----------
    def _tag_values(self, m=None):
        raw = (m or self.media).get("tags") or ""
        return [t.strip() for t in str(raw).split(",") if t.strip()]

    def _tag_section(self, m):
        """标签行：现有标签（芯片，每枚自带右上角「×」） + 「＋」添加按钮。

        v2.0.6（反馈 4）：撤掉原来的「－」按钮（它要弹菜单再选「删除『XX』」，两步才删一个），
        删除改为点芯片上的 ×。因为「－」没了，「清空全部标签」挪到芯片的**右键菜单**里
        （见 `_tag_chip`），否则这个能力会凭空消失。
        """
        box = QWidget()
        v = QVBoxLayout(box)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(8)

        head = QHBoxLayout()
        head.setSpacing(6)
        head.addWidget(_label("标签", 15, True))
        add = RoundPlus(28, 24, tip="添加标签")
        add.clicked.connect(self._add_tag)
        head.addWidget(add)
        head.addStretch(1)
        v.addLayout(head)

        tags = self._tag_values(m)
        host = QWidget()
        flow = FlowLayout(host, spacing=8)
        if tags:
            for t in tags:
                flow.addWidget(self._tag_chip(t))
        else:
            flow.addWidget(_label("（还没有标签，点「＋」添加）", 12, False, "#71717a"))
        v.addWidget(host)
        return box

    def _del_tag_btn_style(self):
        """已废弃（v2.0.8）：芯片的「×」改成自绘的 `RoundClose`，不再走 QSS。

        保留这个空壳只是为了让旧探针 / 旧脚本里 `getsource` 之类的断言不至于 KeyError；
        新代码一律不要调它。
        """
        return ""

    def _tag_chip(self, text):
        """标签芯片（v2.0.8 反馈 1 重写）：药丸 + **右上角圆形 ×**，点 × 即删这个标签。

        v2.0.6 那一版是「QWidget + QSS 圆角 + 布局里的 QPushButton('×')」，两处硬伤：
          · `border-radius:11px` 遇上 18px 高的芯片 → 半径 > 高度/2，**Qt 静默退成直角**；
          · 「×」是字形，位置由字体度量决定 → 不在圆心。
        现在换成 `TagChip`（整枚自绘、半径 = 高度/2）+ `RoundClose`（两条线自绘），
        圆角和叉号中心都由几何算出，不依赖字体与 QSS 的隐式规则。
        右键仍能唤出「删除某标签 / 清空全部标签」的旧菜单（保留批量能力）。
        """
        chip = TagChip(text, on_delete=lambda t=text: self._del_tag(t))
        chip.setContextMenuPolicy(Qt.CustomContextMenu)
        chip.customContextMenuRequested.connect(
            lambda _p, w=chip: self._remove_tag_menu(w))
        return chip

    def _del_tag(self, text):
        """删掉单个标签（芯片上的 ×）。不弹确认 —— 误删了点「＋」打回来即可。"""
        self._apply_tags([x for x in self._tag_values() if x != text])

    @staticmethod
    def _split_tags(text):
        """用户输入的标签串 → 列表。逗号 / 中文逗号 / 顿号 / 分号 / 空白都当分隔符。"""
        import re as _re
        return [t for t in _re.split(r"[,，、;；\s]+", str(text or "")) if t.strip()]

    def _add_tag(self):
        cur = self._tag_values()
        text, ok = QInputDialog.getText(
            self, "添加标签", "标签（多个用逗号分隔）：", QLineEdit.Normal, "")
        if not ok or not str(text).strip():
            return
        new = [t for t in self._split_tags(text) if t not in cur]
        if not new:
            return
        self._apply_tags(cur + new)

    def _remove_tag_menu(self, anchor):
        cur = self._tag_values()
        menu = uiwin.menu(self)
        if not cur:
            a = QAction("（暂无标签）", self)
            a.setEnabled(False)
            menu.addAction(a)
        for t in cur:
            act = menu.addAction(f"删除「{t}」")
            act.triggered.connect(lambda _=False, tag=t: self._apply_tags(
                [x for x in self._tag_values() if x != tag]))
        if cur:
            menu.addSeparator()
            clr = menu.addAction("清空全部标签")
            clr.triggered.connect(lambda: self._apply_tags([]))
        menu.exec(anchor.mapToGlobal(anchor.rect().bottomLeft()))

    def _apply_tags(self, tags):
        """落库 + 写回 nfo（`<tag>`），然后重建本页让标签行立刻反映结果。"""
        tags = [str(t).strip() for t in (tags or []) if str(t).strip()]
        mid = self.media.get("id")
        if mid is not None:
            self.media["tags"] = db.set_media_tags(mid, tags)     # 归一化后的真值
        else:
            self.media["tags"] = ",".join(tags)
        # 写回 nfo：失败不弹框（有的影片本来就没 nfo），库里已经生效，界面照常刷新
        try:
            nfo_mod.write_tags(self.media.get("nfo_path"), tags)
        except Exception:
            pass
        self._rebuild_page()
        if self.on_changed:
            self.on_changed()

    def _rebuild_page(self):
        """就地重建详情页（保留竖向滚动位置）。`_reload` 与标签增删共用。"""
        bar = self.verticalScrollBar()
        pos = bar.value()
        old = self.takeWidget()      # 先摘掉旧内容，避免 setWidget 时残留
        if old is not None:
            old.deleteLater()
        self._build()
        bar.setValue(pos)

    # ---------- 剧照（extrafanart，v1.46.9 反馈 2） ----------
    def _extrafanart_section(self, m):
        """片源目录 `extrafanart/` 里的剧照，做成可左右滑动的横条。"""
        stills = find_extrafanart(m)
        if not stills:
            return None
        box = QWidget()
        v = QVBoxLayout(box)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(8)

        head = QHBoxLayout()
        head.setSpacing(6)
        head.addWidget(_label(f"剧照（{len(stills)}）", 15, True))
        head.addStretch(1)
        prev = compact_button("‹", 28, 24, "向左翻")
        nxt = compact_button("›", 28, 24, "向右翻")
        head.addWidget(prev)
        head.addWidget(nxt)
        v.addLayout(head)

        host = QWidget()
        hl = QHBoxLayout(host)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.setSpacing(8)
        for i, p in enumerate(stills):
            hl.addWidget(self._still_cell(p, i, stills))
        hl.addStretch(1)

        strip = StillStrip()
        strip.setWidget(host)
        strip.setFixedHeight(_STILL_H + 18)      # 图高 + 横向滚动条
        prev.clicked.connect(lambda: strip.page(-1))
        nxt.clicked.connect(lambda: strip.page(1))
        v.addWidget(strip)
        return box

    def _still_cell(self, path, idx, paths):
        lab = QLabel()
        pm = cover_pixmap(path, _STILL_W, _STILL_H)
        if pm.isNull():
            pm = placeholder_pixmap(_STILL_W, _STILL_H, text="剧")
        lab.setPixmap(pm)
        lab.setFixedSize(_STILL_W, _STILL_H)
        lab.setCursor(Qt.PointingHandCursor)
        lab.setToolTip(os.path.basename(path))
        lab.setStyleSheet("border-radius:4px;background:#18181b;")
        lab.mousePressEvent = lambda e, i=idx: self._open_still(paths, i)
        return lab

    def _open_still(self, paths, idx):
        dlg = StillViewer(paths, idx, self)
        dlg.exec()

    def _badge_row(self, badges):
        row = QHBoxLayout()
        row.setSpacing(6)
        order = ["4K", "1080P", "720P", "HDR10", "杜比视界", "Atmos", "DTS:X", "TrueHD"]
        # v2.0.0：改 HeroUI 亮色 chip —— 底用中高亮度色 + 深字，暗色面板上才读得清
        color = {"4K": "#66a9ff", "HDR10": "#f5a524", "杜比视界": "#9353d3",
                 "Atmos": "#338ef7", "DTS:X": "#17c964", "TrueHD": "#17c964"}
        for b in order:
            if b in badges:
                lab = QLabel(b)
                c = color.get(b, "#71717a")
                lab.setStyleSheet(
                    f"background:{c};color:#0a0a0b;font-weight:bold;font-size:11px;"
                    "border-radius:6px;padding:2px 8px;")
                row.addWidget(lab)
        row.addStretch(1)
        return row

    def _action_row(self, m):
        # v1.19.1 反馈 1：改用流式布局 —— 窄面板下按钮自动换行，不再撑出横向滚动条
        row = FlowLayout(spacing=10)
        play = QPushButton("播放")
        play.setObjectName("Primary")
        play.setMinimumWidth(120)
        play.clicked.connect(self._play)
        row.addWidget(play)

        # v1.20.0：收藏 / 评分 / 刷新 / 更多 改用 #HeroAct（深底 + 鎏金描边 + 亮字）。
        # 原先复用 #Ghost，叠在明亮的 fanart 剧照上几乎看不见（用户反馈「融入背景」）。
        fav = QPushButton("已收藏" if m.get("favorite") else "收藏")
        fav.setObjectName("HeroAct")
        fav.clicked.connect(self._toggle_fav)
        self._fav_btn = fav
        row.addWidget(fav)

        rate = QPushButton("")
        rate.setObjectName("HeroAct")
        rate.clicked.connect(self._rate)
        self._rate_btn = rate
        self._rate_style()          # v2.0.6（反馈 1）：文案 + 颜色一处算（金色 / 用户评分橙）
        row.addWidget(rate)

        # v1.20.0 新增：只针对本片重读 nfo 并刷新（不重扫整个媒体库）
        refresh = QPushButton("刷新")
        refresh.setObjectName("HeroAct")
        refresh.setToolTip("重新读取本片对应的 nfo 文件，并刷新此页信息（保留收藏 / 评分 / 播放次数）")
        refresh.clicked.connect(self._refresh)
        self._refresh_btn = refresh
        row.addWidget(refresh)

        more = QPushButton("更多")
        more.setObjectName("HeroAct")
        more.clicked.connect(lambda: self._more_menu(more))
        row.addWidget(more)
        row.addStretch(1)
        return row

    def _more_menu(self, anchor):
        menu = uiwin.menu(self)
        a1 = QAction("在资源管理器中显示", self)
        a1.triggered.connect(lambda: player_mod.reveal_in_explorer(self.media.get("file_path", "")))
        a2 = QAction("复制文件路径", self)
        a2.triggered.connect(self._copy_path)
        a3 = QAction("查看演员库", self)
        # v1.43.0（反馈 6）：这里原来是 `lambda: self.on_back and None` —— **纯占位**，
        # 点了什么都不会发生（用户截图反馈「没有反应」）。现在接到主窗的演员库页。
        a3.triggered.connect(self._open_actor_lib)
        menu.addAction(a1); menu.addAction(a2); menu.addAction(a3)
        # v1.43.4（真机 app.log 抓到）：**先抓住顶层窗口再 exec**。
        # 点「查看演员库」会 `go()` 重建页面 → 本 HeroView 在 menu.exec() 收尾前就被
        # deleteLater 销毁，之后再 `self.window()` 就是 libshiboken 的
        # 「Internal C++ object already deleted」RuntimeError。
        _win = self.window()
        menu.exec(anchor.mapToGlobal(anchor.rect().bottomLeft()))
        # 用**类**访问（不用 self）：此时 self 可能已被 go() 销毁，走实例访问有风险
        HeroView._repaint_after_menu(_win)

    @staticmethod
    def _repaint_after_menu(win=None):
        """菜单关闭后强制整窗重绘（v1.43.1 反馈 3；v1.43.4 加空值/失效兜底）。"""
        try:
            if win is None:
                return
            if hasattr(win, "_repaint_shell"):
                win._repaint_shell()
            else:
                win.update()
            win.repaint()
        except Exception:
            # 顶层窗口若也已被销毁，忽略即可 —— 不该为了一次重绘把异常抛给主循环
            pass

    def _open_actor_lib(self):
        """v1.43.0（反馈 6）：「查看演员库」—— 导航到主窗的演员库页。"""
        if self.on_open_actors:
            self.on_open_actors()

    def _copy_path(self):
        QApplication.clipboard().setText(self.media.get("file_path") or "")

    def _play(self):
        res = player_mod.launch(self.media.get("file_path", ""))
        if res["ok"] and self.media.get("id") is not None:
            db.mark_played(self.media["id"])
            self.media["play_count"] = (self.media.get("play_count") or 0) + 1
        elif not res["ok"]:
            QMessageBox.warning(self, "播放失败", res["msg"])

    def _toggle_fav(self):
        if self.media.get("id") is None:
            return
        new = db.toggle_favorite(self.media["id"])
        self.media["favorite"] = new
        self._fav_btn.setText("已收藏" if new else "收藏")
        self._apply_title_color()          # v2.0.5：收藏 → 标题变金黄色（就地生效）
        if self.on_changed:
            self.on_changed()

    # ---------- 用户评分（写库 + 回写 nfo） ----------
    def _rate_label(self, m):
        """评分按钮的文案（v2.0.6 起「评过」显示为「用户评分 X.X」）。"""
        v = (m or {}).get("user_rating")
        return "用户评分 %.1f" % v if isinstance(v, (int, float)) else "评分"

    def _rate_style(self):
        """v2.0.6（反馈 1）：评分按钮的**文案 + 颜色**在这里一次算完。

        v2.0.8（反馈 2）：用户重新指定了两处颜色 ——
          · 这枚**按钮**（红框那个「评分」）→ 白字（`#ffffff`）。上一版给的是金色，
            和标题上方的元数据行评分撞成两片黄，用户要求「按钮归按钮、评分归评分」；
          · 标题下方那行元数据里的 **★ 5.0** → 金色（见 `_build` / `_refresh_meta`）。
        评过分的状态不变：「用户评分 7.5」仍然是**橙色 + 加粗**（RATE_USER），
        一眼区分「我自己打的分」。
        只 inline 覆盖 color / font-weight：按钮底、鎏金描边、悬停态仍由 QSS 的
        `#HeroAct` 决定 —— 这里若写整条 QSS 会把那套描边一起冲掉。
        """
        btn = getattr(self, "_rate_btn", None)
        if btn is None:
            return
        v = self.media.get("user_rating")
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            css = "color:%s;font-weight:bold;" % RATE_USER
        else:
            css = "color:#ffffff;"
        try:
            btn.setText(self._rate_label(self.media))
            btn.setStyleSheet(css)
        except RuntimeError:
            pass

    def _rate(self):
        if self.media.get("id") is None:
            return
        dlg = RateDialog(self, self.media.get("user_rating"))
        if dlg.exec() != QDialog.Accepted:
            return
        val = dlg.value
        db.set_user_rating(self.media["id"], val)
        self.media["user_rating"] = val
        nfo_mod.write_user_rating(self.media.get("nfo_path"), val)
        self._rate_style()         # v2.0.6：文案与颜色一起变（金色 ⇄ 橙色加粗）
        self._refresh_meta()       # v1.18.0 反馈 97：即时刷新顶部「我评 X.X★」
        if self.on_changed:
            self.on_changed()

    def _refresh_meta(self):
        """v1.18.0（反馈 97）：用户评分写回后即时刷新详情页顶部元数据行（含「我评 X.X★」）。"""
        meta = getattr(self, "_meta", None)
        if meta is None:
            return
        while meta.count():
            item = meta.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()
        m = self.media
        rating = f"★ {m.get('rating')}" if m.get("rating") else "★ —"
        year = m.get("year") or "—"
        country = f"({m.get('country')})" if m.get("country") else ""
        kind_cn = {"movie": "电影", "tvshow": "剧集", "episode": "分集"}.get(m.get("kind"), "")
        parts = [rating, f"{year}{country}", m.get("genres") or "—"]
        if m.get("runtime"):
            parts.append(m["runtime"])
        if m.get("certification"):
            parts.append(m["certification"])
        if isinstance(m.get("user_rating"), (int, float)):
            parts.append(f"我评 {m['user_rating']:.1f}★")
        for i, t in enumerate(parts):
            meta.addWidget(_label(str(t), 12, False, "#d4d4d8" if i else RATE_GOLD, shadow=True))
        meta.addWidget(_label(kind_cn, 12, False, "#d4d4d8", shadow=True))
        meta.addStretch(1)

    # ---------- 单片 nfo 重扫 / 刷新（v1.20.0） ----------
    def _reload(self):
        """按 id 重新从数据库读取本片数据，并重建整个详情界面（不重新解析 nfo）。"""
        mid = self.media.get("id")
        if mid is None:
            return
        row = db.get_media(mid)
        if not row:
            return
        self.media = row
        self._rebuild_page()

    def _refresh(self):
        """「刷新」：只重新读取本片对应的 nfo 并回写数据库，然后重建本页。

        不重扫整个媒体库（数万部时整库重扫很慢）；用户态字段（收藏 / 播放次数）不受影响，
        nfo 未写 `<userrating>` 时库中已有的评分也会保留（见 `scanner.rescan_one`）。
        """
        if self.media.get("id") is None:
            return
        res = scanner_mod.rescan_one(self.media["id"])
        if not res.get("ok"):
            QMessageBox.warning(self, "刷新失败", res.get("msg") or "未知错误")
            return
        self._reload()
        if self.on_changed:
            self.on_changed()

    def _cast_section(self, m):
        box = QWidget()
        v = QVBoxLayout(box)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(6)
        # v2.0.6（反馈 3）：与「标签」同一套头部 —— 标题 + 「＋」。
        # 「－」不再建（反馈 4：删除改成每个头像右上角的「×」）。
        head = QHBoxLayout()
        head.setSpacing(6)
        head.addWidget(_label("演职人员信息", 15, True))
        add = RoundPlus(28, 24, tip="从演员库 / 导演库添加一位到本片")
        add.clicked.connect(self._add_person)
        head.addWidget(add)
        head.addStretch(1)
        v.addLayout(head)
        cast = db.get_cast(m["id"]) if m.get("id") else []
        # v2.0.7（反馈 2）：这一排头像的**显示顺序**由 `cast_sort_key` 决定 ——
        #   女 > 男 > 未知，再 演员 > 导演 > 其他（同档保留 nfo 里的 person_order）。
        # 只排「显示」，库里的 person_order 一个字节都不动：下次扫描回写 nfo 时
        # 仍按原来的编排顺序，不会因为看了两眼界面就把数据改了。
        cast = sorted(cast, key=cast_sort_key)
        if not cast:
            v.addWidget(_label("（无演职人员信息，点「＋」从演员库/导演库添加）", 12, False, "#a1a1aa"))
            return box
        row_host = QWidget()
        rl = QHBoxLayout(row_host)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(8)
        for p in cast:
            rl.addWidget(CastAvatar(p, self.on_open_actor, on_context=self._apply_person_replace,
                                    on_remove=self._remove_person))
        rl.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(row_host)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setFixedHeight(170)
        scroll.setStyleSheet("background:transparent;")
        v.addWidget(scroll)
        return box

    # ---------- 演职人员增删（v2.0.6 反馈 3 / 4） ----------
    def _add_person(self):
        """「＋」→ 打开演员/导演联想框，点选即把该人**加进本片**演职人员。

        与右键「替换」（`_apply_person_replace`）互补：那个是换掉现有的某一位，
        这个是**新增**一位（比如 nfo 里漏了导演）。加完立刻重建演职人员区，
        并同步回写 nfo（否则下次扫描按 nfo 重建关联时会被抹掉）。
        """
        mid = (self.media or {}).get("id")
        if mid is None:
            return
        have = {p.get("id") for p in (db.get_cast(mid) or []) if p.get("id") is not None}

        def _pick(p):
            pid = (p or {}).get("id")
            name = (p or {}).get("name") or ""
            if pid is None:
                return
            if pid in have:
                QMessageBox.information(self, "已在演职人员里",
                                        "「%s」已经在本片演职人员中，无需重复添加。" % name)
                return
            cast = db.get_cast(mid) or []
            order = max([int(x.get("person_order") or 0) for x in cast] + [-1]) + 1
            # 导演的 char_role 沿用 nfo 的「导演」写法（`_parse_directors` 就是这么给的），
            # 演员留空 → 界面回落显示 role_type（Actor），与既有数据一模一样。
            role = "导演" if is_director_role((p or {}).get("role_type")) else ""
            db.link_media_person(mid, pid, role, order)
            self._sync_people_to_nfo()
            QTimer.singleShot(0, self._refresh_cast)
            if self.on_changed:
                self.on_changed()

        dlg = PersonSearchDialog(initial="", old_name="", on_pick=_pick, parent=self.window(),
                                 title="添加演员 / 导演",
                                 hint="点选即加入本片演职人员")
        dlg.move_to(QCursor.pos())
        dlg.exec()

    def _remove_person(self, person):
        """头像右上角「×」→ 把这个人从**本片**移除（不动演员库里的这个人）。"""
        mid = (self.media or {}).get("id")
        pid = (person or {}).get("id")
        if mid is None or pid is None:
            return
        db.unlink_media_person(mid, pid)
        self._sync_people_to_nfo()
        # 与 replace 同理：本函数由头像上那枚按钮的 clicked 触发，此刻同步销毁含它的旧块
        # 等于「在自身事件里删除自身」→ 延后一拍，等事件回到主循环再重建。
        QTimer.singleShot(0, self._refresh_cast)
        if self.on_changed:
            try:
                self.on_changed()
            except Exception:
                pass

    def _sync_people_to_nfo(self):
        """把当前演职人员**写回 nfo**（`<actor>` / `<director>`）。

        不做这一步的后果很具体：`scanner._link_actors()` 每次扫都先清空 `media_people`
        再按 nfo 重建 → 手工增删在下次扫描（甚至只是点一下「刷新」）后全部消失。
        写失败不弹框：库里已生效、界面照常刷新（与 `_apply_tags` 同一口径）。
        """
        mid = (self.media or {}).get("id")
        if mid is None:
            return
        actors, directors = [], []
        try:
            cast = db.get_cast(mid) or []
        except Exception:
            return
        for p in cast:
            name = (p.get("name") or "").strip()
            if not name:
                continue
            if is_director_role(p.get("char_role") or p.get("role_type")):
                directors.append(name)
            else:
                actors.append({"name": name,
                               "role": p.get("char_role") or "",
                               "thumb": p.get("thumb") or "",
                               "type": "Actor"})
        try:
            nfo_mod.write_people(self.media.get("nfo_path"), actors, directors)
        except Exception:
            pass

    def _apply_person_replace(self, old_person, new_person):
        """右键搜索框点选某人 → 把**本片**该位演员/导演替换为该人（v1.40.14）。

        只改这一部作品的关联（media_people），不动 people 表、也不动该人的其它作品；
        改完整块「演职人员信息」就地重建，随后通知主窗（状态栏提示 + 刷统计）。
        """
        mid = (self.media or {}).get("id")
        old_id = (old_person or {}).get("id")
        new_id = (new_person or {}).get("id")
        if not mid or old_id is None or new_id is None or old_id == new_id:
            return
        res = db.replace_media_person(mid, old_id, new_id)
        if not res.get("ok"):
            return
        # 延迟一拍再重建 UI：本函数由右键搜索框（嵌套事件循环）内的点选触发，此刻若同步销毁
        # 含该头像的旧块，会在「控件自身的事件处理尚未返回」时析构它 → 用 singleShot(0) 等
        # 对话框 exec 返回、控制权回到主事件循环后再刷新，避免在自身事件里删除自身。
        QTimer.singleShot(0, self._refresh_cast)
        if self.on_person_replaced:
            try:
                self.on_person_replaced(old_person, new_person)
            except Exception:
                pass
        if self.on_changed:
            try:
                self.on_changed()          # 刷统计/侧栏计数（与收藏/评分同一口径）
            except Exception:
                pass

    def _refresh_cast(self):
        """就地重建「演职人员信息」区（右键替换后即时刷新，不整页重建）。

        v1.46.10：这一块从「主体竖向布局里的独立一行」挪进了 `_intro_section` 的横向布局，
        所以优先用 `_cast_layout`，取不到再退回 `_body_layout`（防止旧引用/异常路径）。
        """
        try:
            lay = self._cast_layout or self._body_layout
            old = self._cast_box
            if lay is None or old is None:
                return
            idx = lay.indexOf(old)
            new_box = self._cast_section(self.media)
            if idx < 0:
                lay.addWidget(new_box)
            else:
                lay.insertWidget(idx, new_box)
            lay.removeWidget(old)
            old.setParent(None)
            old.deleteLater()
            self._cast_box = new_box
        except RuntimeError:
            # 页面已被切走/销毁（延迟刷新时 C++ 侧可能已析构）——忽略即可
            pass

    def _file_section(self, m):
        box = QWidget()
        v = QVBoxLayout(box)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(6)
        v.addWidget(_label("文件信息", 15, True))
        fp = m.get("file_path") or "—"
        v.addWidget(self._kv("文件路径", fp, copyable=True))
        v.addWidget(self._kv("文件大小", mm.human_size(m.get("file_size"))))
        v.addWidget(self._kv("添加日期", m.get("added_date") or "—"))
        if m.get("studio"):
            v.addWidget(self._kv("制片公司", m["studio"]))
        return box

    def _kv(self, k, val, copyable=False):
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(8)
        kl = _label(k, 12, False, "#a1a1aa")
        kl.setFixedWidth(72)
        h.addWidget(kl)
        vl = _label(str(val), 12, False, "#d4d4d8", wrap=True)
        # v1.19.1 反馈 1：值可能是不含空格的长串（文件路径 / 长片商名），wordWrap 无法折行，
        # 会把自身最小宽度撑得很大、逼出横向滚动条。允许被压缩（配合 wrap 对含空格文本换行），
        # 超长路径由右侧「复制」按钮完整取用。
        vl.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        vl.setMinimumWidth(0)
        h.addWidget(vl, 1)
        if copyable:
            cp = compact_button("复制", 52, 24, "复制该字段到剪贴板")
            cp.clicked.connect(lambda: QApplication.clipboard().setText(str(val)))
            h.addWidget(cp)
        return w

    def _links_section(self, m):
        box = QWidget()
        v = QVBoxLayout(box)
        v.setContentsMargins(0, 0, 0, 0)
        if not m.get("tmdb_id"):
            return box
        v.addWidget(_label("相关链接", 15, True))
        link = QLabel(f'<a style="color:#66a9ff;" href="https://www.themoviedb.org/movie/{m["tmdb_id"]}">TMDB</a>')
        link.setOpenExternalLinks(True)
        v.addWidget(link)
        return box

    def _parts_section(self, m):
        """选集（CD 连续序号归组后的分片）：可点击播放其中任意一片。

        顶层影片（parent_id 为空）的选集 = 自己 + 其分片；从分片点进来的
        （parent_id 非空）也能看到同属一个选集的全部片源，并可单独播放。
        """
        mid = m.get("id")
        if mid is None:
            return None
        parent_id = m.get("parent_id")
        if parent_id is not None:
            rep = db.get_media(parent_id)
            children = db.children_of(parent_id)
            parts = ([rep] if rep else []) + children
        else:
            children = db.children_of(mid)
            parts = [m] + children
        if len(parts) < 2:
            return None
        parts.sort(key=lambda x: (x.get("episode") or 0, x.get("id") or 0))
        box = QWidget()
        v = QVBoxLayout(box)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(8)
        v.addWidget(_label("选集", 15, True))
        # v1.19.1 反馈 1：改用流式布局，缩略卡随面板宽度自动换行（原先固定 4 列会撑出横向滚动条）
        grid_host = QWidget()
        grid = FlowLayout(grid_host, spacing=10)
        for i, p in enumerate(parts):
            grid.addWidget(self._part_cell(p, i + 1))
        v.addWidget(grid_host)
        return box

    def _part_cell(self, p, idx):
        """选集里的一个片源缩略卡（点击播放该文件）。"""
        w = QFrame()
        w.setCursor(Qt.PointingHandCursor)
        w.setFixedSize(140, 178)
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(4)
        img = QLabel()
        img.setAlignment(Qt.AlignCenter)
        thumb = _part_thumb_path(p)          # v1.18.0 反馈 95：同目录 <番号>-thumb.jpg 横版缩略图
        if thumb:
            pm = QPixmap(thumb)
            if not pm.isNull():
                pm = pm.scaled(140, 140, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        else:
            pm = cover_pixmap(p.get("poster") or p.get("fanart"), 140, 140)
        if pm.isNull():
            pm = placeholder_pixmap(140, 140, text="CD")
        img.setPixmap(pm)
        img.setFixedSize(140, 140)
        img.setStyleSheet("border-radius:4px;background:#18181b;")
        v.addWidget(img)
        cd = p.get("episode") or idx
        lab = _label(f"CD{cd}", 12, True, "#ecedee")
        lab.setAlignment(Qt.AlignCenter)
        v.addWidget(lab)
        w.mousePressEvent = lambda e, pp=p: self._play_part(pp)
        return w

    def _play_part(self, p):
        """播放选集里的某一片（按文件定位，不依赖详情页主文件）。"""
        res = player_mod.launch(p.get("file_path", ""))
        if res["ok"] and p.get("id") is not None:
            db.mark_played(p["id"])
            cur = db.get_media(self.media.get("id") or -1)
            if cur:
                self.media = cur
        elif not res["ok"]:
            QMessageBox.warning(self, "播放失败", res["msg"])


# ---------- 打分对话框（保留 1 位小数） ----------
class RateDialog(QDialog):
    """给当前影片打分（0–10，1 位小数）。

    v1.46.14（用户截图反馈两条）：
      ① 「窗口有点错位」—— 数值框右侧那块**上下微调按钮**在暗色主题下只有一条竖分隔线、
         **一个箭头都画不出来**（QSS 里 `::up-arrow/::down-arrow` 的着色彩根本没生效），
         看着就像一块贴歪了的深色面板把圆角盖住了。当时只能 `NoButtons` 把整块去掉。
      ② 「左右都留空，压缩窗口宽度」—— 原来数值框 `setFixedWidth(140)`、按钮行前面
         又塞了 `addStretch(1)`，而窗口宽度是被那行最长提示文字撑开的（实测 302px），
         于是数值框右边空 130px、按钮左边空 82px。现在：数值框**撑满整行**、
         「清除」贴左（它是次要/破坏性动作，与「取消/确定」分开更安全），
         提示文字去掉「「清除」可去掉已有评分」这半句（挪进按钮 tooltip），
         宽度由内容收紧到 ~216px。

    v2.0.2（反馈 3）：箭头**回来了**。v2.0.1 用 `glyphs.py` 把 chevron 画成 PNG、QSS 走
    `image:` 之后，`::up-arrow/::down-arrow` 在真机上已经能正常显示（其它数值框实测可见），
    所以这里恢复 `UpDownArrows` —— 用户要求「上下按钮改为和请求间隔那个数值框一样的样式」，
    那个就是同一套 QSS，恢复默认即可对上。顺带把 `valueChanged` 到 `_ok` 的路径也保持
    原样（键盘 ↑↓ / 滚轮 / 点按钮三者等价，都只改 0.1）。
    """

    def __init__(self, parent, current):
        super().__init__(parent)
        self.setWindowTitle("我的评分")
        self.value = current
        v = QVBoxLayout(self)
        v.setContentsMargins(16, 14, 16, 12)
        v.setSpacing(10)

        self.spin = QDoubleSpinBox()
        self.spin.setRange(0.0, 10.0)
        self.spin.setSingleStep(0.1)
        self.spin.setDecimals(1)
        self.spin.setValue(float(current) if isinstance(current, (int, float)) else 0.0)
        self.spin.setSuffix(" 分")
        # v2.0.2（反馈 3）：恢复上下微调按钮（v2.0.1 起箭头走 PNG `image:`，真机可见）。
        # ⚠ 这里**必须**显式写成 UpDownArrows：老代码留的是 NoButtons，改 QSS 也救不回来。
        self.spin.setButtonSymbols(QAbstractSpinBox.UpDownArrows)
        # v2.0.2：按钮区宽 18px + 输入框 padding 11px，默认 minimumSizeHint 会把
        # 「10.0 分」压成「10.0 …」→ 给足最小宽度（其它数值框走 cfg.SPIN_MIN_W 同一口径）。
        self.spin.setMinimumWidth(cfg.SPIN_MIN_W)
        self.spin.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.spin.setFocus()                 # 打开即聚焦，直接键入分数
        self.spin.selectAll()
        v.addWidget(self.spin)
        hint = QLabel("范围 0–10，保留 1 位小数。")
        hint.setStyleSheet("color:#a1a1aa;font-size:11px;")
        v.addWidget(hint)

        btns = QHBoxLayout()
        btns.setSpacing(8)
        clear = QPushButton("清除")
        clear.setObjectName("Ghost")
        clear.setToolTip("清除已有评分（等于不给分）")
        clear.clicked.connect(self._clear)
        ok = QPushButton("确定")
        ok.setObjectName("Primary")
        ok.clicked.connect(self._ok)          # v1.19.0 反馈 100：回写当前分值再 accept
        cancel = QPushButton("取消")
        cancel.setObjectName("Ghost")
        cancel.clicked.connect(self.reject)
        btns.addWidget(clear)
        btns.addSpacing(24)                  # 「清除」与「取消/确定」之间留一段，避免误点
        btns.addStretch(1)                   # 空白只留在这两段按钮之间（左右都不留空）
        btns.addWidget(cancel)
        btns.addWidget(ok)
        v.addLayout(btns)
        self.adjustSize()

    def _ok(self):
        """v1.19.0 反馈 100：点「确定」必须把 spinbox 当前值回写 self.value，
        否则 HeroView._rate 取到的还是原值（原空时写成 None 即清除），评分永远不显示。"""
        self.value = self.spin.value()
        self.accept()

    def _clear(self):
        self.value = None
        self.accept()
