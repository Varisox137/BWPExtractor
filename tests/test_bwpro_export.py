from copy import deepcopy
import json
from pathlib import Path
import runpy
import threading
from types import SimpleNamespace

import pytest
from PIL import Image

from bwp_extractor.animation_sheets import write_sprite_sheet
import bwp_extractor.bwpro_export as export_module
from bwp_extractor.bwpro_export import (
    AnimationSource,
    SourceCollection,
    _manifest_complete,
    collect_animation_sources,
    export_all,
    export_source,
    is_loop_track,
    parse_animation_names,
    select_field_track,
    write_player_files,
)


def make_frames(directory: Path, count: int = 2) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    for index in range(count, 0, -1):
        Image.new("RGBA", (2, 3), (index, 0, 0, 255)).save(directory / f"{index:06d}.png")


def fake_export_files(
    command: list[str], *, empty_frames_for: str | None = None, frame_count: int = 2,
) -> SimpleNamespace:
    if "export" in command:
        assert command[command.index("-f") + 1] == "Custom"
        output = Path(command[command.index("-o") + 1])
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(b"webm")
    else:
        assert command[command.index("-c:v") + 1] == "libvpx-vp9"
        source = Path(command[command.index("-i") + 1])
        output = Path(command[-1]).parent
        if source.stem == empty_frames_for:
            output.mkdir(parents=True, exist_ok=True)
        else:
            make_frames(output, frame_count)
    return SimpleNamespace(returncode=0)


def make_multipage_manifest(tmp_path: Path) -> tuple[Path, dict]:
    root = tmp_path / "28105"
    frames_dir = root / "raw"
    frames_dir.mkdir(parents=True)
    for index in range(17):
        Image.new("RGBA", (2, 3), (index, 0, 0, 255)).save(frames_dir / f"{index}.png")
    sheet = write_sprite_sheet(frames_dir, "field", 30, True)
    (root / "field.webm").write_bytes(b"webm")
    document = {
        "schema_version": 2,
        "pixel_format": "yuva420p",
        "view_size": [2048, 2048],
        "view_scale": 2,
        "crf": 4,
        "id": "28105",
        "source": {"archive": "sample.npk"},
        "cutin_status": "missing_cutin",
        "tracks": {
            "field": {
                **sheet,
                "name": "battlestand",
                "file": "field.webm",
                "target": "art_window",
                "fit": "cover",
            },
        },
    }
    (root / "animation.json").write_text(json.dumps(document), encoding="utf-8")
    return root, document


