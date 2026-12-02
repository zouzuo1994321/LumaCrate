# -*- coding: utf-8 -*-
"""README 同步到 0144：徽章 / 下载名 / 目录树 / 迭代记录行（补「记账键漂移」这条）。"""
import io

P = r"E:/【01】自研软件/【26-19】本地影视中心/README.md"
t = io.open(P, encoding="utf-8").read()

# 版本标识
t = t.replace("v2.1.2%20(2611300143)", "v2.1.2%20(2611300144)")
t = t.replace("流明盒-v2.1.2-2611300143.exe", "流明盒-v2.1.2-2611300144.exe")
t = t.replace("| v2.1.2 | 2611300143 |", "| v2.1.2 | 2611300144 |")

# 迭代记录：把重打那段补完整（0143 → 0144 的记账键漂移）
OLD = ("真机抓图同步改成置顶 + `PrintWindow`（`SetForegroundWindow` 会被系统挡回来，"
       "`ImageGrab` 拍到的是压在应用上面的窗口）。")
NEW = ("真机抓图同步改成置顶 + `PrintWindow`（`SetForegroundWindow` 会被系统挡回来，"
       "`ImageGrab` 拍到的是压在应用上面的窗口）。**0143 → 0144 再重打**：真机日志抓到"
       "记账键漂移 —— 首页一旦选中过一行，右侧详情面板按需建出 `HeroView` 等三个滚动区，"
       "表格的**全局下标从 0 变成 3**；返回时新页面还没选行、下标仍是 0，键对不上 → "
       "`setValue` 一次都没执行，重试 2s 后放弃。改成按「**类名 + 同类内序号**」记账，"
       "并加「取 range 最大那根」的兜底。冒烟 ㊹ 段因此补上「必须先选中再离开」的路径"
       "（原来只 `setValue` 不选行，所以离屏全绿而真机失败）。")
print("OLD hit:", t.count(OLD))
t = t.replace(OLD, NEW)

io.open(P, "w", encoding="utf-8").write(t)
print("0142:", t.count("2611300142"), "0143:", t.count("2611300143"), "0144:", t.count("2611300144"))
