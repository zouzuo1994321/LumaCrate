# -*- coding: utf-8 -*-
"""修复 2026-11-30.md 尾部：上一次用 `python -c "..."` 追加，反引号被 shell 当命令替换吃掉，
所有 `代码标识符` 都丢了。这里把「v2.1.3」整段切掉后按原文重写（append-only 文件，
只动本段，前面 v2.1.2 的内容原样保留）。"""
import io

P = r"E:/【01】自研软件/【26-19】本地影视中心/.workbuddy/memory/2026-11-30.md"
MARK = "## v2.1.3（2611300145 → 重打 0146）"

with io.open(P, encoding="utf-8") as f:
    s = f.read()
i = s.find(MARK)
if i < 0:
    raise SystemExit("找不到锚点，放弃")
head = s[:i].rstrip() + "\n"
print("保留前段 %d 字符，切掉 %d 字符" % (len(head), len(s) - i))

ADD = """
---

## v2.1.3（2611300145 → 重打 0146）首屏 / 快滚彻底提速 + 合集封面回归

### 一、两条反馈其实是同一个根因
- 反馈：①快滚「来回跳」仍未修好且更严重；②所有界面首次打开比上一版更慢。
- 真机实测（49912 部、海报在 X: 网络盘）：**冷读一张海报 `QImageReader(path)` 中位 37ms**
  （p90 64 / 最坏 81），命中系统缓存 1.5ms → 首屏 45 张 = 1.7~3.7 秒主线程全阻塞。
  v2.1.2 的「分轮建卡 + 快滚降载」把首屏拆成 5 轮（每轮 9 张 + 一次查库），
  中间态就是用户截图里的「2 行卡 + 一整行高的空洞」。**降载本身就是错的**：
  被跳过的 overscan 行滚一步就变可视行，在下一轮建好前就是纯空带。

### 二、★ 核心发现：后台线程解码单独做是**无效**的
- 6 线程跑 `QImageReader.read()` 读网络盘时，主线程建一个控件 **0.03ms → 80.89ms（2700 倍）**
  —— PySide 在 `read()` 里**全程不释放 GIL**，后台线程只是把主线程挤得更死。
- 正解：**先用 Python `open(path,'rb').read()` 取字节**（CPython 在 syscall 期间释放 GIL，
  实测 5.08ms）→ `QImageReader(QBuffer)` 内存解码（1.18ms，纯 CPU）。同一张图 **37 → 6ms**；
  同样 6 线程并发时主线程只慢 1.36 倍（0.04ms）。
- `QPixmap` 只能在 GUI 线程 → 后台一律出 `QImage`，回主线程 `QPixmap.fromImage()`。

### 三、改法
- `ui_hero.decode_cover()`：字节 + QBuffer + setScaledSize（失败回退原路）；新增 `_decode_from_bytes`。
- `ui_hero._CoverLoader`：进程级单例（父对象 QApplication，页面重建不带走）、6 线程池、
  同 key 只解码一次、队列 >200 丢最老一半、退出 `clear+waitForDone`；
  `publish()` 对 `Signal source has been deleted` 收口。信号三参必须是 `Signal(object, object, bool)`
  （key 是 tuple，声明成 str 会刷 `Cannot copy-convert (tuple)` 且信号失效）。
- `PosterCard` / `ActorCard` / `FolderCard` 一律「先骨架、后贴图」（尺寸不变 → 不重排不闪）；
  占位图与空头像做 memo；`circle_pixmap` 拆出 `circle_image`。
- `LazyGrid._render()`：删掉快滚降载（`skip_pad` 恒 False）、预算从「一行」改成「整窗」、
  新增取数缓冲 `_items_for()`（一次多查「窗口 ± 8 行」，滚动一小步零 SQL）。
- 收益：建卡 **55 → 1.22ms**（p90 1.75）；「全部」首开 **3119 → 445ms**；
  单轮渲染 **515~2737 → 22~117ms**；`holes` 全程 0；70 次 `valueChanged` **DOWN=0 / RANGE=0**。

### 四、打包后真机验收抓到的回归（同版重打 0146）
- 现象：「合集（8254）」页里**「共 1 部」的卡封面全空白**（底色、名称、「共 N 部」都在）。
  真机 8254 个合集约 57% 是单部（前 120 个实测 69 个单部）。
- 根因：给封面做「先骨架后补图」时**拼贴与取图用了两套宽度** ——
  `folder_cover_pixmap` 单张分支按**整宽 164** 查缓存，`FolderCard` 预取循环无视张数、
  一律按**半宽 82** 取图；缓存键是 `(path, 宽, 高)` → 图解码进来了、拼贴永远查不到。
  **两张海报的卡都是 82 所以对得上 —— 只有单部合集坏，掩盖性极强。**
- 反向对照（唯一变量是键里的宽度）：存 82/拼 164 → 深色 1.00（空白）；存 164/拼 164 → 0.00；
  存 82/拼 82 → 0.00。
- 修法：新增 `folder_cover_slices(posters, w)` 作**唯一真源**，产出 `[(path, x, 块宽)]`，
  画图与预取都调它；中缝暗线取第 2 块的 x。文件夹页同源受益。

### 五、探针方法论（本轮又踩两次）
- **不要 monkeypatch `LazyGrid._render`**：它被 `QTimer.timeout.connect(self._render)` 持有，
  换成模块级函数后会间歇抛 `TypeError: QWidget.render(): not enough arguments`，
  70 次滚轮只有 8 次渲染，差点把探针自身故障当成应用缺陷。取证一律用内置 `LMC_DEBUG_GRID=1`。
- **非虚拟 LazyGrid（合集页）不填 `_cards`**，判「就绪」要看 `_loaded`，否则白等满超时、
  把页面误判成 20 秒。
- **别再往 `python -c "..."` 里塞中文长文**：反引号会被 shell 当命令替换吃掉（本轮真踩了，
  整段 `标识符` 全丢）。长文一律先 `Write` 成 .py 文件再 run_path。
- 各页首开（0146 复测）：首页 710 / 最近播放 297 / 收藏 284 / 智能推荐 48 / 文件夹 1487 /
  合集 196 / 全部 463 / 演员库 415 / 导演库 347（ms）；异常行 0。
  文件夹仍最慢，大头 `db.folder_stats()` 259ms + 首屏 15 张卡绘制。

### 六、交付数据
- 冒烟 **977/977**（新增 ㊺ 段 25 条异步解码 + ㊻ 段 9 条「拼贴键 == 预取键」不变式）。
- 真机：6 页抓图通过（基准/首页/全部/智能推荐/导演库/合集）、合集与全部封面全满无空洞；
  位置记忆 `MAD(B,A)=2.37` → **OK_POSITION_RESTORED**；app.log 新增 8 行、可疑行 0。
- 产物 **流明盒-v2.1.3-2611300146.exe**（59,748,641 B / 57.0 MB），0144/0145 已归档 history/。
"""

with io.open(P, "w", encoding="utf-8") as f:
    f.write(head + ADD)

with io.open(P, encoding="utf-8") as f:
    t = f.read()
print("写入后 %d 字符" % len(t))
for pat in ("QImageReader(QBuffer)", "folder_cover_slices", "LMC_DEBUG_GRID", "977/977",
            "OK_POSITION_RESTORED"):
    print("  %-28s x%d" % (pat, t.count(pat)))
