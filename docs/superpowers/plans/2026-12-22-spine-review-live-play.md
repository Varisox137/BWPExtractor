# Spine Review Live Play Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** 在复核 GUI 中通过按钮或 `P` 键，用当前候选自动组包并非阻塞打开 SpineViewer GUI 播放动画。

**Architecture:** `ReviewSession` 共用候选组包逻辑，分别提供给现有 CLI 首帧导出和新的 GUI `Popen` 播放。Tkinter 只增加操作入口与错误状态，不实现 Spine 渲染，不改变保存语义。

**Tech Stack:** Python 3.12、Tkinter、pytest、SpineViewer/SpineViewerCLI 0.17.0。

## Global Constraints

- 保留 `Space` 首帧预览；播放不写 names、不改 selected、不跳组、不关闭静态预览。
- 所有子进程使用参数数组；GUI 启动必须非阻塞。
- 默认 GUI 为 CLI 同目录 `SpineViewer.exe`，`--spine-viewer-gui` 可覆盖；不新增依赖。
- 共享签名和同页名继续使用稳定 `recovered_label()`，真实素材与进度不入库。

---

### Task 1: 当前候选实时播放

**Files:**
- Modify: `src/bwp_extractor/review.py`
- Modify: `scripts/review_spine.py`
- Modify: `tests/test_review.py`
- Modify: `README.md`

**Interfaces:**
- Produces: `ReviewSession(batch, resources=None, viewer=None, viewer_gui=None)`。
- Produces: `ReviewSession.play() -> Path`，返回已加载的 `.skel` 路径。
- Consumes: 现有 `ReviewSession.preview() -> str`，行为保持不变。

- [x] **Step 1: 写播放失败测试**

```python
def test_review_play_launches_gui_with_selected_candidate(tmp_path: Path, monkeypatch):
    batch, resources = make_review_batch(tmp_path)
    cli = tmp_path / "SpineViewerCLI.exe"
    gui = tmp_path / "SpineViewer.exe"
    cli.write_bytes(b"cli")
    gui.write_bytes(b"gui")
    selected = resources / "converted/sample.npk/cccccccc.png"
    selected.write_bytes(b"selected-candidate")
    calls = []
    monkeypatch.setattr(
        "bwp_extractor.review.subprocess.Popen",
        lambda command, **kwargs: calls.append((command, kwargs)),
    )
    session = ReviewSession(batch, resources, cli)
    session.candidate_index = 1

    skel = session.play()

    assert calls[0][0] == [str(gui), str(skel)]
    assert calls[0][1]["cwd"] == gui.parent
    assert (skel.parent / "page-aaaaaaaa.png").read_bytes() == b"selected-candidate"
    assert session.progress["selections"] == {}
    assert not (batch / "aaaaaaaa/manifest/names.json").exists()
```

另测缺失 GUI 抛出含 `SpineViewer GUI` 的 `ValueError`，以及 `ReviewApp.play()` 成功显示 skeleton 名、启动异常写入状态栏。

- [x] **Step 2: 运行测试确认先失败**

Run: `uv run pytest -q tests/test_review.py -k 'play_launches or play_requires or app_play'`
Expected: FAIL，提示 `ReviewSession` 没有 `play` 或 GUI 参数行为不符合断言。

- [x] **Step 3: 实现共用组包与非阻塞播放**

将 `preview()` 中 atlas/skeleton/image 读取和 `build_spine_bundle()` 抽成 `_candidate_bundle() -> tuple[Path, Path, str]`，依次返回 skel、atlas、label；`preview()` 的 query/export 代码保持原样。

```python
def play(self) -> Path:
    try:
        skel, _, _ = self._candidate_bundle()
        if not self.viewer_gui.is_file():
            raise ValueError(f"SpineViewer GUI not found: {self.viewer_gui}")
        subprocess.Popen(
            [str(self.viewer_gui), str(skel)],
            cwd=self.viewer_gui.parent,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return skel
    except Exception as exc:
        self.current["error"] = f"{type(exc).__name__}: {exc}"
        raise
```

构造器新增 `viewer_gui`，默认 `self.viewer.with_name("SpineViewer.exe")`。

- [x] **Step 4: 接入 GUI 操作与文档**

顶部增加 `播放当前候选 (P)` 按钮并绑定 `p` 到 `ReviewApp.play()`；成功时状态栏显示 skeleton 文件名，预期异常只写状态栏。`main()` 增加 `--spine-viewer-gui` 并传给 session。README 说明 P/按钮、路径参数、与 Space 的区别，以及重复播放会在 SpineViewer 中加载并选中新模型。

- [x] **Step 5: 运行聚焦与全量测试**

Run: `uv run pytest -q tests/test_review.py`
Expected: 全部通过。

Run: `uv run pytest -q && git diff --check`
Expected: 全部通过且无 whitespace error。

- [x] **Step 6: 真实动画验收并提交**

用 `output/spine-batch-hero1` 和 `output/animation-spine-hero1_20261222_041656` 启动复核 GUI，对 `001bc587 + d41f1db8` 调用播放，确认 `.tools/SpineViewer/SpineViewer.exe` 加载 `17709.skel` 且日志无加载错误。随后提交源码、测试、README 和本计划：

```bash
git add src/bwp_extractor/review.py scripts/review_spine.py tests/test_review.py README.md docs/superpowers/plans/2026-12-22-spine-review-live-play.md
git commit -m "feat: 支持播放当前 Spine 候选"
git push
```

验收记录：新增播放测试先 RED 后 GREEN；复核测试 26 passed，全量 257 passed、1 skipped，`git diff --check` 通过。真实 `001bc587 + d41f1db8` 已请求 SpineViewer 加载 `17709.skel`，日志无错误；WPF/SFML 窗口自动截图不可靠，连续动画画面由用户目测确认。代码审查及修复复审通过，按钮聚焦时 `Space` 双重触发已修复。
