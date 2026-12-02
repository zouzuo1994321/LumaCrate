# -*- coding: utf-8 -*-
"""SQLite 数据库：媒体库 + 独立演员库(参考 emby 的 People 模式)。

v1.14.0 海量数据优化（目标 5 万+ 影片）
--------------------------------------
1. **连接复用**：原来每个函数都 `connect()`/`close()`。5 万条规模下，扫描一部片子要开关库
   好几次，开销远大于查询本身 → 改为**线程内复用**（`threading.local`），
   并用 `_PooledConn` 代理把既有的 `conn.close()` 变成 no-op（不用改几十处调用点）。
2. **WAL + 大缓存 + mmap**：读写不再互相阻塞；随机读走内存映射，快很多。
3. **补齐索引**：`library / favorite / year / added_time / collection / media_people.person_id`
   这些「筛选与排序」会用到的列原先都没有索引 → 每次都是全表扫描。
4. **查询分层**：`search_media()` 支持分页(offset/limit) + 排序白名单 + 多条件筛选；
   新增 `count_media()` 供「共 N 部」与进度显示使用。
5. **关联表按需查**：`cast_crew_map()` / `actors_map()` 支持只查指定若干 media_id，
   不再每次都把整张 `media_people`（5 万片 × 数人 = 数十万行）拉进内存。
"""
import json
import os
import random
import re
import sqlite3
import sys
import threading
import time
import zlib                       # v2.2.0：随机种子的「筛选签名」用它算（跨进程稳定）
from contextlib import nullcontext
from datetime import datetime
from typing import Optional

_LOCK = threading.RLock()
_LOCAL = threading.local()
# ---------------------------------------------------------------- 关于全局 _LOCK（v2.1.4 实测结论）
# 压测发现：8 线程并发跑同一条 search_media 时，吞吐恒在 650 req/s（1 线程 658），
# 单次 p50 从 1.39ms 线性涨到 11.91ms —— 看着像「全局 RLock 把只读查询串行化了」。
# **但把 30 个纯 SELECT 函数的锁换成 nullcontext 之后，反而更慢**：
#     workers=1  684 req/s   p50=1.36ms
#     workers=2  540 req/s   p50=3.70ms
#     workers=4  357 req/s   p50=10.85ms
#     workers=8  237 req/s   p50=33.84ms     ← 去掉锁后吞吐掉到 1/3
# 根因：并发不是免费的 —— 每个线程有自己的连接，也就有自己那一份
# `cache_size=16MB` 页缓存与 mmap，8 个线程 = 8 份互不共享的缓存，命中率暴跌；
# 再加上 GIL 与 SQLite 原生线程抢 CPU。而「排一条队、共用一份热缓存」反而是最优解。
# ⇒ **结论：这把锁保留**。它不是瓶颈，是让查询走热缓存的调度器。
# 真要提吞吐只能减少查询次数（本版的派生缓存就是干这个的），不是拆锁。

# ---------------------------------------------------------------- 写纪元（v2.1.4）
# 「全量快照 / 聚合结果」类缓存靠它失效：**任何写 media / media_people 的语句都会
# 让 `_MEDIA_EPOCH` +1**，读方比对纪元就知道要不要重算。
#
# 为什么不用 `PRAGMA data_version`：SQLite 明确「同一连接内的提交不改变它」，
# 而本项目所有写都走线程内复用的同一条连接 → 永远不变，等于没做。
# 为什么不逐处加 `_bump()`：写 media 的语句散在 15 处，漏一处就是「界面显示旧数据」
# 这种最难查的 bug。改为在 `_PooledConn.execute()` 里拦一道 —— 只要代码走
# `conn.execute("UPDATE media …")` 就必然被看见（全库 31 处 `commit` 全经此路）。
_MEDIA_EPOCH = 0
_WRITE_HEADS = ("insert", "update", "delete", "replace")
# 派生结果缓存：{key: (epoch, deadline, value)}。写库时整体清空。
_CACHE = {}


def media_epoch() -> int:
    """当前 media 表的写纪元。缓存键里带上它即可自动失效。"""
    return _MEDIA_EPOCH


def _bump_if_media_write(sql) -> None:
    """写 media / media_people 时推进纪元。开销：每条 SQL 一次 40 字符切片。"""
    global _MEDIA_EPOCH
    head = str(sql or "")[:40].lower()
    if not head or not head.startswith(_WRITE_HEADS):
        return
    # 所有写语句的表名都在前 40 字符内（`UPDATE media SET` / `INSERT INTO media(`
    # / `DELETE FROM media WHERE` / `INSERT OR REPLACE INTO media_people`），
    # 所以只查这一小段就够，不必对整条 SQL 做大写/小写转换。
    # `people` 也算：演员名 / 头像 / 收藏变化会让「演员库」与「引导向量」的词表过期，
    # 用同一个纪元最省心（代价只是多算一次，不会出错）。
    if "media" in head or "people" in head:
        _MEDIA_EPOCH += 1
        _CACHE.clear()          # 写库 → 所有派生缓存一次性作废（条目数很少，整体清最省心）


# ---------------------------------------------------------------- 派生结果缓存（v2.1.4）
# 压测里最贵的三条「只读聚合」：
#   folder_stats(16 条路径) 250ms   ← 文件夹页每次切回来都重算
#   media_for_insight()     288ms   ← 智能推荐 / 引导向量 / 画像概览每次都要
#   people_links_map(全量)   54ms×2  ← 推荐每次建候选池都要
# 三者都只依赖 media / media_people 的**内容**，而内容一变 `_MEDIA_EPOCH` 就会 +1，
# 所以直接拿纪元当缓存版本号即可，不需要逐处失效。
def _cache_get(key):
    it = _CACHE.get(key)
    if it is None:
        return None
    epoch, deadline, val = it
    if epoch != _MEDIA_EPOCH:
        _CACHE.pop(key, None)
        return None
    if deadline is not None and time.time() > deadline:
        _CACHE.pop(key, None)
        return None
    return val


def _cache_put(key, val, ttl=None):
    _CACHE[key] = (_MEDIA_EPOCH, (time.time() + ttl) if ttl else None, val)
    return val


def db_path() -> str:
    if getattr(sys, "frozen", False):
        base = os.path.dirname(sys.executable)          # exe 同级目录，数据持久化
    else:
        base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, "index_data", "media_center.db")


