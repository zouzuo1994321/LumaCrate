# -*- coding: utf-8 -*-
"""媒体库扫描器：递归扫描目录，读取已刮削的 nfo，并索引裸视频文件/子文件。

v1.5.0 增强：
- nfo 读取：除 movie.nfo / tvshow.nfo 外，识别与视频同名的 <名称>.nfo（tinyMediaManager 单项刮削），
  以及 <文件夹名>.nfo；解析 year / 评分(嵌套 ratings) / 用户评分 / 上映日期 / 时长 / 分级 / 类型 /
  制片 / 演员 / 流分辨率画质。
- 扫描模式：new(仅新增与修改) / fill(仅补充缺失) / overwrite(全量覆盖)。
- 标题读取：从文件名推断时清理【】/{}、年份、以及 DoVi/HDR/WEB-DL 等发行标签；剧集识别 SxxExx。
- 照片读取：为 nfo 缺失封面的条目、以及裸视频文件自动查找同目录/上层的
  poster.jpg / fanart.jpg / 同名图片，写入 poster / fanart。
- 子文件：季目录下的裸视频按「分集」入库(识别 SxxExx / 第N集)，不再被误当成顶层电影。
- 去重：按 file_path upsert；nfo 文件夹及其子树不再重复索引裸视频。
"""
import os
import re
import threading
from typing import Callable, Optional

import database as db
import nfo_parser as nfo
import media_meta as mm

VIDEO_EXTS = (".mkv", ".mp4", ".avi", ".ts", ".m2ts", ".mov", ".wmv",
              ".flv", ".iso", ".rmvb", ".m4v", ".webm", ".mpg", ".mpeg")

# 文件名中需要剔除的发行 / 编码 / 音轨标签（小写）
_TAG_WORDS = {
    "2160p", "1080p", "1080i", "720p", "576p", "480p", "4k", "8k", "uhd", "fhd", "hd", "sd",
    "hdr", "hdr10", "hdr10+", "hdr10plus", "dv", "dovi", "dolby", "vision", "sdr",
    "atmos", "truehd", "true-hd", "dts", "dtsx", "dts-hd", "dtshd", "dd", "ddp", "dd+",
    "eac3", "ac3", "aac", "flac", "mp3", "opus",
    "remux", "bluray", "blu-ray", "bd", "web", "web-dl", "webdl", "webrip", "web-rip",
    "bdrip", "brrip", "dvdrip", "hdtv", "pdtv", "hdrip", "hdvd", "dvd",
    "x264", "x265", "h264", "h265", "hevc", "avc", "av1", "10bit", "8bit", "hi10p",
    "60fps", "50fps", "24fps", "25fps", "30fps",
    "repack", "proper", "internal", "multi", "complete", "batch", "remastered",
    "extended", "unrated", "imax", "hq", "rarbg", "yts", "yify", "ntb", "cmct", "hdchina",
    "chs", "cht", "gb", "big5", "简繁", "简中", "繁中", "中字", "中文字幕", "内嵌", "内嵌字幕",
    "外挂", "外挂字幕", "国语", "粤语", "未知演员", "unknown", "无码", "有码", "hd",
    "mp4", "mkv", "avi", "m2ts", "mov", "wmv", "flv", "iso", "rmvb", "m4v", "webm",
}

_TAG_RE = re.compile(
    r"(?i)^(dd|ddp|aac|ac3|eac3|dts|truehd|atmos|flac|mp3|opus)\d?(\.\d)?$|^\d{3,4}p$"
)


def _find_video(folder: str, base_name: Optional[str] = None) -> Optional[str]:
    """在 folder 中找到视频文件；base_name 给定时优先同名文件。"""
    best = None
    best_size = -1
    try:
        entries = os.listdir(folder)
    except OSError:
        return None
    for f in entries:
        low = f.lower()
        if not low.endswith(VIDEO_EXTS):
            continue
        full = os.path.join(folder, f)
        if base_name:
            if os.path.splitext(f)[0].lower() == os.path.splitext(base_name)[0].lower():
                return full
        try:
            size = os.path.getsize(full)
        except OSError:
            continue
        if size > best_size:
            best_size = size
            best = full
    return best


def _lib_value(root: str, library_name: Optional[str]) -> str:
    return library_name or root


# ---------------------------------------------------------------------------
# v2.1.0（路线 A）：一次枚举吃干榨净
# ---------------------------------------------------------------------------
# 背景（真机实测，库在 SMB 网络盘上）：
#   · `os.scandir(目录)`            一次往返 ≈ 41 ms，**把目录里所有文件的 size+mtime 都带回来**
#   · `os.path.getsize/getmtime(单文件)` 每次都是一次新的往返 ≈ 3~26 ms（首次触达 150 ms+）
#   · 旧实现用 `os.walk` 只拿文件名，把 DirEntry 连同元数据一起丢掉；随后
#     `_find_video` / `_finalize_movie` / `file_added_date` 又对同一个文件 stat 了 **4 次**，
#     一条「没变」的片子因此白付 80~320 ms。
# 现在的做法：自己递归 scandir，**保留 DirEntry**，把 `(size, mtime)` 顺着调用链传下去。
# 结果：扫描过程中 `os.stat` / `getsize` / `getmtime` / `exists` 调用次数 **归零**。
class _Node:
    """一个目录的枚举结果。`files` 里存的是 `DirEntry`，元数据按需取且只取一次。"""

    __slots__ = ("path", "files", "dirs", "walkable", "by_lower", "_st")

    def __init__(self, path: str, entries: list):
        self.path = path
        self.files = {}          # 原文件名 -> DirEntry
        self.by_lower = {}       # 小写文件名 -> DirEntry（大小写不敏感查找用）
        self.dirs = []           # 子目录名（**可被消费方 clear() 剪枝**）
        self.walkable = []       # 真正要下钻的子目录名（不含联接点，与 os.walk 默认一致）
        self._st = {}
        for e in entries:
            try:
                is_dir = e.is_dir()          # 跟随联接点判类型，与 os.walk 一致
            except OSError:
                is_dir = False
            if is_dir:
                self.dirs.append(e.name)
                try:
                    link = e.is_symlink()
                except OSError:
                    link = False
                if not link:                 # os.walk 默认不跟联接点
                    self.walkable.append(e.name)
            else:
                self.files[e.name] = e
                self.by_lower[e.name.lower()] = e

    def stat_of(self, name):
        """返回 `(size, mtime)`；拿不到（权限/已删除）返回 None。结果按名字缓存。"""
        if name in self._st:
            return self._st[name]
        e = self.files.get(name)
        if e is None:
            self._st[name] = None
            return None
        try:
            st = e.stat()
        except OSError:
            self._st[name] = None
            return None
        val = (st.st_size, st.st_mtime)
        self._st[name] = val
        return val

    def lower_names(self):
        """给 `mm.pick_local_images()` 用的 `{小写名: 原名}` 映射。"""
        return self.by_lower

    def prune(self):
        """整棵子树不再下钻。

        ⚠ 必须清 `walkable` —— `_iter_nodes` 入栈的是它，不是 `dirs`。
        只清 `dirs` 会静默无效（子树照样被走一遍，只是没人消费）。
        """
        self.dirs.clear()
        self.walkable.clear()

    def prune_walk(self):
        """保留 `dirs`（`_do_tvshow` 还要靠它找季目录），但不让 `_iter_nodes` 继续下钻。"""
        self.walkable.clear()


