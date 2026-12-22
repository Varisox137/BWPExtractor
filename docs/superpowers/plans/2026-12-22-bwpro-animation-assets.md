# BWPro Animation Assets Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 为 BWPExtractor 增加可验证的 USM 无损转封装、保守 Spine 配对和 BWPro 动画清单。

**Architecture:** `media.py` 独立处理目录中的 USM，并通过 `imageio-ffmpeg` 获得 FFmpeg；`spine.py` 负责 atlas/skeleton 结构解析与唯一证据配对，现有 pipeline 只负责接入、贴图关联和报告。两条流水线分别在自己的输出根目录生成 `manifest/animations.jsonl`，不修改 BWPro 播放端。

**Tech Stack:** Python >=3.12、uv、pytest、Pillow、mmh3、imageio-ffmpeg、现有 OutputStore/EntryRecord/ExtractionPipeline。

## Global Constraints

- 输入永不修改；不执行游戏脚本，不处理 Wwise、加密 script.npk、NeoX FX 或 BWPro 播放端。
- `.h264.usm` → `.mp4`，`.vp9.usm` → `.webm`，只选择首个视频流并以 `-c copy` 原样复制，不重编码；VP9 拆分混合 superframe 后关闭自动重组；`vo9` 标为 `unsupported`。
- 只有长度前缀的完整子图名唯一证据可以自动配对 atlas/skeleton；歧义、冲突和未匹配不猜测。
- 不按大小、条目顺序、图片尺寸或最高分猜测贴图；缺 skeleton 或任一页面即为 `incomplete`。
- 资源标签不是 BWPro 卡牌 ID，启发式配对不把 `name_status` 改为 `resolved`。
- 所有输出路径使用 `OutputStore`，临时文件完成校验后原子替换；样本与输出保持 gitignore。
- 每个任务先写失败测试再实现；任务内只跑相关测试，最终由主上下文跑全量测试和真实验收。

---

### Task 1: USM 媒体转换与 CLI

**Files:**
- Create: `src/bwp_extractor/media.py`
- Create: `tests/test_media.py`
- Modify: `src/bwp_extractor/cli.py`
- Modify: `tests/test_cli.py`
- Modify: `pyproject.toml`
- Modify: `uv.lock`

**Interfaces:**
- Consumes: `OutputStore(path).write_json()`、`OutputStore.write_jsonl()` 和 `OutputStore.path()`。
- Produces: `MediaPipeline(output: Path, ffmpeg: str | None = None).run(source: Path) -> list[MediaRecord]`；`MediaRecord` 是 dataclass，字段为 `source: str`、`output: str | None`、`codec: str | None`、`status: str`、`sha256: str | None`、`error: str | None`。
- Produces: `manifest/media.jsonl`、`manifest/animations.jsonl`、`reports/media.json`。

- [ ] **Step 1: 加入依赖并写媒体路径/失败测试**

运行 `uv add imageio-ffmpeg`。在 `tests/test_media.py` 写以下核心测试，并补充工具失败、缓存和原子性用例：

