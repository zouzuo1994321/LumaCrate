# -*- coding: utf-8 -*-
"""README 收尾：① 开发脚本表里 smoke 的「最新 N/N」；② 核心特性的位置记忆一条补上列表视图。"""
import io

P = r"E:/【01】自研软件/【26-19】本地影视中心/README.md"
t = io.open(P, encoding="utf-8").read()

# ① 开发脚本表
OLD1 = "v1.43.0 起持续追加的**当前发布门槛**（最新 930/930，v2.1.2）。含 ㊸ 段"
NEW1 = ("v1.43.0 起持续追加的**当前发布门槛**（最新 940/940，v2.1.2）。"
        "含 ㊹ 段（v2.1.2 重打：首页是列表视图 —— `_page_bars` 认得 `HomeListView` 内部的 "
        "`QTableWidget`、离开时 state 里带 `bars` 且 `v` 是最外那根、返回后表格位置 ±2px）；㊸ 段")
print("OLD1 hit:", t.count(OLD1))
t = t.replace(OLD1, NEW1)

# ② 核心特性：位置记忆那条补「首页列表视图也覆盖」
OLD2 = "位置存在导航条目上，前进/后退各自独立；返回顶部（位置 0）不占槽位。"
NEW2 = ("位置存在导航条目上，前进/后退各自独立；返回顶部（位置 0）不占槽位。"
        "**首页的列表视图（表格）同样覆盖** —— 记住的是表格自己的滚动条，"
        "不是外包那一层。")
print("OLD2 hit:", t.count(OLD2))
t = t.replace(OLD2, NEW2)

io.open(P, "w", encoding="utf-8").write(t)
print("940 count:", t.count("940/940"), "| 930 left:", t.count("930/930"))