def test_collect_saved_exact_duplicates_and_non_numeric(tmp_path: Path):
    root = tmp_path / "output"
    batch = root / "all-numeric-hero2"
    (batch / "reports").mkdir(parents=True)
    (batch / "reports/review-progress.json").write_text(json.dumps({
        "selections": {
            "aaaaaaaa": {"selected": "cccccccc", "selected_index": 1, "page": "28105.png"},
            "bbbbbbbb": {"selected": "dddddddd", "selected_index": 0, "page": "not-number.png"},
        },
    }), encoding="utf-8")
    (batch / "reports/summary.json").write_text(json.dumps({
        "archive": "spine_hero2.npk",
        "pairs": [{"atlas": "eeeeeeee", "skeleton": "skel-exact", "status": "exact", "selected": "eeeeeeee"}],
    }), encoding="utf-8")
    for atlas, page, skeleton in (
        ("aaaaaaaa", "28105.png", "skel-saved"),
        ("eeeeeeee", "28105.png", "skel-exact"),
    ):
        (batch / atlas / "reports").mkdir(parents=True)
        (batch / atlas / "manifest").mkdir(parents=True)
        (batch / atlas / "reports/spine-multi-match.json").write_text(json.dumps({
            "archive": "spine_hero2.npk", "skeleton": skeleton, "page": page,
        }), encoding="utf-8")
        (batch / atlas / "manifest/names.json").write_text(json.dumps({
            "cccccccc" if atlas == "aaaaaaaa" else "eeeeeeee": page,
        }), encoding="utf-8")
    (batch / "manifest").mkdir(exist_ok=True)
    (batch / "manifest/names.json").write_text('{"eeeeeeee": "28105.png"}', encoding="utf-8")
    (batch / "bbbbbbbb/manifest").mkdir(parents=True)
    (batch / "bbbbbbbb/manifest/names.json").write_text('{"dddddddd": "not-number.png"}', encoding="utf-8")
    earlier = root / "spine-multi-match-hero1"
    (earlier / "reports").mkdir(parents=True)
    (earlier / "reports/summary.json").write_text(json.dumps({
        "archive": "spine_hero1.npk",
        "pairs": [{"atlas": "ffffffff", "skeleton": "skel-first", "status": "exact", "selected": "ffffffff"}],
    }), encoding="utf-8")
    (earlier / "reports/review-progress.json").write_text(json.dumps({
        "selections": {"10101010": {"selected": "20202020", "selected_index": 0}},
    }), encoding="utf-8")
    (earlier / "10101010/reports").mkdir(parents=True)
    (earlier / "10101010/reports/spine-multi-match.json").write_text(json.dumps({
        "archive": "spine_hero1.npk", "skeleton": "legacy-saved-skel", "page": "18911.png",
    }), encoding="utf-8")
    (earlier / "10101010/manifest").mkdir(parents=True)
    (earlier / "10101010/manifest/names.json").write_text('{"20202020": "18911.png"}', encoding="utf-8")
    (earlier / "ffffffff/reports").mkdir(parents=True)
    (earlier / "ffffffff/reports/spine-multi-match.json").write_text(json.dumps({
        "archive": "spine_hero1.npk", "skeleton": "skel-first", "page": "28105.png",
    }), encoding="utf-8")
    (earlier / "manifest").mkdir(parents=True)
    (earlier / "manifest/names.json").write_text('{"ffffffff": "28105.png"}', encoding="utf-8")
    single = root / "all-numeric-hero1"
    (single / "reports").mkdir(parents=True)
    (single / "reports/summary.json").write_text(json.dumps({
        "archive": "spine_hero1.npk",
        "pairs": [{"atlas": "99999999", "skeleton": "single-exact-skel", "status": "exact", "selected": "77777777"}],
    }), encoding="utf-8")
    (single / "reports/review-progress.json").write_text(json.dumps({
        "selections": {"88888888": {"selected": "66666666", "selected_index": 0}},
    }), encoding="utf-8")
    for atlas, selected, page, skeleton in (
        ("99999999", "77777777", "18909.png", "single-exact-skel"),
        ("88888888", "66666666", "18910.png", "single-saved-skel"),
    ):
        (single / atlas / "reports").mkdir(parents=True)
        (single / atlas / "reports/spine-image-match.json").write_text(json.dumps({
            "archive": "spine_hero1.npk", "skeleton": skeleton, "selected": selected, "page": page,
        }), encoding="utf-8")
        (single / atlas / "manifest").mkdir()
        (single / atlas / "manifest/names.json").write_text(json.dumps({selected: page}), encoding="utf-8")

    collection = collect_animation_sources(root)

    assert [source.atlas for source in collection.sources] == ["88888888", "aaaaaaaa", "99999999"]
    source = next(source for source in collection.sources if source.atlas == "aaaaaaaa")
    assert {source.resource_id for source in collection.sources} == {"18909", "18910", "28105"}
    assert source.candidate == "cccccccc"
    assert source.candidate_index == 1
    assert source.skeleton == "skel-saved"
    assert source.status == "saved"
    assert [source.atlas for source in collection.duplicates] == ["eeeeeeee"]
    assert [source.atlas for source in collection.non_numeric] == ["bbbbbbbb"]
    assert all(
        source.batch != earlier
        for source in (*collection.sources, *collection.duplicates, *collection.non_numeric)
    )