```python
import json
from pathlib import Path
from bwp_extractor.media import MediaPipeline, media_output


def test_media_output_preserves_directory_and_removes_codec():
    assert media_output("Documents/res/a.h264.usm") == "converted/video/Documents/res/a.mp4"
    assert media_output("Documents/res/a.vp9.usm") == "converted/video/Documents/res/a.webm"


def test_media_pipeline_converts_and_reports_unsupported(tmp_path: Path, monkeypatch):
    (tmp_path / "in").mkdir()
    (tmp_path / "in/a.h264.usm").write_bytes(b"h264")
    (tmp_path / "in/b.vp9.usm").write_bytes(b"vp9")
    (tmp_path / "in/c.low.vo9.usm").write_bytes(b"unknown")
    calls = []

    def fake_run(command, **kwargs):
        calls.append(command)
        if "-version" in command or command[-1] == "-":
            return type("Result", (), {"returncode": 0, "stdout": "ffmpeg test", "stderr": ""})()
        target = Path(command[-1])
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"\x00\x00\x00\x18ftypisom" if target.suffix == ".mp4" else b"\x1aE\xdf\xa3")
        return type("Result", (), {"returncode": 0, "stdout": "", "stderr": ""})()

    monkeypatch.setattr("bwp_extractor.media.subprocess.run", fake_run)
    records = MediaPipeline(tmp_path / "out", ffmpeg="fake-ffmpeg").run(tmp_path / "in")
    assert [(r.codec, r.status) for r in records] == [
        ("h264", "complete"), ("vp9", "complete"), (None, "unsupported"),
    ]
    assert (tmp_path / "out/converted/video/a.mp4").is_file()
    assert (tmp_path / "out/converted/video/b.webm").is_file()
    assert all(command[command.index("-c") + 1] == "copy" for command in calls if "-c" in command)
    animations = [json.loads(line) for line in (
        tmp_path / "out/manifest/animations.jsonl"
    ).read_text(encoding="utf-8").splitlines()]
    assert [item["id"] for item in animations] == ["a", "b", "c"]
```

缓存测试在同一输出目录连续调用两次 `run()`，断言第二次没有新增包含 `-i` 的转换命令；随后向来源写入不同字节，再断言转换次数增加。失败测试让 `fake_run` 首次返回 1，断言旧成品字节不变且没有遗留临时文件。

- [ ] **Step 2: 运行测试确认先失败**

Run: `uv run pytest -q tests/test_media.py`
Expected: FAIL，提示 `bwp_extractor.media` 不存在。

- [ ] **Step 3: 实现最小媒体流水线**

实现以下公开结构和关键路径规则；转换、二次读取校验、缓存和报告均放在 `media.py`，CLI 不复制这些逻辑：

```python
@dataclass
class MediaRecord:
    source: str
    output: str | None
    codec: str | None
    status: str
    sha256: str | None
    error: str | None


def media_output(relative: str) -> str:
    path = PurePosixPath(relative)
    codec = path.name.split(".")[-2].lower()
    suffix = {"h264": ".mp4", "vp9": ".webm"}[codec]
    basename = path.name.rsplit(".", 2)[0] + suffix
    return str(PurePosixPath("converted/video", *path.parts[:-1], basename))


class MediaPipeline:
    VERSION = "media-v1"

    def __init__(self, output: Path, ffmpeg: str | None = None):
        self.store = OutputStore(output)
        self.ffmpeg = ffmpeg

    def run(self, source: Path) -> list[MediaRecord]:
        files = [source] if source.is_file() else sorted(
            path for path in source.rglob("*")
            if path.is_file() and path.suffix.lower() == ".usm"
        )
        root = source.parent if source.is_file() else source
        records = []
        for path in files:
            relative = path.relative_to(root).as_posix()
            parts = path.name.split(".")
            codec = parts[-2].lower() if len(parts) > 2 else None
            if codec not in {"h264", "vp9"}:
                records.append(MediaRecord(relative, None, None, "unsupported", None,
                                           "Unsupported USM codec tag"))
            else:
                records.append(self._convert(path, relative, codec))
        self.store.write_jsonl("manifest/media.jsonl", [asdict(record) for record in records])
        self.store.write_jsonl("manifest/animations.jsonl", [
            self._animation_record(record) for record in records
        ])
        counts = Counter(record.status for record in records)
        self.store.write_json("reports/media.json", {"status": dict(counts)})
        return records
```

`_convert` 必须执行以下固定顺序：读取来源 SHA-256 → 校验缓存 → 调用 `ffmpeg -i source -map 0:v:0 -c copy temporary`（VP9 追加 `-bsf:v vp9_superframe_split -fflags -autobsf`）→ 检查 MP4 `ftyp` 或 WebM `1A45DFA3` → 调用 `ffmpeg -v error -i temporary -c copy -f null -` → 原子替换。默认工具路径来自 `imageio_ffmpeg.get_ffmpeg_exe()`；显式 `ffmpeg` 优先。任何异常转为 `conversion_failed`，不中断其他条目。

