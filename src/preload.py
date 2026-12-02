# -*- coding: utf-8 -*-
"""首屏封面预载入（v2.2.2 / 0163 新增）

## 为什么单独一个模块

用户反馈（0163）：「拉长启动的动画，等页面预加载完毕后再进入主界面」。
要把「预载入」藏进启动动画，它就得在 **`MainWindow` 建出来之前** 就能开始跑 ——
`import main_window` 约 0.5 秒、建窗还要 1.5 秒，这两段正好让后台解码先干两秒活。
所以这段逻辑不能挂在窗口上，只能独立成一个**只依赖 db / cfg / ui_hero 的**模块
（图片缓存仍复用 `main_window._cover_cached / _cover_store`，用 `sys.modules` 懒取，
不在这里 `import main_window` —— 否则等于把窗口模块提前拉住，白等 0.5 秒）。

## 量出来的硬约束（别拍脑袋改大）

本机库在 `Y:\\`（SMB），实测：

| 场景 | 吞吐 |
| --- | --- |
| 冷读（源海报 350KB 左右） | **22~29 张/秒**；1 / 2 / 4 / 6 / 10 线程**一样快**（链路带宽封顶） |
| 命中 `thumb_cache` | **~380 张/秒**（2.6 ms/张） |

也就是说：**加线程没用，冷启动时一张图就是要 ~40ms**。360 张冷图 = 14 秒，
绝不能全塞进启动画面。所以分两档：

· **可见档（`VISIBLE_ROWS = 3` 行/页）** —— 一进页面就能看见的那一屏。
  6 个页面 × 3 行 × 8 列 ≈ **144 张**，冷启动约 5.5 秒（启动画面按真进度等它，
  上限由 `LMC_PRELOAD_WAIT` 控制），热启动（缩略图已缓存）**0.4 秒**。
· **深层档（`DEEP_ROWS = 8` 行/页）** —— 启动完成后在后台继续补：用户此时已能操作，
  补完的图进 `_COVER_CACHE`，往下滚不会再看到占位图，**下一次启动**直接全热。

顺序按「**行优先、页轮转**」：先给每页第 0 行，再每页第 1 行……
这样任何时刻停下来，所有页面都是「顶部几行先亮」，而不是「第一页整屏亮、其余全灰」。

## 接口

    preload.start()            # 尽早调（db 就绪即可），幂等
    preload.progress()         # {"total","done","vis_total","vis_done","pct",...}
    preload.visible_ready()    # 可见档解完没有（启动画面据此放行）
    preload.wait_visible()     # 主线程等待循环（兼事件泵），返回 (ok, 秒)
"""
import sys
import threading
import time

import config as cfg
import database as db
import applog
from ui_hero import cover_async

#: 与 `main_window.POSTER_W / POSTER_H` 必须一致（冒烟脚本会断言，改一处必改两处）。
POSTER_W, POSTER_H = 158, 236

VISIBLE_ROWS = 3        # 一屏（1920×1080 实测 3 行）
DEEP_ROWS = 8           # 后台补到第 8 行
COLS = 8                # 1920 宽 8 列；窗口更宽只是「多取了几张」，不影响正确性

_state = {
    "started": False,
    "t0": 0.0,
    "total": 0, "done": 0,
    "vis_total": 0, "vis_done": 0,
    "pages": 0,
    "finished_at": 0.0,
}
_lock = threading.Lock()


# ---------------------------------------------------------------- 图片缓存（懒取）
def _mw():
    """主窗模块（拿 `_cover_cached/_cover_store`）。没导入就返回 None。"""
    return sys.modules.get("main_window")


def _cached(p):
    mw = _mw()
    if mw is None:
        return False
    try:
        return mw._cover_cached(p, POSTER_W, POSTER_H) is not None
    except Exception:
        return False


def _store(pm, p):
    mw = _mw()
    if mw is None or pm is None or pm.isNull():
        return
    try:
        mw._cover_store(p, POSTER_W, POSTER_H, pm)
    except Exception:
        pass


# ---------------------------------------------------------------- 取数
def _wall_rows(per, base, sort, asc):
    """墙页口径（与 `MainWindow._wall_page` 的 fetch 同源，只是不带 `_crewed`）。"""
    filt = dict(cfg.get_settings().wall_prefs.get("filters") or {})
    filt.update(base or {})
    return db.search_media(limit=int(per), offset=0, sort=sort, asc=asc,
                           top_only=True, **filt)


def _targets(per):
    """要预载入的页面 + 取数函数（顺序 = 侧栏顺序）。"""
    s = cfg.get_settings()
    prefs = getattr(s, "wall_prefs", None) or {}
    sort = prefs.get("sort") or "sort_title"
    asc = bool(prefs.get("asc", True))
    out = [("全部", lambda: _wall_rows(per, None, sort, asc)),
           # ★「最近播放」不是墙页：`db.recent()` 固定 60 条、固定排序，不套墙页偏好。
           ("最近播放", lambda: db.recent(60)),
           ("我的收藏", lambda: _wall_rows(per, {"favorite": True}, sort, asc))]
    for lib in (getattr(s, "libraries", None) or []):
        nm = (lib or {}).get("name") or ""
        if not nm:
            continue
        base = {"library": nm}
        try:
            if db.count_media(library=nm) == 0 and lib.get("filter"):
                base = dict(lib["filter"])
        except Exception:
            pass
        out.append((nm, (lambda b=base: _wall_rows(per, b, sort, asc))))
    return out