def _make_node(path: str):
    """枚举单个目录成 `_Node`；打不开（权限/已删除）返回 None。"""
    try:
        with os.scandir(path) as it:
            return _Node(path, list(it))
    except OSError:
        return None


def _iter_nodes(root: str):
    """深度优先枚举目录，yield `(node, parent_lower_names)`。

    与 `os.walk(root)` 的差别只有两点，都是刻意的：
      ① 每个目录**只枚举一次**，`DirEntry` 留在 `node` 里给下游用；
      ② 剪枝由消费方做 —— 拿到 node 之后 `node.dirs.clear()` 即「整棵子树不再下钻」，
         正好对应旧实现里 `_under(dirpath, nfo_dirs)` 那句判断（但不用再走进去才发现）。

    `parent_lower_names` 是**父目录**的文件名映射，给裸视频找上层海报用
    （旧的 `find_local_images_near` 会向上找一层，那又是一次 `listdir`）。
    """
    stack = [(root, None)]
    while stack:
        d, pnames = stack.pop()
        node = _make_node(d)
        if node is None:
            continue                     # 权限不足 / 路径消失：跳过，不中断整库扫描
        yield node, pnames               # ← 消费方可以在这里 node.prune()
        for name in reversed(node.walkable):
            stack.append((os.path.join(d, name), node.by_lower))


def _pick_video(node, folder: str, base_name: Optional[str] = None):
    """从已枚举条目里挑视频，返回 `(路径, size, mtime)`；没有则 `(None, None, None)`。

    语义与 `_find_video()` 完全一致（给了 base_name 就优先同名，否则取体积最大的），
    区别只是**不再枚举目录、也不再单独 stat** —— 数据都在 `node` 里。
    `node is None` 时（单点刷新这类手上没有枚举结果的调用）退回 `_find_video()`。
    """
    if node is None:
        v = _find_video(folder, base_name)
        if not v:
            return None, None, None
        try:
            return v, os.path.getsize(v), os.path.getmtime(v)
        except OSError:
            return v, None, None
    want = None
    if base_name:
        want = os.path.splitext(os.path.basename(base_name))[0].lower()
    best = None
    best_st = None
    best_size = -1
    for low, e in node.by_lower.items():
        if not low.endswith(VIDEO_EXTS):
            continue
        if want is not None and os.path.splitext(low)[0] == want:
            st = node.stat_of(e.name)
            return (os.path.join(node.path, e.name),
                    st[0] if st else None, st[1] if st else None)
        st = node.stat_of(e.name)
        if st is None:
            continue
        if st[0] > best_size:
            best_size, best, best_st = st[0], os.path.join(node.path, e.name), st
    if best is None:
        return None, None, None
    return best, best_st[0], best_st[1]



def _under(path: str, dirs: set) -> bool:
    """path 是否等于 dirs 中某个目录，或位于其子树内。

    ⚠ v2.1.0 起扫描器**不再用它**：旧实现靠它判断「这个目录是不是已处理过的 nfo 目录」，
    但那要**先走进去**才知道，白跑一整批目录。现在改成枚举到 nfo 目录就 `node.prune()`，
    根本不下钻。保留此函数是因为外部脚本/历史探针可能仍在引用。
    """
    return any(path == d or path.startswith(d + os.sep) for d in dirs)


# ---------- v1.46.13（反馈 1/2/3）：逐条目扫描进度 ----------
# 为什么要个「线程本地上下文」而不是给下面 8 个叶子函数逐个加形参：
#   ① 索引函数是**分层调用**的（scan → _do_movie → _index_movie），再加一个
#      `on_item` 形参要穿 5 层，每层都得记得往下传，漏一层就静默无进度；
#   ② 扫描可能同时跑两份（主窗右键扫描 + 工具窗「扫描」），所以不能放模块级变量，
#      用 threading.local 各自隔离，互不串数。
# 约定：`on_item({n, path, new, state, kind, title, index, total})`，`n` 是**本路径内**已处理数；
#      抛异常一律吞掉（进度上报绝不能影响扫描本身）。
#      v2.0.5：多带一个 `state` —— "new"(新增) / "changed"(内容变了) / "same"(一字未动)。
#      界面靠它把「新增 / 变更」分别计数，并决定「这一条值不值得刷新首页」
#      （旧版只认 new，于是「扫描全部并覆盖」改了标题、海报也不刷新，看着像没生效）。
_CTX = threading.local()