`_animation_record()` 返回：

```python
{
    "schema_version": 1,
    "id": PurePosixPath(record.source).name.split(".", 1)[0],
    "type": "video",
    "status": record.status,
    "files": [record.output] if record.output else [],
    "source": record.source,
    "evidence": {"codec": record.codec},
    "missing": [] if record.status == "complete" else ["converted_video"],
}
```

- [ ] **Step 4: 注册 CLI 并测试退出码**

在 `cli.py` 增加 `media INPUT --output DIR [--ffmpeg PATH]`，调用 `MediaPipeline(args.output, args.ffmpeg).run(args.input)`，任一 `status != "complete"` 返回 1，否则返回 0。`inspect` 和 `extract` 的参数与行为保持不变。在 `tests/test_cli.py` 用 monkeypatch 替换 `MediaPipeline.run`，分别验证全成功为 0、含 unsupported/conversion_failed 为 1。

- [ ] **Step 5: 跑媒体与 CLI 测试**

Run: `uv run pytest -q tests/test_media.py tests/test_cli.py`
Expected: PASS，且既有 extract/inspect 用例无回归。

- [ ] **Step 6: 提交媒体任务**

```bash
git add pyproject.toml uv.lock src/bwp_extractor/media.py src/bwp_extractor/cli.py tests/test_media.py tests/test_cli.py
git commit -m "feat: 增加 USM 无损媒体转换"
git push
```

---

### Task 2: Spine 结构解析与唯一证据配对

**Files:**
- Modify: `src/bwp_extractor/spine.py`
- Modify: `tests/test_spine.py`

**Interfaces:**
- Consumes: 现有 `parse_atlas_pages()`、`safe_atlas_page()`、`build_spine_bundle()`。
- Produces: `AtlasInfo(pages: tuple[str, ...], regions: tuple[str, ...])`。
- Produces: `parse_atlas(data: bytes) -> AtlasInfo`。
- Produces: `is_spine_skeleton(data: bytes) -> bool`。
- Produces: `SpinePair(atlas: str, skeleton: str | None, status: str, evidence: tuple[str, ...], candidates: tuple[str, ...])`。
- Produces: `recover_spine_pairs(atlases: dict[str, bytes], skeletons: dict[str, bytes]) -> list[SpinePair]`。

- [ ] **Step 1: 写唯一、歧义、冲突和结构测试**

在 `tests/test_spine.py` 增加合成辅助函数及以下用例：

```python
def skeleton(*strings: str) -> bytes:
    body = b"\x05hash\x073.6.52" + b"\x05root"
    return body + b"".join(bytes([len(value.encode()) + 1]) + value.encode() for value in strings)


def atlas(*regions: str) -> bytes:
    body = b"\npage.png\nsize: 64,64\nformat: RGBA8888\nfilter: Linear,Linear\nrepeat: none\n"
    return body + b"".join(
        name.encode() + b"\n  rotate: false\n  xy: 0, 0\n  size: 1,1\n"
        for name in regions
    )


def test_spine_pair_requires_one_consistent_unique_evidence():
    pairs = recover_spine_pairs(
        {"a": atlas("unique_part", "shared"), "b": atlas("shared")},
        {"one": skeleton("unique_part", "shared"), "two": skeleton("shared")},
    )
    assert [(p.atlas, p.skeleton, p.status) for p in pairs] == [
        ("a", "one", "unique"), ("b", None, "ambiguous"),
    ]


def test_spine_pair_rejects_conflicting_evidence_and_duplicate_claims():
    pairs = recover_spine_pairs(
        {"a": atlas("left", "right"), "b": atlas("left"), "c": atlas("left")},
        {"left": skeleton("left"), "right": skeleton("right")},
    )
    assert [p.status for p in pairs] == ["conflicting", "conflicting", "conflicting"]
    assert is_spine_skeleton(skeleton("part"))
    assert not is_spine_skeleton(b"not a skeleton")
```

