# 输出素材去重与半自动候选复核 GUI 设计

日期：2026-12-22

## 目标

1. 对 `animation-*`、`spine-batch-*`、`spine-verify-*` 输出按内容去重，预计释放约 8.1 GiB，同时保持所有清单路径和资源引用有效。
2. 提供轻量 GUI，让用户按 atlas 快速浏览候选、选择贴图、保存进度并生成预览和 names.json，尽可能减少人工翻目录和点击次数。

## 方案选择

- 去重采用同卷硬链接，不采用删除整批结果或共享目录加符号链接。硬链接不会改变路径，也不会影响 SpineViewer、Pillow 或脚本读取。
- GUI 使用 Python 标准库 Tkinter 和现有 Pillow ImageTk，不新增 PySide6 等依赖。
- 去重与 GUI 解耦：去重只负责文件身份，GUI 只负责候选选择、预览和复核状态。

## 输出去重

新增 `scripts/dedup_output.py` 和可测试的 `dedup` 模块：

1. 仅扫描指定前缀目录，计算每个文件的 SHA-256，按内容分组。
2. 每组按稳定路径顺序选择规范副本；其余文件在同目录创建临时硬链接，再原子替换为规范副本。
3. 不改变目录结构、文件名、manifest、来源或原始 NPK，不删除任何文本报告。
4. 替换后逐项确认路径存在、内容 SHA-256 不变，第二次运行无新增可释放空间。
5. 写入 `reports/dedup.json`，包含文件数、规范副本数、重复 inode 数、估算释放字节和实际 inode 检查。

去重只处理普通文件，不跟随目录符号链接；任何异常保留原文件并继续其他项，最终非零汇总。原输入文件在哈希验证完成前不得修改。

## GUI 工作流

新增 `scripts/review_spine.py` 和独立 `review` 模块。

启动时选择一个批量输出目录，例如 `output/spine-batch-hero1`。顶部只显示一次 archive。

### 导航与候选

- 左侧为 atlas 列表，默认优先 `needs_review`，支持状态过滤和按 atlas/page 搜索。
- 右侧显示页面名、skeleton 签名、配对状态和 top 12 候选缩略图、bbox、position_error、size_error、score 与签名。
- 默认高亮第一名，可用鼠标或键盘直接选择。
- `←/→` 切换 atlas，`↑/↓` 切换候选，`Enter` 选择，`Ctrl+S` 保存并进入下一组，`Space` 生成预览，`F` 切换状态过滤。
- 已选状态保存在 `reports/review-progress.json`，重启后恢复。算法 exact 不因人工选择而改写。

### 保存与预览

- 保存时写入该 atlas 的 `manifest/names.json`，并更新 review-progress 中的 selected/page/status。
- `Ctrl+S` 完成保存后立即跳到下一个未复核 atlas，减少点击。
- `Space` 使用所选候选按 atlas 和 `recovered_label()` 独立组包，再调用 SpineViewerCLI 导出首帧并在 GUI 内显示；错误显示在状态栏，不中断浏览。
- 共享签名和同页名继续使用 atlas 消歧，不通过合并 names.json 强配。
- 需要连续播放时可再用已安装的 SpineViewer GUI 打开该组；GUI 本身不实现 Spine 渲染。

### 进度与统计

显示 `selected / needs_review / exact / unsupported / error` 计数，以及共享 exact 和高频第一候选提示。只有用户明确保存后才记为 selected，不把预览成功等同于人工通过。

## 测试与验收

- 合成文件验证硬链接 inode、内容、路径、幂等和异常保护。
- 模型测试覆盖过滤、导航、进度恢复、选择保存、标签消歧和预览错误隔离，不要求显示服务器。
- 对真实输出先执行去重，报告释放空间并抽查清单和 SpineViewer 文件路径。
- 启动真实 GUI 验证 atlas 切换、候选选择、保存和预览，不提交任何真实素材或进度文件。

## 边界

- 不重命名或移动资源路径，因此去重后现有工作流无需迁移。
- 不做自动内容正确性判断，GUI 只加速人工复核。
- 不实现多区域自动配对、BWPro 播放端或音频恢复。