def _ctx_begin(on_item, path_index: int = 0, path_total: int = 0):
    prev = getattr(_CTX, "cur", None)
    _CTX.cur = {"on_item": on_item, "index": path_index, "total": path_total, "n": 0}
    return prev


def _ctx_end(prev):
    _CTX.cur = prev


def _ctx_item(path: str, is_new: bool = False, kind: str = "movie", title: str = "",
              state: str = ""):
    """每处理完一个条目回报一次（**新增与已存在都报** —— 否则百分比会一直停在 0%）。"""
    c = getattr(_CTX, "cur", None)
    if not c:
        return
    c["n"] += 1
    cb = c.get("on_item")
    if cb is None:
        return
    st = state or ("new" if is_new else "same")
    try:
        cb({"n": c["n"], "path": path, "new": bool(is_new), "state": st, "kind": kind,
            "title": title or "", "index": c["index"], "total": c["total"]})
    except Exception:
        pass


def _link_actors(media_id: int, actors: list):
    db.clear_media_people(media_id)
    for i, a in enumerate(actors):
        pid = db.upsert_person(a["name"], a.get("type", "Actor"), a.get("thumb"))
        db.link_media_person(media_id, pid, a.get("role", ""), i)


def backfill_people_links(limit: int = 1500, progress: Callable[[str], None] = None) -> dict:
    """按 nfo 补写 media_people 关联（演员 + 导演），幂等。

    v1.11.0：真机索引库实测 `role_type='Director'` 关联数为 0（旧版扫描器还没把
    <director> 关联进 media_people），于是影片卡的「导演」小字永远为空。
    这里重新读各媒体 nfo 解析演员+导演并补齐关联；与现有内容完全一致则跳过写入，
    因此可以在启动时反复安全调用（有变更才落库）。
    """
    counts = {"media": 0, "people": 0, "skipped": 0, "failed": 0}
    for m in db.media_with_nfo(limit=limit):
        nfo_path = m.get("nfo_path")
        if not nfo_path or not os.path.exists(nfo_path):
            continue
        try:
            info = nfo.parse_any(nfo_path)
        except Exception:
            counts["failed"] += 1
            continue
        actors = info.get("actors") or []
        directors = info.get("directors") or []
        if not actors and not directors:
            continue
        people = actors + [dict(d, type="Director") for d in directors]
        want = [(p.get("name") or "", p.get("type") or "Actor") for p in people]
        if want == db.media_people_roles(m["id"]):
            counts["skipped"] += 1
            continue
        _link_actors(m["id"], people)
        counts["media"] += 1
        counts["people"] += len(people)
        if progress and directors:
            progress(f"关联回填：{info.get('title') or nfo_path}")
    return counts


def scan_library(root: str, progress: Callable[[str], None] = None,
                 library_name: Optional[str] = None, mode: str = "overwrite",
                 on_item: Callable[[dict], None] = None,
                 path_index: int = 0, path_total: int = 0) -> dict:
    """扫描一个媒体库根目录，返回统计。library_name 给定时 media.library=库名。

    mode: new(仅新增与修改) / fill(仅补充缺失) / overwrite(全量覆盖，默认)。
    on_item: v1.46.13 —— 每处理完一个条目回调一次（含「已存在」的），供 UI 算真进度；
             path_index/path_total 只是随回调带出去的「第几个路径」，本函数不做排序判断。
             v2.0.5：回调里多带 `state`（new / changed / same），UI 据此分别统计
             「新增 / 变更」，并只在真的变了时才刷新首页。
    """
    prev = _ctx_begin(on_item, path_index, path_total)
    try:
        return _scan_root(root, progress, library_name, mode)
    finally:
        _ctx_end(prev)


