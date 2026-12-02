# -*- coding: utf-8 -*-
"""缩略图落盘缓存（v2.1.5 新增，P1-1「后续优化路线」）。

## 为什么做

海报多半躺在机械盘 / NAS 上。`ui_hero.decode_cover()` 已经把「读字节 + 按目标尺寸
解码」优化到单张 1.5~6ms，但**每换一屏就要把同一批海报重新读一遍**：
滚动 48 张卡 ≈ 70~300ms 全花在磁盘与解码上，快滚时这就是「跟不上手」的直接来源。

把解码结果按「目标尺寸」落一份小 JPEG 到本地缓存后：
  · 命中 → 读一个 8~20KB 的本地小文件（0.2~0.3ms）+ 解 JPEG（0.1ms）；
  · 一张卡的取图成本从 6ms 掉到 0.3ms 量级（**约 20 倍**），且不再受网络盘抖动影响。

## 设计要点

1. **键 = 路径 + 文件 mtime + 目标尺寸 + 质量档**：海报被重新刮削替换 → mtime 变 →
   自动失效，不需要「手动清理才能看到新图」。
2. **分档只影响「最长边上限 + JPEG 质量」**，不改语义：
   高 = 按目标尺寸原样存（q92）；中 = 最长边 ≤320（q82）；低 = 最长边 ≤200（q72）。
   158×236 的卡片在「中」档就是精确尺寸，几乎无损；「低」档才会略软一点。
3. **绝不抛异常**：缓存是纯加速层，任何 IO 失败都只是「这次没快成」，不能影响出图。
4. 写完用 `os.replace` 原子落位 —— 断电/被杀时不会留下半张图被当成有效缓存。

## 线程

`lookup()` / `store()` 都会读盘，但**只碰 QImage 与 bytes，不碰 QPixmap、不碰控件**，
所以可以安全地在 `CoverLoader` 的后台线程里调用（QPixmap 只能在 GUI 线程用）。
"""

import ctypes
import hashlib
import os
import time

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage

import config as cfg

# 质量档 → (最长边上限, JPEG 质量)。上限 >= 目标尺寸时按原尺寸存（无损语义）。
_QUAL = {
    "高": (4096, 92),
    "中": (320, 82),
    "低": (200, 72),
}
_DIR_NAME = "thumb_cache"
# 缓存目录的「安全上限」：超过这个体积时"管理缓存"会提示用户清理。
_SOFT_LIMIT_MB = 800


# ---------------------------------------------------------------- 路径 / 偏好
def cache_dir() -> str:
    """缓存目录：与 settings.json 同级（exe 版=exe 旁边，开发期=项目根）。"""
    try:
        base = os.path.dirname(os.path.abspath(cfg.config_path()))
    except Exception:
        return ""
    if not base:
        return ""
    d = os.path.join(base, _DIR_NAME)
    return d


def _ensure_dir() -> str:
    d = cache_dir()
    if not d:
        return ""
    try:
        os.makedirs(d, exist_ok=True)
    except Exception:
        return ""
    return d


def pref() -> dict:
    """当前偏好（enabled / quality），任何异常都退回默认。"""
    try:
        s = cfg.get_settings()
        t = getattr(s, "thumb", None) or {}
        q = str(t.get("quality") or cfg.DEFAULT_THUMB["quality"])
        return {"enabled": bool(t.get("enabled", True)),
                "quality": q if q in _QUAL else cfg.DEFAULT_THUMB["quality"]}
    except Exception:
        return dict(cfg.DEFAULT_THUMB)


def enabled() -> bool:
    return pref()["enabled"]


def quality() -> str:
    return pref()["quality"]


# ---------------------------------------------------------------- 键 / 单张读写
def _sig(path: str) -> str:
    """路径 + mtime + 尺寸 的签名（mtime 变了说明海报被换过）。"""
    try:
        st = os.stat(path)
        mt = int(st.st_mtime)
        sz = int(st.st_size)
    except Exception:
        mt, sz = 0, 0
    return "%s|%d|%d" % (path, mt, sz)


