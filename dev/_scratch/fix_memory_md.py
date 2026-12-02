# -*- coding: utf-8 -*-
"""修复 MEMORY.md：上一次用 bash -c 传含反引号的文本，反引号被 shell 当命令替换，
   内容被抹空了。这里重新写一份干净的（走文件，不经 shell 引号）。"""
import io

P = r"E:/【01】自研软件/【26-19】本地影视中心/.workbuddy/memory/MEMORY.md"
MARK = "## 顶栏搜索的真分页（v2.1.1，别再吃 500 默认值）"

SECTION = """## 顶栏搜索的真分页（v2.1.1，别再吃 500 默认值）

- `database.search_media()` 的默认 `limit: int = 500` 是**全仓唯一会静默截断的地方**。
  旧 `_do_search()` 不传 limit → 「パンスト」2339 条只渲染前 500 条，且 `_grid(items)` 用
  `len(items)` 当总数（内存切片，无 SQL 分页、无「还有更多」）→ 用户滚到底看到第 500 行
  `DLDSS-484` 就以为搜完了。**改任何「列表页」取数前，先确认它走的是 SQL 分页还是内存列表。**
- 现在顶栏搜索复用影片墙那条链路：
  `_wall_page(title, base, sort=..., asc=..., filters={}, persist=False, on_total=...)`。
  四个参数的语义：`sort/asc/filters` 为 None 才读 `wall_prefs`（老调用逐字不变）；
  `persist=False` 不写偏好；`on_total(total)` 只回调一次，避免为了一个 toast 再跑一遍
  全表 `%kw%` LIKE（5 万片 ~117ms）。
- 搜索页必须 `filters={}` + `sort="sort_title", asc=True`：后者是**真机截图才发现**的 ——
  本机 `wall_prefs.sort` 是「随机」，搜索页会继承它，结果被伪随机置换打散。
- `rebuild()` / `reshuffle()` 要把当前 `sort/asc/filters` **显式**带进新页面，否则
  `persist=False` 时偏好里没有这些值 → 「点了排序看上去没反应」。

## 真机验收脚本（`dev/live_search_v211.py`）：四个必踩的坑

- 主窗之前先出**启动画面**（约 440×344）→ 必须等「同一轮里宽度 ≥ 1200」再认窗口。
- 本进程要 `SetProcessDpiAwareness(2)`：不开的话 `GetWindowRect / ClientToScreen / SetCursorPos`
  拿到的是被 DPI 虚拟化的坐标，而 `PIL.ImageGrab` 用物理像素 → 点歪、截到旁边几个窗口。
- `SetForegroundWindow` 会被系统挡掉（调用方不是前台进程返回 FALSE，**不报错**）→
  必须 `AttachThreadInput` 把自己的输入队列挂到目标线程再提，然后断言
  `GetForegroundWindow() == hwnd`，否则截到的是背后那几个窗口（本次就这样拍到浏览器和日历）。
- **逐字 `SendInput(KEYEVENTF_UNICODE)` 送假名会被活动中的中文输入法吃成组字串（preedit）**：
  搜索框里显示「パン/パン/パン」、页面「共 0 部」，看着像搜索坏了，其实 `text()` 里根本
  不是那个词（与 v2.0.14 那次「清空小叉」是同一个坑）。改用**剪贴板 + Ctrl+V**。
- `GlobalAlloc / GlobalLock` 必须显式写 `restype = ctypes.c_void_p`（默认按 32 位 int 截断
  → 返回 0 → `memmove` 写空指针，`OSError: access violation writing 0x0`）。

## toast：单发定时器的陈旧 timeout 会抹掉新消息（v2.1.1）

- `QTimer` 单发模式的 timeout **一旦进了事件队列就撤不回**，`start()` 只改下一次。
  上一条 toast 的 timeout 会在新消息弹出后才被投递 → 新消息「闪一下就没了」。
- 修法：`_toast_timer.timeout` 连 `lambda: self._clear_toast(force=False)`，按
  `_toast_deadline`（monotonic）判到期；**没到期要重新武装定时器**（单发已用掉，不重开
  就永远不下线）。`force` 默认 True → 所有显式清空（含 `_show_toast("")`）行为不变。
- 冒烟里验 toast 的寿命别给小数：断言「位置 / 可见性」时给 60000ms，否则首屏一次
  `processEvents()` 偶尔就超过 1.5s，断言随机变红。
"""

s = io.open(P, encoding="utf-8").read()
i = s.find(MARK)
if i < 0:
    raise SystemExit("找不到锚点，放弃（避免重复追加）")
head = s[:i].rstrip() + "\n\n"
io.open(P, "w", encoding="utf-8").write(head + SECTION)
print("rewritten:", len(head + SECTION))
print("含反引号行数:", sum(1 for l in (head + SECTION).splitlines() if "`" in l))