def _scan_root(root: str, progress: Callable[[str], None] = None,
               library_name: Optional[str] = None, mode: str = "overwrite") -> dict:
    """真正的扫描实现（一进一出由 scan_library 负责装上/卸下进度上下文）。

    v2.1.0（路线 A）：**一遍枚举**完成旧版「两遍 os.walk」的全部工作 ——
    旧版第一遍处理含 nfo 的目录、第二遍索引裸视频，两遍都要把整棵树走一次；
    现在一个目录只看一次，含 nfo 的目录处理完就 `prune()` 剪掉子树
    （等价于旧版 `_under(dirpath, nfo_dirs)` 的效果，但根本不用走进去）。
    """
    root = os.path.abspath(root)
    counts = {"movie": 0, "tvshow": 0, "episode": 0}
    seen = set()          # 这一遍真见到的视频路径（给 group_cd_sets 判「还在不在」，省 4.9 万次 exists）
    visited = set()       # 这一遍真走进去的目录（同上：走过了却没见到 = 真没了）

    for node, pnames in _iter_nodes(root):
        folder = node.path
        lower = node.by_lower
        visited.add(folder)
        vids = [e.name for e in node.files.values()
                if e.name.lower().endswith(VIDEO_EXTS)]
        for v in vids:
            seen.add(os.path.join(folder, v))

        # ① movie.nfo：整目录当一部电影
        if "movie.nfo" in lower:
            node.prune()                           # 子树不再下钻（旧版靠 nfo_dirs 跳过）
            _do_movie(folder, root, counts, progress, library_name, mode, node, pnames)
            continue

        # ② tvshow.nfo：剧集，季目录由 _do_tvshow 自己处理
        if "tvshow.nfo" in lower:
            node.prune_walk()                      # 保留 dirs 给 _do_tvshow 找季目录
            _do_tvshow(folder, root, counts, progress, library_name, mode, node,
                       seen, visited)
            continue

        # ③ 同名 nfo / 文件夹名 nfo（tinyMediaManager 单项刮削）
        hit = None
        if vids:
            folder_nfo = lower.get(os.path.basename(folder).lower() + ".nfo")
            for v in vids:
                stem = os.path.splitext(v)[0].lower()
                nf = lower.get(stem + ".nfo")
                nf = nf.name if nf is not None else (
                    folder_nfo.name if folder_nfo is not None else None)
                if nf is None:
                    # 选集基名 nfo：SAVR-1144-8K-cd1.mp4 -> SAVR-1144-8K.nfo
                    base = _cd_base_stem(stem)
                    if base != stem:
                        be = lower.get(base + ".nfo")
                        nf = be.name if be is not None else None
                if nf:
                    hit = (v, nf)
                    break

        if hit:
            node.prune()
            v, nf = hit
            # 多 CD 选集：nfo 以「选集基名」命名，覆盖整个文件夹 —— 必须把文件夹内所有
            # 分片都按该 nfo 索引，才能归组成「选集」且每个分片都带元数据。
            is_cd_set = (len(vids) >= 2 and any(
                _cd_number(os.path.splitext(x)[0]) is not None for x in vids))
            if is_cd_set:
                # nfo 只读一次，每个分片用副本 —— 旧实现是每片重开一次 nfo（同样的网络往返）。
                base_info = nfo.parse_movie(os.path.join(folder, nf), names=lower)
                for vv in vids:
                    _index_movie(dict(base_info), os.path.join(folder, vv), folder, root,
                                 counts, progress, library_name, mode,
                                 st=node.stat_of(vv), names=lower)
            else:
                _do_same_nfo(folder, nf, v, root, counts, progress,
                             library_name, mode, node, pnames)
            continue

        # ④ 没有任何 nfo：裸视频按「单片」索引（旧版第二遍做的事）
        for v in vids:
            _do_bare_video(os.path.join(folder, v), root, counts, progress,
                           library_name, mode, st=node.stat_of(v), names=lower,
                           pnames=pnames)

    # v1.15.0：把 cd1…cdN 连续序号的视频归组为「一部 + 选集」（不动磁盘）
    try:
        counts["grouped"] = group_cd_sets(root, seen=seen, visited=visited)
        # v2.0.11（用户反馈 1）：归组刚改写了 parent_id —— 而 person.works 是按
        # 「一部片算一部」折算计数的，必须在归组**之后**重算，否则演员库 / 导演库里
        # 同一部多碟片会被数成 N 部（首页与媒体库已经合并，只有人物反查没合并）。
        db.recount_people_works()
    except Exception as e:
        if progress:
            progress(f"[归组出错] {e}")

    return counts


def _finalize_movie(info: dict, video: str, folder: str, root: str,
                    library_name, mode: str, st=None, names=None) -> dict:
    """补齐文件相关字段（路径/大小/日期/画质/本地封面）。

    v2.1.0：`st=(size, mtime)` 与 `names={小写名: 原名}` 由目录枚举顺手带来，
    给了就**一次系统调用都不发**；不给（`rescan_one` 这类单点刷新）才退回原路。
    """
    info["file_path"] = video
    info["library"] = _lib_value(root, library_name)
    info["sort_title"] = (info.get("sort_title") or info.get("title") or "").lower()
    if st is not None:
        info["file_size"], info["file_mtime"] = st
    else:
        try:
            info["file_size"] = os.path.getsize(video)
            info["file_mtime"] = os.path.getmtime(video)
        except OSError:
            info["file_size"] = None
            info["file_mtime"] = None
    info["added_date"] = mm.file_added_date(video, mtime=info.get("file_mtime"))
    q = mm.infer_quality(video)
    res = info.pop("resolution", "") or ""
    if res and res not in q:
        q = (res + "," + q).strip(",")
    info["quality"] = q
    if not info.get("poster") or not info.get("fanart"):
        p, fa = mm.pick_local_images(names, folder, os.path.basename(video))
        info["poster"] = info.get("poster") or p
        info["fanart"] = info.get("fanart") or fa
    info.pop("nfo_dir", None)
    info.setdefault("thumb", None)
    info.setdefault("premiere", None)
    info.setdefault("user_rating", None)
    return info


def _index_movie(info: dict, video: str, folder: str, root: str, counts: dict,
                 progress, library_name, mode: str, label: str = "电影",
                 st=None, names=None):
    info = _finalize_movie(info, video, folder, root, library_name, mode, st, names)
    actors = info.pop("actors", [])
    directors = info.pop("directors", [])
    people = actors + [dict(d, type="Director") for d in directors]
    # v2.0.5：一次 upsert 同时拿到 id 与三态（new/changed/same），
    # 原先「先 media_id_by_path 判断是否新增，再 upsert」是两条 SQL，且判不出「变更」。
    mid, state = db.upsert_media_state(mode=mode, **info)
    was_new = (state == "new")
    if mid and people:
        _link_actors(mid, people)
    # v1.46.13（反馈 2/3）：**已存在的条目也要回报** —— 旧版只在 was_new 时发进度，
    # 于是「扫描新添加和修改的」在没新片时进度环 / 进度条一直停在 0%，看着像没动。
    _ctx_item(video, was_new, "movie", info.get("title") or "", state)
    if was_new:
        counts["movie"] += 1
        if progress:
            progress(f"{label}：{info['title']} ({info.get('year') or '?'})")


def _do_movie(folder: str, root: str, counts: dict, progress, library_name=None,
              mode: str = "overwrite", node=None, pnames=None):
    try:
        info = nfo.parse_movie(os.path.join(folder, "movie.nfo"),
                               names=(node.by_lower if node is not None else None))
        video, size, mtime = _pick_video(node, folder)
        if not video:
            return
        st = (size, mtime) if size is not None else None
        _index_movie(info, video, folder, root, counts, progress, library_name, mode,
                     st=st, names=(node.by_lower if node is not None else None))
    except Exception as e:
        # nfo 损坏时回退：仍按裸视频索引，避免文件丢失
        video, size, mtime = _pick_video(node, folder)
        if not video:
            return
        if progress:
            progress(f"[nfo解析失败，回退] {folder}: {e}")
        _do_bare_video(video, root, counts, progress, library_name, mode,
                       st=((size, mtime) if size is not None else None),
                       names=(node.by_lower if node is not None else None),
                       pnames=pnames)