def test_animation_name_parsing_and_track_preferences():
    names = parse_animation_names(">>>>>>>>>>>>>>> Animations >>>>>>>>>>>>>>>\nName\tDuration\nborn\t1\nbattlestand\t2\n")

    assert select_field_track(names) == "battlestand"
    assert select_field_track(["born_break", "born", "idle1"]) == "idle1"
    assert select_field_track(["other"]) == "other"
    assert export_module.select_cutin_track(["born_other", "born", "born_break"]) == "born_break"
    assert export_module.select_cutin_track(["born_other", "born"]) == "born"
    assert export_module.select_cutin_track(["born_other", "born_alt"]) == "born_other"
    assert export_module.select_cutin_track(["battlestand", "attack", "idle1"]) == "attack"
    assert export_module.select_cutin_track(["battlestand", "idle1", "deck_idle", "idle"]) is None
    assert export_module.select_cutin_track([]) is None
    assert export_module.select_cutin_track(["born"], field="born") == "born"
    assert export_module.select_cutin_track(["attack"], field="attack") is None
    assert export_module.select_cutin_track(["born", "attack"], field="attack") == "born"
    assert export_module.select_cutin_track(["born_other", "attack"], field="attack") == "born_other"
    assert export_module.select_cutin_track(["born", "attack"], field="born") == "born"
    assert export_module.select_cutin_track(["born_break"], field="born_break") == "born_break"
    assert export_module.select_cutin_track(["born_other"], field="born_other") == "born_other"


def test_export_source_writes_webm_and_player_files(tmp_path: Path):
    source = AnimationSource(
        tmp_path / "batch", "sample.npk", "aaaaaaaa", "skel", "cccccccc", 1, "28105.png", "saved",
    )
    skel = tmp_path / "skel.skel"
    atlas = tmp_path / "atlas.atlas"
    commands = []
    environments = []
    session = SimpleNamespace(
        viewer=tmp_path / "viewer.exe",
        filtered_items=[{"atlas": "aaaaaaaa"}],
        current={"candidates": [{"signature": "dddddddd"}, {"signature": "cccccccc"}]},
        index=0,
        candidate_index=0,
        set_filter=lambda _value: None,
        _candidate_bundle=lambda: (skel, atlas, "28105"),
    )

    def fake_run(command, **kwargs):
        commands.append(command)
        environments.append(kwargs["env"])
        if "query" in command:
            return SimpleNamespace(returncode=0, stdout="Name\tDuration\nborn_break\t2\nbattlestand\t3\n")
        return fake_export_files(command)

    original_run = export_module.subprocess.run
    original_env = export_module._subprocess_env
    export_module.subprocess.run = fake_run
    export_module._subprocess_env = lambda: {"PATH": "fallback"}
    environment = {}
    try:
        result = export_source(source, session, tmp_path / "out", environment=environment)
    finally:
        export_module.subprocess.run = original_run
        export_module._subprocess_env = original_env

    assert result == "exported"
    assert session.candidate_index == 1
    assert (tmp_path / "out/28105/field.webm").read_bytes() == b"webm"
    assert (tmp_path / "out/28105/cutin.webm").read_bytes() == b"webm"
    assert (tmp_path / "out/28105/field.png").is_file()
    assert (tmp_path / "out/28105/cutin.png").is_file()
    exports = [command for command in commands if "export" in command]
    webms = [command for command in exports if command[command.index("-f") + 1] == "Custom"]
    decodes = [command for command in commands if "-c:v" in command]
    assert len(webms) == 2
    assert len(decodes) == 2
    assert not any("Frames" in command for command in commands)
    assert {command[command.index("-a") + 1] for command in webms} == {"battlestand", "born_break"}
    assert {Path(command[command.index("-i") + 1]).name for command in decodes} == {"field.webm", "cutin.webm"}
    for command in exports:
        assert command[command.index("--fixed-view") + 1] == "w=2048,h=2048,x=0,y=0,s=2"
        assert command[command.index("--color") + 1] == "#00000000"
    for command in webms:
        assert command[command.index("--ff-pixfmt") + 1] == "yuva420p"
        assert "-crf 4" in command[command.index("--ff-args") + 1]
    for command in decodes:
        assert command[0] == str(export_module.get_ffmpeg_exe())
        assert command[command.index("-c:v") + 1] == "libvpx-vp9"
        assert Path(command[-1]).name == "%06d.png"
    assert len(environments) == 5
    assert all(item is environment for item in environments)
    document = json.loads((tmp_path / "out/28105/animation.json").read_text(encoding="utf-8"))
    assert document["schema_version"] == 2
    assert document["pixel_format"] == "yuva420p"
    assert document["view_size"] == [2048, 2048]
    assert document["view_scale"] == 2
    assert document["crf"] == 4
    assert document["cutin_status"] == "exported"
    assert set(document["tracks"]) == {"field", "cutin"}
    field = document["tracks"]["field"]
    assert field["name"] == "battlestand"
    assert field["file"] == "field.webm"
    assert field["image"] == "field.png"
    assert field["frame_count"] == 2
    assert [frame["file"] for frame in field["frames"]] == ["000001.png", "000002.png"]
    assert field["loop"] is True
    assert field["fps"] == 30
    assert field["source_rect"] == [0, 0, 2048, 2048]
    assert field["target"] == "art_window"
    assert field["fit"] == "cover"
    cutin = document["tracks"]["cutin"]
    assert cutin["name"] == "born_break"
    assert cutin["file"] == "cutin.webm"
    assert cutin["image"] == "cutin.png"
    assert cutin["frame_count"] == 2
    assert [frame["file"] for frame in cutin["frames"]] == ["000001.png", "000002.png"]
    assert cutin["loop"] is False
    assert cutin["fps"] == 30
    assert cutin["source_rect"] == [0, 0, 2048, 2048]
    assert export_source(source, session, tmp_path / "out") == "skipped"

    write_player_files([source], tmp_path / "out")
    assert (tmp_path / "out/index.html").is_file()
    assert (tmp_path / "out/animations.js").is_file()
    mapping = tmp_path / "out/id-map.json"
    custom = {
        "28105": {
            "cutin": {"kind": "card", "id": 123},
            "field": {"kind": "shikigami", "id": 456},
            "card_art": {"kind": "card", "id": 789},
        },
    }
    mapping.write_text(json.dumps(custom), encoding="utf-8")
    second = AnimationSource(
        tmp_path / "batch2", "sample2.npk", "bbbbbbbb", "skel2", "dddddddd", 0, "25805.png", "saved",
    )
    write_player_files([source, second], tmp_path / "out")
    updated = json.loads(mapping.read_text(encoding="utf-8"))
    assert updated["28105"]["cutin"] == custom["28105"]["cutin"]
    assert updated["28105"]["field"] == custom["28105"]["field"]
    assert updated["28105"]["card_art"] == custom["28105"]["card_art"]
    assert updated["25805"]["cutin"] == {"kind": "card", "id": None}
    (tmp_path / "out/index.html").write_text("custom-player", encoding="utf-8")
    (tmp_path / "out/animations.json").write_text(json.dumps([
        {"id": 123}, {"id": "28105"},
    ]), encoding="utf-8")
    write_player_files([source], tmp_path / "out")
    documents = json.loads((tmp_path / "out/animations.json").read_text(encoding="utf-8"))
    assert all("archive" in document["source"] for document in documents)
    player = (tmp_path / "out/index.html").read_text(encoding="utf-8")
    assert player != "custom-player"
    assert "Cut-in" in player
    assert "cutin.webm" in player
    assert "video.loop=false" in player


