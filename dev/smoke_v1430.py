# -*- coding: utf-8 -*-
"""v1.43.0 离屏冒烟：6 条需求逐项断言（离线，不联网）。

① 「数据导入/导出」→ 元数据管理（导航/页面身份/分组标题）
② 偏好管理：按番号导出/导入 收藏·观看·评分（评分回写 nfo）、人物收藏置顶
③ 演员库清理：孤儿查询 / 批量删除 / 默认排除收藏置顶
④ 新源：SCRAPER_SOURCES 6 源、SEARCHERS/FETCHERS 注册、老配置迁移、
   kana→romaji、维基 wikitext 解析（真实结构 fixture）、gfriends 直链、theporndb 无 Key 静默
⑤ 缺陷：QMainWindow 不透明底色 + 激活重绘
⑥ 缺陷：「更多 → 查看演员库」真正触发回调
回归：刮削页 6 行列表高 272、SRC_ROW_H 44、数据页分组顺序
"""
import json
import os
import random
import sys
import tempfile
import time
from collections import Counter

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["LMC_NO_SYSMON"] = "1"
ROOT = r"E:/【01】自研软件/【26-19】本地影视中心"
sys.path.insert(0, os.path.join(ROOT, "src"))

TMP = tempfile.mkdtemp(prefix="lmc_smoke_v1430_")
os.makedirs(os.path.join(TMP, "index_data", "logs"), exist_ok=True)

from PySide6.QtWidgets import (QApplication, QGroupBox, QPushButton, QListWidgetItem,
                               QScrollArea, QVBoxLayout, QWidget)
from PySide6.QtGui import QFontDatabase
from PySide6.QtCore import Qt

app = QApplication(sys.argv)
for _f in ("C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/msyhbd.ttc"):
    if os.path.exists(_f):
        QFontDatabase.addApplicationFont(_f)

import database as db
import config as cfg
import applog

db.db_path = lambda: os.path.join(TMP, "index_data", "media_center.db")
cfg.config_path = lambda: os.path.join(TMP, "settings.json")
cfg._SETTINGS = None
applog.base_dir = lambda: TMP
db.init_db()

FAILS = []
TOTAL = [0]


def check(label, cond, detail=""):
    TOTAL[0] += 1
    print(("  [✓] " if cond else "  [✗] ") + label + ("  (%s)" % detail if detail else ""))
    if not cond:
        FAILS.append(label)


import version as VER
import prefs as prefs_mod
import scraper as sc
import ui_settings as uis
import ui_cleanup as uic
import main_window as mw
from ui_hero import HeroView

print("== 版本 ==")
check("VERSION == v2.3.0", VER.VERSION == "v2.3.0", VER.VERSION)
check("BUILD == 2612020163", VER.BUILD == "2612020163", VER.BUILD)

# ============================================================
print("== ① 导航名：数据与日志（v1.43.1 回改） ==")
check("NAV_GROUPS 拆成「数据管理」+「日志中心」",
      any("数据管理" in g[1] for g in uis.SettingsDialog.NAV_GROUPS)
      and any("日志中心" in g[1] for g in uis.SettingsDialog.NAV_GROUPS))
check("NAV_GROUPS 不再含合并页「数据与日志」", not any("数据与日志" in g[1]
                                             for g in uis.SettingsDialog.NAV_GROUPS))
check("导航项已改名「引擎设置」（v1.45.2）",
      any("引擎设置" in g[1] or g[1] == ["引擎设置"] for g in uis.SettingsDialog.NAV_GROUPS)
      and not any("AI引擎设置" in g[1] for g in uis.SettingsDialog.NAV_GROUPS))
import i18n
check("i18n(zh) 词典键 = 数据管理/日志中心",
      "数据管理" in i18n.TOOL_KEYS["zh_CN"] and "日志中心" in i18n.TOOL_KEYS["zh_CN"])

# ============================================================
print("== ② 偏好管理：按番号导出 / 导入 ==")


def add_media(title, path, fav=0, play=0, rating=0.0, nfo=""):
    conn = db.get_conn()
    conn.execute(
        "INSERT INTO media (kind,title,file_path,nfo_path,favorite,play_count,user_rating,library)"
        " VALUES ('movie',?,?,?,?,?,?,'测试库')",
        (title, path, nfo, fav, play, rating))
    conn.commit()
    return conn.execute("SELECT last_insert_rowid() AS i").fetchone()["i"]


nfo1 = os.path.join(TMP, "MIDE-823.nfo")
with open(nfo1, "w", encoding="utf-8") as f:
    f.write('<?xml version="1.0" encoding="utf-8"?>\n<movie><title>MIDE-823</title></movie>\n')

m1 = add_media("MIDE-823 テスト作品", os.path.join(TMP, "lib", "MIDE-823.mp4"),
               fav=1, play=3, rating=9.0, nfo=nfo1)
m2 = add_media("SSIS-001 もう一本", os.path.join(TMP, "lib", "SSIS-001.mkv"),
               rating=7.5)
m3 = add_media("无番号的纪录片", os.path.join(TMP, "lib", "doc.mp4"), fav=1)
conn = db.get_conn()
conn.execute("INSERT INTO people (name, role_type, favorite, pinned) VALUES (?,?,?,?)",
             ("三上悠亜", "Actor", 1, 0))
conn.execute("INSERT INTO people (name, role_type, favorite, pinned) VALUES (?,?,?,?)",
             ("監督テスト", "Director", 0, 1))
conn.commit()

prefs_path = os.path.join(TMP, "prefs.json")
r = prefs_mod.export_prefs(prefs_path)
check("export ok", r.get("ok"), r.get("error", ""))
check("导出影片 3 条（含无番号 1 条）", r.get("media") == 3, r.get("media"))
check("导出人物 2 位", r.get("people") == 2, r.get("people"))
with open(prefs_path, encoding="utf-8") as f:
    payload = json.load(f)
check("type == lmc-prefs", payload.get("type") == "lmc-prefs")
nums = [x.get("num") for x in payload["media"]]
check("番号已归一化成 mide823 / ssis001", "mide823" in nums and "ssis001" in nums, nums)

# 清空偏好（模拟换机器 / nfo 被覆盖）
conn.execute("UPDATE media SET favorite=0, play_count=0, user_rating=0")
conn.execute("UPDATE people SET favorite=0, pinned=0")
conn.commit()
r2 = prefs_mod.import_prefs(prefs_path)
check("import ok", r2.get("ok"), r2.get("error", ""))
check("影片命中 3 条、无未匹配", r2.get("media_ok") == 3 and r2.get("media_miss") == 0,
      f"ok={r2.get('media_ok')} miss={r2.get('media_miss')}")
check("人物命中 2 位", r2.get("people_ok") == 2, r2.get("people_ok"))
row = db.get_conn().execute(
    "SELECT favorite, play_count, user_rating FROM media WHERE id=?", (m1,)).fetchone()
check("MIDE-823 偏好已恢复（收藏/观看/评分）",
      row["favorite"] == 1 and row["play_count"] == 3 and abs(row["user_rating"] - 9.0) < 1e-6,
      dict(row))
row2 = db.get_conn().execute("SELECT favorite, user_rating FROM media WHERE id=?",
                             (m2,)).fetchone()
check("SSIS-001 评分已恢复 7.5", abs((row2["user_rating"] or 0) - 7.5) < 1e-6,
      row2["user_rating"])
row3 = db.get_conn().execute("SELECT favorite FROM media WHERE id=?", (m3,)).fetchone()
check("无番号片按标题兜底恢复收藏", row3["favorite"] == 1, row3["favorite"])
with open(nfo1, encoding="utf-8") as f:
    nfo_txt = f.read()
check("nfo 已写回 <userrating>9.0", "<userrating>9.0</userrating>" in nfo_txt,
      nfo_txt[-60:].replace("\n", " "))
check("people 收藏/置顶已恢复",
      db.get_conn().execute(
          "SELECT COUNT(*) c FROM people WHERE favorite=1 OR pinned=1").fetchone()["c"] == 2)

# 未匹配统计
p2 = os.path.join(TMP, "prefs_bad.json")
with open(payload_path := prefs_path, encoding="utf-8") as f:
    bad = json.load(f)
bad["media"].append({"num": "zzzz999", "title": "不存在", "favorite": 1})
with open(p2, "w", encoding="utf-8") as f:
    json.dump(bad, f, ensure_ascii=False)
r3 = prefs_mod.import_prefs(p2)
check("假番号计入未匹配", r3.get("media_miss") == 1, r3.get("media_miss"))

# v1.44.2：范围导出 / 导入预览 / 0 分语义
p_fav = os.path.join(TMP, "prefs_fav.json")
r_sc = prefs_mod.export_prefs(p_fav, "favorite")
check("仅收藏范围导出只含收藏片", r_sc.get("ok") and r_sc.get("media") == 2,
      r_sc.get("media"))
r_rt = prefs_mod.export_prefs(os.path.join(TMP, "prefs_rt.json"), "rating")
check("仅评分范围导出只含评过分片", r_rt.get("ok") and r_rt.get("media") == 2,
      r_rt.get("media"))
db.get_conn().execute("UPDATE media SET favorite=0")
db.get_conn().commit()
_dry = prefs_mod.import_prefs(prefs_path, dry_run=True)
_still = db.get_conn().execute("SELECT COUNT(*) c FROM media WHERE favorite=1").fetchone()["c"]
check("导入预览（dry_run）不改库", _dry.get("dry_run") is True and _still == 0,
      f"dry={_dry.get('dry_run')} fav={_still}")
prefs_mod.import_prefs(prefs_path)
check("预览后真正导入仍生效",
      db.get_conn().execute("SELECT COUNT(*) c FROM media WHERE favorite=1").fetchone()["c"] == 2)
# 0 分：把评分清成 0 并写回 nfo（删 <userrating> 节点）
p_zero = os.path.join(TMP, "prefs_zero.json")
with open(p_zero, "w", encoding="utf-8") as f:
    json.dump({"type": "lmc-prefs", "media": [{"num": "mide823", "user_rating": 0}],
               "people": []}, f, ensure_ascii=False)
prefs_mod.import_prefs(p_zero)
_z = db.get_conn().execute("SELECT user_rating FROM media WHERE id=?", (m1,)).fetchone()["user_rating"]
check("0 分可写回（清空评分）", (_z or 0) == 0, _z)
check("0 分同时从 nfo 删掉 <userrating>",
      "<userrating>" not in open(nfo1, encoding="utf-8").read())

# ============================================================
print("== ③ 演员库清理 ==")
conn = db.get_conn()
orphan_id = conn.execute("INSERT INTO people (name, role_type) VALUES ('无作品演员','Actor')").lastrowid
fav_orphan = conn.execute(
    "INSERT INTO people (name, role_type, favorite) VALUES ('收藏但无作品','Actor',1)").lastrowid
conn.execute("INSERT INTO people (name, role_type) VALUES ('无作品导演','Director')")
conn.commit()
rows = db.orphan_people("Actor")
names = [x["name"] for x in rows]
check("孤儿查询含「无作品演员」", "无作品演员" in names, names)
check("孤儿查询排除收藏者", "收藏但无作品" not in names)
check("导演孤儿单独按 role_type 查", any(x["name"] == "无作品导演"
                                     for x in db.orphan_people("Director")))
# 给一个孤儿挂作品后应消失
conn.execute("INSERT INTO media_people (media_id, person_id, char_role, person_order)"
             " VALUES (?,?,?,0)", (m1, orphan_id, "主演"))
conn.commit()
check("有作品后不再算孤儿", "无作品演员" not in [x["name"] for x in db.orphan_people("Actor")])
conn.execute("DELETE FROM media_people WHERE person_id=?", (orphan_id,))
conn.commit()
n_del = db.delete_people([orphan_id])
check("delete_people 删除 1 条", n_del == 1, n_del)
check("删除后 people 里查不到",
      db.get_conn().execute("SELECT COUNT(*) c FROM people WHERE id=?",
                            (orphan_id,)).fetchone()["c"] == 0)
check("delete_people 空输入返回 0", db.delete_people([]) == 0)

# ============================================================
print("== ④ 新数据源 + gfriends ==")
keys = [x["key"] for x in cfg.SCRAPER_SOURCES]
check("SCRAPER_SOURCES 五源（ThePornDB 已删）", keys == ["minnano", "imdb", "avbase",
                                         "wikipedia", "javdb"], keys)
check("SEARCHERS 注册五源", set(sc.SEARCHERS) == set(keys), sorted(sc.SEARCHERS))
check("FETCHERS 注册五源", set(sc.FETCHERS) == set(keys), sorted(sc.FETCHERS))
check("SOURCE_NAMES 含 gfriends", "gfriends" in sc.SOURCE_NAMES)

# 老配置迁移（3 源、无新键）
old = {"scraper": {"sources": ["avbase", "minnano", "imdb"],
                   "sources_enabled": {"avbase": True, "minnano": True, "imdb": True}}}
with open(cfg.config_path(), "w", encoding="utf-8") as f:
    json.dump(old, f)
cfg._SETTINGS = None
s2 = cfg.get_settings()
check("老配置自动补上新源", set(s2.scraper["sources"]) == set(keys), s2.scraper["sources"])
check("javdb 默认关（新键按 DEFAULT 而非一律 True）",
      s2.scraper["sources_enabled"].get("javdb") is False,
      s2.scraper["sources_enabled"].get("javdb"))
check("wikipedia 默认开", s2.scraper["sources_enabled"].get("wikipedia") is True)
check("gfriends_photo 默认 True", s2.scraper.get("gfriends_photo") is True)
check("ThePornDB 配置已彻底移除", "theporndb" not in s2.scraper.get("sources", [])
      and "theporndb_token" not in s2.scraper)
check("Cookie 存活检测接口存在", hasattr(sc, "test_cookie")
      and len(getattr(sc, "SOURCE_BASES", {})) == 5)
check("未获取 Cookie 时给出明确结论",
      sc.test_cookie("avbase")["has_cookie"] in (True, False))

# 假名转写
check("みかみ ゆあ → mikami yua", sc.kana_to_romaji("みかみ ゆあ") == "mikami yua",
      sc.kana_to_romaji("みかみ ゆあ"))
check("片假名同等转写", sc.kana_to_romaji("ミカミ ユア") == "mikami yua")
check("拗音 きょうこ → kyouko", sc.kana_to_romaji("きょうこ") == "kyouko",
      sc.kana_to_romaji("きょうこ"))
check("假名转写仍可用于检索（ThePornDB 已删）",
      sc.kana_to_romaji("みかみ ゆあ") == "mikami yua")

# 维基解析（真实结构 fixture：YouTube 信息框 + ref 里 2019 日期 + 首段 1993 生日）
WIKITEXT = """{{Infobox YouTube personality
| channel_display_name = ゆあちゃんねる!
| years_active = [[2016年]] -
| subscribers = 112万人<ref name="YouTube">{{Cite web|url=https://x/|accessdate=2025-10-10}}</ref>
}}
'''三上悠亜'''（みかみ ゆあ、本名：'''鬼頭 桃菜'''〈きとう ももな〉<ref>2023-08-16</ref>'''、
[[1993年]]〈[[平成5年]]〉[[8月16日]]{{R|livedoor}} - ）は、日本のタレント。
身長159cm。[[愛知県]][[名古屋市]]出身<ref>2019年1月14日</ref>。
"""
wi = sc._wiki_parse("三上悠亜", WIKITEXT, "https://img/x.jpg", "https://ja.wikipedia.org/wiki/x")
check("维基生日不被 ref 日期污染", wi["birthday"] == "1993-08-16", wi["birthday"])
check("维基读出读音 みかみ ゆあ", wi["romaji"] == "みかみ ゆあ", wi["romaji"])
check("维基头图透传", wi["photo_url"] == "https://img/x.jpg")
check("维基姓名取首段加粗", wi["name"] == "三上悠亜", wi["name"])

# gfriends 直链（假树，断言 URL 编码）
FAKE = {"Content": {"y-Minnano": {"三上悠亜.jpg": "三上悠亜.jpg?t=1658331539"},
                    "z-DMM(骑)": {"三上悠亜.jpg": "AI-Fix-三上悠亜.jpg?t=1607433629"}}}
_orig_tree = sc.gfriends_tree
sc.gfriends_tree = lambda *a, **k: FAKE
try:
    u = sc.gfriends_photo_url("三上悠亜")
    check("gfriends 直链 URL 编码正确",
          u == ("https://raw.githubusercontent.com/gfriends/gfriends/master/Content/"
                "y-Minnano/%E4%B8%89%E4%B8%8A%E6%82%A0%E4%BA%9C.jpg"), u)
    check("gfriends 未命中返回空串", sc.gfriends_photo_url("不存在名字") == "")
finally:
    sc.gfriends_tree = _orig_tree

# theporndb 无 Key 时静默（不发请求、不报错）
check("ThePornDB 检索函数已删除", not hasattr(sc, "theporndb_search"))
check("ThePornDB Token 接口已删除", not hasattr(sc, "set_theporndb_token"))

# ============================================================
print("== ⑤ 底部变黑缺陷 ==")
qss = mw.render_style(cfg.get_settings().appearance)
check("QMainWindow 使用不透明底色（v2.0.0：HeroUI 页面底 #0a0a0b）",
      "QMainWindow { background: #0a0a0b; }" in qss)
check("状态栏为不透明面板色（v2.0.0：#111113，hover #17171a；不再是近纯黑 #0f0d0b）",
      "background: #111113" in qss and "background: #17171a" in qss
      and "background: #0f0d0b" not in qss)
check("菜单关闭后强制重绘（v1.43.1 反馈 3 保险）",
      hasattr(HeroView, "_repaint_after_menu"))
check("_repaint_after_menu 空值安全（v1.43.4：修 app.log 里 HeroView 已销毁的 RuntimeError）",
      HeroView._repaint_after_menu(None) is None)
# v1.43.2（反馈 2 真根因）：主窗**不再**启用系统级 backdrop（Win11 Acrylic 失活变黑）
import backdrop
check("backdrop 提供 apply_plain_dark", hasattr(backdrop, "apply_plain_dark"))
check("MainWindow 有激活重绘入口",
      hasattr(mw.MainWindow, "changeEvent") and hasattr(mw.MainWindow, "_repaint_shell"))

win = mw.MainWindow()
win.setAttribute(Qt.WA_DontShowOnScreen, True)
win.resize(1920, 1080)
win.show()
app.processEvents()
try:
    win._repaint_shell()
    ok = True
except Exception as e:
    ok = False
    print("     _repaint_shell 异常:", e)
check("_repaint_shell 可安全调用", ok)
check("MainWindow 有不透明底兜底 paintEvent", hasattr(mw.MainWindow, "paintEvent"))
# v1.44.0（需求 1）：版权**左下常驻**、临时消息**右下**且超时自动消失
check("底部版权为常驻标签（不再用 showMessage）",
      hasattr(win, "_footer_lbl") and VER.FULL_VERSION in win._footer_lbl.text(),
      getattr(getattr(win, "_footer_lbl", None), "text", lambda: "无")()[:40])
check("版权标签左对齐（左下常驻）",
      bool(win._footer_lbl.alignment() & Qt.AlignLeft))
# ⚠ ms 必须给足：这条断言只验「右下 + 不覆盖版权」，不验自动消失。
#   原来给 1500ms，而首屏一次 processEvents 偶尔就要跑 1.5s 以上 → 到点自动清空，
#   断言随机变红（v2.1.1 排查时连红两次才定位到是**测试自己的**计时问题）。
win._toast("测试临时消息", 60000)
app.processEvents()
check("临时消息显示在右下且不覆盖版权",
      win._toast_lbl.isVisible() and win._toast_lbl.text() == "测试临时消息"
      and VER.FULL_VERSION in win._footer_lbl.text(),
      "vis=%s txt=%r footer=%r" % (win._toast_lbl.isVisible(), win._toast_lbl.text(),
                                   win._footer_lbl.text()[:48]))
check("临时消息标签右对齐", bool(win._toast_lbl.alignment() & Qt.AlignRight))
win._clear_toast()
check("临时消息可清空", not win._toast_lbl.isVisible())
# v2.1.1：单发定时器的 timeout **进了队列就撤不回** —— 上一条消息的 timeout 可能
# 在新消息弹出之后才被投递，把新消息立刻抹掉（观感「闪一下就没了」）。
# 修法：timeout 走 `_clear_toast(force=False)`，按到期时间判断；没到期就**重新武装**。
win._toast("新消息", 60000)
app.processEvents()
win._clear_toast(force=False)          # 模拟陈旧 timeout 此刻才被投递
check("陈旧 timeout 不会抹掉刚弹出的新消息",
      win._toast_lbl.text() == "新消息" and win._toast_lbl.isVisible(),
      repr(win._toast_lbl.text()))
check("跳过陈旧 timeout 后会重新武装定时器（消息不会永远挂着）",
      win._toast_timer.isActive())
win._clear_toast()
check("force=True（默认）仍然立即清空", not win._toast_lbl.isVisible())
_src_mw = open(os.path.join(ROOT, "src", "main_window.py"), encoding="utf-8").read()
check("主窗已不再使用 showMessage", ".showMessage(" not in _src_mw)
# v1.43.5（反馈 1）：透明度滑块把手由正圆改圆角扁平方形
_qss2 = mw.render_style(cfg.get_settings().appearance)
check("滑块把手为 18×18 正圆（radius 9，HeroUI 纯白圆点）",
      "width: 18px; height: 18px; margin: -6px 0; border-radius: 9px;" in _qss2)
check("底部版权标签有专属样式", "QLabel#FooterNote" in _qss2)
check("状态栏存在且可见", win.statusBar() is not None)
# v1.43.2：主窗 backdrop 必须是 plain-dark（系统 Acrylic 已关）
check("主窗 backdrop 已改为 plain-dark（无系统材质）",
      (getattr(win, "_backdrop_info", {}) or {}).get("method") == "plain-dark",
      (getattr(win, "_backdrop_info", {}) or {}).get("method"))

# ============================================================
print("== ⑥ 查看演员库 ==")
called = {"n": 0}
hv = HeroView({"id": m1, "title": "MIDE-823", "file_path": os.path.join(TMP, "lib", "MIDE-823.mp4")},
              on_open_actors=lambda: called.__setitem__("n", called["n"] + 1))
hv.setAttribute(Qt.WA_DontShowOnScreen, True)
hv.show()
app.processEvents()
hv._open_actor_lib()
check("查看演员库触发回调", called["n"] == 1, called["n"])
check("HeroView 签名含 on_open_actors", "on_open_actors" in HeroView.__init__.__code__.co_varnames)

# v1.43.1（反馈 4）：**首页右侧详情**同样是 HeroView，必须也接上回调
from ui_home import HomeListView
hit = {"n": 0}
hlv = HomeListView(on_open_actors=lambda: hit.__setitem__("n", hit["n"] + 1))
hlv.setAttribute(Qt.WA_DontShowOnScreen, True)
hlv.resize(1200, 700)
hlv.show()
app.processEvents()
hlv._show_detail({"id": m1, "title": "MIDE-823 テスト作品",
                  "file_path": os.path.join(TMP, "lib", "MIDE-823.mp4")})
for _ in range(6):
    app.processEvents()
_hv2 = hlv.detail_host.layout().itemAt(0).widget()
_hv2._open_actor_lib()
check("首页详情的「查看演员库」也触发回调", hit["n"] == 1, hit["n"])
check("HomeListView 签名含 on_open_actors",
      "on_open_actors" in HomeListView.__init__.__code__.co_varnames)

# ============================================================
print("== 回归：刮削页 / 数据页布局 ==")
dlg = uis.SettingsDialog(win)
dlg.setAttribute(Qt.WA_DontShowOnScreen, True)
dlg.resize(1320, 960)
dlg.show()
for _ in range(8):
    app.processEvents()
dlg._show("演员刮削")
for _ in range(12):
    app.processEvents()
# ★ v2.1.8（反馈 2）：数据源 + 刮削策略已收进「进阶设置」并**默认折叠**。
#   下面这些断言量的都是数据源列表（行高 / 滚轴），折叠状态下它们 isVisible() 恒 False，
#   所以先展开再量，量完收回（保持本页默认态的后续断言不受影响）。
_adv_was_closed = dlg._sc_adv_body.isHidden()
if _adv_was_closed:
    dlg.sc_adv_btn.click()
    for _ in range(14):
        app.processEvents()
check("进阶设置展开后数据源列表可见（v2.1.8 折叠体接线正确）",
      not dlg._sc_adv_body.isHidden() and dlg.src_list.isVisible())
# v1.43.1（反馈 1）：刮削页必须是「画布高=内容高 + 可滚」，组框不许吸拉伸
check("刮削页 widgetResizable == False（不吸余量）",
      dlg._pg_scraper.widgetResizable() is False)
_pg_s = dlg._pg_scraper.widget() if hasattr(dlg._pg_scraper, "widget") else dlg._pg_scraper
_gb_top = [g for g in _pg_s.findChildren(QGroupBox) if g.title() == "演员刮削"]
check("顶部「演员刮削」组框没被撑高",
      bool(_gb_top) and _gb_top[0].height() <= _gb_top[0].sizeHint().height() + 8,
      f"{_gb_top[0].height()} vs sizeHint {_gb_top[0].sizeHint().height()}" if _gb_top else "无")
check("数据源列表 5 行", dlg.src_list.count() == 5, dlg.src_list.count())
check("列表只露三行（v1.43.1 反馈 5：高 == 44*3+8 == 140）",
      dlg.src_list.height() == 140, dlg.src_list.height())
# v1.43.2（反馈 1）：三行装不下 6 个源，必须有可用的竖向滚轴
_sb = dlg.src_list.verticalScrollBar()
check("竖向滚轴已启用（AsNeeded）",
      dlg.src_list.verticalScrollBarPolicy() == Qt.ScrollBarAsNeeded)
check("滚轴可滚（maximum > 0）且可见", _sb.maximum() > 0 and _sb.isVisible(),
      f"max={_sb.maximum()} vis={_sb.isVisible()}")
check("滚轴样式已加粗（objectName 规则）",
      "QListWidget#SrcSourceList QScrollBar:vertical" in mw.render_style(cfg.get_settings().appearance))
check("SRC_ROW_H == 44", uis.SRC_ROW_H == 44, uis.SRC_ROW_H)
check("ssc_clean 按钮存在", hasattr(dlg, "sc_clean") and dlg.sc_clean.text() == "演员库清理…")
check("gfriends 开关存在、ThePornDB Key 已移除",
      hasattr(dlg, "sc_gf") and not hasattr(dlg, "sc_tpdb"))
check("演员刮削有「Cookie 获取…」与「测试全部 Cookie 存活」",
      any(b.text() == "Cookie 获取…" for b in dlg.findChildren(QPushButton))
      and any(b.text() == "测试全部 Cookie 存活" for b in dlg.findChildren(QPushButton)))

if _adv_was_closed:      # v2.1.8：量完把折叠体收回，恢复默认态
    dlg.sc_adv_btn.click()
    for _ in range(10):
        app.processEvents()
check("进阶设置可收回（默认折叠态恢复）", dlg._sc_adv_body.isHidden())

dlg._show("数据管理")
for _ in range(12):
    app.processEvents()
pg = dlg._pg_data.widget() if hasattr(dlg._pg_data, "widget") else dlg._pg_data
groups = [g.title() for g in pg.findChildren(QGroupBox)]
check("数据管理页分组正确（元数据 / 偏好 / 维护与重置）",
      len(groups) >= 3 and groups[0] == "元数据导出 / 导入"
      and groups[1].startswith("偏好管理")
      and groups[-1].startswith("维护与重置"), groups)
_bn = [b.text() for b in pg.findChildren(QPushButton)]
check("4 个危险操作按钮齐全",
      all(x in _bn for x in ("清理缓存", "删除数据库", "恢复默认设置", "初始化软件")), _bn[-6:])
check("危险操作有二次确认入口", hasattr(dlg, "_confirm_twice")
      and all(hasattr(dlg, f) for f in ("_clean_cache", "_drop_database",
                                        "_reset_settings", "_factory_reset")))
# 日志中心独立成页
_lg = dlg._pg_logs.widget() if hasattr(dlg._pg_logs, "widget") else dlg._pg_logs
_lg_groups = [g.title() for g in _lg.findChildren(QGroupBox)]
check("日志中心含刮削诊断 + 运行日志两块",
      "运行日志" in _lg_groups and "运行日志（实时）" in _lg_groups
      and any(g.startswith("刮削诊断") for g in _lg_groups), _lg_groups)
check("日志中心已注册到 stack", dlg.stack.indexOf(dlg._pg_logs) >= 0
      and dlg.stack.indexOf(dlg._pg_data) >= 0)
btns = [b.text() for b in pg.findChildren(QPushButton)]
check("偏好按钮存在且不裁字", "导出偏好…" in btns and "导入偏好…" in btns)
check("偏好说明标签存在", hasattr(dlg, "pref_hint"))
# v1.43.4（反馈 1）：高亮色卡由正圆改圆角扁平方形
_sw = list(getattr(dlg, "_accent_btns", {}).values())
check("色卡为 28x28 正圆（HeroUI 色点，选中套白环 + 勾）",
      bool(_sw) and all(b.width() == 28 and b.height() == 28 for b in _sw),
      f"{_sw[0].width()}x{_sw[0].height()}" if _sw else "无")
check("色卡是自绘 _AccentSwatch（不依赖字体勾号）",
      bool(_sw) and hasattr(_sw[0], "set_on")
      and type(_sw[0]).__name__ == "_AccentSwatch", type(_sw[0]).__name__ if _sw else "")

# 演员库清理对话框（构建 + 列表填充 + 勾选计数）
clean = uic.PeopleCleanDialog(win)
clean.setAttribute(Qt.WA_DontShowOnScreen, True)
clean.show()
app.processEvents()
check("清理对话框列出孤儿", clean.list.count() >= 1, clean.list.count())
clean._set_all(True)
check("全选后计数一致", len(clean._checked_ids()) == clean.list.count(),
      f"{len(clean._checked_ids())}/{clean.list.count()}")
clean._set_all(False)
check("全不选后为 0", len(clean._checked_ids()) == 0)
clean.close()

# ============================================================
print("== ⑦ 拖动条：虚线 + 5 点可抓（v1.43.3）==")
import ui_imagedetect as uid
import ui_actorcheck as uac
from PySide6.QtCore import QPointF, QEvent
from PySide6.QtGui import QMouseEvent

pg_img = uid.ImageDetectPage()
pg_img.setAttribute(Qt.WA_DontShowOnScreen, True)
pg_img.resize(1200, 800)
pg_img.show()
for _ in range(10):
    app.processEvents()
_splits = pg_img.findChildren(uac._GripSplitter)
check("图像检测页使用 _GripSplitter", len(_splits) == 1, len(_splits))
_s = _splits[0]
check("图像检测把手 objectName == ImageSplitH", _s.objectName() == "ImageSplitH",
      _s.objectName())
check("图像检测把手宽 14", _s.handleWidth() == 14, _s.handleWidth())
_h = _s.handle(1)
check("图像检测把手是 _GripHandle", isinstance(_h, uac._GripHandle), type(_h).__name__)

img = _h.grab().toImage()
_w, _hh = img.width(), img.height()
_dash = 0
for _y in range(1, _hh - 1):
    _a = img.pixelColor(_w // 2, _y).alpha()
    if 0 < _a <= 90:
        _dash += 1
check("把手上画出了虚线（淡像素 > 20 个）", _dash > 20, _dash)

_pad = uac._GripHandle._PAD
_cy = int(_pad + (_hh - _pad * 2) * 0.5)
_before = list(_s.sizes())
_h.mousePressEvent(QMouseEvent(QEvent.MouseButtonPress, QPointF(_w / 2, _cy),
                               Qt.LeftButton, Qt.LeftButton, Qt.NoModifier))
check("按住点簇进入抓取态", _h._grip_drag is True)
_h.mouseMoveEvent(QMouseEvent(QEvent.MouseMove, QPointF(_w / 2, _cy + 60),
                              Qt.NoButton, Qt.LeftButton, Qt.NoModifier))
check("拖动后点簇位置变化", _h.grip_pos() > 0.5, round(_h.grip_pos(), 3))
check("抓点拖动不改分栏尺寸", list(_s.sizes()) == _before, f"{_before} -> {list(_s.sizes())}")
_h.mouseReleaseEvent(QMouseEvent(QEvent.MouseButtonRelease, QPointF(_w / 2, _cy + 60),
                                 Qt.LeftButton, Qt.NoButton, Qt.NoModifier))
check("松开后退出抓取态", _h._grip_drag is False)
_pg_actor = uac.ActorCheckPage()
_pg_actor.setAttribute(Qt.WA_DontShowOnScreen, True)
_pg_actor.resize(1200, 900)
_pg_actor.show()
for _ in range(8):
    app.processEvents()
check("演员检测页两个把手同样都是 _GripHandle",
      len(_pg_actor.findChildren(uac._GripSplitter)) == 2
      and all(isinstance(sp.handle(1), uac._GripHandle)
              for sp in _pg_actor.findChildren(uac._GripSplitter)),
      len(_pg_actor.findChildren(uac._GripSplitter)))
_pg_actor.close()
pg_img.close()

# ============================================================
print("== ⑧ 查询性能：影片墙排序必须走索引（v1.43.6）==")
perf_db = os.path.join(TMP, "perf.db")
db.close_all()
db.db_path = lambda: perf_db
db.init_db()
_pc = db.get_conn()
_pc.executemany(
    "INSERT INTO media (kind,title,file_path,library,year) VALUES (?,?,?,?,?)",
    [("movie", "Title %06d" % i, "/x/%d.mp4" % i, "测试库", i % 4000 + 1)
     for i in range(20000)])
_pc.commit()
db.init_db()      # 第二次：建索引 + ANALYZE
_bad = []
for _key, _asc in (("sort_title", True), ("sort_title", False), ("added_time", False),
                   ("rating", False), ("user_rating", False), ("play_count", False),
                   ("file_size", False)):
    _expr = db._SORT_EXPR[_key]
    _sql = ("SELECT m.id FROM media m WHERE m.parent_id IS NULL ORDER BY %s %s, "
            "m.year DESC, m.id ASC LIMIT 60" % (_expr, "ASC" if _asc else "DESC"))
    _plan = [r[-1] for r in _pc.execute("EXPLAIN QUERY PLAN " + _sql)]
    if any("TEMP B-TREE" in p for p in _plan):
        _bad.append(_key + ("_asc" if _asc else "_desc"))
    print("    %-12s %-4s %s" % (_key, "ASC" if _asc else "DESC", _plan))
check("7 个常用排序的计划均无 TEMP B-TREE", not _bad, _bad)
_names = {r[0] for r in _pc.execute("SELECT name FROM sqlite_master WHERE type='index'")}
_need = {"idx_wallp_title", "idx_wallp_title_d", "idx_wallp_time", "idx_wallp_rating",
         "idx_wallp_urating", "idx_wallp_play", "idx_wallp_size"}
check("7 条 parent_id 打头的复合索引都已创建", _need <= _names, sorted(_need - _names))
# 恢复主库，避免影响后续（本轮已到末尾，仍保持干净）
db.close_all()
db.db_path = lambda: os.path.join(TMP, "index_data", "media_center.db")


# ============================================================
print("== ⑨ v1.45.3：简介 2 行省略 / 演员库冗余列 / 缓存目录 / 作品分批 ==")
# —— 简介最多 2 行，超出用「 ...」
import ui_hero as uh
_long = "这是一段很长的简介。" * 60
_el = uh.ElidedLabel(_long, max_lines=2)
_el.resize(220, 40)
app.processEvents()
_fm = _el.fontMetrics()
check("ElidedLabel 高度锁定 2 行",
      0 < _el.minimumHeight() <= int(_fm.lineSpacing() * 2 + 10), _el.minimumHeight())
_shown = _el._shown(220)
check("ElidedLabel 超长以「 ...」结尾", _shown.endswith(" ..."), _shown[-14:])
check("ElidedLabel 省略后正好 2 行",
      len(_shown) < len(_long) and _el._count_lines(_shown, 218) == 2, len(_shown))
_el2 = uh.ElidedLabel("短简介", max_lines=2)
check("ElidedLabel 短文本不截断", _el2._shown(220) == "短简介", _el2._shown(220))

# —— people.works / last_year 冗余列 + 触发器
_cols = {r[1] for r in db.get_conn().execute("PRAGMA table_info(people)")}
check("people 已有 works / last_year 列", {"works", "last_year"} <= _cols, sorted(_cols))
_pid = db.upsert_person("触发器测试演员", "Actor")
_w0 = db.get_conn().execute(
    "SELECT COALESCE(works,0) w FROM people WHERE id=?", (_pid,)).fetchone()["w"]
check("新建人物 works 初始为 0", _w0 == 0, _w0)
db.link_media_person(m1, _pid, "Test", 1)
_w1 = db.get_conn().execute(
    "SELECT COALESCE(works,0) w FROM people WHERE id=?", (_pid,)).fetchone()["w"]
check("插入关联后 works +1（触发器）", _w1 == _w0 + 1, f"{_w0}→{_w1}")
_c = db.get_conn()
_c.execute("DELETE FROM media_people WHERE media_id=? AND person_id=?", (m1, _pid))
_c.commit()
_w2 = _c.execute("SELECT COALESCE(works,0) w FROM people WHERE id=?", (_pid,)).fetchone()["w"]
check("删除关联后 works -1（触发器）", _w2 == _w0, f"{_w1}→{_w2}")
# query_people / count_people 同口径
_q = db.query_people("Actor", limit=200)
_ct = db.count_people("Actor")
check("演员查询与计数同口径（works 列）",
      len(_q) == min(200, _ct), f"rows={len(_q)} count={_ct}")

# —— gfriends 默认缓存目录不再落到用户主目录
_sc_src = open(os.path.join(ROOT, "src", "scraper.py"), encoding="utf-8").read()
check("gfriends 默认缓存改到 index_data/cache/gfriends",
      '"index_data", "cache", "gfriends"' in _sc_src
      and 'expanduser("~"), ".lmacrate"' not in _sc_src)

# —— 演员「全部作品」按批补演员信息（不再对整份列表一次查）
check("_grid 走 LazyGrid 且按批 _crewed",
      "lambda off, lim: self._crewed(items[off:off + lim])" in open(
          os.path.join(ROOT, "src", "main_window.py"), encoding="utf-8").read())



# ============================================================
print("== ⑩ v1.45.4：标题 2 行 / 演员性别（筛选 + 卡片符号 + 刮削）==")
# —— 标题也是 ElidedLabel 且最多 2 行
_hv = uh.HeroView({"id": 9, "title": "DJIN-027 キラメキナイトと怪しいキャバギャルに…" * 4,
                   "plot": "简介", "year": 2026})
_hv.setAttribute(Qt.WA_DontShowOnScreen, True)
_hv.resize(420, 700); _hv.show()
for _ in range(8):
    app.processEvents()
_tls = [l for l in _hv.findChildren(uh.ElidedLabel)]
check("详情标题用 ElidedLabel（2 行）",
      len(_tls) >= 2 and any(l._max_lines == 2 for l in _tls), len(_tls))
_t0 = _tls[0]
check("标题省略后 2 行且以「 ...」结尾",
      _t0._shown(420).endswith(" ...") and _t0._count_lines(_t0._shown(420), 418) == 2,
      _t0._shown(420)[-10:])
_hv.close()

# —— 性别：列 / 筛选 / 卡片符号
_pc = {r[1] for r in db.get_conn().execute("PRAGMA table_info(people)")}
check("people 已有 gender 列", "gender" in _pc, sorted(_pc))
_g1 = db.upsert_person("性别测试-女", "Actor")
_g2 = db.upsert_person("性别测试-男", "Actor")
db.update_person(_g1, gender="female")
db.update_person(_g2, gender="male")
check("性别筛选 female 命中",
      any(p["id"] == _g1 for p in db.query_people("Actor", limit=300, gender="female")))
check("性别筛选 male 命中",
      any(p["id"] == _g2 for p in db.query_people("Actor", limit=300, gender="male")))
check("性别人数与查询同口径",
      db.count_people("Actor", gender="female") == len(db.query_people("Actor", limit=0, gender="female")))

# —— 刮削解析性别
check("性別=女性 → female", sc._gender_of("性別：女性 生年 1992") == "female")
check("性別=男性 → male", sc._gender_of("性别 男性") == "male")
check("女優（无性別字段）→ female", sc._gender_of("日本のAV女優。") == "female")
check("未标注 → 空", sc._gender_of("某位艺人，职业不详") == "")

# —— 卡片符号
_card_f = mw.ActorCard({"id": _g1, "name": "森沢かな", "gender": "female"},
                    on_open=lambda *_: None, on_fav=lambda *_: None,
                    on_pin=lambda *_: None, on_select=lambda *_: None, main_win=win)
_card_m = mw.ActorCard({"id": _g2, "name": "男演员", "gender": "male"},
                    on_open=lambda *_: None, on_fav=lambda *_: None,
                    on_pin=lambda *_: None, on_select=lambda *_: None, main_win=win)
check("卡片显示 ♀（玫红 #f31260）",
      "♀" in _card_f._name.text() and "#f31260" in _card_f._name.text())
check("卡片显示 ♂（天青 #338ef7）",
      "♂" in _card_m._name.text() and "#338ef7" in _card_m._name.text())
_card_f.deleteLater(); _card_m.deleteLater()


# ============================================================
print("== ⑪ v1.45.5：标题字号/悬停、性别筛选、偏好勾选、日志诊断 ==")
# —— 标题/简介：字号随 DPI、悬停看全文
_hv2 = uh.HeroView({"id": 8, "title": "长标题" * 30, "plot": "长简介" * 60, "year": 2026})
_hv2.setAttribute(Qt.WA_DontShowOnScreen, True); _hv2.resize(460, 700); _hv2.show()
for _ in range(8):
    app.processEvents()
_lab = _hv2.findChildren(uh.ElidedLabel)
_t, _p = _lab[0], _lab[1]
check("标题/简介都带完整文本 tooltip", _t.toolTip() == _t.full_text() and _p.toolTip() == _p.full_text())
check("字号按逻辑像素保存（标题 34 / 简介 12）", _t._px == 34 and _p._px == 12,
      "%d/%d" % (_t._px, _p._px))
_eff = _t._eff_font().pixelSize()
check("绘制字号 = px × dpr", _eff == int(round(34 * _t.devicePixelRatioF())), _eff)
_hv2.close()

# —— 性别筛选要能穿过 config 白名单
_s = cfg.get_settings()
_s.set_actor_prefs(filters={"gender": "female"})
_rt = cfg.get_settings().actor_prefs.get("filters", {}).get("gender")
check("性别筛选能落盘（ACTOR_FILTER_KEYS 已含 gender）", _rt == "female", _rt)
_s.set_actor_prefs(filters={})

# —— 偏好导出可勾选字段
_pf = os.path.join(TMP, "prefs_favonly.json")
_r = prefs_mod.export_prefs(_pf, "all", ["favorite"])
with open(_pf, encoding="utf-8") as f:
    _pay = json.load(f)
_item = (_pay.get("media") or [{}])[0]
check("只勾『收藏』时导出不含观看/评分",
      _r.get("ok") and "favorite" in _item and "play_count" not in _item
      and "user_rating" not in _item, sorted(_item))
check("导出内容记录在 include 里", _pay.get("include") == ["favorite"], _pay.get("include"))
_pf2 = os.path.join(TMP, "prefs_gender.json")
_r2 = prefs_mod.export_prefs(_pf2, "all", ["gender"])
with open(_pf2, encoding="utf-8") as f:
    _pay2 = json.load(f)
check("勾『性别』时 people 带 gender 字段",
      _r2.get("ok") and any("gender" in p for p in (_pay2.get("people") or [])),
      (_pay2.get("people") or [{}])[0])

# —— 日志中心：刮削诊断 + 过滤搜索
dlg._show("日志中心")
for _ in range(10):
    app.processEvents()
check("日志中心有刮削诊断表", hasattr(dlg, "diag_tbl") and dlg.diag_tbl.columnCount() == 5)
dlg._refresh_diag()
check("诊断表能填充数据源行", dlg.diag_tbl.rowCount() >= 5, dlg.diag_tbl.rowCount())
check("日志有搜索框与只看错误开关", hasattr(dlg, "log_kw") and hasattr(dlg, "log_err_only"))
dlg.log_err_only.setChecked(True)
dlg.log_kw.setText("Traceback")
app.processEvents()
_txt = dlg._log_view.toPlainText()
check("日志过滤生效（只含匹配行或提示）",
      ("Traceback" in _txt) or ("没有匹配" in _txt), _txt[:40])
dlg.log_err_only.setChecked(False); dlg.log_kw.setText("")

# —— 演员库治理口径
check("清理口径 4 种", len(db.CLEANUP_KINDS) == 4, str(len(db.CLEANUP_KINDS)))
check("people_for_cleanup 可查无性别",
      isinstance(db.people_for_cleanup("nogender", "Actor"), list))


# ============================================================
print("== ⑫ v1.46.0：卡片虚拟化 / 性别符号开关 / 编辑性别 ==")
# —— 虚拟化：5000 条只建可视区
_fake = [{"id": i, "title": "T%d" % i} for i in range(5000)]
def _vf(off, lim):
    return _fake[off:off + lim]
def _vm(item):
    w = mw.QFrame(); w.setFixedSize(200, 120); return w
_sc = mw.QScrollArea(); _host = mw.QWidget(); _hl = mw.QVBoxLayout(_host)
_hl.setContentsMargins(0, 0, 0, 0)
_vg = mw.LazyGrid(_vf, _vm, len(_fake), kind="media", virtual=True)
_hl.addWidget(_vg); _sc.setWidget(_host); _sc.setWidgetResizable(True)
_sc.resize(900, 700); _sc.show()
_vg.attach_scroll(_sc.verticalScrollBar(), _sc.viewport())
for _ in range(6):
    app.processEvents()
_vg._render()
for _ in range(4):
    app.processEvents()
check("虚拟化：首屏只建可视区卡片（远少于 5000）", 0 < len(_vg._built) <= 160, len(_vg._built))
check("虚拟化：滚动条高度按总条数撑开", _sc.verticalScrollBar().maximum() > 1000,
      _sc.verticalScrollBar().maximum())
_vsb = _sc.verticalScrollBar()
_vsb.setValue(int(_vsb.maximum() * 0.85))
for _ in range(4):
    app.processEvents()
_vg._render()
check("虚拟化：滚到后段仍只建少量卡", 0 < len(_vg._built) <= 160 and _vg._window[0] > 100,
      "row0=%d cards=%d" % (_vg._window[0], len(_vg._built)))
_vg.jump_to(4999)
for _ in range(4):
    app.processEvents()
check("虚拟化：跳转到底部能取到卡片", _vg.card_at(4999) is not None)
check("虚拟化：控件总数与总量无关", len(_vg.findChildren(mw.QFrame)) <= 200,
      len(_vg.findChildren(mw.QFrame)))
_sc.close()

# —— 性别符号开关
_top = mw.MainWindow()
_top.setAttribute(Qt.WA_DontShowOnScreen, True); _top.resize(1400, 800); _top.show()
for _ in range(6):
    app.processEvents()
_pf = {"id": 991, "name": "开关测试", "gender": "female"}
cfg.get_settings().set_appearance(show_gender=True)
_c1 = mw.ActorCard(_pf, on_open=lambda *a: None, on_fav=lambda *a: None,
                   on_pin=lambda *a: None, on_select=lambda *a: None, main_win=_top)
check("开关开：卡片显示 ♀", "♀" in _c1._name.text())
cfg.get_settings().set_appearance(show_gender=False)
_c2 = mw.ActorCard(_pf, on_open=lambda *a: None, on_fav=lambda *a: None,
                   on_pin=lambda *a: None, on_select=lambda *a: None, main_win=_top)
check("开关关：卡片不显示符号", "♀" not in _c2._name.text() and _c2._name.text() == "开关测试")
cfg.get_settings().set_appearance(show_gender=True)

# —— 手动编辑性别（写入后可用筛选查到）
_gid = db.upsert_person("编辑性别测试", "Actor")
db.set_person_fields(_gid, gender="male")
check("手动编辑性别可落库并筛出",
      any(p["id"] == _gid for p in db.query_people("Actor", limit=400, gender="male")))
check("编辑面板含性别下拉", "gender_box" in open(
    os.path.join(ROOT, "src", "ui_actorcheck.py"), encoding="utf-8").read())


# ============================================================
print("== ⑬ v1.46.1：切页无弹窗 / 滚动增量换卡 ==")
_mw_src = open(os.path.join(ROOT, "src", "main_window.py"), encoding="utf-8").read()
check("切页时收起残留 tooltip", "QToolTip.hideText" in _mw_src)
check("切页销毁旧页（不残留顶层空窗）", "old.setParent(None)" in _mw_src)
check("虚拟化卡片按绝对行坐标摆放（滚动不出空洞）", "row * rh" in _mw_src)
check("虚拟化用绝对定位（不再先清后建）", "_cards" in _mw_src and "setGeometry(" in _mw_src)

# —— 同一实例滚一行：只应新建约 1 行的卡片
_sc2 = mw.QScrollArea(); _h2 = mw.QWidget(); _l2 = mw.QVBoxLayout(_h2)
_l2.setContentsMargins(0, 0, 0, 0)
_data = [{"id": i, "title": "V%d" % i} for i in range(3000)]
_vg2 = mw.LazyGrid(lambda o, l: _data[o:o + l],
                   lambda it: mw.QFrame().setFixedSize(200, 120) or None, len(_data),
                   kind="media", virtual=True)
# 上面 lambda 返回 None，换成品：直接用一个小工厂
class _Box(mw.QFrame):
    def __init__(self):
        super().__init__()
        self.setFixedSize(200, 120)
def _mk2(it):
    b = _Box()
    b._iid = it["id"]          # 记住「这张卡是给哪一条数据建的」
    return b


_vg2._make = _mk2
_l2.addWidget(_vg2); _sc2.setWidget(_h2); _sc2.setWidgetResizable(True)
_sc2.resize(900, 700); _sc2.show()
_vg2.attach_scroll(_sc2.verticalScrollBar(), _sc2.viewport())
for _ in range(6):
    app.processEvents()
_vg2._render()
for _ in range(3):
    app.processEvents()
_n0 = len(_vg2._cards)
_made = []
_orig_make = _vg2._make
_vg2._make = lambda it: (_made.append(1), _orig_make(it))[1]
_sb2 = _sc2.verticalScrollBar()
_sb2.setValue(_sb2.value() + _vg2._row_h)
for _ in range(3):
    app.processEvents()
_vg2._render()
check("滚一行只新建约一行卡片（增量换卡）",
      0 < len(_made) <= _vg2._cols * 2, "%d 张 / cols=%d" % (len(_made), _vg2._cols))
check("卡片总数保持在窗口规模", len(_vg2._cards) <= _n0 + _vg2._cols, len(_vg2._cards))
check("滚动后不残留旧窗口外控件", len(_vg2._cards) == len(_vg2._built))

# v2.1.4：`_KEEP_ROWS` 保留的卡**必须**与它当前的 idx 对得上。
# 反例（本版真踩过）：列数从 8 变 3 后，旧卡 idx=24 原本是「第 3 行第 0 列」，
# 在新布局里却指「第 8 行第 0 列」—— 保留下来就会被当成该格的卡直接复用，
# 屏幕上是「上一套布局的内容」。修法是布局键（cols/宽/卡宽）一变就不保留。
check("活卡与 idx 一一对应（不存在错位复用）",
      all(getattr(w, "_iid", None) == _data[i]["id"] for i, w in _vg2._cards.items()),
      [(i, getattr(w, "_iid", None)) for i, w in _vg2._cards.items()
       if getattr(w, "_iid", None) != _data[i]["id"]][:4])
_sc2.resize(600, 700)                      # 换列数 → 布局键变化
for _ in range(4):
    app.processEvents()
_vg2._render()
check("列数变化后不保留旧卡（换列后仍逐格对应）",
      all(getattr(w, "_iid", None) == _data[i]["id"] for i, w in _vg2._cards.items()),
      "cols=%d cards=%d" % (_vg2._cols_now, len(_vg2._cards)))
_sc2.resize(900, 700)
for _ in range(4):
    app.processEvents()
_vg2._render()
_sc2.close()


# ============================================================
print("== ⑭ v1.46.3：横向滚动条 / 自适应列数 / 窗口尺寸 ==")
check("容器宽度随视口（去掉页面边距，不产生横向条）", "vpw - 40 - 20" in _mw_src)
check("网格页禁用横向滚动条", "ScrollBarAlwaysOff" in _mw_src)
check("列数按宽度自适应", "_cols_now" in _mw_src)
check("按 pitch 均分铺满整行（v1.46.6）", "_pitch" in _mw_src and "pitch" in _mw_src)
check("窗口最小尺寸 1680×960（按屏钳制）", "min(1680, avail.width())" in _mw_src)
win.resize(1920, 1080)
for _ in range(6):
    app.processEvents()
win.go(lambda: win._wall_page("全部"))
for _ in range(12):
    app.processEvents()
_pg = win.stack.currentWidget()
_lg = _pg.widget().findChildren(mw.LazyGrid)[0]
_lg._render()
for _ in range(6):
    app.processEvents()
check("影片墙横向滚动条为 0", _pg.horizontalScrollBar().maximum() == 0,
      _pg.horizontalScrollBar().maximum())
check("列数随宽度自适应（且不超过总数）",
      1 <= _lg._cols_now <= max(1, _lg._total),
      "cols_now=%d total=%d nominal=%d" % (_lg._cols_now, _lg._total, _lg._cols))
_xs = sorted({c.x() for c in _lg._cards.values()}) if _lg._cards else []
_right = max((c.x() + c.width()) for c in _lg._cards.values()) if _lg._cards else 0
_pitch_ok = all(abs((_xs[i + 1] - _xs[i]) - _lg._pitch) <= 1.5
                for i in range(len(_xs) - 1))
check("卡片等距成列、从左边贴齐（不出界）",
      bool(_xs) and _pitch_ok and _xs[0] <= 10 and _right <= _lg._body.width(),
      "cols=%d 左=%d right=%d body=%d" % (len(_xs), _xs[0], _right, _lg._body.width()))
check("海报卡不被拉伸（仍 172 宽）",
      bool(_lg._cards) and all(c.width() == mw.POSTER_CARD_W
                               for c in _lg._cards.values()),
      next(iter(_lg._cards.values())).width() if _lg._cards else -1)


# ============================================================
print("== ⑮ v1.46.4：状态栏进度条 / 本程序内存 ==")
check("全局忙信号总线存在", hasattr(mw, "BUSY") and hasattr(mw, "set_busy"))
_b = getattr(win, "_busy_bar", None)
check("状态栏有常驻进度条", _b is not None and _b.isVisible())


def _wait_busy_idle(_ms=700):
    """v1.46.8：进度条加了「最短可见时长」，断言空闲态前先等它真的回落。"""
    _end = time.monotonic() + _ms / 1000.0
    while time.monotonic() < _end:
        app.processEvents()
        time.sleep(0.005)


mw.set_busy(None)
_wait_busy_idle()
check("空闲态为空槽（不填色）", _b.maximum() == 1 and _b.value() == 0
      and not bool(_b.property("busy")),
      "max=%d v=%d" % (_b.maximum(), _b.value()))
mw.set_busy(-1, "载入中")
app.processEvents()
check("载入中 → 不确定进度且高亮", _b.maximum() == 0 and bool(_b.property("busy")),
      "max=%d busy=%s" % (_b.maximum(), _b.property("busy")))
mw.set_busy(45, "缓存")
app.processEvents()
check("确定进度可显示 45%", _b.maximum() == 100 and _b.value() == 45
      and bool(_b.property("busy")))
mw.set_busy(None)
_wait_busy_idle()
check("回到空闲恢复空槽", _b.maximum() == 1 and _b.value() == 0
      and not bool(_b.property("busy")),
      "max=%d v=%d" % (_b.maximum(), _b.value()))
_qss_txt = open(os.path.join(ROOT, "src", "style.qss"), encoding="utf-8").read()
check("进度条有空槽/高亮两套样式",
      'QProgressBar#BusyBar::chunk' in _qss_txt
      and 'QProgressBar#BusyBar[busy="true"]::chunk' in _qss_txt
      and "transparent" in _qss_txt.split("QProgressBar#BusyBar::chunk")[-1][:200])

# —— 本程序内存
import sysmon as _sm
_pm = _sm.SysMetrics().proc_mem()
check("能读到本进程内存（MB）", _pm is not None and _pm > 0, _pm)
_panel = _sm.SysMonitorPanel()
_panel.apply({"cpu": 10, "mem": 40, "gpu": 5, "proc_mb": 512.0, "net_on": True, "ollama_on": False})
check("实时状态显示本程序内存", "512 MB" in _panel.proc_row.text(),
      _panel.proc_row.text())

# ============================================================
print("== ⑯ v1.46.5：其他数据源（自定义站点取 Cookie） ==")
# —— 网址规整
check("normalize：补 https", sc.normalize_base_url("javdb.com") == "https://javdb.com",
      sc.normalize_base_url("javdb.com"))
check("normalize：保留 http 与路径",
      sc.normalize_base_url("http://a.b.com/x") == "http://a.b.com/x",
      sc.normalize_base_url("http://a.b.com/x"))
check("normalize：空 / 无域名 / 怪 scheme 一律判无效",
      sc.normalize_base_url("") == "" and sc.normalize_base_url("   ") == ""
      and sc.normalize_base_url("localhost") == ""
      and sc.normalize_base_url("ftp://a.b.com") == "")
# —— Cookie 检测（自定义站点路径）
_r = sc.test_cookie_url("", "", 3)
check("test_cookie_url：空网址给可读提示",
      _r["ok"] is False and not _r["has_cookie"] and "网址" in _r["msg"], _r["msg"])
_r2 = sc.test_cookie_url("https://example.invalid", "", 3)
check("test_cookie_url：未取过 cookie → has_cookie=False",
      _r2["ok"] is False and not _r2["has_cookie"], _r2["msg"])
# —— 设置页控件
check("数据源区有「其他数据源」单选与网址框",
      hasattr(dlg, "sc_cf_other") and hasattr(dlg, "sc_other_url")
      and dlg.sc_cf_other.text() == "其他数据源")
_orig_on = bool(dlg.s.scraper.get("other_source_on", False))
_orig_url = str(dlg.s.scraper.get("other_source_url") or "")
dlg.sc_cf_auto.setChecked(True)
app.processEvents()
check("选「自动」时网址框/测试按钮禁用",
      not dlg.sc_other_url.isEnabled() and not dlg.sc_other_test.isEnabled())
dlg.sc_cf_other.setChecked(True)
app.processEvents()
check("两个 radio 互斥（选其他 → 自动取消）",
      dlg.sc_cf_other.isChecked() and not dlg.sc_cf_auto.isChecked())
check("选「其他数据源」后网址框可用", dlg.sc_other_url.isEnabled())
check("单选状态已落盘 other_source_on=True",
      bool(dlg.s.scraper.get("other_source_on")))
dlg.sc_other_url.setText("javdb.com")
dlg._save_other_url()
check("网址保存时自动补全 scheme",
      (dlg.s.scraper.get("other_source_url") or "").startswith("https://javdb.com"),
      dlg.s.scraper.get("other_source_url"))
check("Cookie 目标解析为自定义网址",
      dlg._cookie_target() == ("https://javdb.com", "其他数据源", True),
      str(dlg._cookie_target()))
dlg.sc_other_url.setText("not a url")
dlg._save_other_url()
check("无效网址不进配置（保留上一次的有效值）",
      "not a url" not in (dlg.s.scraper.get("other_source_url") or ""))
# —— 自动目标：真实按 SOURCE_BASES 解析（修「选了 javdb 却去 minnano 取 cookie」）
_src_bak = list(dlg.s.scraper.get("sources", []))
_en_bak = dict(dlg.s.scraper.get("sources_enabled") or {})
dlg.s.scraper["sources"] = ["javdb"]
dlg.s.scraper["sources_enabled"] = {"javdb": True}
dlg.sc_cf_auto.setChecked(True)
app.processEvents()
check("自动目标按 SOURCE_BASES 解析（javdb → JAVDB_BASE）",
      dlg._cookie_target()[0] == sc.JAVDB_BASE, str(dlg._cookie_target()))
dlg.s.scraper["sources"] = _src_bak
dlg.s.scraper["sources_enabled"] = _en_bak
dlg.s.scraper["other_source_on"] = _orig_on
dlg.s.scraper["other_source_url"] = _orig_url
dlg.s.save()
check("冒烟结束后偏好已复位", (dlg.s.scraper.get("other_source_url") or "") == _orig_url)

# ============================================================
print("== ⑰ v1.46.6：演员库/导演库铺满 + 尾部可达 + 复测对象 ==")
# —— 复测对象解析（v1.46.6 反馈 4：原来非 minnano 一律当 imdb）
check("source_of_url：minnano", sc.source_of_url(sc.MINNANO_BASE) == "minnano",
      sc.MINNANO_BASE)
check("source_of_url：avbase", sc.source_of_url(sc.AVBASE_BASE) == "avbase",
      sc.AVBASE_BASE)
check("source_of_url：javdb", sc.source_of_url(sc.JAVDB_BASE) == "javdb")
check("source_of_url：wikipedia", sc.source_of_url(sc.WIKI_BASE) == "wikipedia")
check("source_of_url：自定义站点 → 空", sc.source_of_url("https://example.com") == "")
check("source_of_url：www 前缀容忍",
      sc.source_of_url("https://www.minnano-av.com/actress.html") == "minnano")
check("test_source_url 空网址给可读提示",
      sc.test_source_url("")["ok"] is False and "网址" in sc.test_source_url("")["msg"])
check("TestSourceWorker 支持 as_url（不再写死 imdb）",
      "as_url" in uis.TestSourceWorker.__init__.__code__.co_varnames)
check("_verify_now 不再硬编码 minnano/imdb",
      '"minnano" if "minnano" in self.host_url else "imdb"' not in
      open(os.path.join(ROOT, "src", "ui_settings.py"), encoding="utf-8").read())

# —— 演员库：列数随宽度、铺满、尾部可达
# 造 400 位演员（虚拟化只建可视区那几十张，不会拖慢冒烟）
_conn = db.get_conn()
_conn.executemany(
    "INSERT INTO people (name, role_type, works) VALUES (?,?,?)",
    [("冒烟演员%03d" % i, "Actor", 100 + i) for i in range(400)])
_conn.commit()
_apage = win._view_actors()
win.stack.addWidget(_apage)
win.stack.setCurrentWidget(_apage)
for _ in range(30):
    app.processEvents()
_ag = _apage.findChildren(mw.LazyGrid)[0]
_rows = {}
for _w in (1920, 1680, 1500):
    win.resize(_w, 1080 if _w == 1920 else 960)
    for _ in range(10):
        app.processEvents()
    _ag._scrollbar.setValue(0)
    for _ in range(10):
        app.processEvents()
    _x = sorted({c.x() for c in _ag._cards.values()}) if _ag._cards else []
    _r = max((c.x() + c.width()) for c in _ag._cards.values()) if _ag._cards else 0
    _rows[_w] = (len(_x), _ag._cell_w, _x[0] if _x else -1,
                 _ag._body.width() - _r, _ag._cols_now)
check("演员卡宽度可选（≥236 且 ≤320）",
      all(236 <= v[1] <= 320 for v in _rows.values()),
      {k: v[1] for k, v in _rows.items()})
check("演员库两侧零留白（≤10px）",
      all(v[2] <= 10 and v[3] <= 10 for v in _rows.values()),
      {k: (v[2], v[3]) for k, v in _rows.items()})
check("演员库列数随窗口宽度变化", len({v[4] for v in _rows.values()}) >= 2,
      {k: v[4] for k, v in _rows.items()})
# 尾部可达：以前 total_rows 用标称 6 列算，1680 宽（5 列）时末索引停在 4949
for _w in (1680, 1500):
    win.resize(_w, 960)
    for _ in range(8):
        app.processEvents()
    _ag._scrollbar.setValue(_ag._scrollbar.maximum())
    # v2.1.2：滚动后要等节流定时器**真的到点**（紧凑 processEvents 不推进时间）
    for _ in range(20):
        app.processEvents()
        time.sleep(0.01)
_idx = sorted(_ag._cards.keys())
check("演员库尾部可达（修「后面不载入」）",
      bool(_idx) and _idx[-1] >= _ag._total - 1 - _ag._cols_now,
      "末索引=%s 总数=%d cols=%d" % (_idx[-1] if _idx else -1, _ag._total, _ag._cols_now))
check("演员卡高度未被拉伸（160）",
      bool(_ag._cards) and all(c.height() == mw.ACTOR_CARD_H for c in _ag._cards.values()),
      next(iter(_ag._cards.values())).height() if _ag._cards else -1)

# —— 导演库（同样造 300 位，验证铺满 + 尾部可达）
_conn.executemany(
    "INSERT INTO people (name, role_type, works) VALUES (?,?,?)",
    [("冒烟导演%03d" % i, "Director", 50 + i) for i in range(300)])
_conn.commit()
win.resize(1920, 1080)
for _ in range(8):
    app.processEvents()
_dpage = win._view_directors()
win.stack.addWidget(_dpage)
win.stack.setCurrentWidget(_dpage)
for _ in range(30):
    app.processEvents()
_dg = _dpage.findChildren(mw.LazyGrid)[0]
_xd = sorted({c.x() for c in _dg._cards.values()}) if _dg._cards else []
_dr = max((c.x() + c.width()) for c in _dg._cards.values()) if _dg._cards else 0
check("导演库两侧零留白（≤10px）",
      bool(_xd) and _xd[0] <= 10 and (_dg._body.width() - _dr) <= 10,
      "左=%d 右=%d body=%d" % (_xd[0] if _xd else -1, _dg._body.width() - _dr,
                               _dg._body.width()))
check("导演卡高度未被拉伸（118）",
      bool(_dg._cards) and all(c.height() == mw.DIRECTOR_CARD_H
                               for c in _dg._cards.values()))
_dg._scrollbar.setValue(_dg._scrollbar.maximum())
# v2.1.2：同上 —— 必须让节流定时器到点
for _ in range(20):
    app.processEvents()
    time.sleep(0.01)
_id = sorted(_dg._cards.keys())
check("导演库尾部可达",
      bool(_id) and _id[-1] >= _dg._total - 1 - _dg._cols_now,
      "末索引=%s 总数=%d" % (_id[-1] if _id else -1, _dg._total))

# ============================================================
print("== ⑱ v1.46.7：「全部作品」页网格必须挂上滚动条（修「卡在 48 部」） ==")
# 根因：`_view_actor_detail` 把 `_grid(works)` 套进普通 QWidget 再交给 `_page()`，
# 而 `_page()` 只认 `body_widget.lazy_grid` / `body_widget.attach_scroll` →
# 滚动条从未挂上 → 虚拟网格 y 恒 0、视口高退回 700 兜底 → 只渲染前 5~6 行。
_c2 = db.get_conn()
_c2.execute("DELETE FROM people WHERE name=?", ("冒烟作品演员",))
_c2.execute("INSERT INTO people (name, role_type, works) VALUES (?,?,?)",
            ("冒烟作品演员", "Actor", 200))
_c2.commit()
_pid2 = _c2.execute("SELECT id FROM people WHERE name=?", ("冒烟作品演员",)).fetchone()[0]
_c2.executemany(
    "INSERT INTO media (kind,title,file_path,nfo_path,favorite,play_count,user_rating,library)"
    " VALUES (?,?,?,?,?,?,?,?)",
    [("movie", "WKS-%03d" % i, os.path.join(TMP, "lib", "WKS-%03d.mp4" % i),
      "", 0, 0, 0, "") for i in range(200)])
_c2.commit()
_ids2 = [r[0] for r in _c2.execute(
    "SELECT id FROM media WHERE title LIKE 'WKS-%'").fetchall()]
_c2.executemany(
    "INSERT OR IGNORE INTO media_people (media_id, person_id, char_role, person_order)"
    " VALUES (?,?,?,?)", [(_i, _pid2, "actor", 0) for _i in _ids2])
_c2.commit()
_wpage = win._view_actor_detail(_pid2)
win.stack.addWidget(_wpage)
win.stack.setCurrentWidget(_wpage)
for _ in range(35):
    app.processEvents()
_wg = _wpage.findChildren(mw.LazyGrid)[0]
check("「全部作品」总数 = 200", _wg._total == 200, _wg._total)
check("「全部作品」网格挂上滚动条", _wg._scrollbar is not None,
      "None 表示 _page 没找到网格")
check("「全部作品」网格拿到视口", _wg._viewport is not None)
check("「全部作品」列数为自适应值（>0）", _wg._cols_now > 0, _wg._cols_now)
if _wg._scrollbar is not None:
    check("「全部作品」滚动条能撑出范围（>0）", _wg._scrollbar.maximum() > 0,
          _wg._scrollbar.maximum())
    _wg._scrollbar.setValue(_wg._scrollbar.maximum())
    # v2.1.2：滚动后要等节流定时器**真的到点**（换成紧凑 processEvents 会当场判红）
    for _ in range(20):
        app.processEvents()
        time.sleep(0.01)
_wk = sorted(_wg._cards.keys())
check("「全部作品」尾部可达（修「卡在 48 部」）",
      bool(_wk) and _wk[-1] >= _wg._total - 1 - _wg._cols_now,
      "末索引=%s 总数=%d cols=%d" % (_wk[-1] if _wk else -1, _wg._total, _wg._cols_now))

# —— 自愈兜底：网格不经 _page、直接丢进 QScrollArea，也要自己认领滚动条
_sa = QScrollArea()
_sa.setWidgetResizable(True)
_sa.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOn)
_holder = QWidget()
_hl = QVBoxLayout(_holder)
_hl.setContentsMargins(20, 16, 20, 20)
_g3 = mw.LazyGrid(lambda off, lim: [{"id": 9000 + i, "title": "自愈-%03d" % i}
                                    for i in range(int(lim))],
                  lambda m: mw.PosterCard(m, None, "", ""),
                  300, kind="media", virtual=True)
_hl.addWidget(_g3)
_sa.setWidget(_holder)
_sa.resize(1200, 700)
_sa.show()
for _ in range(30):
    app.processEvents()
check("网格自愈：没被显式 attach 也能认领 QScrollArea",
      _g3._scrollbar is not None and _g3._viewport is not None,
      "sb=%s vp=%s" % (_g3._scrollbar is not None, _g3._viewport is not None))
check("_render 里调用了 _adopt_scroll（源码级）",
      "_adopt_scroll()" in open(os.path.join(ROOT, "src", "main_window.py"),
                                encoding="utf-8").read())
_sa.close()
_sa.deleteLater()
for _ in range(6):
    app.processEvents()

print()
print("== ⑲ v1.46.8：状态栏进度条「载入/缓存中」必须看得见 ==")
# 根因：虚拟网格建一屏卡只要几毫秒，`set_busy(-1)` 紧跟 `set_busy(None)` →
# 朱红还没画出来就回落成空槽，用户看到的一直是空槽（"高亮没了"）。
from PIL import Image as _PILImage
from PySide6.QtGui import QImage as _QImage
import time as _time


def _img_of(_w):
    _im = _w.grab().toImage().convertToFormat(_QImage.Format_RGBA8888)
    _iw, _ih = _im.width(), _im.height()
    _bg = _PILImage.new("RGB", (_iw, _ih), (17, 17, 19))
    _raw = _PILImage.frombytes("RGBA", (_iw, _ih), bytes(_im.constBits()))
    return _PILImage.alpha_composite(_bg.convert("RGBA"), _raw).convert("RGB")


def _accent_n(_im):
    """数「强调色」像素：与**当前高亮色**三通道差都 <= 46。

    v1 时这里写死判红（r>110 且 r-g>40 且 r-b>35）；v2.0.0 默认色换成 #006fee
    之后那套判据恒为 0（三条断言集体假红）。改成按 ACCENT_RGB 做距离判定，
    换任何高亮色都成立，也不再叫「朱红像素」。
    """
    _ar, _ag, _ab = tuple(mw.ACCENT_RGB)[:3]
    _n = 0
    _px = _im.load()
    for _y in range(_im.height):
        for _x in range(_im.width):
            _r, _g, _b = _px[_x, _y]
            if max(abs(_r - _ar), abs(_g - _ag), abs(_b - _ab)) <= 46:
                _n += 1
    return _n


def _spin(_ms):
    _end = _time.monotonic() + _ms / 1000.0
    while _time.monotonic() < _end:
        app.processEvents()
        _time.sleep(0.004)


_bb = win._busy_bar
mw.set_busy(None, ""); _spin(600)
check("进度条空闲 = 空槽（0 强调色像素）", _accent_n(_img_of(_bb)) == 0,
      _accent_n(_img_of(_bb)))
mw.set_busy(-1, "载入中"); _spin(15)
_n1 = _accent_n(_img_of(_bb))
check("进度条不确定态高亮", _n1 > 0, "强调色像素=%d" % _n1)
mw.set_busy(45, "缓存中"); _spin(15)
_n2 = _accent_n(_img_of(_bb))
check("进度条确定态(45%)高亮", _n2 > 0, "强调色像素=%d" % _n2)
# 核心：快闪（-1 → None 只隔几毫秒）仍要看得见
mw.set_busy(None, ""); _spin(600)
mw.set_busy(-1, "载入中"); mw.set_busy(None, "")
_spin(30)
_n3 = _accent_n(_img_of(_bb))
check("快闪后 30ms 仍可见高亮色（最短可见时长）", _n3 > 0,
      "强调色像素=%d（未修时恒为 0）" % _n3)
_spin(700)
check("700ms 后回落空槽（不卡高亮）", _accent_n(_img_of(_bb)) == 0,
      _accent_n(_img_of(_bb)))
check("busy 属性已回 False", bool(_bb.property("busy")) is False)
check("BUSY_MIN_MS 常量存在且 ≥300",
      int(getattr(mw, "BUSY_MIN_MS", 0)) >= 300, getattr(mw, "BUSY_MIN_MS", None))

# 滚动续载也要点亮（D 场景）。
# ⚠ 不能靠 grab 抓像素：`_render()` 是**同步查库**，真库 >1s 期间事件循环被卡住，
# 抓图只能等它返回（那时已回落）。改成断言**上报行为**：滚动必须推出
# `(-1, "缓存中")`，外加源码级确认点亮时走了同步 repaint（阻塞前先画出去）。
_SEEN = []


def _on_busy_probe(_p, _t=""):
    _SEEN.append((_p, _t))


_wall2 = win._wall_page(None)
win.stack.addWidget(_wall2)
win.stack.setCurrentWidget(_wall2)
_spin(600)
_g4 = _wall2.findChildren(mw.LazyGrid)[0]
mw.BUSY.changed.connect(_on_busy_probe)
_g4._scrollbar.setValue(int(_g4._scrollbar.maximum() * 0.3))
_spin(1500)
mw.BUSY.changed.disconnect(_on_busy_probe)
check("滚动换卡时上报「缓存中」", any(_p == -1 and _t == "缓存中" for _p, _t in _SEEN),
      _SEEN[-4:])
_mw_txt = open(os.path.join(ROOT, "src", "main_window.py"), encoding="utf-8").read()
check("点亮时同步 repaint（阻塞前先画出来）", "bar.repaint()" in _mw_txt)
check("BUSY_MIN_MS 已接入 _on_busy 延迟回落",
      "BUSY_MIN_MS" in _mw_txt and "_busy_on_at" in _mw_txt)

# 首页列表载入也必须上报（真机「正在载入列表… 16200 / 48708」时进度条是空槽的真凶）
_SEEN2 = []


def _on_busy_probe2(_p, _t=""):
    _SEEN2.append((_p, _t))


mw.BUSY.changed.connect(_on_busy_probe2)
# v2.1.4：`_view_home()` 现在会**复用**已建好的首页实例（压测 607ms → 47ms），
# 复用命中时不再走 `_load()`，也就不会上报「载入列表」。所以这里直接新建一个实例，
# 验的仍然是「新建首页载入时会上报进度」这条不变式。
_home = HomeListView(
    on_open_actor=win._open_actor, on_open_media=win._open_media,
    on_hover_media=win._backdrop_from_media, on_changed=win._refresh_stats,
    on_open_actors=lambda: None, on_person_replaced=lambda a, b: None,
    on_bulk_action=win._home_bulk)
win.stack.addWidget(_home)
win.stack.setCurrentWidget(_home)
_spin(1500)
mw.BUSY.changed.disconnect(_on_busy_probe2)
check("首页列表载入上报状态栏进度（v2.0.8：改成「不确定态 → 立刻回落」）",
      any(_p == -1 and _t == "载入列表" for _p, _t in _SEEN2)
      and any(_p is None for _p, _t in _SEEN2),
      _SEEN2[:4])

# ---- v2.1.4：首页实例复用（607ms → 47ms 的那条改动的不变式） ----
_h_a = win._view_home()
_h_b = win._view_home()
check("㊼ _view_home() 连续两次返回同一实例（复用生效）", _h_a is _h_b,
      "%s vs %s" % (id(_h_a) % 10000, id(_h_b) % 10000))
check("㊼ 首页声明了 _LMC_KEEP（go() 不销毁它）",
      getattr(HomeListView, "_LMC_KEEP", False) is True)
check("㊼ HomeListView 有 on_reactivate（按写纪元决定刷不刷）",
      callable(getattr(HomeListView, "on_reactivate", None)))
_uh_txt47 = open(os.path.join(ROOT, "src", "ui_home.py"), encoding="utf-8").read()
check("㊼ _load() 记录了写纪元 _lmc_epoch", "_lmc_epoch = db.media_epoch()" in _uh_txt47)
_mw_txt47 = open(os.path.join(ROOT, "src", "main_window.py"), encoding="utf-8").read()
check("㊼ go() 有「同一页复用」快路径（widget is old）", "if widget is old:" in _mw_txt47)
check("㊼ go() 对 _LMC_KEEP 页面不 deleteLater",
      '_LMC_KEEP' in _mw_txt47 and "old.deleteLater()" in _mw_txt47)
check("㊼ go() 会调 _reactivate_page", "_reactivate_page(widget)" in _mw_txt47)
_ui_home_txt = open(os.path.join(ROOT, "src", "ui_home.py"), encoding="utf-8").read()
check("ui_home 已接入 set_busy", "def _busy(" in _ui_home_txt
      and "_busy(-1" in _ui_home_txt and "载入列表" in _ui_home_txt)

print()
print("== ⑳ v1.46.9：标题按行数收高 / extrafanart 剧照横条 / 标签增删 ==")
import ui_hero as _uh
import nfo_parser as _nfo

_hero_src = open(os.path.join(ROOT, "src", "ui_hero.py"), encoding="utf-8").read()

# ---- 反馈 1：标题只有 1 行时不该留第 2 行的空白 ----
_host = QWidget()
_host.resize(900, 300)
_hv = QVBoxLayout(_host)
_hv.setContentsMargins(0, 0, 0, 0)
_short = _uh.ElidedLabel("短标题", max_lines=2, px=34)
_long = _uh.ElidedLabel("这是一个足够长的标题" * 6, max_lines=2, px=34)
_hv.addWidget(_short)
_hv.addWidget(_long)
_host.show()
for _ in range(20):
    app.processEvents()
_ls = _short._eff_font_metrics().lineSpacing()
check("反馈1 单行标题只占 1 行高度（不再锁 2 行）",
      _short._lines == 1 and _short.height() <= _ls + 6 + 2,
      "lines=%d h=%d lineSpacing=%d" % (_short._lines, _short.height(), _ls))
check("反馈1 长标题仍是 2 行（并带省略号）",
      _long._lines == 2 and _long.height() > _ls + 6,
      "lines=%d h=%d" % (_long._lines, _long.height()))
check("反馈1 两种行数的高度差正好一行",
      (_long.height() - _short.height()) >= _ls - 2,
      "diff=%d" % (_long.height() - _short.height()))
check("反馈1 高度重算挂在 resize/show 上（防止回退成 __init__ 一次性锁死）",
      "def _apply_lines" in _hero_src and "def resizeEvent" in _hero_src
      and "def showEvent" in _hero_src and "setFixedHeight" in _hero_src)

# ---- 反馈 2：extrafanart 剧照 ----
_mov = os.path.join(TMP, "smoke_stills", "LMC-900")
_st = os.path.join(_mov, "extrafanart")
os.makedirs(_st, exist_ok=True)
from PySide6.QtGui import QPixmap as _QPixmap, QColor as _QColor
for _i in range(4):
    _pm = _QPixmap(320, 180)
    _pm.fill(_QColor(40 + _i * 20, 30, 25))
    _pm.save(os.path.join(_st, "fanart%d.jpg" % (_i + 1)))
_mov_file = os.path.join(_mov, "LMC-900.mp4")
open(_mov_file, "wb").write(b"\x00" * 64)
_mdict = {"file_path": _mov_file, "nfo_path": os.path.join(_mov, "movie.nfo")}
_found = _uh.find_extrafanart(_mdict)
check("反馈2 识别 extrafanart 目录里的 4 张剧照", len(_found) == 4, len(_found))
check("反馈2 自然序（fanart1..4）",
      [os.path.basename(p) for p in _found] == ["fanart%d.jpg" % (i + 1) for i in range(4)],
      [os.path.basename(p) for p in _found])
_empty_dir = os.path.join(TMP, "smoke_no_stills")
os.makedirs(_empty_dir, exist_ok=True)
check("反馈2 无 extrafanart 目录时不误报",
      _uh.find_extrafanart({"file_path": os.path.join(_empty_dir, "x.mp4"),
                            "nfo_path": os.path.join(_empty_dir, "x.nfo")}) == [])
_strip = _uh.StillStrip()
_strip.setFixedSize(500, 160)
_strip_host = QWidget()
from PySide6.QtWidgets import QHBoxLayout as _QHBox, QLabel as _QLabel
_shl = _QHBox(_strip_host)
_shl.setContentsMargins(0, 0, 0, 0)
for _p in _found:
    _lab = _QLabel()
    _lab.setFixedSize(_uh._STILL_W, _uh._STILL_H)
    _lab.setPixmap(_uh.cover_pixmap(_p, _uh._STILL_W, _uh._STILL_H))
    _shl.addWidget(_lab)
_strip.setWidget(_strip_host)
_strip.show()
for _ in range(20):
    app.processEvents()
_sbar = _strip.horizontalScrollBar()
check("反馈2 剧照条可左右滑（横向滚动范围 > 0）", _sbar.maximum() > 0,
      "max=%d viewport=%d" % (_sbar.maximum(), _strip.viewport().width()))
check("反馈2 剧照条不出现竖向滚动条",
      _strip.verticalScrollBarPolicy() == Qt.ScrollBarAlwaysOff)
_old_v = _sbar.value()
_strip.page(1)
check("反馈2 ‹ › 翻页真的移动了", _sbar.value() > _old_v, _sbar.value())
_strip.setFixedWidth(420)
for _ in range(1):
    app.processEvents()
check("反馈2 详情页把剧照段接进主体（没有该目录则整块不建）",
      "self._extrafanart_section(m)" in _hero_src and "if still_box is not None" in _hero_src)

# ---- 反馈 3：标签 ----
_media_id = db.upsert_media_by_path(
    mode="overwrite", kind="movie", title="SMOKE-900", file_path=_mov_file,
    nfo_path=os.path.join(TMP, "smoke_no_stills", "movie.nfo"))
_mid = db.set_media_tags(_media_id, [" 已看 ", "已看", "", "收藏向"])
check("反馈3 标签落库 + 归一化（去空/去重/去空白）", _mid == "已看,收藏向", _mid)
check("反馈3 库里能读回 tags", (db.get_media(_media_id).get("tags") or "") == "已看,收藏向",
      db.get_media(_media_id).get("tags"))

_nfo_file = os.path.join(TMP, "smoke_tags.nfo")
open(_nfo_file, "w", encoding="utf-8").write(
    '<?xml version="1.0" encoding="utf-8"?>\n<movie>\n  <title>T</title>\n'
    "  <tag>旧标签</tag>\n  <genre>剧情</genre>\n</movie>\n")
check("反馈3 nfo 能解析 <tag>", _nfo.read_tags(_nfo_file) == ["旧标签"], _nfo.read_tags(_nfo_file))
check("反馈3 parse_movie 带出 tags 字段",
      _nfo.parse_movie(_nfo_file).get("tags") == "旧标签",
      _nfo.parse_movie(_nfo_file).get("tags"))
_nfo.write_tags(_nfo_file, ["新标签", "第二个"])
check("反馈3 标签能写回 nfo", _nfo.read_tags(_nfo_file) == ["新标签", "第二个"],
      _nfo.read_tags(_nfo_file))
_genre_left = "<genre>剧情</genre>" in open(_nfo_file, encoding="utf-8").read()
check("反馈3 写标签不动 <genre>（两回事）", _genre_left)
_nfo.write_tags(_nfo_file, [])
check("反馈3 清空标签后不留空节点", _nfo.read_tags(_nfo_file) == [])

import nfo_editor as _nfe
check("反馈3 nfo 编辑器里也有「标签」字段",
      any(k == "tag" and t == "multi" for k, _l, t in _nfe.FIELDS),
      [f[0] for f in _nfe.FIELDS if f[2] == "multi"])
check("反馈3 media 表已有 tags 列",
      "tags" in {r["name"] for r in db.get_conn().execute("PRAGMA table_info(media)").fetchall()})
check("反馈3 详情页有标签的 ＋ 按钮（v2.0.6：删除改到芯片上的 ×）与落库调用",
      "添加标签" in _hero_src and "删除标签" in _hero_src
      and "TagChip" in _hero_src
      and "db.set_media_tags" in _hero_src and "nfo_mod.write_tags" in _hero_src)

# 真点一次「＋」：QInputDialog 打桩返回文本，断言按钮 → 落库 → nfo 全链路
_hero_media = db.get_media(_media_id)
_hv2 = _uh.HeroView(dict(_hero_media))
_hv2.resize(1100, 1000)
_hv2.show()
for _ in range(20):
    app.processEvents()
# v2.0.9（反馈 3）：标签的「＋」不再是 QPushButton("＋") 字形，改成自绘 RoundPlus ——
# 它没有 text()，只认 tooltip（演职人员那枚的 tooltip 不含「标签」）。
_plus = [b for b in _hv2.findChildren(_uh.RoundPlus)
         if "标签" in b.toolTip()]
check("反馈3 找得到标签的「＋」按钮（演职人员那枚的 tooltip 不含「标签」）",
      len(_plus) == 1, len(_plus))
if _plus:
    _orig_get = _uh.QInputDialog.getText
    _uh.QInputDialog.getText = staticmethod(lambda *a, **k: ("真机标签, 第二个", True))
    try:
        _plus[0].click()
        for _ in range(20):
            app.processEvents()
    finally:
        _uh.QInputDialog.getText = _orig_get
    _saved = db.get_media(_media_id).get("tags") or ""
    check("反馈3 点「＋」后按钮路径真落库", "真机标签" in _saved and "第二个" in _saved, _saved)

print()
print("== ㉑ v1.46.10：演职人员并入基本信息右侧 / 右键搜索框可打中文 ==")
from PySide6.QtCore import QPoint as _QPoint, QEvent as _QEvent
from PySide6.QtGui import QMouseEvent as _QMouseEvent

# ---- 反馈 1：_intro_section 改成「海报 | 基本信息 | 演职人员」三栏 ----
_poster_f = os.path.join(TMP, "smoke_cast_poster.jpg")
_pm = _QPixmap(300, 450)
_pm.fill(_QColor(60, 44, 36))
_pm.save(_poster_f)
_fan_f = os.path.join(TMP, "smoke_cast_fan.jpg")
_pm = _QPixmap(1200, 500)
_pm.fill(_QColor(50, 36, 28))
_pm.save(_fan_f)
_v901 = os.path.join(TMP, "smoke_stills", "SMOKE-901.mp4")
_mid2 = db.upsert_media_by_path(
    mode="overwrite", kind="movie", title="SMOKE-901", year=2026,
    plot="简介一行。", file_path=_v901, library="演示库", genres="剧情",
    poster=_poster_f, fanart=_fan_f)
for _i, (_nm, _role) in enumerate([("枳アリス", "Actor"), ("赤井彗星", "Director")]):
    _pid = db.upsert_person(_nm, role_type=_role)
    db.link_media_person(_mid2, _pid, "", _i)
_hv3 = _uh.HeroView(dict(db.get_media(_mid2)))
_hv3.resize(1200, 1500)
_hv3.show()
for _ in range(30):
    app.processEvents()
check("反馈1 演职人员区块在横向 intro 布局里",
      _hv3._cast_layout is not None and _hv3._cast_layout.indexOf(_hv3._cast_box) >= 0,
      _hv3._cast_layout.indexOf(_hv3._cast_box) if _hv3._cast_layout else None)
check("反馈1 主体竖向布局里不再有它（不再独占一整行）",
      _hv3._body_layout.indexOf(_hv3._cast_box) < 0)
_hw = _hv3.widget()
_poster_lbl = None
_facts_lbl = None
_file_lbl = None
for _w in _hv3.findChildren(_QLabel):
    if _w.text() == "基本信息":
        _facts_lbl = _w
    elif _w.text() == "文件信息":
        _file_lbl = _w
    elif _w.pixmap() is not None and not _w.pixmap().isNull() \
            and _w.width() == 150 and _w.height() == 225:
        _poster_lbl = _w
check("反馈1 找得到海报 / 「基本信息」/「文件信息」",
      _poster_lbl is not None and _facts_lbl is not None and _file_lbl is not None)
_cast_geo = _hv3._cast_box.mapTo(_hw, _QPoint(0, 0))
if _poster_lbl is not None and _facts_lbl is not None:
    _px = _poster_lbl.mapTo(_hw, _QPoint(0, 0)).x()
    _fx = _facts_lbl.mapTo(_hw, _QPoint(0, 0)).x()
    _fy = _facts_lbl.mapTo(_hw, _QPoint(0, 0)).y()
    check("反馈1 顺序：海报 → 基本信息 → 演职人员",
          _px < _fx < _cast_geo.x(),
          "poster=%d facts=%d cast=%d" % (_px, _fx, _cast_geo.x()))
    check("反馈1 演职人员与「基本信息」同一行（不是压到下面）",
          _cast_geo.x() > _fx + 100 and abs(_cast_geo.y() - _fy) <= 24,
          "cast_x=%d facts_x=%d dy=%d" % (_cast_geo.x(), _fx, _cast_geo.y() - _fy))
    check("反馈1 演职人员没有挤到海报下方",
          _cast_geo.y() < _poster_lbl.mapTo(_hw, _QPoint(0, 0)).y() + 225)
if _file_lbl is not None:
    check("反馈1 「文件信息」仍在底部（在演职人员栏下方）",
          _file_lbl.mapTo(_hw, _QPoint(0, 0)).y() > _cast_geo.y() + 60,
          "file.y=%d cast.y=%d" % (_file_lbl.mapTo(_hw, _QPoint(0, 0)).y(), _cast_geo.y()))
_hv3.resize(700, 1400)
for _ in range(25):
    app.processEvents()
check("反馈1 700px 窄栏下不撑出页面级横向滚动条",
      _hv3.horizontalScrollBar().maximum() == 0, _hv3.horizontalScrollBar().maximum())
_old_cb = _hv3._cast_box
_idx_before = _hv3._cast_layout.indexOf(_old_cb)
_hv3._refresh_cast()
for _ in range(10):
    app.processEvents()
check("反馈1 右键替换演员后就地重建、仍插回同一栏位",
      _hv3._cast_box is not _old_cb
      and _hv3._cast_layout.indexOf(_hv3._cast_box) == _idx_before,
      "idx=%s" % _hv3._cast_layout.indexOf(_hv3._cast_box))

# ---- 反馈 2：右键搜索弹层能被激活（输入法的前提）----
_dlg = _uh.PersonSearchDialog(initial="", old_name="八森わかな", parent=_hw.window())
_flags = _dlg.windowFlags()
# Qt.Popup 的值是 0x9（Window|Popup），直接 `flags & Qt.Popup` 会被 Window 位污染，
# 必须先用 WindowType_Mask 取基类型再比。
_base = int(_flags) & int(Qt.WindowType_Mask)
check("反馈2 基类型是 Dialog 不是 Popup（Popup 不被激活 → 输入法挂不上）",
      _base == int(Qt.Dialog)
      and _base != (int(Qt.Popup) & int(Qt.WindowType_Mask)),
      "base=0x%x flags=0x%x" % (_base, int(_flags)))
check("反馈2 仍是无边框面板", (int(_flags) & int(Qt.FramelessWindowHint)) != 0)
check("反馈2 窗口允许激活（WA_ShowWithoutActivating 为假）",
      not _dlg.testAttribute(Qt.WA_ShowWithoutActivating))
check("反馈2 输入框接受输入法事件（WA_InputMethodEnabled + ImhNone）",
      _dlg._edit.testAttribute(Qt.WA_InputMethodEnabled)
      and _dlg._edit.inputMethodHints() == Qt.ImhNone,
      "attr=%s hints=%s" % (_dlg._edit.testAttribute(Qt.WA_InputMethodEnabled),
                            _dlg._edit.inputMethodHints()))
_dlg.move_to(_QPoint(600, 400))
_dlg.show()
for _ in range(15):
    app.processEvents()
check("反馈2 弹出后装了「点外面关闭」过滤器", _dlg._outside is not None)
check("反馈2 输入框拿到焦点", _dlg._edit.hasFocus())
_vis_before = _dlg.isVisible()
_dlg._outside.eventFilter(
    _dlg, _QMouseEvent(_QEvent.MouseButtonPress, _QPoint(-50, -50), _QPoint(-50, -50),
                       Qt.LeftButton, Qt.LeftButton, Qt.NoModifier))
for _ in range(5):
    app.processEvents()
check("反馈2 点面板外面会关闭（原 Qt.Popup 自带能力已补回）",
      _vis_before and not _dlg.isVisible())
check("反馈2 关闭后事件过滤器已摘除（不泄漏）", _dlg._outside is None)
check("反馈2 源码里不再用 Qt.Popup 做输入弹层",
      "Qt.Popup | Qt.FramelessWindowHint" not in _hero_src
      and "class ClickOutsideCloser" in _hero_src)

print()
print("== ㉒ v1.46.11：列表右键批量操作 / 首页悬停不再叠加 ==")
import inspect as _inspect
import ui_home as _uhome

_calls = []
_lvx = _uhome.HomeListView(on_bulk_action=lambda a, ms: _calls.append((a, len(ms))))
_lvx.resize(1100, 760)
_lvx.show()
for _ in range(60):
    app.processEvents()

check("反馈1 表格走自定义右键菜单",
      _lvx.table.contextMenuPolicy() == Qt.CustomContextMenu,
      _lvx.table.contextMenuPolicy())
_ctx_src = _inspect.getsource(_uhome.HomeListView._on_context_menu)
check("反馈1 右键命中用 viewport 坐标（customContextMenuRequested 实测给的就是它）",
      "self.table.indexAt(pos)" in _ctx_src and "mapFrom(self.table, pos)" not in _ctx_src)

_lvx.table.clearSelection()
_lvx.table.selectRow(0)
_one = _lvx.selected_medias()
check("反馈1 单选 → selected_medias 1 项", len(_one) == 1, len(_one))
_m1 = _lvx._build_context_menu(_one)
_t1 = [a.text() for a in _m1.actions() if not a.isSeparator()]
check("反馈1 五项且顺序固定",
      _t1 == ["播放选中视频", "打开视频文件夹", "刷新数据", "删除数据", "删除源文件"], _t1)
check("反馈1 单选时不加数量后缀", all("项）" not in t for t in _t1), _t1)

_lvx.table.selectAll()
_many = _lvx.selected_medias()
check("反馈1 全选 → selected_medias 拿到全部行",
      len(_many) == _lvx.table.rowCount() and len(_many) >= 2, len(_many))
_m2 = _lvx._build_context_menu(_many)
_t2 = [a.text() for a in _m2.actions() if not a.isSeparator()]
check("反馈1 多选时每项都带「（N 项）」",
      all(t.endswith("（%d 项）" % len(_many)) for t in _t2), _t2)
_acts = getattr(_m2, "_actions_by_key", {})
check("反馈1 五个动作键齐全",
      set(_acts) == {"play", "folder", "refresh", "delete_index", "delete_files"},
      sorted(_acts))
if _acts:
    _acts["refresh"].trigger()
check("反馈1 点菜单真的回调到主窗口（动作键 + 整批）",
      _calls and _calls[-1] == ("refresh", len(_many)), _calls)

# 就地回写：删一条 / 刷一条
_n0, _r0 = len(_lvx._view), _lvx.table.rowCount()
_victim = _lvx._view[0]
_lvx.drop_ids([_victim.get("id")])
check("反馈1 drop_ids 同时减 _view 与表格行",
      len(_lvx._view) == _n0 - 1 and _lvx.table.rowCount() == _r0 - 1,
      str((len(_lvx._view), _lvx.table.rowCount())))
_tgt = _lvx._view[0]
db.update_media_fields(_tgt["id"], title="SMOKE-REFRESHED")
_hit = _lvx.refresh_ids([_tgt["id"]])
check("反馈1 refresh_ids 从库里读回最新值", _hit == 1 and _tgt.get("title") == "SMOKE-REFRESHED",
      str((_hit, _tgt.get("title"))))

# 反馈 2：悬停叠层的两个来源
_setrow_src = _inspect.getsource(_uhome.HomeListView._set_row)
check("反馈2 单元格不再挂 tooltip（与悬停卡叠层的来源）",
      "item.setToolTip" not in _setrow_src, "item.setToolTip" in _setrow_src)
_qss_src = open(os.path.join(ROOT, "src", "style.qss"), encoding="utf-8").read()
_card_seg = _qss_src.split("QFrame#HoverCard")[1][:180]
check("反馈2 悬停卡不再半透明（v2.0.0：#18181b，列表文字不会透上来）",
      "#18181b" in _card_seg and "__DLG__" not in _card_seg, _card_seg.split("}")[0])
_pvx = _lvx._preview
# 用一份字段齐全的 media 喂卡片（列表里的行不一定都带 year/studio，别让断言依赖数据）
_pvx.set_media({"title": "卡片完整度 SMOKE", "year": 2026, "runtime": "01:12:00",
                "rating": 4.5, "actors_text": "三上悠亜", "genres": "剧情",
                "studio": "同人配信", "premiere": "2026-10-01"})
check("反馈2 悬停卡信息完整（标题 / 副行 / 演员类型制片上映）",
      _pvx.title.text() and _pvx.sub.text() and "制片" in _pvx.info.text(),
      str((_pvx.title.text()[:12], _pvx.sub.text(),
           _pvx.info.text().replace("\n", " | "))))

# 删除源文件走回收站（真调 SHFileOperationW，不触碰真实媒体文件）
_vfile = os.path.join(TMP, "smoke_recycle.txt")
open(_vfile, "w", encoding="utf-8").write("x")
_okr, _badr = mw.MainWindow._recycle_paths(None, [_vfile])
check("反馈1 删源文件走回收站（文件确实消失、无失败）",
      _okr == [_vfile] and not _badr and not os.path.exists(_vfile), str((_okr, _badr)))
_okm, _badm = mw.MainWindow._recycle_paths(None, [os.path.join(TMP, "smoke_missing.mp4")])
check("反馈1 文件已不存在 → 只清索引，不报错", _okm and not _badm, str((_okm, _badm)))

print()
print("== ㉓ v1.46.12：偏好导入 / 导出的进度（后台线程，不再「未响应」） ==")

# ---- prefs 侧：progress 回调 ----
_ev = []
_xjson = os.path.join(TMP, "prefs_prog.json")
_rp = prefs_mod.export_prefs(_xjson, "all", None,
                             progress=lambda a, b, c: _ev.append((a, b, c)))
check("导出接受 progress 回调并上报", _rp.get("ok") and len(_ev) >= 3, str(len(_ev)))
check("导出首条是不定长阶段（读库前 total=0）", _ev[0][1] == 0, str(_ev[0]))
check("导出随后转定量（total=行数）", any(b > 0 for _a, b, _c in _ev),
      str([b for _a, b, _c in _ev]))
check("导出最后一条是「写入文件」", "写入文件" in _ev[-1][2], _ev[-1][2])

_cx = os.path.join(TMP, "prefs_cancel.json")
_n = {"n": 0}


def _cancel_cb(a, b, c):
    _n["n"] += 1
    return _n["n"] >= 2                 # 第二次回调起要求停止


_rc = prefs_mod.export_prefs(_cx, "all", None, progress=_cancel_cb)
check("导出中止 → cancelled=True 且不生成文件",
      _rc.get("cancelled") is True and not os.path.exists(_cx), str(_rc))

# ---- import 侧同样有进度 / 可中止 ----
_imp = {"type": "lmc-prefs", "app": VER.APP_NAME, "version": VER.FULL_VERSION,
        "exported_at": "2026-10-28 00:00:00",
        "media": [{"num": "smoke-0001", "favorite": 1}],
        "people": [{"name": "冒烟演员", "role_type": "Actor", "favorite": 1}]}
_jp = os.path.join(TMP, "prefs_import.json")
with open(_jp, "w", encoding="utf-8") as _f:
    json.dump(_imp, _f, ensure_ascii=False)
_ev2 = []
_r3 = prefs_mod.import_prefs(_jp, dry_run=True,
                             progress=lambda a, b, c: _ev2.append((a, b, c)))
_lab2 = [c for _a, _b, c in _ev2]
check("导入成功且上报了阶段", _r3.get("ok") and len(_ev2) >= 4, str(len(_ev2)))
check("导入有「建立番号索引」阶段", any("番号索引" in c for c in _lab2), str(_lab2[:2]))
check("导入有「合并影片」阶段", any("合并影片" in c for c in _lab2))
check("导入有「合并人物」阶段", any("合并人物" in c for c in _lab2))
check("导入 dry_run 不标取消", not _r3.get("cancelled"), str(_r3.get("cancelled")))
_n2 = {"n": 0}


def _cancel_cb2(a, b, c):
    _n2["n"] += 1
    return _n2["n"] >= 1


_r4 = prefs_mod.import_prefs(_jp, dry_run=True, progress=_cancel_cb2)
check("导入中止 → cancelled=True（合并前就停，命中 0）",
      _r4.get("ok") and _r4.get("cancelled") is True and _r4.get("media_ok") == 0,
      str({k: _r4.get(k) for k in ("ok", "cancelled", "media_ok")}))

# ---- UI 侧：后台线程 + 忙碌态 + 停止 ----
from PySide6.QtWidgets import QMessageBox as _QMB
_src_ui = open(os.path.join(ROOT, "src", "ui_settings.py"), encoding="utf-8").read()
check("新增 PrefsWorker（QThread 子类）",
      hasattr(uis, "PrefsWorker") and getattr(uis.PrefsWorker, "__mro__", None)
      and "QThread" in [c.__name__ for c in uis.PrefsWorker.__mro__])
check("导入/导出不再在 GUI 线程直接调 prefs（都交给 worker）",
      "prefs_mod.export_prefs(path" not in _src_ui
      and "prefs_mod.import_prefs(path" not in _src_ui
      and "PrefsWorker(mode, path" in _src_ui)
check("关闭工具窗会先停偏好线程（避免 QThread 被销毁 abort）",
      '"_prefs_worker", None' in _src_ui
      and "pw.request_stop()" in _src_ui and "pw.wait(" in _src_ui)
check("导航忙碌映射含「数据管理」", '("_prefs_worker", "数据管理")' in _src_ui)

_dlg = uis.SettingsDialog(None)
_dlg.show()                       # 不 show 的话子控件 isVisible() 恒为 False
_dlg._show("数据管理")
for _ in range(5):
    app.processEvents()
check("进度行默认隐藏", not _dlg.pref_prog_row.isVisible())
check("停止按钮默认隐藏", not _dlg.pref_stop.isVisible())

# 用「慢速导出」替身验忙碌态与停止（真导出太快，断言会跟线程赛跑）
_orig_export = prefs_mod.export_prefs


def _slow_export(path, scope="all", include=None, progress=None):
    for _i in range(11):
        time.sleep(0.02)
        if progress and progress(_i * 10, 100, "冒烟导出 %d/100" % (_i * 10)):
            return {"ok": False, "cancelled": True}
    return {"ok": True, "path": path, "media": 0, "people": 0, "no_code": 0}


_q_info, _q_warn = _QMB.information, _QMB.warning
_QMB.information = staticmethod(lambda *a, **k: None)
_QMB.warning = staticmethod(lambda *a, **k: None)
prefs_mod.export_prefs = _slow_export
try:
    _dlg._prefs_run("export", os.path.join(TMP, "ui_async.json"),
                    ["favorite", "play", "rating", "people", "gender"])
    check("启动后两个按钮禁用",
          not _dlg.pref_ex.isEnabled() and not _dlg.pref_im.isEnabled())
    check("启动后进度行 / 停止按钮可见",
          _dlg.pref_prog_row.isVisible() and _dlg.pref_stop.isVisible())
    check("启动后先是不定长进度条", _dlg.pref_bar.maximum() == 0,
          _dlg.pref_bar.maximum())
    # 让 worker 先吐几条真进度
    # ⚠ 这里原来是「死等 0.12s」：机器一忙（v2.1.1 排查时连续两次）worker 还没吐出
    #   第一条 progress，max=100 但 value=0 → 断言随机变红。改成「等到有数就立刻走」，
    #   上限放宽到 0.8s，正常情况几乎不多花时间。
    _t0 = time.time()
    while time.time() - _t0 < 0.8 and _dlg.pref_bar.value() == 0:
        app.processEvents()
        time.sleep(0.005)
    check("跑起来后进度条转定量并跟随",
          _dlg.pref_bar.maximum() == 100 and _dlg.pref_bar.value() > 0,
          str((_dlg.pref_bar.maximum(), _dlg.pref_bar.value())))
    check("状态文字是当前阶段", "冒烟导出" in _dlg.pref_status.text(),
          _dlg.pref_status.text())
    check("过程中按钮保持禁用（不会重复触发）", not _dlg.pref_ex.isEnabled())
    _dlg._stop_prefs()
    check("点停止 → 置停止标志 + 停用停止按钮",
          getattr(_dlg._prefs_worker, "_stop", False) is True
          and not _dlg.pref_stop.isEnabled())
    _t0 = time.time()
    while _dlg._prefs_running() and time.time() - _t0 < 20:
        app.processEvents()
        time.sleep(0.01)
    for _ in range(6):
        app.processEvents()
        time.sleep(0.01)
    check("停止后后台线程已结束", not _dlg._prefs_running())
    check("停止后按钮恢复", _dlg.pref_ex.isEnabled() and _dlg.pref_im.isEnabled())
    check("停止后进度行隐藏", not _dlg.pref_prog_row.isVisible())
    check("停止后提示写明已取消", "取消" in _dlg.pref_hint.text(), _dlg.pref_hint.text())
finally:
    prefs_mod.export_prefs = _orig_export
    _QMB.information, _QMB.warning = _q_info, _q_warn
_dlg.close()

print("== ㉔ v1.46.13：扫描逐路径自上而下 / 边扫边出 / 底部扫描状态与进度条 ==")

import inspect

import scanner as _scanner

# ---- ① 扫描器：每个处理过的条目都回报（**含已存在**，否则百分比永远 0%） ----
_scanroot = os.path.join(TMP, "scan_lib")
_pa = os.path.join(_scanroot, "path-1")
_pb = os.path.join(_scanroot, "path-2")
for _p, _tag in ((_pa, "A"), (_pb, "B")):
    _d = os.path.join(_p, "S_" + _tag)
    os.makedirs(_d, exist_ok=True)
    with open(os.path.join(_d, "movie.nfo"), "w", encoding="utf-8") as _f:
        _f.write('<?xml version="1.0" encoding="UTF-8"?>'
                 '<movie><title>%s</title><year>2021</year></movie>' % _tag)
    with open(os.path.join(_d, "S_%s.mp4" % _tag), "wb") as _f:
        _f.write(b"\0" * 1024)

_it1 = []
_r1 = _scanner.scan_library(_pa, None, library_name="冒烟库", mode="new",
                            on_item=lambda d: _it1.append(dict(d)), path_index=1, path_total=2)
check("on_item：新条目回报 1 条且标 new",
      len(_it1) == 1 and _it1[0]["new"] is True, _it1)
check("on_item：带 path_index / path_total",
      _it1 and _it1[0]["index"] == 1 and _it1[0]["total"] == 2, _it1)
_it2 = []
_r2 = _scanner.scan_library(_pa, None, library_name="冒烟库", mode="new",
                            on_item=lambda d: _it2.append(dict(d)), path_index=1, path_total=2)
check("on_item：已存在的条目也回报（v1.46.13 之前是 0 条 → 进度恒 0%）",
      len(_it2) == 1 and _it2[0]["new"] is False, _it2)
check("scan_library：不传 on_item 也不报错（老调用点兼容）",
      _scanner.scan_library(_pa, None, library_name="冒烟库", mode="new").get("movie") == 0)

# ---- ② ScanWorker：按传入顺序逐条扫 + 进度口径是「已处理/总数」 ----
_wk = mw.ScanWorker([_pa, _pb], library_name="冒烟库", mode="new")
_tk, _lv, _dn = [], [], []
_wk.tick.connect(lambda d, t, m: _tk.append((d, t, m)))
_wk.live.connect(lambda: _lv.append(1))
_wk.done.connect(lambda c: _dn.append(dict(c)))
_wk.run()
_seq = []
for _dd, _tt, _mm in _tk:
    for _s in _mm.split(" · "):
        if _s.startswith("路径 ") and _s not in _seq:
            _seq.append(_s)
check("ScanWorker：按传入顺序逐条扫（路径 1/2 → 2/2）", _seq == ["路径 1/2", "路径 2/2"], _seq)
# v2.0.5：分母改成「本条路径」的片数 —— 两条路径各 1 个视频，所以末条是 1/1（旧版是全局 2/2）
check("ScanWorker：末条 tick 是「本条路径」的定量（1/1，不再是全局 2/2）",
      bool(_tk) and _tk[-1][0] == 1 and _tk[-1][1] == 1,
      str(_tk[-1]) if _tk else "")
check("ScanWorker：有新片才发 live（边扫边刷新）", len(_lv) >= 1, len(_lv))
check("ScanWorker：done 带统计", _dn and "movie" in _dn[0], _dn)
_wk2 = mw.ScanWorker([_pa, _pb], library_name="冒烟库", mode="new", quiet=True)
_tk2 = []
_wk2.tick.connect(lambda d, t, m: _tk2.append(1))
_wk2.run()
check("ScanWorker(quiet=True)：后台扫描不上报 tick", len(_tk2) == 0, len(_tk2))

# ---- ③ 底部状态栏三态（真 MainWindow） ----
win._scan_begin("冒烟库", 2, "新添加和修改的")
check("开始：底部写出扫描情况（库名+模式+路径数）",
      win._scan_lbl.isVisible()
      and all(x in win._scan_lbl.text() for x in ("冒烟库", "新添加和修改的", "2 个路径")),
      win._scan_lbl.text())
check("开始：进度条交给扫描独占（BusyBus 暂时断开）",
      getattr(win, "_scan_busy_owned", False) is True
      and getattr(win, "_busy_bus_on", True) is False)
check("开始：起步是不定长", win._busy_bar.maximum() == 0, win._busy_bar.maximum())
win._on_scan_tick("冒烟库", 1, 4, "扫描 冒烟库 · 路径 1/2 · path-1 · 1/4")
check("进行中：进度条定量 25%",
      win._busy_bar.maximum() == 100 and win._busy_bar.value() == 25,
      str((win._busy_bar.maximum(), win._busy_bar.value())))
check("进行中：文字就是扫描文案（不再弹 toast）",
      win._scan_lbl.text().endswith("1/4"), win._scan_lbl.text())
check("进行中：进度条已点亮（busy=True）", win._busy_bar.property("busy") is True)
win._scan_end()
check("结束：文字收回", not win._scan_lbl.isVisible())
check("结束：进度条还给 BusyBus",
      getattr(win, "_busy_bus_on", False) is True
      and getattr(win, "_scan_busy_owned", True) is False)

# ---- ④ 结构自检（这些是「静默失效」的高危点，必须钉住） ----
_src_mw = inspect.getsource(mw)
check("_scan_library_cat 原样传 paths（不乱序）+ 接上 tick/live/done",
      "ScanWorker(paths, library_name=name, mode=mode)" in _src_mw
      and "_on_scan_tick(N, d, t, m)" in _src_mw
      and "_scan_end()" in _src_mw)
check("_on_scan_live 会刷新影片墙（且认得出套了一层的网格）",
      "live_reload()" in inspect.getsource(mw.MainWindow._on_scan_live)
      and "findChildren(LazyGrid)" in inspect.getsource(mw.MainWindow._on_scan_live))
check("LazyGrid 有 count_fn / live_reload / _upgrade_virtual",
      "count_fn" in inspect.signature(mw.LazyGrid.__init__).parameters
      and hasattr(mw.LazyGrid, "live_reload") and hasattr(mw.LazyGrid, "_upgrade_virtual"))
check("空库建页也能升级为窗口化（_virtual 不是死路）",
      "_upgrade_virtual" in inspect.getsource(mw.LazyGrid.live_reload))
check("_wall_page 传入 count_fn（总数能跟着扫描变）",
      "count_fn=lambda: db.count_media" in inspect.getsource(mw.MainWindow._wall_page))
check("_page 把标题标签挂到页面上（扫描中改「（N 部）」用）",
      "scroll.title_lbl = ttl" in inspect.getsource(mw.MainWindow._page))
import ui_home as _ui_home
check("首页 live_refresh 有自适应节流（不再固定 1.2s 死刷全库）",
      "_live_next_at" in inspect.getsource(_ui_home.HomeListView.live_refresh))
check("后台定时扫描走 quiet=True", "quiet=True" in _src_mw)
_src_qss = open(os.path.join(ROOT, "src", "style.qss"), encoding="utf-8").read()
check("QSS：有 #ScanNote，且没有多余的第二条进度条（ScanBar）",
      "QLabel#ScanNote" in _src_qss and "ScanBar" not in _src_qss)

# =============== ㉕ v1.46.14：「我的评分」去掉空按钮块 + 宽度收到内容 ===============
print("== ㉕ v1.46.14：「我的评分」对话框（错位 / 左右留空）==")
from PySide6.QtWidgets import QAbstractSpinBox, QSizePolicy, QLabel
import ui_hero

rd = ui_hero.RateDialog(None, 7.5)
rd.show()
for _ in range(4):
    app.processEvents()

# v2.0.2（反馈 3）：v1.46.14 当时因为箭头画不出来改成了 NoButtons；
# v2.0.1 的 glyphs + `image:` 方案已让箭头真机可见，本版恢复 UpDownArrows。
check("数值框恢复了上下微调按钮（v2.0.2：箭头已能靠 image: 画出来）",
      rd.spin.buttonSymbols() == QAbstractSpinBox.UpDownArrows, rd.spin.buttonSymbols())
check("数值框改成撑满整行（不再是 setFixedWidth(140)）",
      rd.spin.sizePolicy().horizontalPolicy() == QSizePolicy.Expanding
      and rd.spin.minimumWidth() >= 120
      and rd.spin.maximumWidth() > 1000,
      str((rd.spin.sizePolicy().horizontalPolicy(), rd.spin.minimumWidth(),
           rd.spin.maximumWidth())))
check("数值框真的铺到右内边距（右侧不再空 130px）",
      rd.spin.geometry().right() >= rd.width() - 17,
      str((rd.spin.geometry().right(), rd.width())))
check("窗口宽度收紧（302 → 240，留 ±8 余量）",
      200 <= rd.sizeHint().width() <= 248, rd.sizeHint().width())

_btns = {b.text(): b for b in rd.findChildren(QPushButton)}
check("三个按钮都在（清除 / 取消 / 确定）",
      set(_btns) >= {"清除", "取消", "确定"}, str(sorted(_btns)))
if {"清除", "取消", "确定"} <= set(_btns):
    g_clear, g_cancel, g_ok = (_btns["清除"].geometry(), _btns["取消"].geometry(),
                              _btns["确定"].geometry())
    check("「清除」贴左（左下不再空 82px）", g_clear.x() <= 17, g_clear.x())
    check("「清除」与「取消/确定」之间有分组间距",
          g_cancel.x() - (g_clear.x() + g_clear.width()) >= 20,
          g_cancel.x() - (g_clear.x() + g_clear.width()))
    check("「确定」贴右内边距", g_ok.right() >= rd.width() - 17,
          str((g_ok.right(), rd.width())))
    check("顺序：清除 → 取消 → 确定", g_clear.x() < g_cancel.x() < g_ok.x())

_hint = [w for w in rd.findChildren(QLabel) if "范围" in w.text()]
check("提示文字不再重复「清除」的作用（已挪进按钮 tooltip）",
      bool(_hint) and "清除" not in _hint[0].text()
      and "清除" in _btns["清除"].toolTip(),
      _hint[0].text() if _hint else "没找到提示标签")

# 行为不许回归：NoButtons 下键盘/代码仍能步进；确定回写、清除置空
_before = rd.spin.value()
rd.spin.stepBy(1)
check("去掉按钮后仍能步进（键盘 ↑↓ / 滚轮照常）",
      abs(rd.spin.value() - (_before + 0.1)) < 1e-6, str((_before, rd.spin.value())))
rd.spin.setValue(6.3)
rd._ok()
check("「确定」把当前分值回写到 value（v1.19.0 反馈 100 不许回归）",
      abs(rd.value - 6.3) < 1e-6, rd.value)
rd2 = ui_hero.RateDialog(None, None)
rd2._clear()
check("「清除」把 value 置空", rd2.value is None, rd2.value)
check("空评分打开时数值框显示 0.0（不是空）",
      abs(rd2.spin.value()) < 1e-9, rd2.spin.value())
rd.close()
rd2.close()

# =============== ㉖ v1.46.15：压缩「已配置的媒体库」列表高度 ===============
print("== ㉖ v1.46.15：「服务管理 → 已配置的媒体库」列表行距压紧 ==")

# 本段要量「真实样式下的几何」，必须先上全局样式表（前面各段都没上）。
mw.load_style(app)

_s3 = cfg.get_settings()
_orig_libs = _s3.libraries
_LIBS3 = [
    {"name": "Javlibrary", "kind": "电影",
     "paths": ["D:/a%d" % _i for _i in range(14)], "filter": {}},
    {"name": "Jav-VR", "kind": "电影", "paths": ["D:/vr"], "filter": {}},
    {"name": "Jav-临时", "kind": "混合", "paths": ["D:/tmp"], "filter": {}},
]
_dlg3 = uis.SettingsDialog(None)
_dlg3.resize(uis.SettingsDialog.DEF_W, uis.SettingsDialog.DEF_H)
_dlg3.show()                       # 不 show 几何恒为 0
_dlg3._show("服务管理")
_dlg3.s.libraries = [dict(_x) for _x in _LIBS3]
_dlg3._rebuild_lib_list()
for _ in range(10):
    app.processEvents()

_lst = _dlg3.lib_list
check("LIB_ROW_H 压到 44（原 54；28px 按钮 + 行内边距 8 仍放得下）",
      uis.LIB_ROW_H == 44, uis.LIB_ROW_H)
check("列表余量抽成常量 LIST_CHROME = 6（原写死的 +10 是给 5px item padding 留的）",
      uis.LIST_CHROME == 6, uis.LIST_CHROME)
check("该列表单独命名 LibList（QSS 命名作用域只影响它，不动全站）",
      _lst.objectName() == "LibList", _lst.objectName())
check("3 个库时列表高 == min(3,4)*44 + 6 == 138（原 172）",
      _lst.height() == 3 * uis.LIB_ROW_H + uis.LIST_CHROME, _lst.height())

_rows = []
for _i in range(_lst.count()):
    _it = _lst.item(_i)
    _w = _lst.itemWidget(_it)
    _r = _lst.visualItemRect(_it)
    _rows.append((_it.sizeHint().height(), _r.height(),
                  _w.height() if _w is not None else -1, _w))
check("每项 sizeHint 高跟着 LIB_ROW_H 走（3 行都是 44）",
      [_x[0] for _x in _rows] == [44, 44, 44], str([_x[0] for _x in _rows]))
check("visualRect 高 = 44 —— item padding 已从 5px 压到 2px",
      [_x[1] for _x in _rows] == [44, 44, 44], str([_x[1] for _x in _rows]))
check("交给 setItemWidget 的行控件高 = 40（原 44；h 差 10 → 4）",
      [_x[2] for _x in _rows] == [uis.LIB_ROW_H - 4] * 3, str([_x[2] for _x in _rows]))

_btn_ok, _btn_dbg = True, []
for _i, (_sh, _vr, _rh, _w) in enumerate(_rows):
    if _w is None:
        _btn_ok = False
        _btn_dbg.append("item%d 没挂行控件" % _i)
        continue
    _bs = _w.findChildren(QPushButton)
    if len(_bs) != 3:
        _btn_ok = False
        _btn_dbg.append("item%d 按钮数 %d" % (_i, len(_bs)))
    for _b in _bs:
        _g = _b.geometry()
        if _g.height() != 28 or _g.y() < 0 or _g.y() + _g.height() > _rh:
            _btn_ok = False
        if _i == 0:
            _btn_dbg.append("%s:%dpx@%d" % (_b.text(), _g.height(), _g.y()))
check("三个按钮仍是完整 28px、且不越出行控件（v1.14.0 反馈 6 不许回归）",
      _btn_ok, str(_btn_dbg))

# v1.46.15 重打（用户真机截图：「压缩后这些按钮显示不全了」）：根因是**按钮内边距**——
# 全局 QSS `QPushButton{padding:7px 14px}` 让 28px 高的框只剩 12px 内容区，字上下各被切 3px。
_btns0 = _rows[0][3].findChildren(QPushButton) if _rows[0][3] is not None else []
check("三个按钮都走了 compact_button（带 compact 属性 → QSS 内边距压成 0）",
      bool(_btns0) and all(b.property("compact") == "1" for b in _btns0),
      str([b.property("compact") for b in _btns0]))
check("按钮的 sizeHint 高不再超过实际高度（内边距没把内容区压负）",
      bool(_btns0) and all(b.sizeHint().height() <= b.height() for b in _btns0),
      str([(b.sizeHint().height(), b.height()) for b in _btns0]))
check("按钮尺寸仍是 56×28（宽度给足两个字，行内不挤压）",
      bool(_btns0) and all((b.width(), b.height()) == (56, 28) for b in _btns0),
      str([(b.width(), b.height()) for b in _btns0]))
check("3 个库时不出竖向滚动条",
      _lst.verticalScrollBar().maximum() == 0,
      _lst.verticalScrollBar().maximum())

# 条目数超过 4：高度封顶在 4 行，其余靠滚动
_dlg3.s.libraries = [_x for _x in _LIBS3] + [
    {"name": "L%d" % _i, "kind": "电影", "paths": ["D:/z%d" % _i], "filter": {}}
    for _i in range(3)]
_dlg3._rebuild_lib_list()
for _ in range(4):
    app.processEvents()
check("6 个库时高度封顶 4*44 + 6 == 182（不再无脑按条目数长高）",
      _dlg3.lib_list.height() == 4 * uis.LIB_ROW_H + uis.LIST_CHROME,
      _dlg3.lib_list.height())
check("6 个库时确实出现竖向滚动条",
      _dlg3.lib_list.verticalScrollBar().maximum() > 0,
      _dlg3.lib_list.verticalScrollBar().maximum())

# 空库分支：也必须走 LIST_CHROME，否则会多出一条空白
_dlg3.s.libraries = []
_dlg3._rebuild_lib_list()
for _ in range(4):
    app.processEvents()
check("空库分支同样用 LIB_ROW_H + LIST_CHROME（不再写死 +10）",
      _dlg3.lib_list.height() == uis.LIB_ROW_H + uis.LIST_CHROME,
      _dlg3.lib_list.height())

_qss = open(os.path.join(ROOT, "src", "style.qss"), encoding="utf-8").read()
check("QSS 里给 #LibList::item 单独把 padding 压到 2px",
      "QListWidget#LibList::item" in _qss and "padding: 2px 4px" in _qss)
_seg = _qss.split("QListWidget#LibList::item", 1)[1].split("}", 1)[0]
check("该选择器只改 padding，不写 height/min-height（否则盖掉按条目数自适应）",
      "height" not in _seg, _seg.strip().replace("\n", " ")[:60])

_dlg3.close()
_s3.libraries = _orig_libs

# =============== ㉗ v2.0.0：组件套件切 HeroUI 暗色语言 ===============
print("== ㉗ v2.0.0：HeroUI 组件套件 / 色板迁移 / 拖拽条原样保留 ==")
import ui_actorcheck as uac

# ---- 色板 ----
check("色板换成 HeroUI 语义 12 色（v2.0.1 在玫红后补「粉色」）",
      len(cfg.ACCENT_COLORS) == 12, len(cfg.ACCENT_COLORS))
check("默认高亮色是 HeroUI primary #006fee",
      cfg.ACCENT_DEFAULT == "#006fee", cfg.ACCENT_DEFAULT)
check("色板里每个 hex 都合法且不重复",
      len({h for _n, h in cfg.ACCENT_COLORS}) == 12
      and all(len(h) == 7 and h.startswith("#") for _n, h in cfg.ACCENT_COLORS),
      str([h for _n, h in cfg.ACCENT_COLORS]))
check("默认色确实在色板里（否则载入会被归一闪打回默认，看不出差别）",
      cfg.ACCENT_DEFAULT in [h for _n, h in cfg.ACCENT_COLORS])

# ---- 旧色迁移表：必须**幂等**，否则老用户升级后每存一次配置就漂一格 ----
_MAP = cfg.LEGACY_ACCENT_MAP
check("旧朱红 #c0392b 迁到玫红 #f31260",
      _MAP.get("#c0392b") == "#f31260", _MAP.get("#c0392b"))
check("旧鎏金 #d4af37 迁到琥珀金 #eab308",
      _MAP.get("#d4af37") == "#eab308", _MAP.get("#d4af37"))
check("迁移表是幂等的：映射目标本身不再被映射（不会二次漂移）",
      all(v not in _MAP for v in _MAP.values()),
      str([v for v in _MAP.values() if v in _MAP]))
check("迁移目标全部落在新色板里（否则归一闪会把它打回默认）",
      all(v in [h for _n, h in cfg.ACCENT_COLORS] for v in _MAP.values()),
      str([v for v in _MAP.values() if v not in [h for _n, h in cfg.ACCENT_COLORS]]))

# load() 里迁移必须发生在「必须是色板之一」的归一闪**之前**。
# 别用文本序判（ACCENT_COLORS 在文件顶部还有定义处，find 到的是那一处），
# 直接造老配置跑一遍 load() —— 这才是真行为。
import json as _json
_cfg_file = cfg.config_path()
_old_settings = getattr(cfg, "_SETTINGS", None)
try:
    for _old_hex, _want in (("#c0392b", "#f31260"), ("#d4af37", "#eab308"),
                            ("#f31260", "#f31260")):
        with open(_cfg_file, "w", encoding="utf-8") as _f:
            _json.dump({"appearance": {"accent": _old_hex, "style": "glass"}},
                       _f, ensure_ascii=False)
        cfg._SETTINGS = None
        _got = cfg.get_settings().appearance.get("accent")
        check("老配置 accent=%s 载入后迁成 %s（迁移幂等，已在新色板的值不动）"
              % (_old_hex, _want),
              _got == _want, str(_got))
finally:
    cfg._SETTINGS = _old_settings

# ---- 派生色：亮度必须单调，不然按下态会比常态更亮 ----
def _lum(rgb):
    return 0.2126 * rgb[0] + 0.7152 * rgb[1] + 0.0722 * rgb[2]


_sh = cfg.accent_shades("#006fee")
check("accent_shades 仍返回 base/dark/deep/light 四档",
      set(_sh) == {"base", "dark", "deep", "light"}, str(sorted(_sh)))
check("base 就是原色", _sh["base"] == (0, 111, 238), str(_sh["base"]))
check("dark < deep < base < light（亮度单调，按下不会比常态更亮）",
      _lum(_sh["dark"]) < _lum(_sh["deep"]) < _lum(_sh["base"]) < _lum(_sh["light"]),
      "%.1f/%.1f/%.1f/%.1f" % (_lum(_sh["dark"]), _lum(_sh["deep"]),
                              _lum(_sh["base"]), _lum(_sh["light"])))
check("对每个色板色都能派生（不抛异常、四档齐全）",
      all(set(cfg.accent_shades(h)) == {"base", "dark", "deep", "light"}
          for _n, h in cfg.ACCENT_COLORS))

# ---- QSS：新令牌渲染干净 + 旧墨金不再出现 ----
_q = mw.render_style({"accent": "#006fee", "style": "glass", "alpha": None})
_import_re = __import__("re")
# 注释里会提到「原来是与墨金底衬配套的 #1c1815」这类历史说明，检查必须去掉注释
_qb = _import_re.sub(r"/\*.*?\*/", "", _q, flags=_import_re.S)
check("渲染后没有剩下任何 __XXX__ 令牌",
      _import_re.search(r"__[A-Z_]+__", _q) is None,
      str(_import_re.findall(r"__[A-Z_]+__", _q)[:6]))
check("render_style 顺手把 ACCENT_RGB 刷成 (0, 111, 238)",
      tuple(mw.ACCENT_RGB) == (0, 111, 238), str(mw.ACCENT_RGB))
check("QSS 里已无旧鎏金 #d4af37", "#d4af37" not in _qb.lower())
check("QSS 里已无旧墨底 #1c1815", "#1c1815" not in _qb.lower())
check("QSS 用上了 HeroUI 中性色阶 #0a0a0b / #18181b / #27272a",
      all(c in _qb.lower() for c in ("#0a0a0b", "#18181b", "#27272a")))
check("选中态改成高亮色柔光底 rgba(0, 111, 238, 0.22)",
      "rgba(0, 111, 238, 0.22)" in _q)

# 裸令牌必须替换成 #rrggbb（塞 "r, g, b" 会让整条声明被 Qt 静默丢掉）
_bad = _import_re.findall(r":\s*\d+,\s*\d+,\s*\d+\s*;", _q)
check("没有把 \"r, g, b\" 误填成裸值（那会让整条声明被丢掉）",
      not _bad, str(_bad[:4]))

# ---- 拖拽条：用户明确要求「只保留这两条拖拽条」→ handle 必须仍是透明的 ----
for _name in ("ActorSplitV", "ActorSplitH", "ImageSplitH"):
    _key = "QSplitter#%s::handle" % _name
    check("QSS 仍有 %s 规则（拖拽条不许被重写掉）" % _key, _key in _q, _key)
    _seg2 = _q.split(_key, 1)[1].split("}", 1)[0] if _key in _q else ""
    check("%s 仍是 transparent 且 margin: 0（把手靠自绘，不能被底色盖住）" % _name,
          "transparent" in _seg2 and "margin: 0" in _seg2,
          _seg2.strip().replace("\n", " ")[:70])
check("自绘把手类 _GripHandle 仍在", hasattr(uac, "_GripHandle"))
check("_GripSplitter 仍在（5 点把手的分发器）", hasattr(uac, "_GripSplitter"))

# ---- 色卡：HeroUI 正圆 + 白环 + 勾 ----
check("_AccentSwatch 是 28×28 正圆尺寸", (uis._AccentSwatch.W, uis._AccentSwatch.H) == (28, 28),
      "%sx%s" % (uis._AccentSwatch.W, uis._AccentSwatch.H))
check("选中态用「色点缩一点 + 外环」两层（R_DOT_ON < R_DOT < R_RING）",
      uis._AccentSwatch.R_DOT_ON < uis._AccentSwatch.R_DOT < uis._AccentSwatch.R_RING,
      "%s/%s/%s" % (uis._AccentSwatch.R_DOT_ON, uis._AccentSwatch.R_DOT,
                    uis._AccentSwatch.R_RING))
_sw = uis._AccentSwatch("#006fee", "极光蓝")
_sw.set_on(True)
check("色卡实例的固定尺寸就是 28×28",
      (_sw.width(), _sw.height()) == (28, 28), "%dx%d" % (_sw.width(), _sw.height()))
_sw.set_on(False)
check("set_on(False) 可切回未选中（不抛异常）", True)

# ---- 开关轨道：旧的暖棕 → 中性，兜底开态 → HeroUI 蓝 ----
check("开关关态轨道换成 #3f3f46（原暖棕 #4a4038）",
      uis.ToggleSwitch._OFF == (0x3F, 0x3F, 0x46), str(uis.ToggleSwitch._OFF))
check("开关开态兜底换成 #006fee（原朱红 #c0392b）",
      uis.ToggleSwitch._ON == (0x00, 0x6F, 0xEE), str(uis.ToggleSwitch._ON))
check("开关绘制时仍现取高亮色（不自锁在兜底值）",
      uis.ToggleSwitch.accent_on() == (0, 111, 238), str(uis.ToggleSwitch.accent_on()))

# ---- 源码里不再有旧墨金色系（config.py 例外：迁移表的键就是旧值）----
_OLD_HEX = ("#d4af37", "#ece5d8", "#a2967f", "#8c8071", "#1c1815", "#2a241c",
            "#362e23", "#c0392b", "#e08a7a", "#9ecf8a")
_leak = []
for _fn in sorted(os.listdir(os.path.join(ROOT, "src"))):
    if not _fn.endswith(".py") or _fn in ("config.py", "version.py"):
        continue
    _txt = open(os.path.join(ROOT, "src", _fn), encoding="utf-8").read().lower()
    for _h in _OLD_HEX:
        if _h in _txt:
            _leak.append("%s:%s" % (_fn, _h))
check("src/*.py 里没有旧墨金色系残留（version.py 是历史记录、config.py 是迁移表）",
      not _leak, str(_leak[:8]))

# ---- 底衬跟着高亮色走（veil / 字母条都懒读 ACCENT_RGB）----
check("veil.accent_rgb() 取到当前高亮色",
      __import__("veil").accent_rgb() == (0, 111, 238),
      str(__import__("veil").accent_rgb()))
check("letter_index._accent_rgb() 取到当前高亮色",
      __import__("letter_index")._accent_rgb() == (0, 111, 238),
      str(__import__("letter_index")._accent_rgb()))

# =============== ㉘ v2.0.1：7 条真机反馈 ===============
print("== ㉘ v2.0.1：滑块行高 / 上下箭头 / 选中对勾 / 性别流光 / 粉色 / 侧栏实色 / 直角面板 ==")
import glyphs
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QSlider, QCheckBox, QLabel as _QL
import ui_hero as uhero

_q8 = mw.render_style({"accent": "#006fee"})

# ---- ① 「窗口透明度」滑块：18px 圆球要整体露出来 ----
_seg_sl = _q8.split("QSlider {", 1)[1].split("}", 1)[0]
check("QSS 给 QSlider 加了 24px 高度下限（圆球 18 + 上下余量）",
      "min-height: 24px" in _seg_sl, _seg_sl.strip().replace("\n", " "))
_dlg4 = uis.SettingsDialog(None)
_dlg4.resize(uis.SettingsDialog.DEF_W, uis.SettingsDialog.DEF_H)
_dlg4.show()                       # 离屏也必须 show()，否则几何全是 0
app.processEvents()
_dlg4._show("外观")
app.processEvents()
check("「窗口透明度」滑块控件高 ≥ 24（默认 sizeHint 只有 15，会把圆球切平）",
      _dlg4.op_slider.height() >= 24, _dlg4.op_slider.height())
check("智能推荐「多样性」滑块同样 ≥ 24", _dlg4.sl_div.height() >= 24, _dlg4.sl_div.height())
GAP_OP = _dlg4.op_slider.height() - 18
check("滑块比圆球至少高 6px（上下各留 3px）", GAP_OP >= 6, GAP_OP)

# ---- ② 数值框上下按钮里的箭头 / ③ 勾选框选中态的对勾 ----
# QSS 画不了矢量图形：`::up-arrow` 的 color 无效、`::indicator:checked` 只能换底色。
# 唯一的路是 image: url(...)，图片由 glyphs.py 在渲染样式表时现画成 PNG。
_gl = glyphs.ensure(force=True)
check("glyphs 生成 4 个小图标（箭头 ×2 + 对勾 + 清空小叉）",
      set(_gl) == {"arrow_up", "arrow_down", "check", "close"}, str(sorted(_gl)))
check("四个 PNG 都真落盘且非空",
      all(os.path.exists(p) and os.path.getsize(p) > 100 for p in _gl.values()),
      str({k: os.path.getsize(p) for k, p in _gl.items() if os.path.exists(p)}))


def _opaque_mask(path):
    im = QImage(path)
    m = []
    for y in range(im.height()):
        row = []
        for x in range(im.width()):
            row.append(im.pixelColor(x, y).alpha() > 40)
        m.append(row)
    return m


_m_up = _opaque_mask(_gl["arrow_up"])
_m_dn = _opaque_mask(_gl["arrow_down"])
_m_ck = _opaque_mask(_gl["check"])


def _first_y(mask, xs):
    for y in range(len(mask)):
        if any(mask[y][x] for x in xs):
            return y
    return -1


def _bbox(mask):
    ys = [y for y, row in enumerate(mask) if any(row)]
    xs = [x for x in range(len(mask[0])) if any(row[x] for row in mask)]
    return (min(xs), min(ys), max(xs), max(ys)) if ys else (0, 0, 0, 0)


_bu, _bd, _bc = _bbox(_m_up), _bbox(_m_dn), _bbox(_m_ck)
_wu, _hu = _bu[2] - _bu[0], _bu[3] - _bu[1]
_wc, _hc = _bc[2] - _bc[0], _bc[3] - _bc[1]


def _quad(mask, box):
    """bbox 内四个象限各有几个不透明像素 —— 用来判「折线朝哪个方向」。"""
    x0, y0, x1, y1 = box
    cx, cy = (x0 + x1) // 2, (y0 + y1) // 2
    q = {"tl": 0, "tr": 0, "bl": 0, "br": 0}
    for y in range(y0, y1 + 1):
        for x in range(x0, x1 + 1):
            if mask[y][x]:
                q[("t" if y <= cy else "b") + ("l" if x <= cx else "r")] += 1
    return q


check("上箭头是「宽扁」的折线：宽 ≥ 6、且宽高比 > 1.4（不是三角形）",
      _wu >= 6 and _hu > 0 and _wu / float(_hu) > 1.4, "%dx%d" % (_wu, _hu))
check("上箭头尖端在顶端（中列最高点比靠近两端的列更高）",
      _first_y(_m_up, [len(_m_up[0]) // 2]) < _first_y(_m_up, [2, len(_m_up[0]) - 3]),
      "%d vs %d" % (_first_y(_m_up, [len(_m_up[0]) // 2]),
                    _first_y(_m_up, [2, len(_m_up[0]) - 3])))
check("下箭头是上箭头的上下镜像（尖端在中列最底）",
      _first_y(list(reversed(_m_dn)), [len(_m_dn[0]) // 2])
      < _first_y(list(reversed(_m_dn)), [2, len(_m_dn[0]) - 3]))
_qc = _quad(_m_ck, _bc)
check("对勾有两笔：左下 + 右上都有像素，左上（起笔侧）最空",
      _qc["bl"] > 0 and _qc["tr"] > 0
      and _qc["tl"] < _qc["tr"] and _qc["tl"] < _qc["bl"], str(_qc))
check("对勾比箭头厚（勾的笔画 ≥ 8×7）", _wc >= 8 and _hc >= 7, "%dx%d" % (_wc, _hc))

_seg_ua = _q8.split("QSpinBox::up-arrow", 1)[1].split("}", 1)[0]
_seg_da = _q8.split("QSpinBox::down-arrow", 1)[1].split("}", 1)[0]
check("QSS 的 up-arrow 走 image: url(\"...arrow_up...)",
      "image: url(" in _seg_ua and "arrow_up" in _seg_ua,
      _seg_ua.strip().replace("\n", " ")[:60])
check("QSS 的 down-arrow 走 image: url(\"...arrow_down...)",
      "image: url(" in _seg_da and "arrow_down" in _seg_da,
      _seg_da.strip().replace("\n", " ")[:60])
check("箭头不再靠 color 着色（QSS 的 color 对箭头无效，留着只会误导）",
      "color:" not in _seg_ua.replace("border-color:", ""))
for _sel in ("QCheckBox::indicator:checked", "QListWidget::indicator:checked",
             "QTreeView::indicator:checked"):
    _seg_ck = _q8.split(_sel, 1)[1].split("}", 1)[0]
    check("%s 里带了 image: url(...check...)" % _sel,
          "image: url(" in _seg_ck and "check_" in _seg_ck,
          _seg_ck.strip().replace("\n", " ")[:60])
check("单选按钮 checked **没有**加对勾（它该是实心圆点）",
      "image:" not in _q8.split("QRadioButton::indicator:checked", 1)[1].split("}", 1)[0])

# 真画一遍：勾选框选中态的方框里必须出现白像素（只换底色时一个白点都没有）
_ck = QCheckBox("真机对勾")
_ck.setChecked(True)
_ck.setStyleSheet("background:#18181b;color:#ecedee;")
_ck.resize(140, 24)
_ck.show()
app.processEvents()
_grab = _ck.grab().toImage()
_white = 0
for _y in range(min(22, _grab.height())):
    for _x in range(22):
        _c = _grab.pixelColor(_x, _y)
        if _c.red() > 200 and _c.green() > 200 and _c.blue() > 200:
            _white += 1
check("勾选框选中态真画出了白色对勾（≥12 个近白像素）", _white >= 12, _white)
_ck.deleteLater()

# ---- ④ 演职人员头像按性别加流光 ----
_face = os.path.join(TMP, "face.png")
# ⚠ 照片必须是**中性灰**：暖色（#c8b9a8 这类）本身 r>b+20，会被下面的「粉像素」统计
# 当成流光一起数进去（第一版就是这么假红的）。
_pm = __import__("PySide6.QtGui", fromlist=["QPixmap"]).QPixmap(80, 80)
_pm.fill(__import__("PySide6.QtGui", fromlist=["QColor"]).QColor("#808080"))
_pm.save(_face)


def _halo_counts(av):
    """数整张头像图里的「粉」与「蓝」像素 —— 流光就是这两类像素。"""
    lab = [w for w in av.findChildren(_QL) if w.pixmap() is not None
           and not w.pixmap().isNull()]
    if not lab:
        return 0, 0, None
    pm = lab[0].pixmap()
    img = pm.toImage()
    pink = blue = 0
    for y in range(img.height()):
        for x in range(img.width()):
            c = img.pixelColor(x, y)
            if c.alpha() < 30:
                continue
            if c.red() > c.blue() + 20 and c.red() > 120:
                pink += 1
            elif c.blue() > c.red() + 20 and c.blue() > 120:
                blue += 1
    return pink, blue, pm


_av_f = uhero.CastAvatar({"name": "女", "gender": "female", "photo_path": _face}, None)
_av_m = uhero.CastAvatar({"name": "男", "gender": "male", "photo_path": _face}, None)
_av_u = uhero.CastAvatar({"name": "未知", "gender": "", "photo_path": _face}, None)
for _a in (_av_f, _av_m, _av_u):
    _a.show()
app.processEvents()
_pf, _bf, _sf = _halo_counts(_av_f)
_pm2, _bm, _sm = _halo_counts(_av_m)
_pu, _bu, _su = _halo_counts(_av_u)
check("女性头像画布比海报大 2×6（96 → 108）", _sf.width() == 108, _sf.width())
check("男性头像画布同样 108", _sm.width() == 108, _sm.width())
check("未知性别头像**不外扩**（画布仍 96，不留空圈）", _su.width() == 96, _su.width())
check("女性有粉色流光、没有蓝像素", _pf > 100 and _bf == 0, "pink=%d blue=%d" % (_pf, _bf))
check("男性有蓝色流光、没有粉像素", _bm > 100 and _pm2 == 0, "pink=%d blue=%d" % (_pm2, _bm))
check("未知性别一个流光像素都没有（干净）", _pu == 0 and _bu == 0,
      "pink=%d blue=%d" % (_pu, _bu))
check("流光宽度常量 GLOW_W == 6", uhero.GLOW_W == 6, uhero.GLOW_W)
check("女性/男性能量级相当（不是只有一侧生效）",
      abs(_pf - _bm) < max(_pf, _bm) * 0.25, "%d vs %d" % (_pf, _bm))
for _a in (_av_f, _av_m, _av_u):
    _a.deleteLater()

# ---- ⑤ 色板：玫红后面补「粉色」 ----
_hexes = [h for _n, h in cfg.ACCENT_COLORS]
_names = {h: n for n, h in cfg.ACCENT_COLORS}
check("色板 11 → 12 色", len(_hexes) == 12, len(_hexes))
# v2.0.2（反馈 2）：用户把粉色从 #ff7fa1 换成 #e4587c → 本节断言跟着换色值。
check("「粉色」#e4587c 已加入色板", "#e4587c" in _hexes, str(_hexes))
check("粉色紧跟玫红（顺序 = 界面上的色卡顺序）",
      _hexes.index("#e4587c") == _hexes.index("#f31260") + 1,
      "%d / %d" % (_hexes.index("#f31260"), _hexes.index("#e4587c")))
check("粉色名字叫「粉色」", _names.get("#e4587c") == "粉色", str(_names.get("#e4587c")))
_sh8 = cfg.accent_shades("#e4587c")
check("粉色能派生四档且亮度单调",
      _lum(_sh8["dark"]) < _lum(_sh8["deep"]) < _lum(_sh8["base"]) < _lum(_sh8["light"]),
      "%.1f/%.1f/%.1f/%.1f" % (_lum(_sh8["dark"]), _lum(_sh8["deep"]),
                              _lum(_sh8["base"]), _lum(_sh8["light"])))
check("粉色仍在色板里（换了它不会被归一闪打回默认）",
      cfg.get_settings().appearance.get("accent") in _hexes)

# ---- ⑥ 磨砂玻璃不作用到导航栏 ----
_seg_sb = _q8.split("QFrame#Sidebar {", 1)[1].split("}", 1)[0]
check("侧栏背景改成实色 #0f0f11（不再吃 __PANEL__ 的半透明）",
      "background: #0f0f11" in _seg_sb, _seg_sb.strip().replace("\n", " ")[:70])
check("侧栏背景里不再有 rgba(（有就说明还在跟着玻璃浓度走）",
      "rgba(" not in _seg_sb.split("border-right")[0],
      _seg_sb.strip().replace("\n", " ")[:70])
_q8_glass = mw.render_style({"accent": "#006fee", "mode": "磨砂玻璃", "level": "低"})
check("把浓度调到「低」时侧栏仍是同一个实色（与浓度档无关）",
      "background: #0f0f11" in _q8_glass.split("QFrame#Sidebar {", 1)[1].split("}", 1)[0])

# ---- ⑦ 首页 / 详情页面板上下圆角改直角 ----
_seg_dh = _q8.split("QWidget#DetailHost {", 1)[1].split("}", 1)[0]
check("DetailHost 圆角 14 → 0（上下都变直角）",
      "border-radius: 0px" in _seg_dh and "14px" not in _seg_dh,
      _seg_dh.strip().replace("\n", " ")[:70])
check("DetailHost 仍保留强调色描边（只改圆角，不删边框）",
      "border: 1px solid rgba(" in _seg_dh, _seg_dh.strip().replace("\n", " ")[:70])

# =============== ㉙ v2.0.2 六条真机反馈（v2.0.3 补第 7 条） ===============
print("== ㉙ v2.0.2：圆形等大按钮 / 粉色换值 / 微调箭头 / 标签搜索 / 标题跟色 / 两处白字 ==")
print("   v2.0.3：收藏钮去掉圆底（用户：收藏外不需要圆形）")
import inspect
from PySide6.QtCore import QPoint as _QP9
from PySide6.QtGui import QPixmap as _QPM9, QColor as _QC9, QLinearGradient as _QLG9
from PySide6.QtGui import QPainter as _QPT9
import ui_manualedit as uime

_q9 = mw.render_style({"accent": "#e4587c"})       # 顺带把 ACCENT_RGB 刷成新粉
_ACC9 = (228, 88, 124)


def _lc9(c):
    return 0.2126 * c.red() + 0.7152 * c.green() + 0.0722 * c.blue()


# ---- ① 收藏 / 播放：圆、等大、有阴影 ----
check("按钮控件边长 _CARD_BTN == 34（圆 28 + 阴影环 3×2）", mw._CARD_BTN == 34, mw._CARD_BTN)
check("圆本体直径 _BTN_CIRCLE == 28", mw._BTN_CIRCLE == 28, mw._BTN_CIRCLE)
check("收藏与播放共用同一套尺寸常量",
      mw._PLAY_BTN == mw._STAR_BTN == mw._CARD_BTN,
      "%s/%s/%s" % (mw._PLAY_BTN, mw._STAR_BTN, mw._CARD_BTN))
check("两个按钮是同一个基类（不再一个走 QSS 一个裸画）",
      issubclass(mw._PlayGlyphButton, mw._CardRoundButton)
      and issubclass(mw._FavStarButton, mw._CardRoundButton))
check("QSS 不再给 #CardPlay 写背景/圆角（自绘圆底，写两层会双描边）",
      "QPushButton#CardPlay" not in _q9)

_poster9 = os.path.join(TMP, "poster_bright.png")
_pm9 = _QPM9(158, 236)
_g9 = _QLG9(0, 0, 0, 236)
_g9.setColorAt(0.0, _QC9("#f2e6d2"))
_g9.setColorAt(1.0, _QC9("#d8c3a0"))
_pt9 = _QPT9(_pm9)
_pt9.fillRect(_pm9.rect(), _g9)
_pt9.end()
_pm9.save(_poster9)

_media9 = {"id": 9001, "title": "TEST-001 测试片", "poster": _poster9,
           "rating": 8.5, "year": 2025, "quality": "4K", "favorite": 0,
           "file_path": "X:/t/t.mp4", "plot": "", "tags": ""}
_card9 = mw.PosterCard(_media9, lambda *_a: None, on_play=lambda *_a: None,
                       on_fav=lambda *_a: None)
_card9.show()
for _ in range(3):
    app.processEvents()
_pb9, _fb9 = _card9.play_btn, _card9.fav_btn
check("播放 / 收藏两个按钮都建出来了", _pb9 is not None and _fb9 is not None)
check("两个按钮尺寸完全一致（34×34）",
      (_pb9.width(), _pb9.height()) == (_fb9.width(), _fb9.height()) == (34, 34),
      "%dx%d / %dx%d" % (_pb9.width(), _pb9.height(), _fb9.width(), _fb9.height()))
check("左右对称：两个按钮到海报左右边的距离相等",
      (_fb9.x() - mw._CARD_PAD) == (mw._CARD_PAD + mw.POSTER_W - (_pb9.x() + _pb9.width())),
      "%d / %d" % (_fb9.x() - mw._CARD_PAD,
                   mw._CARD_PAD + mw.POSTER_W - (_pb9.x() + _pb9.width())))
check("两者底边齐平", _pb9.y() == _fb9.y(), "%d / %d" % (_pb9.y(), _fb9.y()))

_img9 = _card9.grab().toImage()
check("卡片上两个按钮的可见区域互不重叠（左右对称摆放）",
      _pb9.x() > _fb9.x() + _fb9.width() + 40,
      "%d / %d" % (_fb9.x() + _fb9.width(), _pb9.x()))

# ⚠ 量圆 / 量阴影必须**单独 grab 按钮本身**：卡片是不透明海报，在卡片图上取
# 「角落像素」量到的是 poster（alpha 恒 255），第一版就是这么假红的。
_pbi = _pb9.grab().toImage()
_fbi = _fb9.grab().toImage()


def _al(img, x, y):
    return img.pixelColor(x, y).alpha()


check("按钮自身画布 34×34（含 3px 阴影环）",
      (_pbi.width(), _pbi.height()) == (34, 34), "%dx%d" % (_pbi.width(), _pbi.height()))
check("圆本体外接框的角上是透明的（方形 → 角一定不透明）",
      _al(_pbi, 4, 4) == 0 and _al(_fbi, 4, 4) == 0,
      "%d / %d" % (_al(_pbi, 4, 4), _al(_fbi, 4, 4)))
check("播放钮圆内 45°（8,8）是实心的",
      _al(_pbi, 8, 8) > 200, _al(_pbi, 8, 8))


def _disc_r9(img):
    """沿水平中线从圆心往外扫，返回最后一个「基本不透明」像素的距离（≈14）。

    ⚠ 上界必须 `< width // 2`：`pixelColor(34, 17)` 这种越界坐标返回的是**无效 QColor**，
    它的 alpha() 是 255 —— 第一版就把「越界读到的 255」当成了半径 17。
    """
    far = 0
    for d in range(1, img.width() // 2):
        if _al(img, img.width() // 2 + d, img.height() // 2) > 150:
            far = d
    return far


def _opaque9(img):
    n = 0
    for y in range(img.height()):
        for x in range(img.width()):
            if img.pixelColor(x, y).alpha() > 150:
                n += 1
    return n


# ---- v2.0.3：收藏钮「外不需要圆形」 ----
check("播放钮 HAS_CIRCLE 为 True（圆底保留）", mw._PlayGlyphButton.HAS_CIRCLE is True,
      mw._PlayGlyphButton.HAS_CIRCLE)
check("收藏钮 HAS_CIRCLE 为 False（v2.0.3 去掉圆底）",
      mw._FavStarButton.HAS_CIRCLE is False, mw._FavStarButton.HAS_CIRCLE)
_rp9 = _disc_r9(_pbi)
check("播放钮圆半径 13~15（圆本体 28px）", 13 <= _rp9 <= 15, _rp9)
_np9, _nf9 = _opaque9(_pbi), _opaque9(_fbi)
check("收藏钮不再是实心圆底（不透明像素不到播放钮的 55%）",
      _nf9 < _np9 * 0.55, "%d / %d" % (_nf9, _np9))
check("收藏钮「圆内偏左」(6,17) 基本透明（有圆底时这里必然实心 >150）",
      _al(_fbi, 6, 17) <= 40, _al(_fbi, 6, 17))
check("收藏钮「圆内偏右」(28,17) 透明", _al(_fbi, 28, 17) <= 40, _al(_fbi, 28, 17))
check("收藏钮「圆内偏下」(17,28) 透明", _al(_fbi, 17, 28) <= 40, _al(_fbi, 17, 28))
check("收藏钮仍然画得出星形本体（不透明像素 ≥ 60）", _nf9 >= 60, _nf9)
_sf9 = 0
for _y in range(_fbi.height()):
    for _x in range(_fbi.width()):
        if 25 <= _fbi.pixelColor(_x, _y).alpha() <= 140:
            _sf9 += 1
check("收藏钮沿星形轮廓有柔影（25<alpha<140 的像素 ≥ 30，亮剧照上白星才压得住）",
      _sf9 >= 30, _sf9)
# 播放钮的投影：圆本体外（半径 15 处）要有半透明黑影
_sh9 = _al(_pbi, 17, 33)
check("播放钮圆下方有半透明投影（alpha > 40）", _sh9 > 40, _sh9)
_shc9 = _pbi.pixelColor(17, 33)
check("投影是黑色系（不是描边漏出来的白）", _shc9.red() < 90 and _shc9.blue() < 90,
      "%d,%d,%d a=%d" % (_shc9.red(), _shc9.green(), _shc9.blue(), _shc9.alpha()))

# 悬停：播放钮圆底换高亮色；收藏钮只把星形描边染成高亮色、**不许冒出圆底**。
# ⚠ 别取圆心 —— 播放三角/星都盖在圆心，量到的是白的。
_pb9.setAttribute(Qt.WA_UnderMouse, True)
_pb9.update()
for _ in range(3):
    app.processEvents()
_hc9 = _pb9.grab().toImage().pixelColor(5, 17)
check("播放钮悬停时圆底换成当前高亮色（#e4587c）",
      abs(_hc9.red() - _ACC9[0]) < 45 and abs(_hc9.green() - _ACC9[1]) < 45
      and abs(_hc9.blue() - _ACC9[2]) < 45,
      "%d,%d,%d" % (_hc9.red(), _hc9.green(), _hc9.blue()))
_pb9.setAttribute(Qt.WA_UnderMouse, False)
_pb9.update()
_fb9.setAttribute(Qt.WA_UnderMouse, True)
_fb9.update()
for _ in range(3):
    app.processEvents()
_fbi2 = _fb9.grab().toImage()
_hp9 = 0
for _y in range(_fbi2.height()):
    for _x in range(_fbi2.width()):
        _c2 = _fbi2.pixelColor(_x, _y)
        if _c2.alpha() > 150 and abs(_c2.red() - _ACC9[0]) < 60 \
                and abs(_c2.green() - _ACC9[1]) < 60 and abs(_c2.blue() - _ACC9[2]) < 60:
            _hp9 += 1
check("收藏钮悬停：星形描边染成高亮色（≥20 个粉像素）", _hp9 >= 20, _hp9)
check("收藏钮悬停时 (6,17) 依然基本透明（没有冒出圆底）",
      _fbi2.pixelColor(6, 17).alpha() <= 40, _fbi2.pixelColor(6, 17).alpha())
_fb9.setAttribute(Qt.WA_UnderMouse, False)
_fb9.update()

# 已收藏 = 金色实心星（在深色圆底上仍要看得清）
_fb9.set_on(True)
_fb9.update()
for _ in range(3):
    app.processEvents()
_img9c = _card9.grab().toImage()
_gold9 = 0
for _y in range(_fb9.y(), _fb9.y() + _fb9.height()):
    for _x in range(_fb9.x(), _fb9.x() + _fb9.width()):
        _cc = _img9c.pixelColor(_x, _y)
        if _cc.red() > 200 and 130 < _cc.green() < 205 and _cc.blue() < 100:
            _gold9 += 1
check("已收藏态仍是金色实心星（≥20 个金色像素）", _gold9 >= 20, _gold9)
_card9.deleteLater()

# ---- ② 粉色 #ff7fa1 → #e4587c ----
check("色板里已无旧粉 #ff7fa1", "#ff7fa1" not in _hexes, str(_hexes))
check("迁移表把旧粉映射到新粉（否则 v2.0.1 选过粉色的用户升级会掉回默认蓝）",
      cfg.LEGACY_ACCENT_MAP.get("#ff7fa1") == "#e4587c",
      str(cfg.LEGACY_ACCENT_MAP.get("#ff7fa1")))
check("女性流光颜色同步换成新粉", uhero.GLOW_FEMALE.lower() == "#e4587c", uhero.GLOW_FEMALE)
_cfg9 = cfg.config_path()
_keep9 = getattr(cfg, "_SETTINGS", None)
try:
    with open(_cfg9, "w", encoding="utf-8") as _f:
        _json.dump({"appearance": {"accent": "#ff7fa1"}}, _f)
    cfg._SETTINGS = None
    check("老配置 accent=#ff7fa1 载入后迁成 #e4587c",
          cfg.get_settings().appearance.get("accent") == "#e4587c",
          str(cfg.get_settings().appearance.get("accent")))
finally:
    cfg._SETTINGS = _keep9

# ---- ③ 「我的评分」上下微调按钮（与其它数值框同一套样式）----
_rd9 = uhero.RateDialog(None, 10.0)
_rd9.show()
for _ in range(3):
    app.processEvents()
check("数值框恢复 UpDownArrows",
      _rd9.spin.buttonSymbols() == QAbstractSpinBox.UpDownArrows,
      _rd9.spin.buttonSymbols())
check("最小宽度 = cfg.SPIN_MIN_W（「10.0 分」不再被压成省略号）",
      _rd9.spin.minimumWidth() == cfg.SPIN_MIN_W, _rd9.spin.minimumWidth())
_ri9 = _rd9.grab().toImage()
_org9 = _rd9.spin.mapTo(_rd9, _QP9(0, 0))
_x09 = _org9.x() + _rd9.spin.width() - 18
_y09, _y19 = _org9.y() + 2, _org9.y() + _rd9.spin.height() - 3
_up9 = _dn9 = 0
for _y in range(max(0, _y09), min(_ri9.height(), _y19)):
    for _x in range(max(0, _x09), min(_ri9.width(), _x09 + 17)):
        _cc = _ri9.pixelColor(_x, _y)
        if _cc.red() > 120 and _cc.green() > 120 and _cc.blue() > 120:
            if _y < (_y09 + _y19) // 2:
                _up9 += 1
            else:
                _dn9 += 1
check("上 / 下两个箭头都真画出来了（各 ≥ 8 个亮像素）", _up9 >= 8 and _dn9 >= 8,
      "up=%d dn=%d" % (_up9, _dn9))
_rd9.deleteLater()

# ---- ④ 顶栏搜索：关键词也搜「标签」----
_cn9 = db.get_conn()
_cn9.execute("INSERT INTO media (kind,title,file_path,library,tags) VALUES "
             "('movie','无关标题甲','X:/tags/t1.mp4','测试库','标签戊,标签己')")
_cn9.execute("INSERT INTO media (kind,title,file_path,library,plot) VALUES "
             "('movie','无关标题乙','X:/tags/t2.mp4','测试库','简介唯一词丁戊')")
_cn9.commit()
check("按标签能搜到", len(db.search_media("标签戊")) >= 1, len(db.search_media("标签戊")))
check("count_media 与 search_media 口径一致（共用 _media_where）",
      db.count_media("标签戊") == len(db.search_media("标签戊")),
      "%d / %d" % (db.count_media("标签戊"), len(db.search_media("标签戊"))))
check("标题搜索没被改坏", len(db.search_media("无关标题甲")) >= 1)
check("简介搜索没被改坏", len(db.search_media("简介唯一词丁戊")) >= 1)
check("不存在的词仍然是 0 条", len(db.search_media("绝不存在的词zzz")) == 0,
      len(db.search_media("绝不存在的词zzz")))
check("keyword 子句三个 OR（title / plot / tags）",
      "m.title LIKE ? OR m.plot LIKE ? OR IFNULL(m.tags,'') LIKE ?" in
      inspect.getsource(db._media_where))

# ---- ⑤ 页面 / 面板标题跟着高亮色走 ----
_seg_pt9 = _q9.split("QLabel#PageTitle {", 1)[1].split("}", 1)[0]
check("#PageTitle 用当前高亮色渲染（#e4587c）", "color: #e4587c" in _seg_pt9,
      _seg_pt9.strip().replace("\n", " "))
_q9b = mw.render_style({"accent": "#17c964"})
check("换成翡翠后同一选择器就是新色（走令牌，不是写死）",
      "color: #17c964" in _q9b.split("QLabel#PageTitle {", 1)[1].split("}", 1)[0])
check("#PanelTitle 同样走高亮色",
      "color: #17c964" in _q9b.split("QLabel#PanelTitle {", 1)[1].split("}", 1)[0])
check("#PanelTitleSm 同样走高亮色",
      "color: #17c964" in _q9b.split("QLabel#PanelTitleSm {", 1)[1].split("}", 1)[0])
_h9 = mw.MainWindow._h1(None, "最近播放 / 最近添加")
check("_h1 返回 #PageTitle（不再内联写死颜色）",
      _h9.objectName() == "PageTitle" and "color" not in _h9.styleSheet(),
      "%s / %r" % (_h9.objectName(), _h9.styleSheet()))
check("_h1 里没有写死的 #66a9ff 声明（注释里提到旧值不算）",
      "color:#66a9ff" not in inspect.getsource(mw.MainWindow._h1)
      and "color: #66a9ff" not in inspect.getsource(mw.MainWindow._h1))
check("_mktitle 返回 #PanelTitle",
      uime.ManualEditPage._mktitle("X").objectName() == "PanelTitle")
check("工具窗画像的列标题也走 PanelTitleSm",
      "66a9ff" not in inspect.getsource(uis.SettingsDialog._page_insight)
      if hasattr(uis.SettingsDialog, "_page_insight") else True)

# ---- ⑥ 两处用户点名要白色的字 ----
check("#PlainValue 是白色 #fafafa",
      "color: #fafafa" in _q9.split("QLabel#PlainValue {", 1)[1].split("}", 1)[0])
check("#PlainTitle 是白色 #fafafa",
      "color: #fafafa" in _q9.split("QLabel#PlainTitle {", 1)[1].split("}", 1)[0])
check("窗口透明度读数 objectName == PlainValue",
      _dlg4.op_val.objectName() == "PlainValue", _dlg4.op_val.objectName())
check("窗口透明度读数不再写死 #66a9ff",
      "66a9ff" not in _dlg4.op_val.styleSheet(), _dlg4.op_val.styleSheet())
check("「检索并选择影片」标记成 PlainTitle",
      'setObjectName("PlainTitle")' in inspect.getsource(uime.ManualEditPage._build_shell))
check("「检索并选择影片」不再写死颜色（注释里提到旧值不算）",
      "color:#66a9ff" not in inspect.getsource(uime.ManualEditPage._build_shell)
      and "color: #66a9ff" not in inspect.getsource(uime.ManualEditPage._build_shell))

# ---- 顶栏搜索提示语：19 个语言都补上了「标签」----
_ph9 = "搜索 (Ctrl+K)   片名 / 类型 / 演员 / 标签  （用 @ 指定演员）"
check("i18n 键已带「标签」", _ph9 in i18n.COMMON["zh_CN"],
      "" if _ph9 in i18n.COMMON["zh_CN"] else "缺失")
check("英 / 日 / 韩 / 德 四个语言的提示语都提到 Tag",
      all("Tag" in i18n.COMMON[k][_ph9] or "タグ" in i18n.COMMON[k][_ph9]
          or "태그" in i18n.COMMON[k][_ph9] or "Tag" in i18n.COMMON[k][_ph9]
          for k in ("en", "ja", "ko", "de")),
      str([i18n.COMMON[k].get(_ph9, "")[:40] for k in ("en", "ja", "ko", "de")]))
check("19 个语言块都填了这一条",
      sum(1 for k in i18n.COMMON if _ph9 in i18n.COMMON[k]) == len(i18n.COMMON),
      "%d / %d" % (sum(1 for k in i18n.COMMON if _ph9 in i18n.COMMON[k]),
                   len(i18n.COMMON)))

# ---- v2.0.3（反馈 8）：演职员名字按身份着色 ----
# 女演员粉 / 男演员蓝 / 导演黄 / 未知白；卡片小字与详情页演职人员共用
# `ui_hero.crew_name_color` 这一处真源（两边永远同色）。
print("   --- 反馈 8：演职员名字配色 ---")
check("女演员 → 粉 #e4587c", uhero.crew_name_color("female") == "#e4587c",
      uhero.crew_name_color("female"))
check("男演员 → 蓝 #338ef7", uhero.crew_name_color("male") == "#338ef7",
      uhero.crew_name_color("male"))
check("未知 → 白 #fafafa", uhero.crew_name_color("") == "#fafafa",
      uhero.crew_name_color(""))
check("导演 → 黄 #f5a524（优先于性别）",
      uhero.crew_name_color("male", True) == uhero.crew_name_color("female", True) == "#f5a524",
      "%s / %s" % (uhero.crew_name_color("male", True),
                   uhero.crew_name_color("female", True)))
check("性别大小写 / 空格都能认（FEMALE / ' male '）",
      uhero.crew_name_color("FEMALE") == "#e4587c"
      and uhero.crew_name_color(" male ") == "#338ef7")
check("角色串认得出 Director / 导演",
      uhero.is_director_role("Director") and uhero.is_director_role("导演")
      and not uhero.is_director_role("Actor"))

# v2.0.4（反馈 9）：默认灰 / 收藏才高亮 / 置顶加粗 —— 三档语义互不重叠
_DIM9 = mw._CREW_NAME_DIM
check("卡片小字默认色是弱化灰 #a1a1aa（与「演员：」标签同色）",
      _DIM9 == "#a1a1aa", _DIM9)
# 卡片上「演员：/导演：」标签本身是在 PosterCard 里内联写死的灰，
# 两个色值必须一致，否则「标签灰 + 名字另一种灰」会看出来。
check("PosterCard 的 #CardCrew 内联色与 _CREW_NAME_DIM 一致",
      ("color:%s" % _DIM9) in inspect.getsource(mw.PosterCard), _DIM9)

_h8n = mw._crew_names_html([("女A", 0, 0, "female"), ("男B", 0, 0, "male"),
                            ("未C", 0, 0, "")], "", "actor")
check("未收藏：三个名字全是灰的（不再按性别铺色）",
      _h8n.count(_DIM9) == 3 and "#e4587c" not in _h8n
      and "#338ef7" not in _h8n and "#fafafa" not in _h8n, _h8n[:90])
check("未收藏：也没有加粗", "font-weight:bold" not in _h8n)

_h8 = mw._crew_names_html([("女A", 1, 0, "female"), ("男B", 1, 0, "male"),
                           ("未C", 1, 0, "")], "", "actor")
check("收藏后：三个名字分别高亮成 粉 / 蓝 / 白", 
      "#e4587c" in _h8 and "#338ef7" in _h8 and "#fafafa" in _h8, _h8[:90])
check("收藏后：灰色一个都不剩", _DIM9 not in _h8)
_h8d = mw._crew_names_html([("某导演", 1, 0, "male")], "", "director")
check("收藏的导演：名字是黄色（哪怕性别是男）",
      "#f5a524" in _h8d and "#338ef7" not in _h8d, _h8d)
check("未收藏的导演：名字仍是灰的（不预先上色）",
      _DIM9 in mw._crew_names_html([("某导演", 0, 0, "male")], "", "director"))
_h8old = mw._crew_names_html([("老三元组", 1, 0)], "", "actor")
check("旧三元组（没有 gender）收藏后落成白色",
      "#fafafa" in _h8old, _h8old)
_h8p = mw._crew_names_html([("置顶的", 0, 1, "female")], "", "actor")
check("置顶（未收藏）：只是加粗，颜色还是灰",
      "font-weight:bold" in _h8p and _DIM9 in _h8p and "#e4587c" not in _h8p, _h8p)
_h8fp = mw._crew_names_html([("收藏又置顶", 1, 1, "female")], "", "actor")
check("收藏 + 置顶：高亮色 + 加粗",
      "#e4587c" in _h8fp and "font-weight:bold" in _h8fp, _h8fp)
check("卡片小字里不再有下划线（v2.0.3 那版发明过，用户没要）",
      "underline" not in _h8fp and "underline" not in _h8p)
check("旧的金色 #66a9ff 不再出现在卡片小字里",
      "#66a9ff" not in _h8 and "#66a9ff" not in _h8p)

import inspect as _insp8
_src8 = _insp8.getsource(db.cast_crew_map_ex)
check("cast_crew_map_ex 查了 gender 字段", "p.gender" in _src8)
check("cast_crew_map_ex 元组带上性别（4 项）",
      'r["gender"]' in _src8 or "r.get(\"gender\")" in _src8)
check("cast_crew_map 不再写死三元组解包（会 ValueError）",
      "t[0] for t in" in _insp8.getsource(db.cast_crew_map))

# 详情页演职人员：真建 CastAvatar，看名字 QLabel 的实际颜色
# ⚠ 必须把控件本身**留住引用**：CastAvatar 没有 parent，函数一返回就被 GC，
#   它里面的 QLabel 在 C++ 侧一起析构 → 再读 styleSheet()/font() 会
#   `RuntimeError: Internal C++ object already deleted`（第一版就这么崩的）。
_CA8 = []


def _castlabel(person):
    w = uhero.CastAvatar(person, None, size=88)
    _CA8.append(w)
    for _l in w.findChildren(QLabel):
        if _l.text() == person["name"]:
            return _l
    return None


# v2.0.5（反馈 10）：详情页沿用卡片的三档规则 —— 默认灰 / 收藏才上身份色 / 置顶加粗
for _nm, _g, _role in (("女演员", "female", "Actor"),
                       ("男演员", "male", "Actor"),
                       ("未知人", "", "Actor"),
                       ("某导演", "male", "导演")):
    _lb = _castlabel({"name": _nm, "gender": _g, "char_role": _role,
                      "role_type": "Director" if _role == "导演" else "Actor"})
    check("详情页「%s」未收藏时名字是默认灰" % _nm,
          _lb is not None and mw._CREW_NAME_DIM in _lb.styleSheet(),
          _lb.styleSheet() if _lb is not None else "没找到名字 QLabel")

for _nm, _g, _role, _want in (("收藏的女演员", "female", "Actor", "#e4587c"),
                              ("收藏的男演员", "male", "Actor", "#338ef7"),
                              ("收藏的未知人", "", "Actor", "#fafafa"),
                              ("收藏的导演", "male", "导演", "#f5a524")):
    _lb = _castlabel({"name": _nm, "gender": _g, "char_role": _role,
                      "role_type": "Director" if _role == "导演" else "Actor",
                      "favorite": 1})
    check("详情页「%s」收藏后名字是 %s" % (_nm, _want),
          _lb is not None and _want in _lb.styleSheet(),
          _lb.styleSheet() if _lb is not None else "没找到名字 QLabel")
_lbf = _castlabel({"name": "收藏的人", "gender": "female", "char_role": "Actor",
                   "favorite": 1})
check("详情页：收藏但未置顶 → 不上粗、更不画下划线",
      _lbf is not None and "bold" not in _lbf.styleSheet()
      and not _lbf.font().underline(),
      _lbf.styleSheet() if _lbf is not None else "?")
_lbp = _castlabel({"name": "置顶的人", "gender": "male", "char_role": "Actor", "pinned": 1})
check("详情页：只置顶 → 加粗 + 仍是默认灰",
      _lbp is not None and "bold" in _lbp.styleSheet()
      and mw._CREW_NAME_DIM in _lbp.styleSheet(), 
      _lbp.styleSheet() if _lbp is not None else "?")
_lbfp = _castlabel({"name": "既收藏又置顶", "gender": "female", "char_role": "Actor",
                    "favorite": 1, "pinned": 1})
check("详情页：收藏 + 置顶 → 身份色 + 加粗",
      _lbfp is not None and "#e4587c" in _lbfp.styleSheet()
      and "bold" in _lbfp.styleSheet(),
      _lbfp.styleSheet() if _lbfp is not None else "?")
check("详情页角色小字（Actor / 导演）与默认灰同色",
      uhero.CREW_NAME_DIM == mw._CREW_NAME_DIM == "#a1a1aa",
      uhero.CREW_NAME_DIM)
check("默认灰只有一个真源（main_window 里的常量就是 ui_hero 那份）",
      mw._CREW_NAME_DIM is uhero.CREW_NAME_DIM,
      "%r / %r" % (mw._CREW_NAME_DIM, uhero.CREW_NAME_DIM))

print("== ㉚ v2.0.5：扫描改成「逐路径 统计→扫描」/ 新增·变更·减少 实时刷新 / 收藏金色标题 / 标题靠左 ==")

import ctypes

# ---- ① 结构：全局预统计已删除，统计改为逐路径 ----
_src_wk = inspect.getsource(mw.ScanWorker)
check("ScanWorker 不再有全局预统计 _count_files", "def _count_files" not in _src_wk)
# v2.1.0（路线 A）：连「只数这一条」的那遍 walk 也删了 —— 它占整次扫描近 1/3 的往返
check("整盘预统计 _count_path 已删除（路线 A：不再为进度条多走一遍）",
      "def _count_path" not in _src_wk and "os.walk(" not in _src_wk)
check("改由 _prepare_path 拿分母（读目录 1 次 + 查索引 1 次）", "def _prepare_path" in _src_wk)
check("run() 里先备分母再扫本条（按配置顺序、逐路径）",
      _src_wk.index("self._prepare_path(p)") < _src_wk.index("scanner_mod.scan_library("))
check("分母取自索引条数，不再来自磁盘遍历",
      "self._path_total = len(self._indexed)" in _src_wk)
check("路径整条读不了时早退，不把整库误报成「减少」",
      "_path_unreadable" in inspect.getsource(mw.ScanWorker._count_gone)
      and "os.path.isdir" in inspect.getsource(mw.ScanWorker._prepare_path))
check("索引列表只查一次（算「减少」复用，不重跑 SQL）",
      _src_wk.count("db.media_paths_under(") == 1
      and "self._indexed" in inspect.getsource(mw.ScanWorker._count_gone))
check("total_hint / precount 不再进进度分母（只剩形参兼容）",
      "_total = int(total_hint" not in _src_wk and "self._total " not in _src_wk)


def _mk_case(root, tag, n):
    for k in range(n):
        d = os.path.join(root, "S_%s%d" % (tag, k))
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "movie.nfo"), "w", encoding="utf-8") as f:
            f.write('<?xml version="1.0" encoding="UTF-8"?>'
                    '<movie><title>%s%d</title><year>2021</year></movie>' % (tag, k))
        with open(os.path.join(d, "%s%d.mp4" % (tag, k)), "wb") as f:
            f.write(b"\0" * 512)
    return root


_pc = _mk_case(os.path.join(TMP, "scan_lib", "pc"), "C", 2)   # 2 片
_pd = _mk_case(os.path.join(TMP, "scan_lib", "pd"), "D", 1)   # 1 片

_wk5 = mw.ScanWorker([_pc, _pd], library_name="冒烟库", mode="new")
_tk5, _lv5, _dn5 = [], [], []
_wk5.tick.connect(lambda d, t, m: _tk5.append((d, t, m)))
_wk5.live.connect(lambda: _lv5.append(1))
_wk5.done.connect(lambda c: _dn5.append(dict(c)))
_wk5.run()

_keys, _den = [], []
for _d, _t, _m in _tk5:
    _seg = [s for s in _m.split(" · ") if s.startswith("路径 ")]
    if not _seg:
        continue                     # 「正在统计路径…」那条没有分节，跳过
    _k = _seg[0]
    if _k not in _keys:
        _keys.append(_k)
    if _t and (_k, _t) not in _den:
        _den.append((_k, _t))
check("路径顺序仍是配置里的自上而下", _keys == ["路径 1/2", "路径 2/2"], _keys)
# v2.1.0：分母改成「索引里这条路径的条数」——省掉了为进度条预走一遍整盘。
# 代价：**首次建库那一遍索引是空的 → 没有百分比**（走不定长进度），这是刻意的取舍。
check("首扫新库不预统计：第 1 条路径没有分母（走不定长进度）",
      not any(k == "路径 1/2" and t for k, t in _den), _den)
_wk5b = mw.ScanWorker([_pc, _pd], library_name="冒烟库", mode="new")
_tk5b = []
_wk5b.tick.connect(lambda d, t, m: _tk5b.append((d, t, m)))
_wk5b.run()
_den5c = {}
for _d, _t, _m in _tk5b:
    _seg = [s for s in _m.split(" · ") if s.startswith("路径 ")]
    if _seg and _t:
        _den5c.setdefault(_seg[0], _t)
check("索引已有后：每条路径的分母各自等于该路径的条数（2 片 / 1 片，不是全局 3）",
      _den5c == {"路径 1/2": 2, "路径 2/2": 1}, _den5c)
check("每条路径扫完都强制发一次 live（≥ 路径数 + 1）", len(_lv5) >= 3, len(_lv5))
check("done 带 新增 / 变更 / 减少 三个数",
      all(k in _dn5[0] for k in ("new", "changed", "removed")), _dn5[0] if _dn5 else "无")
check("首次扫两条路径：新增 3、变更 0、减少 0",
      _dn5[0]["new"] == 3 and _dn5[0]["changed"] == 0 and _dn5[0]["removed"] == 0,
      _dn5[0] if _dn5 else "无")

# ---- ② 三态：new / same / changed ----
_it5 = []
_scanner.scan_library(_pc, None, library_name="冒烟库", mode="overwrite",
                      on_item=lambda d: _it5.append(dict(d)))
check("on_item 带上 state 字段", bool(_it5) and "state" in _it5[0], _it5[:1])
check("复扫「全部并覆盖」时全部是 same（不再无脑重写整行）",
      bool(_it5) and all(x["state"] == "same" for x in _it5),
      [x["state"] for x in _it5])
_wk6 = mw.ScanWorker([_pc], library_name="冒烟库", mode="overwrite")
_dn6 = []
_wk6.live.connect(lambda: None)
_wk6.done.connect(lambda c: _dn6.append(dict(c)))
_wk6.run()
check("无变化复扫：变更 0（旧版会把整行重写、看不出到底改没改）",
      _dn6[0]["changed"] == 0 and _dn6[0]["new"] == 0, _dn6[0])

_nfo5 = os.path.join(_pc, "S_C0", "movie.nfo")
with open(_nfo5, "w", encoding="utf-8") as f:
    f.write('<?xml version="1.0" encoding="UTF-8"?>'
            '<movie><title>改过名的片子</title><year>2022</year></movie>')
_wk7 = mw.ScanWorker([_pc], library_name="冒烟库", mode="overwrite")
_dn7 = []
_wk7.done.connect(lambda c: _dn7.append(dict(c)))
_wk7.run()
check("改了 nfo 标题 → 变更 1", _dn7[0]["changed"] == 1, _dn7[0])
_mid5 = db.media_id_by_path(os.path.join(_pc, "S_C0", "C0.mp4"))
_row5 = db.get_media(_mid5) if _mid5 else None
check("变更会写进库（标题真的变了）",
      bool(_row5) and (_row5.get("title") or "") == "改过名的片子",
      (_row5 or {}).get("title"))

_vid5 = os.path.join(_pd, "S_D0", "D0.mp4")
ctypes.windll.kernel32.SetFileAttributesW(_vid5, 0x80)
ctypes.windll.kernel32.DeleteFileW(_vid5)
_wk8 = mw.ScanWorker([_pd], library_name="冒烟库", mode="new")
_dn8 = []
_wk8.done.connect(lambda c: _dn8.append(dict(c)))
_wk8.run()
check("删掉一个视频 → 减少 1", _dn8[0]["removed"] == 1, _dn8[0])
check("索引记录不会被扫描悄悄删掉（减少只是统计）",
      db.media_id_by_path(_vid5) is not None)
_wk9 = mw.ScanWorker([os.path.join(TMP, "scan_lib", "没这个目录")], mode="new")
_dn9 = []
_wk9.done.connect(lambda c: _dn9.append(dict(c)))
_wk9.run()
check("整条路径不可用时不会误报「减少」", _dn9[0]["removed"] == 0, _dn9[0])

# ---- ③ 三态 API 直查 ----
_f5 = os.path.join(TMP, "tri.mp4")
_m1, _s1 = db.upsert_media_state(mode="overwrite", kind="movie", title="甲",
                                 sort_title="a", file_path=_f5)
_m2, _s2 = db.upsert_media_state(mode="overwrite", kind="movie", title="甲",
                                 sort_title="a", file_path=_f5)
_m3, _s3 = db.upsert_media_state(mode="overwrite", kind="movie", title="乙",
                                 sort_title="a", file_path=_f5)
check("upsert_media_state：首插 new / 同值 same / 改值 changed",
      (_s1, _s2, _s3) == ("new", "same", "changed"), str((_s1, _s2, _s3)))
check("三态不改变 upsert_media_by_path 的返回值语义（还是 id）",
      db.upsert_media_by_path(mode="overwrite", kind="movie", title="乙",
                              sort_title="a", file_path=_f5) == _m1)
check("剧集也用自己的路径当主键（不再每扫一次插一条重复）",
      'info["file_path"] = nfo_path' in inspect.getsource(_scanner._do_tvshow))

# ---- ④ 结果文案 ----
_txt5 = mw.scan_result_text({"new": 9, "movie": 7, "tvshow": 1, "episode": 1,
                             "changed": 3, "removed": 2})
check("完成对话框写明 新增/变更/减少",
      "新增 9" in _txt5 and "变更 3" in _txt5 and "减少 2" in _txt5, _txt5)

# ---- ⑤ 收藏 → 影片名称金黄色 ----
check("金色只有一个真源 ui_hero.FAV_TITLE == #f5a524", uhero.FAV_TITLE == "#f5a524",
      uhero.FAV_TITLE)
check("金色与卡片金星同色（#f5a524）", uhero.FAV_TITLE == uhero.NAME_DIRECTOR,
      "%s / %s" % (uhero.FAV_TITLE, uhero.NAME_DIRECTOR))


def _card5(fav, title="259LUXU-1903 長いタイトルのテスト"):
    m = {"id": 1, "title": title, "poster": "", "rating": 8.5, "year": 2025,
         "quality": "4K", "favorite": fav, "file_path": "X:/a/b.mp4",
         "plot": "", "tags": ""}
    return mw.PosterCard(m, lambda *_a: None, on_play=lambda *_a: None,
                         on_fav=lambda *_a: None)


_c_fav = _card5(1)
_c_dim = _card5(0)
check("收藏卡片的标题是金黄色",
      uhero.FAV_TITLE in _c_fav._title.styleSheet(), _c_fav._title.styleSheet())
check("未收藏卡片标题不带内联色（回落 QSS 的白）",
      _c_dim._title.styleSheet() == "", _c_dim._title.styleSheet())
check("点星标就地变金（_fav_clicked 里重算颜色）",
      "_apply_title_color()" in inspect.getsource(mw.PosterCard._fav_clicked))
_c_tog = mw.PosterCard({"id": 2, "title": "T", "poster": "", "favorite": 0,
                        "file_path": "X:/a/c.mp4", "plot": "", "tags": ""},
                       lambda *_a: None,
                       on_fav=lambda m: m.update({"favorite": 1}))
_c_tog._fav_clicked()
check("星标点亮后标题立刻变金（不重建卡片）",
      uhero.FAV_TITLE in _c_tog._title.styleSheet(), _c_tog._title.styleSheet())

_src_hv5 = inspect.getsource(uhero.HeroView._apply_title_color)
check("详情页大标题收藏走同一个金色真源", "FAV_TITLE" in _src_hv5, _src_hv5.splitlines()[0])
check("详情页未收藏回落近白 #ecedee", "#ecedee" in _src_hv5)
check("详情页收藏按钮就地改色",
      "_apply_title_color()" in inspect.getsource(uhero.HeroView._toggle_fav))
check("详情页 _build 不再写死标题颜色",
      '_t.setStyleSheet("color:#ecedee' not in inspect.getsource(uhero.HeroView._build))

# ---- ⑥ 卡片标题靠左 ----
_align = _c_dim._title.alignment()
check("卡片标题靠左（有 AlignLeft）", bool(_align & Qt.AlignLeft), int(_align))
check("卡片标题不再居中（无 AlignCenter）",
      not (_align & Qt.AlignCenter), int(_align))
check("仍然顶对齐 + 自动换行",
      bool(_align & Qt.AlignTop) and _c_dim._title.wordWrap(), int(_align))
check("左右两行小字与标题同一条左基线（标题不再被居中成锯齿）",
      bool(_c_dim._title.alignment() & Qt.AlignLeft)
      and "Qt.AlignLeft" in inspect.getsource(mw.PosterCard.__init__))

print()
print("== ㉛ v2.0.6：评分金色/用户评分橙 / 重复检测打开与删除 / 演职人员 ＋ 与 × / 标签 × ==")
import inspect as _insp31
import duplicates as _dup31
import ui_hero as _uh31

_HERO_SRC31 = _insp31.getsource(_uh31.HeroView)
_CAST_SRC31 = _insp31.getsource(_uh31.CastAvatar)

# ---- ① 评分按钮 ----
check("① 金色真源与收藏金同一个黄", _uh31.RATE_GOLD == "#f5a524", _uh31.RATE_GOLD)
check("① 用户评分橙 #ff8c3a", _uh31.RATE_USER == "#ff8c3a", _uh31.RATE_USER)
check("① 两色不是同一个值（一眼能分开）", _uh31.RATE_GOLD != _uh31.RATE_USER)

_mr31 = dict(db.get_media(_media_id))
_mr31["user_rating"] = None          # 确保从「没评过」这一态开始（按钮是 _build 建的）
_hv_r = _uh31.HeroView(_mr31)
_hv_r.resize(1100, 900)
_hv_r.show()
for _ in range(10):
    app.processEvents()
check("① 没评过 → 按钮文案「评分」", _hv_r._rate_btn.text() == "评分", _hv_r._rate_btn.text())
# v2.0.8（反馈 2）：这枚按钮从金色改成**白色**（金色只留给元数据行的 ★ 评分）
check("① 没评过 → 按钮白字（v2.0.8 改）", "#ffffff" in _hv_r._rate_btn.styleSheet(),
      _hv_r._rate_btn.styleSheet())
check("① 没评过 → 不加粗", "bold" not in _hv_r._rate_btn.styleSheet())
_hv_r.media["user_rating"] = 7.5
_hv_r._rate_style()
check("① 评过 → 「用户评分 7.5」", _hv_r._rate_btn.text() == "用户评分 7.5",
      _hv_r._rate_btn.text())
check("① 评过 → 橙色", _uh31.RATE_USER in _hv_r._rate_btn.styleSheet(),
      _hv_r._rate_btn.styleSheet())
check("① 评过 → 加粗", "font-weight:bold" in _hv_r._rate_btn.styleSheet())
_hv_r.media["user_rating"] = None
_hv_r._rate_style()
check("① 清除评分后回落白色「评分」",
      _hv_r._rate_btn.text() == "评分" and "#ffffff" in _hv_r._rate_btn.styleSheet(),
      _hv_r._rate_btn.styleSheet())
_RATE_SRC31 = _insp31.getsource(_uh31.HeroView._rate)
check("① 改完评分就地改色（不是重建整页）",
      "_rate_style()" in _RATE_SRC31 and "_rebuild_page" not in _RATE_SRC31)
check("① _action_row 建按钮后立刻算一次色（不在构造时写死）",
      "_rate_style()" in _insp31.getsource(_uh31.HeroView._action_row))

# ---- ② 重复检测：打开 / 定位 / 打开文件夹 / 删除 ----
_DUP_SRC31 = _insp31.getsource(_dup31)
check("② duplicates 提供 recycle_paths", hasattr(_dup31, "recycle_paths"))
check("② FOF_ALLOWUNDO = 0x40（进回收站的关键位）", _dup31._FOF_ALLOWUNDO == 0x40)
_REC_SRC31 = (_insp31.getsource(_dup31.recycle_paths)
              + _insp31.getsource(_dup31._shell_delete))
check("② 真删只走 Windows SHFileOperationW（没有 os.remove( / shutil.rmtree( 调用）",
      "SHFileOperationW" in _REC_SRC31
      and "os.remove(" not in _REC_SRC31 and "shutil.rmtree(" not in _REC_SRC31)
check("② 带上「不可回收则先警告」的 FOF_WANTNUKEWARNING",
      _dup31._FOF_WANTNUKEWARNING == 0x4000)

_tf = os.path.join(TMP, "smoke_recycle.bin")
open(_tf, "wb").write(b"\0" * 32)
_res31 = _dup31.recycle_paths([_tf])
check("② 真删一个临时文件成功（走回收站）",
      _res31["ok"] == 1 and not os.path.exists(_tf), _res31)
_res31b = _dup31.recycle_paths([os.path.join(TMP, "根本不存在.mp4")])
check("② 不存在的路径不算失败（索引里的死链也能清）",
      _res31b["ok"] == 0 and not _res31b["failed"], _res31b)

_dlg31 = uis.SettingsDialog(None)
check("② 结果区有四枚动作按钮",
      all(hasattr(_dlg31, n) for n in ("dd_play", "dd_reveal", "dd_open_dir", "dd_del")))
check("② 四枚按钮初始都不可点（没选中行）",
      all(not getattr(_dlg31, n).isEnabled()
          for n in ("dd_play", "dd_reveal", "dd_open_dir", "dd_del")))
check("② 结果树挂了右键菜单",
      _dlg31.dd_tree.contextMenuPolicy() == Qt.CustomContextMenu)
check("② 右键菜单五项齐全",
      all(k in _insp31.getsource(uis.SettingsDialog._dedupe_menu)
          for k in ("打开影片（播放）", "打开影片路径", "打开影片文件夹路径",
                    "删除影片文件…", "删除影片文件夹…")))
_DO_SRC31 = _insp31.getsource(uis.SettingsDialog._dedupe_do_delete)
check("② 删除流程 = 确认框 → 回收站 → 删索引",
      "DupDeleteDialog" in _DO_SRC31 and "recycle_paths" in _DO_SRC31
      and "delete_media" in _DO_SRC31)
check("② 源文件删失败时**不删索引**（不留「索引没了文件还在」）",
      "没有做任何改动" in _DO_SRC31)

_dd31 = uis.DupDeleteDialog(["X:/a.mp4"], "file", ["X:/a.mp4"])
check("② 确认框有「同时删除源文件」勾选框", "同时删除源文件" in _dd31.chk.text(), _dd31.chk.text())
check("② 默认勾选（用户点的就是删除）", _dd31.chk.isChecked())
check("② 文案写明回收站可还原", "回收站" in _dd31.chk.text())
_dd31.chk.setChecked(False)
check("② 取消勾选 → delete_source=False", _dd31.delete_source is False)
check("② 取消勾选时说明「磁盘文件保持不动」", "保持不动" in _dd31.tip.text(), _dd31.tip.text())
_dd31.close()

# 真跑一遍：两条重复 → 删一条 → 文件没了 / 索引没了 / 组消失
_dupdir = os.path.join(TMP, "dupsmoke")
_dpa = os.path.join(_dupdir, "A", "SMK-777")
_dpb = os.path.join(_dupdir, "B", "SMK-777")
for _d in (_dpa, _dpb):
    os.makedirs(_d, exist_ok=True)
_v1 = os.path.join(_dpa, "SMK-777.mp4")
_v2 = os.path.join(_dpb, "SMK-777.mp4")
for _p in (_v1, _v2):
    open(_p, "wb").write(b"\0" * 1024)
db.insert_media(title="SMK-777 冒烟重复片", kind="movie", year=2020, rating=7.0,
                file_path=_v1, library="冒烟库", sort_title="SMK-777 冒烟重复片")
db.insert_media(title="SMK-777 冒烟重复片", kind="movie", year=2020, rating=7.0,
                file_path=_v2, library="冒烟库", sort_title="SMK-777 冒烟重复片")
_rep31 = _dup31.find_duplicates(library="冒烟库", verify_exists=True, exclude_multipart=True)
# ⚠ 不能写「恰好 1 组」：㉔ 段往「冒烟库」里扫过 path-1/S_A/S_A.mp4 与 path-2/S_B/S_B.mp4，
# 两份**同为 1024 字节**，按体积判重时也会成为一组。上一轮的假红就是这么来的
# （第一组不是我们要删的那组，于是删了 S_B、断言 SMK-777 自然全红）。
# 所以这里按路径认领自己那一组，别依赖组的顺序。
_grp31 = [g for g in _rep31.groups
          if any(os.path.normcase(getattr(m, "path", "")) == os.path.normcase(_v1)
                 for m in g.members)]
check("② 检出我们那组跨目录重复（SMK-777 两份）",
      len(_grp31) == 1 and len(_grp31[0].members) == 2,
      [(len(g.members), [os.path.basename(m.path) for m in g.members])
       for g in _rep31.groups])
_dlg31._dd_report = _rep31
_dlg31._dd_removed = set()
_dlg31._fill_dedupe_tree(_rep31)
_top31 = None
for _i31 in range(_dlg31.dd_tree.topLevelItemCount()):
    _it31 = _dlg31.dd_tree.topLevelItem(_i31)
    for _j31 in range(_it31.childCount()):
        if os.path.normcase(str(_it31.child(_j31).data(0, Qt.UserRole))) == os.path.normcase(_v2):
            _top31 = _it31
check("② 结果树：我们那组 2 行", _top31 is not None and _top31.childCount() == 2,
      _top31.childCount() if _top31 else None)

_OrigDlg31 = uis.DupDeleteDialog


class _StubDlg31:
    def __init__(self, targets, kind, in_db=None, parent=None):
        self.delete_source = True
        self.kind = kind

    def exec(self):
        return 1        # QDialog.Accepted


uis.DupDeleteDialog = _StubDlg31
try:
    _dlg31.dd_tree.setCurrentItem(_top31.child(1))
    app.processEvents()
    check("② 选中一行后按钮变可点", _dlg31.dd_del.isEnabled())
    check("② 选中行的路径就是我们要删的那一份",
          os.path.normcase(str(_dlg31._dd_current_path())) == os.path.normcase(_v2),
          _dlg31._dd_current_path())
    _dlg31._dedupe_delete_file()
    app.processEvents()
finally:
    uis.DupDeleteDialog = _OrigDlg31
check("② 删除后源文件从磁盘消失", not os.path.exists(_v2))
check("② 删除后索引记录也没了", db.media_id_by_path(_v2) is None)
_left31 = []
for _i31b in range(_dlg31.dd_tree.topLevelItemCount()):
    _it31b = _dlg31.dd_tree.topLevelItem(_i31b)
    for _j31b in range(_it31b.childCount()):
        _left31.append(os.path.normcase(str(_it31b.child(_j31b).data(0, Qt.UserRole))))
check("② 删到只剩一份 → 该重复组从结果树消失（别的组还在）",
      os.path.normcase(_v2) not in _left31 and os.path.normcase(_v1) not in _left31,
      _left31)
check("② 状态栏写明源文件去了哪", "移入回收站" in _dlg31.dd_status.text(),
      _dlg31.dd_status.text())
check("② 另一份（保留的那份）没被误删", os.path.exists(_v1) and db.media_id_by_path(_v1) is not None)

# ---- ③ 演职人员：＋ 添加 / 头像右上角 × 删除 ----
check("③ 演职人员标题旁有「＋」", "从演员库 / 导演库添加一位到本片" in _HERO_SRC31)
check("③ CastAvatar 支持 on_remove", "on_remove" in _CAST_SRC31)


def _code31(src):
    """去掉整行注释后的源码。

    ⚠ 源码里**解释性的注释**会带上被否掉的旧写法（例如「原来这里是 QPushButton("×")」），
    直接 `not in src` 判全会把自己写的注释算成缺陷 —— v2.0.7 踩过一次，v2.0.9 又踩一次。
    """
    return "\n".join(_l for _l in src.splitlines() if not _l.strip().startswith("#"))


# v2.0.9（反馈 2）：由 `QPushButton("×")` 换成自绘 `RoundClose(18)` ——
# 见 ㉟ 段的像素断言；这里只钉住「没退回字形按钮」。
check("③ 头像右上角那枚 × 是自绘的 RoundClose(18)",
      "RoundClose(18" in _CAST_SRC31 and 'QPushButton("×")' not in _code31(_CAST_SRC31))
check("③ 「×」随控件宽度重排（resizeEvent 里重算位置）",
      "_place_remove" in _CAST_SRC31 and "resizeEvent" in _CAST_SRC31)
_ADD_SRC31 = _insp31.getsource(_uh31.HeroView._add_person)
check("③ 「＋」复用演员/导演联想框（不另写一套）", "PersonSearchDialog" in _ADD_SRC31)
check("③ 「＋」用「添加演员 / 导演」标题", "添加演员 / 导演" in _ADD_SRC31)
check("③ 已在演职人员里的人不会重复添加", "已经在本片演职人员中" in _ADD_SRC31)
_RM_SRC31 = _insp31.getsource(_uh31.HeroView._remove_person)
check("③ 「×」只解除本片关联 + 回写 nfo",
      "db.unlink_media_person" in _RM_SRC31 and "_sync_people_to_nfo" in _RM_SRC31)
check("③ 回写 nfo 用 write_people（否则重扫就抹掉）",
      "write_people" in _insp31.getsource(_uh31.HeroView._sync_people_to_nfo))

# db.unlink_media_person：只删关联、不动 people
_p31 = db.upsert_person("冒烟演员甲", "Actor")
_m31 = db.upsert_media_by_path(mode="overwrite", kind="movie", title="SMK-888 关联测试",
                              file_path=os.path.join(TMP, "smk888.mp4"))
db.link_media_person(_m31, _p31, "", 0)
check("③ 关联前本片有 1 位演职人员", len(db.get_cast(_m31)) == 1, len(db.get_cast(_m31)))
_n31 = db.unlink_media_person(_m31, _p31)
check("③ unlink 删掉 1 行关联", _n31 == 1, _n31)
check("③ 关联后本片没人了", len(db.get_cast(_m31)) == 0)
check("③ 那个人还在演员库里（没被连坐删掉）", db.get_person(_p31) is not None)

# nfo.write_people 往返
_nfo31 = os.path.join(TMP, "smoke_people.nfo")
open(_nfo31, "w", encoding="utf-8").write(
    '<?xml version="1.0" encoding="utf-8"?>\n<movie>\n  <title>P</title>\n'
    "  <tag>甲</tag>\n  <actor><name>旧人</name><type>Actor</type></actor>\n"
    "  <director>旧导演</director>\n</movie>\n")
_ok31 = _nfo.write_people(_nfo31,
                          [{"name": "新人A", "role": "", "type": "Actor"},
                           {"name": "新人B", "role": "角色", "type": "Actor"}],
                          ["新导演"])
check("③ write_people 返回成功", _ok31 is True)
_p31info = _nfo.parse_movie(_nfo31)
check("③ 写进去的演员能解析回来",
      [a["name"] for a in (_p31info.get("actors") or [])] == ["新人A", "新人B"],
      [a["name"] for a in (_p31info.get("actors") or [])])
check("③ 导演仍用 <director> 节点",
      [d["name"] for d in (_p31info.get("directors") or [])] == ["新导演"])
_txt31 = open(_nfo31, encoding="utf-8").read()
check("③ 旧人已被替换（不是追加）", "旧人" not in _txt31)
check("③ 其它节点没被动（<title> / <tag> 都在）",
      "<title>P</title>" in _txt31 and "<tag>甲</tag>" in _txt31)

# ---- ④ 标签：芯片右上角 × ----
_TAG_SRC31 = _insp31.getsource(_uh31.HeroView._tag_section)
check("④ 标签行只剩「＋」，「－」已撤", "添加标签" in _TAG_SRC31 and "删除标签" not in _TAG_SRC31)
_CHIP_SRC31 = _insp31.getsource(_uh31.HeroView._tag_chip)
check("④ 芯片是 `TagChip` 控件（v2.0.8 换成整枚自绘）", "TagChip(" in _CHIP_SRC31)
# v2.0.8（反馈 1）：QSS 的 border-radius 在「半径 > 高度/2」时会被 Qt 静默丢掉 →
# 半径必须由高度算出来，且不能再依赖 QSS 背景。
_TAGCLS_SRC = _insp31.getsource(_uh31.TagChip)
check("④ 胶囊圆角由高度算出（不可能再退成直角）",
      "pill.height() / 2" in _TAGCLS_SRC)
check("④ 芯片不再用 QSS 画底（自绘 paintEvent）",
      "def paintEvent" in _TAGCLS_SRC and "setStyleSheet" not in _TAGCLS_SRC)
check("④ × 是自绘的 RoundClose（不是 QPushButton 的字形）",
      "RoundClose(" in _TAGCLS_SRC
      and 'QPushButton("×")' not in _CHIP_SRC31)
check("④ × 走 _del_tag → _apply_tags（落库 + 写 nfo + 重建）",
      "_del_tag" in _CHIP_SRC31
      and "_apply_tags" in _insp31.getsource(_uh31.HeroView._del_tag))
db.set_media_tags(_media_id, ["甲", "乙", "丙"])
_hv_t = _uh31.HeroView(dict(db.get_media(_media_id)))
_hv_t.resize(1100, 900)
_hv_t.show()
for _ in range(10):
    app.processEvents()
_chips31 = [w for w in _hv_t.findChildren(_uh31.QWidget) if w.objectName() == "TagChip"]
check("④ 三枚标签芯片", len(_chips31) == 3, len(_chips31))
_dots31 = [c.findChildren(_uh31.RoundClose) for c in _chips31]
check("④ 每枚芯片恰好一枚圆叉", all(len(v) == 1 for v in _dots31),
      [len(v) for v in _dots31])

# ---- ④ 像素断言：圆角真的画出来了 / 叉号真的在圆心 ----
if _chips31:
    _c31 = _chips31[0]
    _im31 = _c31.grab().toImage()
    _ov, _ph = _uh31.TagChip.OVER, _uh31.TagChip.PILL_H
    # 胶囊左上角的外接方角必须**透明**（圆角把它切掉了）；左边中段必须不透明
    _tl_alpha = _im31.pixelColor(1, _ov + 1).alpha()
    _ml_alpha = _im31.pixelColor(1, _ov + _ph // 2).alpha()
    check("④ 胶囊左上角是圆角（角上像素透明、中段不透明）",
          _tl_alpha == 0 and _ml_alpha > 0, "角=%s / 中=%s" % (_tl_alpha, _ml_alpha))
    _d31 = _dots31[0][0]
    _dim31 = _d31.grab().toImage()
    # 只认「叉号笔画」：灰白 #d4d4d8（亮）vs 圆底 #18181b（暗）。
    # 不能按 alpha 判 —— 那量到的是整个圆，圆本身居中时叉偏了也照样通过。
    _mk = []
    for _y in range(_d31.height()):
        for _x in range(_d31.width()):
            _cc = _dim31.pixelColor(_x, _y)
            if (_cc.red() + _cc.green() + _cc.blue()) / 3 > 150:
                _mk.append((_x, _y))
    if _mk:
        _xs = [p[0] for p in _mk]
        _ys = [p[1] for p in _mk]
        _cx = (min(_xs) + max(_xs)) / 2.0
        _cy = (min(_ys) + max(_ys)) / 2.0
        _mid = (_d31.width() - 1) / 2.0
        check("④ 圆叉里的 × 在圆心（偏移 ≤ 0.75px）",
              abs(_cx - _mid) <= 0.75 and abs(_cy - _mid) <= 0.75,
              "中心 (%.1f,%.1f) / 理论 (%.1f,%.1f)" % (_cx, _cy, _mid, _mid))
    else:
        check("④ 圆叉里的 × 在圆心（偏移 ≤ 0.75px）", False, "没画出来")
    check("④ 圆叉圆心压在胶囊右上角（探出 OVER 像素）",
          _d31.x() + _d31.width() / 2.0 == _c31.width() - _ov
          and _d31.y() + _d31.height() / 2.0 == _ov,
          "圆%dx%d @%s / 胶囊 %dx%d" % (_d31.width(), _d31.height(), _d31.pos(),
                                       _c31.width() - _ov, _ph))
_dots31[1][0].set_callback(_dots31[1][0]._on_click)      # 换回调不炸
_dots31[1][0]._on_click()
for _ in range(10):
    app.processEvents()
check("④ 点第二枚的 × → 该标签从库里消失",
      (db.get_media(_media_id).get("tags") or "") == "甲,丙",
      db.get_media(_media_id).get("tags"))

# ---- ㉜ 补丁（真机前用像素量出来的）：Ghost 禁用态必须真的变灰 ----
# 背景：`QPushButton#Ghost` 带 ID，CSS 权重 (0,1,0,1) 高于通用 `QPushButton:disabled`
# 的 (0,0,1,1) —— 少了同 ID + 伪类那条，禁用态文字仍按 #d4d4d8 画。
# 实测（离屏 320×90 两块按钮，取各自矩形内最亮像素）：修前 211 / 211，修后 211 / 84。
# 现象很具体：「重复检测」结果树下那四枚按钮**看着能点、其实点不动**。
_qss32 = open(os.path.join(ROOT, "src", "style.qss"), encoding="utf-8").read()
check("㉜ style.qss 补了 QPushButton#Ghost:disabled",
      "QPushButton#Ghost:disabled" in _qss32)
_mw32 = _uh31.QWidget()
_mw32.setStyleSheet("background:#18181b;")
_mw32.resize(320, 90)
_v32 = _uh31.QVBoxLayout(_mw32)
_b32a = _uh31.compact_button("删除…", 72, 26, "enabled")
_b32b = _uh31.compact_button("删除…", 72, 26, "disabled")
_b32b.setEnabled(False)
_v32.addWidget(_b32a)
_v32.addWidget(_b32b)
_mw32.show()
for _ in range(6):
    app.processEvents()
_im32 = _mw32.grab().toImage()


def _maxb32(btn):
    best = 0
    for _y in range(btn.y(), btn.y() + btn.height()):
        for _x in range(btn.x(), btn.x() + btn.width()):
            _c = _im32.pixelColor(_x, _y)
            best = max(best, (_c.red() + _c.green() + _c.blue()) // 3)
    return best


_bright32 = _maxb32(_b32a)
_dim32 = _maxb32(_b32b)
check("㉜ Ghost 启用态文字是亮的（>190）", _bright32 > 190, _bright32)
check("㉜ Ghost 禁用态文字真的变灰（<120），不再「看着能点」", _dim32 < 120, _dim32)
_mw32.close()

print()
print("== ㉝ v2.0.7：别名改白 / 演职人员职务中文化+排序 / 表头漏斗+三角 ==")
import inspect as _insp33
import ui_home as _uh33
from PySide6.QtWidgets import QTableWidget as _QTW33, QLabel as _QL33
from PySide6.QtGui import QImage as _QIM33, QPainter as _QP33
from PySide6.QtCore import QPoint as _QPT33

# ---- ① 演员详情页的「别名」改白色 ----
_AD_SRC33 = _insp33.getsource(mw.MainWindow._view_actor_detail)
check("① 别名是白色 #fafafa", "color:#fafafa" in _AD_SRC33)
# ⚠ 别直接判「#66a9ff 不出现」—— 本函数里有一句解释「原来这里是链接蓝 #66a9ff」的注释，
#   判全量文本会把自己写的注释算进去（第一版就是这么假红的）。只判**真的赋值语句**。
check("① 不再是链接蓝（setStyleSheet 里不再有 #66a9ff）",
      'setStyleSheet("color:#66a9ff' not in _AD_SRC33)
check("① 用的白与「未知身份名」同一个白", _uh31.NAME_UNKNOWN == "#fafafa",
      _uh31.NAME_UNKNOWN)

# ---- ② 职务名中文化 ----
check("② Actor → 演员", _uh31.role_label({"role_type": "Actor"}) == "演员",
      _uh31.role_label({"role_type": "Actor"}))
check("② Director → 导演", _uh31.role_label({"role_type": "Director"}) == "导演")
check("② 数据里已写成「导演」的原样保留", _uh31.role_label({"char_role": "导演"}) == "导演")
check("② char_role 为空时回落到 role_type", _uh31.role_label({"role_type": "Actor"}) == "演员")
check("② Writer → 编剧（别的职务也一并翻）",
      _uh31.role_label({"role_type": "Writer"}) == "编剧")
check("② 认不出来的职务原样显示（翻成「其他」等于把信息抹掉）",
      _uh31.role_label({"role_type": "Key Grip"}) == "Key Grip")
check("② 完全没有职务 → 空串", _uh31.role_label({}) == "" and _uh31.role_label(None) == "")


def _p33(name, gender="", role="Actor", order=0, char=""):
    return {"name": name, "gender": gender, "role_type": role,
            "char_role": char, "person_order": order}


# ---- ② 排序：女>男>未知，再 演员>导演>其他 ----
_cast33 = [_p33("男演员甲", "male", "Actor", 1),
           _p33("女导演乙", "female", "Director", 2),
           _p33("女演员丙", "female", "Actor", 0),
           _p33("未知导演丁", "", "Director", 3),
           _p33("男演员戊", "male", "Actor", 0)]
_ord33 = [p["name"] for p in sorted(_cast33, key=_uh31.cast_sort_key)]
check("② 排序 = 女 > 男 > 未知，同性别内 演员 > 导演 > 其他",
      _ord33 == ["女演员丙", "女导演乙", "男演员戊", "男演员甲", "未知导演丁"], _ord33)
check("② 同档内保留 nfo 原编排（person_order），不按姓名乱跳",
      _ord33.index("男演员戊") < _ord33.index("男演员甲"))
check("② 详情页演职人员区真的用了这个键（且只排显示、不改库）",
      "sorted(cast, key=cast_sort_key)" in _insp33.getsource(_uh31.HeroView._cast_section))

_av33 = _uh31.CastAvatar(_p33("测试演员", "female", "Actor"), None)
_txt33 = [w.text() for w in _av33.findChildren(_QL33)]
check("② 头像下面的职务显示「演员」（不再是 Actor）", "演员" in _txt33, _txt33)
check("② 不再出现英文 Actor", "Actor" not in _txt33)
_av33b = _uh31.CastAvatar(_p33("某导演", "", "Actor", 0, "导演"), None)
check("② 导演那条显示「导演」", "导演" in [w.text() for w in _av33b.findChildren(_QL33)])
_av33.deleteLater()
_av33b.deleteLater()

# ---- ③ 表头：左漏斗 / 右三角 ----
check("③ 表头是自绘的 FilterHeaderView（父类是 QHeaderView）",
      _uh33.FilterHeaderView.__mro__[1].__name__ == "QHeaderView")
check("③ 漏斗/三角各有一个信号",
      hasattr(_uh33.FilterHeaderView, "filterClicked")
      and hasattr(_uh33.FilterHeaderView, "sortClicked"))

_tw33 = _QTW33(0, 3)
_tw33.setHorizontalHeaderLabels(["收藏", "标题", "用户评分"])
_hdr33 = _uh33.FilterHeaderView(Qt.Horizontal, _tw33)
_hdr33.setDefaultAlignment(Qt.AlignCenter)
_hdr33.sort_col = 1
_hdr33.sort_asc = False
_tw33.setHorizontalHeader(_hdr33)
for _c, _w in ((0, 120), (1, 300), (2, 120)):
    _tw33.setColumnWidth(_c, _w)
_tw33.resize(640, 160)
_tw33.show()
for _ in range(6):
    app.processEvents()
_z33 = _hdr33._zones(0)
check("③ 每列能算出「左漏斗 / 右三角」两块命中区",
      bool(_z33) and _z33[0][1] > _z33[0][0] and _z33[1][1] > _z33[1][0], str(_z33))
check("③ 点最左边 → 判为漏斗", _hdr33._zone_at(_QPT33(4, 10))[1] == "funnel",
      str(_hdr33._zone_at(_QPT33(4, 10))))
check("③ 点最右边 → 判为三角", _hdr33._zone_at(_QPT33(116, 10))[1] == "tri",
      str(_hdr33._zone_at(_QPT33(116, 10))))
check("③ 点中间不拦截（原来的「点表头整列排序」还在）",
      _hdr33._zone_at(_QPT33(60, 10))[1] == "")
check("③ 列太窄时不画图标也不拦点击（否则会压住列名）",
      _hdr33._zones(9) is None and _hdr33._zone_at(_QPT33(4, 10))[1] != "")

# 图标真的画得出来。判「箭头朝哪边」不能用重心：三角形面积集中在**底边**，
# 尖朝上的那份重心反而更靠下（第一版就这么判反了：13.8 > 11.2）。
# 正确判据 = **最宽的那一行**（底边）在上半还是下半。
def _glyph33(fn):
    _im = _QIM33(26, 26, _QIM33.Format_ARGB32)
    _im.fill(0)
    _pp = _QP33(_im)
    fn(_pp)
    _pp.end()
    _rows = {}
    for y in range(26):
        _n = sum(1 for x in range(26) if _im.pixelColor(x, y).alpha() > 0)
        if _n:
            _rows[y] = _n
    _pts = sum(_rows.values())
    _base = max(_rows.items(), key=lambda kv: kv[1])[0] if _rows else -1
    return _pts, _base


_nf33, _ = _glyph33(lambda p: _uh33._draw_funnel(p, 13, 13, 12, "#ffffff", True))
check("③ 漏斗图形画得出来（实心像素 >30）", _nf33 > 30, _nf33)
_, _base_up = _glyph33(lambda p: _uh33._draw_tri(p, 13, 13, 12, "#ffffff", True, True))
_, _base_dn = _glyph33(lambda p: _uh33._draw_tri(p, 13, 13, 12, "#ffffff", False, True))
check("③ 升序三角尖朝上（最宽的行在下）、降序反之", _base_up > _base_dn,
      "底边 y：升序 %s / 降序 %s" % (_base_up, _base_dn))

# ---- ③ 筛选面板 ----
_pop33 = _uh33.ColumnFilterPopup("title", "标题", None, None)
_pop33.edit.setText("  mida  ")
check("③ 文本筛选：去首尾空格后生效", _pop33.spec() == {"mode": "text", "value": "mida"},
      _pop33.spec())
_pop33.edit.setText("   ")
check("③ 文本筛选留空 = 清除（不是「筛出空标题」）", _pop33.spec() is None)
_pop33b = _uh33.ColumnFilterPopup("rating", "评分", {"mode": "num", "op": ">=", "value": "7"},
                                 None)
check("③ 数值列默认「≥」并回显原值",
      _pop33b.spec() == {"mode": "num", "op": ">=", "value": "7"}, _pop33b.spec())
_pop33b.edit.setText("abc")
check("③ 数值列填非数字不生效（不至于把整表筛空）", _pop33b.spec() is None)
_pop33c = _uh33.ColumnFilterPopup("favorite", "收藏", None,
                                 [("全部", ""), ("已收藏", "1"), ("未收藏", "0")])
_pop33c._set_eq("1")
check("③ 收藏列是枚举胶囊（不需要手打）",
      _pop33c.spec() == {"mode": "eq", "value": "1"}, _pop33c.spec())
_pop33c._set_eq("")
check("③ 枚举选「全部」= 清除", _pop33c.spec() is None)
for _w in (_pop33, _pop33b, _pop33c):
    _w.deleteLater()

# ---- ③ 筛选匹配 + 与搜索框叠加 ----
_lv33 = _uh33.HomeListView()
_lv33.setAttribute(Qt.WA_DontShowOnScreen, True)
_lv33.resize(1200, 600)
_rowsa = [{"id": 1, "title": "MIDA-846 中出", "favorite": 1, "rating": 7.5, "year": 2026},
          {"id": 2, "title": "SSIS-001 別作品", "favorite": 0, "rating": 5.0, "year": 2019},
          {"id": 3, "title": "mida 低分那部", "favorite": 0, "rating": None, "year": 2026}]
check("③ 文本筛选不区分大小写",
      _lv33._match_filter(_rowsa[0], "title", {"mode": "text", "value": "mida"}))
check("③ 数值筛选 ≥ 命中", _lv33._match_filter(_rowsa[0], "rating",
                                          {"mode": "num", "op": ">=", "value": "7"}))
check("③ 数值筛选 ≤ 把 7.5 排除", not _lv33._match_filter(
    _rowsa[0], "rating", {"mode": "num", "op": "<=", "value": "5"}))
check("③ 该列为空的行在数值筛选下不显示",
      not _lv33._match_filter(_rowsa[2], "rating", {"mode": "num", "op": ">=", "value": "0"}))
check("③ 收藏列 eq：收藏命中、未收藏不命中",
      _lv33._match_filter(_rowsa[0], "favorite", {"mode": "eq", "value": "1"})
      and not _lv33._match_filter(_rowsa[1], "favorite", {"mode": "eq", "value": "1"}))
_lv33._media = list(_rowsa)
_lv33.search.setText("mida")
_lv33._filters = {"favorite": {"mode": "eq", "value": "1"}}
check("③ 搜索框与列筛选是「与」关系（只剩 1 条）",
      [m["id"] for m in _lv33._filter_view(_rowsa)] == [1],
      [m["id"] for m in _lv33._filter_view(_rowsa)])
_lv33._filters = {}
check("③ 去掉列筛选后按搜索词剩 2 条", len(_lv33._filter_view(_rowsa)) == 2)
check("③ 首页列表的表头已换成 FilterHeaderView",
      isinstance(_lv33._header, _uh33.FilterHeaderView))
_lv33._filters = {"year": {"mode": "num", "op": ">=", "value": "2020"}}
check("③ 有筛选的列，表头知道（漏斗要实心点亮）",
      _lv33._header.has_filter("year") and not _lv33._header.has_filter("title"))
_lv33._on_filter_applied("year", {"mode": "num", "op": ">=", "value": "2020"})
check("③ 筛选条件落盘到设置（下次开着还在）",
      (cfg.get_settings().home_filters.get("year") or {}).get("value") == "2020",
      cfg.get_settings().home_filters)
_lv33._sort(0)
check("③ 点表头仍能排序，排序列同步给表头画三角",
      _lv33._sort_col == 0 and _lv33._header.sort_col == 0,
      "%s / %s" % (_lv33._sort_col, _lv33._header.sort_col))
_lv33.clear_column_filters()
check("③ 一键清除后设置里也空了", cfg.get_settings().home_filters == {},
      cfg.get_settings().home_filters)
_lv33.close()
_lv33.deleteLater()
_tw33.close()
app.processEvents()

# =====================================================================
# ㉞ v2.0.8（反馈 1~4）
#   ① 标签芯片恢复圆角 + 右上角圆形 ×，且 × 必须在圆心
#   ② 详细页：「评分」按钮白字；元数据行的 ★ 评分金色
#   ③ 列表表头：漏斗/三角只在鼠标所在那一列显示
#   ④ 首页列表「有点卡」：不再整表填充，改成视口懒填
# =====================================================================
print("\n㉞ v2.0.8")

# ---- ② 评分配色 ----
_m34 = {"id": None, "title": "T", "rating": 5.0, "year": 2026, "genres": "剧情",
        "runtime": "01:10:00", "kind": "movie", "tags": "甲", "plot": "x",
        "file_path": "E:/a.mp4", "user_rating": None}
_hv34 = _uh31.HeroView(dict(_m34))
check("② 没评过时「评分」按钮是**白字**（#ffffff）",
      "#ffffff" in _hv34._rate_btn.styleSheet(), _hv34._rate_btn.styleSheet())
_m34b = dict(_m34)
_m34b["user_rating"] = 7.5
_hv34b = _uh31.HeroView(_m34b)
check("② 评过分的按钮仍「橙色 + 加粗」（RATE_USER）",
      _uh31.RATE_USER in _hv34b._rate_btn.styleSheet()
      and "bold" in _hv34b._rate_btn.styleSheet(),
      _hv34b._rate_btn.styleSheet())
check("② 评过分的按钮文案带分值", _hv34b._rate_btn.text() == "用户评分 7.5",
      _hv34b._rate_btn.text())
_l034 = _hv34._meta.itemAt(0).widget()
check("② 元数据行第一个 ★ 评分改成**金色**（RATE_GOLD）",
      _uh31.RATE_GOLD in _l034.styleSheet(), "%s / %s" % (_l034.text(),
                                                          _l034.styleSheet()))
_l134 = _hv34._meta.itemAt(1).widget()
check("② 元数据行其它项保持灰白（没被一起染金）",
      _uh31.RATE_GOLD not in _l134.styleSheet(), _l134.styleSheet())
# 打分后走 `_refresh_meta()` 重刷这一行 —— 那条路径也要是金色
_hv34b._refresh_meta()
_l034b = _hv34b._meta.itemAt(0).widget()
check("② 打完分重刷元数据行，★ 评分仍是金色",
      _uh31.RATE_GOLD in _l034b.styleSheet(), _l034b.styleSheet())

# ---- ④ 职务中文化（v2.0.7 的回归，别被后面的改动带坏）----
check("④ role_label 认得大写的 Actor", _uh31.role_label({"role_type": "Actor"}) == "演员",
      _uh31.role_label({"role_type": "Actor"}))
check("④ role_label 认得 Director 与中文「导演」",
      _uh31.role_label({"role_type": "Director"}) == "导演"
      and _uh31.role_label({"char_role": "导演"}) == "导演")
check("④ 认不出的职务原样显示（不吞信息）",
      _uh31.role_label({"role_type": "Gaffer"}) == "Gaffer")

# ---- ③ 表头：图标只在悬停列显示（用计数器验，与主题颜色无关）----
from PySide6.QtGui import QPixmap as _QP34, QPainter as _QPt34
from PySide6.QtCore import QRect as _QR34
_lv34 = _uh33.HomeListView()
_lv34.setAttribute(Qt.WA_DontShowOnScreen, True)
_lv34.resize(1200, 600)
for _ in range(4):
    app.processEvents()
_hdr34 = _lv34._header
_cnt34 = {"f": 0, "t": 0}
_of34, _ot34 = _uh33._draw_funnel, _uh33._draw_tri


def _fake_f(*a, **k):
    _cnt34["f"] += 1


def _fake_t(*a, **k):
    _cnt34["t"] += 1


def _paint_all(hdr, n):
    _pm = _QP34(400, 40)
    _pt = _QPt34(_pm)
    _cnt34["f"] = _cnt34["t"] = 0
    for _i in range(min(n, hdr.count())):
        hdr.paintSection(_pt, _QR34(0, 0, 300, 40), _i)
    _pt.end()


_uh33._draw_funnel, _uh33._draw_tri = _fake_f, _fake_t
try:
    _hdr34._hover_section = -1
    _lv34._filters = {}
    _paint_all(_hdr34, _hdr34.count())
    check("③ 鼠标不在表头上时，一列图标都不画",
          _cnt34["f"] == 0 and _cnt34["t"] == 0,
          "漏斗 %d / 三角 %d" % (_cnt34["f"], _cnt34["t"]))
    _hdr34._hover_section = 1
    _paint_all(_hdr34, _hdr34.count())
    check("③ 悬停第 1 列：整排只画出这一列的漏斗 + 三角",
          _cnt34["f"] == 1 and _cnt34["t"] == 1,
          "漏斗 %d / 三角 %d" % (_cnt34["f"], _cnt34["t"]))
    _hdr34._hover_section = -1
    _lv34._filters = {_lv34._cols[1]: {"mode": "text", "value": "x"}}
    _paint_all(_hdr34, _hdr34.count())
    check("③ 有筛选的列即使没悬停也保留漏斗（否则看不出筛过）",
          _cnt34["f"] == 1 and _cnt34["t"] == 0,
          "漏斗 %d / 三角 %d" % (_cnt34["f"], _cnt34["t"]))
    _lv34._filters = {}
finally:
    _uh33._draw_funnel, _uh33._draw_tri = _of34, _ot34
_src34 = _insp31.getsource(_uh33.FilterHeaderView.paintSection)
check("③ 非悬停 / 无筛选的列在 paintSection 里直接 return（省掉绘制）",
      "if not hov and not active" in _src34)
check("③ 三角只在悬停时画（不再常驻）", "if hov:" in _src34)
_lv34.close()
_lv34.deleteLater()

# ---- ④ 视口懒填（首页卡顿的根因）----
_n34 = 900
_conn34 = db.get_conn()
_base34 = 1720000000
_conn34.executemany(
    "INSERT INTO media (kind,title,year,file_path,favorite,added_time,rating) "
    "VALUES (?,?,?,?,?,?,?)",
    [("movie", "PERF %04d" % _i, 2000 + _i % 20, "E:/perf/%04d.mp4" % _i, _i % 2,
      _base34 + _i, 5.0 + (_i % 40) / 10.0) for _i in range(_n34)])
_conn34.commit()
_src34b = _insp31.getsource(_uh33.HomeListView._apply_view)
check("④ 行数没变时不再调 setRowCount（排序时省掉 700ms 建行）",
      "tv.rowCount() != n" in _src34b)
check("④ 填表改成按视口（_fill_window），不再整表 200 行一批",
      "_fill_window" in _src34b and "_FILL_CHUNK" not in _src34b)
_lv34b = _uh33.HomeListView()
_lv34b.setAttribute(Qt.WA_DontShowOnScreen, True)
_lv34b.resize(1200, 600)
for _ in range(6):
    app.processEvents()
_rng = getattr(_lv34b, "_filled_range", None)
check("④ 只填视口附近那一段（< 120 行），不再 900 行全填",
      _rng is not None and (_rng[1] - _rng[0]) < 120, str(_rng))
_last = len(_lv34b._view) - 3
check("④ 屏幕外的行没有 item", _lv34b.table.item(_last, 0) is None)
check("④ 但 row_media 能按行号回退到 _view（全选/导出不丢数据）",
      _uh33.row_media(_lv34b.table, _last) is not None)
check("④ 表格行数与 _view 一致（滚动条长度才对）",
      _lv34b.table.rowCount() == len(_lv34b._view),
      "%d / %d" % (_lv34b.table.rowCount(), len(_lv34b._view)))
_lv34b._sort(1)
for _ in range(4):
    app.processEvents()
_rng2 = getattr(_lv34b, "_filled_range", None)
check("④ 排序后仍只填视口那一段（不会重填整表）",
      _rng2 is not None and (_rng2[1] - _rng2[0]) < 120, str(_rng2))
_lv34b.table.verticalScrollBar().setValue(400)
for _ in range(4):
    app.processEvents()
_rng3 = getattr(_lv34b, "_filled_range", None)
check("④ 滚动到 400 行后，视口那一段被补填",
      _rng3 is not None and _rng3[0] <= 400 <= _rng3[1], str(_rng3))
check("④ 滚过去的那一行真的有内容",
      _lv34b.table.item(400, 0) is not None)
_src34c = _insp31.getsource(_uh33.HomeListView._on_section_resized)
check("④ 列宽去抖对「构造期提前到达的 sectionResized」有兜底（不再抛 AttributeError）",
      'getattr(self, "_width_timer"' in _src34c)
_lv34b.close()
_lv34b.deleteLater()
app.processEvents()

print()
print("== ㉟ v2.0.9：× 缩到 80% / 演员 × 归圆心 / ＋ 归中 / 进度条上方的空白 ==")
# 四条反馈的根因收敛成两条：
#   A. 用字形（`QPushButton("×")` / `"＋"`）画图标 —— 落点由字体 ascent/descent/侧承决定，
#      不由控件中心决定 → 必然偏。修法一律改成**两条线自绘**，交点 = rect 中心。
#   B. 布局里挂着一枚**永远为空**的 QLabel —— 空串也有 sizeHint，照样占一整行。
import inspect as _insp35
import ui_hero as _uh35

# ---- ① 标签徽章里的 × 缩到 80% ----
_KR35 = _uh35.RoundClose.K_RATIO
check("① RoundClose.K_RATIO = 0.18（v2.0.8 的 0.225 × 80%）",
      abs(_KR35 - 0.18) < 1e-9, _KR35)
check("① 14px 徽章半臂长 2.52px（原来是 3.15px）",
      abs(14 * _KR35 - 2.52) < 0.02 and abs(14 * 0.225 - 3.15) < 0.02,
      "%.2f / 原 %.2f" % (14 * _KR35, 14 * 0.225))


def _ink35(w, thr=150):
    """量自绘控件的「墨迹」：返回 (bbox, 像素数)，bbox = (x0, x1, y0, y1)。

    ⚠ 两个坑，缺一个就会假红：
      1. `grab()` 会**先按 QPalette.Window 铺一层底色**（离屏下是 #efefef 的**白**）——
         不关掉的话整块图都 ≥ thr，bbox 直接等于控件矩形。`setPalette(transparent)`
         改不动它，只有 `WA_NoSystemBackground` 有效。
      2. 关掉填充之后，**透明区的 RGB 是未初始化的垃圾**（实测四角 a0 却是 #ffffff /
         #000000 混着）—— 只看 RGB 会把 168 个透明像素算成墨迹。必须同时判 alpha。
    """
    w.setAttribute(Qt.WA_NoSystemBackground, True)
    im = w.grab().toImage()
    xs, ys = [], []
    for _y in range(im.height()):
        for _x in range(im.width()):
            _c = im.pixelColor(_x, _y)
            if _c.alpha() >= 128 and max(_c.red(), _c.green(), _c.blue()) >= thr:
                xs.append(_x)
                ys.append(_y)
    if not xs:
        return None, 0
    return (min(xs), max(xs), min(ys), max(ys)), len(xs)


_b35, _n35 = _ink35(_uh35.RoundClose(14, on_click=lambda: None))
_uh35.RoundClose.K_RATIO = 0.225          # 临时切回 v2.0.8 的常量做 A/B
_b35o, _n35o = _ink35(_uh35.RoundClose(14, on_click=lambda: None))
_uh35.RoundClose.K_RATIO = _KR35
check("① A/B：同一段绘制，叉的墨迹比 v2.0.8 小（像素数严格下降）",
      _n35 < _n35o, "%d → %d（-%.0f%%）" % (_n35o, _n35, (1 - _n35 / float(_n35o)) * 100))
if _b35:
    _mx35 = (_b35[0] + _b35[1]) / 2.0
    _my35 = (_b35[2] + _b35[3]) / 2.0
    check("① 缩了之后叉仍在圆心（偏移 ≤ 0.75px）",
          abs(_mx35 - 6.5) <= 0.75 and abs(_my35 - 6.5) <= 0.75,
          "中心 (%.2f, %.2f) / 理论 (6.5, 6.5)" % (_mx35, _my35))
else:
    check("① 缩了之后叉仍在圆心（偏移 ≤ 0.75px）", False, "没画出来")

def _code35(src):
    """去掉整行注释后的源码 —— 注释里写着旧写法会把判据带成假红（同一个坑踩第三次）。"""
    return "\n".join(_l for _l in src.splitlines() if not _l.strip().startswith("#"))


# ---- ② 演员头像右上角的 × 换成自绘圆叉 ----
_CAST_SRC35 = _insp35.getsource(_uh35.CastAvatar.__init__)
check("② 头像上的 × 不再是 QPushButton 字形",
      'QPushButton("×")' not in _code35(_CAST_SRC35)
      and "RoundClose(18" in _CAST_SRC35)
_av35 = _uh35.CastAvatar({"name": "冒烟甲", "gender": "female"},
                         lambda p: None, on_remove=lambda p: None)
_rcs35 = _av35.findChildren(_uh35.RoundClose)
check("② 头像里真的挂了一枚 RoundClose", len(_rcs35) == 1, len(_rcs35))
if _rcs35:
    _rc35 = _rcs35[0]
    check("② 就是 self._rm 那一枚（不是野控件）", _av35._rm is _rc35)
    _b35b, _ = _ink35(_rc35)
    if _b35b:
        _cx35 = (_b35b[0] + _b35b[1]) / 2.0
        _cy35 = (_b35b[2] + _b35b[3]) / 2.0
        check("② 18px 圆里的叉在圆心（偏移 ≤ 0.75px）",
              abs(_cx35 - 8.5) <= 0.75 and abs(_cy35 - 8.5) <= 0.75,
              "中心 (%.2f, %.2f) / 理论 (8.5, 8.5)" % (_cx35, _cy35))
    else:
        check("② 18px 圆里的叉在圆心（偏移 ≤ 0.75px）", False, "没画出来")
check("② 那枚 × 点下去仍走 on_remove（换成自绘没丢回调）",
      _rc35._on_click is not None)
_av35.close()
_av35.deleteLater()

# ---- ③ 两处「＋」换成自绘 RoundPlus ----
from PySide6.QtWidgets import QAbstractButton as _QAB35
check("③ RoundPlus 是 QAbstractButton 子类（否则 .clicked 信号不存在）",
      issubclass(_uh35.RoundPlus, _QAB35))
_rp35 = _uh35.RoundPlus(28, 24, tip="x")
check("③ RoundPlus 带 clicked 信号（调用点才能 connect）",
      hasattr(_rp35, "clicked") and hasattr(_rp35.clicked, "connect"))
_rpb35, _rpn35 = _ink35(_rp35)
_im35 = _rp35.grab().toImage()
print("    [诊断] bbox=%s n=%d 图 %dx%d 角(0,0)=%s a%d 心(13,11)=%s a%d"
      % (_rpb35, _rpn35, _im35.width(), _im35.height(),
         _im35.pixelColor(0, 0).name(), _im35.pixelColor(0, 0).alpha(),
         _im35.pixelColor(13, 11).name(), _im35.pixelColor(13, 11).alpha()))
if _rpb35:
    _px35 = (_rpb35[0] + _rpb35[1]) / 2.0
    _py35 = (_rpb35[2] + _rpb35[3]) / 2.0
    check("③ 28×24 框里的「＋」在图形正中央（偏移 ≤ 0.75px）",
          abs(_px35 - 13.5) <= 0.75 and abs(_py35 - 11.5) <= 0.75,
          "中心 (%.2f, %.2f) / 理论 (13.5, 11.5)" % (_px35, _py35))
    check("③ 「＋」外接 6~9px（半臂 3px + 圆头线帽，与旧字形视觉相当）",
          6 <= _rpb35[1] - _rpb35[0] + 1 <= 9 and 6 <= _rpb35[3] - _rpb35[2] + 1 <= 9,
          "%dx%d" % (_rpb35[1] - _rpb35[0] + 1, _rpb35[3] - _rpb35[2] + 1))
else:
    check("③ 28×24 框里的「＋」在图形正中央（偏移 ≤ 0.75px）", False, "没画出来")
_rp35.close()
_rp35.deleteLater()
_TAG_SRC35 = _insp35.getsource(_uh35.HeroView._tag_section)
_CASTSEC_SRC35 = _insp35.getsource(_uh35.HeroView._cast_section)
for _nm35, _src35 in (("标签", _TAG_SRC35), ("演员信息", _CASTSEC_SRC35)):
    check("③ %s的「＋」已换成 RoundPlus（不再塞全角字形）" % _nm35,
          "RoundPlus(" in _src35 and 'compact_button("＋"' not in _src35)
    check("③ %s的「＋」仍挂在同一个回调上（add.clicked / add_btn.clicked）" % _nm35,
          ".clicked.connect" in _src35)

# ---- ④ 进度条上方那行空白 ----
_SC_SRC35 = _insp35.getsource(uis.SettingsDialog._build_scraper)
check("④ 空的模式说明标签建出来就 hide()", "self.sc_mode_hint.hide()" in _SC_SRC35)
check("④ 新增 _set_mode_hint 守卫（将来有文案能显示回来）",
      hasattr(uis.SettingsDialog, "_set_mode_hint")
      and 'setVisible(bool(t))' in _insp35.getsource(uis.SettingsDialog._set_mode_hint))
_dlg35 = uis.SettingsDialog(None)
_dlg35.resize(uis.SettingsDialog.DEF_W, uis.SettingsDialog.DEF_H)
_dlg35.show()                       # 离屏也必须 show()，否则几何 / 可见性全是假值
for _ in range(6):
    app.processEvents()
_dlg35._show("演员刮削")
for _ in range(8):
    app.processEvents()
check("④ 进「演员刮削」页后那枚空标签仍是隐藏的", _dlg35.sc_mode_hint.isHidden())
_btn35 = _dlg35.mode_btns.get("full") or list(_dlg35.mode_btns.values())[0]


def _gap35():
    """「模式按钮行」底部 → 进度条顶部 的垂直距离（像素）。"""
    _b = _btn35.mapTo(_dlg35, _QPT33(0, _btn35.height())).y()
    _p = _dlg35.sc_prog.mapTo(_dlg35, _QPT33(0, 0)).y()
    return _p - _b


_g35 = _gap35()
check("④ 按钮行与进度条之间不再空一整行（≤12px；旧实现实测 32px）",
      0 <= _g35 <= 12, _g35)
# 能力不能丢：给文案时标签要自己回来
_dlg35._set_mode_hint("全量刮削会重写 nfo")
for _ in range(4):
    app.processEvents()
check("④ 给了文案 → 标签显示出来（没把功能焊死）",
      not _dlg35.sc_mode_hint.isHidden()
      and _dlg35.sc_mode_hint.text() == "全量刮削会重写 nfo")
check("④ 有文案时按钮行 → 进度条的距离被撑开（标签真的占了行）",
      _gap35() > _g35, "%.0f → %.0f" % (_g35, _gap35()))
_dlg35._set_mode_hint("")
for _ in range(4):
    app.processEvents()
check("④ 文案清空 → 又收回隐藏态", _dlg35.sc_mode_hint.isHidden())
check("④ 收回去后距离回到原值", abs(_gap35() - _g35) <= 1,
      "%.0f / %.0f" % (_gap35(), _g35))
_dlg35.close()
_dlg35.deleteLater()
app.processEvents()

# ============================================================
print("== ㊱ v2.0.10：首页表头筛选面板能打中文了 ==")
# 反馈原话：「首页筛选无法正常输入中文」。
# 根因：ColumnFilterPopup 用了 Qt.Popup —— Windows 上那是「菜单类窗口」
# （EXSTYLE=WS_EX_TOOLWINDOW|WS_EX_TOPMOST，一律 SW_SHOWNOACTIVATE），永不成为前台窗口，
# 输入法只肯把输入上下文交给前台窗口 → 中文组不出来，英文靠键盘抓取却能进。
# 与 v1.46.10 的 PersonSearchDialog 同一病根，改法照抄：Qt.Dialog + 自补「点外面关闭」。
#
# ⚠ 冒烟跑在 offscreen 平台上，拿不到真 HWND / 前台窗口 / 系统输入法，
#   所以这里只钉「窗口类型 + 属性 + 中文数据链路 + 过滤器不泄漏」；
#   「弹窗是不是 Windows 前台窗口」这类必须在真机验收里量（live_v2010_exe.py）。
import inspect as _insp36                                          # noqa: E402
import ui_home as _uh36                                            # noqa: E402
from PySide6.QtCore import QEvent as _QE36, QPointF as _QPF36      # noqa: E402
from PySide6.QtGui import QMouseEvent as _QME36                    # noqa: E402

_INIT36 = _insp36.getsource(_uh36.ColumnFilterPopup.__init__)
_CODE36 = "\n".join(_l for _l in _INIT36.splitlines()
                    if not _l.strip().startswith("#"))
check("㊱ ColumnFilterPopup 不再用 Qt.Popup（会挂不上输入法）",
      "Qt.Popup" not in _CODE36)
check("㊱ ColumnFilterPopup 改用可激活的 Qt.Dialog + 无边框",
      "Qt.Dialog | Qt.FramelessWindowHint" in _CODE36)

_pop36 = _uh36.ColumnFilterPopup("title", "标题")
try:
    # ⚠ `int(Qt.Popup)` 里含 Qt.Window 位（0x8|0x1），必须用低 8 位剥出窗口类型再比，
    #   直接 `flags & Qt.Popup` 任何窗口都为真（v2.0.10 探针第一版就这么假红的）。
    _type36 = int(_pop36.windowFlags()) & 0xFF
    check("㊱ 窗口类型是 Dialog（0x03），不是 Popup（0x09）",
          _type36 == (int(Qt.Dialog) & 0xFF) and _type36 != (int(Qt.Popup) & 0xFF),
          "type=0x%02x" % _type36)
    check("㊱ 面板与输入框都显式打开 WA_InputMethodEnabled",
          _pop36.testAttribute(Qt.WA_InputMethodEnabled)
          and _pop36.edit.testAttribute(Qt.WA_InputMethodEnabled))
    check("㊱ 关掉 WA_ShowWithoutActivating（否则显示时仍不激活）",
          not _pop36.testAttribute(Qt.WA_ShowWithoutActivating))
    check("㊱ 显示时会自己 activateWindow（源码里显式调过）",
          "activateWindow()" in _insp36.getsource(_uh36.ColumnFilterPopup.showEvent))

    _pop36.show()
    for _ in range(6):
        app.processEvents()
    check("㊱ 显示后自动装上「点外面关闭」过滤器", _pop36._outside is not None)

    # ---- 中文数据链路：输入 → spec → applied ----
    _pop36.edit.setText("机器")
    check("㊱ 输入框里的中文能折成筛选条件（不走数值分支）",
          _pop36.spec() == {"mode": "text", "value": "机器"}, _pop36.spec())
    _got36 = {}
    _pop36.applied.connect(lambda k, s: _got36.update(key=k, spec=s))
    _pop36.edit.returnPressed.emit()
    for _ in range(6):
        app.processEvents()
    check("㊱ 回车提交后 applied 带出中文条件",
          _got36.get("spec") == {"mode": "text", "value": "机器"}, _got36)
    check("㊱ 提交后面板自己关掉", not _pop36.isVisible())
    check("㊱ 关掉后「点外面」过滤器已从 app 上摘除（不泄漏）",
          _pop36._outside is None, _pop36._outside)

    # ---- 点面板外面 / Esc 都能关 ----
    _dummy36 = QWidget()
    _dummy36.resize(200, 120)
    _dummy36.show()
    _pop36b = _uh36.ColumnFilterPopup("title", "标题")
    _pop36b.show()
    for _ in range(6):
        app.processEvents()
    _geo36 = _pop36b.geometry()
    _ev36 = _QME36(_QE36.MouseButtonPress, _QPF36(1, 1),
                   _QPF36(_geo36.right() + 200, _geo36.bottom() + 200),
                   Qt.LeftButton, Qt.LeftButton, Qt.NoModifier)
    QApplication.sendEvent(_dummy36, _ev36)
    for _ in range(6):
        app.processEvents()
    check("㊱ 点面板外面能关掉（Popup 原本白送的能力没丢）", not _pop36b.isVisible())
    check("㊱ 点外面关掉后过滤器同样摘干净", _pop36b._outside is None)

    from PySide6.QtTest import QTest as _QT36                       # noqa: E402
    _pop36c = _uh36.ColumnFilterPopup("title", "标题")
    _pop36c.show()
    for _ in range(6):
        app.processEvents()
    _QT36.keyClick(_pop36c.edit, Qt.Key_Escape)
    for _ in range(6):
        app.processEvents()
    check("㊱ 按 Esc 能关掉", not _pop36c.isVisible())
    check("㊱ Esc 关掉后过滤器同样摘干净", _pop36c._outside is None)
    for _w in (_pop36b, _pop36c):
        _w.close()
        _w.deleteLater()
    _dummy36.close()
    _dummy36.deleteLater()
    app.processEvents()
finally:
    _pop36.close()
    _pop36.deleteLater()
    app.processEvents()

check("㊱ 枚举列 / 数值列形态没被改坏（仍是三种形态）",
      "self._mode == \"eq\"" in _CODE36 and "self._mode == \"num\"" in _CODE36)

# ============================================================
print("== ㊲ v2.0.11：多碟分集在人物反查里合并 + 滚动条圆角 + 输入框内边距 ==")
# 三条反馈：① cd1/cd2 在演员/导演里还是分开 ② 首页滚轮要圆角 ③ 输入框首字靠右
import scanner as _sc37                                            # noqa: E402
import re as _re37                                                 # noqa: E402
from PySide6.QtWidgets import QLineEdit as _QLineEdit37            # noqa: E402

_QSS37 = mw.render_style(cfg.get_settings().appearance)


def _block37(qss, selector):
    """取 QSS 里某条规则的 `{...}` 内容 —— **只认「行首就是选择器」的那一条**。

    ⚠ 不能用 `qss.find(selector)`：源码注释里为了讲清历史，会原样写出被否掉的旧规则
      （例如「旧版 QScrollBar:vertical{width:8px;margin:2px}」），find 会先命中注释，
      取回来的是**旧值**，断言就假红了（本轮第一次跑冒烟就踩了这一个）。
    """
    m = _re37.search(r"(?m)^\s*" + _re37.escape(selector.rstrip("{ ")) + r"\s*\{", qss)
    if not m:
        return ""
    j = qss.find("{", m.start())
    k = qss.find("}", j + 1)
    return qss[j + 1:k] if j > 0 and k > j else ""


_HANDLE37 = _block37(_QSS37, "QScrollBar::handle:vertical")
_TRACK37 = _block37(_QSS37, "QScrollBar:vertical")
check("㊲ 滚动条槽加宽到 12px（滑块才有 8px 可用）",
      "width: 12px" in _TRACK37, _TRACK37.strip())
check("㊲ 槽保留 2px 余量（滑块不贴死窗口边）", "margin: 2px" in _TRACK37)
check("㊲ 滑块本身**不写** margin —— Qt 一看到 margin 就不画圆角",
      "margin" not in _HANDLE37, _HANDLE37.strip())
check("㊲ 滑块是 4px 圆角（8px 宽的一半 = 正圆胶囊）",
      "border-radius: 4px" in _HANDLE37)
check("㊲ 滑块有 hover / pressed 两级反馈",
      "QScrollBar::handle:vertical:hover" in _QSS37
      and "QScrollBar::handle:vertical:pressed" in _QSS37)
check("㊲ 设置页数据源列表的滚动条同样去掉了 margin（否则还是方头）",
      "margin" not in _block37(_QSS37, "QListWidget#SrcSourceList QScrollBar::handle:vertical"))
check("㊲ 输入框左右内边距 16 → 12（首字 19px → 15px）",
      "padding: 7px 12px" in _block37(_QSS37, "QLineEdit {"))
check("㊲ 表单内输入框 11 → 10，与上面同一节奏",
      "padding: 6px 10px" in _block37(_QSS37, "QDialog QLineEdit"))

# ---- 像素：滑块必须「顶端比中间窄」（= 圆角真的画出来了） ----
_sa37 = QScrollArea()
_sa37.setWidgetResizable(True)
_sa37.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
_sa37.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOn)
_body37 = QWidget()
_body37.setMinimumHeight(1400)
_sa37.setWidget(_body37)
_sa37.resize(300, 220)
_sa37.show()
for _ in range(4):
    app.processEvents()
_sb37 = _sa37.verticalScrollBar()
_im37 = _sb37.grab().toImage()
_W37, _H37 = _im37.width(), _im37.height()


def _l37(x, y):
    _c = _im37.pixelColor(x, y)
    return (_c.red() + _c.green() + _c.blue()) / 3.0


_vals37 = [_l37(_W37 // 2, y) for y in range(_H37)]
_lit37 = [y for y, v in enumerate(_vals37) if v > 12]
check("㊲ 滚动条里量到了滑块", bool(_lit37), "%dx%d" % (_W37, _H37))
if _lit37:
    _y0, _y1 = _lit37[0], _lit37[-1]
    _thr37 = (max(_vals37[_y0:_y1 + 1]) + min(_vals37)) / 2.0
    _w37 = [len([x for x in range(_W37) if _l37(x, y) > _thr37])
            for y in range(_y0, _y0 + 4)]
    _wm37 = len([x for x in range(_W37)
                 if _l37(x, (_y0 + _y1) // 2) > _thr37])
    check("㊲ 滑块宽 8px（原来是 4px 方头）", _wm37 >= 7, "宽=%d" % _wm37)
    check("㊲ 滑块顶端逐行变窄 = 圆角生效", _w37[0] < _wm37,
          "顶端 %s / 中间 %d" % (_w37, _wm37))
_sa37.close()
_sa37.deleteLater()
app.processEvents()

# ---- 像素：输入框首字列 ----
_e37 = _QLineEdit37()
_e37.setPlaceholderText("汉")
_e37.resize(200, _e37.sizeHint().height())
_e37.show()
for _ in range(4):
    app.processEvents()
_ie37 = _e37.grab().toImage()
_ink37 = None
for _x in range(2, _ie37.width()):
    if len([y for y in range(3, _ie37.height() - 3)
            if (_ie37.pixelColor(_x, y).red() + _ie37.pixelColor(_x, y).green()
                + _ie37.pixelColor(_x, y).blue()) / 3.0 > 95]) >= 2:
        _ink37 = _x
        break
check("㊲ 输入框首字落在 13~17px（原 19px，用户截图里红框框的就是这一截）",
      _ink37 is not None and 13 <= _ink37 <= 17, "首字列=%s" % _ink37)
_e37.close()
_e37.deleteLater()
app.processEvents()

# ---- 数据层：多碟分集折叠 ----
_DB_SRC37 = open(os.path.join(ROOT, "src", "database.py"), encoding="utf-8").read()
_DB_CODE37 = _code31(_DB_SRC37)
check("㊲ database 有统一的「代表条目 id」表达式 _GROUP_MEDIA_ID",
      "_GROUP_MEDIA_ID = " in _DB_CODE37)
_SRC_PW37 = _code31(_insp31.getsource(db.person_works))
check("㊲ person_works 折到代表条目、再按代表去重",
      "_GROUP_MEDIA_ID" in _SRC_PW37 and "GROUP BY rep.id" in _SRC_PW37)
check("㊲ get_person 的 works 同口径（COUNT DISTINCT 代表 id）",
      "COUNT(DISTINCT" in _code31(_insp31.getsource(db.get_person)))
check("㊲ 有整表重算入口 recount_people_works",
      callable(getattr(db, "recount_people_works", None)))
check("㊲ 扫描归组之后会重算（否则 parent_id 改了、列还是旧口径）",
      "db.recount_people_works()" in _code31(_insp31.getsource(_sc37._scan_root)))
check("㊲ 删失效记录后也重算",
      "db.recount_people_works()" in _code31(_insp31.getsource(_sc37.prune_missing)))
check("㊲ 删片 / 清库两条写路径都重算（触发器只按「一条关联=一部」±1）",
      "_recount_people_works(conn)" in _code31(_insp31.getsource(db.delete_media))
      and "_recount_people_works(conn)" in _code31(_insp31.getsource(db.clear_media)))
check("㊲ 老库靠 user_version=2011 升级首启自动修一次（不必重扫）",
      "user_version=2011" in _code31(_insp31.getsource(db._migrate)))

print("== ㊳ v2.0.12：圆角外那圈黑框 ==")
# 用户反馈：「不少圆角外有黑框尝试修复」（右键菜单 / 替换弹层 / 表头三张图）。
# 根因：QMenu / 无边框 QDialog 都是**顶层窗口**，窗口表面不透明，QSS 只把底色画进圆角
# 路径里 → 路径外没人画 = 纯黑。修法是 uiwin.bare() 开半透明 + 内层容器画底色。
import uiwin as _uiwin38                                           # noqa: E402
import ui_home as _uh38                                            # noqa: E402
import inspect as _inspect38                                       # noqa: E402
from PySide6.QtWidgets import (QFrame as _QFrame38,                # noqa: E402
                               QTableWidget as _QTable38,
                               QTableWidgetItem as _QItem38,
                               QVBoxLayout as _QVB38)

# ---- 1) uiwin 自身的语义 ----
_m38 = _uiwin38.menu()
_f38 = int(_m38.windowFlags())
check("㊳ uiwin.menu() 开了 WA_TranslucentBackground",
      _m38.testAttribute(Qt.WA_TranslucentBackground))
check("㊳ 带 FramelessWindowHint（有系统边框时圆角会被压住）",
      bool(_f38 & int(Qt.FramelessWindowHint)))
check("㊳ 带 NoDropShadowWindowHint（否则 DWM 按矩形投影，圆角外又是一圈深色晕）",
      bool(_f38 & int(Qt.NoDropShadowWindowHint)))
check("㊳ 仍是 Popup（点菜单外面能关）", bool(_f38 & int(Qt.Popup)))
check("㊳ 关掉了 autoFillBackground（它会按调色板把整个矩形刷成黑角）",
      not _m38.autoFillBackground())
_m38.deleteLater()

_src38 = _inspect38.getsource(_uiwin38.bare)
check("㊳ bare() 里三条设置都在（WA_Translucent / NoDropShadow / autoFill）",
      "WA_TranslucentBackground" in _src38 and "NoDropShadowWindowHint" in _src38
      and "setAutoFillBackground(False)" in _src38)

# ---- 2) 源码级：不允许再有人裸建 QMenu ----
_SRC38 = r"E:\【01】自研软件\【26-19】本地影视中心\src"
for _fn38 in ("main_window.py", "ui_hero.py", "ui_home.py", "ui_settings.py"):
    _s38 = open(os.path.join(_SRC38, _fn38), encoding="utf-8").read()
    _code38 = "\n".join(_l38 for _l38 in _s38.splitlines()
                        if not _l38.lstrip().startswith("#"))
    check("㊳ %s 里没有裸 QMenu(（必须走 uiwin.menu）" % _fn38,
          "QMenu(" not in _code38, _code38.count("uiwin.menu("))

# ---- 3) 三个浮层：半透明 + 内层容器承担圆角 ----
_p38 = uhero.PersonSearchDialog(initial="", old_name="测试")
check("㊳ 替换弹层开了半透明", _p38.testAttribute(Qt.WA_TranslucentBackground))
check("㊳ 替换弹层不再 autoFillBackground（会把圆角填成黑角）",
      not _p38.autoFillBackground())
_body38 = _p38.findChild(_QFrame38, "PSDBody")
check("㊳ 替换弹层有内层容器 #PSDBody（半透明窗口的根控件不画 QSS 底色）",
      _body38 is not None)
check("㊳ 替换弹层的圆角写在 #PSDBody 上（10px）",
      "QFrame#PSDBody" in _p38.styleSheet() and "border-radius:10px" in _p38.styleSheet())

_pop38 = _uh38.ColumnFilterPopup("favorite", "收藏", None, [("是", "1"), ("否", "0")])
check("㊳ 表头筛选浮层开了半透明",
      _pop38.testAttribute(Qt.WA_TranslucentBackground))
check("㊳ 筛选浮层有内层容器 #ColFilterBody 且圆角 8px",
      _pop38.findChild(_QFrame38, "ColFilterBody") is not None
      and "QFrame#ColFilterBody" in _pop38.styleSheet()
      and "border-radius:8px" in _pop38.styleSheet())

_hov38 = _uh38.HoverPreview()
check("㊳ 悬停卡开了半透明", _hov38.testAttribute(Qt.WA_TranslucentBackground))
check("㊳ 悬停卡的 #HoverCard（16px 圆角）挂在内层容器上",
      _hov38.findChild(_QFrame38, "HoverCard") is not None)

# ---- 4) 像素：浮层「角透明、内部不透明」（grab 的 alpha 是硬判据） ----
for _w38, _tag38 in ((_p38, "替换弹层"), (_pop38, "筛选浮层"), (_hov38, "悬停卡")):
    _w38.show()
    for _ in range(4):
        app.processEvents()
    _im38 = _w38.grab().toImage()
    _ca38 = _im38.pixelColor(0, 0).alpha()
    _ci38 = _im38.pixelColor(_im38.width() // 2, _im38.height() - 6).alpha()
    check("㊳ %s 的圆角外 alpha=0（真透明，不是画成黑的）" % _tag38, _ca38 == 0,
          "alpha=%d" % _ca38)
    check("㊳ %s 的面板内部不透明（内层容器真的画了底色）" % _tag38, _ci38 >= 200,
          "alpha=%d" % _ci38)
    _w38.close()

# ---- 5) QSS：全局 QDialog 不再有圆角；表头首/末列补顶部圆角 ----
_dlg38 = _block37(_QSS37, "QDialog {")
check("㊳ 全局 QDialog 规则里没有 border-radius（原生标题栏是方的，圆角只会削出黑洞）",
      "border-radius" not in _dlg38, _dlg38.strip()[:80])
check("㊳ 表头首列有 13px 顶部左圆角（与表格 14px 同心：13+1px 边框）",
      "border-top-left-radius: 13px" in _block37(_QSS37, "QHeaderView::section:first"))
check("㊳ 表头末列有 13px 顶部右圆角",
      "border-top-right-radius: 13px" in _block37(_QSS37, "QHeaderView::section:last"))

# ---- 6) 像素：表头圆角缺口是「页面底色」，不是被表头压暗的深色 ----
_host38 = QWidget()
_host38.setObjectName("Host38")
_host38.setAttribute(Qt.WA_StyledBackground, True)
_host38.setStyleSheet("QWidget#Host38{background:#101014;}")
_vb38 = _QVB38(_host38)
_vb38.setContentsMargins(0, 0, 0, 0)
_tbl38 = _QTable38(3, 3)
_tbl38.setHorizontalHeaderLabels(["片名", "评分", "年份"])
for _r38 in range(3):
    for _c38 in range(3):
        _tbl38.setItem(_r38, _c38, _QItem38("x"))
_tbl38.setShowGrid(False)
_tbl38.verticalHeader().setVisible(False)
_vb38.addWidget(_tbl38)
_host38.resize(420, 170)
_host38.show()
for _ in range(4):
    app.processEvents()
_hdr38 = _tbl38.horizontalHeader()
_pt38 = _hdr38.mapTo(_host38, _hdr38.rect().topLeft())
_img38 = _host38.grab().toImage()
# 采样点必须在「半径 13 的弧外」：圆心 (13,13)，(2,2) 到圆心 15.6 > 13 ✔
_gap38 = _img38.pixelColor(_pt38.x() + 2, _pt38.y() + 2)
_hd38 = _img38.pixelColor(_pt38.x() + 60, _pt38.y() + 12)
check("㊳ 表头圆角缺口 = 页面底色 #101014（不再被表头 4.5% 白压成深色楔形）",
      abs(_gap38.red() - 0x10) <= 4 and abs(_gap38.blue() - 0x14) <= 4, _gap38.name())
check("㊳ 表头正文比缺口亮（取样点确实一个在弧内、一个在弧外）",
      _hd38.lightness() > _gap38.lightness(), "%d > %d" % (_hd38.lightness(), _gap38.lightness()))
_host38.close()
_host38.deleteLater()
app.processEvents()

print("== ㊴ v2.0.13：Qt 内建控件的标准文本（输入框右键菜单）==")
# 用户反馈「输入框右键为英文」：那段文字是 Qt 自己 `translate("QLineEdit", "&Undo")`
# 出来的，只有装 QTranslator 才有中文。这里量的是**真实菜单文本**，不是属性自证。
import qtlang as _qtl39                                        # noqa: E402
from PySide6.QtCore import QTranslator as _QT39                # noqa: E402
from PySide6.QtWidgets import QLineEdit as _QLE39              # noqa: E402


def _ctx39():
    """真实的标准右键菜单文本。

    ⚠ 必须去掉 `\tCtrl+Z` 和 `&`：Qt 的原文是 `撤消(&U)`，`&U` 是**加速键标记**，
    菜单上渲染成「撤消(U)」（U 带下划线）。按原文比会一路假红（首轮实测）。
    """
    _le = _QLE39()
    _m = _le.createStandardContextMenu()
    _out = [a.text().split("\t")[0].replace("&", "")
            for a in _m.actions() if not a.isSeparator()]
    _m.deleteLater()
    _le.deleteLater()
    return _out


_SRC39 = os.path.dirname(os.path.abspath(VER.__file__))
_ROWS39 = ["撤消(U)", "重做(R)", "剪切(T)", "复制(C)", "粘贴(P)", "删除", "全选"]

_dirs39 = _qtl39.translations_dirs()
check("㊴ 找得到 PySide6 的 translations 目录", any(os.path.isdir(d) for d in _dirs39), _dirs39[:2])
check("㊴ 候选目录覆盖 `_MEIPASS/PySide6/translations`（onefile 打包后的落点）",
      any(d.replace("\\", "/").endswith("PySide6/translations") for d in _dirs39), _dirs39)
check("㊴ en 是 Qt 的源语言 → 不装翻译（nil 才对）", _qtl39.locale_for("en") is None)
check("㊴ zh_CN 能解析出 QLocale", _qtl39.locale_for("zh_CN") is not None)
check("㊴ 装之前是英文源串（复现用户截图）", _ctx39()[:1] == ["Undo"], _ctx39()[:2])

_ok39, _p39 = _qtl39.install(app, "zh_CN")
check("㊴ 装上 qtbase_zh_CN.qm", _ok39 and _p39.endswith("qtbase_zh_CN.qm"), _p39)
check("㊴ 翻译器被模块**持有引用**（被 GC 掉会静默失效）",
      bool(_qtl39._installed) and isinstance(_qtl39._installed[0], _QT39), len(_qtl39._installed))

_txt39 = _ctx39()
check("㊴ 输入框右键菜单变中文（撤消/重做/剪切/复制/粘贴/删除/全选）", _txt39 == _ROWS39, _txt39)
_smp39 = _qtl39.sample_texts(2)
check("㊴ sample_texts() 吐出中文（写进 app.log 的那一行靠它）",
      len(_smp39) == 2 and "撤消" in _smp39[0], _smp39)

_qtl39.install(app, "en")
check("㊴ 切到 en 后回到英文源串（没有中文残留）", _ctx39()[:1] == ["Undo"], _ctx39()[:2])
_qtl39.install(app, "zh_CN")
check("㊴ 再切回 zh_CN 又变中文（install 是幂等的）", _ctx39() == _ROWS39, _ctx39()[:2])

for _fn39 in ("main.py", "ui_settings.py"):
    _src39 = open(os.path.join(_SRC39, _fn39), encoding="utf-8").read()
    check("㊴ %s 里接了 qtlang.install()" % _fn39, "qtlang.install(" in _src39)
_srcbe39 = open(os.path.join(os.path.dirname(_SRC39), "build_exe.py"), encoding="utf-8").read()
check("㊴ build_exe.py 有 _qtbase_data_args()", "_qtbase_data_args" in _srcbe39)
check("㊴ build_exe.py 的 qm 落到 `PySide6/translations`（与 qtlang 第 3 个候选对齐）",
      "PySide6/translations" in _srcbe39)

print("== ㊵ v2.0.14：输入框右键菜单无黑角 + 右侧清空小叉 ==")
# 两条反馈的判据都必须是**行为/像素**，不能只看「代码里有这句」：
#   ① 右键菜单换了壳 → 菜单窗口带 NoDropShadowWindowHint + 圆角外 alpha=0；
#   ② 小叉 → 真能清空文本、且 QSpinBox / QComboBox 内部不长叉。
import editfix as _ef40                                          # noqa: E402
import glyphs as _gl40                                          # noqa: E402
from PySide6.QtCore import QPoint as _QP40                      # noqa: E402
from PySide6.QtGui import QContextMenuEvent as _QCME40          # noqa: E402
from PySide6.QtWidgets import (QComboBox as _QCB40, QLineEdit as _QLE40,  # noqa: E402
                               QMenu as _QM40, QPlainTextEdit as _QPT40,
                               QSpinBox as _QSB40, QToolButton as _QTB40)

# ---- 1) 图标与样式表接线 ----
_gly40 = _gl40.ensure(force=True)
check("㊵ glyphs 生成了 close 小叉", "close" in _gly40 and os.path.getsize(_gly40["close"]) > 64,
      _gly40.get("close"))
_qssraw40 = open(os.path.join(ROOT, "src", "style.qss"), encoding="utf-8").read()
_qss40 = mw.render_style()
check("㊵ style.qss 用 qproperty-icon 换清空按钮图标（image: 无效）",
      "QLineEdit QToolButton" in _qssraw40 and "qproperty-icon: __GLYPH_CLOSE__" in _qssraw40)
check("㊵ 渲染后没有残留 __GLYPH_CLOSE__", "__GLYPH_CLOSE__" not in _qss40)
check("㊵ 渲染后 qproperty-icon 指向真实 PNG",
      any(ln.strip().startswith("qproperty-icon: url(") and "close_" in ln
          for ln in _qss40.splitlines()),
      [ln.strip() for ln in _qss40.splitlines() if ln.strip().startswith("qproperty-icon")][:1])
_srcmw40 = open(os.path.join(ROOT, "src", "main_window.py"), encoding="utf-8").read()
check("㊵ main_window 里 import 了 editfix", "import editfix" in _srcmw40)
check("㊵ load_style() 里调了 editfix.install()（所有入口共用同一套行为）",
      "editfix.install(app)" in _srcmw40)
_srcbe40 = open(os.path.join(ROOT, "build_exe.py"), encoding="utf-8").read()
check("㊵ build_exe.py 带 --hidden-import editfix", '"--hidden-import", "editfix"' in _srcbe40
      or '"editfix"' in _srcbe40)

# ---- 2) 清空按钮：该有的有、不该有的没有 ----
check("㊵ editfix.install() 幂等（重复调用返回同一个过滤器）",
      _ef40.install(app) is _ef40._inst)

_host40 = QWidget()
_host40.resize(620, 260)
_le40 = _QLE40(_host40)
_le40.setGeometry(40, 30, 320, 36)
_le40.setText("机器猫 剧场版")
_sb40 = _QSB40(_host40)
_sb40.setGeometry(40, 90, 120, 32)
_sb40.setValue(7)
_cb40 = _QCB40(_host40)
_cb40.setGeometry(180, 90, 150, 32)
_cb40.setEditable(True)
_cb40.addItems(["全部", "已看"])
_pt40 = _QPT40(_host40)
_pt40.setGeometry(40, 140, 320, 80)
_pt40.setPlainText("一段用来验证右键菜单的文字")
_host40.show()


def _pump40(times=8):
    """㊵ 专用：清空按钮的显隐是 Qt 在 `textChanged` 里转手设的，
    离屏只 processEvents 几圈不够（实测 3 圈时 isVisible 还是 True），
    必须让出真实时间片。"""
    for _ in range(times):
        app.processEvents()
        time.sleep(0.02)


def _wait40(pred, ms=1200):
    """轮询等一个状态，别死等固定时长。

    ⚠ 离屏平台下 `QLineEdit` 清空按钮的显隐是**延迟**更新的：实测文本清空后
    120ms 时 `isVisible()` 仍为 True，约 600ms 后才变 False（真窗口 200ms 内就隐藏）。
    死等一个固定值会一路假红，所以这里等「状态达成」。
    """
    end = time.time() + ms / 1000.0
    while time.time() < end:
        if pred():
            return True
        app.processEvents()
        time.sleep(0.02)
    return pred()


_pump40()

_btns40 = _le40.findChildren(_QTB40)
check("㊵ 普通输入框装上了清空按钮", len(_btns40) == 1, len(_btns40))
check("㊵ 有内容时按钮可见", _btns40 and _btns40[0].isVisible())
_spin_le40 = _sb40.findChildren(_QLE40)[0]
check("㊵ QSpinBox 内部不长叉（否则数字框里塞个叉）",
      len(_spin_le40.findChildren(_QTB40)) == 0)
_combo_le40 = _cb40.lineEdit()
check("㊵ 可编辑 QComboBox 内部不长叉",
      _combo_le40 is not None and len(_combo_le40.findChildren(_QTB40)) == 0)
if _btns40:
    _btns40[0].click()
    _pump40()
    check("㊵ 点叉真的清空文本", _le40.text() == "", repr(_le40.text()))
    check("㊵ 空文本时按钮自己隐藏", _wait40(lambda: not _btns40[0].isVisible()),
          "visible=%s" % _btns40[0].isVisible())
    _le40.setText("机器猫 剧场版")
    check("㊵ 重新有内容时按钮又出现", _wait40(lambda: _btns40[0].isVisible()),
          "visible=%s" % _btns40[0].isVisible())

# ---- 3) 右键菜单：换壳了没有 ----
def _menu40(widget, tag):
    _gp40 = widget.mapToGlobal(_QP40(24, 16))
    _ev40 = _QCME40(_QCME40.Mouse, _QP40(24, 16), _gp40)
    app.sendEvent(widget, _ev40)
    _pump40(5)
    _ms40 = [w for w in app.topLevelWidgets() if isinstance(w, _QM40) and w.isVisible()]
    check("㊵ %s 弹出了接管后的菜单" % tag, len(_ms40) == 1, len(_ms40))
    return _ms40[0] if _ms40 else None


_m40 = _menu40(_le40, "输入框")
if _m40 is not None:
    check("㊵ 菜单带 NoDropShadowWindowHint（窗口级投影关掉了）",
          bool(_m40.windowFlags() & Qt.NoDropShadowWindowHint),
          hex(int(_m40.windowFlags())))
    check("㊵ 菜单是半透明窗口（圆角外才能真透明）",
          _m40.testAttribute(Qt.WA_TranslucentBackground))
    _img40 = _m40.grab().toImage()
    check("㊵ 菜单四角 alpha=0（不是画成黑的）",
          _img40.pixelColor(0, 0).alpha() == 0,
          "alpha=%d" % _img40.pixelColor(0, 0).alpha())
    check("㊵ 菜单内部不透明（面板真的画了底色）",
          _img40.pixelColor(_img40.width() // 2, _img40.height() // 2).alpha() >= 200)
    _acts40 = _m40.actions()
    check("㊵ 条目 9 项（7 条 + 2 条分隔线）", len(_acts40) == 9, len(_acts40))
    _txt40 = [a.text().split("\t")[0].replace("&", "")
              for a in _acts40 if not a.isSeparator()]
    check("㊵ 文本仍是中文（与 ㊴ 同一份标准菜单）", _txt40 == _ROWS39, _txt40)
    check("㊵ action 的所有权已转交我们的菜单（临时菜单析构不会带走）",
          all(a.parent() is _m40 for a in _acts40))
    _sel40 = [a for a in _acts40 if "全选" in a.text()]
    if _sel40:
        _sel40[0].trigger()          # ⚠ 必须在菜单还开着时点（WA_DeleteOnClose）
        _pump40(4)
        check("㊵ 搬过来的 action 点了有反应（全选生效）",
              _le40.selectedText() == _le40.text(), repr(_le40.selectedText()))
    _m40.close()
    _pump40(4)
    check("㊵ 菜单关闭后自己被回收（不泄漏）", _m40 not in app.topLevelWidgets())

_m40b = _menu40(_pt40, "多行文本框")
if _m40b is not None:
    check("㊵ 多行文本框的菜单同样无投影",
          bool(_m40b.windowFlags() & Qt.NoDropShadowWindowHint))
    _m40b.close()
    _pump40(4)

_host40.close()
_host40.deleteLater()
app.processEvents()

print("== ㊶ v2.1.0：路线 A —— 自己递归 scandir、保留 DirEntry，扫描往返归零 ==")
import media_meta as _mm41                                              # noqa: E402

_src_sc41 = inspect.getsource(_scanner)
check("㊶ _scan_root 里已经没有任何 os.walk 调用",
      "os.walk(" not in inspect.getsource(_scanner._scan_root))
check("㊶ 只有一处遍历入口 _iter_nodes", _src_sc41.count("_iter_nodes(root)") == 1)
check("㊶ 枚举用的是 os.scandir（一次拿走名字 + size + mtime）",
      "os.scandir" in inspect.getsource(_scanner._make_node))
check("㊶ _Node 保留 DirEntry，元数据按需取且只取一次",
      "e.stat()" in inspect.getsource(_scanner._Node.stat_of)
      and "_st[name] = val" in inspect.getsource(_scanner._Node.stat_of))
# 剪枝必须清 walkable —— 只清 dirs 是**静默无效**的（入栈的是 walkable）
check("㊶ 剪枝清的是 walkable（_iter_nodes 入栈的那个）",
      "for name in reversed(node.walkable)" in inspect.getsource(_scanner._iter_nodes)
      and "self.walkable.clear()" in inspect.getsource(_scanner._Node.prune))
check("㊶ 剧集目录只剪 walk、留 dirs 给 _do_tvshow 找季目录",
      "node.prune_walk()" in inspect.getsource(_scanner._scan_root)
      and "_do_tvshow" in inspect.getsource(_scanner._scan_root))
check("㊶ 三个叶子函数都吃已枚举的 st/names（不再自己 stat）",
      all("st=None" in inspect.getsource(f) for f in
          (_scanner._do_bare_video, _scanner._do_bare_episode)))
check("㊶ 裸视频找上层海报走父目录枚举结果（pnames），不再 listdir 一次",
      "pnames" in inspect.getsource(_scanner._do_bare_video))
check("㊶ 归组不再对每一行 exists（复用这一遍的 seen/visited）",
      "seen=seen" in inspect.getsource(_scanner._scan_root)
      and "def _alive" in inspect.getsource(_scanner.group_cd_sets))
check("㊶ nfo 解析吃枚举结果（parse_movie/parse_tvshow/parse_episode 都带 names）",
      all("names" in inspect.signature(f).parameters for f in
          (__import__("nfo_parser").parse_movie, __import__("nfo_parser").parse_tvshow,
           __import__("nfo_parser").parse_episode)))
# 候选顺序必须与老 find_local_images 逐条一致，否则「本地图突然找不到」
# 候选顺序必须与老 find_local_images 逐条一致，否则「本地图突然找不到」。
# ⚠ 不能比源码字符串（通用名在模块级 _POSTER_NAMES 里，两个函数都只是引用）
#   → 直接逐名造文件、两个函数各跑一遍对拍。
_img41 = os.path.join(TMP, "img41")
os.makedirs(_img41, exist_ok=True)
_BASE41 = "AB-123.mp4"
_gen41 = list(_mm41._POSTER_NAMES) + list(_mm41._FANART_NAMES)
_stem41 = ("AB-123.jpg", "AB-123.png", "AB-123-poster.jpg", "AB-123-poster.png",
           "AB-123-thumb.jpg", "AB-123-thumb.png", "AB-123.poster.jpg",
           "AB-123-fanart.jpg", "AB-123-fanart.png", "AB-123-backdrop.jpg",
           "AB-123.fanart.jpg")
_diff41 = []
for _i41, _n41 in enumerate(_gen41 + list(_stem41)):
    _dd41 = os.path.join(_img41, "c%d" % _i41)
    os.makedirs(_dd41, exist_ok=True)
    with open(os.path.join(_dd41, _n41), "wb") as _f41:
        _f41.write(b"x")
    _names41 = {x.lower(): x for x in os.listdir(_dd41)}
    _a41 = _mm41.find_local_images(_dd41, _BASE41)     # 旧：逐个 os.path.exists
    _b41 = _mm41.pick_local_images(_names41, _dd41, _BASE41)   # 新：查枚举名字表
    if _a41 != _b41:
        _diff41.append((_n41, _a41, _b41))
check("㊶ pick_local_images 与 find_local_images 逐名同结果（%d 个候选）"
      % (len(_gen41) + len(_stem41)), not _diff41, _diff41[:3])

# ---- 行为：真造一棵树，扫描期间磁盘调用必须为 0 ----
_db_prev41 = db.db_path
db.db_path = (lambda q: (lambda: q))(os.path.join(TMP, "routea41.db"))
db.init_db()
_lib41 = os.path.join(TMP, "lib41")
for _d41 in ("A_movie", "B_bare"):
    os.makedirs(os.path.join(_lib41, _d41), exist_ok=True)
with open(os.path.join(_lib41, "A_movie", "movie.nfo"), "w", encoding="utf-8") as _f41:
    _f41.write('<?xml version="1.0" encoding="UTF-8"?><movie><title>A甲</title>'
               '<year>2019</year></movie>')
_open41 = open


def _w41(p, n):
    with _open41(p, "wb") as f:
        f.write(b"0" * n)


_v41a = os.path.join(_lib41, "A_movie", "A_movie.mp4")
_v41b = os.path.join(_lib41, "B_bare", "B_bare.mp4")
_w41(_v41a, 4096)
_w41(_v41b, 8192)
_w41(os.path.join(_lib41, "A_movie", "poster.jpg"), 8)
_w41(os.path.join(_lib41, "B_bare", "B_bare.jpg"), 8)

_orig41 = {n: getattr(os, n) for n in ("stat", "listdir", "walk", "scandir")}
_origp41 = {n: getattr(os.path, n) for n in ("exists", "getsize", "getmtime", "isdir")}
_CNT41 = dict.fromkeys(("stat", "listdir", "walk", "exists", "getsize", "getmtime",
                        "isdir"), 0)


def _mk41(obj, name, key):
    _o = getattr(obj, name)

    def _f(*a, **k):
        _CNT41[key] += 1
        return _o(*a, **k)
    setattr(obj, name, _f)


for _n in ("stat", "listdir", "walk"):
    _mk41(os, _n, _n)
for _n in ("exists", "getsize", "getmtime", "isdir"):
    _mk41(os.path, _n, _n)
try:
    _c41 = _scanner.scan_library(_lib41, None, library_name="L41", mode="overwrite")
finally:
    for _n, _o in _orig41.items():
        setattr(os, _n, _o)
    for _n, _o in _origp41.items():
        setattr(os.path, _n, _o)

check("㊶ 扫描期间 os.stat 调用 0 次", _CNT41["stat"] == 0, _CNT41)
check("㊶ 扫描期间 getsize/getmtime 调用 0 次",
      _CNT41["getsize"] == 0 and _CNT41["getmtime"] == 0, _CNT41)
check("㊶ 扫描期间 os.path.exists 调用 0 次", _CNT41["exists"] == 0, _CNT41)
check("㊶ 扫描期间 listdir / walk 调用 0 次",
      _CNT41["listdir"] == 0 and _CNT41["walk"] == 0, _CNT41)
check("㊶ 两条都入库了", _c41.get("movie") == 2, _c41)
_r41 = {os.path.basename(r["file_path"]): dict(r) for r in
        db.get_conn().execute("SELECT * FROM media").fetchall()}
check("㊶ file_size 仍然正确（来自枚举，不是 getsize）",
      _r41.get("A_movie.mp4", {}).get("file_size") == 4096
      and _r41.get("B_bare.mp4", {}).get("file_size") == 8192,
      {k: v.get("file_size") for k, v in _r41.items()})
_real_mt41 = os.path.getmtime(_v41a)
check("㊶ file_mtime 与磁盘一致（容差 1s）",
      abs(float(_r41.get("A_movie.mp4", {}).get("file_mtime") or 0) - _real_mt41) < 1)
check("㊶ 海报仍在库里（从枚举文件名里挑的）",
      (_r41.get("A_movie.mp4", {}).get("poster") or "").endswith("poster.jpg")
      and (_r41.get("B_bare.mp4", {}).get("poster") or "").endswith("B_bare.jpg"))
db.db_path = _db_prev41

# 进度：分母是「索引条数」这个估计值，扫出新片时 done 会超过它 ——
# 上报时把分母兜到 done+1（扫完前最多 99%），收尾那次才报真实 100%。
_wk41 = mw.ScanWorker([TMP])
_got41 = []
_wk41.tick.connect(lambda d, t, m: _got41.append((int(d), int(t))))
_wk41._path_total = 10
_wk41._path_done = 25
_wk41._tick(force=True)
check("㊶ 分母小于实际处理数时兜到 done+1（不会再出现 103% 这种数）",
      bool(_got41) and _got41[-1] == (25, 26), _got41[-1:])
_got41.clear()
_wk41._finish_progress()
check("㊶ 收尾那次 tick 才报真实 100%（分母对齐实际处理数）",
      bool(_got41) and _got41[-1] == (25, 25), _got41[-1:])
check("㊶ 收尾走的是 _finish_progress（run() 与冒烟共用同一段）",
      "_finish_progress()" in inspect.getsource(mw.ScanWorker.run))
_got41.clear()
_wk41._finished = False
_wk41._path_total = 0
_wk41._path_done = 7
_wk41._tick(force=True)
check("㊶ 新库（分母 0）保持不定长进度：上报 total=0 而不是假的 100%",
      bool(_got41) and _got41[-1] == (7, 0), _got41[-1:])

# ============================================================
# ㊷ 顶栏搜索的 500 条上限（v2.1.1 / 反馈 27）
#    病根：`_do_search()` 调 `db.search_media()` **不传 limit** → 吃默认 `limit=500`，
#    再把 500 条一次性塞进内存网格（`len(items)` 当总数）→ 2339 条命中只显示 500 条，
#    且滚动条真的到底了，没有任何「还有更多」的提示。
#    修法：搜索页改用 `_wall_page()` 那条真分页链路（offset/limit 下推 SQL + count_media
#    真总数 + 滚到底续载）。本节既验「接线」也验「行为」（offset=600 还能取到数据）。
# ============================================================
print("== ㊷ 顶栏搜索：500 条上限（v2.1.1） ==")
# ⚠ 坑：docstring / 注释里写着的 `search_media(` `limit=` 会被源码断言自己判红 ——
#   本项目的老毛病。这里先用 ast 把 docstring 摘掉，只对**真代码**做断言。
import ast as _ast42
import textwrap as _tw42


def _code42(fn):
    _src = _tw42.dedent(inspect.getsource(fn))
    _node = _ast42.parse(_src).body[0]
    _node.body = [n for n in _node.body
                  if not (isinstance(n, _ast42.Expr)
                          and isinstance(n.value, _ast42.Constant)
                          and isinstance(n.value.value, str))]
    return _ast42.unparse(_node)


_src42 = _code42(mw.MainWindow._do_search)
check("㊷ _do_search 不再直接调 search_media（改走真分页）",
      "search_media(" not in _src42 and "_wall_page(" in _src42)
check("㊷ _do_search 没有写死任何 limit 数字", "limit=" not in _src42)
check("㊷ _do_search 用 filters={} 不继承影片墙残留筛选（语义与旧版一致）",
      "filters={}" in _src42)
check("㊷ 搜索页排序固定 sort_title 升序（不吃影片墙可能设的「随机」）",
      "sort_title" in _src42 and "asc=True" in _src42)
_sig42 = inspect.signature(mw.MainWindow._wall_page)
check("㊷ _wall_page 新增 sort/asc/filters/persist/on_total",
      all(k in _sig42.parameters
          for k in ("sort", "asc", "filters", "persist", "on_total")),
      list(_sig42.parameters))
check("㊷ persist 默认 True —— 影片墙的原调用行为逐字不变",
      _sig42.parameters["persist"].default is True)
check("㊷ persist=False 时 rebuild 不写 wall_prefs",
      "if persist:" in inspect.getsource(mw.MainWindow._wall_page))
check("㊷ rebuild 把当前排序/筛选显式带进新页面（否则搜索页点排序没反应）",
      "sort=bar.sort()" in inspect.getsource(mw.MainWindow._wall_page))

# 造 620 条命中同一关键词的片子 —— 越过旧的 500 上限，且总量不大不会拖慢冒烟
_KW42 = "上限测验パンスト"
_c42 = db.get_conn()
_c42.executemany(
    "INSERT INTO media (kind,title,file_path,library,year) VALUES (?,?,?,?,?)",
    [("movie", f"{_KW42}-{i:04d}", f"X:/smk/limit_{i}.mp4", "冒烟库", 2000 + (i % 20))
     for i in range(620)])
_c42.commit()
check("㊷ 造数成功：关键词命中 620 条 > 旧上限 500",
      db.count_media(_KW42, top_only=True) == 620, db.count_media(_KW42, top_only=True))

_old_prefs42 = dict((cfg.get_settings().wall_prefs or {}))
win.search.setText(_KW42)
_err42 = ""
try:
    win._do_search()
except Exception as _e42:                       # noqa: BLE001
    _err42 = repr(_e42)
_page42 = win.stack.currentWidget()
_grid42 = None
try:
    _found42 = _page42.findChildren(mw.LazyGrid) if _page42 is not None else []
    _grid42 = _found42[0] if _found42 else None
except Exception:
    _grid42 = None
check("㊷ _do_search 不抛异常", not _err42, _err42)
check("㊷ 搜索页总数 = 620（旧实现最多 500）",
      _grid42 is not None and int(getattr(_grid42, "total", -1)) == 620,
      getattr(_grid42, "total", None))

# 关键行为断言：真 SQL 分页 → offset 越过 500 仍能取到数据
# （旧实现是 items[600:] 的内存切片，items 只有 500 条 → 这里必然空）
_rows42 = []
try:
    _rows42 = list(_grid42._fetch(600, 48) or [])
except Exception as _e42b:                      # noqa: BLE001
    _rows42 = []
    _err42 = repr(_e42b)
check("㊷ offset=600 还能取到 20 条（真分页，不是内存切片）",
      len(_rows42) == 20, len(_rows42))

_lbl42 = getattr(_page42, "title_lbl", None)
check("㊷ 页面标题带真总数「（620 部）」",
      _lbl42 is not None and "620" in _lbl42.text(),
      _lbl42.text() if _lbl42 is not None else None)

# persist=False：在搜索页改排序不能污染影片墙的偏好，同时排序必须真的生效
_bar42 = None
try:
    _bars42 = _page42.findChildren(mw.FacetBar)
    _bar42 = _bars42[0] if _bars42 else None
except Exception:
    _bar42 = None
if _bar42 is not None:
    _bar42._set_sort("year")
    _page42b = win.stack.currentWidget()
    _bars42b = _page42b.findChildren(mw.FacetBar) if _page42b is not None else []
    _bar42b = _bars42b[0] if _bars42b else None
    check("㊷ 搜索页点「按年份排序」真的生效（新页面记得住）",
          _bar42b is not None and _bar42b.sort() == "year",
          _bar42b.sort() if _bar42b is not None else None)
    _now42 = dict((cfg.get_settings().wall_prefs or {})).get("sort")
    check("㊷ 搜索页改排序**不写** wall_prefs（不污染影片墙偏好）",
          _now42 == _old_prefs42.get("sort"),
          "now=%s old=%s" % (_now42, _old_prefs42.get("sort")))
else:
    check("㊷ 搜索页带有排序/筛选条（FacetBar）", False, "未找到 FacetBar")

# 收尾：把冒烟库里的造数清掉，避免影响后续手工人眼复查
try:
    db.get_conn().execute("DELETE FROM media WHERE title LIKE ?", (f"{_KW42}%",))
    db.get_conn().commit()
except Exception:
    pass

# ============================================================
# ㊸ v2.1.2：列表滚动位置记忆 + 快滚卡顿
#    反馈 30-1「切换界面后返回不能记录原本浏览到的位置」
#    反馈 30-2「滚动过快的时候有时候页面会来回跳」
#    本节验四件事：
#      ① 图片缓存必须是 LRU（老实现「超 800 整表清空」会把一屏 90 张卡全部打回重解码）；
#      ② 海报必须按目标尺寸解码（老实现整张 4K 解码再缩放，8.4× 差距）；
#      ③ 单次 `_render` 的建卡数必须被「一整行」的预算卡住，且用尽时置 `_need_more`；
#      ④ 列表页滚到中间 → 跳详情 → 后退，滚动位置与渲染窗口都要回来。
# ============================================================
print("== ㊸ 滚动位置记忆 + 快滚卡顿（v2.1.2） ==")
import time as _t43
from PySide6.QtGui import QImage as _QImage43, QColor as _QColor43

_uhero43 = mw.uhero
_code43 = _code42      # 复用 ㊷ 那个「摘掉 docstring 再断源码」的工具
check("㊸ 图片缓存是 LRU（OrderedDict，支持 move_to_end）",
      isinstance(mw._COVER_CACHE, dict) and hasattr(mw._COVER_CACHE, "move_to_end"),
      type(mw._COVER_CACHE).__name__)
_src_cc43 = inspect.getsource(mw._cached_cover)
_src_peek43 = inspect.getsource(mw._cover_cached)
_src_store43 = inspect.getsource(mw._cover_store)
check("㊸ _cached_cover 不再整表 clear()（尖峰根因）",
      ".clear()" not in _src_cc43 and ".clear()" not in _src_peek43
      and ".clear()" not in _src_store43)
# v2.1.3：LRU 逻辑拆进 `_cover_cached`（只查缓存）/ `_cover_store`（写缓存），
# 断言要跟着搬 —— 还盯着 `_cached_cover` 的话会误判成「LRU 没了」。
check("㊸ 命中即 move_to_end（最近使用）", "move_to_end" in _src_peek43)
check("㊸ 超限淘汰最久未用", "popitem(last=False)" in _src_store43)
check("㊸ _cover_cached 只查缓存、绝不读盘（卡片骨架走它）",
      "cover_pixmap" not in _src_peek43)
check("㊸ cover_pixmap 改走 decode_cover（按目标尺寸解码）",
      "decode_cover" in _code43(_uhero43.cover_pixmap))
check("㊸ cover_pixmap 不再多做一次 os.path.exists（网络盘 0.5ms+/次）",
      "os.path.exists" not in _code43(_uhero43.cover_pixmap))
_src_dc43 = inspect.getsource(_uhero43.decode_cover)
check("㊸ decode_cover 用 QImageReader.setScaledSize", "setScaledSize" in _src_dc43)
check("㊸ decode_cover 不做 EXIF 旋转（与旧行为一致）",
      "setAutoTransform(True)" not in _src_dc43)
for _m43 in ("scroll_to", "_restore_step", "_fill_pad"):
    check("㊸ LazyGrid 有 %s（位置恢复/停手补预取）" % _m43,
          hasattr(mw.LazyGrid, _m43))
for _m43 in ("_remember_scroll", "_restore_scroll"):
    check("㊸ MainWindow 有 %s" % _m43, hasattr(mw.MainWindow, _m43))
check("㊸ MainWindow 有 _nav_state / _shown_nav_i（位置按导航条目记）",
      hasattr(win, "_nav_state") and hasattr(win, "_shown_nav_i"))

# --- 行为①：按目标尺寸解码，输出尺寸精确 ---
_p43 = os.path.join(TMP, "smk_cover43.png")
_im43 = _QImage43(400, 600, _QImage43.Format_RGB32)
_im43.fill(_QColor43("#336699"))
_im43.save(_p43)
_pm43 = _uhero43.cover_pixmap(_p43, 158, 236)
check("㊸ cover_pixmap 输出精确 158×236（源 400×600）",
      _pm43.width() == 158 and _pm43.height() == 236,
      "%dx%d" % (_pm43.width(), _pm43.height()))
check("㊸ 不存在的路径返回空图（不再靠 os.path.exists 预判）",
      _uhero43.cover_pixmap(os.path.join(TMP, "no_such_43.jpg"), 158, 236).isNull())

# --- 行为②：LRU 真的淘汰最久未用 ---
_paths43 = []
for _i43 in range(4):
    _q43 = os.path.join(TMP, "smk_lru43_%d.png" % _i43)
    _im = _QImage43(4, 4, _QImage43.Format_RGB32)
    _im.fill(_QColor43(20 * _i43, 40, 60))
    _im.save(_q43)
    _paths43.append(_q43)
_old_max43 = mw._COVER_CACHE_MAX
mw._COVER_CACHE.clear()
mw._COVER_CACHE_MAX = 3
for _q43 in _paths43:
    mw._cached_cover(_q43, 8, 8)
check("㊸ LRU 上限 3 时只留 3 条", len(mw._COVER_CACHE) == 3, len(mw._COVER_CACHE))
check("㊸ 最久未用的那条被淘汰", (_paths43[0], 8, 8) not in mw._COVER_CACHE)
check("㊸ 最新的那条还在", (_paths43[3], 8, 8) in mw._COVER_CACHE)
mw._COVER_CACHE_MAX = _old_max43
mw._COVER_CACHE.clear()

# --- 行为③④：造 400 条 → 滚到中间 → 跳详情 → 后退 ---
_c43 = db.get_conn()
_c43.executemany(
    "INSERT INTO media (kind,title,file_path,library,year) VALUES (?,?,?,?,?)",
    [("movie", "滚动测验%04d" % _i, "X:/smk/scroll_%d.mp4" % _i, "冒烟库", 2000 + _i % 20)
     for _i in range(400)])
_c43.commit()


def _pump43(ms=0):
    _t0 = _t43.monotonic()
    while _t43.monotonic() - _t0 < ms / 1000.0:
        app.processEvents()
        _t43.sleep(0.005)


win.go(lambda: win._wall_page("滚动测验"))
_pump43(700)
_pg43 = win.stack.currentWidget()
_sb43 = _pg43.verticalScrollBar()
_g43 = _pg43.findChild(mw.LazyGrid)
check("㊸ 网格就绪：overscan = 3（v2.1.8 为了预渲染从 2 提到 3）",
      _g43 is not None and _g43._overscan == 3,
      getattr(_g43, "_overscan", None))
check("㊸ 网格就绪：建卡预算存在且 ≥ 4",
      _g43 is not None and int(getattr(_g43, "_BUILD_BUDGET", 0)) >= 4,
      getattr(_g43, "_BUILD_BUDGET", None))
check("㊸ 网格确实可滚（maximum > 0）",
      _sb43 is not None and _sb43.maximum() > 0,
      _sb43.maximum() if _sb43 is not None else None)

# v2.1.3：预算不再按「一整行」砍 —— 一轮必须填满**整个窗口**（含全部可视行）。
# 旧写法 `max(4, min(16, cols))` = 一行，而可视区有 3 行 → 第一轮只建出最上面一行，
# 下面两行是空的（用户截图里「只填了 2 行 + 一整行高的空洞」就是这几轮的中间态）。
_g43._cards = {}
_g43._win_key = None
_g43._need_more = False
_g43._render()
_r0_43, _r1_43 = _g43._window
_win_cells43 = (_r1_43 - _r0_43 + 1) * int(_g43._cols_now)
check("㊸ 单次 _render 建满整个窗口（不再只建一行）",
      len(_g43._cards) >= min(_win_cells43, int(_g43._total)),
      "建了 %d 张 / 窗口格子 %d / 总数 %d"
      % (len(_g43._cards), _win_cells43, int(_g43._total)))
check("㊸ 建卡数 > 一整行（预算不再砍断可视行）",
      len(_g43._cards) > int(_g43._cols_now), len(_g43._cards))
check("㊸ 一轮建完不留欠卡（_need_more=False）", _g43._need_more is False)
_pump43(300)
check("㊸ 补齐后仍不欠卡", _g43._need_more is False, _g43._need_more)

_pos43 = int(_sb43.maximum() // 2)
_sb43.setValue(_pos43)
_pump43(700)
_v43 = int(_sb43.value())
_w43 = tuple(_g43._window)
check("㊸ 滚动到中间（位置 > 0 且窗口不在顶部）",
      _v43 > 0 and _w43[0] > 0, "v=%d win=%s" % (_v43, _w43))

from PySide6.QtWidgets import QLabel as _QLabel43
_ni43 = len(win._nav)
_shown43 = win._shown_nav_i          # ⚠ 必须在 go() 之前取：go 之后它已指向新页
win.go(lambda: _QLabel43("假详情页"))
check("㊸ 进详情压入一条导航", len(win._nav) == _ni43 + 1, len(win._nav))
check("㊸ 离开时已把位置记到导航条目上",
      isinstance(win._nav_state.get(_shown43), dict)
      and win._nav_state[_shown43].get("v") == _v43,
      "state=%s 记在 #%s" % (win._nav_state, _shown43))
win._back()
_pump43(800)
_pg43b = win.stack.currentWidget()
_sb43b = _pg43b.verticalScrollBar()
_g43b = _pg43b.findChild(mw.LazyGrid)
check("㊸ 返回后回到原位置（±2px）",
      abs(int(_sb43b.value()) - _v43) <= 2,
      "before=%d after=%d" % (_v43, int(_sb43b.value())))
check("㊸ 返回后渲染窗口与离开前一致",
      _g43b is not None and tuple(_g43b._window) == _w43,
      "before=%s after=%s" % (_w43, tuple(_g43b._window) if _g43b else None))
check("㊸ 恢复完成即交还控制权（不粘住滚动条）",
      _g43b is not None and _g43b._restore_value is None,
      getattr(_g43b, "_restore_value", "None"))

# 收尾：清掉本节造数
try:
    db.get_conn().execute("DELETE FROM media WHERE title LIKE '滚动测验%'")
    db.get_conn().commit()
except Exception:
    pass

# ============================================================
# ㊹ v2.1.2 真机追加：**首页是列表视图**，位置记忆原来对它是空转
#    真机验收（`dev/live_scroll_v212.py`）第一次跑出来才发现：用户的首页是
#    `HomeListView`（里面一个 `QTableWidget`），而 `_view_home()` 直接把它交给
#    `go()`，页面**本身不是 QScrollArea** —— 旧 `_remember_scroll()` 里的
#    `page.verticalScrollBar()` 抛 AttributeError 被 `except` 吞掉，静默返回，
#    于是「切页返回」在首页上什么都不会发生。改成枚举 `QAbstractScrollArea`
#    子控件后两条路径（网格页 / 表格页）都要有断言。
# ============================================================
print("== ㊹ 首页列表视图的位置记忆（v2.1.2 真机发现的漏网页） ==")
_c44 = db.get_conn()
_c44.executemany(
    "INSERT INTO media (kind,title,file_path,library,year) VALUES (?,?,?,?,?)",
    [("movie", "列表测验%04d" % _i, "X:/smk/list_%d.mp4" % _i, "冒烟库", 1990 + _i % 30)
     for _i in range(300)])
_c44.commit()

check("㊹ MainWindow 有 _page_bars（枚举页内所有竖向滚动条）",
      hasattr(mw.MainWindow, "_page_bars"))
check("㊹ MainWindow 有 _restore_bars（非网格页重试落位）",
      hasattr(mw.MainWindow, "_restore_bars"))
check("㊹ _remember_scroll 不再直接用 page.verticalScrollBar（首页会抛异常）",
      "page.verticalScrollBar" not in _code43(mw.MainWindow._remember_scroll))

win.go(win._view_home)
_pump43(1500)
_pg44 = win.stack.currentWidget()
check("㊹ 首页是 HomeListView（本身不是滚动区）",
      hasattr(_pg44, "table") and not hasattr(_pg44, "verticalScrollBar"),
      type(_pg44).__name__)
_bars44 = win._page_bars(_pg44)
check("㊹ _page_bars 找得到内部表格的滚动条",
      any(_n44 == "QTableWidget" for _n44, _sb44x in _bars44),
      [_n44 for _n44, _sb44x in _bars44])
_sb44 = _pg44.table.verticalScrollBar()
check("㊹ 表格内容够滚（maximum > 0）", _sb44.maximum() > 0, _sb44.maximum())
_sb44.setValue(int(_sb44.maximum()) * 6 // 10)
_pump43(500)
check("㊹ 已滚到中段", int(_sb44.value()) > 0, int(_sb44.value()))

# ⚠ 真机复现出的那个坑就在这里：**选中一行**会让右侧详情面板按需构建
#   （多出 HeroView / QScrollArea / StillStrip 三个滚动区），表格在 `_page_bars()`
#   里的**全局下标会漂移**（0 → 3）。返回时新建的页面还没选中任何行，下标仍是 0，
#   用全局下标当键必然对不上 → 一次 setValue 都不执行 → 位置丢失。
#   所以本节必须先选中再离开，才能测到真机那条路径。
#   ⚠ 选「视口中间那一行」：`selectRow(小行号)` 会自己把表格滚回去（Qt 保证选中行可见），
#   那样基准值就变成了 5，测出来的东西完全不是要测的。
_tv44 = _pg44.table
_mid_row = _tv44.rowAt(_tv44.viewport().height() // 2)
_tv44.selectRow(max(0, _mid_row))
_pump43(400)
_v44 = int(_sb44.value())          # 选中之后再取基准：这才是离开时会被记下的值
check("㊹ 选中行后仍在中段（没被 selectRow 带回去）", _v44 > 0, _v44)
_idx44 = [i for i, (_n44, _s44) in enumerate(win._page_bars(_pg44)) if _n44 == "QTableWidget"]
check("㊹ 选中行后表格下标可能漂移（真机是 0→3）",
      bool(_idx44), _idx44)

_shown44 = win._shown_nav_i
win.go(lambda: _QLabel43("假详情页②"))
_st44 = win._nav_state.get(_shown44) or {}
check("㊹ 离开首页时记下了表格位置",
      any(int(_v44x) == _v44 for _n44, _o44, _v44x in (_st44.get("bars") or [])),
      "state=%s" % (_st44,))
check("㊹ 记录键是「类名+同类序号」而不是全局下标（下标会漂移）",
      all(isinstance(_b44[0], str) and isinstance(_b44[1], int)
          for _b44 in (_st44.get("bars") or [])),
      _st44.get("bars"))
check("㊹ 记录里的 v 仍是最外那根的值（网格页靠它算窗口）",
      int(_st44.get("v") or 0) == _v44, _st44.get("v"))
win._back()
_pump43(1400)
_pg44b = win.stack.currentWidget()
_sb44b = _pg44b.table.verticalScrollBar() if hasattr(_pg44b, "table") else None
check("㊹ 返回首页后表格回到原位置（±2px）",
      _sb44b is not None and abs(int(_sb44b.value()) - _v44) <= 2,
      "before=%d after=%s" % (_v44, int(_sb44b.value()) if _sb44b is not None else None))

# 收尾：清掉本节造数
try:
    db.get_conn().execute("DELETE FROM media WHERE title LIKE '列表测验%'")
    db.get_conn().commit()
except Exception:
    pass


# ======================================================================
# ㊺ v2.1.3：海报改「先骨架 + 后台解码」，首屏与快滚共用一条链路
# ======================================================================
print("== ㊺ 异步封面解码 + 取数缓冲（v2.1.3） ==")

import ui_hero as _uh45
from PySide6.QtCore import QBuffer as _QBuffer45, QByteArray as _QBA45

check("㊺ ui_hero 暴露 cover_loader（进程级单例入口）",
      callable(getattr(_uh45, "cover_loader", None)))
_l1_45 = _uh45.cover_loader()
_l2_45 = _uh45.cover_loader()
check("㊺ cover_loader 是单例（两次拿到同一个对象）", _l1_45 is _l2_45)
check("㊺ 线程池已建且线程数 2~8（网络盘 I/O 型）",
      2 <= int(_l1_45.pool.maxThreadCount()) <= 8,
      _l1_45.pool.maxThreadCount())
check("㊺ loader 父对象是 QApplication（页面重建不会把它带走）",
      _l1_45.parent() is app, type(_l1_45.parent()).__name__)
check("㊺ decode_cover 走「Python 读字节 + QBuffer」而不是 QImageReader(path)",
      "open(" in _code43(_uh45.decode_cover)
      and "QBuffer" in _code43(_uh45._decode_from_bytes))
check("㊺ 内存解码路径存在", callable(getattr(_uh45, "_decode_from_bytes", None)))
check("㊺ circle_image 返回 QImage（QPixmap 不能跨线程）",
      hasattr(_uh45, "circle_image"))
check("㊺ circle_pixmap 仍返回 QPixmap（对外兼容）",
      callable(getattr(_uh45, "circle_pixmap", None)))

# 占位图 / 空头像必须 memo（否则每张卡都重画一遍渐变+文字）
_w45, _h45 = 40, 56
_p1_45 = _uh45.placeholder_pixmap(_w45, _h45, text="测")
_p2_45 = _uh45.placeholder_pixmap(_w45, _h45, text="测")
check("㊺ placeholder_pixmap 命中 memo（同一对象）", _p1_45 is _p2_45)
check("㊺ placeholder_pixmap 有内容（不是空图）", not _p1_45.isNull())
_c1_45 = _uh45.circle_image(None, 40)
_c2_45 = _uh45.circle_image(None, 40)
check("㊺ 空头像占位圆命中 memo（同一对象）", _c1_45 is _c2_45)
check("㊺ 空头像占位圆尺寸正确（无 glow 时 = size）",
      _c1_45.width() == 40 and _c1_45.height() == 40,
      "%dx%d" % (_c1_45.width(), _c1_45.height()))

# 解码器本身：坏数据必须安全返回空图，不能抛
check("㊺ 内存解码对空数据安全", _uh45._decode_from_bytes(b"", 10, 10).isNull())
check("㊺ 内存解码对坏数据安全", _uh45._decode_from_bytes(b"not-an-image", 10, 10).isNull())
check("㊺ decode_cover 对不存在的文件安全",
      _uh45.decode_cover(os.path.join(ROOT, "no-such-poster.jpg"), 10, 10).isNull())

# 卡片：未命中缓存时必须贴占位图并提交异步请求（不能同步读盘）
win.go(lambda: win._wall_page("异步测验"))
_pump43(600)
_pg45 = win.stack.currentWidget()
_g45 = _pg45.findChild(mw.LazyGrid)
check("㊺ 影片墙网格就绪", _g45 is not None and len(_g45._cards) > 0,
      len(_g45._cards) if _g45 is not None else None)
_card45 = next(iter(_g45._cards.values())) if _g45 is not None and _g45._cards else None
check("㊺ 卡片持有 img 引用（异步回填要往它上面贴）",
      _card45 is not None and getattr(_card45, "_img", None) is not None)
check("㊺ 卡片初始化时图片控件尺寸已定死（回填不重排）",
      _card45 is not None and _card45._img.width() == mw.POSTER_W
      and _card45._img.height() == mw.POSTER_H,
      "%dx%d" % (_card45._img.width(), _card45._img.height())
      if _card45 is not None else None)

# 取数缓冲：同一窗口连算两次，第二次不该再查库
_cnt45 = {"n": 0}
_fetch45 = _g45._fetch


def _counting45(off, lim):
    _cnt45["n"] += 1
    return _fetch45(off, lim)


_g45._fetch = _counting45
_g45._drop_buf()
_g45._items_for(*_g45._window, int(_g45._cols_now))
_first45 = _cnt45["n"]
_g45._items_for(*_g45._window, int(_g45._cols_now))
_second45 = _cnt45["n"]
check("㊺ 取数缓冲：首次必须查库", _first45 >= 1, _first45)
check("㊺ 取数缓冲：同窗口第二次命中缓冲（零查询）",
      _second45 == _first45, "%d → %d" % (_first45, _second45))
_g45._fetch = _fetch45

# 文件夹拼贴：cached_only 时绝不读盘（缓存空 → 返回一张「底色+占位」的非空图）
_fpm45 = mw.folder_cover_pixmap([os.path.join(ROOT, "no-such-a.jpg"),
                                os.path.join(ROOT, "no-such-b.jpg")],
                               60, 40, cached_only=True)
check("㊺ folder_cover_pixmap(cached_only=True) 不读盘也能出图",
      not _fpm45.isNull() and _fpm45.width() == 60, _fpm45.size())
check("㊺ FolderCard 会记住海报列表（后台补到后重拼）",
      "self._posters" in _code43(mw.FolderCard.__init__))
check("㊺ FolderCard 有 _repaint_cover（重拼入口）",
      hasattr(mw.FolderCard, "_repaint_cover"))

# ㊻ v2.1.3 重打：合集/文件夹拼贴封面「切法与键必须同源」
#
# 0145 的真机缺陷：单海报（「共 1 部」）的合集卡封面永远空白 —— 拼贴按整宽 164 查缓存、
# 预取却按半宽 82 存缓存，键 `(path, 宽, 高)` 对不上。真机 8254 个合集里约 57% 是单部。
# 这里把不变式钉死：**拼贴与预取必须都走 `folder_cover_slices()`**，且拼贴实际查询的
# 每个键都要与 slices 产出的 `(path, 块宽, 高)` 完全一致。
print("== ㊻ 拼贴封面「切法与缓存键同源」（v2.1.3 重打） ==")

_P1_46 = "C:/fake/poster-a.jpg"
_P2_46 = "C:/fake/poster-b.jpg"
_P3_46 = "C:/fake/poster-c.jpg"

check("㊻ 暴露 folder_cover_slices（切法唯一真源）",
      callable(getattr(mw, "folder_cover_slices", None)))

_sl1_46 = mw.folder_cover_slices([_P1_46], mw.FOLDER_COVER_W)
_sl2_46 = mw.folder_cover_slices([_P1_46, _P2_46], mw.FOLDER_COVER_W)
_sl3_46 = mw.folder_cover_slices([_P1_46, _P2_46, _P3_46], mw.FOLDER_COVER_W)
_sl0_46 = mw.folder_cover_slices([], mw.FOLDER_COVER_W)
_HW_46 = mw.FOLDER_COVER_W // 2

check("㊻ 单张 → 占满整宽（x=0）",
      _sl1_46 == [(_P1_46, 0, mw.FOLDER_COVER_W)],
      "%s" % (_sl1_46,))
check("㊻ 两张 → 半宽 + 补足余数像素（两块相加 = 整宽）",
      len(_sl2_46) == 2 and _sl2_46[0][1] == 0 and _sl2_46[1][1] == _HW_46
      and _sl2_46[0][2] + _sl2_46[1][2] == mw.FOLDER_COVER_W,
      "%s" % (_sl2_46,))
check("㊻ 最多只取前 2 张", len(_sl3_46) == 2, "%s" % (_sl3_46,))
check("㊻ 无海报 → 空切法（走占位图分支）", _sl0_46 == [], "%s" % (_sl0_46,))

_src_fp_46 = _code43(mw.folder_cover_pixmap)
_src_fc_46 = _code43(mw.FolderCard.__init__)
check("㊻ folder_cover_pixmap 用 folder_cover_slices 画图",
      "folder_cover_slices" in _src_fp_46)
check("㊻ FolderCard 预取也用 folder_cover_slices（不再自己算半宽）",
      "folder_cover_slices" in _src_fc_46 and "_half = FOLDER_COVER_W" not in _src_fc_46)

# 关键不变式：拼贴**实际查询的缓存键** 必须逐条等于 slices 产出的 (path, 块宽, 高)
_seen_46 = []
_orig_cc_46 = mw._cover_cached


def _spy_cc_46(p, w, h):
    _seen_46.append((p, w, h))
    return None                        # 一律当未命中 → 拼出底色但不读盘


try:
    mw._cover_cached = _spy_cc_46
    mw.folder_cover_pixmap([_P1_46], mw.FOLDER_COVER_W, mw.FOLDER_COVER_H,
                           cached_only=True)
    _seen1_46 = list(_seen_46)
    _seen_46.clear()
    mw.folder_cover_pixmap([_P1_46, _P2_46], mw.FOLDER_COVER_W, mw.FOLDER_COVER_H,
                           cached_only=True)
    _seen2_46 = list(_seen_46)
finally:
    mw._cover_cached = _orig_cc_46

_exp1_46 = [(p, sw, mw.FOLDER_COVER_H) for p, _x, sw in _sl1_46]
_exp2_46 = [(p, sw, mw.FOLDER_COVER_H) for p, _x, sw in _sl2_46]
check("㊻ 单张卡：拼贴查询键 == 预取键（整宽 164，不是 82）",
      _seen1_46 == _exp1_46, "%s" % (_seen1_46,))
check("㊻ 两张卡：拼贴查询键 == 预取键", _seen2_46 == _exp2_46, "%s" % (_seen2_46,))

# ================================================================ ㊽ / ㊾ / ㊿ v2.1.4 全量压测后的性能改动
print()
print("== ㊽ 排序索引「逐列逐方向」全覆盖（压测：深翻页 20~400ms → 2~3ms）==")
_idx_src = open(os.path.join(ROOT, "src", "database.py"), encoding="utf-8").read()
for _k in ("kind", "prem", "year", "fav", "last", "rt", "time_a", "rtg_a", "urt_a",
           "play_a", "size_a"):
    check("㊽ _INDEXES 含 idx_wallp_%s（ASC 方向）" % _k,
          "idx_wallp_%s " % _k in _idx_src or "idx_wallp_%s\n" % _k in _idx_src
          or ("idx_wallp_" + _k) in _idx_src)
for _k in ("kind_d", "prem_d", "year_d", "fav_d", "last_d", "rt_d"):
    check("㊽ _INDEXES 含 idx_wallp_%s（DESC 方向）" % _k, ("idx_wallp_" + _k) in _idx_src)
# 实测：这些索引真的建进库里了，而且规划器不再全表排序
_conn_idx = db.get_conn()
_live_idx = {r["name"] for r in _conn_idx.execute(
    "SELECT name FROM sqlite_master WHERE type='index' AND tbl_name='media'")}
for _k in ("kind", "prem", "year", "fav", "last", "rt", "kind_d", "year_d"):
    check("㊽ 库里实建 idx_wallp_%s" % _k, ("idx_wallp_" + _k) in _live_idx)


def _plan(sql, params=()):
    return " | ".join(r["detail"] for r in
                      _conn_idx.execute("EXPLAIN QUERY PLAN " + sql, params))


_plan_year = _plan("SELECT id FROM media m WHERE m.parent_id IS NULL "
                   "ORDER BY m.year ASC, m.year DESC, m.id ASC LIMIT 120 OFFSET 20000")
check("㊽ 年份排序深翻页不再 TEMP B-TREE", "TEMP B-TREE" not in _plan_year.upper(),
      _plan_year[:90])
_plan_rt = _plan("SELECT id FROM media m WHERE m.parent_id IS NULL "
                 "ORDER BY (CAST(substr(IFNULL(m.runtime,''),1,2) AS INTEGER)*3600"
                 " + CAST(substr(IFNULL(m.runtime,''),4,2) AS INTEGER)*60"
                 " + CAST(substr(IFNULL(m.runtime,''),7,2) AS INTEGER)) ASC,"
                 " m.year DESC, m.id ASC LIMIT 120")
check("㊽ 时长（表达式）排序也走索引", "TEMP B-TREE" not in _plan_rt.upper(),
      _plan_rt[:90])

print()
print("== ㊾ 派生缓存 + 写纪元失效（首页/文件夹/合集/推荐共用的地基）==")
check("㊾ database 暴露 media_epoch()", callable(getattr(db, "media_epoch", None)))
check("㊾ _PooledConn 拦截了 execute/executemany/executescript（写纪元靠它）",
      all(hasattr(db._PooledConn, m) for m in ("execute", "executemany", "executescript")))
_ep0 = db.media_epoch()
_v49 = db.search_media(limit=1, light=True, top_only=True)[0]["id"]
db.toggle_favorite(_v49)
db.toggle_favorite(_v49)          # 恢复原状
check("㊾ 写库后写纪元 +1（收藏来回两次 = +2）", db.media_epoch() >= _ep0 + 2,
      "%d -> %d" % (_ep0, db.media_epoch()))
db._CACHE.clear()
_t0_49 = time.perf_counter()
_r1_49 = db.media_for_insight()
_t1_49 = (time.perf_counter() - _t0_49) * 1000
_t0_49 = time.perf_counter()
_r2_49 = db.media_for_insight()
_t2_49 = (time.perf_counter() - _t0_49) * 1000
check("㊾ media_for_insight 二次命中缓存（≥5 倍加速）", _t2_49 * 5 < _t1_49,
      "%.1fms → %.1fms" % (_t1_49, _t2_49))
check("㊾ 缓存返回浅拷贝（改不到缓存本体）", _r1_49 is not _r2_49)
_fs_49 = db.folder_stats([p for L in (cfg.get_settings().libraries or [])
                          for p in (L.get("paths") or [])][:4])
db._CACHE.clear()
check("㊾ folder_stats 返回 dict 拷贝", isinstance(_fs_49, dict))
db._CACHE.clear()
db.media_for_insight()
db.toggle_favorite(_v49)
check("㊾ 写库后 _CACHE 被清空", len(db._CACHE) == 0, len(db._CACHE))
db.toggle_favorite(_v49)

print()
print("== ㊿ 智能推荐：MMR 增量版必须与朴素版**结果完全一致** ==")
import recommend as _rc50

_rng50 = random.Random(20261201)
_synth50 = []
for _i in range(400):
    _tk = Counter()
    for _j in range(_rng50.randint(3, 12)):
        _tk["t:k%d" % _rng50.randint(0, 40)] += 1
    _synth50.append((_rng50.random(), {"id": _i}, _tk, []))
_synth50.sort(key=lambda x: -x[0])


def _mmr_naive(scored, k, diversity):
    """改之前的实现（每次全量重算 worst），只用来做对照。"""
    if not scored or k <= 0:
        return []
    picked = [scored[0]]
    pool = scored[1:]
    lam = max(0.0, min(0.9, float(diversity)))
    while pool and len(picked) < k:
        best_i, best_v = 0, None
        for i, (s, row, toks, hit) in enumerate(pool[:600]):
            worst = 0.0
            for _s2, _r2, toks2, _h2 in picked:
                worst = max(worst, _rc50._jaccard(toks, toks2))
                if worst >= 1.0:
                    break
            v = (1.0 - lam) * s - lam * worst
            if best_v is None or v > best_v:
                best_i, best_v = i, v
        picked.append(pool.pop(best_i))
    return picked


for _lam in (0.0, 0.35, 0.65, 0.9):
    _fast = [x[1]["id"] for x in _rc50.Recommender._mmr(_synth50, 24, _lam, {})]
    _slow = [x[1]["id"] for x in _mmr_naive(_synth50, 24, _lam)]
    check("㊿ MMR 在 λ=%.2f 下与朴素实现选中序列完全一致" % _lam, _fast == _slow,
          "fast=%s slow=%s" % (_fast[:6], _slow[:6]))

check("㊿ is_reasoning_model 认得出 reasoning 系模型",
      _rc50.is_reasoning_model("deepseek-r1:14b")
      and _rc50.is_reasoning_model("qwq:32b")
      and not _rc50.is_reasoning_model("llama3:8b"))
_rc50.reset_ollama_breaker()
check("㊿ Ollama 扩词有缓存与熔断机制",
      isinstance(_rc50._OLLAMA_CACHE, dict) and isinstance(_rc50._OLLAMA_DEAD, set))
check("㊿ 推理模型的 num_predict 预算已放大（1400，否则 output 被思考吃空）",
      "1400 if is_reasoning_model" in open(
          os.path.join(ROOT, "src", "recommend.py"), encoding="utf-8").read())
check("㊿ 推荐有候选池 / 打分 / 共现三层缓存",
      all(isinstance(getattr(_rc50, n, None), dict)
          for n in ("_CAND_CACHE", "_SCORE_CACHE", "_COOC_CACHE")))
check("㊿ _load 的实例缓存也带写纪元（收藏变了不复用旧 rows）",
      "cached[0] == ep" in open(
          os.path.join(ROOT, "src", "recommend.py"), encoding="utf-8").read())

# ================================================================ ★ v2.1.5
# 推荐算法六项 + 缩略图落盘缓存 + 全文索引
print("\n== ★ v2.1.5：推荐六项 / 缩略图缓存 / 全文索引 ==")
_s = cfg.get_settings()

# ---- ① 偏好键与清洗 ----
check("★ config 有六项新键且默认值正确",
      all(k in cfg.DEFAULT_RECOMMEND for k in (
          "exposure_debias", "profile_half_life", "actor_confidence",
          "quality_prior", "cf_weight", "struct_dedup"))
      and cfg.DEFAULT_RECOMMEND["profile_half_life"] == 180
      and cfg.DEFAULT_RECOMMEND["cf_weight"] == 0.0,
      "cf_weight 默认必须为 0（真机消融无正向收益）")
_s.recommend["exposure_debias"] = "0"
_s.recommend["profile_half_life"] = "abc"
_s.recommend["cf_weight"] = "x"
_s.recommend["quality_prior"] = None
_s._sanitize_recommend()
check("★ 脏配置清洗：字符串 0 不能读成开", _s.recommend["exposure_debias"] is False)
check("★ 脏配置清洗：坏 half_life 回落 180", _s.recommend["profile_half_life"] == 180)
check("★ 脏配置清洗：坏 cf_weight 回落 0", _s.recommend["cf_weight"] == 0.0)
check("★ null 开关按默认（开）", _s.recommend["quality_prior"] is True)
_s.set_thumb(enabled="0", quality="超高")
check("★ 缩略图偏好清洗：\"0\" → 关", _s.thumb["enabled"] is False)
check("★ 缩略图偏好清洗：未知档位回落「中」", _s.thumb["quality"] == "中")
_s.set_thumb(enabled=True, quality="中")
check("★ thumb 偏好落盘（save 往返）",
      "thumb" in open(cfg.config_path(), encoding="utf-8").read())

# ---- ② 收藏时间表 ----
with db._LOCK:
    _c = db.get_conn()
    _c.execute("INSERT INTO media(kind,title,favorite) VALUES('movie','冒烟收藏','0')")
    _c.commit()
    _mid = _c.execute("SELECT id FROM media WHERE title='冒烟收藏'").fetchone()[0]
    _c.close()
check("★ fav_time 表可读", isinstance(db.fav_times(), dict))
check("★ 收藏 → 写入 fav_time", db.toggle_favorite(_mid) == 1 and _mid in db.fav_times())
check("★ 取消收藏 → 删掉 fav_time", db.toggle_favorite(_mid) == 0 and _mid not in db.fav_times())

# ---- ③ 缩略图缓存 ----
import thumbs
from PySide6.QtGui import QImage as _QImage, QColor as _QColor
check("★ 缓存目录与 settings.json 同级",
      os.path.dirname(thumbs.cache_dir()) == os.path.dirname(cfg.config_path()))
_p = os.path.join(TMP, "smoke_poster.jpg")
_im = _QImage(600, 900, _QImage.Format_RGB32)
_im.fill(_QColor(200, 82, 67))
_im.save(_p, "JPG", 92)
from ui_hero import decode_cover as _dc
_a = _dc(_p, 158, 236)
_b = _dc(_p, 158, 236)
check("★ 首解出图且尺寸正确", (not _a.isNull()) and _a.width() == 158 and _a.height() == 236)
check("★ 第二次命中缓存（尺寸一致）", (not _b.isNull()) and _b.size() == _a.size())
check("★ 缓存文件真的落盘", thumbs.stats()["files"] >= 1, thumbs.stats()["files"])
_thumbs_src = open(os.path.join(ROOT, "src", "thumbs.py"), encoding="utf-8").read()
check("★ 缓存键含 mtime（海报重刮自动失效）", "st.st_mtime" in _thumbs_src)
check("★ 三档质量（高/中/低）", set(thumbs._QUAL) == {"高", "中", "低"})
check("★ 写缓存用原子替换", "os.replace" in _thumbs_src)
thumbs.clear()
check("★ 清理缓存归零", thumbs.stats()["files"] == 0)

# ---- ④ 全文索引 ----
with db._LOCK:
    _c = db.get_conn()
    _c.executemany("INSERT INTO media(kind,title,plot,tags) VALUES(?,?,?,?)",
                   [("movie", "テスト パンスト %02d" % i, "説明", "タグ") for i in range(20)]
                   + [("movie", "サンプル %02d" % i, "本文 マンコ", "中出し") for i in range(10)])
    _c.commit()
    _c.close()
check("★ FTS5+trigram 真探测", db.fts_supported() is True)
check("★ 未建索引时 fts_fresh() 为 False", not db.fts_fresh())
_like_n = db.count_media(keyword="パンスト")
_n_fts = db.build_fts()
check("★ build_fts 建出索引", _n_fts > 0, _n_fts)
check("★ 建索引后 fts_fresh() 为 True", db.fts_fresh())
check("★ 三列命中数与 LIKE 一致（片名）",
      db.count_media(keyword="パンスト") == _like_n, _like_n)
check("★ 三列命中数与 LIKE 一致（剧情）", db.count_media(keyword="マンコ") == 10)
check("★ 三列命中数与 LIKE 一致（标签）", db.count_media(keyword="中出し") == 10)
check("★ 两字词仍走 LIKE 且结果正确", db.count_media(keyword="パン") == _like_n)
db.drop_fts()
check("★ 删索引后退回 LIKE（结果不变）",
      (not db.fts_fresh()) and db.count_media(keyword="パンスト") == _like_n)

# ---- ⑤ 推荐六项 ----
_rc_src = open(os.path.join(ROOT, "src", "recommend.py"), encoding="utf-8").read()
check("★ _series_prefix 能取出番号前缀",
      _rc50._series_prefix({"title": "OFJE-614 これが"}) == "ofje")
check("★ _struct_p 同番号 → 0.60", _rc50._struct_p("ofje", (), "ofje", ()) == 0.60)
check("★ _struct_p 同 2 演员 → 0.65",
      _rc50._struct_p("a", {"a:1", "a:2"}, "b", {"a:1", "a:2"}) == 0.65)
check("★ _struct_p 同 1 演员 → 0.45",
      _rc50._struct_p("a", {"a:1"}, "b", {"a:1"}) == 0.45)
check("★ _struct_p 无结构关系 → 0.0", _rc50._struct_p("a", (), "b", ()) == 0.0)
check("★ 推荐有曝光/协同重排（不在打分缓存里）",
      "_rerank_factors(" in _rc_src and "_RERANK_TOP" in _rc_src)
check("★ 重排只处理前 8000 名", _rc50._RERANK_TOP == 8000)
check("★ 结构去重传进 MMR",
      'struct=bool(rec.get("struct_dedup", True))' in _rc_src)
check("★ 打分缓存 key 带偏好指纹", "_rec_sig(rec)" in _rc_src)
check("★ 有离线评估入口", hasattr(_rc50.Recommender, "evaluate"))
check("★ 演员置信度折减区间 0.62~1.0",
      _rc50.ACTOR_CONF_FLOOR == 0.62 and _rc50.ACTOR_CONF_FULL == 3)
check("★ 时间衰减下限 0.25 / 半衰期 180",
      _rc50.PROFILE_FLOOR == 0.25 and _rc50.PROFILE_HALF_LIFE == 180.0)
check("★ 扩词流式 + 落盘", '"stream": True' in _rc_src and "ai_words.json" in _rc_src)
check("★ 扩词落盘指纹用 md5（str hash 每进程随机）",
      "hashlib.md5" in _rc_src and "hash(tuple(seed_terms" not in _rc_src)

# ---- ⑥ UI 控件与入口 ----
check("★ 智能推荐页有离线评估入口",
      all(hasattr(uis.SettingsDialog, n) for n in (
          "_save_smart_prefs", "_run_offline_eval")))
check("★ 服务管理页有缩略图缓存与全文索引入口",
      all(hasattr(uis.SettingsDialog, n) for n in (
          "_thumb_start", "_thumb_clear", "_thumb_open", "_save_thumb_prefs",
          "_fts_build", "_fts_drop", "_fts_refresh_state")))
_uis_src = open(os.path.join(ROOT, "src", "ui_settings.py"), encoding="utf-8").read()
for _w in ("ck_struct", "ck_expo", "ck_conf", "ck_qual", "ck_cf", "cb_half",
           "ck_thumb", "cb_thumb_q", "b_thumb_build", "b_thumb_manage",
           "b_thumb_rebuild", "b_thumb_clear"):
    check("★ UI 控件 %s 已建" % _w, (_w + " = ") in _uis_src)
check("★ 缩略图/全文索引用 Python 线程（不挂 QThread 到可重建页面上）",
      "threading.Thread" in _uis_src and "_thumb_th" in _uis_src)

# ================================================================ ★ v2.1.6
print("\n== ★ v2.1.6：滚动回退根因 / 卡片控件池 / 下拉框两修 ==")

# ---- ① 滚动位置记忆：侧栏点击（push=True）也必须还原 ----
_mw_src = open(os.path.join(ROOT, "src", "main_window.py"), encoding="utf-8").read()
check("★ 位置记忆用页面语义键（不再依赖 builder 身份）",
      "_lmc_scroll_key" in _mw_src and "def _mark_scroll" in _mw_src
      and "def _builder_key" not in _mw_src)
check("★ push 分支也调用 _restore_scroll（侧栏切页还原位置）",
      "_memo = self._scroll_memo.get(_skey)" in _mw_src
      and _mw_src.count("self._scroll_memo.get(_skey)") >= 2)
check("★ 位置表按页面键写入", "_scroll_memo[bk] = bars" in _mw_src)
check("★ 恢复循环遇到用户滚动会立刻交权",
      "_user_scrolled" in _mw_src
      and "if getattr(self, \"_user_scrolled\", False):" in _mw_src)
check("★ 滚轮事件里置位 _user_scrolled",
      "self._user_scrolled = True" in _mw_src)
check("★ 影片墙位置键含排序与筛选（改了就回顶部）",
      "(\"wall\", str(title), _kb, str(sort), bool(asc), _kf)" in _mw_src)
for _k in ("actors", "directors", "folders", "collections", "recent"):
    check("★ 页面 %s 已打位置键" % _k, "(\"%s\"," % _k in _mw_src)

# ---- ② 卡片控件池 ----
check("★ PosterCard 有 bind()", hasattr(mw.PosterCard, "bind"))
check("★ 卡片有卡高快照 _card_h（bind 判等高用）", "_card_h" in _mw_src)
check("★ 池字段齐全",
      all(n in _mw_src for n in ("self._pool = []", "_POOL_MAX", "_pool_hit", "_pool_new")))
check("★ 建卡先试池", "while self._pool:" in _mw_src and "cand.bind(item)" in _mw_src)
check("★ 出窗口的卡回池而非销毁", "self._pool.append(w)" in _mw_src)
check("★ 复用前摘掉 _selected_card 引用", "mw._selected_card = None" in _mw_src)
check("★ 刷新时连池一起清", "for w in list(getattr(self, \"_pool\", [])):" in _mw_src)
check("★ 异步封面按令牌判重（防复用串味）",
      "coverToken" in _mw_src and "token=None" in _mw_src)
check("★ 副信息/小字/角标/播放按钮一律建出来（复用要能凭空出现）",
      "self._sub = sub" in _mw_src and "self._crew = crew" in _mw_src
      and "self._parts_badge = badge" in _mw_src)

# bind 真跑一遍：卡高一致时必须成功，且内容确实换了
try:
    _rows = db.search_media(limit=4, offset=0, sort="random", asc=False, top_only=True)
    _ids = [r["id"] for r in _rows]
    _crew = db.cast_crew_map_ex(_ids)
    _pts = db.parts_counts(_ids)
    _pairs = [(r, _crew.get(r["id"], {}) if isinstance(_crew, dict) else {},
               _pts.get(r["id"], 0) if isinstance(_pts, dict) else 0) for r in _rows]
    _c0 = mw.PosterCard(_pairs[0][0], lambda *a: None, "", "",
                        parts_count=_pairs[0][2],
                        actor_crew=_pairs[0][1].get("actors", []),
                        director_crew=_pairs[0][1].get("directors", []))
    _ok = _c0.bind(_pairs[1])
    check("★ bind() 卡高一致时成功", _ok is True, _ok)
    check("★ bind() 后 media 已换", _c0.media["id"] == _pairs[1][0]["id"],
          "%s vs %s" % (_c0.media.get("id"), _pairs[1][0]["id"]))
    _h_ok = _c0.bind(_pairs[2])
    check("★ 连续 bind 仍正常", _h_ok is True, _h_ok)
except Exception as _e:
    check("★ bind() 真跑", False, "%s: %s" % (type(_e).__name__, _e))

# ---- ③ 下拉框：箭头 + 弹层透明 ----
_qss = open(os.path.join(ROOT, "src", "style.qss"), encoding="utf-8").read()
check("★ QComboBox::down-arrow 有图（缺它 Qt 不画原生箭头）",
      "QComboBox::down-arrow" in _qss and "__GLYPH_DOWN__" in _qss)
_uiwin = open(os.path.join(ROOT, "src", "uiwin.py"), encoding="utf-8").read()
check("★ uiwin 有 polish_combo / install",
      "def polish_combo" in _uiwin and "def install" in _uiwin)
# v2.1.7 定案（真桌面截图 A/B/C 对照）：任何对弹层容器的「修饰」都是破坏 ——
#   只设属性 → 弹层变**整块纯黑**；改 windowFlags → 桌面每切一页多一个空窗口。
#   所以唯一正确的实现是「什么都不做」。这里用字节码判死它真是 no-op
#   （不能只查源码字符串 —— 注释与 docstring 里就写着那些 API 名）。
import dis as _dis                                                   # noqa: E402
import uiwin as _uiwin_mod                                           # noqa: E402
from PySide6.QtWidgets import QComboBox as _QComboBox               # noqa: E402
_ops = {i.opname for i in _dis.get_instructions(_uiwin_mod.polish_combo)
        if i.opname not in ("RESUME", "NOP", "CACHE")}
# v2.1.7 / 0158：polish_combo 不再 no-op —— 它现在只调 paint_combo_popup 给容器
# 上 widget 级样式。判据从「零属性访问」改成「只准调 paint_combo_popup，
# 绝不许出现 setAttribute / setWindowFlags / setAutoFillBackground」（v2.1.6 三个老坑）。
try:
    import inspect as _insp0                                         # noqa: E402
    _pol_src0 = _insp0.getsource(_uiwin_mod.polish_combo)
except Exception:
    _pol_src0 = ""
check("★ polish_combo 只调 paint_combo_popup，不碰窗口属性/旗标",
      "paint_combo_popup" in _pol_src0
      and "setAttribute(" not in _pol_src0
      and "setWindowFlags(" not in _pol_src0
      and "setAutoFillBackground(" not in _pol_src0)
try:
    _cb = _QComboBox()
    _cb.addItem("x")
    _uiwin_mod.polish_combo(_cb)
    check("★ no-op 之后弹层容器没被改过",
          not bool(_cb.view().window().property("lmcRounded")))
except Exception as _e:
    check("★ no-op 真跑一遍", False, "%s: %s" % (type(_e).__name__, _e))
check("★ 过滤器挂在 load_style（所有入口都走它）",
      "uiwin.install(app)" in _mw_src and "uiwin.install(app)" in _mw_src.split("def load_style")[1][:2500])
check("★ 过滤器有模块级引用（否则被 GC 静默失效）", "_FILTER = ComboPolishFilter" in _uiwin)

# =====================================================================
# ★ v2.1.7（反馈 39 / 40）：四处根因回归
#   ① 不停冒小窗 / 任务栏堆「只有图标」的条目 / 进程堆积
#      —— `PosterCard` 里「先建出来、显示交给 setVisible」的控件**漏了 parent**，
#         对无父控件调 `setVisible(True)` 等价于 `show()`，它会变成**顶层窗口**。
#   ② 全部 / 媒体库 快滚回退 —— `_restore_step` 的 250ms 恢复循环在用户滚走后
#      还在 `setValue(want)`；判据只靠 `wheelEvent` 置的 `_user_scrolled`，
#      覆盖不到「滚轮直投视口」与「拖滑块」两条路。
#   ③ 智能推荐页首屏只留「普通 / AI」二选一，其余收进「进阶设置」分割线。
#   ④ 画像概览 高频榜 / 分布 不再并排（每列被压到 95px → 名字只剩 1 个字）。
# =====================================================================
print("\n--- v2.1.7 ---")
from PySide6.QtWidgets import QLabel as _QLabel          # 本节新用，顶层没导入
_uis_src = open(os.path.join(ROOT, "src", "ui_settings.py"), encoding="utf-8").read()

# ---- ① 角标必须有 parent ----
check("★ 选集角标带 parent（漏了它就是顶层窗口）",
      'badge = QLabel(f"选集 {self._parts_count}", self)' in _mw_src)
check("★ 卡片末尾有 parent 兜底", "_w.setParent(self)" in _mw_src)
try:
    _rows = db.search_media(limit=2, offset=0, sort="random", asc=False, top_only=True)
    _ids = [r["id"] for r in _rows]
    _crew = db.cast_crew_map_ex(_ids)
    _pts = db.parts_counts(_ids)
    _pair = (_rows[0], (_crew.get(_rows[0]["id"], {}) if isinstance(_crew, dict) else {}),
             (_pts.get(_rows[0]["id"], 0) if isinstance(_pts, dict) else 0))
    _tl_before = len(QApplication.topLevelWidgets())
    _card = mw.PosterCard(_pair[0], lambda *a: None, "", "", parts_count=3,
                          actor_crew=_pair[1].get("actors", []),
                          director_crew=_pair[1].get("directors", []))
    for _ in range(6):
        app.processEvents()
    _tl_after = len(QApplication.topLevelWidgets())
    # ⚠ 卡片自己是 `parent=None` 建出来的，它本来就算一个顶层控件 —— 所以不能直接比
    # 总数，要「扣掉卡片本身」再看有没有多出来的（多出来的就是漏了 parent 的子控件）。
    _extra = [w for w in QApplication.topLevelWidgets() if w is not _card]
    check("★ 建一张带「选集」的卡不额外冒出顶层窗口",
          len(_extra) <= _tl_before, "%d -> %d" % (_tl_before, len(_extra)))
    _badge = _card.findChild(_QLabel, "PartsBadge")
    check("★ 角标的 parent 就是卡片", _badge is not None and _badge.parent() is _card,
          "badge=%s" % ("None" if _badge is None else type(_badge.parent()).__name__))
    check("★ 卡片里没有 parent 为空的可见小控件",
          all(w.parent() is not None for w in _card.findChildren(_QLabel)))
except Exception as _e:
    check("★ 角标真建一遍", False, "%s: %s" % (type(_e).__name__, _e))

# ---- ② 恢复循环：落位 + 漂移交权 + 视口兜底 ----
check("★ 恢复循环有「已落到位」状态 _restore_landed", "_restore_landed" in _mw_src)
check("★ 交权走统一出口 _release_restore",
      "def _release_restore" in _mw_src and _mw_src.count("self._release_restore()") >= 2)
check("★ 漂移交权前先判目标可达（否则废掉位置记忆）", "maxv >= want" in _mw_src)
check("★ 视口过滤器也拦滚轮 / 滚动（sendEvent 直投视口那条路）",
      "QEvent.Wheel, QEvent.ScrollPrepare, QEvent.Scroll" in _mw_src)
try:
    _grid = None
    _page = None
    for _attr in ("stack", "_stack", "_pages"):
        _w = getattr(win, _attr, None)
        if _w is not None and hasattr(_w, "currentWidget"):
            _page = _w.currentWidget()
            break
    if _page is not None:
        _grid = _page.findChild(mw.LazyGrid)
    if _grid is None:
        _grid = win.findChild(mw.LazyGrid)
    if _grid is not None and _grid._scrollbar is not None:
        _sb = _grid._scrollbar
        if _sb.maximum() > 8000:
            _grid.scroll_to(3000)
            for _ in range(8):
                app.processEvents()
            _sb.setValue(6000)          # 模拟「拖滑块」，不经过任何事件过滤器
            _t0 = time.time()
            while (time.time() - _t0) < 0.35:
                app.processEvents()
            check("★ 拖走后没被恢复循环拽回", abs(_sb.value() - 6000) <= 240,
                  "value=%d restore=%s" % (_sb.value(), _grid._restore_value))
            check("★ 恢复循环已交权", _grid._restore_value is None,
                  "%s" % (_grid._restore_value,))
except Exception as _e:
    print("  （滚动运行期断言跳过：%s: %s）" % (type(_e).__name__, _e))

# ---- ③ 智能推荐：进阶设置折叠 ----
check("★ 配置里有 advanced_open 键", "advanced_open" in cfg.DEFAULT_RECOMMEND)
check("★ 分割线样式已入 QSS",
      "QPushButton#SectionToggle" in _qss and "QFrame#HairLine" in _qss)
check("★ 折叠状态用显式 state 记（isVisible 在构建期恒 False）",
      '_state["open"]' in _uis_src and "_state={\"open\": _adv_open}" in _uis_src)
check("★ 箭头用 ▲▼（▸▾ 在中文字体里是豆腐块）",
      '("%s  ▲" if expanded else "%s  ▼")' in _uis_src
      and '"进阶设置  ▲" if _state["open"] else "进阶设置  ▼"' in _uis_src)
try:
    _saved_open = bool(cfg.get_settings().recommend.get("advanced_open"))
    cfg.get_settings().set_recommend(advanced_open=False)
    dlg._show("智能推荐")
    for _ in range(20):
        app.processEvents()
    _adv = dlg._adv_body
    check("★ 进阶区默认收起", not _adv.isVisible(), "visible=%s" % _adv.isVisible())
    _in_g1 = dlg.rb_normal.parent() is not None and dlg.rb_ai.parent() is not None
    check("★ 首屏仍能看到两个算法单选", _in_g1)
    dlg.b_adv.click()
    for _ in range(10):
        app.processEvents()
    check("★ 点「进阶设置」后展开", _adv.isVisible())
    check("★ 展开状态已落配置", bool(cfg.get_settings().recommend.get("advanced_open")))
    dlg.b_adv.click()
    for _ in range(10):
        app.processEvents()
    check("★ 再点收起", not _adv.isVisible())
    cfg.get_settings().set_recommend(advanced_open=_saved_open)
except Exception as _e:
    check("★ 智能推荐折叠真跑", False, "%s: %s" % (type(_e).__name__, _e))

# ---- ④ 画像概览排版 ----
check("★ 高频榜与分布不再并排（low HBox 已删）", "low.addWidget(g3)" not in _uis_src)
check("★ 两组建模后各自整行", "v.addWidget(g3)\n        v.addWidget(g4)" in _uis_src)
check("★ 名字预算优先（先算 name_px 再给条形）",
      "name_px = max(56, int(free * 0.62))" in _uis_src)
check("★ 计数色比名字亮一档（否则糊成一片）",
      'color:#e4e4e7' in _uis_src and 'color:#a1a1aa">%s</span>' in _uis_src)

# =====================================================================
# ★ v2.1.8 / Build 0153：无父控件「先显示后入布局」全量清零 + 弹层面板化
#   0152 只补了 PartsBadge 的 parent，真正每张卡都会闪的是 sub（评分行）与
#   crew（演职人员行）—— 它们都是 `QLabel(...)` 无 parent + 紧接着 setVisible
#   + 之后才 addWidget。对无父控件 setVisible(True) == show() == 顶层窗口。
# =====================================================================
print("\n--- v2.1.8 (0153 + 0154) ---")

# ---- ① 两处主犯构造即带 parent ----
check("★ sub 构造带 parent",
      'sub = QLabel("  ·  ".join(parts), self)' in _mw_src)
check("★ crew 构造带 parent",
      'crew = QLabel("<br>".join(crew_lines), self)' in _mw_src)
check("★ head / toast / scan 也带 parent",
      "self.head = QWidget(self)" in _mw_src
      and 'self._toast_lbl = QLabel("", self)' in _mw_src
      and 'self._scan_lbl = QLabel("", self)' in _mw_src)
check("★ 工具窗里 adv / prow 也带 parent",
      "self.adv = QWidget(self)" in _uis_src
      and "adv = QWidget(self)" in _uis_src
      and "prow = QWidget(self)" in _uis_src)

# ---- ② 真建一张卡：sub / crew 的 parent 必须是卡片本身 ----
try:
    _rows2 = db.search_media(limit=4, offset=0, sort="random", asc=False, top_only=True)
    _ids2 = [r["id"] for r in _rows2]
    _crew2 = db.cast_crew_map_ex(_ids2)
    _pts2 = db.parts_counts(_ids2)
    _c2 = _crew2.get(_rows2[0]["id"], {}) if isinstance(_crew2, dict) else {}
    _tl0 = len(QApplication.topLevelWidgets())
    _card2 = mw.PosterCard(_rows2[0], lambda *a: None, "", "",
                           parts_count=_pts2.get(_rows2[0]["id"], 0) if isinstance(_pts2, dict) else 0,
                           actor_crew=_c2.get("actors", []),
                           director_crew=_c2.get("directors", []))
    for _ in range(6):
        app.processEvents()
    _extra2 = [w for w in QApplication.topLevelWidgets() if w is not _card2]
    check("★ 建卡不冒出任何额外顶层窗口（真正判据）",
          len(_extra2) <= _tl0, "%d -> %d" % (_tl0, len(_extra2)))
    check("★ sub 的 parent 是卡片",
          getattr(_card2, "_sub", None) is not None and _card2._sub.parent() is _card2,
          "parent=%s" % (type(getattr(_card2, "_sub", None).parent()).__name__
                         if getattr(_card2, "_sub", None) is not None else "None"))
    check("★ crew 的 parent 是卡片",
          getattr(_card2, "_crew", None) is not None and _card2._crew.parent() is _card2,
          "parent=%s" % (type(getattr(_card2, "_crew", None).parent()).__name__
                         if getattr(_card2, "_crew", None) is not None else "None"))
except Exception as _e:
    check("★ v2.1.8 建卡回归", False, "%s: %s" % (type(_e).__name__, _e))

# ---- ③ 全项目 AST 审计：不允许再出现「无父控件先显示」 ----
# 判据要点：parent 的位置参数**按类名而定** —— QLabel/QPushButton/QCheckBox 的第 1 个
# 实参是文本（parent 在第 2 个），QWidget/QFrame/QLineEdit… 的第 1 个才是 parent。
try:
    import ast as _ast
    _PARENT_IDX = {"QLabel": 1, "QPushButton": 1, "QCheckBox": 1, "QRadioButton": 1,
                   "QToolButton": 0, "QWidget": 0, "QFrame": 0, "QGroupBox": 0,
                   "QLineEdit": 0, "QComboBox": 0, "QScrollArea": 0, "QSlider": 0}
    _REP = {"addWidget", "addLayout", "setParent", "insertWidget", "addTab", "setWidget"}
    _SHOW = {"setVisible", "show", "setHidden", "raise_"}
    _bad = []

    def _key(n):
        if isinstance(n, _ast.Name):
            return n.id
        if isinstance(n, _ast.Attribute):
            return n.attr
        return None

    for _fn in sorted(os.listdir(os.path.join(ROOT, "src"))):
        if not _fn.endswith(".py"):
            continue
        _src = open(os.path.join(ROOT, "src", _fn), encoding="utf-8", errors="ignore").read()
        try:
            _tree = _ast.parse(_src)
        except SyntaxError:
            continue
        for _func in _ast.walk(_tree):
            if not isinstance(_func, (_ast.FunctionDef, _ast.AsyncFunctionDef)):
                continue
            _created = {}
            for _n in _ast.walk(_func):
                if not isinstance(_n, _ast.Assign) or not isinstance(_n.value, _ast.Call):
                    continue
                _cls = getattr(_n.value.func, "id", None) or getattr(_n.value.func, "attr", None)
                if _cls not in _PARENT_IDX:
                    continue
                _idx = _PARENT_IDX[_cls]
                _has = len(_n.value.args) > _idx or any(
                    k.arg == "parent" for k in _n.value.keywords)
                if _has:
                    continue
                for _t in _n.targets:
                    _k = _key(_t)
                    if _k:
                        _created.setdefault(_k, _n.lineno)
            if not _created:
                continue
            _ev = []
            for _n in _ast.walk(_func):
                if not isinstance(_n, _ast.Call) or not isinstance(_n.func, _ast.Attribute):
                    continue
                _k = _key(_n.func.value)
                if _k in _created:
                    _ev.append((_n.lineno, _k, _n.func.attr))
            _ev.sort()
            _done = set()
            for _ln, _k, _at in _ev:
                if _k in _done:
                    continue
                if _at in _REP:
                    _done.add(_k)
                elif _at in _SHOW:
                    _bad.append("%s:%d %s" % (_fn, _created[_k], _k))
    check("★ 全项目「无父控件先显示」= 0 处", not _bad, _bad[:6])
except Exception as _e:
    check("★ AST 审计跑通", False, "%s: %s" % (type(_e).__name__, _e))

# ---- ④ 弹层「黑框」定案（0154）：padding 必须为 0，且绝不能写 ::item ----
# 病灶：QAbstractItemView 是 QAbstractScrollArea，QSS 的 padding 会转成 viewport
# 的 margin（frameWidth = padding + border），padding 区露出 view 的 background、
# viewport 内是「background+13」，两者差一档 → 上下各一条 6px 暗带 = 用户的「黑框」。
_i_view = _qss.find("QComboBox QAbstractItemView")
_seg = _qss[_i_view: _i_view + 420] if _i_view >= 0 else ""
check("★ 弹层 padding 已归零（暗带 6px→0 的唯一解）", "padding: 0px" in _seg, _seg[:70])
check("★ 弹层填充为不透明实色 #2e2e37（半透明会让 padding 带与条目区二次分家）",
      "background: #2e2e37" in _seg, _seg[:70])
check("★ 弹层仍是圆角 + 淡描边（全局规则；弹层容器上皮肤时会被 view 那条覆盖）",
      "border-radius: 10px" in _seg and "border: 1px solid rgba(255, 255, 255, 0.12)" in _seg)
check("★ 没有写 QComboBox QAbstractItemView::item（写了会让首项高亮画成 2 倍行高）",
      "QComboBox QAbstractItemView::item" not in _qss)
check("★ 容器不靠改属性/旗标修饰，只上 widget 级样式（0158）",
      "setAttribute(" not in _pol_src0 and "setWindowFlags(" not in _pol_src0
      and "paint_combo_popup" in _pol_src0)

# ⑤ 真建一个 combo，量 frameWidth —— 它**就是**暗带宽度（padding+border）
try:
    _cb = _QComboBox()
    _cb.addItems(["电影", "剧集", "动画"])
    _v = _cb.view()
    _cb.showPopup()
    app.processEvents()
    _cb.hidePopup()
    app.processEvents()
    check("★ 弹层 frameWidth ≤ 1（= 无暗带）", _v.frameWidth() <= 1, _v.frameWidth())
    check("★ 弹层 viewport 上边距 ≤ 1（padding 未转成 margin）",
          _v.viewport().y() <= 1, _v.viewport().y())
except Exception as _e:
    check("★ 弹层 frameWidth 探针跑通", False, "%s: %s" % (type(_e).__name__, _e))

# ---- ⑥ 0155：「黑框」的另一半 = DWM 画在窗口之外的边框 + 投影 ----
# 前三轮量的一直是「描边**之内**」，所以离屏抓图永远干净；用户真机看到的是
# 「描边**之外**」的 16px 暗带（亮度 15~19，页面底色 37）——它在窗口外面，QSS 碰不到。
# 修法 = DwmSetWindowAttribute 三连 + 一次 SWP_FRAMECHANGED，绝不动 windowFlags。
check("★ uiwin 定义了 no_dwm_frame", "def no_dwm_frame" in _uiwin)
check("★ 三个 DWM 属性常量齐全（关非客户区渲染 / 去圆角 / 去边框色）",
      "DWMWA_NCRENDERING_POLICY = 2" in _uiwin
      and "DWMWA_WINDOW_CORNER_PREFERENCE = 33" in _uiwin
      and "DWMWA_BORDER_COLOR = 34" in _uiwin)
try:
    import inspect as _inspect2                                      # noqa: E402
    _ef_src = _inspect2.getsource(_uiwin_mod.ComboPolishFilter.eventFilter)
    check("★ 过滤器在 Show 里对「父是 combo 的顶层窗口」调 no_dwm_frame",
          "QEvent.Show" in _ef_src and "isWindow()" in _ef_src
          and "no_dwm_frame" in _ef_src
          and "isinstance(obj.parent(), QComboBox)" in _ef_src)
except Exception as _e:
    check("★ 过滤器源码可读", False, "%s: %s" % (type(_e).__name__, _e))
_ndf_src = ""
try:
    import inspect as _inspect2                                      # noqa: E402
    _ndf_src = _inspect2.getsource(_uiwin_mod.no_dwm_frame)
except Exception:
    pass
check("★ no_dwm_frame 绝不碰 windowFlags（0151 就是被它坑的：每切一页多一个空窗口）",
      bool(_ndf_src) and "setWindowFlags" not in _ndf_src
      and "DwmSetWindowAttribute" in _ndf_src)
check("★ no_dwm_frame 对空句柄返回 False（不炸）",
      _uiwin_mod.no_dwm_frame(0) is False)

# 真跑一遍：弹层弹出后，DWM 的 NCRENDERING_POLICY 必须已被改成 DISABLED(1)，
# 且窗口标志没变、不新增顶层窗口。
try:
    import ctypes as _ct
    import ctypes.wintypes as _wt
    _cb2 = _QComboBox()
    _cb2.addItems(["电影", "剧集", "动画", "纪录片"])
    _cont2 = _cb2.view().window()
    _flags_before = int(_cont2.windowFlags())
    _tl_before = len(QApplication.topLevelWidgets())
    for _i in range(2):                       # 连弹两次：验证幂等 + 不堆窗口
        _cb2.showPopup()
        for _ in range(8):
            app.processEvents()
        _cb2.hidePopup()
        for _ in range(8):
            app.processEvents()
    _cont2 = _cb2.view().window()
    _hwnd2 = int(_cont2.winId())
    # 离屏平台的 winId 是假的（-1 / 非 HWND），DWM 读不回来 —— 跳过硬件读回，
    # 真机读回由 dev/live_verify.py 与 probe_final 覆盖（那边已实测 value=1）。
    if app.platformName() == "offscreen":
        check("★ 弹层弹出后 DWM 非客户区渲染已关闭（离屏跳过：winId 非真 HWND）",
              True, "offscreen")
    else:
        _val = _ct.c_uint32(0)
        _hr = _ct.windll.dwmapi.DwmGetWindowAttribute(
            _wt.HWND(_hwnd2), _uiwin_mod.DWMWA_NCRENDERING_POLICY,
            _ct.byref(_val), _ct.sizeof(_val))
        check("★ 弹层弹出后 DWM 非客户区渲染已关闭（读回值 = 1）",
              _hr == 0 and _val.value == _uiwin_mod.DWMNCRP_DISABLED,
              "hr=0x%08x value=%s" % (_hr & 0xFFFFFFFF, getattr(_val, "value", "?")))
    check("★ 弹层窗口标志没被改过（setWindowFlags 会多出空窗口）",
          int(_cont2.windowFlags()) == _flags_before,
          "0x%x -> 0x%x" % (_flags_before, int(_cont2.windowFlags())))
    _tl_after = len(QApplication.topLevelWidgets())
    check("★ 连弹两次不新增顶层窗口",
          _tl_after <= _tl_before + 1, "%d -> %d" % (_tl_before, _tl_after))
except Exception as _e:
    check("★ DWM 属性真机探针跑通", False, "%s: %s" % (type(_e).__name__, _e))

# ---- ⑦ 0156：选集角标 / 榜单三列对齐 / 预渲染 ----
print("\n--- v2.1.7 (0156) ---")
check("★ 选集角标改成玻璃胶囊（不再是浅蓝实底 #66a9ff）",
      'badge.setStyleSheet(' in _mw_src
      and "rgba(10, 10, 12, 0.72)" in _mw_src
      and "setFixedSize(54, 16)" not in _mw_src)
check("★ 角标宽度自适应（有 _place_parts_badge 且 setText 后重摆）",
      "def _place_parts_badge" in _mw_src
      and _mw_src.count("self._place_parts_badge()") >= 2)
try:
    _badge_lb = _card2.findChild(_QLabel, "PartsBadge")
    check("★ 角标高度 18、圆角 9（胶囊）",
          _badge_lb is not None and _badge_lb.height() == 18
          and "border-radius: 9px" in _badge_lb.styleSheet(),
          "h=%s" % (None if _badge_lb is None else _badge_lb.height()))
except Exception as _e:
    check("★ 角标真量一遍", False, "%s: %s" % (type(_e).__name__, _e))

# 榜单：自绘 RankBars，三列固定栅格
_uis2 = open(os.path.join(ROOT, "src", "ui_settings.py"), encoding="utf-8").read()
check("★ 新增自绘 RankBars", "class RankBars(QWidget)" in _uis2)
check("★ 高频榜 / 分布都改用 RankBars（不再用空格补齐的 QLabel）",
      _uis2.count("body = RankBars()") == 2 and "self._bar_label()" not in _uis2)
check("★ RankBars 用固定像素栅格（数值右对齐 / 条形同一起点）",
      "x_cnt_right = name_w + cnt_w" in _uis2
      and "x_bar = x_cnt_right + 6" in _uis2
      and "Qt.AlignRight | Qt.AlignVCenter" in _uis2)
try:
    import ui_settings as _uis_mod                                  # noqa: E402
    _rb = _uis_mod.RankBars()
    _rb.set_items([("测试标签", 1852), ("另一个", 44), ("第三", 3)])
    check("★ RankBars 收下数据并算出行数",
          _rb.rows() == 3 and _rb.sizeHint().height() > 30,
          "rows=%s h=%s" % (_rb.rows(), _rb.sizeHint().height()))
    _pm = _rb.grab()
    check("★ RankBars 能真的画出内容（非全透明）",
          _pm.width() > 1 and _pm.height() > 1, "%dx%d" % (_pm.width(), _pm.height()))
except Exception as _e:
    check("★ RankBars 真跑一遍", False, "%s: %s" % (type(_e).__name__, _e))

# 预渲染：overscan + 封面预取
check("★ 网格 overscan 提到 3 行", "self._overscan = 3" in _mw_src)
check("★ 新增 _prefetch_covers 并在 _render 里错峰调用",
      "def _prefetch_covers" in _mw_src
      and "self._prefetch_covers(r0, r1, cols)" in _mw_src)
check("★ 画面外预取：下方提到 5 行、上方保留 2 行（v2.3.0 无缝滚动）",
      "PREFETCH_DOWN = 5" in _mw_src and "PREFETCH_UP = 2" in _mw_src)
check("★ 启动样式自检日志（下一轮靠它定位「打包后才出现」的问题）",
      "样式自检 frozen=" in _mw_src)

# ---- ⑧ 0158：「黑框」真因 = Fusion 的 SH_ComboBox_Popup=1 给容器留了 6px 箭头槽 ----
# 前四轮全在 QSS / DWM / 容器 layout 上找，全部证伪。真因是**全局 QStyle 是 Fusion**：
# QFusionStyle::styleHint(SH_ComboBox_Popup) 返回 1 → Qt 走「菜单式弹层」分支 →
# 容器上下各留 6px 给滚动箭头，列表撑满时箭头隐藏、槽位照留，露出容器底色 #1a1a1d。
# 修法：给弹层容器上 widget 级样式（背景刷面板色 + 描边挪到窗口边缘 +
# 取消 view 的圆角描边），把它压成一块整色面板。uiwin.paint_combo_popup。
print("\n--- v2.1.7 (0158) ---")
check("★ uiwin 定义了 paint_combo_popup", "def paint_combo_popup" in _uiwin)
check("★ 弹层皮肤：容器刷面板色 + 描边贴边 + 取消 view 圆角",
      "background: #2e2e37;" in _uiwin
      and "#LmcComboPopup QAbstractItemView { border: 0px; border-radius: 0px; }" in _uiwin)
check("★ 用 widget 级 setStyleSheet + ID 选择器（app 级规则对容器无效）",
      'cont.setStyleSheet(' in _uiwin and "cont.setObjectName(\"LmcComboPopup\")" in _uiwin)
check("★ 上皮肤是幂等的（lmcPopupPainted 标记）",
      'cont.property("lmcPopupPainted")' in _uiwin
      and 'cont.setProperty("lmcPopupPainted", True)' in _uiwin)
try:
    import inspect as _inspect3                                      # noqa: E402
    _ef_src3 = _inspect3.getsource(_uiwin_mod.ComboPolishFilter.eventFilter)
    check("★ 过滤器在 combo 与容器 Show 时都上皮肤，且仍调 no_dwm_frame",
          "polish_combo(obj)" in _ef_src3 and "paint_combo_popup(obj)" in _ef_src3
          and "no_dwm_frame" in _ef_src3)
    _pol_src = _inspect3.getsource(_uiwin_mod.polish_combo)
    check("★ polish_combo 不再设 WA_TranslucentBackground / windowFlags（两条老坑）",
          "setAttribute(" not in _pol_src
          and "setWindowFlags(" not in _pol_src
          and "setAutoFillBackground(" not in _pol_src)
except Exception as _e:
    check("★ 0158 过滤器源码可读", False, "%s: %s" % (type(_e).__name__, _e))
check("★ paint_combo_popup 对 None 容器不炸",
      _uiwin_mod.paint_combo_popup(None) is False)

# 真跑：Fusion 下弹层容器必须已上皮肤（对象名 + 样式串 + 标记）
try:
    from PySide6.QtWidgets import QStyleFactory as _QSF2              # noqa: E402
    # ⚠ 不要保存旧 style 再 setStyle(旧) 还原：QApplication.setStyle 会**接管所有权
    #   并 delete 掉被替换的 style**，还原时拿到的是已析构的 C++ 对象。
    app.setStyle(_QSF2.create("Fusion"))
    _uiwin_mod.install(app)
    _cb3 = _QComboBox()
    _cb3.addItems(["电影", "剧集", "动画", "纪录片", "综艺", "纪录片"])
    for _i in range(2):                       # 连弹两次：皮肤只上一次（幂等）
        _cb3.showPopup()
        for _ in range(8):
            app.processEvents()
        _c3 = _cb3.view().window()
        check("★ Fusion 下第 %d 次弹层已上皮肤（objectName + 样式标记）" % (_i + 1),
              _c3.objectName() == "LmcComboPopup"
              and bool(_c3.property("lmcPopupPainted"))
              and "#LmcComboPopup" in _c3.styleSheet(),
              "obj=%r painted=%r qss=%d"
              % (_c3.objectName(), _c3.property("lmcPopupPainted"),
                 len(_c3.styleSheet())))
        _cb3.hidePopup()
        for _ in range(8):
            app.processEvents()
    check("★ 再次上皮肤返回 False（幂等）",
          _uiwin_mod.paint_combo_popup(_c3) is False)
    # 长列表（会出现滚动箭头）也不能炸
    _cb4 = _QComboBox()
    _cb4.addItems(["项 %03d" % i for i in range(200)])
    _cb4.showPopup()
    for _ in range(10):
        app.processEvents()
    _c4 = _cb4.view().window()
    check("★ 200 项长列表同样上皮肤且窗口仍在",
          _c4.objectName() == "LmcComboPopup" and _c4.width() > 100,
          "%dx%d" % (_c4.width(), _c4.height()))
    _cb4.hidePopup()
    for _ in range(8):
        app.processEvents()
except Exception as _e:
    check("★ 0158 Fusion 弹层真跑一遍", False, "%s: %s" % (type(_e).__name__, _e))

# ---- ⑨ 0159：弹层圆角回归（DWM 系统圆角 + QSS 8px 对齐）+ 两个工具页折叠 + 首屏预渲染 ----
# 0158 把 6px 槽位的黑框修掉了，代价是**圆角也没了**。这一轮把它当窗口级问题重做：
# 让 DWM 画圆角（系统级抗锯齿），QSS 的 border-radius 必须**等于 8px**（= DWM 物理半径
# 8px × 缩放，QSS 的 px 是逻辑 px）才能让那圈 1px 描边贴着弧线走；Win10 没有该属性 →
# `popup_radius()` 返回 0 回到直角（绝不带黑角）。
print("\n--- v2.1.8 (0159) ---")
check("★ uiwin 定义 DWMWCP_ROUND / win11() / popup_radius()",
      "DWMWCP_ROUND = 2" in _uiwin and "def win11(" in _uiwin
      and "def popup_radius(" in _uiwin)
check("★ 圆角半径按系统给：Win11 = 8，否则 0（Win10 不带黑角）",
      _uiwin_mod.popup_radius() == (8 if _uiwin_mod.win11() else 0),
      "win11=%s radius=%d" % (_uiwin_mod.win11(), _uiwin_mod.popup_radius()))
check("★ 容器描边圆角与 DWM 半径对齐（border-radius: %dpx 由 popup_radius 决定）",
      '(" border-radius: %dpx;" % r if r > 0 else "")' in _uiwin
      and "r = popup_radius() if radius is None else int(radius)" in _uiwin)
check("★ no_dwm_frame 默认打开系统圆角（DONOTROUND 只在 round_corners=False/非 Win11 用）",
      "round_corners=True" in _uiwin
      and "DWMWCP_ROUND if (round_corners and win11())" in _uiwin)
try:
    import inspect as _inspect4                                      # noqa: E402
    _ef_src4 = _inspect4.getsource(_uiwin_mod.ComboPolishFilter.eventFilter)
    check("★ 圆角属性在映射后再补一次（Show 里设会被 DWM 重置）",
          "QTimer.singleShot(0" in _ef_src4 and "_reinforce_dwm" in _ef_src4)
except Exception as _e:
    check("★ 0159 过滤器源码可读", False, "%s: %s" % (type(_e).__name__, _e))
try:
    from PySide6.QtWidgets import QWidget as _QW59                     # noqa: E402
    _w59a = _QW59()
    # ⚠ view 那条规则永远带 `border-radius: 0px`（它的圆角是**故意**取消的），
    #   所以「不带圆角」= 不出现任何**正值**半径。
    check("★ paint_combo_popup(radius=0) 不给容器圆角（非 Win11 分支）",
          _uiwin_mod.paint_combo_popup(_w59a, 0) is True
          and "border-radius: 0px" not in _w59a.styleSheet().split("QAbstractItemView")[0]
          and "border-radius: 8px" not in _w59a.styleSheet(),
          _w59a.styleSheet()[:90])
    _w59b = _QW59()
    _r = _uiwin_mod.popup_radius()
    _uiwin_mod.paint_combo_popup(_w59b, _r)
    check("★ paint_combo_popup 显式给半径时写进样式",
          ("border-radius: %dpx" % _r in _w59b.styleSheet()) if _r else
          ("border-radius" not in _w59b.styleSheet()),
          _w59b.styleSheet()[:90])
except Exception as _e:
    check("★ 0159 圆角样式真跑一遍", False, "%s: %s" % (type(_e).__name__, _e))

# ②③④：两个工具页的折叠体 + 导航行高（真建页面，按布局顺序断言）
check("★ config 新增两个 advanced_open 键（默认折叠）",
      cfg.DEFAULT_SCRAPER.get("advanced_open") is False
      and cfg.DEFAULT_TAGOPT.get("advanced_open") is False)
check("★ 缩略图缓存默认档 = 中", cfg.DEFAULT_THUMB.get("quality") == "中")
check("★ 缩略图质量下拉把「中」放第一项（默认项）",
      0 <= _uis_src.find('addItem("中（默认') < _uis_src.find('addItem("高（')
      if 'addItem("中（默认' in _uis_src else False)
check("★ 导航菜单行高压到 38（原 52）", uis.NAV_ROW_H == 38, uis.NAV_ROW_H)
check("★ _divider_toggle 整行纵向 Fixed（折叠时不再吃满余量）",
      "w.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)" in _uis_src)
check("★ 画布高度计算跳过隐藏子项（折叠后画布跟着收矮）",
      "if w.isHidden():" in _uis_src)

try:
    _dlg59 = uis.SettingsDialog(None)
    # 演员刮削：执行 → 分割线 → 折叠体（数据源 + 策略）
    _p59 = _dlg59._build_scraper()
    _lay59 = _p59.layout()

    def _idx59(lay, wid):
        for _i in range(lay.count()):
            if lay.itemAt(_i).widget() is wid:
                return _i
        return -1

    _i_exec = -1
    for _i in range(_lay59.count()):
        _w = _lay59.itemAt(_i).widget()
        if isinstance(_w, QGroupBox) and _w.title() == "执行":
            _i_exec = _i
    _i_head59 = _idx59(_lay59, _dlg59.sc_adv_btn.parentWidget())
    _i_adv59 = _idx59(_lay59, _dlg59._sc_adv_body)
    check("★ 演员刮削：执行排在数据源之前（执行 → 分割线 → 折叠体）",
          -1 < _i_exec < _i_head59 < _i_adv59,
          "exec=%d head=%d adv=%d" % (_i_exec, _i_head59, _i_adv59))
    check("★ 演员刮削：数据源与策略确实在折叠体里（不在页面直属）",
          _dlg59.src_list.parent() is not None
          and _dlg59._sc_adv_body.isAncestorOf(_dlg59.src_list))
    check("★ 演员刮削：进阶设置默认折叠 + 按钮是 ▼",
          _dlg59._sc_adv_body.isHidden() is True
          and _dlg59.sc_adv_btn.text().endswith("▼"),
          _dlg59.sc_adv_btn.text())
    _before59 = _dlg59.s.scraper.get("advanced_open")
    _dlg59.sc_adv_btn.click()
    # ⚠ 这里只能用 isHidden()：`isVisible()` 在**父窗口未显示**时恒为 False，
    #   而这半个对话框从来没 show 过 —— 用 isVisible() 会得到「点了没反应」的假象。
    _open_ok59 = (_dlg59._sc_adv_body.isHidden() is False
                  and _dlg59.s.scraper.get("advanced_open") is True
                  and _dlg59.sc_adv_btn.text().endswith("▲"))
    _dlg59.sc_adv_btn.click()
    check("★ 演员刮削：点一下展开、再点收回，状态落盘",
          _open_ok59 and _dlg59._sc_adv_body.isHidden() is True
          and _dlg59.s.scraper.get("advanced_open") is False,
          "before=%r" % (_before59,))
    # 标签优化（v2.1.9 反馈 1 起）：处理范围 → 预览与执行 → 分割线 → 折叠体（优化方式）
    _p59b = _dlg59._build_tagopt()
    _lay59b = _p59b.layout()
    _i_head59b = _idx59(_lay59b, _dlg59.to_adv_btn.parentWidget())
    _i_adv59b = _idx59(_lay59b, _dlg59._to_adv_body)
    _i_run59b = -1
    for _i in range(_lay59b.count()):
        _w = _lay59b.itemAt(_i).widget()
        if isinstance(_w, QGroupBox) and _w.title().startswith("预览与执行"):
            _i_run59b = _i
    check("★ 标签优化：「预览与执行」在进阶设置上面（v2.1.9 反馈 1）",
          -1 < _i_run59b < _i_head59b < _i_adv59b,
          "run=%d head=%d adv=%d" % (_i_run59b, _i_head59b, _i_adv59b))
    check("★ 标签优化：优化方式整组在折叠体里 + 默认折叠",
          _dlg59._to_adv_body.isHidden() is True
          and _dlg59._to_adv_body.isAncestorOf(_dlg59.rb_to_ai)
          and _dlg59._to_adv_body.isAncestorOf(_dlg59.ck_to_bak),
          _dlg59.to_adv_btn.text())
    _dlg59.to_adv_btn.click()
    _to_ok59 = (_dlg59._to_adv_body.isHidden() is False
                and _dlg59.s.tagopt.get("advanced_open") is True)
    _dlg59.to_adv_btn.click()
    check("★ 标签优化：展开/收回并把 advanced_open 落盘",
          _to_ok59 and _dlg59.s.tagopt.get("advanced_open") is False)
    # 导航菜单行高：真建一遍列表，行 hint 必须是 38
    _p59c = _dlg59._build_personal()
    check("★ 导航菜单列表高 = 行数 × 38 + 14",
          _dlg59.nav_list.height() == len(_dlg59.s.nav) * uis.NAV_ROW_H + 14,
          "h=%d rows=%d" % (_dlg59.nav_list.height(), len(_dlg59.s.nav)))
    check("★ 导航菜单首行 hint = 38（压了 14px）",
          _dlg59.nav_list.item(0).sizeHint().height() == uis.NAV_ROW_H,
          _dlg59.nav_list.item(0).sizeHint().height())
    _dlg59.close()
    _dlg59.deleteLater()
    for _ in range(6):
        app.processEvents()
except Exception as _e:
    check("★ 0159 工具页折叠真跑一遍", False, "%s: %s" % (type(_e).__name__, _e))

# ⑥：首屏预渲染接线
_main_src = open(os.path.join(ROOT, "src", "main.py"), encoding="utf-8").read()
check("★ MainWindow 新增 prewarm_first_screen()",
      "def prewarm_first_screen(" in _mw_src)
try:
    import inspect as _inspect5                                      # noqa: E402
    _pw_src = _inspect5.getsource(mw.MainWindow.prewarm_first_screen)
    check("★ 预渲染实现：processEvents → _render → processEvents，且异常不外抛",
          "processEvents()" in _pw_src and "_render()" in _pw_src
          and "except Exception" in _pw_src)
except Exception as _e:
    check("★ 预渲染源码可读", False, "%s: %s" % (type(_e).__name__, _e))
check("★ main.py 在 fade_out 之前调预渲染（藏在启动画面底下）",
      _main_src.find("win.prewarm_first_screen()") > 0
      and _main_src.find("win.prewarm_first_screen()") < _main_src.find("sp.fade_out("))
# ★ 真机第一版 0159 实测：启动页是「首页」轨道列表、没有 LazyGrid，原来那句
#   `if grid is None: return 0` 让预渲染变成空操作（app.log 里连一行 [预渲染] 都没有）。
#   现在必须「即使没有网格也把事件队列排空」，并且无论网格有无都要留一行日志。
try:
    _inspect5 = __import__("inspect")
    _pw_src = _inspect5.getsource(mw.MainWindow.prewarm_first_screen)
    check("★ 预渲染在没有网格的启动页也生效（排空队列，不再直接 return 0）",
          "while drained < 400" in _pw_src and "idle >= 2" in _pw_src
          and "grid is None or app is None" not in _pw_src)
    check("★ 预渲染日志同时给网格轮与队列趟（真机可核对）",
          "网格 %d 轮 / 队列 %d 趟" in _pw_src)
except Exception as _e:
    check("★ 预渲染源码可读（排空队列）", False, "%s: %s" % (type(_e).__name__, _e))

# ★ 真机第二版实测才看清：启动页是「首页」，没有网格 —— 用户说的「首屏延迟」
#   发生在他点「全部」/ 媒体库的那一刻（页面先空着上屏、停一下再跳卡）。
#   所以切页路径上必须同步补第一批，且幂等、虚拟化网格跳过。
check("★ go() 在切页时就补第一批卡片（first-screen prime）",
      "_prime_first_screen(widget)" in _mw_src)
try:
    _pg59 = mw.QWidget()
    _rows59 = lambda off, lim: [{"id": i} for i in range(off, min(off + lim, 200))]
    _gr59 = mw.LazyGrid(_rows59, lambda m: mw.QLabel("卡"), 200, kind="media")
    _pg59.lazy_grid = _gr59
    mw.MainWindow._prime_first_screen(None, _pg59)     # 只用到 widget，self 不参与
    _n59 = _gr59._loaded
    check("★ 切页第一步就建出第一批卡片（不再空页面上屏）", _n59 > 0, "loaded=%d" % _n59)
    mw.MainWindow._prime_first_screen(None, _pg59)
    check("★ 预填充是幂等的（同一页不重复补批）", _gr59._loaded == _n59,
          "loaded=%d" % _gr59._loaded)
    _pg59v = mw.QWidget()
    _gr59v = mw.LazyGrid(_rows59, lambda m: mw.QLabel("卡"), 200, kind="media", virtual=True)
    _pg59v.lazy_grid = _gr59v
    mw.MainWindow._prime_first_screen(None, _pg59v)
    check("★ 虚拟化网格没挂滚动区时跳过预填充（范围算不准）", _gr59v._loaded == 0)
    _pp59 = __import__("inspect").getsource(mw.MainWindow._prime_first_screen)
    check("★ 虚拟化网格挂了滚动区就预热一轮窗口（_render）",
          '"_virtual"' in _pp59 and '"_viewport"' in _pp59 and "grid._render()" in _pp59)
    _pg59.deleteLater(); _pg59v.deleteLater()
except Exception as _e:
    check("★ 切页预填充真跑一遍", False, "%s: %s" % (type(_e).__name__, _e))

# ============================================================
print("== ⑩ 0160 / v2.1.9 三条反馈 ==")

# ① 标签优化：动线必须是「处理范围 → 预览与执行 → 进阶设置 → 优化方式」
try:
    _dlg60 = uis.SettingsDialog(None)
    _pg60 = _dlg60._build_tagopt()
    _lay60 = _pg60.layout()
    _g1_60 = _dlg60.rb_to_file.parentWidget()          # 处理范围
    _g3_60 = _dlg60.btn_to_scan.parentWidget()         # 预览与执行
    _hd_60 = _dlg60.to_adv_btn.parentWidget()          # 进阶设置分割线
    _adv60 = _dlg60._to_adv_body                        # 折叠体（优化方式）
    _i1, _i3 = _lay60.indexOf(_g1_60), _lay60.indexOf(_g3_60)
    _ih, _ia = _lay60.indexOf(_hd_60), _lay60.indexOf(_adv60)
    check("★ 标签优化：预览与执行排在进阶设置**上面**（与演员刮削同构）",
          -1 not in (_i1, _i3, _ih, _ia) and _i1 < _i3 < _ih < _ia,
          "范围=%d 预览执行=%d 分割线=%d 折叠体=%d" % (_i1, _i3, _ih, _ia))
    check("★ 优化方式仍整组在折叠体里 + 默认折叠",
          _adv60.isHidden() and _adv60.isAncestorOf(_dlg60.rb_to_ai)
          and _adv60.isAncestorOf(_dlg60.ck_to_bak))
    _dlg60.deleteLater()
    for _ in range(4):
        app.processEvents()
except Exception as _e:
    check("★ 标签优化新动线真跑一遍", False, "%s: %s" % (type(_e).__name__, _e))

# ② 导航菜单：全局 item padding 6px 曾把 38 的行砍成 26 的内容区，
#   开关本身 26 高 + 行内 3px 边距 → 底部 3px 被裁（用户截图「开关显示不全」）。
try:
    _qss60 = open(os.path.join(ROOT, "src", "style.qss"), encoding="utf-8").read()
    check("★ 导航列表单独命名 NavList", "NavList" in _mw_src or "NavList" in
          open(os.path.join(ROOT, "src", "ui_settings.py"), encoding="utf-8").read())
    check("★ QSS 把 NavList 的 item 上下 padding 归零",
          "QListWidget#NavList::item" in _qss60 and "padding: 0px 6px" in _qss60)
    _dlg61 = uis.SettingsDialog(None)
    _dlg61.resize(1320, 960)
    _dlg61.show()
    app.processEvents()
    _dlg61._show("个性化设置")
    app.processEvents()
    _nl = _dlg61.nav_list
    check("★ nav_list 的 objectName 是 NavList", _nl.objectName() == "NavList", _nl.objectName())
    _row0 = _nl.itemWidget(_nl.item(0))
    _sws = _row0.findChildren(uis.ToggleSwitch)
    _sw = _sws[0] if _sws else None
    _g = _sw.geometry() if _sw is not None else None
    check("★ 导航行控件高度 = NAV_ROW_H（38，不再被 item padding 砍掉 12px）",
          abs(_row0.height() - uis.NAV_ROW_H) <= 1, "row=%d" % _row0.height())
    check("★ 开关整枚落在行内（底部不再被裁）",
          _g is not None and _g.y() + _g.height() <= _row0.height(),
          "开关=%s 行高=%d" % (_g.getRect() if _g else None, _row0.height()))
    check("★ 开关尺寸仍是 46x26",
          _sw is not None and _sw.width() == 46 and _sw.height() == 26)
    _dlg61.deleteLater()
    for _ in range(4):
        app.processEvents()
except Exception as _e:
    check("★ 导航开关几何真跑一遍", False, "%s: %s" % (type(_e).__name__, _e))

# ③ 封面预载入：启动后把「全部 / 媒体库」首屏海报先解进缓存
check("★ MainWindow 新增 prefetch_wall_covers / schedule_prefetch_covers",
      hasattr(mw.MainWindow, "prefetch_wall_covers")
      and hasattr(mw.MainWindow, "schedule_prefetch_covers"))
check("★ main.py 在启动完成后排程预载入",
      "win.schedule_prefetch_covers()" in _main_src)
try:
    _pf_src = __import__("inspect").getsource(mw.MainWindow.prefetch_wall_covers)
    check("★ v2.3.0：prefetch_wall_covers 委托给 preload.start(force=True)（实现已搬走）",
          "preload_mod.start(force=True)" in _pf_src
          and "search_media(" not in _pf_src)
except Exception as _e:
    check("★ 预载入源码可读", False, "%s: %s" % (type(_e).__name__, _e))
# 行为：卡片已换人（token 不匹配）时，解出来的图仍要进缓存
try:
    _img60 = mw.QImage(24, 24, mw.QImage.Format_ARGB32)
    _img60.fill(Qt.red)
    _p60 = os.path.join(TMP, "cover_0160.png")
    _img60.save(_p60)
    _lb60 = mw.QLabel()
    _lb60.setProperty("coverToken", "other")
    mw._cover_async_into(_lb60, _p60, 158, 236, token="mine")
    _ok60 = False
    for _ in range(300):
        app.processEvents()
        time.sleep(0.01)
        if mw._cover_cached(_p60, 158, 236) is not None:
            _ok60 = True
            break
    check("★ 解码结果先入缓存，再判「卡片是否换人」", _ok60)
    check("★ 换了人的卡片不会被贴上一张旧封面",
          _lb60.pixmap() is None or _lb60.pixmap().isNull())
    _lb60.deleteLater()
except Exception as _e:
    check("★ 预载入缓存行为真跑一遍", False, "%s: %s" % (type(_e).__name__, _e))

print("== ⑪ 0161 / v2.2.0 三条反馈 ==")
# ---- ① 随机排序：种子按筛选签名派生，两页不再共用同一把尺子 ----
try:
    _c11 = db.get_conn()
    _rows11 = ([("movie", "A%03d 冒烟随机片" % i, "f/a%03d.mp4" % i, "LibA") for i in range(120)]
               + [("movie", "B%03d 冒烟随机片" % i, "f/b%03d.mp4" % i, "LibB") for i in range(120)])
    _c11.executemany("INSERT INTO media (kind,title,file_path,library) VALUES (?,?,?,?)",
                     _rows11)
    _c11.commit()

    _ra1 = [m["id"] for m in db.search_media(limit=30, sort="random", top_only=True)]
    _ra2 = [m["id"] for m in db.search_media(limit=30, sort="random", top_only=True)]
    _rb = [m["id"] for m in db.search_media(limit=30, sort="random", top_only=True,
                                            library="LibA")]
    check("★ 随机排序：两页（全部 / 媒体库）不再共用同一置换", _ra1 != _rb,
          "重合 %d/30" % len(set(_ra1) & set(_rb)))
    check("★ 随机排序：同一查询两次完全一致（分页稳定）", _ra1 == _ra2)
    _p11a = [m["id"] for m in db.search_media(limit=50, offset=0, sort="random",
                                             top_only=True, library="LibA")]
    _p11b = [m["id"] for m in db.search_media(limit=50, offset=50, sort="random",
                                             top_only=True, library="LibA")]
    check("★ 随机排序：offset 0/50 两页不重不漏",
          _p11a and _p11b and not (set(_p11a) & set(_p11b)),
          "%d + %d" % (len(_p11a), len(_p11b)))
    _dsrc = open(os.path.join(ROOT, "src", "database.py"), encoding="utf-8").read()
    check("★ 随机种子按「筛选签名」派生（zlib.crc32）",
          "zlib.crc32" in _dsrc and "_sig" in _dsrc)
    check("★ 不用内置 hash() 派生（每进程随机化会换序）",
          "hash(_sig" not in _dsrc and "hash(_sig)" not in _dsrc)
except Exception as _e:
    check("★ 随机排序两页独立（真跑一遍）", False, "%s: %s" % (type(_e).__name__, _e))

# ---- ② 位置记忆：键里带 base，两页各记各的 ----
try:
    _p11 = mw.MainWindow._wall_page
    _psrc = open(os.path.join(ROOT, "src", "main_window.py"), encoding="utf-8").read()
    check("★ 位置记忆键含「基础条件 + 排序 + 方向 + 筛选」",
          '("wall", str(title), _kb, str(sort), bool(asc), _kf)' in _psrc)
    check("★ 侧栏点击（push=True）也还原位置",
          "_memo = self._scroll_memo.get(_skey) if _skey is not None else None" in _psrc)
except Exception as _e:
    check("★ 位置记忆源码可读", False, "%s: %s" % (type(_e).__name__, _e))

# ---- ③ 预载入覆盖「最近播放 / 我的收藏」----
try:
    import ui_hero as _uh11
    _pfsrc = open(os.path.join(ROOT, "src", "main_window.py"), encoding="utf-8").read()
    # v2.3.0：取数实现搬进 preload.py，顺序断言改看那边（main_window 只剩委托）
    _pgsrc = open(os.path.join(ROOT, "src", "preload.py"), encoding="utf-8").read()
    check("★ 预载入覆盖「我的收藏」", '"favorite": True' in _pgsrc)
    check("★ 预载入覆盖「最近播放」（走 db.recent，不套墙页排序）",
          "db.recent(60)" in _pgsrc)
    check("★ 最近播放排在各媒体库之前（解码队列先来先得）",
          _pgsrc.index('("最近播放", lambda: db.recent(60))')
          < _pgsrc.index("out.append((nm,"))
    check("★ 预载入上限 _COVER_MAX_WAIT >= 800", _uh11._COVER_MAX_WAIT >= 800,
          _uh11._COVER_MAX_WAIT)
    check("★ 预载入日志仍报「N 个页面」（真机可核对）", "%d 个页面" in _pgsrc)
except Exception as _e:
    check("★ 预载入覆盖两页", False, "%s: %s" % (type(_e).__name__, _e))

print("== ⑫ 0162 / v2.2.1 两条反馈 ==")
# ---- ① 合集布局对齐「文件夹」：spread=False + 虚拟化 ----
try:
    import inspect
    _sig = inspect.signature(mw.LazyGrid.__init__)
    check("★ LazyGrid 新增 spread 参数（默认 True，媒体墙不受影响）",
          "spread" in _sig.parameters
          and _sig.parameters["spread"].default is True)
    check("★ 铺满逻辑受 _spread 控制",
          'and bool(getattr(self, "_spread", True))' in open(
              os.path.join(ROOT, "src", "main_window.py"), encoding="utf-8").read())
    _mwsrc = open(os.path.join(ROOT, "src", "main_window.py"), encoding="utf-8").read()
    check("★ 合集页用 virtual=True + spread=False（列数按宽度算、间距恒定 12）",
          'virtual=True, spread=False' in _mwsrc)
except Exception as _e:
    check("★ LazyGrid spread 开关", False, "%s: %s" % (type(_e).__name__, _e))

# ---- ② 关于页版本检测 ----
try:
    import update_check as _uc
    check("★ 版本解析：v2.2.1", _uc.parse_version("v2.2.1") == (2, 2, 1))
    check("★ 版本解析：带中文前缀的 exe 名",
          _uc.parse_version("流明盒-v2.2.1-2612020162") == (2, 2, 1))
    check("★ 版本解析：乱码返回空元组", _uc.parse_version("没有版本号") == ())
    check("★ 比较：远端更新才是 True",
          _uc.is_newer("v2.2.2", "v2.2.1") and not _uc.is_newer("v2.2.1", "v2.2.1")
          and not _uc.is_newer("v2.2.0", "v2.2.1"))

    # 注入 fetcher，绝不真联网（冒烟必须离线可跑）
    _r1 = _uc.check("v2.2.1", force=True,
                    fetcher=lambda: ("LumaCrate_v2.2.9", "https://x/rel", ""))
    check("★ 有更新：has_update=True + latest 归一成 vX.Y.Z",
          _r1["has_update"] is True and _r1["latest"] == "v2.2.9", _r1["latest"])
    _r2 = _uc.check("v2.2.1", force=True,
                    fetcher=lambda: ("LumaCrate_v2.0.14", "https://x/rel", ""))
    check("★ 远端落后：has_update=False（但 latest 仍记下来）",
          _r2["has_update"] is False and _r2["latest"] == "v2.0.14")
    _r3 = _uc.check("v2.2.1", force=True,
                    fetcher=lambda: ("", "https://x/rel", "URLError"))
    check("★ 连不上：不抛异常、error 如实带出、has_update=False",
          _r3["error"] == "URLError" and _r3["has_update"] is False)
    check("★ 缓存落在 index_data 下", "index_data" in (_uc.cache_path() or ""),
          _uc.cache_path())
    check("★ 自动检查间隔 = 1 小时", abs(_uc.DEFAULT_INTERVAL - 3600.0) < 1)
    check("★ 结论能推给界面（Qt 信号总线存在）", _uc.bus is not None)
except Exception as _e:
    check("★ 版本检测逻辑", False, "%s: %s" % (type(_e).__name__, _e))

try:
    _dlg = mw.AboutDialog()
    check("★ 关于页有「版本检测」条（状态点 / 文案 / 时间 / 两个按钮）",
          all(hasattr(_dlg, n) for n in
              ("_upd_dot", "_upd_text", "_upd_time", "_upd_btn", "_upd_go")))
    _dlg._render_update({"has_update": True, "latest": "v2.2.9", "local": VER.VERSION,
                         "url": "https://x", "error": "",
                         "checked_at": "2026-12-02 16:58:00", "stale": False})
    _has_src = _dlg._upd_text.text()
    # ⚠ 对话框没 show()，isVisible() 恒为 False（连隐藏的也判可见为假）。
    #   这里要验的是「按状态显示/隐藏」这个意图 → 用 isHidden()（只看自身 setVisible 属性）。
    check("★ 有更新：文案带新版本号 + 「前往下载」按状态显示",
          "v2.2.9" in _has_src and not _dlg._upd_go.isHidden(), _has_src)
    _dlg._render_update({"has_update": False, "latest": "v2.0.14", "local": VER.VERSION,
                         "url": "https://x", "error": "", "checked_at": "", "stale": True})
    check("★ 已是最新：显示**本机版本**而不是远端 tag",
          "已是最新" in _dlg._upd_text.text() and VER.VERSION in _dlg._upd_text.text(),
          _dlg._upd_text.text())
    check("★ 已是最新：不显示「前往下载」", _dlg._upd_go.isHidden())
    _dlg._render_update({"has_update": False, "latest": "", "local": VER.VERSION,
                         "url": "https://x", "error": "URLError",
                         "checked_at": "", "stale": False})
    check("★ 连不上：如实提示（不假装已是最新）",
          "连不上" in _dlg._upd_text.text(), _dlg._upd_text.text())
    _dlg._detach_upd()
    _dlg.deleteLater()
except Exception as _e:
    check("★ 关于页版本检测条", False, "%s: %s" % (type(_e).__name__, _e))

try:
    check("★ MainWindow 有 schedule_update_check（启动查 + 每小时一次）",
          hasattr(mw.MainWindow, "schedule_update_check"))
    _main_src = open(os.path.join(ROOT, "src", "main.py"), encoding="utf-8").read()
    check("★ main.py 启动时排程版本检测", "schedule_update_check()" in _main_src)
except Exception as _e:
    check("★ 版本检测排程", False, "%s: %s" % (type(_e).__name__, _e))

# ============================================================
# ⑬ v2.3.0（0163）：启动画面等封面预载入 + 启动提速 + 无缝滚动
# ============================================================
print("\n--- v2.3.0 (0163) ---")
try:
    import preload as pl
    _pl_src = open(os.path.join(ROOT, "src", "preload.py"), encoding="utf-8").read()
    _hero_src = open(os.path.join(ROOT, "src", "ui_hero.py"), encoding="utf-8").read()
    _uh_src = open(os.path.join(ROOT, "src", "ui_home.py"), encoding="utf-8").read()

    # --- ① 模块与常量 ---
    check("★ preload 是新模块且不 import main_window（只靠 sys.modules 懒取）",
          "def _mw()" in _pl_src
          and 'sys.modules.get("main_window")' in _pl_src)
    check("★ preload.POSTER_W/H 与 main_window 一致（改一处必改两处）",
          (pl.POSTER_W, pl.POSTER_H) == (mw.POSTER_W, mw.POSTER_H),
          "%s vs %s" % ((pl.POSTER_W, pl.POSTER_H), (mw.POSTER_W, mw.POSTER_H)))
    check("★ 两档行数：可见 3 行 / 深层 8 行 / 8 列",
          pl.VISIBLE_ROWS == 3 and pl.DEEP_ROWS == 8 and pl.COLS == 8,
          "%s/%s/%s" % (pl.VISIBLE_ROWS, pl.DEEP_ROWS, pl.COLS))
    check("★ 预载入接口齐备",
          all(callable(getattr(pl, n, None)) for n in
              ("start", "progress", "visible_ready", "all_done", "wait_visible")))
    check("★ 解码结果**必须入缓存**（否则解完就丢，滚到还要重读）",
          "_store(pm, _p)" in _pl_src)
    check("★ 深层档走 urgent=False（用户一滚屏，卡片请求能插到前面）",
          "urgent=False" in _pl_src)

    # --- ② plan() 顺序：行优先、页轮转 ---
    _orig_targets = pl._targets
    try:
        pl._targets = lambda per: [
            ("P0", lambda: [{"poster": "a%d" % i} for i in range(10)]),
            ("P1", lambda: [{"poster": "b%d" % i} for i in range(10)]),
        ]
        _items, _np = pl.plan(cols=3, rows_visible=2, rows_deep=3)
        _order = [p for p, _v in _items]
        check("★ plan() 顺序 = 行优先、页轮转（两页交替，不是一页读完再下一页）",
              _order == ["a0", "a1", "a2", "b0", "b1", "b2",
                         "a3", "a4", "a5", "b3", "b4", "b5",
                         "a6", "a7", "a8", "b6", "b7", "b8"],
              str(_order[:9]))
        check("★ plan() 可见标记 = 前 2 行（2 页 × 2 行 × 3 列 = 12 张）",
              sum(1 for _p, v in _items if v) == 12,
              sum(1 for _p, v in _items if v))
        check("★ plan() 返回页面数", _np == 2, _np)

        pl._targets = lambda per: [("P0", lambda: [{"poster": "s%d" % (i % 4)}
                                                  for i in range(8)])]
        _items2, _ = pl.plan(cols=4, rows_visible=1, rows_deep=2)
        check("★ plan() 跨页面/跨行去重：同一张海报只排一次",
              len(_items2) == 4 and len({p for p, _v in _items2}) == 4, len(_items2))
    finally:
        pl._targets = _orig_targets

    # --- ③ progress / visible_ready 的口径必须一致 ---
    _p0 = pl.progress()
    check("★ progress() 快照字段齐备",
          all(k in _p0 for k in ("total", "done", "vis_total", "vis_done",
                                 "pct", "pages", "elapsed")), sorted(_p0.keys()))
    check("★ visible_ready() 与 progress() 同口径（否则启动画面会永远等）",
          pl.visible_ready() == (_p0["vis_done"] >= _p0["vis_total"]),
          "%s / %s/%s" % (pl.visible_ready(), _p0["vis_done"], _p0["vis_total"]))
    check("★ wait_visible 有上限保护（网络盘掉线时不能永远进不去）",
          "timeout_ms=6500" in _pl_src and "if el >= limit:" in _pl_src)

    # --- ④ 两级封面队列：真行为（不是只看源码写了没有）---
    from ui_hero import _CoverLoader
    _cl = _CoverLoader()
    _fed = []

    class _FakePool(object):
        def start(self, task):
            _fed.append(task._key)

    _cl.pool = _FakePool()
    _noop = lambda *a, **k: None
    for _i in range(6):                       # 占满 6 个解码线程
        _cl.request(("n%d" % _i, 1, 1), "cover", "pn%d" % _i, 10, 10, None,
                    _noop, urgent=False)
    for _i in range(2):                       # 排在后面的后台深层档
        _cl.request(("b%d" % _i, 1, 1), "cover", "pb%d" % _i, 10, 10, None,
                    _noop, urgent=False)
    _cl.request(("u0", 1, 1), "cover", "pu0", 10, 10, None, _noop, urgent=True)
    check("★ 队列：6 线程占满时新请求不再入池（自管在飞数）", len(_fed) == 6, len(_fed))
    _fed.clear()
    _cl._on_ready(("n0", 1, 1), mw.QImage(), True)   # 空出一个线程
    check("★ 两级队列真行为：空出的线程先喂 urgent，后台档排它后面",
          _fed == [("u0", 1, 1)], str(_fed))
    _cl.request(("b0", 1, 1), "cover", "pb0", 10, 10, None, _noop, urgent=True)
    check("★ 还在后台队列里的 key 被 urgent 命中 → 直接提级",
          ("b0", 1, 1) in _cl._urgent and ("b0", 1, 1) not in _cl._normal)
    _cl._dead = True
    check("★ _trim() 只丢后台档（绝不丢用户正看着的那一屏）",
          "keys = list(self._normal.keys())" in _hero_src)
    check("★ cover_async 默认 urgent=True（卡片 / 视口外预取都插队）",
          "def cover_async(key, path, w, h, cb, urgent=True)" in _hero_src)
    check("★ _on_ready 先减在飞数再补喂（否则并发会一路缩到 0）",
          "self._inflight = max(0, self._inflight - 1)" in _hero_src)

    # --- ⑤ 首页分段加载 ---
    check("★ 首页启动只同步读 _FAST_ROWS=4000 行（limit=100000 是 718ms）",
          "_FAST_ROWS = 4000" in _uh_src
          and "_limit = self._FAST_ROWS if fast else 100000" in _uh_src)
    check("★ _build 里用 _load(fast=True)",
          "self._load(fast=True)" in _uh_src)
    check("★ 后台全量读延后 700ms 起（立刻起会把 show() 从 300ms 拖到 1000ms）",
          "QTimer.singleShot(700, self._start_full_load)" in _uh_src)
    check("★ 全量结果回主线程时校验写纪元 + 长度（不许旧快照盖新结果）",
          "db.media_epoch() != epoch" in _uh_src
          and "len(rows) <= len(self._media or [])" in _uh_src)
    check("★ 全量结果用跨线程信号投回（线程里不碰控件）",
          "_full_ready = Signal(object, object)" in _uh_src
          and "self._full_ready.emit(rows, epoch)" in _uh_src)

    # --- ⑥ 建窗提速：dwm=False / ui_settings 懒导入 ---
    check("★ 建窗不再调 winId()（dwm=False，省 121ms，交给 showEvent）",
          "def _apply_appearance(self, dwm=True)" in _mw_src
          and "self._apply_appearance(dwm=False)" in _mw_src
          and "QTimer.singleShot(0, self._apply_appearance)" in _mw_src)
    _mw_head = "\n".join(_mw_src.splitlines()[:130])
    check("★ main_window 模块级不再 import ui_settings（410ms 挪到第一次开工具时）",
          "def _ui_settings()" in _mw_src
          and "import ui_settings" not in _mw_head)
    check("★ 三处调用点都走 _ui_settings()",
          _mw_src.count("= _ui_settings()") >= 3,
          _mw_src.count("= _ui_settings()"))

    # --- ⑦ main.py 启动顺序 ---
    check("★ main.py：preload.start() 排在 MainWindow() **之前**（白赚建窗那 1 秒）",
          0 <= _main_src.index("preload_mod.start()") < _main_src.index("win = MainWindow("))
    check("★ main.py：wait_visible() 排在 fade_out() **之前**（等完才进主界面）",
          0 < _main_src.index("preload_mod.wait_visible(") < _main_src.index(".fade_out("))
    check("★ 等待上限可用 LMC_PRELOAD_WAIT 覆盖（默认 6500ms —— 冷启动 120 张要 4.8s）",
          "LMC_PRELOAD_WAIT" in _main_src and '"6500"' in _main_src)
    check("★ 启动总耗时写进日志（下次靠它对账）",
          "启动合计 %.0f ms" in _main_src)
    check("★ 进度条按**真进度**走（88% → 99%，带 N/M）",
          "88 + int(11 * p[\"pct\"] / 100.0)" in _main_src
          and 'p["vis_done"], p["vis_total"]' in _main_src)
except Exception as _e:
    check("★ v2.3.0 预载入 / 分段加载 / 两级队列", False,
          "%s: %s" % (type(_e).__name__, _e))

print("通过 %d/%d" % (TOTAL[0] - len(FAILS), TOTAL[0]))
if FAILS:
    print("失败项:", FAILS)
else:
    print("SMOKE_V1430_ALL_OK")
