# -*- coding: utf-8 -*-
"""版本更新检测：对比 GitHub 发行版 tag 与本机版本。

参考实现：同作者的「微博bot小助手」`_src_v151k/update_check.py`（v1.7.4 定稿）。
本项目按 Qt 桌面端适配：**结论用 Qt 信号推给界面**，界面不轮询、不联网。

三条铁律（都是从那个项目踩出来的，别改）
--------------------------------------
1. **绝不阻塞界面**：联网只发生在后台 `threading.Thread`，`latest_result()` 永远瞬时返回。
   启动时同步请求的话，连不上 GitHub 就是几秒白屏。
2. **失败必须静默**：自动检查拿不到就当作「没有更新」，不弹框、不重试刷屏 ——
   连不上（离线 / 代理 / 限流）是常态，不是故障。
   **唯一例外是用户手动点了「检测更新」**：那时必须如实说「连接失败」，否则等于按钮坏了。
3. **必须带缓存**：成功结果落盘 1 小时、失败记一笔 30 分钟内不再试，
   否则每小时一轮也会把匿名 API 的 60 次/小时额度打完。

版本比较：tag 可能是 `v2.2.1`，也可能是 `流明盒-v2.2.1-2612020162`
（本项目 exe 名就是这样），所以不能按字符串比，必须把 `数字.数字[.数字]` 抠出来。
"""
import json
import os
import re
import threading
import time
import urllib.request

REPO = "zouzuo1994321/LumaCrate"
API = "https://api.github.com/repos/%s/releases/latest" % REPO
RELEASES_PAGE = "https://github.com/%s/releases" % REPO

OK_TTL = 3600.0              # 成功结果缓存 1 小时
FAIL_TTL = 1800.0            # 失败后 30 分钟再试（比 1 小时短，避免一次瞬断锁死整个整点）
DEFAULT_INTERVAL = 3600.0    # 自动检查间隔 —— 用户口径「每小时检测一次」，唯一出处
TIMEOUT = 4.0                # 单次请求上限

_VER_RE = re.compile(r"(\d+)\.(\d+)(?:\.(\d+))?")

_RESULT = {"has_update": False, "latest": "", "local": "", "url": RELEASES_PAGE,
           "checked_at": "", "error": "", "stale": False}
_lock = threading.Lock()
_primed = False
_prime_lock = threading.Lock()
_running = False

# 手动「检测更新」的进度（关于页按钮）
_MANUAL = {"state": "idle", "started_at": 0.0, "finished_at": 0.0}
_manual_lock = threading.Lock()

_CACHE_FILE = None


# ---------------------------------------------------------------- Qt 通知
# 结论用信号推给界面：后台线程 emit，Qt 自动排队到接收者所在线程。
# `bus` 是模块级常驻对象（无 parent → 不会被任何界面重建带走）。
try:
    from PySide6.QtCore import QObject, Signal

    class _Bus(QObject):
        #: 每次 `check()` 出结论（自动 / 手动都发）
        result = Signal(dict)

    bus = _Bus()
except Exception:            # 无 Qt 环境（纯脚本冒烟）→ 降级为无通知
    bus = None


def _emit(d):
    if bus is None:
        return
    try:
        bus.result.emit(dict(d))
    except Exception:
        pass


# ---------------------------------------------------------------- 版本解析
def parse_version(text):
    """从任意 tag / 文件名里抠出版本元组。

    `v2.2.1` → (2,2,1)；`流明盒-v2.2.1-2612020162` → (2,2,1)；`v2.2` → (2,2,0)；
    抠不出 → ()。
    """
    if not text:
        return ()
    m = _VER_RE.search(str(text))
    if not m:
        return ()
    return (int(m.group(1)), int(m.group(2)), int(m.group(3) or 0))


def is_newer(remote, local):
    """远端是否比本机新。**相同或本机更新都返回 False**。"""
    r, l = parse_version(remote), parse_version(local)
    if not r or not l:
        return False
    return r > l


def _fmt(v):
    t = parse_version(v)
    return ("v" + ".".join(str(x) for x in t)) if t else ""


# ---------------------------------------------------------------- 缓存
def cache_path():
    global _CACHE_FILE
    if _CACHE_FILE:
        return _CACHE_FILE
    try:
        import applog
        d = os.path.join(applog.base_dir(), "index_data")
        os.makedirs(d, exist_ok=True)
        _CACHE_FILE = os.path.join(d, "update_cache.json")
    except Exception:
        _CACHE_FILE = ""
    return _CACHE_FILE


def _read_cache():
    p = cache_path()
    if not p or not os.path.isfile(p):
        return None
    try:
        with open(p, "r", encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else None
    except Exception:
        return None


def _write_cache(d):
    p = cache_path()
    if not p:
        return
    try:
        d = dict(d)
        d["ts"] = time.time()
        tmp = p + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False)
        os.replace(tmp, p)
    except Exception:
        pass


# ---------------------------------------------------------------- 联网
def fetch_latest(timeout=TIMEOUT):
    """问一次 GitHub。返回 (tag, html_url, error)。任何异常都不抛。"""
    req = urllib.request.Request(API, headers={
        "User-Agent": "lumacrate-update-check",
        "Accept": "application/vnd.github+json",
    })
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read(200000)
        d = json.loads(raw.decode("utf-8", "replace"))
        tag = d.get("tag_name") or d.get("name") or ""
        url = d.get("html_url") or RELEASES_PAGE
        if not parse_version(tag):
            return "", url, "tag_unparsable"
        return tag, url, ""
    except Exception as e:
        # 404 = 仓库还没发过 release；其余多为离线 / 代理 / 限流 → 都归成「拿不到」。
        code = getattr(e, "code", "")
        return "", RELEASES_PAGE, ("http_%s" % code) if code else e.__class__.__name__


