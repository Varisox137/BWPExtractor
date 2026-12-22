# Spine Image Match Experiment Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** 实现单区域 Spine 贴图候选匹配、人工选择映射和 17709 的真实 SpineViewer 渲染验证。

**Architecture:** 新 `spine_match.py` 只读取现有 extract 输出，利用 entries 清单限定同 archive 的 atlas 和 PNG；Pillow 逐张计算 alpha bbox，OutputStore 写 JSON、缩略图和 names.json。CLI 只负责参数与错误码，真实映射仍由现有 extract 管线消费。

**Tech Stack:** Python >=3.12、uv、Pillow、pytest、现有 OutputStore/NameResolver、项目内 SpineViewerCLI v0.17.0。

## Global Constraints

- 仅支持单页面、单区域、未旋转、`size == orig`、`offset == (0,0)` 的 atlas；其余返回 `unsupported`。
- 只有唯一 alpha bbox 与 atlas `xy/size` 完全相等的候选才自动接受；近似候选仅排名。
- `--select` 只表示人工决定，不反写为算法精确证据；候选不得跨 archive。
- 输入 extract 目录只读，真实素材和渲染结果不提交；输出使用 OutputStore。
- `needs_review` 和 `unmatched` 是有效分析结果，返回 0；无效输入、非法选择和 unsupported 返回 1。
- 先写失败测试再实现，最终全量测试及真实 SpineViewer 查询/导出通过才可宣称样本恢复。

---

### Task 1: 几何匹配器、缩略图与 CLI

**Files:**
- Create: `src/bwp_extractor/spine_match.py`
- Create: `tests/test_spine_match.py`
- Modify: `src/bwp_extractor/cli.py`
- Modify: `tests/test_cli.py`

**Interfaces:**
- Produces: `AtlasGeometry(page: str, page_size: tuple[int,int], xy: tuple[int,int], size: tuple[int,int], orig: tuple[int,int], offset: tuple[int,int], rotate: bool)`。
- Produces: `ImageCandidate(signature: str, path: Path, bbox: tuple[int,int,int,int], score: int, position_error: int, size_error: int)`。
- Produces: `parse_atlas_geometry(data: bytes) -> AtlasGeometry`。
- Produces: `SpineImageMatcher(extract_root: Path, output: Path).run(atlas_signature: str, select: str | None = None) -> dict`。

- [x] **Step 1: 写几何与自动接受失败测试**

在 `tests/test_spine_match.py` 用 Pillow 创建带透明边距的 PNG 和最小 entries.jsonl。先实现以下测试辅助函数，再覆盖核心场景：

```python
import json
from PIL import Image, ImageDraw


def make_extract(tmp_path, atlas_xy, atlas_size):
    root = tmp_path / "extract"
    raw = root / "raw/sample.npk"
    raw.mkdir(parents=True)
    x, y = atlas_xy
    w, h = atlas_size
    (raw / "001bc587.atlas").write_text(
        "\n17709.png\nsize: 8,8\nformat: RGBA8888\nfilter: Linear,Linear\n"
        "repeat: none\n17709\n  rotate: false\n"
        f"  xy: {x}, {y}\n  size: {w}, {h}\n  orig: {w}, {h}\n"
        "  offset: 0, 0\n  index: -1\n",
        encoding="utf-8",
    )
    (root / "manifest").mkdir()
    (root / "manifest/entries.jsonl").write_text(json.dumps({
        "archive": "sample.npk", "signature": "001bc587", "status": "success",
        "kind": "atlas", "raw_path": "raw/sample.npk/001bc587.atlas",
        "converted_path": None,
    }) + "\n", encoding="utf-8")
    return root


def make_png(root, signature, size, bbox, archive="sample.npk"):
    path = root / "converted" / archive / f"{signature}.png"
    path.parent.mkdir(parents=True, exist_ok=True)
    image = Image.new("RGBA", size, (0, 0, 0, 0))
    ImageDraw.Draw(image).rectangle(
        (bbox[0], bbox[1], bbox[2] - 1, bbox[3] - 1), fill=(255, 0, 0, 255),
    )
    image.save(path)
    with (root / "manifest/entries.jsonl").open("a", encoding="utf-8") as stream:
        stream.write(json.dumps({
            "archive": archive, "signature": signature, "status": "success",
            "kind": "png", "raw_path": None,
            "converted_path": path.relative_to(root).as_posix(),
        }) + "\n")


def test_unique_exact_geometry_is_auto_selected(tmp_path: Path):
    root = make_extract(tmp_path, atlas_xy=(2, 2), atlas_size=(4, 5))
    make_png(root, "aaaaaaaa", size=(8, 8), bbox=(2, 2, 6, 7))
    make_png(root, "bbbbbbbb", size=(8, 8), bbox=(1, 1, 4, 4))
    make_png(root, "cccccccc", size=(16, 16), bbox=(2, 2, 6, 7))

    result = SpineImageMatcher(root, tmp_path / "out").run("001bc587")

    assert result["status"] == "exact"
    assert result["selected"] == "aaaaaaaa"
    assert json.loads((tmp_path / "out/manifest/names.json").read_text()) == {
        "aaaaaaaa": "17709.png",
    }


def test_near_and_duplicate_exact_matches_require_review(tmp_path: Path):
    root = make_extract(tmp_path, atlas_xy=(2, 2), atlas_size=(4, 5))
    make_png(root, "aaaaaaaa", size=(8, 8), bbox=(2, 2, 6, 7))
    make_png(root, "bbbbbbbb", size=(8, 8), bbox=(2, 2, 6, 7))
    make_png(root, "cccccccc", size=(8, 8), bbox=(2, 2, 6, 6))

    result = SpineImageMatcher(root, tmp_path / "out").run("001bc587")

    assert result["status"] == "needs_review"
    assert result["selected"] is None
    assert not (tmp_path / "out/manifest/names.json").exists()
    assert (tmp_path / "out/reports/spine-image-match.png").is_file()
```

