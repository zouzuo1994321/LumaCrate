# -*- coding: utf-8 -*-
"""给项目 MEMORY.md 追加 v2.1.3 两条硬规则（异步贴图 + GIL；拼贴封面切法同源）。"""
import io

P = r"E:/【01】自研软件/【26-19】本地影视中心/.workbuddy/memory/MEMORY.md"

ADD = """
## 海报 / 头像异步加载：GIL 与缓存键（v2.1.3 定的，务必遵守）
- **PySide 的 `QImageReader.read()` 全程不释放 GIL**：把它丢到后台线程**单独做是无效的**。实测 6 线程读网络盘时，主线程建一个控件从 0.03ms 涨到 **80.89ms（2700 倍）**。正解是**先用 Python `open(path,'rb').read()` 取字节**（CPython 在 syscall 期间释放 GIL，5.08ms）再 `QImageReader(QBuffer)` 内存解码（1.18ms）。同一张图 37 → 6ms，6 线程并发时主线程只慢 1.36 倍。**新加任何「后台读图」都必须走这条路。**
- `QPixmap` 只能在 GUI 线程建 → 后台一律出 `QImage`，回主线程 `QPixmap.fromImage()`。对应 `ui_hero.decode_cover()` / `circle_image()` / `_CoverLoader`。
- 线程池是**进程级单例**（`ui_hero.cover_loader()`，父对象给 `QApplication`），页面/侧栏重建绝不带走它（否则重演 v1.27.0 的 `QThread: Destroyed while thread is still running` → 进程 abort）。
- 跨线程信号的参数类型全写 `object`：key 常是 tuple，声明成 `str` 会刷 `Cannot copy-convert (tuple) to C++` 且**信号静默失效**。
- **拼贴类封面（合集 / 文件夹）的「切法」必须单一真源**（`folder_cover_slices()`）：缓存键是 `(path, 宽, 高)`，拼贴按整宽 164 查、预取按半宽 82 存 → 键永远对不上，图解码进来了却查不到，封面**一直空白**。v2.1.3 就是这么让「共 1 部」的合集卡全空的（8254 个合集约 57% 是单部，而两张海报的卡宽度都是 82 所以没事 → 掩盖性极强）。冒烟 ㊻ 段用「拼贴实际查询的键 == 预取键」把这条不变式钉死。
- 卡片一律「**先骨架、后贴图**」：命中缓存同步贴、未命中先贴占位图（占位图/空头像要 memo）再后台补；`setFixedSize` 先定死，回填不重排不闪。
- 快速换页时**别再按 `skip_pad` 降载**：被跳过的 overscan 行滚一步就变可视行，在下一轮建好前就是一条纯空带（肉眼一眼看见，观感=「来回跳」）。`LazyGrid` 的建卡预算要按**整窗**给，并配 `_items_for()` 取数缓冲（「窗口 ± 8 行」一次取，滚动一小步零 SQL）。
"""

with io.open(P, encoding="utf-8") as f:
    s = f.read()
if "## 海报 / 头像异步加载：GIL 与缓存键" in s:
    raise SystemExit("已存在，跳过")
with io.open(P, "a", encoding="utf-8") as f:
    f.write(ADD)

with io.open(P, encoding="utf-8") as f:
    t = f.read()
print("MEMORY.md 现在 %d 字符" % len(t))
for pat in ("GIL", "folder_cover_slices", "80.89ms", "Cannot copy-convert"):
    print("  %-24s x%d" % (pat, t.count(pat)))