@pytest.mark.parametrize("animation", ["battlestand", "attack"])
def test_export_source_marks_missing_cutin(tmp_path: Path, animation: str):
    source = AnimationSource(
        tmp_path / "batch", "sample.npk", "aaaaaaaa", "skel", "cccccccc", 0, "28105.png", "saved",
    )
    skel = tmp_path / "skel.skel"
    atlas = tmp_path / "atlas.atlas"
    commands = []
    session = SimpleNamespace(
        viewer=tmp_path / "viewer.exe",
        filtered_items=[{"atlas": "aaaaaaaa"}],
        current={"candidates": [{"signature": "cccccccc"}]},
        index=0,
        candidate_index=0,
        set_filter=lambda _value: None,
        _candidate_bundle=lambda: (skel, atlas, "28105"),
    )

    def fake_run(command, **kwargs):
        commands.append(command)
        if "query" in command:
            return SimpleNamespace(returncode=0, stdout=f"Name\tDuration\n{animation}\t3\n")
        return fake_export_files(command)

    original_run = export_module.subprocess.run
    export_module.subprocess.run = fake_run
    try:
        result = export_source(source, session, tmp_path / "out", environment={})
    finally:
        export_module.subprocess.run = original_run

    assert result == "exported"
    root = tmp_path / "out/28105"
    assert (root / "field.webm").is_file()
    assert (root / "field.png").is_file()
    assert not (root / "cutin.webm").exists()
    assert not (root / "cutin.png").exists()
    document = json.loads((root / "animation.json").read_text(encoding="utf-8"))
    assert document["cutin_status"] == "missing_cutin"
    assert set(document["tracks"]) == {"field"}
    assert document["tracks"]["field"]["name"] == animation
    assert {command[command.index("-a") + 1] for command in commands if "export" in command} == {animation}
    assert len([command for command in commands if "-c:v" in command]) == 1
    assert not any("Frames" in command for command in commands)
    assert export_source(source, session, tmp_path / "out") == "skipped"


