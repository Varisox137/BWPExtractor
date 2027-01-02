# 觉醒 cut-in 与双轨道 sprite sheet Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在保留现有 field WebM 的基础上，为全部已确认数字动画追加 cut-in 选择、双轨道 WebM、分页 sprite sheet、帧元数据、映射模板与分项报告。

**Architecture:** 复用 `ReviewSession` 组包和 SpineViewerCLI 的 `Frames` 导出，不实现 Spine 渲染器。`bwpro_export.py` 继续负责来源、原子替换和汇总；新增独立 `animation_sheets.py` 负责帧枚举、分页 sprite sheet 和帧到页映射。

**Tech Stack:** Python 3.12+、Pillow、SpineViewerCLI、imageio-ffmpeg、pytest。

## Global Constraints

- 需求唯一依据为 `docs/animation-cutin-export-requirements.md`；不直接修改 BWPro。
- 保留 `animation.json` 与 `field.webm`，追加 `cutin.webm`、`field.png`、`cutin.png` 和多页文件；不得用 field 冒充 cut-in。
- cut-in 选择顺序为 `born_break`、`born`、其他 `born_*`、非 field 查询结果第一项；无适用候选时记录 `missing_cutin`，field 仍正常导出，`battlestand/idle1/deck_idle/idle` 不得作为 cut-in。
- 正式播放使用 sprite sheet；固定帧矩形与 `source_rect` 不得逐帧变化，未映射、缺资源或帧损坏必须可回退。
- 现有 `id-map.json` 的 field、card_art、cutin 和人工 ID 必须保留，只追加缺省 `cutin: {"kind":"card","id":null}`。
- 先以 `deec9630`（field 样本）与 `5cfca4df`（觉醒 cut-in 样本）做端到端验收，再处理全量。

---

### Task 1: 分页 sprite sheet 生成器

**Files:**
- Create: `src/bwp_extractor/animation_sheets.py`
- Test: `tests/test_animation_sheets.py`

**Interfaces:**
- Produces: `FRAME_PAGE_SIZE = 16`。
- Produces: `natural_frame_paths(directory: Path) -> list[Path]`，只接受 PNG 并按数字自然顺序排序。
- Produces: `write_sprite_sheet(frames_dir: Path, stem: str, fps: int, loop: bool) -> dict`，生成 `<stem>.png`、`<stem>-02.png` 等及 track 元数据。

- [ ] **Step 1: 编写自然排序、分页和固定帧矩形测试**

在 tmp_path 创建 18 张 8×12 RGBA PNG，文件名使用 `1.png`、`2.png`、`10.png` 等乱序名称，每张含一个不同颜色但 alpha 非零的像素。调用 `write_sprite_sheet(frames_dir, "cutin", 30, False)`，预期：

```python
metadata = write_sprite_sheet(frames_dir, "cutin", 30, False)
assert metadata["image"] == "cutin.png"
assert metadata["frame_width"] == 8
assert metadata["frame_height"] == 12
assert metadata["columns"] == 4
assert metadata["frame_count"] == 18
assert metadata["fps"] == 30
assert metadata["loop"] is False
assert metadata["source_rect"] == [0, 0, 2048, 2048]
assert metadata["pages"] == [
    {"page": 0, "file": "cutin.png", "frames": list(range(16))},
    {"page": 1, "file": "cutin-02.png", "frames": [16, 17]},
]
assert metadata["frames"][0]["rect"] == [0, 0, 8, 12]
assert metadata["frames"][4]["rect"] == [0, 12, 8, 12]
assert metadata["frames"][16]["page"] == 1
assert metadata["frames"][16]["rect"] == [0, 0, 8, 12]
```

实际打开两张 sheet，检查尺寸分别为 32×48、32×12；自然顺序第 17 张原图必须位于第二页第一格。验证空目录、非 PNG 文件和不同尺寸帧均抛出 `ValueError`，不能静默生成坏 sheet。

- [ ] **Step 2: 运行测试并确认模块不存在**

Run: `uv run pytest -q tests/test_animation_sheets.py`
Expected: FAIL，提示无法导入 `bwp_extractor.animation_sheets`。