在同一测试组加入以下结构断言，并用 `bounds: 0,0,1,1` 替换一个区域头后的 `rotate:` 行再运行一次：

```python
info = parse_atlas(atlas("first_part", "second_part"))
assert info.pages == ("page.png",)
assert info.regions == ("first_part", "second_part")
assert recover_spine_pairs({"none": atlas("missing")}, {"one": skeleton("other")})[0].status == "unmatched"
```

测试中的长度前缀必须是 `len(token)+1`，防止实现退化为任意子字符串搜索。

- [ ] **Step 2: 运行 Spine 测试确认先失败**

Run: `uv run pytest -q tests/test_spine.py`
Expected: FAIL，提示 `AtlasInfo` 或 `recover_spine_pairs` 不存在。

- [ ] **Step 3: 实现 atlas/skeleton 解析**

在 `spine.py` 增加：

```python
@dataclass(frozen=True)
class AtlasInfo:
    pages: tuple[str, ...]
    regions: tuple[str, ...]


@dataclass(frozen=True)
class SpinePair:
    atlas: str
    skeleton: str | None
    status: str
    evidence: tuple[str, ...]
    candidates: tuple[str, ...]
```

`parse_atlas()` 复用 `parse_atlas_pages()`，区域头必须满足“无缩进的一行，下一缩进行以 `rotate:` 或 `bounds:` 开头”。`is_spine_skeleton()` 用 varint 长度读取前两个字符串，第二个字符串必须匹配 `\d+\.\d+\.\d+`；读取越界、非 UTF-8 和非法版本均返回 False。

- [ ] **Step 4: 实现单遍证据索引与配对**

`recover_spine_pairs()` 先收集所有 atlas token，再对每个通过 `is_spine_skeleton()` 的 binary 只做一次逐字节扫描：仅当当前字节属于所需 token 长度集合时切片并查询 token 集合。然后按以下顺序判定：

```python
unique_claims = {
    skeleton for token in regions
    if len(token_to_skeletons[token]) == 1
    for skeleton in token_to_skeletons[token]
}
all_candidates = set().union(*(token_to_skeletons[token] for token in regions))
```

唯一认领集为 1 时暂列 `unique`，大于 1 为 `conflicting`，为空且候选非空为 `ambiguous`，否则为 `unmatched`。最后检查同一 skeleton 被多个 atlas 暂列 `unique`，将涉及组全部改为 `conflicting`。所有输出按 atlas key 排序，evidence/candidates 同样排序。

- [ ] **Step 5: 跑 Spine 全部测试**

Run: `uv run pytest -q tests/test_spine.py`
Expected: PASS，包括原有路径穿越和原子 bundle 测试。

- [ ] **Step 6: 提交配对任务**

```bash
git add src/bwp_extractor/spine.py tests/test_spine.py
git commit -m "feat: 增加 Spine 唯一证据配对"
git push
```

---

### Task 3: 提取流水线接入与统一动画清单

**Files:**
- Modify: `src/bwp_extractor/pipeline.py`
- Modify: `src/bwp_extractor/spine.py`
- Modify: `tests/test_pipeline.py`
- Modify: `tests/test_spine.py`
- Modify: `tests/test_cli.py`

**Interfaces:**
- Consumes: `recover_spine_pairs()`、`SpinePair`、`build_spine_bundle()`、现有 `ExtractedEntry` 和 `available: dict[str, Path]`。
- Produces: `ExtractionPipeline.spine_recovery: dict`，包含 `counts` 和 `pairs`。
- Produces: 每次 extract 的 `manifest/animations.jsonl` 和 `reports/run.json["spine_recovery"]`。

- [ ] **Step 1: 写集成失败测试**

在 `tests/test_pipeline.py` 构造一个 unresolved atlas、唯一 skeleton 和一张 unresolved 图片：