辅助函数必须生成真实 atlas 文本和 PNG，并验证 `cccccccc` 的近似分数排在非精确项中；另测无同尺寸图片为 `unmatched`，不同 archive 图片不参与。

- [x] **Step 2: 写 unsupported 和人工选择测试**

参数化多页面、多区域、`rotate: true`、非零 offset、`size != orig`，断言 `parse_atlas_geometry()` 抛出 `ValueError("Unsupported atlas geometry")`。人工选择测试：

```python
def test_explicit_select_only_accepts_reported_candidate(tmp_path: Path):
    root = make_extract(tmp_path, atlas_xy=(2, 2), atlas_size=(4, 5))
    make_png(root, "cccccccc", size=(8, 8), bbox=(2, 2, 6, 6))
    result = SpineImageMatcher(root, tmp_path / "out").run(
        "001bc587", select="cccccccc",
    )
    assert result["status"] == "selected"
    assert result["selected"] == "cccccccc"
    with pytest.raises(ValueError, match="Unknown candidate"):
        SpineImageMatcher(root, tmp_path / "other").run("001bc587", select="deadbeef")
```

- [x] **Step 3: 运行测试确认先失败**

Run: `uv run pytest -q tests/test_spine_match.py`
Expected: FAIL，提示 `bwp_extractor.spine_match` 不存在。

- [x] **Step 4: 实现 atlas 几何解析与评分**

`parse_atlas_geometry()` 解析页面头 `size:` 和区域头后的 `rotate/xy/size/orig/offset`；页面数、区域数不是 1 或任何限制不满足时抛出统一 ValueError。

候选评分固定为：

```python
position_error = abs(bbox[0] - xy[0]) + abs(bbox[1] - xy[1])
size_error = abs((bbox[2] - bbox[0]) - size[0]) + abs((bbox[3] - bbox[1]) - size[1])
score = position_error + size_error
```

仅当 `score == 0` 时是精确候选。按 `(score, position_error, size_error, signature)` 排序；逐张 `Image.open()` 后关闭，JSON 保存所有同尺寸候选。

- [x] **Step 5: 实现报告、缩略图和 names.json**

`run()` 从 entries 清单按 atlas 签名和 archive 定位 raw atlas，并仅收集同 archive、成功且有 converted_path 的 PNG。写 `reports/spine-image-match.json`，字段含 `atlas/archive/page/geometry/status/selected/candidates`，每个候选记录签名、bbox 和三项分数。

用 Pillow 生成 4 列、前 12 个候选的 `reports/spine-image-match.png`，每格包含缩略图、签名和 score；透明图使用棋盘或纯色背景，不使用 QPixmap。

唯一精确候选自动写 `manifest/names.json` 并标 `exact`；`--select` 必须在候选签名集合内，写同一映射并标 `selected`；否则 `needs_review` 或 `unmatched`，不写 names.json。

- [x] **Step 6: 注册 CLI 并跑相关测试**

增加：

```text
spine-match INPUT --atlas SIGNATURE --output DIR [--select SIGNATURE]
```

在 `main()` 捕获 `OSError/ValueError` 并打印到 stderr、返回 1；分析结果正常生成时返回 0。CLI 测试覆盖参数转发、非法选择和 needs_review 返回 0。

Run: `uv run pytest -q tests/test_spine_match.py tests/test_cli.py`
Expected: PASS，且既有命令无回归。

