# -*- coding: utf-8 -*-
"""实测 FTS5 trigram 的体积与速度，决定 P1-3 要不要做。"""
import io
import os
import shutil
import sqlite3
import sys
import tempfile
import time

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

SRC = r"E:/【01】自研软件/【26-19】本地影视中心/index_data/media_center.db"
uri = "file:" + SRC.replace(os.sep, "/") + "?mode=ro"
c = sqlite3.connect(uri, uri=True)
print("非空 plot 行数:", c.execute(
    "SELECT COUNT(*) FROM media WHERE IFNULL(plot,'')<>''").fetchone()[0])
tot = c.execute(
    "SELECT SUM(LENGTH(IFNULL(title,''))), SUM(LENGTH(IFNULL(plot,''))),"
    " SUM(LENGTH(IFNULL(tags,''))) FROM media").fetchone()
print("字符数 title/plot/tags:", tot, " 合计 %.1f MB" % (sum(tot) / 1048576.0))
c.close()

TMP = tempfile.mkdtemp()
dst = os.path.join(TMP, "copy.db")
shutil.copy2(SRC, dst)
d = sqlite3.connect(dst)
base = os.path.getsize(dst) / 1048576.0
print("copy %.1f MB" % base)


def build(cols, name):
    t = time.perf_counter()
    d.execute("CREATE VIRTUAL TABLE IF NOT EXISTS %s USING fts5(%s, content='media',"
              " content_rowid='id', tokenize='trigram')" % (name, cols))
    d.execute("INSERT INTO %s(rowid,%s) SELECT id,%s FROM media" % (name, cols, cols))
    d.commit()
    dt = time.perf_counter() - t
    d.execute("INSERT INTO %s(%s) VALUES('optimize')" % (name, name))
    d.commit()
    sz = os.path.getsize(dst) / 1048576.0
    print("%-10s cols=%-16s 构建 %5.1fs  库 %.1f MB (+%.1f)"
          % (name, cols, dt, sz, sz - base))


build("title,tags", "fts_tt")
build("title,plot,tags", "fts_all")

print("--- 速度对比（单关键词，括号内为命中数）---")
for kw in ("パンスト", "MIDE", "ナース", "三上"):
    t = time.perf_counter()
    n1 = d.execute(
        "SELECT COUNT(*) FROM media m WHERE m.parent_id IS NULL AND"
        " (m.title LIKE ? OR m.plot LIKE ? OR IFNULL(m.tags,'') LIKE ?)",
        ("%" + kw + "%",) * 3).fetchone()[0]
    t1 = (time.perf_counter() - t) * 1000
    t = time.perf_counter()
    n2 = d.execute(
        "SELECT COUNT(*) FROM media m WHERE m.parent_id IS NULL AND m.id IN"
        " (SELECT rowid FROM fts_tt WHERE fts_tt MATCH ?)", (kw,)).fetchone()[0]
    t2 = (time.perf_counter() - t) * 1000
    t = time.perf_counter()
    n3 = d.execute(
        "SELECT COUNT(*) FROM media m WHERE m.parent_id IS NULL AND m.id IN"
        " (SELECT rowid FROM fts_all WHERE fts_all MATCH ?)", (kw,)).fetchone()[0]
    t3 = (time.perf_counter() - t) * 1000
    print("%-10s LIKE %5d/%6.1fms   fts_tt %5d/%6.1fms   fts_all %5d/%6.1fms"
          % (kw, n1, t1, n2, t2, n3, t3))
d.close()
print("DONE")