```python
import json
from test_spine import atlas, skeleton


def test_spine_recovery_does_not_guess_texture_or_name_status(tmp_path: Path):
    source = tmp_path / "sample.npk"
    source.write_bytes(npk_with([
        (1, atlas("unique_part")),
        (2, skeleton("unique_part")),
        (3, make_png()),
    ]))
    pipeline = ExtractionPipeline(tmp_path / "out")
    records = pipeline.run(source)
    assert all(r.name_status == "unresolved" for r in records)
    assert pipeline.spine_recovery["counts"] == {"unique": 1}
    animations = [json.loads(line) for line in (
        tmp_path / "out/manifest/animations.jsonl"
    ).read_text(encoding="utf-8").splitlines()]
    assert animations[0]["type"] == "spine"
    assert animations[0]["status"] == "incomplete"
    assert animations[0]["missing"] == ["page.png"]
    assert (tmp_path / "out/curated/spine/page/page.atlas").is_file()
    assert (tmp_path / "out/curated/spine/page/page.skel").is_file()
```

显式贴图测试复用同一输入，增加 `names.write_text('{"00000003":"page.png"}', encoding="utf-8")` 和 `ExtractionPipeline(out, names)`，断言动画为 `complete` 且 `missing == []`。歧义测试使用两个共享 `shared` 的 skeleton，断言 curated 目录没有 `.skel`。重名标签测试用两个相同 `page.png`、不同 atlas 签名，断言第二个目录为 `page_<atlas签名>`。CLI 测试读取 `reports/run.json`，断言 `spine_recovery.counts.unique == 1`。

- [ ] **Step 2: 运行集成测试确认先失败**

Run: `uv run pytest -q tests/test_pipeline.py tests/test_cli.py`
Expected: FAIL，提示缺少 `spine_recovery` 或动画清单。

- [ ] **Step 3: 实现恢复组装配**

在 `spine.py` 增加：

```python
def recovered_label(atlas_signature: str, pages: tuple[str, ...], used: set[str]) -> str:
    base = PurePosixPath(pages[0]).stem if pages else atlas_signature
    label = base
    if label in used:
        label = f"{base}_{atlas_signature}"
    used.add(label)
    return label
```

label 必须经 `NameResolver.safe()` 和 `safe_atlas_page()` 约束；若加签名仍冲突则抛出明确错误。装配时以 `<label>.atlas` 为合成键调用现有 `build_spine_bundle()`，从而得到 `curated/spine/<label>/`；仅在 `pair.status == "unique"` 时提供 `<label>.skel`。页面只从 `available` 的精确路径或唯一 basename 别名取得，禁止其他匹配。

- [ ] **Step 4: 接入 pipeline 并写清单**

在现有语义 Spine 处理完成后执行恢复：

1. 仅对 `name_status == unresolved` 的 atlas 做恢复，已解析名称的现有 bundle 行为不变。
2. 从 raw 数据构造 atlas/skeleton 字典并调用 `recover_spine_pairs()`。
3. 保存计数 `dict(Counter(pair.status for pair in pairs))`，并保存按 atlas 签名排序、包含证据和候选的 pair 字典列表为 `self.spine_recovery`。
4. 每组写一条动画 JSON；只有 `pair.status == "unique"` 且 `bundle.missing` 为空时为 `complete`。
5. `files` 使用 bundle 返回的相对路径，`source` 记录 atlas/skeleton 签名，`evidence` 记录唯一子图名或候选签名。
6. 在写 `reports/run.json` 前附加 `spine_recovery`，并将 `manifest/animations.jsonl` 与 entries 一样原子写入。

不改变 `EntryRecord.name_status`，不让缺图或歧义单独触发非零退出码。

- [ ] **Step 5: 跑集成与回归测试**

Run: `uv run pytest -q tests/test_pipeline.py tests/test_spine.py tests/test_cli.py`
Expected: PASS，包括原有 resolved Spine bundle 和缓存重建测试。

- [ ] **Step 6: 提交集成任务**