- [ ] **Step 3: 实现最小分页生成器**

`natural_frame_paths` 使用 `re.split(r"(\d+)", path.stem)` 做自然排序。`write_sprite_sheet` 固定每页 16 帧、每行 4 帧，首页为 `<stem>.png`，后续为 `<stem>-02.png` 等。每页立即保存并关闭图像，避免一次持有全部帧。

track 元数据同时包含 `name` 可后续覆盖、`file`、`image`、`frame_width`、`frame_height`、`columns`、`frame_count`、`fps`、`loop`、`source_rect=[0,0,2048,2048]`、`pages` 和 `frames`。`frames` 每项记录 `page`、`rect=[x,y,w,h]`、`duration_ms` 和 `index`。`duration_ms` 使用 `round(1000/fps)`，源帧路径仅记录相对 frames_dir 文件名。

- [ ] **Step 4: 运行分页测试**

Run: `uv run pytest -q tests/test_animation_sheets.py`
Expected: 全部 PASS。

- [ ] **Step 5: 提交分页生成器**

```bash
git add src/bwp_extractor/animation_sheets.py tests/test_animation_sheets.py
git commit -m "feat: 添加分页动画帧图生成器"
git push
```

---

### Task 2: 双轨道导出、清单和映射兼容

**Files:**
- Modify: `src/bwp_extractor/bwpro_export.py`
- Modify: `tests/test_bwpro_export.py`

**Interfaces:**
- Consumes: Task 1 的 `write_sprite_sheet`。
- Produces: `select_cutin_track(names: list[str]) -> str | None`。
- Produces: `_export_frames(viewer, skel, atlas, animation, output_dir, environment)`，调用 SpineViewerCLI `-f Frames`、固定 `FIXED_VIEW`、透明背景和 fps 30。
- Produces: 每个资源的 field/cut-in track、`cutin_status`、分页元数据与报告。

- [ ] **Step 1: 编写 cut-in 选择、Frames 调用和清单测试**

`select_cutin_track` 断言 `born_break > born > born_other > 非 field 候选第一项`；`battlestand/idle1/deck_idle/idle` 不得作为 cut-in 回退。只有这些 field 轨道时返回 None，空列表同样返回 None。

在现有 `test_export_source_writes_webm_and_player_files` 中让 fake query 返回 `born_break` 与 `battlestand`，fake `subprocess.run` 对 `-f Frames` 创建两张小 PNG，对 Custom 创建 WebM。预期 field 和 cut-in 各有一次 WebM 和 Frames 调用；`field.png`、`cutin.png` 均存在；`animation.json` 的 `schema_version` 保持 2，但 `tracks` 同时含 field/cutin，cutin 的 `name=born_break`、`loop=False`、`fps=30`、`source_rect` 固定，field 仍有 `target=art_window`、`fit=cover`。

补 `test_export_source_marks_missing_cutin`：query 只返回 `battlestand`，field 正常导出且 `cutin_status="missing_cutin"`，不生成 cutin.webm 或 cutin.png，返回结果仍成功。

补 `test_export_source_rejects_incomplete_sprite_sheet`：fake Frames 只返回空目录时整个资源导出失败，原 animation.json 不变，临时目录被清理。

- [ ] **Step 2: 运行测试并确认失败**

Run: `uv run pytest -q tests/test_bwpro_export.py`
Expected: 新断言因缺少 cutin、Frames 和 sprite sheet 而 FAIL。

- [ ] **Step 3: 实现双轨道导出**

新增 `select_cutin_track`：先查 `born_break`、`born`，再按查询顺序取其他 `born_*`，最后取查询顺序中的第一个非 `battlestand/idle1/deck_idle/idle` 候选；没有候选返回 None。用 `_export_frames` 包装：

```python
subprocess.run([
    str(viewer), "export", str(skel), "--atlas", str(atlas),
    "-f", "Frames", "-o", str(output_dir), "-a", animation,
    "--fps", "30", "--fixed-view", FIXED_VIEW,
    "--color", "#00000000", "--no-progress",
], env=environment, timeout=300, capture_output=True, text=True)
```

