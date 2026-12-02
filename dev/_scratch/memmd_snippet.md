
## 跨页状态与真机抓图（v2.1.2 定的，通用）
- 给「页面」记账**绝不能用子控件下标**：`findChildren` 的遍历序会随对象树漂移（首页选中一行后，右侧详情面板按需建出 3 个滚动区，表格从 0 变成 3），恢复时键对不上 → `setValue` 一次都不执行、重试 2s 后静默放弃。用「类名 + 同类内序号」。
- `QTableView` 默认 `ScrollPerItem`：`verticalScrollBar().value()` 是**行号**不是像素（30 格滚轮 ≈ 90 行）。
- 真机抓图用 `PrintWindow(PW_RENDERFULLCONTENT)` + `SetWindowPos(HWND_TOPMOST)`；`SetForegroundWindow` 会被系统挡回，`ImageGrab` 拍到的常是压在应用上的别的窗口。
- 判**文字列表**「是不是同一屏」：只裁文字区 + **原分辨率**平均绝对差（同一屏 2.4 / 不同位置 12 / 详情页 48）。别用 64×36 缩略图余弦 —— 同一屏只给 0.15、不同位置反给 0.97，会把通过判成失败。
- 跨页状态取证开关：`LMC_DEBUG_SCROLL=1` 让 applog 写 SCROLL remember/restore 行（默认关、零开销）。
