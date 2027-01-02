# 对局资源索引与首批动画导出 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 建立七类对局资源索引，并将鬼火与回合开始光效导出为透明 WebM、sprite sheet 和机器可读帧元数据。

**Architecture:** `texture_packer.py` 只负责 plist 解析与单帧几何还原；`battle_assets.py` 负责分类索引、样例导出、sprite sheet 和报告；CLI 只做参数解析与调用。原始 NPK 输出只读，新产物独立写入 `output/battle-assets/`。

**Tech Stack:** Python 3.12+、标准库 `xml.etree.ElementTree`、Pillow、imageio-ffmpeg、pytest。

## Global Constraints

- 类别固定为 `invocations`、`orb`、`assault_boosts`、`player_frames`、`turn_start`、`battle_themes`、`cardbacks`。
- 正式播放使用 sprite sheet；WebM 仅供预览，使用 VP9 `yuva420p`，不固定拉伸到 2048 视窗。
- 首期样例为 `friends_battle_fire_partical_02` 和 `common_roundlight_hilai_1`，默认 24 fps，前者循环、后者单次。
- 原始 `animation-*` 输出和 BWPro 均不修改；未解析资源必须标为 `unresolved`，不能伪造路径。
- 两个样例纹理分别为 `f353c292.png` 和 `9af0d477.png`，不使用其他同尺寸纹理。
- 设计依据：`docs/superpowers/specs/2027-01-02-battle-assets-design.md`。

---

### Task 1: TexturePacker 解析与几何还原

**Files:**
- Create: `src/bwp_extractor/texture_packer.py`
- Test: `tests/test_texture_packer.py`

**Interfaces:**
- Produces: `PackedFrame(name, rect, rotated, offset, size, source_size)`。
- Produces: `TextureAtlas(frames, texture_name, texture_size)`。
- Produces: `parse_texture_atlas(data: bytes) -> TextureAtlas`。
- Produces: `render_packed_frame(texture: Image.Image, frame: PackedFrame) -> Image.Image`。

- [ ] **Step 1: 编写 plist、旋转和 offset 测试**

```python
from PIL import Image
from bwp_extractor.texture_packer import parse_texture_atlas, render_packed_frame

PLIST = b'''<?xml version="1.0"?><plist><dict>
<key>frames</key><dict><key>demo.png</key><dict>
<key>spriteOffset</key><string>{1,-1}</string>
<key>spriteSize</key><string>{2,3}</string>
<key>spriteSourceSize</key><string>{6,7}</string>
<key>textureRect</key><string>{{7,11},{2,3}}</string>
<key>textureRotated</key><true/>
</dict></dict>
<key>metadata</key><dict><key>textureFileName</key><string>demo.png</string>
<key>size</key><string>{20,20}</string></dict>
</dict></plist>'''


def test_parse_and_render_rotated_frame():
    atlas = parse_texture_atlas(PLIST)
    frame = atlas.frames[0]
    assert frame.name == "demo.png"
    assert frame.rect == (7, 11, 2, 3)
    assert frame.rotated is True
    assert frame.offset == (1, -1)
    assert frame.size == (2, 3)
    assert frame.source_size == (6, 7)
    assert atlas.texture_name == "demo.png"
    assert atlas.texture_size == (20, 20)

    texture = Image.new("RGBA", (20, 20), (0, 0, 0, 0))
    texture.putpixel((7, 11), (200, 100, 50, 128))
    texture.putpixel((8, 13), (0, 255, 0, 255))
    result = render_packed_frame(texture, frame)
    assert result.size == (6, 7)
    assert result.getpixel((3, 4)) == (200, 100, 50, 128)
    assert result.getpixel((5, 3)) == (0, 255, 0, 255)
    assert result.getpixel((0, 0)) == (0, 0, 0, 0)
```