def plan(cols=COLS, rows_visible=VISIBLE_ROWS, rows_deep=DEEP_ROWS):
    """返回 `([(poster, visible)], 页面数)` —— 顺序 = 行优先、页轮转。"""
    cols = max(1, int(cols))
    per = max(1, cols * int(rows_deep))
    pages = []
    for title, fn in _targets(per):
        try:
            rows = fn() or []
        except Exception as e:
            applog.log("[预载入] %s 取列表失败（忽略）：%s" % (title, e))
            continue
        posters = []
        for m in rows:
            # ⚠ 不能过 `_crewed()`：它返回三元组（页面建卡才需要），这里只要 poster。
            try:
                p = m.get("poster") or m.get("thumb")
            except AttributeError:
                p = None
            if p:
                posters.append(p)
        if posters:
            pages.append((title, posters))

    out = []
    for row in range(int(rows_deep)):
        lo, hi = row * cols, (row + 1) * cols
        for _title, posters in pages:
            for p in posters[lo:hi]:
                out.append((p, row < int(rows_visible)))
    # 同一张海报可能既在「全部」又在某个库里 —— 只解一次
    seen = set()
    uniq = []
    for p, vis in out:
        if p in seen:
            continue
        seen.add(p)
        uniq.append((p, vis))
    return uniq, len(pages)


# ---------------------------------------------------------------- 启动预载
def start(force=False, cols=COLS, rows_visible=VISIBLE_ROWS, rows_deep=DEEP_ROWS):
    """开始预载入（幂等）。返回是否真的排了队。"""
    with _lock:
        if _state["started"] and not force:
            return False
        _state["started"] = True
        _state["t0"] = time.monotonic()
        _state["done"] = 0
        _state["vis_done"] = 0
        _state["finished_at"] = 0.0

    t0 = time.monotonic()
    items, npages = plan(cols, rows_visible, rows_deep)
    total = vis_total = done0 = vis_done0 = 0
    pend = []
    for p, vis in items:
        total += 1
        if vis:
            vis_total += 1
        if _cached(p):
            done0 += 1
            if vis:
                vis_done0 += 1
        else:
            pend.append((p, vis))

    with _lock:
        _state.update(total=total, done=done0, vis_total=vis_total,
                      vis_done=vis_done0, pages=npages)

    if not pend:
        with _lock:
            _state["finished_at"] = time.monotonic()
        applog.log("[预载入] 全部命中缓存：%d 张 / %d 个页面" % (total, npages))
        return True

    def _one(pm, _p, _vis):
        _store(pm, _p)              # ★ 一定要入缓存：否则解完就丢，滚动时还要重读
        with _lock:
            _state["done"] += 1
            if _vis:
                _state["vis_done"] += 1
            if _state["done"] >= _state["total"]:
                _state["finished_at"] = time.monotonic()

    bad = 0
    for p, vis in pend:
        try:
            # `urgent=False` = 进后台那一级：用户一滚屏，卡片的请求立刻插到前面
            # （两行外的图早 200ms 晚 200ms 无所谓，视野里的必须有）。
            cover_async((p, POSTER_W, POSTER_H), p, POSTER_W, POSTER_H,
                        (lambda pm, _p=p, v=vis: _one(pm, _p, v)), urgent=False)
        except Exception:
            bad += 1
            with _lock:
                _state["done"] += 1
                if vis:
                    _state["vis_done"] += 1

    applog.log("[预载入] 计划 %d 张（可见 %d / 深 %d，%d 个页面，命中缓存 %d，失败 %d）"
               " %.0f ms"
               % (total, vis_total, total - vis_total, npages, done0, bad,
                  (time.monotonic() - t0) * 1000))
    return True


def progress():
    """瞬时快照（绝不阻塞）。`pct` = 可见档进度 —— 启动画面显示的就是它。"""
    with _lock:
        st = dict(_state)
    if st["vis_total"]:
        st["pct"] = int(100 * min(st["vis_done"], st["vis_total"]) / st["vis_total"])
    else:
        st["pct"] = 100
    st["elapsed"] = (time.monotonic() - st["t0"]) if st["t0"] else 0.0
    return st


def visible_ready():
    with _lock:
        return (not _state["started"]) or _state["vis_done"] >= _state["vis_total"]


def all_done():
    with _lock:
        return _state["started"] and _state["done"] >= _state["total"]


def wait_visible(timeout_ms=6500, pump=None, on_tick=None):
    """等「可见档」解完，最多 `timeout_ms` 毫秒。**必须在主线程调用**。

    后台线程的解码回调要靠事件循环才能回到主线程，所以这个循环同时兼作事件泵
    （`pump` 缺省就是 `QApplication.processEvents`，外加 6ms 小睡让 IO 线程跑）。

    返回 (是否完成, 耗时秒)。
    """
    t0 = time.monotonic()
    limit = max(0.1, float(timeout_ms) / 1000.0)
    if pump is None:
        from PySide6.QtWidgets import QApplication
        app = QApplication.instance()

        def pump():
            if app is not None:
                app.processEvents()

    while True:
        if visible_ready():
            return True, time.monotonic() - t0
        el = time.monotonic() - t0
        if el >= limit:
            return False, el
        try:
            pump()
        except Exception:
            pass
        if on_tick is not None:
            try:
                on_tick(progress())
            except Exception:
                pass
        time.sleep(0.006)
