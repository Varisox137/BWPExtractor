import json
from pathlib import Path
import runpy
import subprocess

from imageio_ffmpeg import get_ffmpeg_exe
import pytest
from PIL import Image

from bwp_extractor.battle_assets import (
    CATEGORIES,
    Sample,
    build_battle_index,
    classify_resource,
    export_sample,
    write_contact_sheet,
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


MULTI_PLIST = b'''<?xml version="1.0"?><plist><dict>
<key>frames</key><dict>
<key>first.png</key><dict>
<key>spriteOffset</key><string>{1,-1}</string>
<key>spriteSize</key><string>{2,3}</string>
<key>spriteSourceSize</key><string>{6,7}</string>
<key>textureRect</key><string>{{7,11},{2,3}}</string>
<key>textureRotated</key><true/>
</dict>
<key>second.png</key><dict>
<key>spriteOffset</key><string>{1,-1}</string>
<key>spriteSize</key><string>{2,3}</string>
<key>spriteSourceSize</key><string>{6,7}</string>
<key>textureRect</key><string>{{7,11},{2,3}}</string>
<key>textureRotated</key><true/>
</dict>
<key>third.png</key><dict>
<key>spriteOffset</key><string>{1,-1}</string>
<key>spriteSize</key><string>{2,3}</string>
<key>spriteSourceSize</key><string>{6,7}</string>
<key>textureRect</key><string>{{7,11},{2,3}}</string>
<key>textureRotated</key><true/>
</dict></dict>
<key>metadata</key><dict><key>textureFileName</key><string>texture.png</string>
<key>size</key><string>{20,20}</string></dict>
</dict></plist>'''


TWO_PLIST = b'''<?xml version="1.0"?><plist><dict>
<key>frames</key><dict>
<key>first.png</key><dict>
<key>spriteOffset</key><string>{1,-1}</string>
<key>spriteSize</key><string>{2,3}</string>
<key>spriteSourceSize</key><string>{6,7}</string>
<key>textureRect</key><string>{{7,11},{2,3}}</string>
<key>textureRotated</key><true/>
</dict>
<key>second.png</key><dict>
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


def make_sample_archive(root: Path) -> Path:
    archive = make_archive(root)
    samples = (
        (
            "1b3bd23c.text",
            "f353c292.png",
            "friends_battle_fire_partical_02",
        ),
        ("84a83a27.text", "9af0d477.png", "common_roundlight_hilai_1"),
    )
    for metadata, texture, logical_name in samples:
        plist = PLIST.replace(
            b"<string>texture.png</string>",
            f"<string>{logical_name}.png</string>".encode(),
        )
        (archive / metadata).write_bytes(plist)
        make_texture(archive / texture)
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


def test_build_battle_index_uses_logical_texture_names(tmp_path):
    gui_root = tmp_path / "gui"
    archive = make_archive(gui_root)
    orb_plist = PLIST.replace(
        b"<string>texture.png</string>",
        b"<string>friends_battle_fire_partical_02.png</string>",
    )
    turn_plist = PLIST.replace(
        b"<string>texture.png</string>",
        b"<string>common_roundlight_hilai_1.png</string>",
    )
    (archive / "a1b2c3.text").write_bytes(orb_plist)
    (archive / "d4e5f6.text").write_bytes(turn_plist)
    (archive / "not-an-atlas.text").write_text("plain text", encoding="utf-8")

    index = build_battle_index(gui_root, {"friends_battle_fire_partical_02"})

    assert tuple(index) == CATEGORIES
    assert index["cardbacks"] == []
    exported = index["orb"][0]
    assert exported == {
        "name": "friends_battle_fire_partical_02",
        "category": "orb",
        "source_archive": "gui.npk",
        "source_entry": "a1b2c3",
        "metadata_path": "a1b2c3.text",
        "texture_references": ["friends_battle_fire_partical_02.png"],
        "frame_count": 1,
        "status": "exported",
        "notes": [],
    }
    unresolved = index["turn_start"][0]
    assert unresolved["name"] == "common_roundlight_hilai_1"
    assert unresolved["source_entry"] == "d4e5f6"
    assert unresolved["status"] == "unresolved"
    assert unresolved["notes"] == ["texture_unconfirmed"]


def test_build_battle_index_falls_back_to_independent_atlas_frames(tmp_path):
    gui_root = tmp_path / "gui"
    archive = make_archive(gui_root)
    frame_plist = (
        MULTI_PLIST.replace(
            b"<key>first.png</key>",
            b"<key>gui/ui/combat/bg_lingzhou.png</key>",
        )
        .replace(
            b"<key>second.png</key>",
            b"<key>gui/ui/combat/bg_cardbuff.png</key>",
        )
        .replace(
            b"<key>third.png</key>",
            b"<key>gui/ui/common/img_touxiangkuang.png</key>",
        )
    )
    atlases = (
        ("00-combat.text", "combat.png"),
        ("01-orb.text", "friends_battle_fire_partical_02.png"),
        ("02-turn.text", "common_roundlight_hilai_1.png"),
    )
    for metadata, texture_name in atlases:
        plist = frame_plist.replace(
            b"<string>texture.png</string>",
            f"<string>{texture_name}</string>".encode(),
        )
        (archive / metadata).write_bytes(plist)

    index = build_battle_index(
        gui_root,
        {"friends_battle_fire_partical_02", "common_roundlight_hilai_1"},
    )

    assert index["invocations"] == [
        {
            "name": "bg_lingzhou",
            "category": "invocations",
            "source_archive": "gui.npk",
            "source_entry": "00-combat",
            "metadata_path": "00-combat.text",
            "texture_references": ["combat.png"],
            "frame_count": 1,
            "status": "unresolved",
            "notes": ["texture_unconfirmed"],
        }
    ]
    assert [entry["name"] for entry in index["assault_boosts"]] == ["bg_cardbuff"]
    assert [entry["name"] for entry in index["player_frames"]] == [
        "img_touxiangkuang"
    ]
    assert [
        (entry["name"], entry["frame_count"], entry["status"])
        for entry in index["orb"]
    ] == [("friends_battle_fire_partical_02", 3, "exported")]
    assert [
        (entry["name"], entry["frame_count"], entry["status"])
        for entry in index["turn_start"]
    ] == [("common_roundlight_hilai_1", 3, "exported")]
    assert index["battle_themes"] == []
    assert index["cardbacks"] == []


def test_build_battle_index_reads_gb2312_and_keeps_later_orb(tmp_path):
    gui_root = tmp_path / "gui"
    archive = make_archive(gui_root)
    gb2312_plist = (
        PLIST.decode("utf-8")
        .replace(
            '<?xml version="1.0"?>',
            '<?xml version="1.0" encoding="gb2312"?>',
        )
        .replace(
            "<string>texture.png</string>",
            "<string>common_roundlight_hilai_1.png</string>",
        )
        .replace(
            "<key>metadata</key><dict>",
            "<key>metadata</key><dict><key>说明</key><string>回合开始</string>",
        )
        .encode("gb2312")
    )
    orb_plist = PLIST.replace(
        b"<string>texture.png</string>",
        b"<string>friends_battle_fire_partical_02.png</string>",
    )
    (archive / "00-gb2312.text").write_bytes(gb2312_plist)
    (archive / "99-orb.text").write_bytes(orb_plist)

    index = build_battle_index(gui_root, {"friends_battle_fire_partical_02"})

    assert index["turn_start"][0]["name"] == "common_roundlight_hilai_1"
    assert index["turn_start"][0]["frame_count"] == 1
    assert index["turn_start"][0]["status"] == "unresolved"
    assert index["orb"][0]["name"] == "friends_battle_fire_partical_02"
    assert index["orb"][0]["status"] == "exported"


@pytest.mark.parametrize(
    "invalid_xml",
    [
        b'<?xml version="1.0" encoding="x-unknown"?><plist/>',
        b'<?xml version="1.0" encoding="gb2312"?><plist><dict>\xff</dict></plist>',
    ],
)
def test_build_battle_index_isolates_xml_encoding_errors(tmp_path, invalid_xml):
    gui_root = tmp_path / "gui"
    archive = make_archive(gui_root)
    orb_plist = PLIST.replace(
        b"<string>texture.png</string>",
        b"<string>friends_battle_fire_partical_02.png</string>",
    )
    (archive / "00-invalid.text").write_bytes(invalid_xml)
    (archive / "99-orb.text").write_bytes(orb_plist)

    index = build_battle_index(gui_root, {"friends_battle_fire_partical_02"})

    assert index["orb"][0]["name"] == "friends_battle_fire_partical_02"
    assert index["orb"][0]["status"] == "exported"


def test_build_battle_index_records_invalid_structure_and_continues(tmp_path):
    gui_root = tmp_path / "gui"
    archive = make_archive(gui_root)
    invalid_plist = b'''<?xml version="1.0"?><plist><dict>
<key>frames</key><dict><key>broken.png</key><array><string>bad</string></array></dict>
<key>metadata</key><dict>
<key>textureFileName</key><string>common_roundlight_hilai_1.png</string>
<key>size</key><string>{20,20}</string></dict>
</dict></plist>'''
    valid_plist = PLIST.replace(
        b"<string>texture.png</string>",
        b"<string>friends_battle_fire_partical_02.png</string>",
    )
    (archive / "00-invalid.text").write_bytes(invalid_plist)
    (archive / "99-valid.text").write_bytes(valid_plist)

    index = build_battle_index(gui_root, {"friends_battle_fire_partical_02"})

    assert index["orb"][0]["status"] == "exported"
    assert index["turn_start"] == [
        {
            "name": "common_roundlight_hilai_1",
            "category": "turn_start",
            "source_archive": "gui.npk",
            "source_entry": "00-invalid",
            "metadata_path": "00-invalid.text",
            "texture_references": ["common_roundlight_hilai_1.png"],
            "frame_count": 0,
            "status": "unresolved",
            "notes": ["invalid_metadata"],
        }
    ]


def test_build_battle_index_records_non_string_texture_name_and_continues(tmp_path):
    gui_root = tmp_path / "gui"
    archive = make_archive(gui_root)
    invalid_plist = PLIST.replace(
        b"<string>texture.png</string>", b"<integer>7</integer>"
    )
    valid_plist = PLIST.replace(
        b"<string>texture.png</string>",
        b"<string>friends_battle_fire_partical_02.png</string>",
    )
    (archive / "common_roundlight_hilai_1.text").write_bytes(invalid_plist)
    (archive / "zz-valid.text").write_bytes(valid_plist)

    index = build_battle_index(gui_root, {"friends_battle_fire_partical_02"})

    assert index["turn_start"] == [
        {
            "name": "common_roundlight_hilai_1",
            "category": "turn_start",
            "source_archive": "gui.npk",
            "source_entry": "common_roundlight_hilai_1",
            "metadata_path": "common_roundlight_hilai_1.text",
            "texture_references": [],
            "frame_count": 0,
            "status": "unresolved",
            "notes": ["invalid_metadata"],
        }
    ]
    assert index["orb"][0]["name"] == "friends_battle_fire_partical_02"
    assert index["orb"][0]["status"] == "exported"


def test_export_sample_writes_sheet_report_and_webm(tmp_path):
    gui_root = tmp_path / "gui"
    archive = make_archive(gui_root)
    (archive / "demo.text").write_bytes(PLIST)
    make_texture(archive / "texture.png")
    output_root = tmp_path / "output"
    commands = []
    concat_texts = []

    def fake_ffmpeg(command: list[str]) -> None:
        commands.append(command)
        concat_path = Path(command[command.index("-i") + 1])
        concat_texts.append(concat_path.read_text(encoding="utf-8"))
        assert "libvpx-vp9" in command
        assert "yuva420p" in command
        assert command[command.index("-crf") + 1] == "4"
        assert command[command.index("-b:v") + 1] == "0"
        assert "-framerate" not in command
        assert command[command.index("-r") + 1] == "24"
        assert command[command.index("-frames:v") + 1] == "1"
        assert command.index("-r") > command.index("-i")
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
    assert "frames/demo.png" in concat_texts[0]
    assert not concat_path.exists()
    assert (output_root / "orb/demo/preview.webm").exists()


def test_export_sample_preserves_multi_frame_layout_and_concat_order(tmp_path):
    gui_root = tmp_path / "gui"
    archive = make_archive(gui_root)
    (archive / "multi.text").write_bytes(MULTI_PLIST)
    make_texture(archive / "texture.png")
    output_root = tmp_path / "output"
    commands = []
    concat_texts = []

    def fake_ffmpeg(command: list[str]) -> None:
        commands.append(command)
        concat_path = Path(command[command.index("-i") + 1])
        concat_texts.append(concat_path.read_text(encoding="utf-8"))
        Path(command[-1]).touch()

    sample = Sample("orb", "multi", "multi.text", "texture.png", False)
    result = export_sample(sample, gui_root, output_root, fake_ffmpeg, fps=25)

    asset = json.loads(
        (output_root / "orb/multi/asset.json").read_text(encoding="utf-8")
    )
    assert asset["canvas_size"] == [6, 7]
    assert asset["columns"] == 2
    assert asset["frame_count"] == 3
    assert asset["pages"] == [
        {"page": 0, "file": "sheet.png", "frames": [0, 1, 2]}
    ]
    assert [frame["file"] for frame in asset["frames"]] == [
        "frames/first.png",
        "frames/second.png",
        "frames/third.png",
    ]
    assert [frame["rect"] for frame in asset["frames"]] == [
        [0, 0, 6, 7],
        [6, 0, 6, 7],
        [0, 7, 6, 7],
    ]
    with Image.open(output_root / "orb/multi/sheet.png") as sheet:
        assert sheet.size == (12, 14)
    assert [Path(path).name for path in result["frame_paths"]] == [
        "first.png",
        "second.png",
        "third.png",
    ]

    command = commands[0]
    assert command[command.index("-r") + 1] == "25"
    assert command[command.index("-frames:v") + 1] == "3"
    assert "-framerate" not in command
    concat_path = Path(command[command.index("-i") + 1])
    concat_files = [
        line for line in concat_texts[0].splitlines() if line.startswith("file ")
    ]
    assert concat_files == [
        "file 'frames/first.png'",
        "file 'frames/second.png'",
        "file 'frames/third.png'",
        "file 'frames/third.png'",
    ]
    assert not concat_path.exists()


def test_export_sample_webm_has_exact_frame_count_and_alpha(tmp_path):
    gui_root = tmp_path / "gui"
    archive = make_archive(gui_root)
    two_plist = TWO_PLIST.replace(
        b"<key>spriteSourceSize</key><string>{6,7}</string>",
        b"<key>spriteSourceSize</key><string>{8,8}</string>",
    )
    (archive / "two.text").write_bytes(two_plist)
    make_texture(archive / "texture.png")
    output_root = tmp_path / "output"
    ffmpeg = get_ffmpeg_exe()

    def run_ffmpeg(command: list[str]) -> None:
        subprocess.run([ffmpeg, *command[1:]], check=True, capture_output=True)

    sample = Sample("orb", "two", "two.text", "texture.png", False)
    result = export_sample(sample, gui_root, output_root, run_ffmpeg)

    decoded = subprocess.run(
        [
            ffmpeg,
            "-v",
            "error",
            "-c:v",
            "libvpx-vp9",
            "-i",
            str(output_root / "orb/two/preview.webm"),
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgba",
            "-",
        ],
        check=True,
        capture_output=True,
    )
    frame_size = 8 * 8 * 4
    assert result["frame_count"] == 2
    assert len(decoded.stdout) == 2 * frame_size
    alpha = decoded.stdout[3::4]
    assert 0 in alpha
    assert any(value > 0 for value in alpha)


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
    assert not (tmp_path / "output/orb/demo/frames.txt").exists()


def test_write_contact_sheet_reopens_with_positive_dimensions(tmp_path):
    frames_dir = tmp_path / "frames"
    frames_dir.mkdir()
    frame_paths = []
    for index, color in enumerate(((255, 0, 0, 255), (0, 255, 0, 128))):
        frame_path = frames_dir / f"{index}.png"
        Image.new("RGBA", (12, 8), color).save(frame_path)
        frame_paths.append(str(frame_path))
    destination = tmp_path / "reports/contact-sheet.png"

    write_contact_sheet(
        [
            {
                "name": "demo",
                "category": "orb",
                "frame_count": 2,
                "frame_paths": frame_paths,
                "fps": 24,
                "loop": True,
            }
        ],
        destination,
    )

    with Image.open(destination) as contact_sheet:
        contact_sheet.load()
        assert contact_sheet.format == "PNG"
        assert contact_sheet.width > 0
        assert contact_sheet.height > 0


def test_battle_assets_cli_exports_samples_and_writes_reports(tmp_path, monkeypatch):
    main = runpy.run_path("scripts/export_battle_assets.py")["main"]
    gui_root = tmp_path / "gui"
    make_sample_archive(gui_root)
    output_root = tmp_path / "output"
    commands = []

    def fake_run(command, check):
        assert check is True
        assert command[0] == "ffmpeg-from-test"
        commands.append(command)
        Path(command[-1]).touch()

    monkeypatch.setitem(main.__globals__, "get_ffmpeg_exe", lambda: "ffmpeg-from-test")
    monkeypatch.setattr(main.__globals__["subprocess"], "run", fake_run)

    exit_code = main(
        ["--gui-root", str(gui_root), "--output", str(output_root)]
    )

    assert exit_code == 0
    assert len(commands) == 2
    report = json.loads(
        (output_root / "reports/export.json").read_text(encoding="utf-8")
    )
    assert report["exported"] == 2
    assert report["failed"] == 0
    assert [
        (result["name"], result["status"], result["frame_count"], result["fps"])
        for result in report["results"]
    ] == [
        ("friends_battle_fire_partical_02", "exported", 1, 24),
        ("common_roundlight_hilai_1", "exported", 1, 24),
    ]
    index = json.loads((output_root / "index.json").read_text(encoding="utf-8"))
    assert index["orb"][0]["status"] == "exported"
    assert index["turn_start"][0]["status"] == "exported"
    with Image.open(output_root / "reports/contact-sheet.png") as contact_sheet:
        contact_sheet.load()
        assert contact_sheet.width > 0
        assert contact_sheet.height > 0


def test_battle_assets_cli_records_failures_and_returns_one(tmp_path, monkeypatch):
    main = runpy.run_path("scripts/export_battle_assets.py")["main"]
    gui_root = tmp_path / "gui"
    make_sample_archive(gui_root)
    output_root = tmp_path / "output"

    def fake_run(command, check):
        assert check is True
        if "friends_battle_fire_partical_02" in command[-1]:
            raise OSError("encoder unavailable")
        Path(command[-1]).touch()

    monkeypatch.setitem(main.__globals__, "get_ffmpeg_exe", lambda: "ffmpeg-from-test")
    monkeypatch.setattr(main.__globals__["subprocess"], "run", fake_run)

    exit_code = main(
        ["--gui-root", str(gui_root), "--output", str(output_root)]
    )

    assert exit_code == 1
    report = json.loads(
        (output_root / "reports/export.json").read_text(encoding="utf-8")
    )
    assert report["exported"] == 1
    assert report["failed"] == 1
    assert [
        (result["name"], result["status"], result["frame_count"])
        for result in report["results"]
    ] == [
        ("friends_battle_fire_partical_02", "failed", 0),
        ("common_roundlight_hilai_1", "exported", 1),
    ]
    assert "ffmpeg" in report["results"][0]["error"]
    index = json.loads((output_root / "index.json").read_text(encoding="utf-8"))
    assert index["orb"][0]["status"] == "unresolved"
    assert index["turn_start"][0]["status"] == "exported"
    assert not (output_root / "reports/contact-sheet.png").exists()
