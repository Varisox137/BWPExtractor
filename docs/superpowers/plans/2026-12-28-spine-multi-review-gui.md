# Spine Multi Review GUI Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** 让现有候选复核 GUI 读取并保存多区域联合匹配结果，保持 top1 仅高亮、不自动保存。

**Architecture:** `ReviewSession` 在单项报告加载处识别 single/multi 格式并附加 match_type；Tkinter 仅按 match_type 格式化候选指标。组包、保存、播放与进度层复用现有实现。

**Tech Stack:** Python 3.12、Tkinter、Pillow、pytest、SpineViewerCLI。

## Global Constraints

- 不引入 probable 或新的自动接受规则，不修改算法 exact。
- 单区域行为与字段保持兼容；多区域复用整页 atlas 组包。
- 不写 batch 根 names，真实 output/progress 不入库。

---

### Task 1: 多格式报告与候选指标

**Files:**
- Modify: `src/bwp_extractor/review.py`
- Modify: `scripts/review_spine.py`
- Modify: `tests/test_review.py`

**Interfaces:**
- `ReviewSession.items[*]["match_type"]` 为 `single` 或 `multi`。
- `format_candidate_details(candidate: dict, match_type: str) -> str` 供 GUI 和测试共用。

- [x] **Step 1: 写失败测试**

将合成单项报告重命名为 `spine-multi-match.json`，候选替换为 `missing_regions=0、matched_regions=7、region_error=8、outside_alpha=31、outside_ratio=0.0001`。断言 session 识别 multi、默认 candidate_index=0 且 progress 为空；格式化文本包含 `missing=0`、`matched=7`、`region_error=8`、`outside=0.01%`；保存后仍写 atlas names 和 selected。

```python
assert session.current["match_type"] == "multi"
assert session.candidate_index == 0
assert session.progress["selections"] == {}
assert "outside=0.01%" in format_candidate_details(candidate, "multi")
```

- [x] **Step 2: 运行测试确认先失败**

Run: `uv run pytest -q tests/test_review.py -k 'multi'`
Expected: FAIL，缺少 match_type 或多格式读取。

- [x] **Step 3: 最小实现**

单项加载优先 `spine-image-match.json`，否则 `spine-multi-match.json`，合并时设置 match_type。GUI 用独立格式化函数按字段类型输出，保留原单区域文本。

- [x] **Step 4: 聚焦回归**

Run: `uv run pytest -q tests/test_review.py`
Expected: 全部通过。

---

### Task 2: 真实验收与文档

**Files:**
- Modify: `README.md`
- Modify: `docs/superpowers/plans/2026-12-28-spine-multi-review-gui.md`

- [x] **Step 1: 真实多区域预览**

用 `output/spine-multi-match-spine` 和 `output/animation-spine_20261222_134859` 加载 `003a3afd`，确认 top1 为 `a49e939e`，页面为 `saishi2.png`；调用 query/export，检查 PNG 和组包文件，不自动写 selected。

- [x] **Step 2: 文档与全量验证**

README 增加多区域批次启动命令、候选指标和 top1 不自动保存说明。运行 `uv run pytest -q && git diff --check`，执行只读代码审查并处理 Critical/Important。

- [x] **Step 3: 提交推送**

```bash
git add src/bwp_extractor/review.py scripts/review_spine.py tests/test_review.py README.md docs/superpowers/specs/2026-12-28-spine-multi-review-gui-design.md docs/superpowers/plans/2026-12-28-spine-multi-review-gui.md
git commit -m "feat: 在复核 GUI 中支持多区域候选"
git push
```

验收记录：真实 `003a3afd` 自动识别 multi，top1 为 `a49e939e`，页面为 `saishi2.png`；SpineViewer 查询和首帧导出成功，圆环与灯笼部件渲染正常，preview 未写 progress。隔离真实保存/恢复通过。代码审查无 Critical/Important；补充双格式优先级和多区域重启恢复测试。
