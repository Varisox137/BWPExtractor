# Field-only 高清晰导出与代码去重 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 合并重复的几何解析与来源收集逻辑，并将当前所有 `saved + exact` 数字动画导出为每组一个高清晰、可播放、透明的 `field.webm`。

**Architecture:** 旧单图几何解析委托给已支持单区域的多区域解析，但保留旧报告与评分行为。导出收集器统一读取单图/多图报告并去重；正式产物使用 schema 2、2048×2048、`view_scale=2`、VP9 Profile 0 `yuva420p`、CRF 4、透明背景，仅含 field 轨道。

**Tech Stack:** Python 3.12+、Pillow、SpineViewerCLI、imageio-ffmpeg、pytest。

## Global Constraints

- 不改写历史匹配报告、exact/saved 状态或原始 NPK 资源。
- 不合并两套评分器，只共享几何解析和导出收集逻辑。
- 每组只保留 `animation.json` 与 `field.webm`，移除 cut-in 文件、轨道、播放器按钮和 id-map 的 cutin 段。
- 保持 4 路并行、worker 隔离、共享 FFmpeg 环境、原子替换和错误 ID 对齐。
- 测试命令：`uv run pytest -q`；BWPro 文档修改不运行其卡牌测试，因为没有引擎或数据改动。

---

### Task 1: 旧单图解析复用多区域几何解析

**Files:**
- Modify: `src/bwp_extractor/spine_match.py`
- Test: `tests/test_spine_match.py`
- Test: `tests/test_spine_multi_match.py`

**Interfaces:**
- Consumes: `parse_multi_atlas_geometry(data: bytes)`。
- Preserves: `parse_atlas_geometry(data: bytes) -> AtlasGeometry`，以及旧单图对多区域、旋转、trim 的 unsupported 判定。

- [ ] **Step 1: 运行现有解析测试作为基线**

Run: `uv run pytest -q tests/test_spine_match.py tests/test_spine_multi_match.py`
Expected: 全部通过。

- [ ] **Step 2: 将 parse_atlas_geometry 改为多区域解析的兼容包装**

调用 `parse_multi_atlas_geometry()`，要求 `len(regions) == 1`，再保留旧限制：不得旋转、`size == orig`、`offset == (0, 0)`。任一失败统一抛出 `ValueError("Unsupported atlas geometry")`。不得改变返回字段。

- [ ] **Step 3: 重跑解析与全量测试**

Run: `uv run pytest -q tests/test_spine_match.py tests/test_spine_multi_match.py && uv run pytest -q`
Expected: 全部通过，无报告行为变化。

- [ ] **Step 4: 提交**

```bash
git add src/bwp_extractor/spine_match.py
git commit -m "refactor: 复用统一 atlas 几何解析"
```

### Task 2: 统一 saved/exact 来源收集

**Files:**
- Modify: `src/bwp_extractor/bwpro_export.py`
- Test: `tests/test_bwpro_export.py`

**Interfaces:**
- Produces: 单图/多图统一的 `_match_report(batch: Path, atlas: str) -> dict`。
- Preserves: `AnimationSource`、`SourceCollection`、saved 优先、批次声明顺序、数字 ID 去重及 skipped/duplicates/non_numeric 报告。

- [ ] **Step 1: 添加单图 exact 与 saved 收集测试**

在现有收集测试中增加一个 `spine-batch-hero1`：`spine-image-match.json` 的 exact 页面为 `18909.png`，另一个 review-progress saved 页面为 `18910.png`。断言二者均进入 sources，且与现有多图 ID 去重。

- [ ] **Step 2: 验证旧实现失败**

Run: `uv run pytest -q tests/test_bwpro_export.py -k collect`
Expected: 单图来源未被收集。

- [ ] **Step 3: 合并报告读取与来源追加逻辑**

`BATCHES` 同时包含五个 `spine-batch-*` 和五个正式 `spine-multi-match-*`，复用现有 RESOURCE_ROOTS。`_match_report()` 优先读取 `spine-image-match.json`，否则读取 `spine-multi-match.json`。saved/exact 共用一个来源追加函数，避免两套数字去重分支。