def _do_same_nfo(folder: str, nfo_name: str, video_name: str, root: str, counts: dict,
                 progress, library_name=None, mode: str = "overwrite", node=None,
                 pnames=None):
    """与视频同名的单项 nfo（如 390JAC-240.nfo + 390JAC-240.mp4）。"""
    video = os.path.join(folder, video_name)
    st = node.stat_of(video_name) if node is not None else None
    names = node.by_lower if node is not None else None
    try:
        info = nfo.parse_movie(os.path.join(folder, nfo_name), names=names)
        _index_movie(info, video, folder, root, counts, progress, library_name, mode,
                     st=st, names=names)
    except Exception as e:
        # nfo 损坏时回退：仍按裸视频索引，避免文件丢失
        if progress:
            progress(f"[nfo解析失败，回退] {folder}/{nfo_name}: {e}")
        _do_bare_video(video, root, counts, progress, library_name, mode,
                       st=st, names=names, pnames=pnames)


def _do_tvshow(folder: str, root: str, counts: dict, progress, library_name=None,
               mode: str = "overwrite", node=None, seen=None, visited=None):
    """剧集目录：tvshow.nfo 一条 + 各季分集。

    v2.1.0（路线 A）：`node` 是 `_scan_root` 已经枚举好的本目录，季目录直接读
    `node.dirs`（零往返）；每个季目录只 `os.scandir` **一次**取全文件与元数据。
    旧实现每集要付「`listdir(sp)`（找 nfo）+ `_find_video` 内再一次 `listdir(sp)` +
    `listdir(sp)`（找裸视频）+ getsize + getmtime + file_added_date + 11 次 exists」。
    """
    nfo_path = os.path.join(folder, "tvshow.nfo")
    names = node.by_lower if node is not None else None
    st = node.stat_of("tvshow.nfo") if node is not None else None
    sid = None
    try:
        info = nfo.parse_tvshow(nfo_path, names=names)
        info["library"] = _lib_value(root, library_name)
        info["sort_title"] = (info["sort_title"] or info["title"]).lower()
        info["quality"] = mm.infer_quality(os.path.basename(folder))
        if st is not None:
            info["file_mtime"] = st[1]
        else:
            try:
                info["file_mtime"] = os.path.getmtime(nfo_path)
            except OSError:
                info["file_mtime"] = None
        info["added_date"] = mm.file_added_date(nfo_path, mtime=info.get("file_mtime"))
        if not info.get("poster") or not info.get("fanart"):
            p, fa = mm.pick_local_images(names, folder)
            info["poster"] = info.get("poster") or p
            info["fanart"] = info.get("fanart") or fa
        info.pop("nfo_dir", None)
        info.pop("resolution", None)
        info.setdefault("premiere", None)
        info.setdefault("user_rating", None)
        # v2.0.5：剧集没有「视频文件」当主键，历史版本因此**没给 file_path 赋值**，
        # 而 upsert 正是按 file_path 去重 → 每次扫描都会**再插一条重复的剧集行**，
        # 界面上的「新增 N」也跟着虚高。这里显式拿 tvshow.nfo 的路径当主键
        # （下面 _ctx_item 报的也是同一个值），去重就成立了。
        info["file_path"] = nfo_path
        actors = info.pop("actors", [])
        directors = info.pop("directors", [])
        people = actors + [dict(d, type="Director") for d in directors]
        sid, state = db.upsert_media_state(mode=mode, **info)
        was_new = (state == "new")
        if sid and people:
            _link_actors(sid, people)
        _ctx_item(nfo_path, was_new, "tvshow", info.get("title") or "", state)
        if was_new:
            counts["tvshow"] += 1
            if progress:
                progress(f"剧集：{info['title']} ({info.get('year') or '?'})")
    except Exception as e:
        if progress:
            progress(f"[跳过] {folder}: {e}")
        return

    # 扫描季目录：名字来自已枚举结果；`node` 缺失时（单点刷新）才退回 listdir
    if node is not None:
        season_names = list(node.dirs)
    else:
        try:
            season_names = os.listdir(folder)
        except OSError:
            return
    for season in season_names:
        if not re_season(season):
            continue
        sp = os.path.join(folder, season)
        snode = _make_node(sp)          # ← 一个季目录只枚举一次
        if snode is None:
            continue
        sl = snode.by_lower
        # 告诉 group_cd_sets「这个目录我走过了、这些文件我真见到了」，
        # 否则它会为每一集再各发一次 exists（季目录不在 _iter_nodes 的 visited 里）。
        if visited is not None:
            visited.add(sp)
        if seen is not None:
            for _n in snode.files:
                seen.add(os.path.join(sp, _n))
        nfo_files = [n for n in snode.files
                     if n.lower().endswith(".nfo") and n.lower() != "tvshow.nfo"]
        handled = set()
        # 1) 分集 nfo
        for f in nfo_files:
            try:
                ep = nfo.parse_episode(os.path.join(sp, f),
                                       parent_title=info["title"], parent_id=sid,
                                       names=sl)
                video, v_size, v_mtime = _pick_video(snode, sp, f)
                if not video:
                    continue
                handled.add(os.path.basename(video).lower())
                ep["file_path"] = video
                ep["library"] = _lib_value(root, library_name)
                if v_size is not None:
                    ep["file_size"], ep["file_mtime"] = v_size, v_mtime
                else:
                    ep["file_size"] = None
                    ep["file_mtime"] = None
                ep["added_date"] = mm.file_added_date(video, mtime=ep.get("file_mtime"))
                ep["quality"] = mm.infer_quality(video)
                if not ep.get("poster"):
                    p, _ = mm.pick_local_images(sl, sp, os.path.basename(video))
                    ep["poster"] = p
                ep.pop("nfo_dir", None)
                ep.pop("parent_title", None)
                ea = ep.pop("actors", [])
                ed = ep.pop("directors", [])
                people_e = ea + [dict(d, type="Director") for d in ed]
                eid, state = db.upsert_media_state(mode=mode, **ep)
                was_new = (state == "new")
                if eid and people_e:
                    _link_actors(eid, people_e)
                _ctx_item(video, was_new, "episode", ep.get("title") or "", state)
                if was_new:
                    counts["episode"] += 1
            except Exception as e:
                if progress:
                    progress(f"[跳过分集] {f}: {e}")
        # 2) 季目录下的裸视频（无同名 nfo）→ 按分集入库
        nfo_stems = {os.path.splitext(nf)[0].lower() for nf in nfo_files}
        for f in list(snode.files):
            if not f.lower().endswith(VIDEO_EXTS) or f.lower() in handled:
                continue
            if os.path.splitext(f)[0].lower() in nfo_stems:
                continue
            _do_bare_episode(os.path.join(sp, f), sid, info["title"], sp, folder,
                             root, counts, progress, library_name, mode,
                             st=snode.stat_of(f), names=sl,
                             show_names=(node.by_lower if node is not None else None))