```bash
git add src/bwp_extractor/pipeline.py src/bwp_extractor/spine.py tests/test_pipeline.py tests/test_spine.py tests/test_cli.py
git commit -m "feat: 输出 BWPro 动画资源清单"
git push
```

---

### Task 4: 文档、真实样本验收与精简复查

**Files:**
- Modify: `README.md`
- Modify: `docs/superpowers/plans/2026-12-22-bwpro-animation-assets.md`

**Interfaces:**
- Consumes: Task 1 的 media CLI 和 Task 3 的 extract 报告。
- Produces: 可复现的使用说明、真实样本统计和全量测试结果。

- [x] **Step 1: 更新 README**

增加 media 示例：

```bash
uv run bwp-extractor media E:/yysbwp_data/com.netease.yysbwp/files/netease/g97 --output output/media
uv run bwp-extractor extract path/to/spine_hero1.npk --output output/spine_hero1
```

说明 FFmpeg 由 uv 依赖提供、MP4/WebM 不重编码、动画清单字段、唯一证据配对、缺图不等于完整动画、252 成功加 1 个 vo9 unsupported 的真实验收口径。移除“视频转换不支持”的旧描述，保留音频、3D 和 BWPro 播放端限制。

- [x] **Step 2: 跑全量自动化测试**

Run: `uv run pytest -q`
Expected: 全部 PASS。若失败，先修复本批回归，不通过缩小测试或删除安全断言取得绿灯。

- [x] **Step 3: 验收全部真实 USM**

```bash
uv run bwp-extractor media E:/yysbwp_data/com.netease.yysbwp/files/netease/g97 --output output/animation-media
```

Expected: CLI 返回 1 仅因为 `open_pack.low.vo9.usm`；`reports/media.json` 为 252 complete、1 unsupported。用 Python 逐项核对 126 个 MP4、126 个 WebM、动画清单路径存在且没有临时文件。再对一个 H.264 和一个 VP9 输出执行：

```bash
FFMPEG=$(uv run python -c 'import imageio_ffmpeg; print(imageio_ffmpeg.get_ffmpeg_exe())')
"$FFMPEG" -v error -i <一个输出.mp4> -c copy -f null -
"$FFMPEG" -v error -i <一个输出.webm> -c copy -f null -
```

两条命令必须返回 0。

- [x] **Step 4: 验收三个真实 Spine 包**

```bash
uv run bwp-extractor extract E:/yysbwp_data/com.netease.yysbwp/files/netease/g97/Documents/res/spine_hero1.npk --output output/animation-spine-hero1
uv run bwp-extractor extract E:/yysbwp_data/com.netease.yysbwp/files/netease/g97/Documents/res/spine_hero2.npk --output output/animation-spine-hero2
uv run bwp-extractor extract E:/yysbwp_data/com.netease.yysbwp/files/netease/g97/Documents/res/spine_hero3.npk --output output/animation-spine-hero3
```

前两条返回 0；第三条允许仅因已知 `a02fb7d2` 返回 1。核对唯一配对分别为 214、363、277，总计 854，无重复 skeleton 认领。逐行验证动画清单路径存在且位于输出根目录；无可靠贴图关联时相应条目必须为 incomplete，不将 854 写成完整动画数。

- [x] **Step 5: 精简与边界复查**

逐块审查本轮 diff：合并重复的 JSONL/FFmpeg 辅助逻辑，删除未被 CLI/pipeline 使用的公开接口和探针代码，不删除路径校验、原子写入、格式校验、缓存身份或配对时序断言。确认没有 BWPro 文件改动、没有真实素材进入 git、没有遗留后台任务。

- [x] **Step 6: 最终验证并提交文档**

再次运行 `uv run pytest -q` 和 `git status --short`，将真实统计记入 README 和本计划的完成勾选，然后：

```bash
git add README.md docs/superpowers/plans/2026-12-22-bwpro-animation-assets.md
git commit -m "docs: 记录动效资源提取验收"
git push
```