@pytest.mark.parametrize("animation", ["born", "born_break", "born_other"])
def test_export_source_allows_born_track_for_field_and_cutin(tmp_path: Path, animation: str):
    source = AnimationSource(
        tmp_path / "batch", "sample.npk", "aaaaaaaa", "skel", "cccccccc", 0, "28105.png", "saved",
    )
    skel = tmp_path / "skel.skel"
    atlas = tmp_path / "atlas.atlas"
    commands = []
    session = SimpleNamespace(
        viewer=tmp_path / "viewer.exe",
        filtered_items=[{"atlas": "aaaaaaaa"}],
        current={"candidates": [{"signature": "cccccccc"}]},
        index=0,
        candidate_index=0,
        set_filter=lambda _value: None,
        _candidate_bundle=lambda: (skel, atlas, "28105"),
    )

    def fake_run(command, **kwargs):
        commands.append(command)
        if "query" in command:
            return SimpleNamespace(returncode=0, stdout=f"Name\tDuration\n{animation}\t2\n")
        return fake_export_files(command, frame_count=17)

    sheet_calls = []
    original_run = export_module.subprocess.run
    original_sheet = export_module.write_sprite_sheet
    original_link = export_module.os.link

    def counting_sheet(*args, **kwargs):
        sheet_calls.append(args)
        return original_sheet(*args, **kwargs)

    def fail_link(_source, _target):
        raise OSError("hardlink unavailable")

    export_module.subprocess.run = fake_run
    export_module.write_sprite_sheet = counting_sheet
    if animation == "born_other":
        export_module.os.link = fail_link
    try:
        result = export_source(source, session, tmp_path / "out", environment={})
    finally:
        export_module.subprocess.run = original_run
        export_module.write_sprite_sheet = original_sheet
        export_module.os.link = original_link

    assert result == "exported"
    root = tmp_path / "out/28105"
    for filename in (
        "field.webm", "field.png", "field-02.png",
        "cutin.webm", "cutin.png", "cutin-02.png",
    ):
        assert (root / filename).is_file(), filename
    document = json.loads((root / "animation.json").read_text(encoding="utf-8"))
    assert document["cutin_status"] == "exported"
    assert set(document["tracks"]) == {"field", "cutin"}
    field = document["tracks"]["field"]
    cutin = document["tracks"]["cutin"]
    assert field["name"] == animation
    assert cutin["name"] == animation
    assert field["file"] == "field.webm"
    assert cutin["file"] == "cutin.webm"
    assert field["image"] == "field.png"
    assert cutin["image"] == "cutin.png"
    assert [page["file"] for page in field["pages"]] == ["field.png", "field-02.png"]
    assert [page["file"] for page in cutin["pages"]] == ["cutin.png", "cutin-02.png"]
    assert field["frame_count"] == 17
    assert cutin["frame_count"] == 17
    assert field["target"] == "art_window"
    assert field["fit"] == "cover"
    assert cutin["loop"] is False
    assert len(sheet_calls) == 1
    exports = [command for command in commands if "export" in command]
    webms = [command for command in exports if command[command.index("-f") + 1] == "Custom"]
    decodes = [command for command in commands if "-c:v" in command]
    assert len(webms) == 1
    assert len(decodes) == 1
    assert not any("Frames" in command for command in commands)
    assert webms[0][webms[0].index("-a") + 1] == animation
    assert Path(decodes[0][decodes[0].index("-i") + 1]).name == "field.webm"
    assert export_source(source, session, tmp_path / "out") == "skipped"


