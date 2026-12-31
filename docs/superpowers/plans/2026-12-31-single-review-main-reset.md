# 单图候选复核与 main Saved 重置 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 让全部单图候选可滚动审查，在 `needs_review` 中全局排除已 `exact/saved` 图片，并仅撤销 `spine-batch-main` 的 3 个人工 saved。

**Architecture:** `ReviewSession` 统一提供完整且按当前过滤规则可见的候选列表，原始报告保持不变。Tkinter 使用 Canvas + 垂直 Scrollbar 展示全部候选；导出在全量列表中查找已保存签名。main 重置只修改人工进度和人工生成的 atlas 映射，保留所有 exact。

**Tech Stack:** Python 3.12+、Tkinter、pytest、现有 JSON 报告。

## Global Constraints

- 不修改 `spine-image-match.json` 或 `spine-multi-match.json` 的原始候选数据。
- `needs_review` 排除所有 `spine-batch-*` 与 `spine-multi-match-*` 的 exact 和人工 saved 签名；其他过滤视图使用完整候选。
- main 的 22 个 exact、根 `manifest/names.json` 和 summary 均不得改变。
- 测试命令：`uv run pytest -q`。
- 每项代码改动先写失败测试，再做最小实现。

---

### Task 1: 完整候选与全局已用图片排除

**Files:**
- Modify: `src/bwp_extractor/review.py`
- Modify: `src/bwp_extractor/bwpro_export.py`
- Modify: `scripts/review_spine.py`
- Test: `tests/test_review.py`
- Test: `tests/test_bwpro_export.py`

**Interfaces:**
- Produces: `ReviewSession.visible_candidates -> list[dict]`，在 `needs_review` 下过滤全局已用签名，其他过滤返回全部候选。
- Produces: `ReviewSession.used_candidates: set[str]`，初始化时加载，人工保存后立即加入新签名。
- Consumes: 现有 `ReviewSession.current["candidates"]`、`reports/summary.json`、`reports/review-progress.json`。

- [ ] **Step 1: 将 Top 12 测试改为第 13 项可用，并添加 exact/saved 排除测试**

```python
def test_review_candidate_selection_navigation_and_save_allow_all_candidates(tmp_path: Path):
    batch, resources = make_review_batch(tmp_path)
    session = ReviewSession(batch, resources)
    session.current["candidates"] = [
        {"signature": f"{index + 1:08x}", "bbox": [0, 0, 1, 1], "score": index,
         "position_error": 0, "size_error": 0}
        for index in range(13)
    ]
    session.candidate_index = 12
    assert session.selected_candidate == "0000000d"
    session.move_candidate(1)
    assert session.candidate_index == 12
    session.save_selection()
    assert session.progress["selections"]["aaaaaaaa"]["selected_index"] == 12
```

另建测试：当前批次 exact 使用 `cccccccc`，另一 `spine-batch-other` 的人工 saved 使用 `dddddddd`，则当前 `needs_review` 的 `visible_candidates == []`；切到 `all` 后恢复两个候选。

- [ ] **Step 2: 运行测试并确认因 Top 12 截断和缺少过滤而失败**

Run: `uv run pytest -q tests/test_review.py -k "allow_all_candidates or excludes_used_candidates"`
Expected: FAIL，第 13 项被截断或已用签名仍可见。

- [ ] **Step 3: 实现 visible_candidates 和全局已用集合**

```python
@property
def visible_candidates(self) -> list[dict]:
    candidates = self.current["candidates"]
    if self.filter != "needs_review":
        return candidates
    return [candidate for candidate in candidates
            if candidate["signature"] not in self.used_candidates]
```

初始化时读取本批次及同级 `spine-batch-*`、`spine-multi-match-*` 的 exact selected 与 saved selections。`selected_candidate`、`move_candidate`、GUI 和导出统一使用完整可见列表，删除所有 `[:12]`。`save_selection()` 成功后执行 `self.used_candidates.add(selected)`。

- [ ] **Step 4: 运行相关测试**

Run: `uv run pytest -q tests/test_review.py tests/test_bwpro_export.py`
Expected: PASS；原有需要在 exact/saved 图片上播放的测试显式切换 `set_filter("all")`。

- [ ] **Step 5: 提交**

```bash
git add src/bwp_extractor/review.py src/bwp_extractor/bwpro_export.py scripts/review_spine.py tests/test_review.py tests/test_bwpro_export.py
git commit -m "feat: 开放全部候选并排除已用图片"
```

### Task 2: 候选区域垂直滚动

**Files:**
- Modify: `scripts/review_spine.py`
- Test: `tests/test_review.py`

**Interfaces:**
- Consumes: Task 1 的 `ReviewSession.visible_candidates`。
- Produces: `ReviewApp.candidate_canvas`、`ReviewApp.candidate_scrollbar`，候选全部创建在 Canvas 内嵌 Frame 中。