def _do_bare_episode(video: str, parent_id, parent_title: str, season_dir: str,
                     show_dir: str, root: str, counts: dict, progress,
                     library_name=None, mode: str = "overwrite",
                     st=None, names=None, show_names=None):
    """季目录下的裸视频文件：识别 SxxExx / 第N集，按分集入库。

    v2.1.0：`st`/`names`（季目录）与 `show_names`（剧集根目录）都由调用方枚举带来，
    不再 getsize/getmtime/file_added_date/exists。
    """
    try:
        season, episode, title = _infer_episode(os.path.basename(video))
        poster, fanart = mm.pick_local_images(names, season_dir, os.path.basename(video))
        if not poster:
            poster, _ = mm.pick_local_images(show_names, show_dir)
        if st is not None:
            file_size, file_mtime = st
        else:
            try:
                file_size, file_mtime = os.path.getsize(video), os.path.getmtime(video)
            except OSError:
                file_size = file_mtime = None
        info = {
            "kind": "episode",
            "title": title,
            "sort_title": (title or "").lower(),
            "year": None,
            "plot": None,
            "rating": None,
            "user_rating": None,
            "premiere": None,
            "poster": poster,
            "fanart": fanart,
            "thumb": None,
            "file_path": video,
            "nfo_path": None,
            "library": _lib_value(root, library_name),
            "genres": "",
            "season": season,
            "episode": episode,
            "parent_id": parent_id,
            "runtime": None,
            "country": None,
            "studio": None,
            "file_size": file_size,
            "file_mtime": file_mtime,
            "quality": mm.infer_quality(video),
            "tmdb_id": None,
            "certification": None,
            "collection": None,
            "added_date": mm.file_added_date(video, mtime=file_mtime),
            "favorite": 0,
            "play_count": 0,
            "last_played": None,
        }
        _mid, state = db.upsert_media_state(mode=mode, **info)
        was_new = (state == "new")
        _ctx_item(video, was_new, "episode", title or "", state)
        if was_new:
            counts["episode"] += 1
            if progress:
                tag = f"S{season:02d}E{episode:02d}" if season and episode else "分集"
                progress(f"分集：{parent_title} · {tag} {title}")
    except Exception as e:
        if progress:
            progress(f"[跳过分集] {video}: {e}")


def _do_bare_video(path: str, root: str, counts: dict, progress, library_name=None,
                   mode: str = "overwrite", st=None, names=None, pnames=None):
    """索引一个裸视频文件：从文件名推断片名 / 年份 / 画质，并查找本地封面。

    v2.1.0（路线 A）：`st=(size, mtime)`、`names`（本目录文件名映射）、
    `pnames`（**父**目录文件名映射，替代旧的 `find_local_images_near` 向上再 `listdir` 一次）
    都由调用方枚举带来。三者齐全时本函数**一次网络往返都不发**。
    """
    try:
        title, year = _infer_title_year(os.path.basename(path))
        folder = os.path.dirname(path)
        poster, fanart = mm.pick_local_images(names, folder, os.path.basename(path))
        if not poster or not fanart:
            # 上层目录的图（合辑/剧集根常把图片放上层）；用父目录已枚举的名字，不再 listdir
            parent = os.path.dirname(folder)
            if parent and parent != folder:      # 盘根 / 已到顶：与旧 find_local_images_near 一致
                p2, f2 = mm.pick_local_images(pnames, parent)
                poster = poster or p2
                fanart = fanart or f2
        if st is not None:
            file_size, file_mtime = st
        else:
            try:
                file_size, file_mtime = os.path.getsize(path), os.path.getmtime(path)
            except OSError:
                file_size = file_mtime = None
        info = {
            "kind": "movie",
            "title": title,
            "sort_title": title.lower(),
            "year": year,
            "plot": None,
            "rating": None,
            "user_rating": None,
            "premiere": None,
            "poster": poster,
            "fanart": fanart,
            "thumb": None,
            "file_path": path,
            "nfo_path": None,
            "library": _lib_value(root, library_name),
            "genres": "",
            "season": None,
            "episode": None,
            "parent_id": None,
            "runtime": None,
            "country": None,
            "studio": None,
            "file_size": file_size,
            "file_mtime": file_mtime,
            "quality": mm.infer_quality(path),
            "tmdb_id": None,
            "certification": None,
            "collection": None,
            "added_date": mm.file_added_date(path, mtime=file_mtime),
            "favorite": 0,
            "play_count": 0,
            "last_played": None,
        }
        _mid, state = db.upsert_media_state(mode=mode, **info)
        was_new = (state == "new")
        _ctx_item(path, was_new, "movie", title or "", state)
        if was_new:
            counts["movie"] += 1
            if progress:
                progress(f"视频：{title} ({year or '?'})")
    except Exception as e:
        if progress:
            progress(f"[跳过] {path}: {e}")


