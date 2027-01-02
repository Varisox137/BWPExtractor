import json
from pathlib import Path

import pytest
from PIL import Image

from bwp_extractor.battle_assets import (
    CATEGORIES,
    Sample,
    build_battle_index,
    classify_resource,
    export_sample,
)


PLIST = b'''<?xml version="1.0"?><plist><dict>
<key>frames</key><dict><key>demo.png</key><dict>
<key>spriteOffset</key><string>{1,-1}</string>
<key>spriteSize</key><string>{2,3}</string>
<key>spriteSourceSize</key><string>{6,7}</string>
<key>textureRect</key><string>{{7,11},{2,3}}</string>
<key>textureRotated</key><true/>
</dict></dict>
<key>metadata</key><dict><key>textureFileName</key><string>texture.png</string>
<key>size</key><string>{20,20}</string></dict>
</dict></plist>'''


def make_texture(path: Path) -> None:
    texture = Image.new("RGBA", (20, 20), (0, 0, 0, 0))
    texture.putpixel((7, 11), (200, 100, 50, 128))
    texture.putpixel((8, 12), (0, 255, 0, 255))
    texture.save(path)


def make_archive(root: Path) -> Path:
    archive = root / "raw/gui.npk"
    archive.mkdir(parents=True)
    return archive


@pytest.mark.parametrize(
    ("name", "category"),
    [
        ("friends_battle_fire_partical_02", "orb"),
        ("gui/ui/combat/bg_lingzhou.png", "invocations"),
        ("gui/ui/combat/bg_cardbuff.png", "assault_boosts"),
        ("gui/ui/common/img_touxiangkuang.png", "player_frames"),
        ("gui/ui/common/frame_head_01.png", "player_frames"),
        ("common_roundlight_hilai_1", "turn_start"),
        ("gui/ui/battle/scene_moon.png", "battle_themes"),
        ("cardbacks/moon.png", "cardbacks"),
        ("gui/ui/card_back/moon.png", "cardbacks"),
    ],
)
def test_classify_resource(name, category):
    assert classify_resource(name) == category


@pytest.mark.parametrize(
    "name",
    [
        "gui/ui/activity/battle_carnival.png",
        "gui/ui/common/battle_button.png",
        "gui/ui/activity/fireworks.png",
    ],
)
def test_classify_resource_rejects_unrelated_ui(name):
    assert classify_resource(name) is None


def test_build_battle_index_marks_exported_and_unresolved(tmp_path):
    gui_root = tmp_path / "gui"
    archive = make_archive(gui_root)
    (archive / "friends_battle_fire_partical_02.text").write_bytes(PLIST)
    (archive / "common_roundlight_hilai_1.text").write_bytes(PLIST)
    make_texture(archive / "texture.png")
    (archive / "not-an-atlas.text").write_text("plain text", encoding="utf-8")

    index = build_battle_index(gui_root, {"friends_battle_fire_partical_02"})

    assert tuple(index) == CATEGORIES
    assert index["cardbacks"] == []
    exported = index["orb"][0]
    assert exported == {
        "name": "friends_battle_fire_partical_02",
        "category": "orb",
        "source_archive": "gui.npk",
        "source_entry": "friends_battle_fire_partical_02.text",
        "metadata_path": "friends_battle_fire_partical_02.text",
        "texture_references": ["texture.png"],
        "frame_count": 1,
        "status": "exported",
        "notes": [],
    }
    unresolved = index["turn_start"][0]
    assert unresolved["status"] == "unresolved"
    assert unresolved["notes"] == ["texture_unconfirmed"]


def test_export_sample_writes_sheet_report_and_webm(tmp_path):
    gui_root = tmp_path / "gui"
    archive = make_archive(gui_root)
    (archive / "demo.text").write_bytes(PLIST)
    make_texture(archive / "texture.png")
    output_root = tmp_path / "output"
    commands = []

    def fake_ffmpeg(command: list[str]) -> None:
        commands.append(command)
        assert "libvpx-vp9" in command
        assert "yuva420p" in command
        assert command[command.index("-crf") + 1] == "4"
        assert command[command.index("-b:v") + 1] == "0"
        assert command[command.index("-framerate") + 1] == "24"
        assert command[-1].endswith("preview.webm")
        Path(command[-1]).touch()

    sample = Sample("orb", "demo", "demo.text", "texture.png", True)
    result = export_sample(sample, gui_root, output_root, fake_ffmpeg)

    asset_path = output_root / "orb/demo/asset.json"
    asset = json.loads(asset_path.read_text(encoding="utf-8"))
    assert asset == {
        "schema_version": 1,
        "name": "demo",
        "category": "orb",
        "animated": True,
        "fps": 24,
        "loop": True,
        "canvas_size": [6, 7],
        "frame_count": 1,
        "image": "sheet.png",
        "frame_width": 6,
        "frame_height": 7,
        "columns": 1,
        "pages": [{"page": 0, "file": "sheet.png", "frames": [0]}],
        "frames": [
            {
                "file": "frames/demo.png",
                "duration_ms": 42,
                "page": 0,
                "rect": [0, 0, 6, 7],
            }
        ],
        "preview": "preview.webm",
        "source": {
            "archive": "gui.npk",
            "metadata": "demo.text",
            "texture": "texture.png",
        },
    }
    frame_path = output_root / "orb/demo/frames/demo.png"
    assert result == {
        "status": "exported",
        "category": "orb",
        "name": "demo",
        "frame_count": 1,
        "frame_paths": [str(frame_path)],
        "fps": 24,
        "loop": True,
    }
    with Image.open(output_root / "orb/demo/sheet.png") as sheet:
        assert sheet.size == (6, 7)
        assert sheet.getpixel((3, 5)) == (200, 100, 50, 128)
        assert sheet.getpixel((4, 4)) == (0, 255, 0, 255)
    assert len(commands) == 1
    concat_path = Path(commands[0][commands[0].index("-i") + 1])
    assert "frames/demo.png" in concat_path.read_text(encoding="utf-8")
    assert (output_root / "orb/demo/preview.webm").exists()


def test_export_sample_encoding_failure_leaves_no_success_report(tmp_path):
    gui_root = tmp_path / "gui"
    archive = make_archive(gui_root)
    (archive / "demo.text").write_bytes(PLIST)
    make_texture(archive / "texture.png")

    def failing_ffmpeg(command: list[str]) -> None:
        raise OSError("encoder unavailable")

    sample = Sample("orb", "demo", "demo.text", "texture.png", True)
    with pytest.raises(RuntimeError, match="ffmpeg"):
        export_sample(sample, gui_root, tmp_path / "output", failing_ffmpeg)

    assert not (tmp_path / "output/orb/demo/asset.json").exists()
