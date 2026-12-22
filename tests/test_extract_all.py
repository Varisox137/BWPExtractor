import json
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

from bwp_extractor.batch import (
    cleanup_duplicates,
    main,
    output_name,
    same_extracted_content,
)


def make_output(root: Path, name: str, source: str, files: set[str], archive_issues=None):
    path = root / name
    path.mkdir(parents=True)
    (path / "manifest").mkdir()
    (path / "manifest/entries.jsonl").write_text(json.dumps({
        "cache_identity": json.dumps([source]),
    }) + "\n", encoding="utf-8")
    (path / "reports").mkdir()
    (path / "reports/run.json").write_text(json.dumps({
        "archive_issues": archive_issues or [],
    }), encoding="utf-8")
    for relative in files:
        target = path / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"content")
    return path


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
    assert not old.exists()
    assert different.exists() and missing_file.exists() and new.exists()


def test_cleanup_supports_hidden_and_previous_animation_directories(tmp_path: Path):
    new = make_output(tmp_path, "animation-spine_20261222_120000", "source-a", {"raw/a"})
    make_output(tmp_path, ".Documents_res_spine_20261104_120000", "source-a", {"raw/a"})
    make_output(tmp_path, "animation-spine_20261221_120000", "source-a", {"raw/a"})

    assert cleanup_duplicates(tmp_path, new, "Documents_res_spine") == [
        ".Documents_res_spine_20261104_120000",
        "animation-spine_20261221_120000",
    ]
    assert new.exists()


def test_cleanup_refuses_missing_or_invalid_new_output(tmp_path: Path):
    old = make_output(tmp_path, "Documents_res_spine_20261104_120000", "source-a", {"raw/a"})
    missing = tmp_path / "missing"
    assert not same_extracted_content(old, missing)
    assert cleanup_duplicates(tmp_path, missing, "Documents_res_spine") == []
    assert old.exists()

    invalid = make_output(tmp_path, "animation-spine_20261222_120000", "source-a", {"raw/a"},
                          archive_issues=[{"error": "bad header"}])
    assert cleanup_duplicates(tmp_path, invalid, "Documents_res_spine") == []
    assert old.exists()


def test_batch_processes_archives_before_media_and_continues_failures(
    tmp_path: Path, monkeypatch,
):
    source = tmp_path / "source"
    (source / "Documents/res").mkdir(parents=True)
    (source / "Documents/res/spine.npk").write_bytes(b"spine")
    (source / "res").mkdir()
    (source / "res/common.npk").write_bytes(b"common")
    calls = []

    def fake_extract(command):
        calls.append(("extract", command))
        output = Path(command[command.index("--output") + 1])
        make_output(output.parent, output.name, output.name, set())
        (output / "converted").mkdir()
        return SimpleNamespace(returncode=1 if "spine.npk" in command[4] else 0)

    class FakeMediaPipeline:
        def __init__(self, output, ffmpeg):
            calls.append(("media-init", output, ffmpeg))

        def run(self, source_root):
            from bwp_extractor.media import MediaRecord

            calls.append(("media-run", source_root))
            return [MediaRecord("a.h264.usm", "converted/video/a.mp4", "h264",
                                "complete", "abc", None)]

    monkeypatch.setattr("bwp_extractor.batch.subprocess.run", fake_extract)
    monkeypatch.setattr("bwp_extractor.batch.MediaPipeline", FakeMediaPipeline)
    output = tmp_path / "out"

    assert main([str(source), "--output", str(output), "--ffmpeg", "ffmpeg-test"]) == 1

    assert [call[0] for call in calls] == ["extract", "extract", "media-init", "media-run"]
    summary = json.loads((output / "batch-summary.json").read_text(encoding="utf-8"))
    assert summary["total"] == 2
    assert summary["failed"] == 1
    assert summary["media"]["status"] == {"complete": 1}
    assert summary["archives"][0]["output"].startswith("animation-spine_")
    assert summary["archives"][1]["output"].startswith("res_common_")
    assert all("_20" in item["output"] for item in summary["archives"])
    assert summary["media"]["output"].startswith("animation-media_")
    assert all(item["started_at"] for item in summary["archives"])


def test_batch_cleanup_is_opt_in(tmp_path: Path, monkeypatch):
    source = tmp_path / "source"
    (source / "Documents/res").mkdir(parents=True)
    archive = source / "Documents/res/spine.npk"
    archive.write_bytes(b"spine")
    output = tmp_path / "out"
    old = make_output(output, "Documents_res_spine_20261104_120000", "source-a", set())

    def fake_extract(command):
        target = Path(command[command.index("--output") + 1])
        make_output(target.parent, target.name, "source-a", set())
        return SimpleNamespace(returncode=0)

    class FakeMediaPipeline:
        def __init__(self, output, ffmpeg):
            pass

        def run(self, source_root):
            return []

    monkeypatch.setattr("bwp_extractor.batch.subprocess.run", fake_extract)
    monkeypatch.setattr("bwp_extractor.batch.MediaPipeline", FakeMediaPipeline)

    assert main([str(source), "--output", str(output)]) == 0
    assert old.exists()