def _infer_title_year(name: str):
    """从文件名 / 名称推断片名与年份，清理发行标签。"""
    base = os.path.splitext(os.path.basename(name))[0]
    # 先从未处理的原始名中提取年份（避免被后续括号剔除误删，例如 (2022)）
    year = None
    my = re.search(r"(?<!\d)(19|20)\d{2}(?!\d)", base)
    if my:
        year = int(my.group(0))
    # 去掉括号内容（含中文【】、[]、()、{}），含其中的年份标签一起清掉
    clean = re.sub(r"【[^】]*】|\[[^\]]*\]|\([^)]*\)|\{[^}]*\}", " ", base)
    clean = re.sub(r"[._\-]+", " ", clean)
    tokens = []
    for t in clean.split():
        tl = t.lower().strip()
        if not tl:
            continue
        if tl in _TAG_WORDS or _TAG_RE.match(tl):
            continue
        tokens.append(t)
    title = " ".join(tokens).strip(" -_·")
    return (title or base), year


def _infer_episode(stem: str):
    """从分集文件名推断 (season, episode, title)。"""
    season = episode = None
    rest = stem
    m = re.search(r"[sS](\d{1,2})\s*[eE](\d{1,3})", stem)
    if m:
        season = int(m.group(1))
        episode = int(m.group(2))
        rest = (stem[:m.start()] + " " + stem[m.end():])
    else:
        m = re.search(r"(?:第|EP|EPISODE|E)\s*(\d{1,3})\s*[集话話]?", stem, re.IGNORECASE)
        if m:
            episode = int(m.group(1))
            rest = (stem[:m.start()] + " " + stem[m.end():])
    title, _ = _infer_title_year(rest)
    if not title or re.fullmatch(r"(?i)[sE]?\d{0,3}[eE]?\d{0,3}", title or ""):
        if season is not None and episode is not None:
            title = f"S{season:02d}E{episode:02d}"
        else:
            title = title or stem
    return season, episode, title


def re_season(name: str):
    return re.match(r"season\s*\d+|^s\d{1,2}$|^\d{1,2}(季|期)$", name, re.IGNORECASE) is not None


# ---------------- v1.15.0：CD 连续序号自动归类（选集） ----------------

# 识别文件名里的「cd1 / cd2 / … / cd12」，分隔符允许 - _ . 与空格
_CD_RE = re.compile(r"(?i)[-_. 　]cd\s*[-_.]?\s*(\d{1,2})$")


def _cd_number(stem: str):
    """从文件名 stem 取 cd 序号；不是分片返回 None。"""
    m = _CD_RE.search(stem)
    return int(m.group(1)) if m else None


def _cd_base_stem(stem: str) -> str:
    """对 `<基名>-cdN` 形式的视频名，返回去掉 cd 后缀的基名（如 savr-1144-8k-cd1 -> savr-1144-8k）。

    tinyMediaManager 把多 CD 选集的 nfo 命名为「选集基名」`<基名>.nfo`（而非每个分片同名 nfo），
    分片视频为 `<基名>-cd1.mp4`。扫描时按分片名找不到 nfo，需回退到基名 nfo 才能带上标题/年份/
    演员等元数据，否则「有选集的资源」在首页/详情页信息为空、反而比单集还少。
    """
    m = _CD_RE.search(stem)
    return stem[:m.start()] if m else stem


def _clean_cd_title(title: str, cd: int) -> str:
    """去掉片名末尾的「 CD5」这类分片标记，让归组后的标题干净。"""
    t = re.sub(r"(?i)[-_. 　]?cd\s*\d{1,2}\s*$", " ", title or "").strip()
    return re.sub(r"\s{2,}", " ", t)


def group_cd_sets(root: str, seen=None, visited=None) -> int:
    """把同一目录下 cd1…cdN 连续序号的视频归组为「一部 + 选集」。

    归组单位 = 目录（实测所有多分片集均单目录，无跨目录）。
    代表 = 名称排序最靠前的分片（其 nfo 的标题/海报/简介作为整个选集对外展示信息）；
    幂等：每轮先清空本目录内的旧分组，再重新归组 —— 文件被删后重扫能自动拆回独立影片。
    不动磁盘。返回本轮改动（写入/重置）的记录数。

    v2.1.0（路线 A）：`seen` / `visited` 是这一遍扫描**真枚举到的**视频路径与目录。
    给了就先把「文件还在不在」判在内存里 —— 旧实现对 `media_for_prune()` 回来的
    **每一行**都 `os.path.exists(fp)`，本机 4.9 万行就是 4.9 万次网络往返，
    恰好在整库扫描的最后一步把前面省下的时间又付出去。
    """
    root = os.path.abspath(root)
    rows = db.media_for_prune(root=root)
    by_dir = {}
    for r in rows:
        by_dir.setdefault(os.path.dirname(r["file_path"]), []).append(r)

    def _alive(fp: str) -> bool:
        if seen is not None and fp in seen:
            return True
        if visited is not None and os.path.dirname(fp) in visited:
            return False                      # 这个目录这一遍走过了，里面没它 = 真没了
        return os.path.exists(fp)             # 剪枝掉的子树 / 不在本根：只能问磁盘

    changed = 0
    for d, group in by_dir.items():
        # 复位本目录内所有旧分组（含被删文件导致的孤儿分片），保证幂等
        for r in group:
            if r.get("parent_id") is not None:
                db.update_media_fields(r["id"], parent_id=None, season=None, episode=None)
                changed += 1
        cds = []
        for r in group:
            fp = r.get("file_path")
            if not fp or not _alive(fp):
                continue
            n = _cd_number(os.path.splitext(os.path.basename(fp))[0])
            if n is not None:
                cds.append((r, n))
        if len(cds) < 2:
            continue
        # v1.18.0（反馈 96）：代表取「名称排序最靠前」的 nfo，而非 cd 号最小者
        cds.sort(key=lambda x: os.path.basename(x[0].get("file_path") or ""))
        rep_r, rep_cd = cds[0]
        # 代表尽量带上海报：自己没有就用兄弟分片的
        poster = rep_r.get("poster")
        if not poster:
            for r, _ in cds[1:]:
                if r.get("poster"):
                    poster = r["poster"]
                    break
        title = _clean_cd_title(rep_r.get("title") or "", rep_cd)
        db.update_media_fields(rep_r["id"], parent_id=None, season=None,
                               episode=rep_cd, poster=poster or None,
                               title=title or None)
        for r, cd in cds[1:]:
            db.update_media_fields(r["id"], parent_id=rep_r["id"], season=None, episode=cd)
        changed += len(cds)
    return changed