- [ ] **Step 4: 运行相关测试**

Run: `uv run pytest -q tests/test_bwpro_export.py`
Expected: 全部通过。

- [ ] **Step 5: 提交**

```bash
git add src/bwp_extractor/bwpro_export.py tests/test_bwpro_export.py
git commit -m "refactor: 统一单图与多图动画来源收集"
```

### Task 3: field-only、schema 2 与高清参数

**Files:**
- Modify: `src/bwp_extractor/bwpro_export.py`
- Modify: `scripts/export_bwpro_animations.py`
- Modify: `tests/test_bwpro_export.py`
- Modify: `README.md`
- Modify: `D:/Programming/BWPro/docs/animation-integration-plan.md`

**Interfaces:**
- Produces: `select_field_track(names: list[str]) -> str`。
- Produces: schema 2 manifest，包含 `pixel_format: yuva420p`、`view_size: [2048, 2048]`、`crf: 4` 和唯一 `field` 轨道。
- Preserves: 人工 id-map 的 field/card_art 及其他内容，仅移除 cutin 段。

- [ ] **Step 1: 更新失败测试**

断言只调用一次 WebM 导出，命令包含 `w=2048,h=2048`、`yuva420p`、`#00000000`、`-crf 4`；清单只有 field，`source_rect` 为 `[0, 0, 2048, 2048]`。schema 1 或缺少新参数的清单必须重导。原子替换后不得存在 cutin.webm，播放器和 id-map 不含 cutin。

- [ ] **Step 2: 验证旧实现失败**

Run: `uv run pytest -q tests/test_bwpro_export.py`
Expected: 双轨道、1024 视窗、CRF 8 和 schema 1 断言失败。

- [ ] **Step 3: 实现 field-only 和 schema 2**

将 `FIXED_VIEW` 改为 `w=2048,h=2048,x=0,y=0,s=1`，CRF 改为 4。仅导出优先 `battlestand`、其次 `idle1`、最后第一项的 field。完整性检查要求 schema 2 和新参数。临时目录原子替换以移除旧 cutin。播放器每次重新生成且只保留“在场”按钮。

- [ ] **Step 4: 更新文档并运行全量测试**

README 和 BWPro 接入计划改为单 field、2048、CRF 4、schema 2，删除 cut-in 实施入口，保留人工 ID 映射要求。

Run: `uv run pytest -q && git diff --check`
Expected: 全部通过。

- [ ] **Step 5: 提交**

BWPExtractor：`refactor: 统一高清 field 动画导出格式`。
BWPro：`docs: 更新 field 动画接入计划`。
两个提交分别推送。

### Task 4: 全量重导与验收

**Files:**
- Modify: `output/bwpro-animations/**`

**Interfaces:**
- Consumes: 当前所有批次 saved/exact。
- Produces: 每个资源一个 `field.webm` 和 schema 2 manifest，以及全局播放器、索引、id-map 和报告。

- [ ] **Step 1: 小样本验证**

对 `18909` 单图与 `28105` 多部件做实际导出，检查 VP9 Profile 0、2048×2048、alpha `(0, 255)`、完整解码和 Windows 媒体播放器画面。

- [ ] **Step 2: 启动全量导出**

Run: `uv run python scripts/export_bwpro_animations.py --output-root output --output output/bwpro-animations --viewer .tools/SpineViewer/SpineViewerCLI.exe --workers 4`

已有 schema 2 完整项可 skipped，其余全部重导。导出前记录当前来源总数，以最终收集结果为准，不硬编码 1057。

- [ ] **Step 3: 核对报告和文件**

断言 failed=0、results 与来源数一致、ID 唯一；每项仅有 animation.json 和 field.webm，不存在 cutin.webm；animations.json 与结果一致，id-map 不含 cutin。

- [ ] **Step 4: 抽查与最终状态检查**

抽查单图、多部件、常规异画、涂鸦异画和协战资源的完整解码、尺寸、alpha 与系统播放器实际画面。检查 `git status`，删除本次临时实验文件，不删除报告或正式产物。
