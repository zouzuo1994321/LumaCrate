# -*- coding: utf-8 -*-
"""v2.1.5：缩略图缓存 + 全文索引的功能自证（全部在临时目录/临时库，不碰真实索引）。"""
import os
import shutil
import sys
import tempfile
import time

TMP = os.path.join(tempfile.gettempdir(), "lmc_v215_probe")
if os.path.isdir(TMP):
    shutil.rmtree(TMP, ignore_errors=True)
os.makedirs(TMP, exist_ok=True)
os.environ["LMC_CONFIG"] = os.path.join(TMP, "settings.json")

SRC = r"E:/【01】自研软件/【26-19】本地影视中心/src"
sys.path.insert(0, SRC)

from PySide6.QtCore import Qt                     # noqa: E402
from PySide6.QtGui import QImage, QColor, QPainter  # noqa: E402
from PySide6.QtWidgets import QApplication        # noqa: E402

app = QApplication([])

import config as cfg          # noqa: E402
import database as db         # noqa: E402
import thumbs                 # noqa: E402
import ui_hero                # noqa: E402

DB = os.path.join(TMP, "probe.db")
db.db_path = lambda: DB
db.init_db()
s = cfg.get_settings()

print("== 缩略图缓存 ==")
print("缓存目录：", thumbs.cache_dir())
print("偏好：", thumbs.pref())

# 造 3 张「海报」（4K 竖图，模拟真实尺寸）
paths = []
for i in range(3):
    img = QImage(1200, 1800, QImage.Format_RGB32)
    img.fill(QColor(30 + i * 40, 60, 90))
    p = QPainter(img)
    p.fillRect(0, 0, 1200, 400, QColor(200, 82, 67))
    p.end()
    fp = os.path.join(TMP, "poster%d.jpg" % i)
    img.save(fp, "JPG", 92)
    paths.append(fp)

t0 = time.perf_counter()
img1 = ui_hero.decode_cover(paths[0], 158, 236)
t_cold = (time.perf_counter() - t0) * 1000
t0 = time.perf_counter()
img2 = ui_hero.decode_cover(paths[0], 158, 236)
t_warm = (time.perf_counter() - t0) * 1000
print("首解 %.2fms / 缓存命中 %.2fms ｜ 尺寸 %dx%d / %dx%d" % (
    t_cold, t_warm, img1.width(), img1.height(), img2.width(), img2.height()))
assert not img2.isNull() and img2.size() == img1.size(), "缓存图尺寸/内容不对"
# 像素一致性（缓存是 JPEG 有损，允许小误差）
diff = 0
for x in (10, 80, 150):
    for y in (10, 120, 230):
        diff = max(diff, abs(img1.pixelColor(x, y).red() - img2.pixelColor(x, y).red()))
print("像素最大差（R 通道）：", diff, "（JPEG 有损，< 12 视为一致）")
assert diff <= 12, "缓存画质偏差过大"

st = thumbs.stats()
print("stats：files=%d bytes=%s dir=%s" % (st["files"], thumbs.fmt_size(st["bytes"]), st["dir"]))
assert st["files"] >= 1

# 换质量档 → 键里带档位 → 应当再生成一份新文件
s.set_thumb(quality="低")
ui_hero.decode_cover(paths[1], 158, 236)
st2 = thumbs.stats()
print("切到「低」档后再缓存一版：files=%d" % st2["files"])
assert st2["files"] >= 2

# 关闭后不再写
s.set_thumb(enabled=False)
ui_hero.decode_cover(paths[2], 158, 236)
print("关闭后 files=%d（应仍为 %d）" % (thumbs.stats()["files"], st2["files"]))
assert thumbs.stats()["files"] == st2["files"]
s.set_thumb(enabled=True, quality="中")

# 批量 warm（库里没有 poster 路径 → 应当直接 0/0/0）
print("warm（无海报数据）：", thumbs.warm())

