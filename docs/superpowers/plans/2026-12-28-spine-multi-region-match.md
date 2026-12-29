# Spine Multi Region Match Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** 实现独立的单页多区域 atlas 整页联合匹配实验，输出候选指标与诊断图，不修改现有匹配结果。

**Architecture:** 新模块 `spine_multi_match.py` 负责完整几何解析、候选评分、批处理和报告；薄脚本只解析参数。现有 manifest、OutputStore、parse_atlas 和 safe_atlas_page 作为输入与存储边界，现有单区域模块不改。

**Tech Stack:** Python 3.12、Pillow、pytest、现有 OutputStore。

## Global Constraints

- 只读输入，不写 names，不改现有单区域报告、原始 NPK 或人工进度。
- `rotate: true` 必须使用交换后的打包宽高；只接受单页面、至少两个区域。
- 只有唯一零误差候选报告 exact；几何 exact 不等于语义正确。
- 单项错误继续，报告完整持久化；真实素材和实验 output 不入库。

---

### Task 1: 多区域解析与联合评分

**Files:**
- Create: `src/bwp_extractor/spine_multi_match.py`
- Create: `tests/test_spine_multi_match.py`

**Interfaces:**
- Produces: `parse_multi_atlas_geometry(data: bytes) -> MultiAtlasGeometry`。
- Produces: `score_multi_candidate(path: Path, geometry: MultiAtlasGeometry) -> MultiImageCandidate | None`。
- `MultiAtlasGeometry` 包含 page、page_size、regions；region 包含 name、xy、size、orig、offset、rotate 和 packed_rect。

- [x] **Step 1: 写解析和评分失败测试**

构造两个区域的 atlas，其中一个 `rotate: false`、`size: 4,6`，另一个 `rotate: true`、`size: 5,3`；断言第二个 `packed_rect` 使用宽 3、高 5。构造正确 PNG 后另写区域外像素，断言正确图 `region_error == 0`、`outside_alpha == 0`，污染图相应指标增加。

```python
def test_score_multi_candidate_uses_packed_rotation_and_outside_alpha(tmp_path: Path):
    geometry = parse_multi_atlas_geometry(make_multi_atlas())
    correct = write_geometry_image(tmp_path / "correct.png", geometry)
    result = score_multi_candidate(correct, geometry)
    assert geometry.regions[1].packed_rect == (4, 0, 7, 5)
    assert result.region_error == 0
    assert result.missing_regions == 0
    assert result.outside_alpha == 0
    with Image.open(correct) as source:
        image = source.convert("RGBA")
        image.putpixel((7, 0), (255, 255, 255, 255))
        image.save(tmp_path / "outside.png")
    polluted = score_multi_candidate(tmp_path / "outside.png", geometry)
    assert polluted.outside_alpha == 255
```

另测 trim/offset 不改变 packed_rect、页面尺寸不符返回 None、单页单区域和缺字段抛 `ValueError("Unsupported multi atlas geometry")`。

- [x] **Step 2: 运行测试确认先失败**

Run: `uv run pytest -q tests/test_spine_multi_match.py`
Expected: FAIL，提示模块不存在。

- [x] **Step 3: 实现解析与评分**

按设计解析区域属性；`packed_size = (height, width)` 当 rotate 为真，否则为 `(width, height)`。用 Pillow alpha bbox 计算 missing、matched 和 region_error，用矩形并集的反 mask 与 alpha 相乘统计 outside_alpha。排序键固定为：

```python
(candidate.missing_regions, candidate.outside_alpha,
 candidate.region_error, -candidate.matched_regions, candidate.signature)
```

- [x] **Step 4: 运行聚焦测试**

Run: `uv run pytest -q tests/test_spine_multi_match.py`
Expected: 全部通过。

---

### Task 2: 批处理、诊断图与薄脚本

**Files:**
- Modify: `src/bwp_extractor/spine_multi_match.py`
- Create: `scripts/match_spine_multi.py`
- Modify: `tests/test_spine_multi_match.py`

**Interfaces:**
- Produces: `SpineMultiMatcher(extract_root, output).run(atlas_signature, archive=None) -> dict`。
- Produces: `SpineMultiBatch(extract_root, output).run(atlases=(), limit=20, max_regions=20) -> dict`。
- CLI: `match_spine_multi.py EXTRACT_ROOT --output OUTPUT [--atlas SIG ...] [--limit N] [--max-regions N]`。

- [x] **Step 1: 写批处理失败测试**

用合成 manifest/run.json 创建唯一配对、正确图片、近似图片和错误 atlas，断言：唯一零误差为 exact；输出 JSON/PNG/summary；不写 names；错误继续且 eligible 不含 unsupported/error；显式 atlas 不受 limit 限制。

- [x] **Step 2: 运行新增测试确认先失败**

Run: `uv run pytest -q tests/test_spine_multi_match.py -k 'batch or matcher or cli'`
Expected: FAIL，提示 matcher/batch/script 接口不存在。

- [x] **Step 3: 实现报告和诊断图**

复用 manifest 的 raw_path/converted_path/archive/signature/status。单项输出 `reports/spine-multi-match.json` 和 `.png`，根输出 `reports/summary.json`。诊断图对 top12 绘制绿色 expected 矩形及签名、missing、region_error、outside_ratio。summary 使用 exact/needs_review/unmatched/unsupported/skipped/error 计数，eligible 只含前三项。

- [x] **Step 4: 实现 CLI 并复跑**

脚本使用 argparse 参数数组入口，打印 summary JSON；任何 item error 返回 1，否则 0。运行 `uv run pytest -q tests/test_spine_multi_match.py`。

---

### Task 3: 真实实验与交付

**Files:**
- Modify: `README.md`
- Modify: `docs/superpowers/plans/2026-12-28-spine-multi-region-match.md`

- [x] **Step 1: 全量验证**

Run: `uv run pytest -q && git diff --check`
Expected: 全绿且无 whitespace error。

- [x] **Step 2: 真实样本实验**

在 `output/animation-spine_20261222_134859` 运行默认 20 组，记录 counts、耗时和唯一 exact 数；检查 top 候选诊断图。另选至少一个超过 20 区域的 atlas 验证旋转、大区域数评分和性能。不得把实验 output 或 names 写入仓库。

- [x] **Step 3: 文档与审查**

README 增加独立实验命令、指标定义、exact 限制和只读边界。记录真实结果与仍需人工确认的限制。执行只读代码审查，处理 Critical/Important 后复跑受影响测试。

- [x] **Step 4: 提交并推送**

```bash
git add src/bwp_extractor/spine_multi_match.py scripts/match_spine_multi.py tests/test_spine_multi_match.py README.md docs/superpowers/specs/2026-12-28-spine-multi-region-match-design.md docs/superpowers/plans/2026-12-28-spine-multi-region-match.md
git commit -m "feat: 增加多区域 Spine 联合匹配实验"
git push
```

验收记录：聚焦测试 15 passed。真实 20 组复跑约 65 秒，`exact=0`、`needs_review=20`、`error=0`，第一名 `outside_ratio` 均不超过 0.024%；112 区域样本约 4 秒，第一名约 0.012%、第二名约 55.69%。首轮排序曾让零 bbox 误差的错误整页插画领先，已根据诊断图调整为 outside_alpha 优先并补回归测试。代码审查三项 Important 均修复并通过 scoped re-review；重复 manifest 解析、异常数值字面校验和缩略框线作为非阻塞实验限制保留。