再添加非旋转反例：`textureRotated=false` 时不得交换宽高。用 `pytest.raises(ValueError, match="frames")` 验证缺少 frames 的 plist 会显式失败。

- [ ] **Step 2: 运行测试并确认模块不存在**

Run: `uv run pytest -q tests/test_texture_packer.py`
Expected: FAIL，提示无法导入 `bwp_extractor.texture_packer`。

- [ ] **Step 3: 实现最小 plist 解析和帧渲染**

使用 dataclass 定义上述接口。XML 转换器递归处理 `dict/array/real/integer/string/true/false`，点矩形字符串用 `re.findall(r"-?\d+", value)` 转为四个 int；两个 int 用于 offset/size/source_size。

```python
def render_packed_frame(texture, frame):
    x, y, width, height = frame.rect
    crop_width, crop_height = (height, width) if frame.rotated else (width, height)
    sprite = texture.crop((x, y, x + crop_width, y + crop_height))
    if frame.rotated:
        sprite = sprite.transpose(Image.Transpose.ROTATE_90)
    if sprite.size != frame.size:
        raise ValueError(f"Packed sprite size mismatch: {frame.name}")
    left = round((frame.source_size[0] - frame.size[0]) / 2 + frame.offset[0])
    top = round((frame.source_size[1] - frame.size[1]) / 2 - frame.offset[1])
    canvas = Image.new("RGBA", frame.source_size, (0, 0, 0, 0))
    canvas.paste(sprite, (left, top))
    return canvas
```

解析后校验 frame 非空、texture_name 非空、纹理尺寸为正；不允许把无效 XML 当成空动画。

- [ ] **Step 4: 运行几何测试**

Run: `uv run pytest -q tests/test_texture_packer.py`
Expected: 全部 PASS。

- [ ] **Step 5: 提交解析器**

```bash
git add src/bwp_extractor/texture_packer.py tests/test_texture_packer.py
git commit -m "feat: 解析并还原 TexturePacker 帧"
git push
```

---

### Task 2: 七类索引与样例 sprite sheet 导出

**Files:**
- Create: `src/bwp_extractor/battle_assets.py`
- Test: `tests/test_battle_assets.py`

**Interfaces:**
- Consumes: Task 1 的 `parse_texture_atlas` 与 `render_packed_frame`。
- Produces: `CATEGORIES = ("invocations", "orb", "assault_boosts", "player_frames", "turn_start", "battle_themes", "cardbacks")`。
- Produces: `classify_resource(name: str) -> str | None`。
- Produces: `build_battle_index(gui_root: Path, exported: set[str]) -> dict`。
- Produces: `export_sample(sample: Sample, gui_root: Path, output_root: Path, run_ffmpeg: Callable[[list[str]], None], fps: int = 24) -> dict`。
- Produces: `Sample(category, name, metadata, texture, loop)`，其中后两项为相对 `gui_root/raw/gui.npk` 的文件名。

- [ ] **Step 1: 编写分类、索引状态和样例导出测试**

分类断言：`friends_battle_fire_partical_02 -> orb`、`gui/ui/combat/bg_lingzhou.png -> invocations`、`gui/ui/combat/bg_cardbuff.png -> assault_boosts`、`gui/ui/common/img_touxiangkuang.png -> player_frames`、`common_roundlight_hilai_1 -> turn_start`、`cardbacks/moon.png -> cardbacks`，无关活动 UI 返回 None。

在 tmp_path 写两个小 plist 和纹理，调用 `build_battle_index(gui_root, {"friends_battle_fire_partical_02"})`：七个键全部存在，鬼火为 `exported`，另一个有纹理引用但未确认的 plist 为 `unresolved`。空 `cardbacks` 列表合法。

样例测试使用上述旋转帧：