def test_export_source_rejects_incomplete_sprite_sheet(tmp_path: Path):
    source = AnimationSource(
        tmp_path / "batch", "sample.npk", "aaaaaaaa", "skel", "cccccccc", 0, "28105.png", "saved",
    )
    skel = tmp_path / "skel.skel"
    atlas = tmp_path / "atlas.atlas"
    session = SimpleNamespace(
        viewer=tmp_path / "viewer.exe",
        filtered_items=[{"atlas": "aaaaaaaa"}],
        current={"candidates": [{"signature": "cccccccc"}]},
        index=0,
        candidate_index=0,
        set_filter=lambda _value: None,
        _candidate_bundle=lambda: (skel, atlas, "28105"),
    )
    root = tmp_path / "out/28105"
    root.mkdir(parents=True)
    original_manifest = b'{"schema_version": 2, "id": "28105", "original": true}'
    (root / "animation.json").write_bytes(original_manifest)
    (root / "field.webm").write_bytes(b"original")

    def fake_run(command, **kwargs):
        if "query" in command:
            return SimpleNamespace(returncode=0, stdout="Name\tDuration\nborn_break\t2\nbattlestand\t3\n")
        return fake_export_files(command, empty_frames_for="cutin")

    original_run = export_module.subprocess.run
    export_module.subprocess.run = fake_run
    try:
        with pytest.raises(ValueError, match="contains no PNG frames"):
            export_source(source, session, tmp_path / "out", force=True, environment={})
    finally:
        export_module.subprocess.run = original_run

    assert (root / "animation.json").read_bytes() == original_manifest
    assert (root / "field.webm").read_bytes() == b"original"
    assert not (tmp_path / "out/.28105.tmp").exists()


def test_loop_track_classification_and_metadata_migration(tmp_path: Path):
    assert is_loop_track("battlestand")
    assert is_loop_track("idle1")
    assert is_loop_track("deck_idle")
    assert is_loop_track("idle")
    assert not is_loop_track("born")
    root = tmp_path / "out/18909"
    root.mkdir(parents=True)
    (root / "field.webm").write_bytes(b"webm")
    document = {
        "schema_version": 2,
        "pixel_format": "yuva420p",
        "view_size": [2048, 2048],
        "view_scale": 2,
        "crf": 4,
        "id": "18909",
        "source": {"archive": "spine_hero1.npk"},
        "tracks": {"field": {"name": "born", "file": "field.webm", "loop": True}},
    }
    (root / "animation.json").write_text(json.dumps(document), encoding="utf-8")
    (tmp_path / "out/animations.json").write_text(json.dumps([{"id": "18909"}]), encoding="utf-8")

    write_player_files([], tmp_path / "out")

    updated = json.loads((root / "animation.json").read_text(encoding="utf-8"))
    assert updated["tracks"]["field"]["loop"] is False
    assert (root / "field.webm").read_bytes() == b"webm"
    assert "item.tracks.field.loop" in (tmp_path / "out/index.html").read_text(encoding="utf-8")


def test_export_source_validates_manifest_and_atomic_failure(tmp_path: Path):
    source = AnimationSource(
        tmp_path / "batch", "sample.npk", "aaaaaaaa", "skel", "cccccccc", 0, "28105.png", "saved",
    )
    skel = tmp_path / "skel.skel"
    atlas = tmp_path / "atlas.atlas"
    session = SimpleNamespace(
        viewer=tmp_path / "viewer.exe",
        filtered_items=[{"atlas": "aaaaaaaa"}],
        current={"candidates": [
            *({"signature": f"{index:08x}"} for index in range(12)),
            {"signature": "cccccccc"},
        ]},
        index=0,
        candidate_index=0,
        set_filter=lambda _value: None,
        _candidate_bundle=lambda: (skel, atlas, "28105"),
    )
    import bwp_extractor.bwpro_export as export_module
    original_run = export_module.subprocess.run
    original_env = export_module._subprocess_env
    export_module._subprocess_env = lambda: {}
    calls = []

    def fake_run(command, **kwargs):
        calls.append(command)
        if "query" in command:
            return SimpleNamespace(returncode=0, stdout="Name\tDuration\nbattlestand\t1\n")
        return fake_export_files(command)

    try:
        (tmp_path / "out/28105").mkdir(parents=True)
        legacy_manifest = {
            "schema_version": 1,
            "id": "28105",
            "source": {},
            "tracks": {
                "cutin": {"file": "cutin.webm"},
                "field": {"file": "field.webm"},
            },
        }
        (tmp_path / "out/28105/animation.json").write_text(json.dumps(legacy_manifest), encoding="utf-8")
        (tmp_path / "out/28105/cutin.webm").write_bytes(b"old")
        (tmp_path / "out/28105/field.webm").write_bytes(b"old")
        export_module.subprocess.run = fake_run
        assert export_source(source, session, tmp_path / "out") == "exported"
        assert not (tmp_path / "out/28105/cutin.webm").exists()
        before = (tmp_path / "out/28105/animation.json").read_bytes()

        def fail_on_field(command, **kwargs):
            if "-o" in command and "field.webm" in command[command.index("-o") + 1]:
                raise RuntimeError("field failed")
            return fake_run(command, **kwargs)

        export_module.subprocess.run = fail_on_field
        try:
            export_source(source, session, tmp_path / "out", force=True)
        except RuntimeError as error:
            assert "field failed" in str(error)
        else:
            raise AssertionError("expected force failure")
    finally:
        export_module.subprocess.run = original_run
        export_module._subprocess_env = original_env

    assert (tmp_path / "out/28105/animation.json").read_bytes() == before
    assert not (tmp_path / "out/.28105.tmp").exists()