def _open(path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(path, timeout=15.0)
    conn.row_factory = sqlite3.Row
    for pragma in (
        "PRAGMA foreign_keys = ON",
        "PRAGMA journal_mode = WAL",        # 读写并行，海量数据下不再互相卡
        "PRAGMA synchronous = NORMAL",
        "PRAGMA temp_store = MEMORY",
        "PRAGMA cache_size = -16000",       # ≈16MB 页缓存
        "PRAGMA mmap_size = 268435456",     # 256MB 内存映射，随机读加速
        "PRAGMA busy_timeout = 15000",
    ):
        try:
            conn.execute(pragma)
        except sqlite3.Error:
            pass
    return conn


class _PooledConn:
    """sqlite3.Connection 的薄代理：把 close() 变成 no-op，从而复用底层长连接。

    为什么要这样：既有代码几十处 `finally: conn.close()`，逐处改风险大；
    用代理把 close 屏蔽掉，即可在**不改调用点**的前提下拿到连接复用的收益。
    `execute/commit/executescript/row_factory` 等一律透传。
    """

    __slots__ = ("_c",)

    def __init__(self, conn: sqlite3.Connection):
        self._c = conn

    def __getattr__(self, name):
        return getattr(self._c, name)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def close(self):                     # 故意不关：连接由线程内复用
        pass

    # v2.1.4：写 media / media_people 时推进「写纪元」（缓存失效用）。
    # 三个入口都要覆盖：`execute`（单条）、`executemany`（批量）、`executescript`（DDL/脚本）。
    def execute(self, sql, params=()):
        _bump_if_media_write(sql)
        return self._c.execute(sql, params)

    def executemany(self, sql, seq):
        _bump_if_media_write(sql)
        return self._c.executemany(sql, seq)

    def executescript(self, script):
        _bump_if_media_write(script)
        return self._c.executescript(script)

    def really_close(self):
        self._c.close()


def get_conn():
    """取当前线程的连接（不存在则建，之后复用）。"""
    path = db_path()
    conn = getattr(_LOCAL, "conn", None)
    if conn is not None and getattr(_LOCAL, "path", None) == path:
        return conn
    if conn is not None:
        try:
            conn.really_close()
        except Exception:
            pass
    os.makedirs(os.path.dirname(path), exist_ok=True)
    conn = _PooledConn(_open(path))
    _LOCAL.conn = conn
    _LOCAL.path = path
    return conn


def close_conn() -> None:
    """关闭当前线程的连接。**导入备份覆盖 db 文件前必须调用**，否则旧句柄会写回旧文件。"""
    conn = getattr(_LOCAL, "conn", None)
    if conn is not None:
        try:
            conn.really_close()
        except Exception:
            pass
    _LOCAL.conn = None
    _LOCAL.path = None


def close_all() -> None:
    close_conn()


def init_db() -> None:
    with _LOCK:
        conn = get_conn()
        try:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS media (
                    id          INTEGER PRIMARY KEY AUTOINCREMENT,
                    kind        TEXT NOT NULL,            -- movie / tvshow / episode
                    title       TEXT NOT NULL,
                    sort_title  TEXT,
                    year        INTEGER,
                    plot        TEXT,
                    rating      REAL,
                    poster      TEXT,
                    fanart      TEXT,
                    thumb       TEXT,
                    file_path   TEXT,                    -- 视频文件路径
                    nfo_path    TEXT,
                    library     TEXT,                    -- 所属媒体库根目录
                    genres      TEXT,                    -- 逗号分隔
                    season      INTEGER,
                    episode     INTEGER,
                    parent_id   INTEGER,                 -- 剧集 -> tvshow
                    runtime     TEXT,                    -- 时长 02:07:55
                    country     TEXT,                    -- 国家/地区
                    studio      TEXT,                    -- 制片/发行
                    file_size   INTEGER,                 -- 字节
                    quality     TEXT,                    -- 画质徽章: 4K,HDR10,Atmos
                    tmdb_id     TEXT,
                    certification TEXT,                  -- 分级
                    collection  TEXT,                    -- 合集名(<set>)
                    added_date  TEXT,                    -- 入库日期 YYYY-MM-DD
                    premiere    TEXT,                    -- 上映日期 YYYY-MM-DD
                    user_rating REAL,                    -- 用户评分
                    file_mtime  REAL,                    -- 视频文件修改时间(检测变更)
                    favorite    INTEGER DEFAULT 0,
                    play_count  INTEGER DEFAULT 0,
                    last_played REAL,
                    added_time  REAL DEFAULT (strftime('%s','now'))
                );

                -- v2.1.5（推荐 P0-2）：真正的「收藏时间」。
                -- `media.added_time` 是**入库**时间（扫描那一刻），不是用户点星标的时间，
                -- 拿它做画像时间衰减等于「按入库批次衰减」，老库整体被压扁。
                -- 这里只记「点星标那一刻」；历史收藏没有这一行时，读取端回退到 added_time。
                CREATE TABLE IF NOT EXISTS fav_time (
                    media_id    INTEGER PRIMARY KEY,
                    ts          REAL NOT NULL          -- Unix 秒
                );

                CREATE TABLE IF NOT EXISTS people (
                    id          INTEGER PRIMARY KEY AUTOINCREMENT,
                    name        TEXT NOT NULL UNIQUE,
                    role_type   TEXT DEFAULT 'Actor',     -- Actor / Director / Writer
                    thumb       TEXT,
                    bio         TEXT,
                    photo_path  TEXT,
                    alias       TEXT,                     -- 别名 / 爱称（刮削）
                    birthday    TEXT,                     -- 生日 YYYY-MM-DD（刮削）
                    romaji      TEXT,                     -- 罗马音（用于跨站二次检索）
                    source      TEXT,                     -- 最近一次刮削来源
                    source_url  TEXT,
                    scraped_at  TEXT,
                    meta        TEXT                      -- 其它刮削字段(JSON: 身高/尺寸/出身地/事务所…)
                );

                CREATE TABLE IF NOT EXISTS media_people (
                    media_id    INTEGER NOT NULL,
                    person_id   INTEGER NOT NULL,
                    char_role   TEXT,                     -- 饰演角色
                    person_order INTEGER DEFAULT 0,
                    PRIMARY KEY (media_id, person_id)
                );

                -- v1.24.0「智能推荐 → 向量编辑」：手动加权的偏好向量持久化在库里
                -- （settings.json 里也存一份快照，便于随配置一起导出/导入）。
                -- weight>0 加强 / weight<0 软排斥 / weight=0 屏蔽
                CREATE TABLE IF NOT EXISTS vector_overrides (
                    dim     TEXT NOT NULL,                -- tag / actor / director / studio / series
                    key     TEXT NOT NULL,
                    weight  REAL NOT NULL,
                    note    TEXT,
                    updated REAL,
                    PRIMARY KEY (dim, key)
                );

                CREATE INDEX IF NOT EXISTS idx_media_title ON media(title);
                CREATE INDEX IF NOT EXISTS idx_media_kind ON media(kind);
                CREATE INDEX IF NOT EXISTS idx_people_name ON people(name);
                """
            )
            _migrate(conn)
            _ensure_indexes(conn)
            # v2.1.5：收藏时间的一次性迁移 —— 老库的收藏没有 `fav_time` 行，
            # 用 `added_time`（入库时间，比真实收藏时间早但方向正确）兜底补一行。
            # 只在表**完全为空**时做，避免每次启动都扫一遍 media。
            try:
                if not conn.execute("SELECT 1 FROM fav_time LIMIT 1").fetchone():
                    conn.execute(
                        "INSERT OR IGNORE INTO fav_time(media_id, ts) "
                        "SELECT id, COALESCE(added_time, strftime('%s','now')) "
                        "FROM media WHERE favorite=1")
            except Exception:
                pass
            conn.commit()
        finally:
            conn.close()


# 筛选 / 排序 / 关联查询会用到的列。**老库也要补**（CREATE INDEX IF NOT EXISTS 幂等），
# 否则 5 万条规模下每次筛选排序都是全表扫描 —— 这正是「一操作就卡」的主因之一。
_INDEXES = (
    "CREATE INDEX IF NOT EXISTS idx_media_library    ON media(library)",
    "CREATE INDEX IF NOT EXISTS idx_media_favorite   ON media(favorite)",
    "CREATE INDEX IF NOT EXISTS idx_media_year       ON media(year)",
    "CREATE INDEX IF NOT EXISTS idx_media_added_time ON media(added_time)",
    "CREATE INDEX IF NOT EXISTS idx_media_added_date ON media(added_date)",
    "CREATE INDEX IF NOT EXISTS idx_media_premiere   ON media(premiere)",
    "CREATE INDEX IF NOT EXISTS idx_media_rating     ON media(rating)",
    "CREATE INDEX IF NOT EXISTS idx_media_userrating ON media(user_rating)",
    "CREATE INDEX IF NOT EXISTS idx_media_sort_title ON media(sort_title)",
    # v1.26.0（性能基准测试查出来的）：上面这些单列索引**影片墙一条也用不上** ——
    # `search_media` 的排序键永远带附加项（`ORDER BY <expr> <方向>, m.year DESC, m.id ASC`），
    # 而 `sort_title` 索引是 BINARY collation、查询却写 `COLLATE NOCASE`。
    # 结果：每次翻页都 `SCAN m` + `USE TEMP B-TREE FOR ORDER BY`（全表扫 + 全表排序）。
    # 补两条**与 ORDER BY 逐列对齐**的复合索引后，本机实测（4.8 万条）：
    #   名称升序 深翻页 223.5ms → 7.9ms；最近添加 倒序 95.3ms → 0.0ms。
    "CREATE INDEX IF NOT EXISTS idx_wall_title ON media(sort_title COLLATE NOCASE, year DESC, id ASC)",
    "CREATE INDEX IF NOT EXISTS idx_wall_time  ON media(added_time DESC, year DESC, id ASC)",
    # v1.43.6（审计 BUG-01）：上面两条 `idx_wall_*` 其实**从来没被用上** ——
    # 影片墙恒带 `WHERE parent_id IS NULL`，SQLite 规划器宁可走 `idx_media_parent`
    # 再 `USE TEMP B-TREE FOR ORDER BY`，也不选这两条（索引没有 parent_id 前缀）。
    # 实测 5 万条：名称升序 首屏 106ms / OFFSET 30000 **1574ms**；强制
    # `INDEXED BY idx_wall_title` 只要 0.7 / 103ms；最近添加 302 / 744ms → 0.4 / 52ms。
    # ⇒ 复合索引**以 parent_id 打头**，让「过滤 + 排序」一次满足。
    # 只给最常用的排序键建（其余排序仍可走主键/单列索引，代价 ~50ms 可接受）；
    # `sort_title` 给 ASC / DESC 两条：ORDER BY 的次级键是 `year DESC, id ASC`，
    # 正反扫同一条索引满足不了混合方向。
    "CREATE INDEX IF NOT EXISTS idx_wallp_title  ON media(parent_id, sort_title COLLATE NOCASE, year DESC, id ASC)",
    "CREATE INDEX IF NOT EXISTS idx_wallp_title_d ON media(parent_id, sort_title COLLATE NOCASE DESC, year DESC, id ASC)",
    "CREATE INDEX IF NOT EXISTS idx_wallp_time   ON media(parent_id, added_time DESC, year DESC, id ASC)",
    "CREATE INDEX IF NOT EXISTS idx_wallp_rating ON media(parent_id, rating DESC, year DESC, id ASC)",
    "CREATE INDEX IF NOT EXISTS idx_wallp_urating ON media(parent_id, user_rating DESC, year DESC, id ASC)",
    "CREATE INDEX IF NOT EXISTS idx_wallp_play   ON media(parent_id, play_count DESC, year DESC, id ASC)",
    "CREATE INDEX IF NOT EXISTS idx_wallp_size   ON media(parent_id, file_size DESC, year DESC, id ASC)",
    # v2.1.4（全量压测查出的**真缺陷**）：上面这批只覆盖了一半排序键、且只覆盖一个方向。
    # 压测（5 万条、`top_only=True`）实测：
    #   · 完全没有对齐索引的 kind / premiere / year / favorite / runtime / last_played：
    #     首屏 12~23ms、翻到 2 万条 20~42ms —— 每次都 `SCAN m` + `TEMP B-TREE`；
    #   · rating / user_rating / file_size / play_count / added_time 的 **ASC 方向**
    #     同样如此（`idx_wallp_rating` 等是 `<列> DESC, year DESC` 混合方向，
    #     正序扫不出来，反扫也满足不了 ORDER BY 的混合方向）。
    # 补 11 条 ASC 对齐索引后（同一副本库 A/B）：首屏 12~23ms → **0.03~0.04ms**，
    # 深翻页 20~42ms → **0.33~0.53ms**；整库体积 191.2 → 199.3 MB（+4.3%），
    # 2000 条 INSERT 94ms（一次性可忽略）。
    # 为什么只补 ASC 不补双向：UI 默认 `wall_prefs.asc = True`，DESC 是用户点箭头才切，
    # 实测 DESC 侧仍残留 20ms 级（不是 200ms 级），补全要再翻一倍索引体积，不值。
    "CREATE INDEX IF NOT EXISTS idx_wallp_kind   ON media(parent_id, kind ASC, year DESC, id ASC)",
    "CREATE INDEX IF NOT EXISTS idx_wallp_prem   ON media(parent_id, premiere ASC, year DESC, id ASC)",
    "CREATE INDEX IF NOT EXISTS idx_wallp_year   ON media(parent_id, year ASC, year DESC, id ASC)",
    "CREATE INDEX IF NOT EXISTS idx_wallp_fav    ON media(parent_id, favorite ASC, year DESC, id ASC)",
    "CREATE INDEX IF NOT EXISTS idx_wallp_last   ON media(parent_id, last_played ASC, year DESC, id ASC)",
    "CREATE INDEX IF NOT EXISTS idx_wallp_time_a ON media(parent_id, added_time ASC, year DESC, id ASC)",
    "CREATE INDEX IF NOT EXISTS idx_wallp_rtg_a  ON media(parent_id, rating ASC, year DESC, id ASC)",
    "CREATE INDEX IF NOT EXISTS idx_wallp_urt_a  ON media(parent_id, user_rating ASC, year DESC, id ASC)",
    "CREATE INDEX IF NOT EXISTS idx_wallp_play_a ON media(parent_id, play_count ASC, year DESC, id ASC)",
    "CREATE INDEX IF NOT EXISTS idx_wallp_size_a ON media(parent_id, file_size ASC, year DESC, id ASC)",
    # 「时长」排序是**表达式**（runtime 存的是 'HH:MM:SS' 文本），普通索引帮不上，
    # 只能建表达式索引。SQLite 的索引表达式里**不能带表别名 `m.`**，所以这里去掉前缀。
    "CREATE INDEX IF NOT EXISTS idx_wallp_rt     ON media(parent_id, "
    "(CAST(substr(IFNULL(runtime,''),1,2) AS INTEGER)*3600"
    " + CAST(substr(IFNULL(runtime,''),4,2) AS INTEGER)*60"
    " + CAST(substr(IFNULL(runtime,''),7,2) AS INTEGER)) ASC, year DESC, id ASC)",
    # 反向再补 6 条：ASC 索引**反扫满足不了** `ORDER BY <列> DESC, year DESC, id ASC`
    # 这种混合方向（反扫得到的是 `<列> DESC, year ASC, id DESC`），规划器于是退回
    # 全表扫 + TEMP B-TREE。实测 DESC 侧首屏 20~35ms、深尾 288~402ms；
    # 补完各 6 条后应降到 2ms 量级（rating/user_rating/file_size/play_count/added_time
    # 的 DESC 版本来就有 `idx_wallp_*`，不必重复）。
    "CREATE INDEX IF NOT EXISTS idx_wallp_kind_d ON media(parent_id, kind DESC, year DESC, id ASC)",
    "CREATE INDEX IF NOT EXISTS idx_wallp_prem_d ON media(parent_id, premiere DESC, year DESC, id ASC)",
    "CREATE INDEX IF NOT EXISTS idx_wallp_year_d ON media(parent_id, year DESC, year DESC, id ASC)",
    "CREATE INDEX IF NOT EXISTS idx_wallp_fav_d  ON media(parent_id, favorite DESC, year DESC, id ASC)",
    "CREATE INDEX IF NOT EXISTS idx_wallp_last_d ON media(parent_id, last_played DESC, year DESC, id ASC)",
    "CREATE INDEX IF NOT EXISTS idx_wallp_rt_d   ON media(parent_id, "
    "(CAST(substr(IFNULL(runtime,''),1,2) AS INTEGER)*3600"
    " + CAST(substr(IFNULL(runtime,''),4,2) AS INTEGER)*60"
    " + CAST(substr(IFNULL(runtime,''),7,2) AS INTEGER)) DESC, year DESC, id ASC)",
    "CREATE INDEX IF NOT EXISTS idx_media_path       ON media(file_path)",
    "CREATE INDEX IF NOT EXISTS idx_media_collection ON media(collection)",
    "CREATE INDEX IF NOT EXISTS idx_media_lib_kind   ON media(library, kind)",
    # v1.15.0：分片（选集）子记录按 parent_id 回查；影片墙又靠 parent_id IS NULL 过滤
    "CREATE INDEX IF NOT EXISTS idx_media_parent     ON media(parent_id)",
    "CREATE INDEX IF NOT EXISTS idx_mp_media         ON media_people(media_id)",
    "CREATE INDEX IF NOT EXISTS idx_mp_person        ON media_people(person_id)",
    "CREATE INDEX IF NOT EXISTS idx_people_role      ON people(role_type)",
    "CREATE INDEX IF NOT EXISTS idx_people_role_pin  ON people(role_type, pinned DESC, works DESC, name COLLATE NOCASE)",
)


#: v1.45.3（审计 BUG-02）：people.works / last_year 由触发器维护 ——
#: 影视关联增删、合并人物都会自动更新，不需要在每个写路径里手动改（漏一处就脏）。
_PEOPLE_TRIGGERS = [
    """CREATE TRIGGER IF NOT EXISTS trg_mp_ins AFTER INSERT ON media_people
       BEGIN
         UPDATE people SET works = COALESCE(works, 0) + 1 WHERE id = NEW.person_id;
         UPDATE people SET last_year = MAX(COALESCE(last_year, 0),
                  COALESCE((SELECT year FROM media WHERE id = NEW.media_id), 0))
          WHERE id = NEW.person_id;
       END""",
    """CREATE TRIGGER IF NOT EXISTS trg_mp_del AFTER DELETE ON media_people
       BEGIN
         UPDATE people SET works = MAX(COALESCE(works, 1) - 1, 0) WHERE id = OLD.person_id;
         UPDATE people SET last_year = (SELECT MAX(m.year) FROM media m
                  JOIN media_people mp ON mp.media_id = m.id
                  WHERE mp.person_id = OLD.person_id)
          WHERE id = OLD.person_id;
       END""",
]


def _ensure_indexes(conn) -> None:
    """幂等建索引；**有新索引落地时补一次 ANALYZE**（v1.43.6）。

    为什么必须 ANALYZE：SQLite 的规划器按 `sqlite_stat1` 的估计值选索引。
    老库的统计是「没有 parent_id 前缀索引」时留下的，新索引建好后估计值仍失真，
    实测会出现「索引已存在但规划器还是走 TEMP B-TREE」。建完立刻重算，规划器
    才会换到新索引上。ANALYZE 只在**首次升级**那一次跑（之后索引都在，created 为空）。
    """
    try:
        have = {r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='index'")}
    except sqlite3.Error:
        have = set()
    created = []
    for sql in _INDEXES:
        name = ""
        try:
            name = sql.split("CREATE INDEX IF NOT EXISTS ", 1)[1].split(" ", 1)[0]
        except Exception:
            name = ""
        try:
            conn.execute(sql)
        except sqlite3.Error:
            continue
        if name and name not in have:
            created.append(name)
    for sql in _PEOPLE_TRIGGERS:
        try:
            conn.execute(sql)
        except sqlite3.Error:
            pass
    if created:
        try:
            conn.execute("ANALYZE")
        except sqlite3.Error:
            pass


# 老库补列：列名 -> 列定义
_MEDIA_NEW_COLS = {
    "runtime": "TEXT", "country": "TEXT", "studio": "TEXT",
    "file_size": "INTEGER", "quality": "TEXT", "tmdb_id": "TEXT",
    "certification": "TEXT", "added_date": "TEXT", "collection": "TEXT",
    "favorite": "INTEGER DEFAULT 0", "play_count": "INTEGER DEFAULT 0",
    "last_played": "REAL",
    "premiere": "TEXT", "user_rating": "REAL", "file_mtime": "REAL",
    # v1.46.9（反馈 3）：详情页标签行 —— 逗号分隔多值（对应 nfo 的多个 `<tag>`）。
    # 与 `genres`（类型）分开存：标签是用户自己打的，扫描/刮削不会覆盖。
    "tags": "TEXT",
}

# 老库 people 表补列
_PEOPLE_NEW_COLS = {
    "alias": "TEXT", "birthday": "TEXT", "romaji": "TEXT",
    "source": "TEXT", "source_url": "TEXT", "scraped_at": "TEXT", "meta": "TEXT",
    # v1.10.0：演员库卡片化所需的「状态 / 收藏 / 置顶」
    "status": "TEXT", "favorite": "INTEGER DEFAULT 0", "pinned": "INTEGER DEFAULT 0",
    # v1.45.3（审计 BUG-02）：作品数 / 最近年份**冗余成列**，由触发器维护 ——
    # 原来它们由 JOIN+GROUP BY 现算，导致演员库首屏 420~470ms（排序必须全量算）。
    "works": "INTEGER DEFAULT 0", "last_year": "INTEGER",
    # v1.45.4（需求 2）：性别（female / male / 空 = 未知）；由刮削写入，也可手动改
    "gender": "TEXT",
}


def _migrate(conn: sqlite3.Connection) -> None:
    existing = {r["name"] for r in conn.execute("PRAGMA table_info(media)").fetchall()}
    for col, decl in _MEDIA_NEW_COLS.items():
        if col not in existing:
            conn.execute(f"ALTER TABLE media ADD COLUMN {col} {decl}")
    ppl = {r["name"] for r in conn.execute("PRAGMA table_info(people)").fetchall()}
    _added = []
    for col, decl in _PEOPLE_NEW_COLS.items():
        if col not in ppl:
            conn.execute(f"ALTER TABLE people ADD COLUMN {col} {decl}")
            _added.append(col)
    # v1.45.4（需求 2）：**一次性**回填性别 —— avbase / minnano / gfriends 三个源
    # 本身就是「女优 / 女演员」库，来自它们的 Actor 记录可以安全认定为 female；
    # 其余（维基、手工建的、导演）保持空 = 未知，等刮削或手动设置。
    # 用 `PRAGMA user_version` 做标记，保证只跑一次（用户手动改成"未知"不会被反复覆盖）。
    try:
        _uv = conn.execute("PRAGMA user_version").fetchone()[0]
    except sqlite3.Error:
        _uv = 0
    if _uv < 1454:
        try:
            conn.execute("UPDATE people SET gender='female' WHERE IFNULL(gender,'')='' "
                         "AND role_type='Actor' AND source IN ('avbase','minnano','gfriends')")
            conn.execute("PRAGMA user_version=1454")
        except sqlite3.Error:
            pass
    if "works" in _added:
        conn.execute("UPDATE people SET works=(SELECT COUNT(*) FROM media_people mp "
                     "WHERE mp.person_id=people.id)")
    if "last_year" in _added:
        conn.execute("UPDATE people SET last_year=(SELECT MAX(m.year) FROM media_people mp "
                     "JOIN media m ON m.id=mp.media_id WHERE mp.person_id=people.id)")
    # v2.0.11（用户反馈 1）：**一次性**按「一部片算一部」重算 works。
    # 老库里 works 的口径是「一条 media_people = 一部作品」，而多碟分集（cd1/cd2…）
    # 每个分片都单独链过演员 → 同一部片被算成 2 部；`group_cd_sets` 事后改写
    # parent_id 时也不会回头修正这个冗余列。升级后首启（不需要用户重扫）修一次。
    if _uv < 2011:
        try:
            _recount_people_works(conn)
            conn.execute("PRAGMA user_version=2011")
        except sqlite3.Error:
            pass


def upsert_person(name: str, role_type: str = "Actor", thumb: Optional[str] = None) -> int:
    with _LOCK:
        conn = get_conn()
        try:
            row = conn.execute("SELECT id FROM people WHERE name=?", (name,)).fetchone()
            if row:
                pid = row["id"]
                if thumb and not row.get("thumb"):
                    conn.execute("UPDATE people SET thumb=? WHERE id=?", (thumb, pid))
                conn.commit()
                return pid
            cur = conn.execute(
                "INSERT INTO people(name, role_type, thumb) VALUES(?,?,?)",
                (name, role_type, thumb),
            )
            conn.commit()
            return cur.lastrowid
        finally:
            conn.close()


def link_media_person(media_id: int, person_id: int, char_role: str, order: int) -> None:
    with _LOCK:
        conn = get_conn()
        try:
            conn.execute(
                "INSERT OR REPLACE INTO media_people(media_id, person_id, char_role, person_order) "
                "VALUES(?,?,?,?)",
                (media_id, person_id, char_role, order),
            )
            conn.commit()
        finally:
            conn.close()


def unlink_media_person(media_id: int, person_id: int) -> int:
    """解除「某部影片 ↔ 某个人」的关联（v2.0.6 反馈 3：演职人员头像上的「×」）。

    **只删 `media_people` 这一行**，不动 `people` 表 —— 那个人还在演员库里，
    别的作品照样能看到他；这里只是「这部片子里没有他」。
    `works` 计数由 `trg_mp_del` 触发器自动回算，不用手工维护。
    返回删掉的行数（0 = 本来就没有这个关联）。
    """
    with _LOCK:
        conn = get_conn()
        try:
            cur = conn.execute("DELETE FROM media_people WHERE media_id=? AND person_id=?",
                               (int(media_id), int(person_id)))
            conn.commit()
            return cur.rowcount or 0
        finally:
            conn.close()


def insert_media(**fields) -> int:
    with _LOCK:
        conn = get_conn()
        try:
            cols = list(fields.keys())
            ph = ",".join("?" for _ in cols)
            sql = f"INSERT INTO media({','.join(cols)}) VALUES({ph})"
            cur = conn.execute(sql, [fields[c] for c in cols])
            conn.commit()
            return cur.lastrowid
        finally:
            conn.close()


def clear_media() -> None:
    with _LOCK:
        conn = get_conn()
        try:
            conn.execute("DELETE FROM media")
            conn.execute("DELETE FROM media_people")
            # v2.0.11：people.works 必须一起归零 —— 触发器只在删 media_people 时
            # 逐行 -1，删整表还是同一套 ±1，历史脏数据（多碟分集曾经被多计）会留在列里。
            _recount_people_works(conn)
            conn.commit()
        finally:
            conn.close()


# ---------- 影片墙 / 列表的筛选与排序（v1.14.0） ----------
# 排序字段白名单：**只允许这些键**，绝不把用户输入拼进 SQL。
# 参考 Emby 的排序菜单：名称 / 类型 / 添加时间 / 上映日期 / 评分（+ 升降序）。
_RUNTIME_MIN = ("CAST(substr(IFNULL(m.runtime,''),1,2) AS INTEGER)*60"
                " + CAST(substr(IFNULL(m.runtime,''),4,2) AS INTEGER)")
_RUNTIME_SEC = ("CAST(substr(IFNULL(m.runtime,''),1,2) AS INTEGER)*3600"
                " + CAST(substr(IFNULL(m.runtime,''),4,2) AS INTEGER)*60"
                " + CAST(substr(IFNULL(m.runtime,''),7,2) AS INTEGER)")

MEDIA_SORTS = [
    ("sort_title",  "名称",     "m.sort_title COLLATE NOCASE"),
    ("kind",        "类型",     "m.kind"),
    ("added_time",  "添加时间", "m.added_time"),
    ("premiere",    "上映日期", "m.premiere"),
    ("year",        "年份",     "m.year"),
    ("rating",      "评分",     "m.rating"),
    ("user_rating", "用户评分", "m.user_rating"),
    ("favorite",    "收藏",     "m.favorite"),
    ("runtime",     "时长",     _RUNTIME_SEC),
    ("file_size",   "文件大小", "m.file_size"),
    ("play_count",  "观看次数", "m.play_count"),
    ("last_played", "最近播放", "m.last_played"),
    ("random",      "随机",     "RANDOM()"),   # v1.16.0：真实 ORDER BY 由 search_media 特殊处理
]
_SORT_EXPR = {k: e for k, _l, e in MEDIA_SORTS}

# 画质筛选：按 quality 字段里的徽章子串匹配
QUALITY_FILTERS = [("4K", "4K"), ("1080P", "1080P"), ("720P", "720P"),
                   ("HDR10", "HDR10"), ("杜比视界", "杜比视界"), ("Atmos", "Atmos")]

# 多维筛选面板（v1.16.0）用的固定选项：风格 / 地区。
# 「其他」＝排除以上全部已知值后剩下的（genres/country 里都不含任何一个）。
GENRE_FACETS = ["剧情", "喜剧", "动作", "爱情", "犯罪", "悬疑", "战争", "科幻", "动画",
                "恐怖", "家庭", "冒险", "奇幻", "历史", "纪录", "音乐", "西部"]
COUNTRY_FACETS = ["中国大陆", "中国香港", "中国台湾", "美国", "英国", "法国", "德国",
                  "意大利", "西班牙", "葡萄牙", "韩国", "日本", "印度", "泰国"]

# v1.16.0「随机」排序 —— 关键点：**不能用 `ORDER BY RANDOM()` 直接分页**。
# 那样每翻一页都会重新随机，页面之间会重复/漏项（LazyGrid 是按 offset/limit 增量取的）。
# 这里改用一个「会话种子」做伪随机置换：((id * 大质数 + 种子) % 质数)，
# 同一会话内排序稳定（分页正确），点「刷新一下」换种子即重新洗牌。
_RANDOM_SEED = random.randint(1, 2147483646)
_RANDOM_MUL = 2654435761
_RANDOM_MOD = 2147483647


def reshuffle() -> int:
    """换一个随机种子 → 同一筛选条件下重新洗牌（不改数据、不改排序键）。"""
    global _RANDOM_SEED
    _RANDOM_SEED = random.randint(1, _RANDOM_MOD - 1)
    return _RANDOM_SEED


def _like_escape(s: str) -> str:
    """把用户目录路径转成安全的 LIKE 前缀（转义 % _ \\ 并追加 %）。"""
    s = (s or "").replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return s + "%"


def _media_where(keyword: str = "", kind: Optional[str] = None, genre: Optional[str] = None,
                 person: Optional[str] = None, country: Optional[str] = None,
                 certification: Optional[str] = None, collection: Optional[str] = None,
                 library: Optional[str] = None, favorite=None,
                 min_user_rating=None, has_user_rating=None,
                 year_from=None, year_to=None, quality=None, library_in=None,
                 top_only=None, ident=None, progress=None,
                 genre_other=None, country_other=None, has_collection=None,
                 path_prefix=None):
    """把筛选条件翻译成 (WHERE 片段, 参数表)。search_media / count_media 共用，保证口径一致。"""
    clauses, params = [], []
    if kind:
        clauses.append("m.kind=?")
        params.append(kind)
    # v1.15.0：`top_only=True` 只取「顶层条目」，把分片子记录（cd1/cd2… 与剧集分集）挡在影片墙外。
    # 子记录只能从所属影片的「选集」里进入，不再各自占一张海报位。
    if top_only:
        clauses.append("m.parent_id IS NULL")
    # v1.16.0：多维筛选面板新增的维度
    if ident == "nfo":
        clauses.append("IFNULL(m.nfo_path,'')<>''")
    elif ident == "tmdb":
        clauses.append("IFNULL(m.tmdb_id,'')<>''")
    elif ident == "smart":      # 无 nfo，但靠文件名/本地图片识别出了年份或画质
        clauses.append("IFNULL(m.nfo_path,'')='' AND (IFNULL(m.year,'')<>'' "
                       "OR IFNULL(m.quality,'')<>'')")
    elif ident == "none":       # 既无 nfo，也没识别出年份/画质 → 基本空壳
        clauses.append("IFNULL(m.nfo_path,'')='' AND IFNULL(m.year,'')='' "
                       "AND IFNULL(m.quality,'')=''")
    if progress == "unwatched":
        clauses.append("IFNULL(m.play_count,0)=0")
    elif progress == "watched":
        clauses.append("IFNULL(m.play_count,0)>0")
    if has_collection is True:
        clauses.append("IFNULL(m.collection,'')<>''")
    elif has_collection is False:
        clauses.append("IFNULL(m.collection,'')=''")
    if genre:
        clauses.append("m.genres LIKE ?")
        params.append(f"%{genre}%")
    elif genre_other:      # 「其他」＝不含任一已知风格
        if GENRE_FACETS:
            clauses.append("(" + " AND ".join("IFNULL(m.genres,'') NOT LIKE ?"
                                              for _ in GENRE_FACETS) + ")")
            params.extend(f"%{g}%" for g in GENRE_FACETS)
    if country:
        clauses.append("m.country LIKE ?")
        params.append(f"%{country}%")
    elif country_other:    # 「其他」＝不含任一已知地区
        if COUNTRY_FACETS:
            clauses.append("(" + " AND ".join("IFNULL(m.country,'') NOT LIKE ?"
                                              for _ in COUNTRY_FACETS) + ")")
            params.extend(f"%{c}%" for c in COUNTRY_FACETS)
    if certification:
        clauses.append("m.certification LIKE ?")
        params.append(f"%{certification}%")
    if collection:
        clauses.append("m.collection=?")
        params.append(collection)
    if library:
        clauses.append("m.library=?")
        params.append(library)
    if library_in:
        names = [x for x in library_in if x]
        if names:
            clauses.append("m.library IN (%s)" % ",".join("?" * len(names)))
            params.extend(names)
    # v1.17.0：按「目录前缀」筛选（文件夹页点目录卡片进入该目录的影片墙）。
    # 坑：设置里的路径用正斜杠（X:/【01】Jav精选），而索引里的 file_path 用反斜杠
    # （Y:\【02】Jav严选\...）。所以两种分隔符各给一条 LIKE（都是「列 LIKE 常量前缀」，
    # 走得到 file_path 索引；不要用 REPLACE(列,…) 那样会造成全表扫描）。
    if path_prefix:
        base = str(path_prefix).rstrip("/\\")
        variants = [_like_escape(base.replace("/", sep).replace("\\", sep)) for sep in ("\\", "/")]
        clauses.append("(" + " OR ".join("m.file_path LIKE ? ESCAPE '\\'" for _ in variants) + ")")
        params.extend(variants)
    if favorite is True:
        clauses.append("IFNULL(m.favorite,0)=1")
    elif favorite is False:
        clauses.append("IFNULL(m.favorite,0)=0")
    if has_user_rating is True:
        clauses.append("m.user_rating IS NOT NULL")
    elif has_user_rating is False:
        clauses.append("m.user_rating IS NULL")
    if min_user_rating is not None:
        clauses.append("m.user_rating IS NOT NULL AND m.user_rating>=?")
        params.append(float(min_user_rating))
    if year_from is not None:
        clauses.append("m.year IS NOT NULL AND m.year>=?")
        params.append(int(year_from))
    if year_to is not None:
        clauses.append("m.year IS NOT NULL AND m.year<=?")
        params.append(int(year_to))
    if quality:
        clauses.append("m.quality LIKE ?")
        params.append(f"%{quality}%")
    if person:
        clauses.append(
            "m.id IN (SELECT mp.media_id FROM media_people mp "
            "JOIN people p ON p.id=mp.person_id WHERE p.name LIKE ?)"
        )
        params.append(f"%{person}%")
    if keyword:
        # v2.0.2（反馈 4）：关键词也搜**标签**（media.tags 是逗号串，见 set_media_tags）。
        # 顶栏搜索框的提示语写了「片名 / 类型 / 演员」，但标签一直是搜不到的。
        # 注意：`_media_where` 被 search_media / count_media **共用**，改这里两边一起生效，
        # 参数顺序必须与占位符顺序一致（title → plot → tags）。
        #
        # v2.1.5（P1-3）：建过全文索引就走 FTS5（实测 240ms → 1.3ms，185 倍）。
        # 三个前提缺一不可，任一不满足就退回 LIKE：
        #   ① 索引表存在且非空（用户没点「构建」就用 LIKE，零风险）；
        #   ② 关键词 ≥3 字符 —— trigram 分词按 3 字一组切，2 字查不出东西；
        #   ③ 索引与库「大致同步」（见 `fts_fresh()`），否则宁可慢也不能漏结果。
        if len(keyword) >= 3 and fts_fresh():
            clauses.append("m.id IN (SELECT rowid FROM media_fts "
                           "WHERE media_fts MATCH ?)")
            params.append(_fts_query(keyword))
        else:
            clauses.append("(m.title LIKE ? OR m.plot LIKE ? OR IFNULL(m.tags,'') LIKE ?)")
            params.append(f"%{keyword}%")
            params.append(f"%{keyword}%")
            params.append(f"%{keyword}%")
    return ((" WHERE " + " AND ".join(clauses)) if clauses else ""), params


# ---------------------------------------------------------------- 全文索引（v2.1.5 P1-3）
# 压测结论（真机 5 万片，`パンスト` 这类两三个假名的词）：
#   LIKE 全表 240ms；FTS5 trigram 索引 1.3ms（**185 倍**）。
# 为什么必须索引 **title + plot + tags 三列**：
#   只索引 title+tags 时体积只 +30.7MB，但会**漏命中**（2000 vs LIKE 的 2339 条）——
#   「搜索少结果」比「搜索慢」严重得多，所以宁可 +132MB。
# 为什么默认**不建**：索引是纯派生数据，建一次要 12.7 秒、132MB；不建则完全退回
#   LIKE（行为与上一版一致）。入口在「工具 → 服务管理 → 全文索引」。
_FTS_OK = None          # None=没探测过 / True / False
_FTS_ROWS = {"n": -1}


def fts_supported() -> bool:
    """当前 SQLite 是否支持 FTS5 + trigram（打包版也要真探测，不能假设）。"""
    global _FTS_OK
    if _FTS_OK is not None:
        return _FTS_OK
    try:
        conn = get_conn()
        try:
            conn.execute("CREATE VIRTUAL TABLE IF NOT EXISTS _fts_probe "
                         "USING fts5(x, tokenize='trigram')")
            conn.execute("DROP TABLE _fts_probe")
            _FTS_OK = True
        finally:
            conn.close()
    except Exception:
        _FTS_OK = False
    return _FTS_OK


def fts_rows() -> int:
    """索引里有多少行；表不存在 → 0。**带缓存** —— `fts_fresh()` 会随每次搜索调用，
    而 `COUNT(*) FROM media_fts` 在 FTS5 上要扫一遍索引（实测 8~15ms），
    放进「写纪元感知」的派生缓存里，扫描/收藏一改就自动失效。"""
    hit = _cache_get(("fts_rows",))
    if hit is not None:
        return int(hit)
    try:
        conn = get_conn()
        try:
            n = int(conn.execute("SELECT COUNT(*) FROM media_fts").fetchone()[0])
        finally:
            conn.close()
        return int(_cache_put(("fts_rows",), n))
    except Exception:
        return 0


def fts_fresh(slack=0.02) -> bool:
    """索引与 media 是否「大致同步」。

    扫描新片后索引会落后；落后超过 2% 就一律退回 LIKE —— 宁可慢 240ms，
    也不能在用户刚扫完 3000 部新片时搜不到它们。
    """
    n = fts_rows()
    if n <= 0:
        return False
    try:
        conn = get_conn()
        try:
            total = int(conn.execute(
                "SELECT COUNT(*) FROM media WHERE parent_id IS NULL").fetchone()[0])
        finally:
            conn.close()
    except Exception:
        return False
    if total <= 0:
        return False
    return (total - n) <= max(1, int(total * slack)) and n <= total * 1.10


def fts_stats() -> dict:
    """{supported, rows, fresh, bytes, total}。设置页展示用。"""
    total = 0
    try:
        conn = get_conn()
        try:
            total = int(conn.execute(
                "SELECT COUNT(*) FROM media WHERE parent_id IS NULL").fetchone()[0])
        finally:
            conn.close()
    except Exception:
        pass
    return {"supported": fts_supported(), "rows": fts_rows(),
            "fresh": fts_fresh(), "total": total}


def _fts_query(keyword: str) -> str:
    """关键词 → MATCH 表达式。用**短语**（双引号）包起来，避免 `-` / `*` 被当语法。"""
    k = str(keyword or "").replace('"', '""')
    return '"%s"' % k


def build_fts(progress=None, cancel=None) -> int:
    """重建全文索引，返回索引行数。已存在则先删后建（实测 12.7 秒 / +132MB）。"""
    if not fts_supported():
        return 0
    with _LOCK:
        conn = get_conn()
        try:
            conn.execute("DROP TABLE IF EXISTS media_fts")
            # 用**外部内容表**（content='media'）：索引里只存 token，正文仍从 media 读，
            # 省掉一份重复的 title/plot/tags 文本。代价是增量更新必须给全旧值，
            # 所以这里只做「整表重建」，不做触发器增量（扫描时不会被拖慢）。
            conn.execute("CREATE VIRTUAL TABLE media_fts USING fts5("
                         "title, plot, tags, content='media', content_rowid='id', "
                         "tokenize='trigram')")
            total = int(conn.execute(
                "SELECT COUNT(*) FROM media WHERE parent_id IS NULL").fetchone()[0])
            conn.execute("INSERT INTO media_fts(rowid, title, plot, tags) "
                         "SELECT id, IFNULL(title,''), IFNULL(plot,''), IFNULL(tags,'') "
                         "FROM media WHERE parent_id IS NULL")
            if progress is not None:
                try:
                    progress(total, total)
                except Exception:
                    pass
            conn.commit()
            try:
                conn.execute("INSERT INTO media_fts(media_fts) VALUES('optimize')")
                conn.commit()
            except Exception:
                pass
            _FTS_ROWS["n"] = -1
            _CACHE.pop(("fts_rows",), None)      # DROP/CREATE 不推进写纪元 → 手动作废
            return fts_rows()
        except Exception:
            try:
                conn.rollback()
            except Exception:
                pass
            return 0
        finally:
            conn.close()


def drop_fts() -> None:
    """删除全文索引（数据库体积立刻回落）。"""
    with _LOCK:
        conn = get_conn()
        try:
            conn.execute("DROP TABLE IF EXISTS media_fts")
            conn.commit()
        except Exception:
            pass
        finally:
            conn.close()
    _FTS_ROWS["n"] = -1
    _CACHE.pop(("fts_rows",), None)


_MEDIA_COLS = None


def _select_cols(light: bool = False) -> str:
    """列投影。`light=True` 时不取 plot（列表用不到的大文本字段）。

    v1.14.0：列表页 5 万条时，plot 是最大的文本列，一次全读进来要多占几百 MB 内存，
    而列表根本不显示它 —— 详情面板需要时按 id 单行取回即可。
    """
    global _MEDIA_COLS
    if _MEDIA_COLS is None:
        with _LOCK:
            conn = get_conn()
            try:
                _MEDIA_COLS = [r["name"] for r in
                               conn.execute("PRAGMA table_info(media)").fetchall()]
            except sqlite3.Error:
                _MEDIA_COLS = []
            finally:
                conn.close()
    cols = list(_MEDIA_COLS or [])
    if not cols:
        return "m.*"
    if light:
        cols = [c for c in cols if c != "plot"]
    return ", ".join("m." + c for c in cols)


def search_media(keyword: str = "", kind: Optional[str] = None, genre: Optional[str] = None,
                 person: Optional[str] = None, country: Optional[str] = None,
                 certification: Optional[str] = None, collection: Optional[str] = None,
                 library: Optional[str] = None, limit: int = 500, offset: int = 0,
                 sort: str = "sort_title", asc: bool = True, light: bool = False, **filters):
    """查询影片。

    v1.14.0：新增 `offset`（分页）/ `sort`+`asc`（排序）/ `light`（不取 plot 大字段）/
    更多筛选（见 `_media_where`）。排序只接受白名单键，未知名回落到名称升序 ——
    既防 SQL 注入，也避免拼字符串出错。
    """
    where, params = _media_where(keyword, kind, genre, person, country, certification,
                                 collection, library, **filters)
    if sort == "random":
        # 用会话种子做伪随机置换：分页稳定（同一批内不重复），reshuffle() 换种子即洗牌。
        #
        # ★ v2.2.0（反馈 1·「全部和媒体库的预渲染内容高度一致，两者应该独立」）：
        #   原来置换表达式直接吃全局 `_RANDOM_SEED` —— 它是 **id 的确定性全序**，
        #   与 WHERE 无关。于是「全部」和某个媒体库排在**同一把尺子**上：只要该库
        #   占全库的比例高，两页取前 N 条就必然高度重合（本机实测 Javlibrary
        #   48950 / 全部 49912 = 98%，前 24 条 **24/24 完全相同**，用户截图里
        #   两页卡片一模一样就是这个）。
        #   修法：种子按 **筛选签名**（WHERE + 参数）派生 —— 每个筛选组合有自己的
        #   置换，同一组合内依旧稳定分页，`reshuffle()` 换的是基础种子、仍然
        #   一次换掉所有页面。
        #   ⚠ 不能用内置 `hash()`：`str` 的 hash 每个进程随机化，重启就换序。
        try:
            _sig = "%s|%r" % (where, [str(p) for p in params])
            _seed = (int(_RANDOM_SEED) * 2654435761
                     + zlib.crc32(_sig.encode("utf-8"))) % _RANDOM_MOD
        except Exception:
            _seed = _RANDOM_SEED
        expr = f"((m.id * {_RANDOM_MUL} + {_seed}) % {_RANDOM_MOD})"
        direction = "ASC"
    else:
        expr = _SORT_EXPR.get(sort) or _SORT_EXPR["sort_title"]
        direction = "ASC" if asc else "DESC"
    sql = ("SELECT " + _select_cols(light) + " FROM media m" + where +
           f" ORDER BY {expr} {direction}, m.year DESC, m.id ASC LIMIT ? OFFSET ?")
    params = params + [int(limit), int(offset)]
    with _LOCK:
        conn = get_conn()
        try:
            return [dict(r) for r in conn.execute(sql, params).fetchall()]
        finally:
            conn.close()


def count_media(keyword: str = "", kind: Optional[str] = None, genre: Optional[str] = None,
                person: Optional[str] = None, country: Optional[str] = None,
                certification: Optional[str] = None, collection: Optional[str] = None,
                library: Optional[str] = None, **filters) -> int:
    """同筛选口径下的总数（用于「共 N 部」与加载进度）。"""
    where, params = _media_where(keyword, kind, genre, person, country, certification,
                                 collection, library, **filters)
    with _LOCK:
        conn = get_conn()
        try:
            r = conn.execute("SELECT COUNT(*) c FROM media m" + where, params).fetchone()
            return r["c"] if r else 0
        finally:
            conn.close()


def library_counts() -> dict:
    """一次取出「每个媒体库有多少影片」—— 侧边栏与页面标题要显示总数，不能逐个 COUNT。

    v1.15.0：只数**顶层条目**（`parent_id IS NULL`）。否则侧边栏写着 1410，影片墙按
    顶层过滤只显示 312，两边数字对不上（用户一眼就能看出来）。
    """
    with _LOCK:
        conn = get_conn()
        try:
            rows = conn.execute(
                "SELECT library, COUNT(*) c FROM media "
                "WHERE library IS NOT NULL AND library<>'' AND parent_id IS NULL "
                "GROUP BY library"
            ).fetchall()
            return {r["library"]: r["c"] for r in rows}
        finally:
            conn.close()


def libraries():
    with _LOCK:
        conn = get_conn()
        try:
            return [r["library"] for r in conn.execute(
                "SELECT DISTINCT library FROM media WHERE library IS NOT NULL ORDER BY library"
            ).fetchall()]
        finally:
            conn.close()


def folder_stats(paths, sample: int = 2) -> dict:
    """文件夹页用（v1.17.0）：每个配置目录的影片数 + 代表海报。

    返回 {目录路径: {"count": n, "posters": [海报/缩略图路径, ...]}}。
    只数**顶层条目**（与影片墙口径一致），并按 sort_title 取前 sample 张海报做拼贴封面。

    v2.1.4：结果缓存。实测 16 条路径一次 250ms（单条 15ms），而文件夹页**每次切回来
    都会重建页面**，等于每点一次侧栏就白扫 16 遍全表 LIKE。目录结构只在扫描后变
    （会 bump 写纪元），另加 300s TTL 兜底「只删了空目录」这种不改 media 表的情况。
    """
    key = ("folder_stats", tuple(paths or ()), int(sample))
    hit = _cache_get(key)
    if hit is not None:
        return dict(hit)          # 浅拷贝：调用方别想改到缓存本体
    out = {}
    with _LOCK:
        conn = get_conn()
        try:
            for p in (paths or []):
                where, params = _media_where(top_only=True, path_prefix=p)
                r = conn.execute("SELECT COUNT(*) c FROM media m" + where, params).fetchone()
                n = int(r["c"]) if r else 0
                posters = []
                if n:
                    rows = conn.execute(
                        "SELECT m.poster, m.thumb FROM media m" + where +
                        " ORDER BY m.sort_title COLLATE NOCASE, m.id LIMIT ?",
                        params + [int(sample)]).fetchall()
                    for rr in rows:
                        pm = rr["poster"] or rr["thumb"]
                        if pm:
                            posters.append(pm)
                out[p] = {"count": n, "posters": posters}
        finally:
            conn.close()
    return _cache_put(key, out, ttl=300.0)


def rename_library(old: str, new: str) -> int:
    """媒体库改名后同步已有媒体的 library 字段。返回受影响行数。"""
    with _LOCK:
        conn = get_conn()
        try:
            cur = conn.execute("UPDATE media SET library=? WHERE library=?", (new, old))
            conn.commit()
            return cur.rowcount
        finally:
            conn.close()


def count_library(name: str) -> int:
    """统计某媒体库下的条目数与磁盘占用。"""
    with _LOCK:
        conn = get_conn()
        try:
            r = conn.execute(
                "SELECT COUNT(*) c, COALESCE(SUM(file_size),0) s FROM media WHERE library=?",
                (name,)).fetchone()
            return {"count": r["c"], "size": r["s"]}
        finally:
            conn.close()


def delete_library(name: str) -> int:
    """删除媒体库下的索引记录（含演员关联）。**不删除磁盘文件**。返回删除条数。"""
    with _LOCK:
        conn = get_conn()
        try:
            ids = [r["id"] for r in conn.execute(
                "SELECT id FROM media WHERE library=?", (name,)).fetchall()]
            for i in ids:
                conn.execute("DELETE FROM media_people WHERE media_id=?", (i,))
            conn.execute("DELETE FROM media WHERE library=?", (name,))
            conn.commit()
            return len(ids)
        finally:
            conn.close()


def collections():
    """[（合集名, 顶层条目数）, ...]

    v1.24.0（反馈 3）：加上 `parent_id IS NULL` —— 合集页现在与影片墙一样按**顶层条目**计数，
    否则卡片上写「共 12 部」、点进去的墙却是「8 部」（差的是 CD 分片），看着像 bug。

    v2.1.4：加缓存（实测 35ms）。合集页每次切回来都会调它。
    """
    hit = _cache_get("collections")
    if hit is not None:
        return list(hit)
    with _LOCK:
        conn = get_conn()
        try:
            return _cache_put("collections", [(r["collection"], r["c"]) for r in conn.execute(
                "SELECT collection, COUNT(*) c FROM media "
                "WHERE collection IS NOT NULL AND collection<>'' "
                "AND parent_id IS NULL "
                "GROUP BY collection ORDER BY collection"
            ).fetchall()])
        finally:
            conn.close()


def collection_posters(names, sample: int = 2) -> dict:
    """合集卡片封面（v1.24.0 反馈 3）：{合集名: [海报, ...]}，每个合集取前 sample 张。

    **一次查询搞定**：真机有 7 千多个合集，逐名 `LIMIT 2` 要发 7 千条 SQL（实测 7 秒以上，
    页面会明显卡住）。改成按 collection 排序**一遍扫过全部顶层条目**（4.8 万行、只取 3 列），
    在 Python 里边走边收每个合集的头两张 —— 实测 ~0.3 秒。

    v2.1.4：改成**缓存全量**（8254 个合集的头两张，约 1.3MB），再按 `names` 过滤。
    合集页每次切回来都要它，而合集封面在两次扫描之间不会变。
    """
    names = set(names or [])
    if not names:
        return {}
    full = _cache_get("coll_posters")
    if full is None:
        out_all = {}
        with _LOCK:
            conn = get_conn()
            try:
                rows = conn.execute(
                    "SELECT collection c, poster, thumb FROM media "
                    "WHERE parent_id IS NULL AND collection IS NOT NULL AND collection<>'' "
                    "ORDER BY collection, sort_title COLLATE NOCASE, id").fetchall()
            finally:
                conn.close()
        for r in rows:
            name = r["c"]
            bucket = out_all.setdefault(name, [])
            if len(bucket) >= int(sample):
                continue
            pm = r["poster"] or r["thumb"]
            if pm:
                bucket.append(pm)
        full = _cache_put("coll_posters", out_all)
    return {n: list(v) for n, v in full.items() if n in names}


def movies(limit: int = 500):
    return search_media("", kind="movie")


def tvshows(limit: int = 500):
    return search_media("", kind="tvshow")


def get_media(id_: int):
    with _LOCK:
        conn = get_conn()
        try:
            return dict(conn.execute("SELECT * FROM media WHERE id=?", (id_,)).fetchone())
        finally:
            conn.close()


def get_cast(media_id: int):
    with _LOCK:
        conn = get_conn()
        try:
            return [dict(r) for r in conn.execute(
                "SELECT p.*, mp.char_role, mp.person_order FROM media_people mp "
                "JOIN people p ON p.id=mp.person_id WHERE mp.media_id=? "
                "ORDER BY mp.person_order", (media_id,)
            ).fetchall()]
        finally:
            conn.close()


def replace_media_person(media_id: int, old_person_id: int, new_person_id: int) -> dict:
    """把某媒体里 old 的关联**就地改指**到 new（详情页右键「改变影片内演员/导演信息」，v1.40.14）。

    只改**这一部作品**的关联，不动 people 表、也不动该人的其它作品：
      - old == new：无操作；
      - new 已在该媒体里：删掉 old 那条（避免重复），保留 new 原有那条；
      - new 不在：把 old 那条改指到 new（保留 char_role / person_order）。
    返回 {"ok": bool, "action": "noop"/"merged"/"replaced"/"missing"}。
    """
    media_id = int(media_id)
    old_person_id = int(old_person_id)
    new_person_id = int(new_person_id)
    if old_person_id == new_person_id:
        return {"ok": True, "action": "noop"}
    with _LOCK:
        conn = get_conn()
        try:
            row = conn.execute(
                "SELECT char_role, person_order FROM media_people WHERE media_id=? AND person_id=?",
                (media_id, old_person_id)).fetchone()
            if row is None:
                return {"ok": False, "action": "missing", "msg": "原关联不存在（可能已被修改）"}
            exists = conn.execute(
                "SELECT 1 FROM media_people WHERE media_id=? AND person_id=?",
                (media_id, new_person_id)).fetchone()
            if exists:
                conn.execute("DELETE FROM media_people WHERE media_id=? AND person_id=?",
                             (media_id, old_person_id))
                action = "merged"
            else:
                conn.execute("UPDATE media_people SET person_id=? WHERE media_id=? AND person_id=?",
                             (new_person_id, media_id, old_person_id))
                action = "replaced"
            conn.commit()
            return {"ok": True, "action": action}
        finally:
            conn.close()


def get_person(pid: int):
    """取单个演员。附带 works / last_year —— 详情页的「状态」推断也需要它们
    （v1.11.0：原先只有 all_people_ordered 带这两个字段，详情页永远判成「未知」）。

    v2.0.11（反馈 1）：works 改成**按一部片折叠**再计数 —— 与 `person_works()` 同口径。
    原来这里是无脑 `COUNT(*) FROM media_people`，多碟分集（cd1/cd2）会被数成 2 部，
    与详情页「全部作品」网格里实际显示的条数对不上。
    """
    works_sql = ("(SELECT COUNT(DISTINCT " + _GROUP_MEDIA_ID + ") "
                 " FROM media_people mp JOIN media m ON m.id = mp.media_id "
                 " WHERE mp.person_id = p.id) AS works")
    with _LOCK:
        conn = get_conn()
        try:
            row = conn.execute(
                "SELECT p.*, " + works_sql + ", "
                "(SELECT MAX(m.year) FROM media_people mp JOIN media m ON m.id=mp.media_id "
                " WHERE mp.person_id=p.id) AS last_year "
                "FROM people p WHERE p.id=?", (pid,)).fetchone()
            return dict(row) if row else None
        finally:
            conn.close()


def dedupe_rows(library=None):
    """重复检测取数（v1.23.0）：列出所有带 ``file_path`` 的条目（跨目录去重需要文件路径）。

    只取轻量列，避免把 ``plot`` 等大字段拉进内存（5 万片规模下差异明显）。
    """
    with _LOCK:
        conn = get_conn()
        try:
            sql = ("SELECT id, kind, title, sort_title, year, file_path, nfo_path, "
                   "file_size, runtime, library, quality FROM media "
                   "WHERE IFNULL(file_path,'')<>''")
            params = []
            if library:
                sql += " AND library=?"
                params.append(library)
            return [dict(r) for r in conn.execute(sql, params).fetchall()]
        finally:
            conn.close()


def _chunks(seq, n=900):
    seq = list(seq)
    for i in range(0, len(seq), n):
        yield seq[i:i + n]


def actors_map(limit_names: int = 0, ids=None):
    """取出 media_id -> "演员1 / 演员2" 的映射（首页演员列 / 排序用，避免逐条查询）。

    v1.14.0：支持 `ids` —— 只查当前真正要显示的那批影片。
    传 None 时才是全量（全量在 5 万片规模下会把整张关联表拉进内存，慎用）。
    """
    rows = []
    with _LOCK:
        conn = get_conn()
        try:
            if ids is None:
                rows = conn.execute(
                    "SELECT mp.media_id AS mid, p.name AS name FROM media_people mp "
                    "JOIN people p ON p.id=mp.person_id "
                    "ORDER BY mp.media_id, mp.person_order"
                ).fetchall()
            else:
                ids = [int(i) for i in ids]
                for part in _chunks(ids):
                    ph = ",".join("?" * len(part))
                    rows.extend(conn.execute(
                        "SELECT mp.media_id AS mid, p.name AS name FROM media_people mp "
                        "JOIN people p ON p.id=mp.person_id "
                        f"WHERE mp.media_id IN ({ph}) "
                        "ORDER BY mp.media_id, mp.person_order", part).fetchall())
        finally:
            conn.close()
    agg = {}
    for r in rows:
        nm = (r["name"] or "").strip()
        if not nm:
            continue
        agg.setdefault(r["mid"], []).append(nm)
    out = {}
    for mid, names in agg.items():
        seen, keep = set(), []
        for n in names:
            if n not in seen:
                seen.add(n)
                keep.append(n)
        if limit_names and len(keep) > limit_names:
            keep = keep[:limit_names]
        out[mid] = " / ".join(keep)
    return out


#: v2.0.11（用户反馈 1）：「一部片」的**代表条目 id** 表达式。
#: 背景：扫描时 `scanner.group_cd_sets()` 会把同目录的 `-cd1/-cd2/...` 归组成
#: 「代表分片 + 其余分片挂 parent_id」。影片墙 / 媒体库靠 `parent_id IS NULL`
#: 天然只剩一部，**但演员库 / 导演库走的是 media_people 反查** —— 每个分片都被
#: 单独链了一次演员，于是同一部片在「全部作品」里出现 N 次、卡片上「N 部作品」
#: 也虚高（用户原话：「首页和媒体库中 cd1 cd2 合并在一起，但演员和导演中还是分开」）。
#: 统一用这个表达式把任意分片折到它的代表条目，再按代表去重。
_GROUP_MEDIA_ID = "CASE WHEN m.parent_id IS NULL THEN m.id ELSE m.parent_id END"


def person_works(pid: int):
    """某人的作品列表 —— **同一部片的多碟分集只算一部**（v2.0.11，反馈 1）。

    返回的每一行都是**代表条目**（parent_id 为空的那条）的完整 media 记录，
    字段口径与 `search_media` 一致，可直接喂给影片卡片。

    折叠规则见 `_GROUP_MEDIA_ID`：`cd2`/`cd3`… 折到 `cd1`（代表分片）。
    用 `GROUP BY rep.id` 去重：一个人在同一部片里可能同时挂在 cd1 与 cd2 上
    （同目录多分片共用一份 nfo → 每个分片都 `_link_actors` 了一遍），
    不去重就会重复出行。`char_role` 取 MIN 只是为了让聚合列有个确定值。
    """
    sql = ("SELECT rep.*, MIN(mp.char_role) AS char_role "
           "FROM media_people mp "
           "JOIN media m ON m.id = mp.media_id "
           "JOIN media rep ON rep.id = " + _GROUP_MEDIA_ID + " "
           "WHERE mp.person_id = ? "
           "GROUP BY rep.id "
           "ORDER BY rep.year DESC, rep.id")
    with _LOCK:
        conn = get_conn()
        try:
            return [dict(r) for r in conn.execute(sql, (pid,)).fetchall()]
        finally:
            conn.close()


def _recount_people_works(conn) -> None:
    """在**已持有连接**的前提下重算 `people.works`（调用方负责 `_LOCK` / commit）。

    口径：一个人有效作品数 = 他挂过的、**去重到代表条目**之后的影片数。
    触发器（`trg_mp_ins` / `trg_mp_del`）只会 ±1 —— 它不知道 parent_id 事后会被
    `group_cd_sets` 改写，所以只要有「归组 / 删除」发生，就必须整表重算一次。
    """
    conn.execute(
        "UPDATE people SET works = ("
        "  SELECT COUNT(DISTINCT CASE WHEN m.parent_id IS NULL THEN m.id "
        "                            ELSE m.parent_id END) "
        "  FROM media_people mp JOIN media m ON m.id = mp.media_id "
        "  WHERE mp.person_id = people.id)")


def recount_people_works() -> None:
    """按「一部片算一部」重算所有 `people.works`（v2.0.11，反馈 1）。

    调用时机：扫描结束（归组改写了 parent_id）、删除失效记录、删片、清空索引。
    只影响**统计列**，不动 media / media_people。
    """
    with _LOCK:
        conn = get_conn()
        try:
            _recount_people_works(conn)
            conn.commit()
        finally:
            conn.close()


def all_people(role_type: str = "Actor"):
    with _LOCK:
        conn = get_conn()
        try:
            return [dict(r) for r in conn.execute(
                "SELECT p.*, COALESCE(p.works,0) AS works FROM people p "
                "WHERE p.role_type=? ORDER BY works DESC, p.name", (role_type,)
            ).fetchall()]
        finally:
            conn.close()


#: v1.45.5（反馈 3）：演员库治理的清理口径
CLEANUP_KINDS = (("orphan", "无作品（默认）"),
                 ("nophoto", "无头像"),
                 ("empty", "无任何资料（无作品 + 无别名 + 无生日）"),
                 ("nogender", "无性别"))


def people_for_cleanup(kind: str = "orphan", role_type: str = "Actor",
                       include_fav: bool = False):
    """演员库治理：按口径列出待清理的人（默认排除收藏/置顶）。"""
    cond = {
        "orphan": "COALESCE(p.works,0)=0",
        "nophoto": "(p.photo_path IS NULL OR p.photo_path='')",
        "empty": "COALESCE(p.works,0)=0 AND IFNULL(p.alias,'')='' AND IFNULL(p.birthday,'')=''",
        "nogender": "IFNULL(p.gender,'')=''",
    }.get(kind, "COALESCE(p.works,0)=0")
    sql = ("SELECT p.id, p.name, p.role_type, p.thumb, p.photo_path, p.source, "
           "p.scraped_at, COALESCE(p.works,0) AS works, COALESCE(p.gender,'') AS gender "
           "FROM people p WHERE p.role_type=? AND " + cond)
    if not include_fav:
        sql += " AND IFNULL(p.favorite,0)=0 AND IFNULL(p.pinned,0)=0"
    sql += " ORDER BY p.name COLLATE NOCASE"
    with _LOCK:
        conn = get_conn()
        try:
            return [dict(r) for r in conn.execute(sql, (role_type,)).fetchall()]
        finally:
            conn.close()


# ---------- 演员库的筛选与排序（v1.14.0） ----------
# 「首字母」：优先罗马音 romaji（真机 4766 / 7127 有值），退化到姓名首字符。
# 用它排序时中/日文名会挤到后面，所以 A-Z 索引把非 A-Z 的一律归到 "#"（见
# `people_letter_index`），不做分散处理。
_ACTOR_LETTER_EXPR = "UPPER(SUBSTR(COALESCE(NULLIF(TRIM(p.romaji), ''), p.name), 1, 1))"

ACTOR_SORTS = [
    ("works",     "作品数",   "works"),
    ("last_year", "最新作品", "last_year"),
    ("name",      "姓名",     "p.name COLLATE NOCASE"),
    ("letter",    "首字母",   _ACTOR_LETTER_EXPR),
    ("birthday",  "生日",     "p.birthday"),
    ("favorite",  "收藏",     "p.favorite"),
    ("pinned",    "置顶",     "p.pinned"),
    ("added",     "加入顺序", "p.id"),
]
_ACTOR_SORT_EXPR = {k: e for k, _l, e in ACTOR_SORTS}

ACTOR_STATUSES = ["现役", "退役", "未知"]

# works / last_year 用 JOIN+GROUP BY 一次算完（原来是对每一行跑 2 个相关子查询，
# 演员上千人时开销可观）。
_PEOPLE_SELECT = ("p.*, COALESCE(p.works, 0) AS works, p.last_year AS last_year "
                  "FROM people p")


def _people_having(status=None, min_works=None, cur_year=None):
    """状态筛选依赖聚合出来的 last_year → 只能放 HAVING。"""
    having, params = [], []
    if status:
        y = int(cur_year or datetime.now().year)
        live = ("(p.status='现役' OR (IFNULL(p.status,'')='' AND last_year IS NOT NULL "
                "AND last_year>=?))")
        retired = ("(p.status='退役' OR (IFNULL(p.status,'')='' AND last_year IS NOT NULL "
                   "AND last_year<?))")
        unknown = "(IFNULL(p.status,'')='' AND last_year IS NULL)"
        expr = {"现役": live, "退役": retired, "未知": unknown}.get(status)
        if expr == live:
            having.append(expr)
            params.append(y - 1)
        elif expr == retired:
            having.append(expr)
            params.append(y - 1)
        elif expr == unknown:
            having.append(expr)
    if min_works is not None:
        having.append("works>=?")
        params.append(int(min_works))
    return having, params


def _people_clauses(role_type="Actor", favorite=None, pinned=None, status=None,
                    has_photo=None, min_works=None, cur_year=None, gender=None):
    """WHERE / HAVING / 参数 **三处共用**（v1.30.0）。

    原来 `query_people` 与 `count_people` 各写一份构造逻辑 —— 两处一旦不同步
    （比如漏一个 `has_photo`），表现是「总数是 5909，实际翻几页就没了」这种
    极难复盘的错。现在只有这一份，`people_letter_index` 也复用它，三边口径天然一致。
    """
    clauses = ["p.role_type=?"]
    params = [role_type]
    if favorite is True:
        clauses.append("IFNULL(p.favorite,0)=1")
    elif favorite is False:
        clauses.append("IFNULL(p.favorite,0)=0")
    if pinned is True:
        clauses.append("IFNULL(p.pinned,0)=1")
    elif pinned is False:
        clauses.append("IFNULL(p.pinned,0)=0")
    if gender is not None:
        clauses.append("IFNULL(p.gender,'')=?")
        params.append(str(gender))
    if has_photo is True:
        clauses.append("p.photo_path IS NOT NULL AND p.photo_path<>''")
    elif has_photo is False:
        clauses.append("(p.photo_path IS NULL OR p.photo_path='')")
    having, hparams = _people_having(status, min_works, cur_year)
    return clauses, params, having, hparams


def _people_order(sort: str, asc: bool) -> str:
    """ORDER BY 子句（含 tie-breaker），查询与字母索引共用同一份口径。"""
    expr = _ACTOR_SORT_EXPR.get(sort) or _ACTOR_SORT_EXPR["works"]
    return f" ORDER BY p.pinned DESC, {expr} {'ASC' if asc else 'DESC'}, p.name COLLATE NOCASE"


def query_people(role_type: str = "Actor", limit: int = 0, offset: int = 0,
                 sort: str = "works", asc: bool = False, favorite=None, pinned=None,
                 status=None, has_photo=None, min_works=None, cur_year=None, gender=None):
    """演员库查询（筛选 + 排序 + 分页）。

    排序恒以「置顶」优先（与旧行为一致）；`sort` 只接受白名单键。
    """
    clauses, params, having, hparams = _people_clauses(
        role_type, favorite, pinned, status, has_photo, min_works, cur_year, gender)
    body = "SELECT " + _PEOPLE_SELECT + " WHERE " + " AND ".join(clauses)
    sql = "SELECT * FROM (" + body + ") p"
    if having:
        sql += " WHERE " + " AND ".join(having)
    sql += _people_order(sort, asc)
    if limit and int(limit) > 0:
        sql += " LIMIT ? OFFSET ?"
        params = params + hparams + [int(limit), int(offset)]
    else:
        params = params + hparams
    with _LOCK:
        conn = get_conn()
        try:
            return [dict(r) for r in conn.execute(sql, params).fetchall()]
        finally:
            conn.close()


def orphan_people(role_type: str = "Actor", limit: int = 0, include_fav: bool = False):
    """v1.43.0（需求 3）：**没有任何作品关联**的人物（works=0）—— 演员库清理用。

    默认排除「收藏 / 置顶」的人：那是用户主动留下的，不是冗余。
    返回 [{id, name, role_type, thumb, photo_path, source, scraped_at, works}]。
    """
    sql = ("SELECT p.id, p.name, p.role_type, p.thumb, p.photo_path, p.source, "
           "p.scraped_at, COUNT(mp.media_id) AS works FROM people p "
           "LEFT JOIN media_people mp ON mp.person_id = p.id "
           "WHERE p.role_type=?")
    if not include_fav:
        sql += " AND IFNULL(p.favorite,0)=0 AND IFNULL(p.pinned,0)=0"
    sql += " GROUP BY p.id HAVING works=0 ORDER BY p.name COLLATE NOCASE"
    if limit:
        sql += " LIMIT %d" % int(limit)
    with _LOCK:
        conn = get_conn()
        try:
            return [dict(r) for r in conn.execute(sql, (role_type,)).fetchall()]
        finally:
            conn.close()


def delete_people(person_ids) -> int:
    """v1.43.0（需求 3）：删除人物记录，连带清掉 media_people 关联。

    **只删索引记录**：头像文件在 cache/ 下，不动；任何媒体文件更不动。
    返回实际删除的人物条数。
    """
    ids = []
    for x in (person_ids or []):
        try:
            ids.append(int(x))
        except (TypeError, ValueError):
            continue
    if not ids:
        return 0
    marks = ",".join("?" * len(ids))
    with _LOCK:
        conn = get_conn()
        try:
            conn.execute(f"DELETE FROM media_people WHERE person_id IN ({marks})", ids)
            cur = conn.execute(f"DELETE FROM people WHERE id IN ({marks})", ids)
            conn.commit()
            return int(cur.rowcount or 0)
        except Exception:
            try:
                conn.rollback()
            except Exception:
                pass
            raise
        finally:
            conn.close()


def count_people(role_type: str = "Actor", favorite=None, pinned=None, status=None,
                 has_photo=None, min_works=None, cur_year=None, gender=None) -> int:
    """`query_people` 同口径的总人数（用于「共 N 位」）。"""
    clauses, params, having, hparams = _people_clauses(
        role_type, favorite, pinned, status, has_photo, min_works, cur_year, gender)
    body = "SELECT " + _PEOPLE_SELECT + " WHERE " + " AND ".join(clauses)
    sql = "SELECT COUNT(*) c FROM (" + body + ") p"
    if having:
        sql += " WHERE " + " AND ".join(having)
    with _LOCK:
        conn = get_conn()
        try:
            r = conn.execute(sql, params + hparams).fetchone()
            return r["c"] if r else 0
        finally:
            conn.close()


def people_letter_index(role_type: str = "Actor", asc: bool = True, favorite=None,
                        pinned=None, status=None, has_photo=None, min_works=None,
                        cur_year=None, gender=None) -> dict:
    """A-Z 导航条用的「字母 -> 该字母第一个人在列表中的下标（0 基）」映射。

    必须与 `query_people(sort="letter", asc=asc)` 的 ORDER BY **逐项一致**
    （`_people_order` 共用 + 这里内联同一个首字母表达式），否则点字母会跳错人。
    `p.pinned DESC` 那段意味着置顶的人排在最前 —— 若某个字母的第一人恰好是置顶者，
    映射里该字母的下标就是 0，跳转仍然正确（扫的是同一条顺序）。

    非 A-Z 开头的一律归到 "#"（真机 actors 里姓名以 ASCII 开头的只有 101 位，
    绝大多数要靠 romaji 兜），其余字母不出现在返回的 dict 里 → 界面画成暗色不可点。
    """
    clauses, params, having, hparams = _people_clauses(
        role_type, favorite, pinned, status, has_photo, min_works, cur_year, gender)
    # v2.1.5：加缓存。实测 Actor 45ms / Director 22ms（5818 + 1211 人全量分组），
    # 而它只依赖「筛选条件 + people/media 内容」→ 写纪元一变就整体作废。
    # 演员库首屏 317ms 里它占 45ms，切来切去时这 45ms 完全是白花。
    _ck = ("people_letter", role_type, asc, favorite, pinned, status, has_photo,
           min_works, cur_year, gender)
    _hit = _cache_get(_ck)
    if _hit is not None:
        return dict(_hit)
    letter = _ACTOR_LETTER_EXPR
    sql = ("SELECT p.id AS id, " + letter + " AS lt FROM people p "
           "LEFT JOIN media_people mp ON mp.person_id = p.id "
           "LEFT JOIN media m ON m.id = mp.media_id"
           " WHERE " + " AND ".join(clauses) + " GROUP BY p.id")
    if having:
        sql += " HAVING " + " AND ".join(having)
    # 注意：这里**不能**用 _people_order(sort="letter")，因为它第三 tie-breaker 是
    # p.name —— 两边一致即可（查询侧也是同样的三元组），所以直接内联同一串。
    sql += f" ORDER BY p.pinned DESC, {letter} {'ASC' if asc else 'DESC'}, p.name COLLATE NOCASE"
    with _LOCK:
        conn = get_conn()
        try:
            rows = conn.execute(sql, params + hparams).fetchall()
        finally:
            conn.close()
    out = {}
    for i, r in enumerate(rows):
        ch = (r["lt"] or "").strip().upper()
        key = ch if ("A" <= ch <= "Z") else "#"
        # 只记第一次出现的位置：置顶块里可能已经出现过该字母，后面正文里那次不必覆盖
        if key not in out:
            out[key] = i
    return dict(_cache_put(_ck, out))


def all_people_ordered(role_type: str = "Actor"):
    """演员库卡片化：排序 = 置顶 > 收藏 > 作品数 > 姓名（保留旧入口，内部走 query_people）。

    额外带出 works（作品数）与 last_year（其作品的最新年份）；
    last_year 供「状态」启发式推断使用（v1.11.0：无刮削数据时按作品年份判现役/退役）。

    v2.1.4：加缓存。它是「引导向量输入」与「智能推荐建画像」都要用的全量名单，
    实测 38ms（Actor）/ 6ms（Director）；引导向量每输入一个词就调两次，
    30ms 之外还要再走 build_profile —— 缓存后整个解析降到 15ms 级。
    """
    key = ("people_ordered", role_type or "")
    hit = _cache_get(key)
    if hit is not None:
        return list(hit)
    return _cache_put(key, query_people(role_type=role_type, limit=0, sort="works", asc=False))


def media_with_nfo(limit: int = 1500):
    """有 nfo_path 的媒体（供演职员关联回填用）。"""
    with _LOCK:
        conn = get_conn()
        try:
            return [dict(r) for r in conn.execute(
                "SELECT id, nfo_path FROM media "
                "WHERE IFNULL(nfo_path,'')<>'' ORDER BY id LIMIT ?", (int(limit),)
            ).fetchall()]
        finally:
            conn.close()


def media_id_by_nfo(nfo_path: str):
    """按 nfo_path 反查 media.id（v1.25.0：标签优化写回 nfo 后要同步库里的 genres）。

    Windows 路径大小写不敏感，用 COLLATE NOCASE 匹配；查不到返回 None。
    """
    if not nfo_path:
        return None
    with _LOCK:
        conn = get_conn()
        try:
            r = conn.execute(
                "SELECT id FROM media WHERE nfo_path = ? COLLATE NOCASE LIMIT 1",
                (str(nfo_path),)).fetchone()
            return int(r["id"]) if r else None
        finally:
            conn.close()


def media_people_roles(media_id: int):
    """返回某媒体现有的 [(姓名, role_type)]（按 order），用于判断关联是否需要回填。"""
    with _LOCK:
        conn = get_conn()
        try:
            return [(r["name"] or "", r["role_type"] or "Actor") for r in conn.execute(
                "SELECT p.name AS name, p.role_type AS role_type "
                "FROM media_people mp JOIN people p ON p.id=mp.person_id "
                "WHERE mp.media_id=? ORDER BY mp.person_order", (media_id,)
            ).fetchall()]
        finally:
            conn.close()


def count_people_links(role_type: Optional[str] = None) -> int:
    """media_people 关联数；给定 role_type 时只数该类型（如 'Director'）。"""
    with _LOCK:
        conn = get_conn()
        try:
            if role_type:
                r = conn.execute(
                    "SELECT COUNT(*) c FROM media_people mp JOIN people p ON p.id=mp.person_id "
                    "WHERE p.role_type=?", (role_type,)).fetchone()
            else:
                r = conn.execute("SELECT COUNT(*) c FROM media_people").fetchone()
            return r["c"] if r else 0
        finally:
            conn.close()


def toggle_person_favorite(person_id: int) -> int:
    """切换演员收藏状态，返回新值（1=已收藏）。"""
    with _LOCK:
        conn = get_conn()
        try:
            row = conn.execute("SELECT favorite FROM people WHERE id=?", (person_id,)).fetchone()
            new = 0 if (row and row["favorite"]) else 1
            conn.execute("UPDATE people SET favorite=? WHERE id=?", (new, person_id))
            conn.commit()
            return new
        finally:
            conn.close()


def toggle_person_pinned(person_id: int) -> int:
    """切换演员置顶状态，返回新值（1=已置顶）。"""
    with _LOCK:
        conn = get_conn()
        try:
            row = conn.execute("SELECT pinned FROM people WHERE id=?", (person_id,)).fetchone()
            new = 0 if (row and row["pinned"]) else 1
            conn.execute("UPDATE people SET pinned=? WHERE id=?", (new, person_id))
            conn.commit()
            return new
        finally:
            conn.close()


def cast_crew_map_ex(ids=None):
    """取出 media_id -> {'actors': [(name, fav, pin, gender), ...], 'directors': [...]}。

    v1.37.0（反馈 1/2）：除名字外额外携带**每个艺人**的 收藏(fav) / 置顶(pin) 标记，
    供卡片与详情页按标记给名字上色（收藏→金色、置顶→加粗、二者兼有→金色加粗），
    而不必为每张卡片再发一次查询。导演以 media_people.role_type='Director' 区分。

    v2.0.3（反馈 8）：再带上 `p.gender`（female / male / 空）—— 卡片小字要按
    「女粉 / 男蓝 / 导演黄 / 未知白」着色，颜色已经承担身份语义，所以上一版的
    「收藏金色」改由**加粗 + 下划线**表达（见 `main_window._crew_names_html`）。
    ⚠ 元组从 3 项变 4 项：消费方要兼容两种长度（冒烟与旧调用路径仍传 3 项）。

    v1.14.0：`ids` 限定只查这批影片 —— 影片墙改成按页加载后，每页只需几十条关联，
    不必再把几十万行关联整表拉进内存（这是「一进媒体库就卡死」的第一元凶）。
    """
    rows = []
    with _LOCK:
        conn = get_conn()
        try:
            base = ("SELECT mp.media_id AS mid, p.name AS name, p.role_type AS rtype, "
                    "COALESCE(p.favorite,0) AS fav, COALESCE(p.pinned,0) AS pin, "
                    "IFNULL(p.gender,'') AS gender "
                    "FROM media_people mp JOIN people p ON p.id=mp.person_id")
            if ids is None:
                rows = conn.execute(base + " ORDER BY mp.media_id, mp.person_order").fetchall()
            else:
                ids = [int(i) for i in ids]
                for part in _chunks(ids):
                    ph = ",".join("?" * len(part))
                    rows.extend(conn.execute(
                        base + f" WHERE mp.media_id IN ({ph}) "
                        "ORDER BY mp.media_id, mp.person_order", part).fetchall())
        finally:
            conn.close()
    actors, directors = {}, {}
    for r in rows:
        nm = (r["name"] or "").strip()
        if not nm:
            continue
        mid = r["mid"]
        t = (nm, int(r["fav"] or 0), int(r["pin"] or 0), (r["gender"] or ""))
        (directors if r["rtype"] == "Director" else actors).setdefault(mid, []).append(t)
    out = {}
    for mid in set(actors) | set(directors):
        out[mid] = {
            "actors": actors.get(mid, []),
            "directors": directors.get(mid, []),
        }
    return out


def cast_crew_map(ids=None):
    """取出 media_id -> {'actors': '演员1 / 演员2', 'directors': '导演1'}（纯文本兼容接口）。

    v1.37.0：直接复用 cast_crew_map_ex 的查询结果，只把名字拼回字符串，避免重复查询；
    需要 收藏/置顶 标记的调用方请改用 cast_crew_map_ex。
    """
    ex = cast_crew_map_ex(ids)
    out = {}
    for mid, c in ex.items():
        # ⚠ 元组在 v2.0.3 变成 (name, fav, pin, gender) —— 这里只取名字，
        # 写死 `for n, _, _ in ...` 会直接 ValueError（第 4 项没处放）。
        out[mid] = {
            "actors": " / ".join(dict.fromkeys(t[0] for t in c["actors"])),
            "directors": " / ".join(dict.fromkeys(t[0] for t in c["directors"])),
        }
    return out


def stats():
    """左下角统计。v1.14.0：改成 2 条查询（原来 4 条各自全表 COUNT）。

    v1.15.0：电影 / 剧集只数顶层条目（分片子记录归入「选集」，不重复计数）；
    「分片」单列一项，让用户知道库里有多少条子记录（cd1… / 剧集分集）。
    """
    with _LOCK:
        conn = get_conn()
        try:
            kinds = {r["kind"]: r["c"] for r in conn.execute(
                "SELECT kind, COUNT(*) c FROM media WHERE parent_id IS NULL "
                "GROUP BY kind").fetchall()}
            parts = conn.execute(
                "SELECT COUNT(*) c FROM media WHERE parent_id IS NOT NULL").fetchone()["c"]
            p = conn.execute("SELECT COUNT(*) c FROM people").fetchone()["c"]
            return {"movies": kinds.get("movie", 0), "tvshows": kinds.get("tvshow", 0),
                    "episodes": kinds.get("episode", 0), "parts": parts, "people": p}
        finally:
            conn.close()


def runtime_status() -> dict:
    """v1.18.0（反馈 98）：设置→数据与日志 的「实时运行状态」面板数据源。

    尽可能全面地汇总当前运行态：索引/连接/磁盘信息（与版本无关），供用户一眼掌握软件状态。
    """
    with _LOCK:
        conn = get_conn()
        try:
            s = stats()
            libs = library_counts()
            top = conn.execute(
                "SELECT COUNT(*) c FROM media WHERE parent_id IS NULL").fetchone()["c"]
            pragmas = {}
            for name in ("journal_mode", "synchronous", "cache_size", "mmap_size",
                         "page_size", "page_count", "freelist_count"):
                try:
                    row = conn.execute(f"PRAGMA {name}").fetchone()
                    pragmas[name] = row[0] if row else None
                except sqlite3.Error:
                    pragmas[name] = None
            return {"stats": s, "library_counts": libs, "top_total": top,
                    "pragmas": pragmas, "db_path": db_path()}
        finally:
            conn.close()


def toggle_favorite(media_id: int) -> int:
    with _LOCK:
        conn = get_conn()
        try:
            row = conn.execute("SELECT favorite FROM media WHERE id=?", (media_id,)).fetchone()
            new = 0 if (row and row["favorite"]) else 1
            conn.execute("UPDATE media SET favorite=? WHERE id=?", (new, media_id))
            # v2.1.5：同步维护 fav_time。取消收藏就删掉那一行（避免「取消又重收」时
            # 保留一个陈旧的时间戳，让一部刚点星的片子被当成两年前的旧收藏衰减掉）。
            if new:
                conn.execute(
                    "INSERT OR REPLACE INTO fav_time(media_id, ts) VALUES(?, strftime('%s','now'))",
                    (media_id,))
            else:
                conn.execute("DELETE FROM fav_time WHERE media_id=?", (media_id,))
            conn.commit()
            # 纪元不用手动推进：`UPDATE media …` 的 SQL 头会被 `_bump_if_media_write`
            # 拦到，自动 +1 并清派生缓存（含推荐的三层缓存 + fav_time 读取结果）。
            return new
        finally:
            conn.close()


def fav_times() -> dict:
    """{media_id: 收藏时间(Unix 秒)}。表可能不存在（老库 / 只读副本）→ 返回 {}。"""
    try:
        conn = get_conn()
        try:
            rows = conn.execute("SELECT media_id, ts FROM fav_time").fetchall()
        finally:
            conn.close()
        return {int(r["media_id"]): float(r["ts"] or 0) for r in rows}
    except Exception:
        return {}


def backfill_fav_time() -> int:
    """把「已收藏但没有 fav_time 行」的老数据用 added_time 补一行（一次性迁移）。

    返回值 = 补了多少行。在 `init_db()` 之后由设置页「重建画像时间线」调用，
    也由 `recommend.build_profile` 在首次读到空表时静默触发一次（见 meta['fav_time_n']）。
    """
    with _LOCK:
        conn = get_conn()
        try:
            cur = conn.execute(
                "INSERT OR IGNORE INTO fav_time(media_id, ts) "
                "SELECT id, COALESCE(added_time, strftime('%s','now')) "
                "FROM media WHERE favorite=1 AND id NOT IN (SELECT media_id FROM fav_time)")
            conn.commit()
            return int(cur.rowcount or 0)
        except Exception:
            return 0
        finally:
            conn.close()


def set_user_rating(media_id: int, value) -> None:
    """写入用户评分（保留 1 位小数）；value 为 None 表示清除。"""
    with _LOCK:
        conn = get_conn()
        try:
            conn.execute("UPDATE media SET user_rating=? WHERE id=?", (value, media_id))
            conn.commit()
        finally:
            conn.close()


def set_media_tags(media_id: int, tags) -> str:
    """写入标签（v1.46.9 反馈 3）。`tags` 可为列表或逗号串；返回落库的归一化字符串。

    归一化规则（与详情页标签行一致）：去空白 → 去重（保序）→ 逗号拼接。
    空表也照样写入（空串），这样「删到只剩 0 个标签」能真正清空而不是留在旧值。
    """
    if isinstance(tags, str):
        items = tags.split(",")
    else:
        items = list(tags or [])
    seen, out = set(), []
    for t in items:
        t = str(t or "").strip()
        if not t or t in seen:
            continue
        seen.add(t)
        out.append(t)
    val = ",".join(out)
    with _LOCK:
        conn = get_conn()
        try:
            conn.execute("UPDATE media SET tags=? WHERE id=?", (val, media_id))
            conn.commit()
        finally:
            conn.close()
    return val


def favorites(kind: Optional[str] = None):
    with _LOCK:
        conn = get_conn()
        try:
            # v1.15.0：只取顶层条目，分片子记录不单独出现在收藏页
            sql = "SELECT * FROM media WHERE favorite=1 AND parent_id IS NULL"
            params = []
            if kind:
                sql += " AND kind=?"
                params.append(kind)
            sql += " ORDER BY added_time DESC"
            return [dict(r) for r in conn.execute(sql, params).fetchall()]
        finally:
            conn.close()


def recent(limit: int = 60):
    with _LOCK:
        conn = get_conn()
        try:
            return [dict(r) for r in conn.execute(
                "SELECT * FROM media WHERE kind IN ('movie','tvshow') "
                "AND parent_id IS NULL "
                "ORDER BY COALESCE(last_played, added_time) DESC LIMIT ?", (limit,)
            ).fetchall()]
        finally:
            conn.close()


def mark_played(media_id: int) -> None:
    with _LOCK:
        conn = get_conn()
        try:
            conn.execute(
                "UPDATE media SET play_count=COALESCE(play_count,0)+1, "
                "last_played=strftime('%s','now') WHERE id=?", (media_id,)
            )
            conn.commit()
        finally:
            conn.close()


def all_genres():
    with _LOCK:
        conn = get_conn()
        try:
            rows = conn.execute("SELECT genres FROM media WHERE genres IS NOT NULL AND genres<>''").fetchall()
            seen = {}
            for r in rows:
                for g in (r["genres"] or "").split(","):
                    g = g.strip()
                    if g:
                        seen[g] = seen.get(g, 0) + 1
            return sorted(seen.items(), key=lambda kv: -kv[1])
        finally:
            conn.close()


def set_person_photo(person_id: int, photo_path: str) -> None:
    with _LOCK:
        conn = get_conn()
        try:
            conn.execute("UPDATE people SET photo_path=? WHERE id=?", (photo_path, person_id))
            conn.commit()
        finally:
            conn.close()


#: 「演员检测 → 手动编辑」允许直接改的列（白名单，防止 UI 误传字段写坏库）
_PERSON_EDITABLE = ("name", "alias", "romaji", "birthday", "status", "bio",
                    "thumb", "photo_path", "meta", "source", "source_url", "gender")


def set_person_fields(person_id: int, **fields) -> int:
    """**手动编辑专用**：原样写入，含空串 —— 也就是「能把字段清空」。

    为什么不复用 `update_person`：那个函数是给刮削用的，刻意跳过空值（不能拿空值覆盖
    已刮好的数据）。但手动编辑里用户把别名删掉就该真的删掉，所以另开这一条通道。
    `name` 有 UNIQUE 约束，撞名会抛 `sqlite3.IntegrityError`，由调用方提示。
    """
    sets, vals = [], []
    for k, v in fields.items():
        if k not in _PERSON_EDITABLE:
            continue
        sets.append(f"{k}=?")
        vals.append("" if v is None else str(v))
    if not sets:
        return 0
    with _LOCK:
        conn = get_conn()
        try:
            conn.execute(f"UPDATE people SET {', '.join(sets)} WHERE id=?",
                         vals + [int(person_id)])
            conn.commit()
            return len(sets)
        finally:
            conn.close()


# ---------- 演员刮削 ----------
_PERSON_FIELDS = ("name", "thumb", "bio", "photo_path", "alias", "birthday",
                  "romaji", "source", "source_url", "scraped_at", "meta", "status",
                  "gender")


def update_person(person_id: int, only_missing: bool = False, **fields) -> int:
    """写入刮削结果。only_missing=True 时只填空缺字段（不覆盖已有）。返回更新字段数。"""
    sets, vals = [], []
    with _LOCK:
        conn = get_conn()
        try:
            row = conn.execute("SELECT * FROM people WHERE id=?", (person_id,)).fetchone()
            if row is None:
                return 0
            cur = dict(row)
            for k, v in fields.items():
                if k not in _PERSON_FIELDS or v in (None, ""):
                    continue
                if only_missing and (cur.get(k) not in (None, "")):
                    continue
                sets.append(f"{k}=?")
                vals.append(v)
            # v1.21.1（反馈 2）：覆盖模式（即「修复历史资料」重刮）下，若这次没取回
            # meta/bio 的干净值，而本地仍是 v1.10.0 写坏的站内样板/HTML 残片垃圾，
            # 必须**显式清空**——否则「重新刮削」跑完，修复数量永不下降。
            # 注意 update_person 默认跳过空值（上面 v in (None,"") 分支），所以垃圾清不掉，
            # 这里单独把判定为 junk 的 meta/bio 置空。只在覆盖模式做，普通填空缺不会误清。
            if not only_missing:
                for k in ("meta", "bio"):
                    if k in fields:          # 已带干净值，不需清空
                        continue
                    old = cur.get(k) or ""
                    if old and _is_junk(old):
                        sets.append(f"{k}=?")
                        vals.append("")
            if not sets:
                return 0
            vals.append(person_id)
            conn.execute(f"UPDATE people SET {', '.join(sets)} WHERE id=?", vals)
            conn.commit()
            return len(sets)
        finally:
            conn.close()


def _is_junk(text: str) -> bool:
    """判断一段文本是否命中 v1.10.0 残留的站内样板/HTML 残片特征（与 _JUNK_LIKES 对应）。"""
    t = text or ""
    if not t:
        return False
    for pat in _JUNK_LIKES:
        tok = pat.strip("%")
        if tok and tok in t:
            return True
    return False


def people_for_scrape(only_no_photo: bool = True, limit: int = 0,
                      role_type: str = "Actor"):
    """待刮削演员清单：缺头像者优先，其余按缺信息程度排序。"""
    sql = ["SELECT p.*, (SELECT COUNT(*) FROM media_people mp WHERE mp.person_id=p.id) AS works",
           "FROM people p WHERE p.role_type=?"]
    args = [role_type]
    if only_no_photo:
        sql.append("AND (p.photo_path IS NULL OR p.photo_path='')")
    sql.append("ORDER BY (p.photo_path IS NULL OR p.photo_path='') DESC, works DESC, p.id")
    if limit and limit > 0:
        sql.append("LIMIT ?")
        args.append(int(limit))
    with _LOCK:
        conn = get_conn()
        try:
            return [dict(r) for r in conn.execute(" ".join(sql), args).fetchall()]
        finally:
            conn.close()


# 站内样板文案 / HTML 残片特征词（与 scraper._JUNK_TOKENS、main_window._META_JUNK 一致）
_JUNK_LIKES = ("%掲載%", "%情報交換%", "%無料動画%", "%アダルトビデオ%",
               "%og:%", "%property=%", "%content=%")


def _repair_where(role_type="Actor"):
    """「需要修复」的 WHERE 片段：仅命中 v1.10.0 误写入的站内样板/HTML 残片。

    修复集 = meta/bio 命中 _JUNK_LIKES 的演员。**不再**用「生日为空」判定——
    很多数据源（如 minnano）本就不提供生日，重刮也补不回来；把生日空当「待修复」
    会让计数永远降不下来（v1.21.2 修：用户报「修复完成还是 14」即此因）。
    真·损坏是样板文案垃圾，清掉即出列。
    """
    junk = " OR ".join(["p.meta LIKE ?"] * len(_JUNK_LIKES)
                       + ["p.bio LIKE ?"] * len(_JUNK_LIKES))
    sql = ("WHERE p.role_type=? "
           "AND (COALESCE(p.source_url,'')<>'' OR COALESCE(p.scraped_at,'')<>'') "
           "AND ( %s )" % junk)
    return sql, [role_type] + list(_JUNK_LIKES) * 2


def people_needing_repair(limit: int = 0, role_type: str = "Actor"):
    """需要**重新刮削修复**的演员清单（= 资料里残留 v1.10.0 样板/HTML 残片的演员）。

    背景（v1.11.1）：v1.10.0 的解析器把 `<head>` 里 og:description 的站内样板文案
    写进了 meta/bio（真机库 72/108 条）。解析器修好后，这批历史记录只能重刮清掉。
    注意：本函数**只认样板垃圾**，不再用「生日为空」判定——不少数据源（minnano）
    本就不提供生日，缺生日属正常缺失，不算损坏（v1.21.2 修正，见 _repair_where）。
    """
    where, args = _repair_where(role_type)
    sql = ("SELECT p.*, (SELECT COUNT(*) FROM media_people mp WHERE mp.person_id=p.id) AS works "
           "FROM people p " + where + " ORDER BY works DESC, p.id")
    if limit and limit > 0:
        sql += " LIMIT ?"
        args = list(args) + [int(limit)]
    with _LOCK:
        conn = get_conn()
        try:
            return [dict(r) for r in conn.execute(sql, args).fetchall()]
        finally:
            conn.close()


def count_needing_repair(role_type: str = "Actor") -> int:
    where, args = _repair_where(role_type)
    with _LOCK:
        conn = get_conn()
        try:
            return conn.execute("SELECT COUNT(*) c FROM people p " + where, args).fetchone()["c"]
        finally:
            conn.close()


# v1.22.0：「补齐信息」判定 —— 资料不全（缺头像 / 别名 / 简介）的演员。
# 注意：**不把「缺生日」算进来** —— 多数数据源（minnano）本就不提供生日，把它算作待补齐
# 会让这个集合永远清不空（与 _repair_where 同一教训，见 v1.21.2）。
_FILL_MISSING = ("COALESCE(p.photo_path,'')='' OR COALESCE(p.alias,'')='' "
                 "OR COALESCE(p.bio,'')=''")


def people_needing_fill(limit: int = 0, role_type: str = "Actor"):
    """「补齐信息」待办清单：缺头像 / 别名 / 简介的演员（按缺得多的排前面）。"""
    sql = ("SELECT p.*, (SELECT COUNT(*) FROM media_people mp WHERE mp.person_id=p.id) AS works "
           "FROM people p WHERE p.role_type=? AND (" + _FILL_MISSING + ") "
           "ORDER BY (COALESCE(p.photo_path,'')='') DESC, works DESC, p.id")
    args = [role_type]
    if limit and limit > 0:
        sql += " LIMIT ?"
        args.append(int(limit))
    with _LOCK:
        conn = get_conn()
        try:
            return [dict(r) for r in conn.execute(sql, args).fetchall()]
        finally:
            conn.close()


def count_needing_fill(role_type: str = "Actor") -> int:
    with _LOCK:
        conn = get_conn()
        try:
            return conn.execute(
                "SELECT COUNT(*) c FROM people p WHERE p.role_type=? AND (" + _FILL_MISSING + ")",
                (role_type,)).fetchone()["c"]
        finally:
            conn.close()


def scraper_stats():
    with _LOCK:
        conn = get_conn()
        try:
            total = conn.execute("SELECT COUNT(*) c FROM people").fetchone()["c"]
            photo = conn.execute(
                "SELECT COUNT(*) c FROM people WHERE photo_path IS NOT NULL AND photo_path<>''"
            ).fetchone()["c"]
            bday = conn.execute(
                "SELECT COUNT(*) c FROM people WHERE birthday IS NOT NULL AND birthday<>''"
            ).fetchone()["c"]
            alias = conn.execute(
                "SELECT COUNT(*) c FROM people WHERE alias IS NOT NULL AND alias<>''"
            ).fetchone()["c"]
            scraped = conn.execute(
                "SELECT COUNT(*) c FROM people WHERE scraped_at IS NOT NULL AND scraped_at<>''"
            ).fetchone()["c"]
            where, args = _repair_where()
            repair = conn.execute("SELECT COUNT(*) c FROM people p " + where, args).fetchone()["c"]
            fill = conn.execute(
                "SELECT COUNT(*) c FROM people p WHERE p.role_type='Actor' AND ("
                + _FILL_MISSING + ")").fetchone()["c"]
            return {"total": total, "photo": photo, "birthday": bday,
                    "alias": alias, "scraped": scraped, "repair": repair, "fill": fill}
        finally:
            conn.close()


def people_by_role(role_type: str = "Actor", limit: int = 500):
    with _LOCK:
        conn = get_conn()
        try:
            return [dict(r) for r in conn.execute(
                "SELECT * FROM people WHERE role_type=? ORDER BY name LIMIT ?",
                (role_type, limit)
            ).fetchall()]
        finally:
            conn.close()


# ---------- 演员检测（v1.31.0，反馈 3） ----------
def people_for_match(role_type: str = "Actor"):
    """演员检测的输入：一次取回比对所需的**轻量画像**。

    刻意不取 `bio`（每条几百字，5909 条纯属浪费）—— 比对只用得上
    `name / alias / romaji / birthday / meta / 头像 / 作品数`。
    """
    with _LOCK:
        conn = get_conn()
        try:
            return [dict(r) for r in conn.execute(
                "SELECT p.id, p.name, p.alias, p.romaji, p.birthday, p.thumb,"
                " p.photo_path, p.status, p.meta, p.source,"
                " (SELECT COUNT(*) FROM media_people mp WHERE mp.person_id=p.id) AS works"
                " FROM people p WHERE p.role_type=? ORDER BY p.id", (role_type,)
            ).fetchall()]
        finally:
            conn.close()


def search_people(keyword: str = "", role_types=("Actor", "Director"), limit: int = 50):
    """右键搜索框：跨「演员库 + 导演库」按 name/alias/romaji 子串实时联想（v1.40.13）。

    返回与 query_people 同口径的字典列表（含 id/name/role_type/alias/romaji/works 等），
    按作品数降序。空关键字返回两库各前若干条作默认推荐（便于「点选」而非盲输）。
    """
    kw = (keyword or "").strip()
    rts = list(role_types or ("Actor", "Director"))
    rows = []
    with _LOCK:
        conn = get_conn()
        try:
            like = "%" + kw + "%"
            for rt in rts:
                if kw:
                    sql = ("SELECT p.*, COUNT(mp.media_id) AS works, MAX(m.year) AS last_year "
                           "FROM people p "
                           "LEFT JOIN media_people mp ON mp.person_id=p.id "
                           "LEFT JOIN media m ON m.id=mp.media_id "
                           "WHERE p.role_type=? AND (p.name LIKE ? OR p.alias LIKE ? OR p.romaji LIKE ?) "
                           "GROUP BY p.id ORDER BY works DESC, p.name LIMIT ?")
                    params = (rt, like, like, like, int(limit))
                else:
                    sql = ("SELECT p.*, COUNT(mp.media_id) AS works, MAX(m.year) AS last_year "
                           "FROM people p "
                           "LEFT JOIN media_people mp ON mp.person_id=p.id "
                           "LEFT JOIN media m ON m.id=mp.media_id "
                           "WHERE p.role_type=? "
                           "GROUP BY p.id ORDER BY works DESC, p.name LIMIT ?")
                    params = (rt, max(1, int(limit) // max(1, len(rts))))
                rows.extend(dict(r) for r in conn.execute(sql, params).fetchall())
        finally:
            conn.close()
    return rows


def merge_people(keep_id: int, drop_id: int) -> dict:
    """把 `drop` 并进 `keep`（「演员检测」页确认关联时调用的唯一写入口）。

    做四件事：
      1. `media_people` 链接搬运 —— 主键是 (media_id, person_id)，所以用
         `INSERT OR IGNORE ... SELECT` 天然去重（两人都演过的片子不会插重）；
      2. 补齐 `keep` 的空字段（生日 / 罗马音 / 头像 / 简介 / 来源…），
         已有值**一律不覆盖** —— 合并是「补全」而不是「覆盖」；
      3. `alias` 追加 `drop` 的主名与旧别名（去重、滤垃圾），
         `meta` 按键补齐缺失项；
      4. 删掉 `drop` 行（`people.name` 是 UNIQUE，所以名字只能落进 alias）。

    返回统计字典；失败时 `ok=False` 且不改动任何东西。
    """
    keep_id, drop_id = int(keep_id), int(drop_id)
    if keep_id == drop_id:
        return {"ok": False, "err": "保留者与被合并者是同一个人"}
    with _LOCK:
        conn = get_conn()
        try:
            k = conn.execute("SELECT * FROM people WHERE id=?", (keep_id,)).fetchone()
            d = conn.execute("SELECT * FROM people WHERE id=?", (drop_id,)).fetchone()
            if k is None or d is None:
                return {"ok": False, "err": "记录不存在（可能已被合并过）"}
            kd, dd = dict(k), dict(d)

            before = conn.total_changes
            conn.execute(
                "INSERT OR IGNORE INTO media_people(media_id, person_id, char_role, person_order)"
                " SELECT media_id, ?, char_role, person_order FROM media_people WHERE person_id=?",
                (keep_id, drop_id))
            moved = conn.total_changes - before
            conn.execute("DELETE FROM media_people WHERE person_id=?", (drop_id,))

            sets, vals = [], []
            for f in ("birthday", "romaji", "thumb", "photo_path", "bio",
                      "source", "source_url", "status"):
                if not str(kd.get(f) or "").strip() and str(dd.get(f) or "").strip():
                    sets.append(f"{f}=?")
                    vals.append(dd[f])

            alias = _merge_alias_text(kd.get("alias"), kd.get("name"),
                                      dd.get("name"), dd.get("alias"))
            if alias != (kd.get("alias") or ""):
                sets.append("alias=?")
                vals.append(alias)

            meta = _merge_meta_text(kd.get("meta"), dd.get("meta"))
            if meta != (kd.get("meta") or ""):
                sets.append("meta=?")
                vals.append(meta)

            if sets:
                conn.execute(f"UPDATE people SET {', '.join(sets)} WHERE id=?",
                             vals + [keep_id])
            conn.execute("DELETE FROM people WHERE id=?", (drop_id,))
            conn.commit()
            return {"ok": True, "keep_id": keep_id, "drop_id": drop_id, "moved": moved,
                    "fields": len(sets), "alias": alias}
        finally:
            conn.close()


#: 别名拆分类（与 actorcheck._ALIAS_SEP 同口径，但这边不能反向 import 检测层）
_ALIAS_SPLIT = re.compile(r"[、，,／/|｜;；・･]+")


def _merge_alias_text(keep_alias, keep_name, drop_name, drop_alias) -> str:
    out, seen = [], set()
    for src in (keep_alias, drop_name, drop_alias):
        for t in _ALIAS_SPLIT.split(str(src or "")):
            t = t.strip()
            if not t or len(t) < 2 or any(x in t for x in ("編集", "データ")):
                continue
            key = t.casefold()
            if key == str(keep_name or "").strip().casefold() or key in seen:
                continue
            seen.add(key)
            out.append(t)
    return "、".join(out[:40])


def _merge_meta_text(keep_meta, drop_meta) -> str:
    """meta 按键补齐（keep 已有的键不动），非法 JSON 时退化为「keep 原样」。"""
    try:
        km = json.loads(keep_meta) if keep_meta else {}
        dm = json.loads(drop_meta) if drop_meta else {}
    except Exception:
        return keep_meta or ""
    if not isinstance(km, dict) or not isinstance(dm, dict):
        return keep_meta or ""
    changed = False
    for key, val in dm.items():
        if val in (None, "") or km.get(key):
            continue
        km[key] = val
        changed = True
    if not changed:
        return keep_meta or ""
    try:
        return json.dumps(km, ensure_ascii=False)
    except Exception:
        return keep_meta or ""


# v1.15.0：决定「一条记录是独立影片、还是某部影片的分片/分集」的结构字段。
# 这四个字段与 mode 无关，永远比对写入（见 upsert_media_by_path）。
_STRUCT_COLS = ("kind", "parent_id", "season", "episode")


def media_id_by_path(fp: str):
    with _LOCK:
        conn = get_conn()
        try:
            r = conn.execute("SELECT id FROM media WHERE file_path=?", (fp,)).fetchone()
            return r["id"] if r else None
        finally:
            conn.close()


def media_paths_under(root: str) -> list:
    """取某条路径（含整个子树）下**已入库**的 file_path 列表。

    扫描器用它算「减少」：这一遍在磁盘上没见到的索引条目 = 文件已被删 / 移走。
    刻意用 `substr` 而不是 `LIKE '前缀%'` —— 媒体路径里普遍带下划线 `_`，
    而 LIKE 把 `_` 当「任意单字符」通配符，会**多算**一批同长度的旁支路径，
    报出来的「减少」就成了假数。substr 是逐字符精确比较，不存在这个问题。
    """
    pre = os.path.abspath(root).rstrip("\\/") + os.sep
    with _LOCK:
        conn = get_conn()
        try:
            return [r["file_path"] for r in conn.execute(
                "SELECT file_path FROM media WHERE substr(file_path,1,?)=?",
                (len(pre), pre)).fetchall()]
        finally:
            conn.close()


def upsert_media_by_path(mode: str = "overwrite", **fields) -> int:
    """按 file_path 去重写入，返回 media.id（薄封装，语义见 upsert_media_state）。"""
    return upsert_media_state(mode, **fields)[0]


def upsert_media_state(mode: str = "overwrite", **fields):
    """按 file_path 去重写入，返回 `(media.id, state)`。

    v2.0.5：多返回一个 state，供扫描界面的「新增 / 变更」实时计数用 ——
    `"new"` 库里没有这条（新增）/ `"changed"` 有且这次确实改了内容 / `"same"` 有但一字未动。
    `overwrite` 现在也**只写真正变了的列**（原先无条件整行 UPDATE）：结果一样，
    但少写了绝大多数「其实没变」的条目，并让 state 能如实反映「这一遍到底改没改」。

    mode:
      - "overwrite": 全量覆盖（默认，兼容旧行为）。
      - "new":        仅当文件为新增、或 file_mtime 变化(被修改)时才更新。
      - "fill":       仅补充缺失(空)字段，不覆盖已有非空值。

    v1.15.0：`_STRUCT_COLS`（kind / parent_id / season / episode）**忽略 mode 一律比对写入**。
    否则用户把 cd1…cd5 归组后，只有「扫描全部并覆盖」能生效，`new`（mtime 没变）与 `fill`
    （字段非空就不写）都会让老记录一直停在「各自当成一部电影」的状态。
    """
    with _LOCK:
        conn = get_conn()
        try:
            fp = fields.get("file_path")
            _r = conn.execute("SELECT * FROM media WHERE file_path=?", (fp,)).fetchone() if fp else None
            row = dict(_r) if _r is not None else None
            mid = row["id"] if row else None
            if mid:
                # 结构字段：值确实变了才写
                struct = {c: fields[c] for c in _STRUCT_COLS
                          if c in fields and row.get(c) != fields[c]}
                if mode == "new":
                    cur_m = fields.get("file_mtime")
                    old_m = row.get("file_mtime")
                    if cur_m is not None and old_m is not None and abs(float(cur_m) - float(old_m)) < 1:
                        if struct:
                            sets = ",".join(f"{c}=?" for c in struct)
                            conn.execute(f"UPDATE media SET {sets} WHERE id=?",
                                         list(struct.values()) + [mid])
                            conn.commit()
                            return mid, "changed"   # 只改了结构字段（如重新归组）
                        return mid, "same"          # 未变更，跳过
                if mode == "fill":
                    cols, vals = list(struct), list(struct.values())
                    for c, v in fields.items():
                        if c == "id" or c in struct or v in (None, ""):
                            continue
                        old = row.get(c)
                        if old in (None, "", 0):
                            cols.append(c)
                            vals.append(v)
                    if cols:
                        sets = ",".join(f"{c}=?" for c in cols)
                        conn.execute(f"UPDATE media SET {sets} WHERE id=?", vals + [mid])
                        conn.commit()
                        return mid, "changed"
                    return mid, "same"
                # overwrite / new(mtime 变了)：只写真正变了的列（值一样就不写）
                cols = [c for c in fields if c != "id" and row.get(c) != fields[c]]
                if cols:
                    sets = ",".join(f"{c}=?" for c in cols)
                    conn.execute(
                        f"UPDATE media SET {sets} WHERE id=?",
                        [fields[c] for c in cols] + [mid],
                    )
                    conn.commit()
                    return mid, "changed"
                return mid, "same"
            cols = list(fields.keys())
            ph = ",".join("?" for _ in cols)
            cur = conn.execute(
                f"INSERT INTO media({','.join(cols)}) VALUES({ph})",
                [fields[c] for c in cols],
            )
            mid = cur.lastrowid
            conn.commit()
            return mid, "new"
        finally:
            conn.close()


def clear_media_people(media_id: int) -> None:
    with _LOCK:
        conn = get_conn()
        try:
            conn.execute("DELETE FROM media_people WHERE media_id=?", (media_id,))
            conn.commit()
        finally:
            conn.close()


# ---------------- v1.15.0：选集（分片）与索引清理 ----------------

def children_of(parent_id: int):
    """取某部影片的分片/分集，按序号升序 —— 详情页「选集」用。"""
    if not parent_id:
        return []
    with _LOCK:
        conn = get_conn()
        try:
            return [dict(r) for r in conn.execute(
                "SELECT * FROM media WHERE parent_id=? "
                "ORDER BY IFNULL(season,1), IFNULL(episode,9999), id",
                (int(parent_id),)).fetchall()]
        finally:
            conn.close()


def parts_counts(ids):
    """批量取「这批判片各自有几个分片」→ {media_id: n}。一次 GROUP BY，不是逐个查。"""
    ids = [i for i in (ids or []) if i]
    if not ids:
        return {}
    out = {}
    with _LOCK:
        conn = get_conn()
        try:
            for chunk in _chunks(ids):
                ph = ",".join("?" * len(chunk))
                for r in conn.execute(
                        f"SELECT parent_id, COUNT(*) c FROM media "
                        f"WHERE parent_id IN ({ph}) GROUP BY parent_id", chunk).fetchall():
                    out[r["parent_id"]] = r["c"]
        finally:
            conn.close()
    return out


def delete_media(media_id: int) -> int:
    """删除一条媒体记录（含其关联演员）。**不动磁盘文件。** 返回删掉的关联行数。

    v2.0.11（反馈 1）：删完顺带重算 people.works —— 删掉的可能正是某个分片
    （parent_id 非空），触发器却按「一条关联 = 一部作品」给它 -1，会越删越偏。
    """
    with _LOCK:
        conn = get_conn()
        try:
            n = conn.execute("SELECT COUNT(*) c FROM media_people WHERE media_id=?",
                             (media_id,)).fetchone()["c"]
            conn.execute("DELETE FROM media_people WHERE media_id=?", (media_id,))
            conn.execute("DELETE FROM media WHERE id=?", (media_id,))
            _recount_people_works(conn)
            conn.commit()
            return n
        finally:
            conn.close()


def update_media_fields(media_id: int, **fields) -> None:
    """更新媒体记录的部分字段（v1.15.0 分组 / 失效清理用）。

    只写入给出的键，空值（None/""）也会覆盖成空 —— 分组时要把旧 parent_id 清回 NULL，
    必须能显式置空，不能用 upsert 的「非空才写」语义。
    """
    fields = {k: v for k, v in fields.items() if k not in ("id",)}
    if not fields:
        return
    with _LOCK:
        conn = get_conn()
        try:
            sets = ",".join(f"{k}=?" for k in fields)
            conn.execute(f"UPDATE media SET {sets} WHERE id=?",
                         list(fields.values()) + [int(media_id)])
            conn.commit()
        finally:
            conn.close()


def media_for_prune(library: Optional[str] = None, root: Optional[str] = None):
    """取用于「校验文件是否还存在」的最小字段集（id/parent_id/kind/file_path）。

    只挑需要的列，5 万条也不会把 plot 之类的大字段读进内存。
    """
    where, params = [], []
    if library:
        where.append("library=?")
        params.append(library)
    if root:
        where.append("(file_path LIKE ? OR nfo_path LIKE ?)")
        params.extend([root.rstrip("\\/") + "%", root.rstrip("\\/") + "%"])
    sql = ("SELECT id, parent_id, kind, file_path, nfo_path, title, poster FROM media"
           + ((" WHERE " + " AND ".join(where)) if where else ""))
    with _LOCK:
        conn = get_conn()
        try:
            return [dict(r) for r in conn.execute(sql, params).fetchall()]
        finally:
            conn.close()


def media_for_imagescan(library: Optional[str] = None):
    """图像检测（v1.30.0）用：只取判定需要的最小列。

    刻意**不带 plot**：5 万片时那列能占几百 MB，而检测只需要路径。

    `poster/thumb/fanart` 三列来自上一次刮削，是「图上哪儿去了」的第一线索；
    真正判定时 `imagedetect.resolve()` 还会拿它们当候选之一。
    """
    if library:
        sql = ("SELECT id, title, library, file_path, nfo_path, poster, thumb, fanart "
               "FROM media WHERE library=? ORDER BY sort_title")
        params = (library,)
    else:
        sql = ("SELECT id, title, library, file_path, nfo_path, poster, thumb, fanart "
               "FROM media")
        params = ()
    with _LOCK:
        conn = get_conn()
        try:
            return [dict(r) for r in conn.execute(sql, params).fetchall()]
        finally:
            conn.close()


def count_for_prune(library: Optional[str] = None, root: Optional[str] = None) -> int:
    rows = media_for_prune(library, root)
    return len(rows)


# ---------------- 智能推荐：向量编辑 / 画像概览（v1.24.0） ----------------
def vector_overrides():
    """读出手动加权的偏好向量：[(dim, key, weight, note, updated), ...]。

    `dim` ∈ tag / actor / director / studio / series；weight>0 加强、<0 软排斥、=0 屏蔽。
    这是向量编辑页的**权威来源**（settings.json 里另存一份快照，随配置一起导入导出）。
    """
    with _LOCK:
        conn = get_conn()
        try:
            rows = conn.execute(
                "SELECT dim, key, weight, note, updated FROM vector_overrides "
                "ORDER BY dim, key").fetchall()
            return [tuple(r) for r in rows]
        except sqlite3.Error:
            return []
        finally:
            conn.close()


def set_vector_override(dim: str, key: str, weight, note: str = None):
    """写一条向量权重；weight 传 None → 删除该条。"""
    dim, key = str(dim), str(key)
    with _LOCK:
        conn = get_conn()
        try:
            if weight is None:
                conn.execute("DELETE FROM vector_overrides WHERE dim=? AND key=?",
                             (dim, key))
            else:
                conn.execute(
                    "INSERT INTO vector_overrides (dim, key, weight, note, updated) "
                    "VALUES (?,?,?,?,?) ON CONFLICT(dim, key) DO UPDATE SET "
                    "weight=excluded.weight, note=excluded.note, updated=excluded.updated",
                    (dim, key, float(weight), note, datetime.now().timestamp()))
            conn.commit()
        finally:
            conn.close()


def clear_vector_overrides(dim: str = None):
    """清空向量权重（传 dim 只清某一维度）。"""
    with _LOCK:
        conn = get_conn()
        try:
            if dim:
                conn.execute("DELETE FROM vector_overrides WHERE dim=?", (str(dim),))
            else:
                conn.execute("DELETE FROM vector_overrides")
            conn.commit()
        finally:
            conn.close()


def media_for_insight(library: Optional[str] = None, favorites_only: bool = False):
    """画像概览 / 智能推荐用的**一次全量取数**（只挑分析要的列，5 万条约 1~2 秒）。

    刻意不走 `search_media`：那张表投影 + 分页是为「墙」服务的，分析要的是全量行。

    v1.24.1（反馈 4）：`favorites_only` 支持把统计范围收窄到「我的收藏」。
    **注意这里的列是分析专用投影，没有 poster / file_path** —— 拿这些行直接去画卡片
    会全是占位图（v1.24.0 智能推荐墙的根因），要画卡片请用 `media_by_ids()` 回填。
    """
    cols = ("id, title, year, genres, studio, collection, quality, runtime, file_size, "
            "rating, user_rating, favorite, play_count, added_time, added_date, "
            "kind, library")
    # v2.1.4：整表快照缓存（实测 288ms / 5 万条）。智能推荐**每换一批**都要它，
    # 引导向量解析、画像概览也要 —— 原来是三处各扫一遍全表。
    key = ("insight", library or "", bool(favorites_only))
    hit = _cache_get(key)
    if hit is not None:
        return list(hit)          # 浅拷贝：5 万个指针约 0.2ms，远小于重查的 288ms
    where, params = ["parent_id IS NULL"], []
    if library:
        where.append("library=?")
        params.append(library)
    if favorites_only:
        where.append("favorite=1")
    sql = f"SELECT {cols} FROM media WHERE {' AND '.join(where)}"
    with _LOCK:
        conn = get_conn()
        try:
            return _cache_put(key, [dict(r) for r in conn.execute(sql, params).fetchall()])
        finally:
            conn.close()


def media_by_ids(ids, light: bool = True):
    """按 id 批量取**完整** media 行，返回顺序与传入 ids 一致（不存在的跳过）。

    v1.24.1（反馈 1）：智能推荐拿到的行来自 `media_for_insight`，只有分析列，
    没有 poster / fanart / file_path / thumb —— 卡片于是全成占位图、播放按钮也不建。
    推荐结果出炉后用这个函数把 id 换成完整行即可。
    """
    out, seen = [], []
    for i in ids or ():
        try:
            n = int(i)
        except (TypeError, ValueError):
            continue
        if n not in seen:
            seen.append(n)
    if not seen:
        return out
    by_id = {}
    with _LOCK:
        conn = get_conn()
        try:
            for chunk in _chunks(seen, 900):
                marks = ",".join("?" * len(chunk))
                sql = (f"SELECT {_select_cols(light)} FROM media m WHERE m.id IN ({marks})")
                for r in conn.execute(sql, [int(x) for x in chunk]).fetchall():
                    by_id[int(r["id"])] = dict(r)
        finally:
            conn.close()
    for n in seen:
        r = by_id.get(n)
        if r is not None:
            out.append(r)
    return out


def people_links_map(role_type: str = None, media_ids=None):
    """{media_id: [人名, ...]}。用于推荐打分与画像统计（57k 链接一次读完）。"""
    where, params = [], []
    if role_type:
        where.append("p.role_type=?")
        params.append(role_type)
    if media_ids:
        ids = list(media_ids)
        out = {}
        with _LOCK:
            conn = get_conn()
            try:
                for chunk in _chunks(ids, 900):
                    qs = ",".join("?" * len(chunk))
                    sql = ("SELECT mp.media_id, p.name FROM media_people mp "
                           "JOIN people p ON p.id=mp.person_id "
                           f"WHERE mp.media_id IN ({qs})"
                           + ((" AND " + " AND ".join(where)) if where else ""))
                    for mid, name in conn.execute(sql, list(chunk) + params):
                        out.setdefault(mid, []).append(name)
                return out
            finally:
                conn.close()
    sql = ("SELECT mp.media_id, p.name FROM media_people mp "
           "JOIN people p ON p.id=mp.person_id"
           + ((" WHERE " + " AND ".join(where)) if where else ""))
    # v2.1.4：全量关联缓存（54ms × 2，推荐每次建候选池都要 Actor + Director 各一遍）
    key = ("plinks", role_type or "")
    hit = _cache_get(key)
    if hit is not None:
        return dict(hit)
    out = {}
    with _LOCK:
        conn = get_conn()
        try:
            for mid, name in conn.execute(sql, params):
                out.setdefault(mid, []).append(name)
            return _cache_put(key, out)
        finally:
            conn.close()


def people_counts_by_role() -> dict:
    """{'Actor': (人数, 链接数), 'Director': (...)} —— 画像概览头部用。"""
    out = {}
    with _LOCK:
        conn = get_conn()
        try:
            for role, n in conn.execute(
                    "SELECT role_type, COUNT(*) FROM people GROUP BY role_type"):
                out[role or "Other"] = [int(n), 0]
            for role, n in conn.execute(
                    "SELECT p.role_type, COUNT(*) FROM media_people mp "
                    "JOIN people p ON p.id=mp.person_id GROUP BY p.role_type"):
                out.setdefault(role or "Other", [0, 0])[1] = int(n)
        finally:
            conn.close()
    return out


def favorite_people(role_type: str = None):
    """收藏的人（演员/导演）→ 推荐画像的种子。"""
    sql = "SELECT id, name, role_type FROM people WHERE COALESCE(favorite,0)=1"
    params = []
    if role_type:
        sql += " AND role_type=?"
        params.append(role_type)
    with _LOCK:
        conn = get_conn()
        try:
            return [dict(r) for r in conn.execute(sql, params).fetchall()]
        finally:
            conn.close()


def person_work_counts() -> dict:
    """{人名: 作品数} —— 全库每位演员/导演关联的**去重作品数**。

    v1.33.2（反馈）：智能推荐里「收藏的艺人」需要按**稀有度**给权重，否则
    作品数最多的那几位（如 350 部的头部艺人）会垄断推荐结果。这里一次性
    聚合出全库计数（约 7000 人，毫秒级），供 recommend.py 做稀有度折减。
    同名不同人（重名）会合并计数 —— 对「稀有度」这个用途足够了。
    """
    out = {}
    with _LOCK:
        conn = get_conn()
        try:
            for name, n in conn.execute(
                    "SELECT p.name, COUNT(DISTINCT mp.media_id) "
                    "FROM people p JOIN media_people mp ON mp.person_id=p.id "
                    "GROUP BY p.name"):
                out[str(name or "")] = int(n)
        finally:
            conn.close()
    return out

