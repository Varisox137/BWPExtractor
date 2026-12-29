# Spine Alpha Normalization Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** 在 Spine 复核组包时自动解除高置信度预乘 alpha，消除部件灰黑晕边。

**Architecture:** 独立 alpha 模块负责检测、像素转换和按哈希缓存；ReviewSession 只替换交给 build_spine_bundle 的图片路径。原始纹理管线不改。

**Tech Stack:** Python 3.12、Pillow、OutputStore、pytest、SpineViewerCLI。

## Global Constraints

- 保守识别，不把暗色直通图自动转换；不修改 raw/converted/manifest。
- 缓存按源 SHA-256 命名，预览与播放共用，不自动改变匹配候选或 saved。
- 可用 --no-unpremultiply 完整关闭。

### Task 1: Alpha 检测与缓存

**Files:**
- Create: `src/bwp_extractor/alpha.py`
- Create: `tests/test_alpha.py`

**Interfaces:**
- `is_likely_premultiplied(image: Image.Image) -> bool`
- `unpremultiply(image: Image.Image) -> Image.Image`
- `normalize_straight_alpha(source: Path, store: OutputStore, cache_prefix: str) -> tuple[Path, bool]`

- [x] **Step 1: 写失败测试**

构造 `(128,64,32,128)` 等预乘像素，断言转为 `(255,128,64,128)`；构造亮色直通和暗色直通，断言不自动处理。缓存测试断言第二次返回同一路径且内容稳定，源变化生成新哈希路径。

- [x] **Step 2: 运行测试确认失败**

Run: `uv run pytest -q tests/test_alpha.py`

- [x] **Step 3: 最小实现**

按设计阈值检测；整数舍入解除预乘；缓存为 `cache_prefix/sha256.png`，OutputStore 原子写入。

- [x] **Step 4: 聚焦验证**

Run: `uv run pytest -q tests/test_alpha.py`

### Task 2: 复核组包集成

**Files:**
- Modify: `src/bwp_extractor/review.py`
- Modify: `scripts/review_spine.py`
- Modify: `tests/test_review.py`
- Modify: `README.md`

- [x] **Step 1: 写失败测试**

将合成候选改为预乘 RGBA，执行 preview 后断言 curated 页面已解除预乘；`unpremultiply=False` 时保持原像素。CLI 解析 --no-unpremultiply 并传递。

- [x] **Step 2: 实现并回归**

ReviewSession 新增默认开启选项，在 _candidate_bundle 中替换图片路径。运行 `uv run pytest -q tests/test_alpha.py tests/test_review.py`。

- [x] **Step 3: 真实验收与文档**

重新导出 hero2 `01208fae + 405cf34a`，检查 28105 脸部与整体；原 converted SHA-256 必须保持 `66cb184db689730391dceca6cc885341814bcaf6f3df31252dd026f529ebe1cc`。README 记录识别条件、缓存和关闭参数。

- [x] **Step 4: 全量审查与提交**

Run: `uv run pytest -q && git diff --check`。代码审查后提交 `feat: 修复 Spine 部件预乘 alpha 黑边` 并推送。

验收记录：真实 `28105` 局部对照确认解除预乘后脸部灰黑晕边减轻，深色线条保留；新流程导出成功，原 converted SHA-256 保持不变。spine 直通样本跳过，hero1/hero3/scenerio 预乘样本识别处理。代码审查两轮修复暗色直通误判、全图元组内存、损坏缓存和源快照竞态；最终复审通过，全量 286 passed、1 skipped。
