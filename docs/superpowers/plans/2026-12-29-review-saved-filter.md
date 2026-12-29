# Review Saved Filter Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** 将人工保存项从 needs_review 移到 saved 过滤器，并正确恢复候选索引。

**Architecture:** 仅在 ReviewSession.filtered_items 增加人工进度维度，GUI 共用统一过滤器列表；不改报告或保存格式。

**Tech Stack:** Python 3.12、Tkinter、pytest。

## Global Constraints

- 不改算法 exact/status，不迁移 progress，不影响单区域与多区域预览。
- 默认 needs_review 只显示未人工确认项，saved 只显示 progress 中已有项。

### Task 1: Saved 过滤

**Files:**
- Modify: `src/bwp_extractor/review.py`
- Modify: `scripts/review_spine.py`
- Modify: `tests/test_review.py`
- Modify: `README.md`

- [x] **Step 1: 写失败测试**

保存第一个 needs_review 后，断言它不在 needs_review、在 saved；第二个未保存项成为默认第一项。全部保存后 needs_review 为空。恢复时若上次 atlas 已被过滤，candidate_index 必须为 0。

- [x] **Step 2: 运行测试确认失败**

Run: `uv run pytest -q tests/test_review.py -k 'saved_filter'`

- [x] **Step 3: 最小实现**

在 filtered_items 中特判 needs_review/saved；set_filter 和 GUI values/cycle 加入 saved；恢复索引仅在 atlas 仍存在时恢复。

- [x] **Step 4: 验证和文档**

Run: `uv run pytest -q tests/test_review.py && uv run pytest -q && git diff --check`。README 增加 saved 说明，代码审查后提交推送。

验收记录：真实 spine 多区域批次的 progress 与 saved 集合一致，和 needs_review 无交集；全部 105 个 needs_review 已人工确认后默认列表为空。代码审查发现空列表方向键异常，已补保护和 F 循环、鼠标候选恢复测试。其他 hero1/hero2/hero3/scenerio 各生成 20 组多区域候选，error 均为 0。