```python
sample = Sample("orb", "demo", "demo.text", "texture.png", True)
result = export_sample(sample, gui_root, output_root, fake_ffmpeg)
asset = json.loads((output_root / "orb/demo/asset.json").read_text())
assert asset["fps"] == 24
assert asset["loop"] is True
assert asset["animated"] is True
assert asset["image"] == "sheet.png"
assert asset["frame_width"] == 6
assert asset["frame_height"] == 7
assert asset["columns"] == 1
assert asset["frame_count"] == 1
assert asset["frames"][0]["rect"] == [0, 0, 6, 7]
assert result["status"] == "exported"
```

`fake_ffmpeg(command: list[str])` 必须检查传入参数包含 `libvpx-vp9`、`yuva420p` 和输出文件名，并在命令最后一个路径创建空输出文件，不调用真实编码器；`export_sample` 只通过该 callable 执行编码。

- [ ] **Step 2: 运行测试并确认失败**

Run: `uv run pytest -q tests/test_battle_assets.py`
Expected: FAIL，提示模块或导出函数不存在。

- [ ] **Step 3: 实现样例导出与报告**

`export_sample` 顺序执行：

1. 读取并解析 `gui_root/raw/gui.npk/<metadata>` 和纹理。
2. 按 plist 顺序渲染到 `<category>/<name>/frames/<原 frame stem>.png`。
3. 以 `ceil(sqrt(frame_count))` 为列数，将所有逻辑帧写入 `sheet.png`，帧尺寸使用统一的 `source_size`。
4. 写 `asset.json`，包含 `schema_version=1`、`name/category/animated/fps/loop/canvas_size/frame_count/image/frame_width/frame_height/columns/pages/frames/preview/source`；`canvas_size` 固定为单帧逻辑画布的 `[frame_width, frame_height]`，不是整张 sheet 尺寸。
5. 用 concat 文件按 plist 顺序编码 WebM，命令包含输出参数 `-r 24`、`libvpx-vp9`、`yuva420p`、`-crf 4` 和 `-b:v 0`；编码失败时抛出 `RuntimeError`，不留下成功报告。
6. 返回 `{"status": "exported", "category": sample.category, "name": sample.name, "frame_count": N, "frame_paths": [...], "fps": fps, "loop": sample.loop}`，供联系表使用。

`pages` 首期只有一页：`[{"page": 0, "file": "sheet.png", "frames": [0..N-1]}]`。`frames` 每项包含 `file`、`duration_ms`、`page`、`rect=[tile_x, tile_y, frame_width, frame_height]`。`source` 同时记录 `archive="gui.npk"`、`metadata`、`texture`。

- [ ] **Step 4: 实现分类索引**

`classify_resource` 只使用明确规则：鬼火原始名、`combat/bg_lingzhou`、出击 buff 条目、`touxiangkuang`/`frame_head`、`common_roundlight`、明确 battle 场景路径、`cardback`/`card_back`。无关活动 UI 不得仅凭 `battle` 一词归入主题。

`build_battle_index` 扫描 `gui_root/raw/gui.npk/*.text`，仅接受能由 Task 1 解析的 plist；分类和样例匹配使用 plist `textureFileName` 的逻辑文件名 stem，而不是哈希 metadata 文件名。每条记录保留设计要求的 `name/category/source_archive/source_entry/metadata_path/texture_references/frame_count/status/notes`，其中 `name` 为逻辑名，`source_entry` 为 metadata 文件 stem。`exported` 集合中的两个样例标为 exported，其余含未确认纹理引用的记录标为 unresolved，并注明 `texture_unconfirmed`。单个 XML 结构异常只记录该文件的 `invalid_metadata`，不得中断其他条目。返回 `{category: [...]}`，七类均初始化。

- [ ] **Step 5: 运行索引与导出测试**

Run: `uv run pytest -q tests/test_battle_assets.py tests/test_texture_packer.py`
Expected: 全部 PASS。

- [ ] **Step 6: 提交索引与导出器**