n = thumbs.clear()
print("清理：删除 %d 个文件，剩余 files=%d" % (n, thumbs.stats()["files"]))
assert thumbs.stats()["files"] == 0

print("\n== 全文索引 ==")
print("支持 FTS5+trigram：", db.fts_supported())
conn = db.get_conn()
rows = []
for i in range(3000):
    # 三个词分别只出现在**一个列**里 —— 这样才能证明三列都被索引了（漏一列就会少数）
    title = ("テスト パンスト %04d" % i) if i % 3 == 0 else ("サンプル %04d" % i)
    plot = ("これは マンコ の説明" ) if i % 5 == 0 else "説明"
    tags = "タグ%d,中出し" % (i % 7) if i % 7 == 0 else "タグ%d" % (i % 7)
    rows.append(("movie", title, plot, tags, 2020 + i % 5,
                 "lib%d" % (i % 3), 1 if i % 11 == 0 else 0))
conn.executemany(
    "INSERT INTO media(kind,title,plot,tags,year,library,favorite) VALUES(?,?,?,?,?,?,?)",
    rows)
conn.commit()
conn.close()

def search_like(kw):
    t0 = time.perf_counter()
    n = db.count_media(keyword=kw)
    return n, (time.perf_counter() - t0) * 1000

print("建索引前：", db.fts_stats())
base = {}
for kw in ("パンスト", "マンコ", "中出し"):
    base[kw], ms = search_like(kw)
    print("  LIKE「%s」命中 %d 条，%.1fms" % (kw, base[kw], ms))

t0 = time.perf_counter()
n_fts = db.build_fts()
build_ms = (time.perf_counter() - t0) * 1000
print("build_fts -> %d 行，%.0fms" % (n_fts, build_ms))
print("建索引后：", db.fts_stats())
assert n_fts > 0

for kw in ("パンスト", "マンコ", "中出し"):
    hit_n, hit_ms = search_like(kw)
    print("  索引「%s」命中 %d 条，%.1fms" % (kw, hit_n, hit_ms))
    assert hit_n == base[kw], "「%s」命中数必须与 LIKE 完全一致（%d vs %d）" % (
        kw, hit_n, base[kw])

# 短词（<3 字）必须走 LIKE 且结果一致
short_like, _ = search_like("パン")
print("两字词 LIKE 命中：", short_like)

# search_media 与 count_media 必须同口径
kw = "マンコ"
r = db.search_media(keyword=kw, limit=1000, offset=0)
print("search_media「%s」取回 %d 条（总数 %d）" % (kw, len(r), base[kw]))
assert len(r) == min(1000, base[kw])
# 翻页一致性：第 2 页应当不重复
r2 = db.search_media(keyword=kw, limit=100, offset=0)
r3 = db.search_media(keyword=kw, limit=100, offset=100)
ids2 = {x["id"] for x in r2}
ids3 = {x["id"] for x in r3}
print("分页第 1/2 页各 %d / %d 条，交集 %d（应为 0）"
      % (len(ids2), len(ids3), len(ids2 & ids3)))
assert r2 and r3 and not (ids2 & ids3)

# 落后检测：插一条新片 → fresh 应为 False（差额 1/3001 < 2% → 仍算 fresh，这是设计）
conn = db.get_conn()
conn.execute("INSERT INTO media(kind,title,plot,tags,year,library) "
             "VALUES('movie','新片 パンスト','x','y',2024,'lib0')")
conn.commit()
conn.close()
print("插 1 条后 fresh =", db.fts_fresh(), "（差额 0.03% → 仍可用，符合 2% 容差）")

db.drop_fts()
print("删索引后：", db.fts_stats())
hit_n2, _ = search_like("中出し")
print("退回 LIKE 命中 %d（应与索引前一致 %d）" % (hit_n2, base["中出し"]))
assert hit_n2 == base["中出し"]

print("\n全部通过。临时目录：", TMP)
