# -*- coding: utf-8 -*-
"""v2.0.15 调研：把「扫描新添加和修改的」的时间花在哪了 —— 真机实测，不猜。

只读：不写库、不碰任何文件（除了读 nfo / stat）。

测量项：
  ① 盘符类型（本地 / 网络映射 / 可移动）—— 决定「每次 syscall 的单价」；
  ② `os.walk` 枚举速度（目录/秒）—— 现在的两遍 walk 各要多久；
  ③ 单条目「已存在且没变」时现在到底做了多少次系统调用（拆开数）；
  ④ `os.scandir` 的 DirEntry 能不能白拿 size/mtime（Windows 上应该能）；
  ⑤ nfo 解析耗时（ElementTree）；
  ⑥ 库的真实规模（库里多少条、多少条带 poster）。
"""
import ctypes
import json
import os
import statistics
import sys
import time

ROOT = r"E:\【01】自研软件\【26-19】本地影视中心"
sys.path.insert(0, os.path.join(ROOT, "src"))

CFG = os.path.join(ROOT, "settings.json")
SAMPLE_DIRS = 240          # walk 采样多少个「含视频的目录」就收手
print("=" * 70)
print("① 盘符类型")
k32 = ctypes.windll.kernel32
TYPE_CN = {0: "未知", 1: "无根目录", 2: "可移动", 3: "本地磁盘", 4: "网络映射", 5: "光驱", 6: "内存盘"}
for drive in ("X:", "Y:", "E:", "Z:"):
    t = k32.GetDriveTypeW(drive + "\\")
    print("   %s -> %s (%s)" % (drive, t, TYPE_CN.get(t, "?")))

libs = json.load(open(CFG, encoding="utf-8")).get("libraries") or []
paths = []
for L in libs:
    for p in (L.get("paths") or []):
        if os.path.isdir(p):
            paths.append((L.get("name"), p))


def walk_stats(root, max_dirs=SAMPLE_DIRS):
    """走一遍，返回 (扫到的目录数, 含视频的目录数, 耗时)。"""
    t0 = time.perf_counter()
    n_dir = n_vid = 0
    for dirpath, dirnames, filenames in os.walk(root):
        n_dir += 1
        low = [f.lower() for f in filenames]
        if any(x.endswith((".mp4", ".mkv", ".avi", ".wmv", ".ts", ".m2ts", ".mov"))
               for x in low):
            n_vid += 1
        if n_vid >= max_dirs:
            break
    return n_dir, n_vid, time.perf_counter() - t0


print()
print("② os.walk 枚举速度（每个库取前 %d 个含视频目录就收手）" % SAMPLE_DIRS)
samples = []
for name, p in paths[:4]:
    n_dir, n_vid, dt = walk_stats(p)
    per = (dt / n_dir * 1000) if n_dir else 0
    samples.append((name, n_dir, n_vid, dt, per))
    print("   %-22s 目录 %5d  含片 %4d  %6.2fs  → 每目录 %.3f ms" % (name, n_dir, n_vid, dt, per))
if samples:
    avg = statistics.mean(s[4] for s in samples)
    print("   平均每目录 %.3f ms  ⇒ 4.9 万个目录走一遍约 %.1f 秒（两遍 = ×2）"
          % (avg, avg * 48879 / 1000))

print()
print("③ 单条目「没变」时现在做了多少次系统调用 / 各要多久（真采样 40 个目录）")
mm_ns = {}


def stopwatch(label, fn):
    t = time.perf_counter()
    for _ in range(20):
        fn()
    dt = (time.perf_counter() - t) / 20
    mm_ns.setdefault(label, []).append(dt)
    return dt


probe_dirs = []
for name, p in paths[:3]:
    for dirpath, dirnames, filenames in os.walk(p):
        vids = [f for f in filenames if f.lower().endswith((".mp4", ".mkv", ".wmv", ".ts", ".m2ts"))]
        if vids and any(f.lower() == "movie.nfo" for f in filenames):
            probe_dirs.append((dirpath, vids))
            if len(probe_dirs) >= 40:
                break
    if len(probe_dirs) >= 40:
        break

