# -*- coding: utf-8 -*-
"""v2.1.7 预览出图：① 画像概览（高频榜 / 分布 重排后）② 智能推荐（进阶设置收起 / 展开）。

离屏渲染要点（踩过的坑）：
  · 必须先 `show()` 再截图 —— 只 `resize()` 时布局还没跑，几何全是 0；
  · `QWidget.grab()` 是**透明底图**，直接 `convert("RGB")` 会把半透明层显示成纯白，
    所以要先把图 alpha_composite 到一个采样出来的底色上（`to_rgb`）；
  · 画像概览的数据用**造假数据**注入 `_on_insight_done()`，不跑真分析（也不碰真索引）。
"""
import os
import sys
import tempfile
from collections import Counter

from PIL import Image

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["LMC_NO_SYSMON"] = "1"
os.environ["LMC_NO_SPLASH"] = "1"
ROOT = r"E:/【01】自研软件/【26-19】本地影视中心"
sys.path.insert(0, os.path.join(ROOT, "src"))

from PySide6.QtWidgets import QApplication                      # noqa: E402
from PySide6.QtGui import QFontDatabase                         # noqa: E402
from PySide6.QtCore import Qt, QRect                            # noqa: E402

app = QApplication(sys.argv)
for _f in ("C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/msyhbd.ttc"):
    if os.path.exists(_f):
        QFontDatabase.addApplicationFont(_f)

import database as db                                           # noqa: E402
import config as cfg                                            # noqa: E402

TMP = tempfile.mkdtemp(prefix="lmc_render_v217_")
db.db_path = lambda: os.path.join(TMP, "index_data", "media_center.db")
cfg.config_path = lambda: os.path.join(TMP, "settings.json")
cfg._SETTINGS = None
db.init_db()
try:
    import backdrop
    backdrop.auto_apply = lambda w, *a, **k: None
except Exception:
    pass

from main_window import MainWindow, load_style                  # noqa: E402
from ui_settings import SettingsDialog                          # noqa: E402

load_style(app)
OUT = os.path.join(ROOT, "dev", "screenshots")
os.makedirs(OUT, exist_ok=True)


def to_rgb(pix, out_path, fallback=(32, 29, 27)):
    tmp = os.path.join(TMP, "raw.png")
    pix.save(tmp)
    im = Image.open(tmp).convert("RGBA")
    cnt = Counter()
    for y in range(0, im.height, 5):
        for x in range(0, im.width, 7):
            p = im.getpixel((x, y))
            if p[3] > 200:
                cnt[p[:3]] += 1
    bg = cnt.most_common(1)[0][0] if cnt else fallback
    base = Image.new("RGBA", im.size, bg + (255,))
    Image.alpha_composite(base, im).convert("RGB").save(out_path)
    return out_path


class _FakeScr:
    def availableGeometry(self):
        return QRect(0, 0, 2560, 1392)

    def geometry(self):
        return QRect(0, 0, 2560, 1440)


SettingsDialog.screen = lambda self: _FakeScr()

win = MainWindow()
win.setAttribute(Qt.WA_DontShowOnScreen, True)
win.resize(1920, 1080)
win.show()
app.processEvents()

dlg = SettingsDialog(win)
dlg.setAttribute(Qt.WA_DontShowOnScreen, True)
dlg.resize(1320, 960)
dlg.show()


def pump(n=24):
    for _ in range(n):
        app.processEvents()


pump(30)