- [x] **Step 7: 提交实现**

```bash
git add src/bwp_extractor/spine_match.py src/bwp_extractor/cli.py tests/test_spine_match.py tests/test_cli.py
git commit -m "feat: 增加 Spine 贴图候选匹配"
git push
```

---

### Task 2: 17709 真实实验与文档

**Files:**
- Modify: `README.md`
- Modify: `docs/superpowers/plans/2026-12-22-spine-image-match-experiment.md`

**Interfaces:**
- Consumes: `spine-match`、现有 `extract --names` 和 `.tools/SpineViewer/SpineViewerCLI.exe`。
- Produces: 本地候选报告、names.json、完整资源组和实际渲染验证结论。

- [x] **Step 1: 生成真实候选报告**

```bash
uv run bwp-extractor spine-match output/animation-spine-hero1_<时间戳> \
  --atlas 001bc587 --output output/spine-match
```

核对报告 atlas/page、archive 和候选数，确认 `d41f1db8` 的实际排名；读取缩略图和首选 PNG。若首选变化，以新报告为准，不预设人工选择结果。

- [x] **Step 2: 人工选择并生成完整组**

若首选内容合理：

```bash
uv run bwp-extractor spine-match output/animation-spine-hero1_<时间戳> \
  --atlas 001bc587 --output output/spine-match --select d41f1db8
uv run bwp-extractor extract \
  E:/yysbwp_data/com.netease.yysbwp/files/netease/g97/Documents/res/spine_hero1.npk \
  --output output/spine-demo --names output/spine-match/manifest/names.json
```

若首选不合理，选择报告中下一候选并记录原因。只有 animations.jsonl 中 17709 为 complete 且三文件存在才继续。

- [x] **Step 3: 用 SpineViewer 查询和导出**

```bash
./.tools/SpineViewer/SpineViewerCLI.exe query output/spine-demo/curated/spine/17709/17709.skel --animation
./.tools/SpineViewer/SpineViewerCLI.exe export output/spine-demo/curated/spine/17709/17709.skel \
  --atlas output/spine-demo/curated/spine/17709/17709.atlas \
  -f Png -o output/spine-demo/render-born.png -a born --time 0 --no-progress
```

两条命令均须返回 0；读取 `render-born.png` 检查人物、贴图、裁切和透明区域。失败时报告实际错误并尝试下一候选，不宣称恢复成功。

- [x] **Step 4: 更新文档并做全量验收**

README 增加 spine-match 用法、单区域限制、输出文件和人工选择流程，记录 17709 的最终真实结论以及 `spine.npk` 已补跑到 `output/animation-spine_<时间戳>/`。不得把候选排名写成自动匹配成功。

Run: `uv run pytest -q`、`git diff --check` 和 `git status --short`。确认 output/.tools 未入库。

- [x] **Step 5: 提交实验结论**

```bash
git add README.md docs/superpowers/plans/2026-12-22-spine-image-match-experiment.md
git commit -m "docs: 记录 Spine 贴图匹配实验"
git push
```

---

### Task 3: 完整批处理脚本与安全去重

**Files:**
- Create: `src/bwp_extractor/batch.py`
- Create: `scripts/extract_all.py`
- Create: `tests/test_extract_all.py`
- Modify: `README.md`
- Modify: `docs/superpowers/specs/2026-12-22-spine-image-match-experiment-design.md`

**Interfaces:**
- Produces: `output_name(relative: str, started: datetime) -> str`。
- Produces: `same_extracted_content(old: Path, new: Path) -> bool`。
- Produces: `cleanup_duplicates(output_root: Path, current: Path, base: str) -> list[str]`。
- Produces: `python scripts/extract_all.py SOURCE_ROOT --output OUTPUT_ROOT [--ffmpeg PATH] [--cleanup-duplicates]`。

- [x] **Step 1: 写命名与去重失败测试**

用合成 entries.jsonl 和 raw/converted 文件验证：

```python
def test_animation_names_include_time():
    started = datetime(2026, 12, 22, 12, 0, 0)
    assert output_name("Documents/res/spine.npk", started) == "animation-spine_20261222_120000"
    assert output_name("Documents/res/spine_hero2.npk", started) == (
        "animation-spine-hero2_20261222_120000"
    )
    assert output_name("Documents/res/scenerio.npk", started) == (
        "animation-scenerio_20261222_120000"
    )
    assert output_name("res/common.npk", started) == "res_common_20261222_120000"


def test_cleanup_requires_matching_source_and_file_sets(tmp_path: Path):
    new = make_output(tmp_path, "animation-spine_20261222_120000", "source-a",
                      {"raw/a", "converted/b"})
    old = make_output(tmp_path, "Documents_res_spine_20261104_120000", "source-a",
                      {"raw/a", "converted/b"})
    different = make_output(tmp_path, "Documents_res_spine_20261104_120001", "source-b",
                            {"raw/a", "converted/b"})
    missing_file = make_output(tmp_path, "Documents_res_spine_20261104_120002", "source-a",
                               {"raw/a"})
    assert cleanup_duplicates(tmp_path, new, "Documents_res_spine") == [
        "Documents_res_spine_20261104_120000",
    ]
    assert not old.exists() and different.exists() and missing_file.exists() and new.exists()
```

