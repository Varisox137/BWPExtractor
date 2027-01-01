import json
from pathlib import Path
import runpy
import threading
from types import SimpleNamespace

import pytest

from bwp_extractor.bwpro_export import (
    AnimationSource,
    SourceCollection,
    collect_animation_sources,
    export_all,
    export_source,
    is_loop_track,
    parse_animation_names,
    select_field_track,
    write_player_files,
)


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
    export_module._subprocess_env = lambda: {"PATH": "fallback"}
    environment = {}
    try:
        result = export_source(source, session, tmp_path / "out", environment=environment)
    finally:
        export_module.subprocess.run = original_run
        export_module._subprocess_env = original_env

    assert result == "exported"
    assert session.candidate_index == 1
    assert not (tmp_path / "out/28105/cutin.webm").exists()
    assert (tmp_path / "out/28105/field.webm").read_bytes() == b"webm"
    exports = [command for command in commands if "export" in command]
    assert len(exports) == 1
    assert exports[0][exports[0].index("--fixed-view") + 1] == "w=2048,h=2048,x=0,y=0,s=2"
    assert exports[0][exports[0].index("--ff-pixfmt") + 1] == "yuva420p"
    assert exports[0][exports[0].index("--color") + 1] == "#00000000"
    assert "-crf 4" in exports[0][exports[0].index("--ff-args") + 1]
    assert len(environments) == 2
    assert all(item is environment for item in environments)
    document = json.loads((tmp_path / "out/28105/animation.json").read_text(encoding="utf-8"))
    assert document["schema_version"] == 2
    assert document["pixel_format"] == "yuva420p"
    assert document["view_size"] == [2048, 2048]
    assert document["view_scale"] == 2
    assert document["crf"] == 4
    assert set(document["tracks"]) == {"field"}
    assert document["tracks"]["field"]["name"] == "battlestand"
    assert document["tracks"]["field"]["source_rect"] == [0, 0, 2048, 2048]
    assert document["tracks"]["field"]["target"] == "art_window"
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
    assert "cutin" not in updated["28105"]
    assert updated["28105"]["field"] == custom["28105"]["field"]
    assert updated["28105"]["card_art"] == custom["28105"]["card_art"]
    assert "25805" in updated
    assert "cutin" not in updated["25805"]
    (tmp_path / "out/index.html").write_text("custom-player", encoding="utf-8")
    (tmp_path / "out/animations.json").write_text(json.dumps([
        {"id": 123}, {"id": "28105"},
    ]), encoding="utf-8")
    write_player_files([source], tmp_path / "out")
    documents = json.loads((tmp_path / "out/animations.json").read_text(encoding="utf-8"))
    assert all("archive" in document["source"] for document in documents)
    player = (tmp_path / "out/index.html").read_text(encoding="utf-8")
    assert player != "custom-player"
    assert "Cut-in" not in player
    assert "cutin.webm" not in player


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
            return SimpleNamespace(returncode=0, stdout="Name\tDuration\nborn\t1\n")
        output = Path(command[command.index("-o") + 1])
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(b"new-webm")
        return SimpleNamespace(returncode=0)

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
    assert summary["succeeded"] == 1
    assert summary["skipped"] == 1
    assert summary["failed"] == 1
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
