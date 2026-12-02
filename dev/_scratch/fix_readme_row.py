# -*- coding: utf-8 -*-
"""修掉上一步被 shell 反引号吃掉的那句 README（内容用真·反引号写回来）。"""
import io

P = r"E:/【01】自研软件/【26-19】本地影视中心/README.md"
t = io.open(P, encoding="utf-8").read()

BAD = ("首页其实是列表视图（ 里的 ），页面本身不是滚动区，旧的  抛异常被  吞掉，静默返回；"
       "改  枚举页内所有滚动区 +  在 2s 内重试落位。真机抓图同步改成置顶 + "
       "（ 会被系统挡回来， 拍到的是压在应用上面的窗口）。")
GOOD = ("首页其实是列表视图（`HomeListView` 里的 `QTableWidget`），页面本身不是滚动区，"
        "旧的 `page.verticalScrollBar()` 抛异常被 `except` 吞掉，静默返回；"
        "改 `_page_bars()` 枚举页内所有滚动区 + `_restore_bars()` 在 2s 内重试落位。"
        "真机抓图同步改成置顶 + `PrintWindow`（`SetForegroundWindow` 会被系统挡回来，"
        "`ImageGrab` 拍到的是压在应用上面的窗口）。")

print("BAD hit:", t.count(BAD))
t = t.replace(BAD, GOOD)

# 表头构建号：确保本行是 0143
if "| v2.1.2 | 2611300142 |" in t:
    t = t.replace("| v2.1.2 | 2611300142 |", "| v2.1.2 | 2611300143 |")
    print("row build bumped")

io.open(P, "w", encoding="utf-8").write(t)
print("0142 left:", t.count("2611300142"))
print("0143 count:", t.count("2611300143"))
for i, l in enumerate(io.open(P, encoding="utf-8"), 1):
    if l.startswith("| v2.1.2 |"):
        print("row", i, "len", len(l))
        print(l[-260:])