`export_source` 对每个可用 track 都生成 WebM 与 sprite sheet，再把 `write_sprite_sheet` 返回的元数据合并进 `tracks[field/cutin]`。cutin 缺失只写顶层 `cutin_status="missing_cutin"`。任何 WebM、帧缺失或 sheet 失败均走现有原子替换失败路径，不能留下部分成功目录。

- [ ] **Step 4: 更新完整性校验、映射和播放器**

`_manifest_complete` 必须检查 field 的 WebM/sheet/帧元数据；存在 cutin 时也检查 cutin，缺失状态只检查顶层 `cutin_status`。多页逐项检查文件、页号、frame_count 与 rect，旧 field-only 清单自动视为不完整。

`write_player_files` 不再删除 cutin；已有映射原样保留，缺省追加 `cutin: {"kind":"card","id":None}`。播放器为存在的 cutin track 增加单独按钮，cutin 只播放一次，field 按 loop 播放。

- [ ] **Step 5: 更新分项报告**

`export_all` 为 field、cutin 和 sprite sheet 分别统计 exported/skipped/missing/failed，并保留 duplicates/non_numeric/errors。每个 result 增加 `cutin_status`；missing_cutin 不计入资源失败，但单独计数。

- [ ] **Step 6: 运行双轨道测试并提交**

Run: `uv run pytest -q tests/test_bwpro_export.py tests/test_animation_sheets.py`
Expected: 全部 PASS。

```bash
git add src/bwp_extractor/bwpro_export.py tests/test_bwpro_export.py
git commit -m "feat: 增加觉醒双轨道与帧图导出"
git push
```

---

### Task 3: 真实样本、全量导出与验收文档

**Files:**
- Modify: `README.md`
- Modify: `docs/animation-cutin-export-requirements.md`（只更新实际完成状态）
- Generate: `output/bwpro-animations/` 增量产物（不提交 Git）

**Interfaces:**
- Consumes: Task 1 和 Task 2 的全部导出接口。
- Produces: 一个 field 样本、一个觉醒 cut-in 样本及全量分项报告。

- [ ] **Step 1: 更新命令文档并提交**

README 说明双轨道文件、分页命名、cut-in 选择顺序、缺失回退、sprite sheet 为正式播放格式，以及 ID 映射仍需人工确认。提交：

```bash
git add README.md
git commit -m "docs: 补充觉醒双轨道导出说明"
git push
```

- [ ] **Step 2: 运行两个真实样本**

```bash
uv run python scripts/export_bwpro_animations.py --output-root output --output output/bwpro-animations --atlas deec9630 --atlas 5cfca4df --viewer .tools/SpineViewer/SpineViewerCLI.exe --workers 2 --force
```

检查 `10205` 的 field 与 `10707` 的 cut-in 都包含 WebM、PNG 和正确轨道元数据；不得删除已有 field。

- [ ] **Step 3: 验证样本帧、alpha、页面和播放元数据**

用 Pillow 打开所有样本 sheet，逐页检查尺寸、frame_count、固定 rect 和 alpha。用项目 ffmpeg 完整解码 WebM，并用 framemd5 断言实际帧数与 `animation.json` 一致。确认 `id-map.json` 原有人工项不变、缺省 cutin 模板存在，未映射 ID 仍为 null。

- [ ] **Step 4: 执行全量增量导出**

```bash
uv run python scripts/export_bwpro_animations.py --output-root output --output output/bwpro-animations --viewer .tools/SpineViewer/SpineViewerCLI.exe --workers 2
```

保存 `reports/export.json` 的 field/cutin/sprite sheet 分项成功、缺失、失败和重复项；失败项不得静默跳过。记录磁盘占用和耗时，不能以样本通过代替全量报告。

- [ ] **Step 5: 更新需求文档实际状态并做最终验证**

将需求文档中已完成项与剩余项按真实结果更新，明确 BWPro 侧加载器和实机验收仍需后续完成。随后运行：

```bash
uv run pytest -q && git diff --check && git status --short
```

Expected：全部测试 PASS；无临时帧目录或测试文件进入 Git；保留交付产物和失败报告。