- [ ] **Step 1: 添加候选布局与第 13 项选择测试**

将旧 `test_review_app_choose_candidate_clamps_to_top12` 改为：

```python
def test_review_app_choose_candidate_accepts_all_candidates():
    app = ReviewApp.__new__(ReviewApp)
    app.session = SimpleNamespace(visible_candidates=[{} for _ in range(13)], candidate_index=0)
    app.refresh = lambda: None
    app.choose_candidate(12)
    assert app.session.candidate_index == 12
```

- [ ] **Step 2: 运行测试并确认旧实现失败**

Run: `uv run pytest -q tests/test_review.py -k "accepts_all_candidates"`
Expected: FAIL，索引被限制为 11。

- [ ] **Step 3: 用 Canvas 和 Scrollbar 替换直接平铺的候选 Frame**

```python
self.candidate_canvas = tk.Canvas(body, highlightthickness=0, bg="#f7f8fa")
self.candidate_scrollbar = ttk.Scrollbar(body, orient="vertical", command=self.candidate_canvas.yview)
self.candidate_canvas.pack(side="left", fill="both", expand=True)
self.candidate_scrollbar.pack(side="right", fill="y")
self.candidates = ttk.Frame(self.candidate_canvas)
self.candidate_window = self.candidate_canvas.create_window((0, 0), window=self.candidates, anchor="nw")
self.candidates.bind("<Configure>", lambda _event: self.candidate_canvas.configure(
    scrollregion=self.candidate_canvas.bbox("all")))
self.candidate_canvas.bind("<Configure>", lambda event: self.candidate_canvas.itemconfigure(
    self.candidate_window, width=event.width))
```

保留现有按钮布局，但遍历 `visible_candidates`，不再截断。刷新后重设 `scrollregion`。

- [ ] **Step 4: 运行测试并启动 main 复核界面做实际检查**

Run: `uv run pytest -q tests/test_review.py`
Expected: PASS。

Run: `uv run python scripts/review_spine.py output/spine-batch-main --resources output/animation-spine_20261222_134859 --spine-viewer .tools/SpineViewer/SpineViewerCLI.exe --spine-viewer-gui .tools/SpineViewer/SpineViewer.exe`
Expected: 右侧候选超过一屏时垂直滚动条可用，第 13 项及之后可见且可选择。

- [ ] **Step 5: 提交**

```bash
git add scripts/review_spine.py tests/test_review.py
git commit -m "fix: 支持滚动查看全部 Spine 候选"
```

### Task 3: 仅撤销 main 的人工 Saved 并更新文档

**Files:**
- Modify: `output/spine-batch-main/reports/review-progress.json`
- Delete: `output/spine-batch-main/ae838c33/manifest/names.json`
- Delete: `output/spine-batch-main/0359637a/manifest/names.json`
- Delete: `output/spine-batch-main/04975101/manifest/names.json`
- Modify: `README.md`

**Interfaces:**
- Consumes: main 当前三个人工 saved：`ae838c33`、`0359637a`、`04975101`。
- Preserves: 22 个 exact、summary、根 `manifest/names.json`、全部原始匹配报告。

- [ ] **Step 1: 备份将修改的人工数据**

在 `output/review-progress-backups/spine-batch-main-<时间戳>/` 保存原 `reports/review-progress.json` 和三个人工 `manifest/names.json`，保持相对目录结构。

- [ ] **Step 2: 只清空 main 人工选择与人工映射**

将 `review-progress.json` 写为：

```json
{"archive": "spine.npk", "selections": {}}
```

仅删除上述三个 atlas 的 `manifest/names.json`。不得修改 exact 的 atlas manifest、根映射、summary 或匹配报告。

- [ ] **Step 3: 验证重置范围**

使用 Python 断言：

```python
progress = json.loads(Path("output/spine-batch-main/reports/review-progress.json").read_text(encoding="utf-8"))
summary = json.loads(Path("output/spine-batch-main/reports/summary.json").read_text(encoding="utf-8"))
assert progress["selections"] == {}
assert summary["counts"]["exact"] == 22
assert summary["counts"]["needs_review"] == 78
assert len(json.loads(Path("output/spine-batch-main/manifest/names.json").read_text(encoding="utf-8"))) == 22
for atlas in ("ae838c33", "0359637a", "04975101"):
    assert not Path(f"output/spine-batch-main/{atlas}/manifest/names.json").exists()
```

- [ ] **Step 4: 更新 README 并运行全量测试**

在复核界面说明中补充：全部候选可滚动查看，`needs_review` 全局排除 exact/saved，saved 在独立过滤中查看。

Run: `uv run pytest -q && git diff --check`
Expected: 全部测试通过，无 diff 格式错误。

- [ ] **Step 5: 提交文档与代码收尾**

```bash
git add README.md
git commit -m "docs: 更新 Spine 候选复核说明"
```