if probe_dirs:
    d0, vids0 = probe_dirs[0]
    vid0 = os.path.join(d0, vids0[0])
    nfo0 = os.path.join(d0, "movie.nfo")
    for label, fn in (
        ("os.listdir(目录)", lambda: os.listdir(d0)),
        ("os.scandir+stat(目录)", lambda: [(e.name, e.stat().st_size) for e in os.scandir(d0)]),
        ("os.path.getsize(视频)", lambda: os.path.getsize(vid0)),
        ("os.path.getmtime(视频)", lambda: os.path.getmtime(vid0)),
        ("open(nfo).read()", lambda: open(nfo0, "rb").read()),
        ("os.path.exists(不存在的图)×28",
         lambda: [os.path.exists(os.path.join(d0, "x%d.jpg" % i)) for i in range(28)]),
    ):
        try:
            print("   %-28s %.3f ms" % (label, stopwatch(label, fn) * 1000))
        except OSError as e:
            print("   %-28s 跳过（%s）" % (label, e))

    # ④ scandir 的 stat 是不是「白拿」
    t = time.perf_counter()
    for _ in range(20):
        with os.scandir(d0) as it:
            rows = [(e.name, e.is_file(), e.stat().st_size, e.stat().st_mtime) for e in it]
    dt_scandir = (time.perf_counter() - t) / 20
    t = time.perf_counter()
    for _ in range(20):
        names = os.listdir(d0)
        rows2 = []
        for nm in names:
            fp = os.path.join(d0, nm)
            try:
                st = os.stat(fp)
                rows2.append((nm, st.st_size, st.st_mtime))
            except OSError:
                pass
    dt_listdir = (time.perf_counter() - t) / 20
    print("   scandir 一次拿全(size+mtime) %.3f ms ／ listdir+逐个 stat %.3f ms  → 快 %.1f 倍"
          % (dt_scandir * 1000, dt_listdir * 1000, dt_listdir / max(dt_scandir, 1e-9)))

    # ⑤ nfo 解析
    import nfo as nfo_mod
    t = time.perf_counter()
    for d, _v in probe_dirs:
        nfo_mod.parse_movie(os.path.join(d, "movie.nfo"))
    dt_nfo = (time.perf_counter() - t) / len(probe_dirs)
    print()
    print("⑤ nfo 解析（%d 个样本）平均 %.3f ms/条 ⇒ 4.9 万条约 %.1f 秒"
          % (len(probe_dirs), dt_nfo * 1000, dt_nfo * 48879))

print()
print("⑥ 库规模 / 索引现状")
dbp = os.path.join(ROOT, "index_data", "media_center.db")
if os.path.exists(dbp):
    import sqlite3
    con = sqlite3.connect("file:%s?mode=ro" % dbp.replace("\\", "/"), uri=True)
    try:
        for q, label in (
            ("SELECT COUNT(*) FROM media", "media 行数"),
            ("SELECT COUNT(*) FROM media WHERE library='Javlibrary'", "Javlibrary 行数"),
            ("SELECT COUNT(*) FROM media_people", "media_people 行数"),
            ("SELECT COUNT(*) FROM people", "people 行数"),
            ("SELECT COUNT(*) FROM media WHERE file_mtime IS NULL", "缺 file_mtime"),
        ):
            print("   %-22s %s" % (label, con.execute(q).fetchone()[0]))
        row = con.execute("SELECT COUNT(*), AVG(file_size) FROM media WHERE file_size>0").fetchone()
        print("   平均体积             %.0f MB" % ((row[1] or 0) / 1048576))
        print("   index 列表:")
        for r in con.execute("SELECT name, tbl_name FROM sqlite_master WHERE type='index'"):
            print("      ", r[0], "on", r[1])
    finally:
        con.close()
else:
    print("   没有找到 %s" % dbp)
print("=" * 70)