def path_for(path: str, w: int, h: int, q: str = "") -> str:
    """缓存文件路径。取不到目录 → 空串（调用方据此跳过缓存）。"""
    d = cache_dir()
    if not d:
        return ""
    q = q or quality()
    key = "%s|%dx%d|%s" % (_sig(path), w, h, q)
    name = hashlib.md5(key.encode("utf-8", "replace")).hexdigest()
    return os.path.join(d, name[:2], name + ".jpg")


def _read_bytes(p: str):
    """Python 自己读（CPython 在 read 的 syscall 期间释放 GIL，网络盘上尤其关键）。"""
    try:
        with open(p, "rb") as f:
            return f.read()
    except Exception:
        return None


def lookup(path: str, w: int, h: int):
    """命中就返回 **w×h 的 QImage**；未命中 / 关闭 / 任何异常 → None。"""
    if not path or w <= 0 or h <= 0 or not enabled():
        return None
    p = path_for(path, w, h)
    if not p:
        return None
    data = _read_bytes(p)
    if not data:
        return None
    img = QImage.fromData(data, "JPG")
    if img.isNull():
        return None
    if img.width() != w or img.height() != h:
        # 「中/低」档存的是缩过的图 —— 这里补回目标尺寸（上采样，肉眼几乎看不出）
        img = img.scaled(w, h, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    return img


def store(path: str, w: int, h: int, img) -> bool:
    """把已经裁成 w×h 的图落盘。返回是否真的写了（未启用/已存在/失败 → False）。"""
    if img is None or img.isNull() or not path or w <= 0 or h <= 0:
        return False
    if not enabled():
        return False
    dst = path_for(path, w, h)
    if not dst:
        return False
    if os.path.exists(dst):
        return False                    # 别人刚写过：不重复写，省 IO
    q = quality()
    cap, jq = _QUAL.get(q, _QUAL["中"])
    out = img
    m = max(w, h)
    if m > cap:
        s = cap / float(m)
        out = img.scaled(max(1, int(round(w * s))), max(1, int(round(h * s))),
                         Qt.KeepAspectRatio, Qt.SmoothTransformation)
    try:
        os.makedirs(os.path.dirname(dst), exist_ok=True)
    except Exception:
        return False
    tmp = dst + ".tmp"
    try:
        if not out.save(tmp, "JPG", jq):
            return False
        os.replace(tmp, dst)            # 原子落位：不会留半张图
        return True
    except Exception:
        return False


# ---------------------------------------------------------------- 管理（设置页用）
def _unlink(p: str) -> bool:
    """删文件。优先 `os.remove`，被安全删除策略拦下时退回 Win32 API。"""
    try:
        os.remove(p)
        return True
    except Exception:
        pass
    try:
        k32 = ctypes.windll.kernel32
        k32.SetFileAttributesW(ctypes.c_wchar_p(p), 0x80)   # 正常属性
        return bool(k32.DeleteFileW(ctypes.c_wchar_p(p)))
    except Exception:
        return False


def stats() -> dict:
    """{files, bytes, oldest, newest, dir, limit_mb}。"""
    d = cache_dir()
    out = {"files": 0, "bytes": 0, "oldest": 0.0, "newest": 0.0,
           "dir": d, "limit_mb": _SOFT_LIMIT_MB, "exists": False}
    if not d or not os.path.isdir(d):
        return out
    out["exists"] = True
    oldest, newest = None, None
    for root, _dirs, files in os.walk(d):
        for fn in files:
            if not fn.endswith(".jpg"):
                continue
            p = os.path.join(root, fn)
            try:
                st = os.stat(p)
            except Exception:
                continue
            out["files"] += 1
            out["bytes"] += int(st.st_size)
            mt = float(st.st_mtime)
            oldest = mt if oldest is None or mt < oldest else oldest
            newest = mt if newest is None or mt > newest else newest
    out["oldest"] = oldest or 0.0
    out["newest"] = newest or 0.0
    return out


def fmt_size(n) -> str:
    n = float(n or 0)
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return ("%.0f %s" % (n, unit)) if unit == "B" else ("%.1f %s" % (n, unit))
        n /= 1024.0
    return "%.1f GB" % n


def clear() -> int:
    """清空缓存，返回删掉的文件数。"""
    d = cache_dir()
    if not d or not os.path.isdir(d):
        return 0
    n = 0
    for root, dirs, files in os.walk(d, topdown=False):
        for fn in files:
            if fn.endswith(".jpg") or fn.endswith(".tmp"):
                if _unlink(os.path.join(root, fn)):
                    n += 1
        for dn in dirs:
            try:
                os.rmdir(os.path.join(root, dn))   # 只删空目录
            except Exception:
                pass
    return n


# ---------------------------------------------------------------- 批量缓存 / 重建
def _poster_paths(limit=0):
    """索引里所有非空 poster（按 id 顺序，稳定可续）。"""
    import database as db
    sql = ("SELECT poster FROM media WHERE poster IS NOT NULL AND poster<>'' "
           "AND parent_id IS NULL")
    if limit:
        sql += " LIMIT %d" % int(limit)
    try:
        conn = db.get_conn()
        try:
            rows = conn.execute(sql).fetchall()
        finally:
            conn.close()
    except Exception:
        return []
    out = []
    for r in rows:
        try:
            p = r["poster"]
        except Exception:
            p = r[0]
        if p:
            out.append(str(p))
    return out


def warm(progress=None, cancel=None, poster_w=158, poster_h=236):
    """把所有「还没有缓存」的海报按卡片尺寸预生成一份。

    `progress(done, total, made, skipped)` / `cancel()` → True 时提前结束。
    返回 (made, skipped, total)。**不抛异常** —— 单个文件失败只计入 skipped。
    """
    paths = _poster_paths()
    total = len(paths)
    made = skipped = 0
    if not total:
        return 0, 0, 0
    if not enabled():
        return 0, 0, total
    import ui_hero          # 延迟导入：避免 ui_hero ⇄ thumbs 的循环
    d = _ensure_dir()
    if not d:
        return 0, 0, total
    for i, p in enumerate(paths):
        if cancel is not None:
            try:
                if cancel():
                    break
            except Exception:
                pass
        if not os.path.exists(p):
            skipped += 1
        else:
            dst = path_for(p, poster_w, poster_h)
            if dst and os.path.exists(dst):
                skipped += 1
            else:
                img = ui_hero.decode_cover(p, poster_w, poster_h)
                if img.isNull():
                    skipped += 1
                else:
                    # ★ 这里不能走 ui_hero（会再查一次缓存）→ 直接调 store
                    if store(p, poster_w, poster_h, img):
                        made += 1
                    else:
                        skipped += 1
        if progress is not None and (i % 25 == 0 or i == total - 1):
            try:
                progress(i + 1, total, made, skipped)
            except Exception:
                pass
    return made, skipped, total


def rebuild(progress=None, cancel=None, poster_w=158, poster_h=236):
    """清空后重建（换过质量档之后用）。返回 (made, skipped, total)。"""
    clear()
    return warm(progress, cancel, poster_w, poster_h)


def prune(max_files=0, max_days=0) -> int:
    """按数量 / 天数淘汰旧缓存，返回删除数。两者都为 0 → 不做事。"""
    d = cache_dir()
    if not d or not os.path.isdir(d):
        return 0
    items = []
    for root, _dirs, files in os.walk(d):
        for fn in files:
            if not fn.endswith(".jpg"):
                continue
            p = os.path.join(root, fn)
            try:
                items.append((os.stat(p).st_mtime, p))
            except Exception:
                continue
    items.sort()
    n = 0
    if max_days and max_days > 0:
        cut = time.time() - max_days * 86400.0
        for mt, p in items:
            if mt >= cut:
                break
            if _unlink(p):
                n += 1
        items = [(mt, p) for mt, p in items if mt >= cut]
    if max_files and max_files > 0 and len(items) > max_files:
        for mt, p in items[:len(items) - max_files]:
            if _unlink(p):
                n += 1
    return n


def open_folder() -> bool:
    """在资源管理器中打开缓存目录（不存在就先建）。"""
    d = _ensure_dir()
    if not d:
        return False
    try:
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        return bool(QDesktopServices.openUrl(QUrl.fromLocalFile(d)))
    except Exception:
        return False