辅助 `make_output()` 必须写真实清单、报告和文件。另测点开头旧目录、current 自身不会误删、缺清单不删、包级 archive_issues 不删。

- [x] **Step 2: 运行脚本测试确认先失败**

Run: `uv run pytest -q tests/test_extract_all.py`
Expected: FAIL，提示 `bwp_extractor.batch` 不存在。

- [x] **Step 3: 实现命名、来源比较与安全清理**

`output_name()` 对所有路径追加 `_%Y%m%d_%H%M%S`；五个 Spine 相对路径使用 `animation-spine`、`animation-spine-hero1/2/3` 和 `animation-scenerio` 前缀，其他路径使用下划线连接的来源名。

`same_extracted_content()` 同时要求旧新 entries.jsonl 中的来源 SHA-256 集合相等，以及 raw/converted 相对文件集合相等。`cleanup_duplicates()` 匹配来源 base 和对应 animation 前缀的 `*_YYYYMMDD_HHMMSS` 及其点开头形式，排除 current，且新目录必须有 entries/report 且没有 archive_issues；所有比较通过后才 `shutil.rmtree(old)`，返回已删除名称。

- [x] **Step 4: 实现完整逐包与媒体流程**

逐包记录带时区的 `started_at`，调用 `uv run bwp-extractor extract SOURCE --output OUTPUT`；无 converted 时按原规则改为点开头。媒体在全部 NPK 后使用带本次开始时刻的 `animation-media_YYYYMMDD_HHMMSS` 输出。只有开启 `--cleanup-duplicates` 且当前包已生成有效报告时才去重。

`output/batch-summary.json` 记录每包 source/output/returncode/started_at、媒体结果和 duplicates_removed。任一 NPK 非零或媒体非 complete 时最终返回 1，但继续其他包。

- [x] **Step 5: 用 monkeypatch 验证顺序与汇总**

在 `tests/test_extract_all.py` 替换 `subprocess.run` 和 `MediaPipeline.run`，构造两个 NPK 与一个媒体记录，断言 extract 全部完成后才执行媒体、去重发生在对应 extract 之后、未开启选项不删除、任一失败不中断且最终返回 1。运行：

Run: `uv run pytest -q tests/test_extract_all.py tests/test_cli.py`
Expected: PASS。

- [x] **Step 6: 更新 README 并提交**

README 写入完整工作流命令、带时间戳的 animation 目录、媒体输出和 `--cleanup-duplicates` 的严格删除条件。说明本轮已删除五组核实重复的旧目录，不重跑完整 52 包。提交：

```bash
git add src/bwp_extractor/batch.py scripts/extract_all.py tests/test_extract_all.py README.md docs/superpowers/specs/2026-12-22-spine-image-match-experiment-design.md
git commit -m "feat: 完善批量提取与重复目录清理"
git push
```


## 实际验收记录

- `17709`：`d41f1db8` 得分 5、次优 34；人工选择后动画清单为 complete。SpineViewer 查询到 `born`（1.1 秒），PNG 导出成功且贴图检查通过。
- 批处理：30 项脚本/CLI 相关测试通过；入口 `uv run python scripts/extract_all.py --help` 正常。
- 全量：191 passed；审查修复聚焦测试 26 passed；后处理错误已纳入汇总和退出码。
- 候选 JSON 与缩略图均显示父目录和签名（如 `spine_hero1.npk/d41f1db8`）；验证完成的 `spine-demo` 已按要求删除。
- 五组旧的路径+时间副本已在来源 SHA-256 和 raw/converted 文件集合完全匹配后删除，其他旧目录未动。
- 现有 animation 输出已按各自创建时刻改为 `animation-*_YYYYMMDD_HHMMSS`；对应记录位于本地 `output/animation-renames.json`，不进入 Git。

- 审查修复：严格拒绝非 `rotate: false`；页面头与 `.png` 区域名分离；校验页面路径；未选择时清除旧映射；批处理异常和删除失败隔离并写入汇总；畸形缓存身份失败关闭。