# ---------------- ① 画像概览：注入造数据 ----------------
FAKE = {
    "overview": {"scope": "Javlibrary", "media": 51537, "favorite": 4210,
                 "actors": 8123, "actor_links": 96211, "directors": 902,
                 "director_links": 21440, "series": 3305, "studios": 713,
                 "tags": 4128, "avg_rating": 3.84, "total_hours": 41234.5,
                 "total_size": 62.4 * 1024 ** 4},
    "line": "你看片的口味很集中：单体系列 + 巨乳 / 成熟题材，片商偏爱 MOODYZ 与 S1。",
    "radar": [("标签", 0.82, "4,128 个不同标签"), ("演员", 0.64, "8,123 位"),
              ("导演", 0.41, "902 位"), ("片商", 0.55, "713 家"),
              ("系列", 0.73, "3,305 个"), ("画质", 0.38, "4K/HD 占比 21%"),
              ("评分", 0.47, "平均 3.84"), ("时长", 0.59, "平均 118 分")],
    "tags": [("単体作品", 1852), ("巨乳", 1694), ("パンスト", 1273), ("中出し", 815),
             ("熟女", 774), ("痴女", 395), ("人妻", 377), ("OL", 357),
             ("緊縛", 298), ("寝取られ", 296), ("スレンダー", 288), ("淫乱", 285),
             ("美少女", 282), ("3P", 269), ("デカチチ", 242), ("女上司", 226)],
    "actors": [("三上悠亜", 43), ("深田えいみ", 31), ("河北彩花", 24), ("篠田ゆう", 20),
               ("波多野結衣", 19), ("天海つばさ", 18), ("希崎ジェシカ", 17),
               ("星美りか", 16), ("水野朝陽", 15), ("葵つかさ", 14),
               ("架乃ゆら", 13), ("相沢みなみ", 12), ("桃乃木かな", 11),
               ("桜井りあ", 10), ("初音みのり", 9), ("Julia", 14)],
    "directors": [("内幕嗣", 112), ("嵐山みちる", 67), ("豆", 53), ("下田", 50),
                  ("赤", 45), ("北", 44), ("ミッキー", 43), ("高橋", 36),
                  ("鳳", 35), ("岡", 33), ("カンパニー", 32), ("大", 30),
                  ("神", 29), ("木", 28), ("AV", 29), ("DA", 28)],
    "studios": [("MOODYZ", 257), ("S1", 185), ("IdeaPocket", 153), ("Madonna", 129),
                ("FALENO", 72), ("SOD", 61), ("プレステージ", 52), ("E-BODY", 38),
                ("OPPAI", 36), ("kawaii", 34), ("ATTACKERS", 32), ("WANZ", 29),
                ("本中", 27), ("TMA", 24), ("DAS", 22), ("MUTEKI", 18)],
    "series": [("単体作品", 230), ("パンスト", 210), ("NTR", 190), ("人妻", 180),
               ("巨乳", 170), ("熟女", 140), ("痴女", 130), ("中出し", 120),
               ("OL", 90), ("女子校生", 80), ("義母", 70), ("温泉", 60),
               ("ナース", 50), ("未亡人", 40), ("痴漢", 30), ("寝取られ", 20)],
    "dist": {
        "画质": [("未标注", 2177), ("4K", 3), ("HD", 2), ("其他", 2), ("1080p", 1)],
        "评分": [("<4", 392), ("4~61,504", 0), ("6~7", 1), ("8~9", 3), ("未评分", 287)],
        "时长": [("<30 分", 1), ("30~60 分", 25), ("60~90 分", 54), ("90~120 分", 489),
                 ("120~180 分", 2, ), ("≥180 分", 136)],
        "年份": [("2015-2019", 301), ("2020-2024", 848), ("2025-2029", 998),
                 ("≤2015", 40)],
        "入库月": [("2026-05", 58), ("2026-06", 140), ("2026-07", 94), ("2026-08", 44),
                   ("2026-09", 34), ("2026-10", 27), ("2026-11", 31), ("2026-12", 35)],
    },
    "cooc": [(("中出し", "単体作品"), 812), (("巨乳", "単体作品"), 640),
             (("パンスト", "OL"), 391), (("熟女", "人妻"), 288)],
}
# 上面「评分」那条是为了压测极端值（数字特别大），正常数据不会这样
FAKE["dist"]["评分"] = [("<4", 392), ("4~6", 1504), ("6~7", 71), ("8~9", 3),
                        ("未评分", 287)]

dlg._show("画像概览")
pump(40)                     # 让页面里那个真分析 worker 先跑完（空库 → 秒回）
dlg._on_insight_done(FAKE)
pump(40)
to_rgb(dlg.grab(), os.path.join(OUT, "v217_insight.png"))
print("saved v217_insight.png")

# ---------------- ② 智能推荐：收起 / 展开 ----------------
dlg._show("智能推荐")
pump(30)
adv = getattr(dlg, "_adv_body", None)
print("进阶区默认可见 =", bool(adv is not None and adv.isVisible()))
to_rgb(dlg.grab(), os.path.join(OUT, "v217_smart_collapsed.png"))
print("saved v217_smart_collapsed.png")

if adv is not None:
    dlg.b_adv.click()
    pump(30)
    print("点击后可见 =", bool(adv.isVisible()), "｜ 按钮文字 =", dlg.b_adv.text())
    to_rgb(dlg.grab(), os.path.join(OUT, "v217_smart_open.png"))
    print("saved v217_smart_open.png  page_h=%d" % adv.height())

# 展开状态是否落进配置（下次打开还开着）
try:
    print("配置里 advanced_open =", cfg.get_settings().recommend.get("advanced_open"))
except Exception as e:
    print("读配置失败:", e)

print("RENDER_DONE")