def test_manifest_complete_validates_multipage_sprite_sheets(tmp_path: Path):
    root, document = make_multipage_manifest(tmp_path)
    manifest = root / "animation.json"

    assert _manifest_complete(manifest)
    second_page = root / "field-02.png"
    second_page_bytes = second_page.read_bytes()
    second_page.unlink()
    assert not _manifest_complete(manifest)
    second_page.write_bytes(second_page_bytes)
    assert _manifest_complete(manifest)

    legacy = deepcopy(document)
    legacy["tracks"]["field"] = {"name": "battlestand", "file": "field.webm"}
    manifest.write_text(json.dumps(legacy), encoding="utf-8")
    assert not _manifest_complete(manifest)

    for case in ("page_file", "page_number", "frame_count", "frame_page", "rect"):
        invalid = deepcopy(document)
        field = invalid["tracks"]["field"]
        if case == "page_file":
            field["pages"][1]["file"] = "missing.png"
        elif case == "page_number":
            field["pages"][1]["page"] = 0
        elif case == "frame_count":
            field["frame_count"] = 16
        elif case == "frame_page":
            field["frames"][16]["page"] = 0
        else:
            field["frames"][0]["rect"] = [2, 0, 2, 3]
        manifest.write_text(json.dumps(invalid), encoding="utf-8")
        assert not _manifest_complete(manifest), case


