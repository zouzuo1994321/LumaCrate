
## v2.1.2 反馈 30-1/30-2：列表位置记忆 + 快滚卡顿（同一天打了三次：0142 → 0143 → 0144）

### 一、位置记忆（反馈 30-1）
- MainWindow 加 `_nav_state[i] = {v, bars}` + `_shown_nav_i`（**当前屏上这一页**对应哪条导航）。
  `_back()` 是先把 `_nav_i` 减一再调 `go()` 的，用 `_nav_i` 当键会把详情页的位置写进列表页槽位。
- 网格页（`_page()` 包出来的 QScrollArea + LazyGrid）走 `LazyGrid.scroll_to()`：
  `_restore_value` 交给 `_render` 算窗口（卡片一次就位不闪），`_restore_step` 在 ~250ms 内
  反复落位后交还控制权。
- 非网格页（首页列表）走 `_page_bars()` + `_restore_bars()`。

### 二、三个只有真机才暴露的坑（离屏全绿也发现不了）
1. **首页不是 QScrollArea**：`_view_home()` 直接把 `HomeListView`（内含 `QTableWidget`）交给
   `go()`，旧写法 `page.verticalScrollBar()` 抛 AttributeError 被 `except` 吞掉 → 位置记忆对首页
   完全空转。→ 改成枚举 `QAbstractScrollArea`（自身 + 子控件，跳过输入框/富文本）。
2. **记账键绝不能用「全局下标」**：`_page_bars()` 的遍历序会随对象树漂移 —— 首页一旦**选中过
   一行**，右侧详情面板按需建出 HeroView/QScrollArea/StillStrip，表格下标 0 → **3**；返回时
   新页还没选行、下标仍是 0/1/2 → 键对不上 → `setValue` 一次都没执行，重试 2s 后放弃。
   改用「**类名 + 同类内序号**」，并加兜底（一根都对不上时取 range 最大的那根）。
3. **QTableView 默认 ScrollPerItem**：`value()` 是**行号**不是像素（30 格滚轮 ≈ 90 行）。

### 三、快滚「一顿一跳」（反馈 30-2）
- 定性靠录屏逐帧相似度：min -0.079 / p05 0.135 / median 1.000，加「与 6 帧前某帧 >0.97」→
  10.7s 只更新 65 次（≈6Hz）、最长 0.73s 零更新。**不是位置被改写**，是单次渲染把 GUI 线程占死，
  卡住期间滚轮累积 → 恢复后一次跳一大段。
- 三处真凶：① `QPixmap(path)` 整图解码（4K 竖图中位 10.5ms / 最大 45ms）→
  `QImageReader.setScaledSize` 后 1.5ms / 4ms（8.4×，视觉差 2.2/255）；
  ② `_COVER_CACHE` 超 800 张**整表 clear()** → 下一窗 90 张全未命中 ≈ 0.7s 冻结（与录屏完全吻合）
  → 改 LRU 淘汰；③ `_render()` 一口气建整窗 → 建卡预算按一整行封顶 + `_need_more` 补建 +
  `_overscan` 3→2 + 慢盘快滚只建可视行（**降载只跳过新建，绝不删已有卡**，否则「可视窗/全网窗」
  来回切会多建 5 倍、越降越卡）。
- 实测：单次最大阻塞 161.5→147ms，累计 3766→3150ms，建卡单价 8.4ms（网络盘 I/O 地板价）。
- **未解决**（留待下一版）：每张海报 8ms 网络读 → (a) 后台线程解码 (b) 落盘缩略图（5 万片约 400MB）。

### 四、真机验收方法论（本次新立，务必沿用）
- **抓图用 PrintWindow(PW_RENDERFULLCONTENT) + SetWindowPos(HWND_TOPMOST)**：
  SetForegroundWindow 会被系统挡回来，ImageGrab 拍到的是压在应用上面的窗口（第一次跑就拍回
  一堆微信截图）。PrintWindow 直问窗口要内容，不受遮挡影响。
- **判文字列表别下采样**：64×36 灰度 z-score 余弦把「同一屏」判成 0.15、把「第 90 行 vs 首屏」
  判成 0.97 —— 差点把已修好的版本判成失败。改「只裁表格文字区 + **原分辨率** MAD」：
  同一屏 2.4 / 不同位置 12.1 / 详情页 47.8（≤4 判同屏，5 倍余量）。
- **受控调试日志**：`LMC_DEBUG_SCROLL=1` 时 applog 写 SCROLL remember/restore 行。真机没有控制台，
  跨页状态只能靠日志取证；默认关闭零开销。
- 更快的取证路子：`dev/_scratch/probe_scroll_real2.py`（源程序 + 真窗口 + 真鼠标事件 + 内省，
  ~20s 出结论，不必等打包 90s）。「首页漏网」「记账键漂移」两个根因都靠它定位。

### 五、交付数据
- 冒烟 **943/943**（㊸ 31 条 + ㊹ 13 条；㊹ 必须「先 selectRow 再离开」才覆盖真机路径）。
- `dev/live_scroll_v212.py`：MAD(B,A)=2.37 → OK_POSITION_RESTORED。
- `dev/live_verify.py` 6 页真机抓图通过（基准/首页/全部/智能推荐/导演库/合集）；app.log 无未捕获异常。
- 产物 流明盒-v2.1.2-2611300144.exe（57.0 MB），0142/0143 已归档 history/。
- 预览图 docs/preview/v212_scroll.png（真机三张：滚到中部 → 详情 → 返回仍是同一屏）。
