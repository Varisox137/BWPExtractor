import json
from pathlib import Path
from types import SimpleNamespace

from bwp_extractor.bwpro_export import (
    AnimationSource,
    collect_animation_sources,
    export_source,
    parse_animation_names,
    select_tracks,
    write_player_files,
)


def test_collect_saved_exact_duplicates_and_non_numeric(tmp_path: Path):
    root = tmp_path / "output"
    batch = root / "spine-multi-match-hero2"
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
    (earlier / "ffffffff/reports").mkdir(parents=True)
    (earlier / "ffffffff/reports/spine-multi-match.json").write_text(json.dumps({
        "archive": "spine_hero1.npk", "skeleton": "skel-first", "page": "28105.png",
    }), encoding="utf-8")
    (earlier / "manifest").mkdir(parents=True)
    (earlier / "manifest/names.json").write_text('{"ffffffff": "28105.png"}', encoding="utf-8")

    collection = collect_animation_sources(root)

    assert [source.atlas for source in collection.sources] == ["aaaaaaaa"]
    source = collection.sources[0]
    assert source.candidate == "cccccccc"
    assert source.candidate_index == 1
    assert source.skeleton == "skel-saved"
    assert source.status == "saved"
    assert [source.atlas for source in collection.duplicates] == ["ffffffff", "eeeeeeee"]
    assert [source.atlas for source in collection.non_numeric] == ["bbbbbbbb"]


def test_animation_name_parsing_and_track_preferences():
    names = parse_animation_names(">>>>>>>>>>>>>>> Animations >>>>>>>>>>>>>>>\nName\tDuration\nborn\t1\nbattlestand\t2\n")

    assert select_tracks(names) == ("born", "battlestand")
    assert select_tracks(["born_break", "born", "idle1"]) == ("born_break", "idle1")
    assert select_tracks(["other"]) == ("other", "other")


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
        output = Path(command[command.index("-o") + 1])
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(b"webm")
        return SimpleNamespace(returncode=0)

    import bwp_extractor.bwpro_export as export_module
    original_run = export_module.subprocess.run
    original_env = export_module._subprocess_env
    export_module.subprocess.run = fake_run
    export_module._subprocess_env = lambda: {}
    environment = {"PATH": "shared-ffmpeg"}
    try:
        result = export_source(source, session, tmp_path / "out", environment=environment)
    finally:
        export_module.subprocess.run = original_run
        export_module._subprocess_env = original_env

    assert result == "exported"
    assert session.candidate_index == 1
    assert (tmp_path / "out/28105/cutin.webm").read_bytes() == b"webm"
    assert (tmp_path / "out/28105/field.webm").read_bytes() == b"webm"
    assert any("--fixed-view" in command for command in commands)
    assert environments == [environment, environment, environment]
    document = json.loads((tmp_path / "out/28105/animation.json").read_text(encoding="utf-8"))
    assert document["tracks"]["cutin"]["name"] == "born_break"
    assert document["tracks"]["field"]["name"] == "battlestand"
    assert document["tracks"]["field"]["target"] == "art_window"
    assert export_source(source, session, tmp_path / "out") == "skipped"

    write_player_files([source], tmp_path / "out")
    assert (tmp_path / "out/index.html").is_file()
    assert (tmp_path / "out/animations.js").is_file()
    mapping = tmp_path / "out/id-map.json"
    custom = {"28105": {"cutin": {"kind": "card", "id": 123}}}
    mapping.write_text(json.dumps(custom), encoding="utf-8")
    second = AnimationSource(
        tmp_path / "batch2", "sample2.npk", "bbbbbbbb", "skel2", "dddddddd", 0, "25805.png", "saved",
    )
    write_player_files([source, second], tmp_path / "out")
    updated = json.loads(mapping.read_text(encoding="utf-8"))
    assert updated["28105"] == custom["28105"]
    assert "25805" in updated
    (tmp_path / "out/index.html").write_text("custom-player", encoding="utf-8")
    (tmp_path / "out/animations.json").write_text(json.dumps([
        {"id": 123}, {"id": "28105"},
    ]), encoding="utf-8")
    write_player_files([source], tmp_path / "out")
    documents = json.loads((tmp_path / "out/animations.json").read_text(encoding="utf-8"))
    assert all("archive" in document["source"] for document in documents)


def test_export_source_validates_manifest_and_atomic_failure(tmp_path: Path):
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
    import bwp_extractor.bwpro_export as export_module
    original_run = export_module.subprocess.run
    original_env = export_module._subprocess_env
    export_module._subprocess_env = lambda: {}
    calls = []

    def fake_run(command, **kwargs):
        calls.append(command)
        if "query" in command:
            return SimpleNamespace(returncode=0, stdout="Name\tDuration\nborn\t1\n")
        output = Path(command[command.index("-o") + 1])
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(b"new-webm")
        return SimpleNamespace(returncode=0)

    try:
        (tmp_path / "out/28105").mkdir(parents=True)
        (tmp_path / "out/28105/animation.json").write_text("{}", encoding="utf-8")
        (tmp_path / "out/28105/cutin.webm").write_bytes(b"old")
        (tmp_path / "out/28105/field.webm").write_bytes(b"old")
        export_module.subprocess.run = fake_run
        assert export_source(source, session, tmp_path / "out") == "exported"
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