def prune_missing(library_name: Optional[str] = None, roots: Optional[list] = None,
                  progress: Callable[[str], None] = None) -> dict:
    """「扫描并删除失效的」：删掉索引里、但磁盘文件已不存在的记录（不动磁盘文件）。

    返回 {"removed": n}。删除后对每个目录重新归组，让失去代表的孤儿分片重新回到影片墙。
    """
    rows = db.media_for_prune(library=library_name)
    removed = 0
    for r in rows:
        fp = r.get("file_path")
        if fp and not os.path.exists(fp):
            db.delete_media(r["id"])
            removed += 1
            if progress and removed % 50 == 0:
                progress(f"已删除 {removed} 条失效记录…")
    for p in (roots or []):
        if p and os.path.isdir(p):
            group_cd_sets(p)
    # v2.0.11（反馈 1）：删了记录 + 重新归组 → person.works 必须整表重算一次
    # （触发器只会按「一条关联 = 一部」±1，多碟分集的口径它对不上）。
    try:
        db.recount_people_works()
    except Exception:
        pass
    return {"removed": removed}


# ---------- 单片重扫（v1.20.0：详情页「刷新」按钮） ----------
def _resolve_nfo_for(row: dict) -> Optional[str]:
    """为一个已入库的记录定位它的 nfo（用于单片重扫）。

    查找顺序（与整库扫描一致，逐条取第一个存在的）：
      记录里的 nfo_path → 同目录 `<视频名>.nfo` → `<CD 基名>.nfo` → `<文件夹名>.nfo` → movie.nfo → tvshow.nfo
    """
    p = row.get("nfo_path")
    if p and os.path.exists(p):
        return p
    fp = row.get("file_path") or ""
    folder = os.path.dirname(fp) if fp else None
    if not folder or not os.path.isdir(folder):
        return None
    stem = os.path.splitext(os.path.basename(fp))[0].lower() if fp else ""
    folder_name = os.path.basename(os.path.normpath(folder)).lower()
    cands = []
    if stem:
        cands.append(stem + ".nfo")
        base = _cd_base_stem(stem)
        if base != stem:
            cands.append(base + ".nfo")
    if folder_name:
        cands.append(folder_name + ".nfo")
    cands += ["movie.nfo", "tvshow.nfo"]
    try:
        # 用真实文件名大小写匹配（索引里可能存的是小写）
        entries = {e.lower(): e for e in os.listdir(folder)}
    except OSError:
        return None
    for c in cands:
        real = entries.get(c.lower())
        if real:
            full = os.path.join(folder, real)
            if os.path.isfile(full):
                return full
    return None


def rescan_one(media_id: int) -> dict:
    """对「单部影片」重新读取其 nfo 并回写数据库（详情页「刷新」按钮，v1.20.0）。

    与整库扫描的区别：
      - 只处理这一条记录，不遍历目录、不重扫其他片；
      - **保留用户态字段**：`favorite` / `play_count` 不参与覆盖（它们本就不在 nfo 字段里）；
        `user_rating` 在 nfo 未写 `<userrating>` 时保留库中已有的值，不会被清空；
      - 结构字段（kind / parent_id / season / episode）一律沿用原记录，避免把分集/选集打散。

    返回 {"ok": bool, "msg": str, "title": str}。
    """
    row = db.get_media(media_id)
    if not row:
        return {"ok": False, "msg": "索引中找不到该记录，可能已被移除"}
    nfo_path = _resolve_nfo_for(row)
    if not nfo_path:
        return {"ok": False,
                "msg": "未找到对应的 nfo 文件\n（已尝试：记录中的 nfo、同名 nfo、CD 基名 nfo、文件夹名 nfo、movie.nfo）"}
    try:
        info = nfo.parse_any(nfo_path)
    except Exception as e:
        return {"ok": False, "msg": f"nfo 解析失败：{e}"}
    if not info:
        return {"ok": False, "msg": "nfo 解析失败：文件可能已损坏或不是有效的影片信息"}

    # 结构字段沿用原记录（parse_episode 会把 parent_id 置空，直接写回会把分集打散）
    kind = (row.get("kind") or info.get("kind") or "movie").lower()
    info["kind"] = kind
    if kind == "episode":
        info.pop("parent_title", None)
        info["parent_id"] = row.get("parent_id")
        info["season"] = row.get("season")
        info["episode"] = row.get("episode")
    else:
        info.pop("parent_title", None)
        info.pop("season", None)
        info.pop("episode", None)
        info["parent_id"] = row.get("parent_id")

    # 用户评分：nfo 里没有就保留库中已有的（不被清空）
    if info.get("user_rating") is None and row.get("user_rating") is not None:
        info["user_rating"] = row.get("user_rating")

    file_path = row.get("file_path")
    folder = os.path.dirname(file_path) if file_path else os.path.dirname(nfo_path)
    try:
        _index_movie(info, file_path, folder, folder,
                     {"movie": 0, "tvshow": 0, "episode": 0},
                     None, row.get("library"), "overwrite")
    except Exception as e:
        return {"ok": False, "msg": f"写入数据库失败：{e}"}
    return {"ok": True, "msg": "已重新读取 nfo", "title": info.get("title") or ""}
