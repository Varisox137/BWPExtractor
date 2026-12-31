# 单区域 Atlas 多匹配兼容 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 让单区域 atlas 复用多区域评分器，并仅重算、合并 hero1/2/3 的 201 个 unsupported。

**Architecture:** 解析器仅放宽区域数量下限，评分算法不变。目标 atlas 在独立目录重算，验证后仅合并其报告与 summary 条目；原批次其他数据及人工进度保持不变。

**Tech Stack:** Python 3.12+、Pillow、pytest、现有 `match_spine_multi.py` 与 JSON 报告。

## Global Constraints

- 只修改 `parse_multi_atlas_geometry()` 的区域数量条件，其他几何和评分规则不变。
- 只处理 hero1/2/3 当前 unsupported 的 201 个 atlas。
- 不覆盖人工 saved、单图 exact、review-progress 或非目标 summary 条目。
- scenerio 的 58 区域特殊 atlas 不在本计划中。
- 测试命令：`uv run pytest -q`。

---

### Task 1: 允许单区域几何并验证评分

**Files:**
- Modify: `src/bwp_extractor/spine_multi_match.py`
- Test: `tests/test_spine_multi_match.py`

**Interfaces:**
- Consumes: 现有 `parse_multi_atlas_geometry(data: bytes)` 与 `score_multi_candidate()`。
- Produces: 单区域 `MultiAtlasGeometry`，结构与原有多区域结果一致。

- [ ] **Step 1: 添加单区域解析测试**

复用现有多区域 atlas fixture，将其缩减为一个 region，断言：

```python
geometry = parse_multi_atlas_geometry(data)
assert len(geometry.regions) == 1
assert geometry.page_size == (8, 8)
assert geometry.regions[0].packed_rect == (2, 2, 6, 6)
```

另保留零区域、越界和缺字段的 `ValueError("Unsupported multi atlas geometry")` 断言。

- [ ] **Step 2: 验证旧实现按预期失败**

Run: `uv run pytest -q tests/test_spine_multi_match.py -k "single_region"`
Expected: 单区域用例抛出 `Unsupported multi atlas geometry`，其他错误用例仍通过。

- [ ] **Step 3: 最小修改区域数量条件**

```python
if len(pages) != 1 or not regions:
    raise error
```

- [ ] **Step 4: 运行相关与全量测试**

Run: `uv run pytest -q tests/test_spine_multi_match.py && uv run pytest -q`
Expected: 全部通过。

- [ ] **Step 5: 提交**

```bash
git add src/bwp_extractor/spine_multi_match.py tests/test_spine_multi_match.py
git commit -m "fix: 允许单区域 atlas 使用多匹配"
```

### Task 2: 独立重算 201 个目标 atlas

**Files:**
- Create: `output/spine-single-region-hero1/`
- Create: `output/spine-single-region-hero2/`
- Create: `output/spine-single-region-hero3/`

**Interfaces:**
- Consumes: Task 1 的解析器，三个现有 `spine-multi-match-hero*` summary。
- Produces: 每个目标 atlas 的 `spine-multi-match.json/png`、exact 时的 atlas manifest，以及仅含目标项的实验 summary。

- [ ] **Step 1: 从原 summary 生成目标列表**

对每个 hero 选择 `status == "unsupported"` 的 atlas，断言数量为 41、93、67，总计 201；不根据文件名猜测目标。

- [ ] **Step 2: 分别运行 match_spine_multi.py**

使用 Python `subprocess.run([...], check=True)` 构造参数，避免 shell 转义。每个目标重复传入 `--atlas SIGNATURE`，并设置：

```text
--max-regions 0 --output output/spine-single-region-<hero>
```

输入资源分别为：

```text
output/animation-spine-hero1_20261222_041656
output/animation-spine-hero2_20261222_041926
output/animation-spine-hero3_20261222_042354
```

三个 hero 可独立后台运行，不启动同一 hero 的重复任务。

- [ ] **Step 3: 验证独立实验结果**

断言 201 个目标均有新 summary 条目，且不再出现因单区域数量产生的 unsupported；记录 exact、needs_review、error 分布及 `hero3/161ad1eb == exact/7b0400bf` 的样本结果。若有 error，先定位具体 atlas，不合并。

### Task 3: 备份、合并及不回归验证

**Files:**
- Modify: `output/spine-multi-match-hero1/reports/summary.json`
- Modify: `output/spine-multi-match-hero2/reports/summary.json`
- Modify: `output/spine-multi-match-hero3/reports/summary.json`
- Modify: 目标 atlas 的 `reports/spine-multi-match.json/png` 与 exact 时的 `manifest/names.json`
- Modify: 三个批次根 `manifest/names.json`

**Interfaces:**
- Consumes: Task 2 的独立实验报告。
- Preserves: 非目标 summary 条目、所有 `review-progress.json`、单图批次和原始资源。

- [ ] **Step 1: 备份合并前数据**

在 `output/review-progress-backups/single-region-multi-<时间戳>/` 按 hero 保存原 summary、根 names 和目标 atlas 的旧多匹配报告（存在时）。

- [ ] **Step 2: 仅合并目标条目和报告**

按原 summary 顺序，以实验条目替换 201 个目标条目。复制新 `spine-multi-match.json/png`；新结果为 needs_review 时删除目标 atlas 的旧多匹配 names，exact 时写入对应 names。根 names 按合并后全部 exact 重新生成。

使用 `collections.Counter` 重算 counts，并设置：

```python
summary["total_pairs"] = len(summary["pairs"])
summary["eligible"] = counts["exact"] + counts["needs_review"] + counts["unmatched"]
summary["exact_rate"] = counts["exact"] / summary["eligible"] if summary["eligible"] else 0
```

- [ ] **Step 3: 验证合并范围与一致性**

断言：

- 201 个目标均有新状态，非目标条目与备份逐字段一致。
- 三个 review-progress 的内容哈希未改变，单图 summary 与 names 未改变。
- 单图已有 exact 若同时产生多匹配 exact，则 selected 签名一致；分歧只报告，不覆盖单图。
- `hero3/161ad1eb` 保持 `exact/7b0400bf`。

- [ ] **Step 4: 实际复核与最终测试**

打开一个新增 needs_review 的 hero1 atlas，确认候选可滚动、可选择和播放。随后运行：

```bash
uv run pytest -q && git diff --check
```

Expected: 全部通过，无旧数据回归。

- [ ] **Step 5: 更新 README 并提交文档**

在匹配说明中注明单区域和多区域 atlas 均可使用多匹配评分器，提交：

```bash
git add README.md
git commit -m "docs: 说明单区域多匹配支持"
```
