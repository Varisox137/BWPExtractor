# Spine 候选实时播放设计

日期：2026-12-22

## 目标

在现有半自动复核 GUI 中增加“播放当前候选”操作：自动用当前 atlas、skeleton 和所选贴图组包，启动 SpineViewer GUI 加载该 skeleton，让用户直接根据连续动画效果选择候选。现有 `Space` 首帧预览和人工保存语义不变。

## 方案

采用外部 SpineViewer GUI，不在 Tkinter 中实现 Spine 渲染，也不先转码 GIF/WebP。SpineViewer 0.17.0 支持 `SpineViewer.exe <skel路径>`；已有实例会通过命名管道接收路径，加载并选中新模型。

备选方案中，导出 GIF/WebP 会增加转码等待且仍需实现 Tkinter 动图播放；内嵌 Spine 渲染会引入大型运行时依赖。两者均不符合快速人工筛选的目标。

## 实现

- `ReviewSession` 抽出当前候选组包逻辑，供首帧预览和实时播放共用，继续使用稳定 `recovered_label()` 和 `build_spine_bundle()`。
- 新增 `play()`：检查组包完整性及 GUI 可执行文件，使用参数数组 `subprocess.Popen([SpineViewer.exe, skel])` 非阻塞启动，返回加载的 skeleton 路径。
- GUI 默认可执行文件为现有 `SpineViewerCLI.exe` 同目录的 `SpineViewer.exe`，新增 `--spine-viewer-gui` 覆盖路径；原 `--spine-viewer` 仍只指定 CLI。
- 顶部增加“播放当前候选 (P)”按钮和 `P` 快捷键。搜索框、过滤器获得焦点时，`P` 仍作为普通输入，不触发播放。
- 播放不写 names、不改 selected、不跳组，也不关闭已有首帧预览。缺少资源、候选或可执行文件，以及组包/启动失败时，错误显示在状态栏。
- SpineViewer 的模型列表由其自身管理；重复播放会加载并选中新模型，不自动删除查看器中的旧模型。状态栏只表示已发起加载请求；快速预览模式会忽略外部添加，使用时应切回普通模式。

## 验证

- 合成测试验证当前候选组包、GUI 路径覆盖、`Popen` 参数、非阻塞调用和异常隔离。
- 回归测试确认 `Space` 仍调用 CLI 查询并导出首帧，播放不保存人工选择。
- 用真实 `001bc587 + d41f1db8` 启动复核 GUI 和 SpineViewer，确认 `17709` 动画可播放且切换候选后新模型被加载。
- 更新 README 的按钮、快捷键、GUI 路径参数和模型列表行为，运行完整 pytest 与 `git diff --check`。