def test_batch_continues_when_failed_archive_has_no_output(tmp_path: Path, monkeypatch):
    source = tmp_path / "source"
    (source / "Documents/res").mkdir(parents=True)
    (source / "Documents/res/spine.npk").write_bytes(b"spine")
    (source / "res").mkdir()
    (source / "res/common.npk").write_bytes(b"common")
    calls = []

    def fake_extract(command):
        calls.append(command[4])
        if "spine.npk" in command[4]:
            return SimpleNamespace(returncode=1)
        target = Path(command[command.index("--output") + 1])
        make_output(target.parent, target.name, "source-common", set())
        (target / "converted").mkdir()
        return SimpleNamespace(returncode=0)

    class FakeMediaPipeline:
        def __init__(self, output, ffmpeg):
            pass

        def run(self, source_root):
            return []

    monkeypatch.setattr("bwp_extractor.batch.subprocess.run", fake_extract)
    monkeypatch.setattr("bwp_extractor.batch.MediaPipeline", FakeMediaPipeline)
    output = tmp_path / "out"

    assert main([str(source), "--output", str(output)]) == 1

    assert len(calls) == 2
    summary = json.loads((output / "batch-summary.json").read_text(encoding="utf-8"))
    assert summary["failed"] == 1
    assert summary["archives"][0]["error"]
    assert summary["archives"][1]["returncode"] == 0


def test_batch_cleanup_runs_after_extract_and_records_delete_errors(tmp_path: Path, monkeypatch):
    source = tmp_path / "source"
    (source / "Documents/res").mkdir(parents=True)
    (source / "Documents/res/spine.npk").write_bytes(b"spine")
    output = tmp_path / "out"
    old = make_output(output, "Documents_res_spine_20261104_120000", "source-a", set())

    def fake_extract(command):
        target = Path(command[command.index("--output") + 1])
        make_output(target.parent, target.name, "source-a", set())
        return SimpleNamespace(returncode=0)

    class FakeMediaPipeline:
        def __init__(self, output, ffmpeg):
            pass

        def run(self, source_root):
            return []

    def fail_delete(path):
        raise PermissionError("directory is locked")

    monkeypatch.setattr("bwp_extractor.batch.subprocess.run", fake_extract)
    monkeypatch.setattr("bwp_extractor.batch.MediaPipeline", FakeMediaPipeline)
    monkeypatch.setattr("bwp_extractor.batch.shutil.rmtree", fail_delete)

    assert main([str(source), "--output", str(output), "--cleanup-duplicates"]) == 0

    assert old.exists()
    summary = json.loads((output / "batch-summary.json").read_text(encoding="utf-8"))
    assert summary["archives"][0]["cleanup_errors"] == [old.name]


def test_malformed_cache_identity_preserves_old_output(tmp_path: Path):
    old = make_output(tmp_path, "Documents_res_spine_20261104_120000", "source-a", {"raw/a"})
    new = make_output(tmp_path, "animation-spine_20261222_120000", "source-a", {"raw/a"})
    (new / "manifest/entries.jsonl").write_text(json.dumps({
        "cache_identity": "[]",
    }) + "\n", encoding="utf-8")
    assert not same_extracted_content(old, new)
    assert cleanup_duplicates(tmp_path, new, "Documents_res_spine") == []
    assert old.exists()


def test_postprocess_error_is_failure_even_when_extract_returns_zero(tmp_path: Path, monkeypatch):
    source = tmp_path / "source"
    (source / "Documents/res").mkdir(parents=True)
    (source / "Documents/res/spine.npk").write_bytes(b"spine")

    class FakeMediaPipeline:
        def __init__(self, output, ffmpeg):
            pass

        def run(self, source_root):
            return []

    monkeypatch.setattr("bwp_extractor.batch.subprocess.run",
                        lambda command: SimpleNamespace(returncode=0))
    monkeypatch.setattr("bwp_extractor.batch.MediaPipeline", FakeMediaPipeline)
    output = tmp_path / "out"

    assert main([str(source), "--output", str(output)]) == 1

    summary = json.loads((output / "batch-summary.json").read_text(encoding="utf-8"))
    assert summary["succeeded"] == 0
    assert summary["failed"] == 1
    assert summary["archives"][0]["returncode"] == 0
    assert summary["archives"][0]["error"]