@pytest.mark.parametrize("damage", ["truncated", "wrong_size"])
def test_manifest_complete_rejects_damaged_page_png(tmp_path: Path, damage: str):
    root, document = make_multipage_manifest(tmp_path)
    manifest = root / "animation.json"
    second_page = root / "field-02.png"
    if damage == "truncated":
        contents = second_page.read_bytes()
        second_page.write_bytes(contents[: len(contents) // 2])
    else:
        Image.new("RGBA", (16, 3), (0, 0, 0, 0)).save(second_page)

    assert not _manifest_complete(manifest)
    (tmp_path / "animations.json").write_text(json.dumps([document]), encoding="utf-8")
    write_player_files([], tmp_path)
    assert json.loads((tmp_path / "animations.json").read_text(encoding="utf-8")) == []
    assert (tmp_path / "animations.js").read_text(encoding="utf-8") == "const animations = [];\n"


def test_write_player_files_refreshes_migrated_loop_metadata(tmp_path: Path):
    root, document = make_multipage_manifest(tmp_path)
    document["tracks"]["field"]["name"] = "born"
    document["tracks"]["field"]["loop"] = True
    (root / "animation.json").write_text(json.dumps(document), encoding="utf-8")
    source = AnimationSource(
        tmp_path / "batch", "sample.npk", "aaaaaaaa", "skel", "cccccccc", 0, "28105.png", "saved",
    )

    write_player_files([source], tmp_path)

    migrated = json.loads((root / "animation.json").read_text(encoding="utf-8"))
    indexed = json.loads((tmp_path / "animations.json").read_text(encoding="utf-8"))
    assert migrated["tracks"]["field"]["loop"] is False
    assert indexed[0]["tracks"]["field"]["loop"] is False
    assert '"loop": false' in (tmp_path / "animations.js").read_text(encoding="utf-8")


def test_export_all_isolates_workers_and_preserves_result_order(tmp_path: Path):
    batch = tmp_path / "all-numeric-hero1"
    sources = tuple(
        AnimationSource(batch, "sample.npk", atlas, "skel", atlas, 0, f"{page}.png", "saved")
        for atlas, page in (("aaaaaaaa", "1"), ("bbbbbbbb", "2"), ("cccccccc", "3"))
    )
    collection = SourceCollection(sources, (), (), ())
    environment = {"PATH": "shared-ffmpeg"}
    environment_calls = []
    session_calls = []
    export_calls = []
    completion_order = []
    player_sources = []
    both_workers_started = threading.Barrier(2)
    release_first = threading.Event()
    main_thread = threading.get_ident()

    import bwp_extractor.bwpro_export as export_module
    originals = (
        export_module.collect_animation_sources,
        export_module._subprocess_env,
        export_module.ReviewSession,
        export_module.export_source,
        export_module.write_player_files,
    )

    def fake_environment():
        environment_calls.append(threading.get_ident())
        return environment

    class FakeSession:
        def __init__(self, *_args, **_kwargs):
            session_calls.append(self)

    def fake_export(source, session, _destination, *, force, environment):
        export_calls.append((source.resource_id, threading.get_ident(), session, environment))
        if source.resource_id in {"1", "2"}:
            both_workers_started.wait(timeout=5)
        if source.resource_id == "1":
            assert release_first.wait(timeout=5)
        completion_order.append(source.resource_id)
        if source.resource_id == "2":
            release_first.set()
        if source.resource_id == "3":
            raise ValueError("bad source")
        root = _destination / source.resource_id
        root.mkdir(parents=True, exist_ok=True)
        cutin_status = "missing_cutin" if source.resource_id == "2" else "exported"
        (root / "animation.json").write_text(json.dumps({"cutin_status": cutin_status}), encoding="utf-8")
        return "skipped" if source.resource_id == "2" else "exported"

    try:
        export_module.collect_animation_sources = lambda _root: collection
        export_module._subprocess_env = fake_environment
        export_module.ReviewSession = FakeSession
        export_module.export_source = fake_export
        export_module.write_player_files = lambda selected, _output: player_sources.extend(selected)
        summary = export_all(tmp_path, tmp_path / "out", workers=2)
    finally:
        (
            export_module.collect_animation_sources,
            export_module._subprocess_env,
            export_module.ReviewSession,
            export_module.export_source,
            export_module.write_player_files,
        ) = originals

    assert environment_calls == [main_thread]
    assert len(session_calls) == 2
    sessions = {resource_id: session for resource_id, _thread, session, _env in export_calls[:2]}
    assert sessions["1"] is not sessions["2"]
    assert all(env is environment for _id, _thread, _session, env in export_calls)
    assert completion_order.index("2") < completion_order.index("1")
    assert [item["id"] for item in summary["results"]] == ["1", "2", "3"]
    assert [item["status"] for item in summary["results"]] == ["exported", "skipped", "failed"]
    assert [item["cutin_status"] for item in summary["results"]] == ["exported", "missing_cutin", "failed"]
    assert summary["succeeded"] == 1
    assert summary["skipped"] == 1
    assert summary["failed"] == 1
    assert summary["field"] == {"exported": 1, "skipped": 1, "missing": 0, "failed": 1}
    assert summary["cutin"] == {"exported": 1, "skipped": 0, "missing": 1, "failed": 1}
    assert summary["sprite_sheet"] == {"exported": 1, "skipped": 1, "missing": 0, "failed": 1}
    assert summary["errors"] == [{"id": "3", "error": "ValueError: bad source"}]
    assert [source.resource_id for source in player_sources] == ["1", "2"]
    with pytest.raises(ValueError, match="workers must be positive"):
        export_all(tmp_path, tmp_path / "out", workers=0)


def test_export_cli_forwards_workers(monkeypatch):
    main = runpy.run_path("scripts/export_bwpro_animations.py")["main"]
    received = {}

    def fake_export(*_args, **kwargs):
        received.update(kwargs)
        return {"failed": 0, "results": []}

    monkeypatch.setitem(main.__globals__, "export_all", fake_export)

    assert main(["--workers", "3"]) == 0
    assert received["workers"] == 3