```bash
git add src/bwp_extractor/battle_assets.py tests/test_battle_assets.py
git commit -m "feat: 导出对局资源索引与序列帧"
git push
```

---

### Task 3: CLI、真实样例与文档验收

**Files:**
- Create: `scripts/export_battle_assets.py`
- Modify: `README.md`
- Modify: `tests/test_battle_assets.py`
- Generate: `output/battle-assets/`（不提交 Git）

**Interfaces:**
- Consumes: Task 2 的全部导出接口、`imageio_ffmpeg.get_ffmpeg_exe()` 和 `subprocess.run(command, check=True)` 封装的 ffmpeg callable。
- Produces: `uv run python scripts/export_battle_assets.py --gui-root output/Documents_res_gui_20261104_125208 --output output/battle-assets`。

- [ ] **Step 1: 添加两个真实样例定义和 CLI**

在 `battle_assets.py` 定义：

```python
SAMPLES = (
    Sample("orb", "friends_battle_fire_partical_02", "1b3bd23c.text", "f353c292.png", True),
    Sample("turn_start", "common_roundlight_hilai_1", "84a83a27.text", "9af0d477.png", False),
)
```

CLI 解析 `--gui-root`、`--output` 和可选 `--fps`（默认 24），调用所有样例导出，再调用 `build_battle_index(gui_root, {sample.name for sample in SAMPLES})` 写 `index.json`。`reports/export.json` 分项记录两个样例的 `exported/failed` 与帧数；任何样例失败时返回 1，不能用空索引冒充成功。

- [ ] **Step 2: 添加联系表与测试**

在 `battle_assets.py` 增加 `write_contact_sheet(results: list[dict], destination: Path) -> None`，每个样例一行展示所有逻辑帧缩略图，标注 `name/category/frame_count/fps/loop`。CLI 在成功导出后生成 `reports/contact-sheet.png`。

用 Pillow 的临时小图测试联系表尺寸大于零且文件可重新打开；该测试不得读取真实 output。

- [ ] **Step 3: 运行单元测试并提交代码与文档**

README 增加上述单行 CLI，说明七类术语、sprite sheet 为正式播放格式、WebM 仅供预览、默认 24 fps 尚不代表原版时序。随后运行：

Run: `uv run pytest -q tests/test_battle_assets.py tests/test_texture_packer.py`
Expected: 全部 PASS。

```bash
git add src/bwp_extractor/battle_assets.py scripts/export_battle_assets.py tests/test_battle_assets.py README.md
git commit -m "feat: 添加对局资源样例导出命令"
git push
```

- [ ] **Step 4: 执行真实导出**

```bash
uv run python scripts/export_battle_assets.py --gui-root output/Documents_res_gui_20261104_125208 --output output/battle-assets
```

Expected：`friends_battle_fire_partical_02` 为 9 帧，`common_roundlight_hilai_1` 为 21 帧，两个均 exported。

- [ ] **Step 5: 检查真实图片、WebM 和索引**

读取 `reports/contact-sheet.png`，逐帧检查旋转、offset、构图、透明边距和人物/特效无拉伸。用 Python 验证：

- 两个 `asset.json` 的文件、帧数、列数、页号和每个 rect 均与实际 `sheet.png` 一致；
- 所有 frames PNG 均可解码，画布分别统一为 194×272 和 150×150；
- 用 `imageio_ffmpeg.get_ffmpeg_exe()` 对两个 WebM 执行完整 `-f null -` 解码；
- 各抽取首帧为 PNG，确认 RGBA alpha 同时存在 0 和大于 0 的值；
- `index.json` 七类齐全，两个样例为 exported，其余未确认项保留 unresolved 和原因。

- [ ] **Step 6: 最终全量验证与工作区检查**

```bash
uv run pytest -q && git diff --check && git status --short
```

Expected：全部测试 PASS；没有临时 concat、抽帧或测试输出进入 Git；`output/battle-assets/` 保留作为交付产物。