def _compose(local, tag, url, err, stale=False, ts=None):
    out = {
        "has_update": is_newer(tag, local),
        "latest": _fmt(tag),
        "local": _fmt(local) or str(local or ""),
        "url": url or RELEASES_PAGE,
        "checked_at": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ts or time.time())),
        "error": err or "",
        "stale": bool(stale),
    }
    with _lock:
        _RESULT.update(out)
    _emit(out)
    return out


def check(local, force=False, fetcher=None):
    """对比版本。优先用缓存，缓存过期才联网。**永不抛异常**。"""
    now = time.time()
    cache = None if force else _read_cache()
    if cache:
        age = now - float(cache.get("ts") or 0)
        ttl = OK_TTL if cache.get("tag") else FAIL_TTL
        if 0 <= age < ttl:
            return _compose(local, cache.get("tag") or "", cache.get("url") or "",
                            cache.get("error") or "", stale=True,
                            ts=cache.get("ts"))

    prev = latest_result()
    fn = fetcher or fetch_latest
    tag, url, err = fn()
    if err and prev.get("latest") and not prev.get("error"):
        # 这次没连上、但上次成功过：**保留上次的结论**，别让一次瞬断把
        # 「有新版本」的徽标抹掉（每小时查一次，撞上抖动的机会更多）。
        _write_cache({"tag": "", "url": url, "error": err})
        return _compose(local, prev["latest"], prev.get("url") or url, err,
                        stale=True, ts=now)
    _write_cache({"tag": tag, "url": url, "error": err})
    return _compose(local, tag, url, err, stale=False, ts=now)


def latest_result():
    """**瞬时返回**上一次的结论（还没查过 → 一律「没有更新」）。"""
    with _lock:
        return dict(_RESULT)


def prime_from_cache(local):
    """把**上一条落盘的结论**读进内存（瞬时、不联网）。

    为什么需要：`_RESULT` 是进程内的，软件重启后第一次打开「关于」时它是空的，
    明明磁盘有上次的结论（`update_cache.json`），界面却显示「尚未检测」。
    启动时 / 打开关于页时先调它一次，状态与「上次检测 16:52」立刻就有。
    """
    cache = _read_cache()
    if not cache:
        with _lock:
            return dict(_RESULT)
    return _compose(local, cache.get("tag") or "", cache.get("url") or "",
                    cache.get("error") or "", stale=True, ts=cache.get("ts"))


# ---------------------------------------------------------------- 自动检查
def prime_async(local):
    """启动时在后台查一次（重复调用只生效一次）。"""
    global _primed
    with _prime_lock:
        if _primed:
            return False
        _primed = True

    def _work():
        try:
            # 先亮灯：把上次落盘的结论读进内存（不联网），再决定要不要真的查。
            prime_from_cache(local)
            check(local)
        except Exception:
            pass

    try:
        threading.Thread(target=_work, name="lmc-update-prime", daemon=True).start()
        return True
    except Exception:
        return False


def refresh_async(local, min_interval=DEFAULT_INTERVAL):
    """定时器调用：距上次检查满 `min_interval` 才真的再问一次。

    间隔只由「缓存时间戳到现在的挂钟差」决定 —— 别改成「与 TTL 取交集」，
    那会退化成每次定时器都联网（微博 bot v1.7.4 的前车之鉴）。
    """
    global _running
    with _prime_lock:
        if _running:
            return False
        cache = _read_cache()
        if cache:
            age = time.time() - float(cache.get("ts") or 0)
            gap = min_interval if cache.get("tag") else min(FAIL_TTL, min_interval)
            if 0 <= age < gap:
                return False
        _running = True

    def _work():
        global _running
        try:
            check(local, force=True)
        except Exception:
            pass
        finally:
            with _prime_lock:
                _running = False

    try:
        threading.Thread(target=_work, name="lmc-update-refresh", daemon=True).start()
        return True
    except Exception:
        with _prime_lock:
            _running = False
        return False


# ---------------------------------------------------------------- 手动检查
def manual_async(local):
    """强制联网查一次，**立即返回**，结论靠 `bus.result` 信号 / `manual_state()`。

    这是唯一允许「在界面上说失败」的路径 —— 用户主动点了按钮，什么都不说等于按钮坏了。
    """
    with _manual_lock:
        if _MANUAL["state"] == "checking":
            return {"started": False, "state": "checking"}
        _MANUAL.update({"state": "checking", "started_at": time.time(),
                        "finished_at": 0.0})

    def _work():
        try:
            check(local, force=True)      # check() 自己吞异常，这里只是兜底
        except Exception:
            pass
        finally:
            with _manual_lock:
                _MANUAL.update({"state": "done", "finished_at": time.time()})

    try:
        threading.Thread(target=_work, name="lmc-update-manual", daemon=True).start()
    except Exception:
        with _manual_lock:
            _MANUAL.update({"state": "done", "finished_at": time.time()})
        return {"started": False, "state": "done"}
    return {"started": True, "state": "checking"}


def manual_state():
    """手动检查的进度 + 当前结论。纯内存，瞬时返回。"""
    with _manual_lock:
        st = dict(_MANUAL)
    st["result"] = latest_result()
    st["interval"] = DEFAULT_INTERVAL
    return st


if __name__ == "__main__":
    import sys
    v = sys.argv[1] if len(sys.argv) > 1 else "v0.0.0"
    print(json.dumps(check(v, force=True), ensure_ascii=False, indent=2))
