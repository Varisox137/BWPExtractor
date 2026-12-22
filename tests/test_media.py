import hashlib
import json
from pathlib import Path

import pytest

from bwp_extractor.media import MediaPipeline, media_output


def fake_result(returncode=0, stdout="", stderr=""):
    return type("Result", (), {
        "returncode": returncode,
        "stdout": stdout,
        "stderr": stderr,
    })()


def successful_ffmpeg(calls):
    def fake_run(command, **kwargs):
        calls.append(command)
        if "-version" in command or command[-1] == "-":
            return fake_result(stdout="ffmpeg test")
        target = Path(command[-1])
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(
            b"\x00\x00\x00\x18ftypisom" if target.suffix == ".mp4" else b"\x1aE\xdf\xa3"
        )
        return fake_result()

    return fake_run


def test_media_output_preserves_directory_and_removes_codec():
    assert media_output("Documents/res/a.h264.usm") == "converted/video/Documents/res/a.mp4"
    assert media_output("Documents/res/a.vp9.usm") == "converted/video/Documents/res/a.webm"


def test_media_pipeline_converts_and_reports_unsupported(tmp_path: Path, monkeypatch):
    (tmp_path / "in").mkdir()
    (tmp_path / "in/a.h264.usm").write_bytes(b"h264")
    (tmp_path / "in/b.vp9.usm").write_bytes(b"vp9")
    (tmp_path / "in/c.low.vo9.usm").write_bytes(b"unknown")
    calls = []

    monkeypatch.setattr("bwp_extractor.media.subprocess.run", successful_ffmpeg(calls))
    records = MediaPipeline(tmp_path / "out", ffmpeg="fake-ffmpeg").run(tmp_path / "in")

    assert [(r.codec, r.status) for r in records] == [
        ("h264", "complete"), ("vp9", "complete"), (None, "unsupported"),
    ]
    assert (tmp_path / "out/converted/video/a.mp4").is_file()
    assert (tmp_path / "out/converted/video/b.webm").is_file()
    assert all(command[command.index("-c") + 1] == "copy" for command in calls if "-c" in command)
    conversions = [command for command in calls if "-i" in command and command[-1] != "-"]
    assert all(command[command.index("-map") + 1] == "0:v:0" for command in conversions)
    vp9 = next(command for command in conversions if command[-1].endswith(".webm"))
    h264 = next(command for command in conversions if command[-1].endswith(".mp4"))
    assert vp9[vp9.index("-bsf:v") + 1] == "vp9_superframe_split"
    assert vp9[vp9.index("-fflags") + 1] == "-autobsf"
    assert "-bsf:v" not in h264
    assert records[0].sha256 == hashlib.sha256(b"h264").hexdigest()
    assert records[2].error == "Unsupported USM codec tag"
    animations = [json.loads(line) for line in (
        tmp_path / "out/manifest/animations.jsonl"
    ).read_text(encoding="utf-8").splitlines()]
    assert [item["id"] for item in animations] == ["a", "b", "c"]
    assert animations[0] == {
        "schema_version": 1,
        "id": "a",
        "type": "video",
        "status": "complete",
        "files": ["converted/video/a.mp4"],
        "source": "a.h264.usm",
        "evidence": {"codec": "h264"},
        "missing": [],
    }
    assert animations[2]["missing"] == ["converted_video"]
    media = [json.loads(line) for line in (
        tmp_path / "out/manifest/media.jsonl"
    ).read_text(encoding="utf-8").splitlines()]
    assert [item["status"] for item in media] == ["complete", "complete", "unsupported"]
    report = json.loads((tmp_path / "out/reports/media.json").read_text(encoding="utf-8"))
    assert report == {"status": {"complete": 2, "unsupported": 1}}


def test_media_pipeline_cache_uses_source_hash(tmp_path: Path, monkeypatch):
    source = tmp_path / "in"
    source.mkdir()
    media = source / "a.h264.usm"
    media.write_bytes(b"first")
    calls = []
    monkeypatch.setattr("bwp_extractor.media.subprocess.run", successful_ffmpeg(calls))
    pipeline = MediaPipeline(tmp_path / "out", ffmpeg="fake-ffmpeg")

    first = pipeline.run(source)
    second = pipeline.run(source)
    conversions_after_cached_run = sum("-i" in command and command[-1] != "-" for command in calls)
    media.write_bytes(b"second")
    third = pipeline.run(source)

    assert conversions_after_cached_run == 1
    assert sum("-i" in command and command[-1] != "-" for command in calls) == 2
    assert first[0].sha256 == second[0].sha256 == hashlib.sha256(b"first").hexdigest()
    assert third[0].sha256 == hashlib.sha256(b"second").hexdigest()


def test_failed_conversion_preserves_old_output_and_removes_temporary_files(
    tmp_path: Path, monkeypatch,
):
    source = tmp_path / "in"
    source.mkdir()
    (source / "a.h264.usm").write_bytes(b"h264")
    output = tmp_path / "out"
    target = output / "converted/video/a.mp4"
    target.parent.mkdir(parents=True)
    target.write_bytes(b"old output")
    calls = []

    def fail_conversion(command, **kwargs):
        calls.append(command)
        if command[-1] == "-":
            return fake_result()
        return fake_result(returncode=1, stderr="invalid media")

    monkeypatch.setattr("bwp_extractor.media.subprocess.run", fail_conversion)
    records = MediaPipeline(output, ffmpeg="fake-ffmpeg").run(source)

    assert len(records) == 1
    assert records[0].status == "conversion_failed"
    assert records[0].output is None
    assert "invalid media" in records[0].error
    assert target.read_bytes() == b"old output"
    assert list(target.parent.iterdir()) == [target]


def test_media_output_failure_does_not_stop_batch(tmp_path: Path, monkeypatch):
    source = tmp_path / "in"
    source.mkdir()
    (source / "a.h264.usm").write_bytes(b"h264")
    (source / "b.vp9.usm").write_bytes(b"vp9")
    original_media_output = media_output

    def fail_first_output(relative):
        if relative == "a.h264.usm":
            raise ValueError("unsafe media output")
        return original_media_output(relative)

    monkeypatch.setattr("bwp_extractor.media.media_output", fail_first_output)
    monkeypatch.setattr("bwp_extractor.media.subprocess.run", successful_ffmpeg([]))
    output = tmp_path / "out"

    records = MediaPipeline(output, ffmpeg="fake-ffmpeg").run(source)

    assert [(record.source, record.status) for record in records] == [
        ("a.h264.usm", "conversion_failed"), ("b.vp9.usm", "complete"),
    ]
    assert records[0].error == "unsafe media output"
    assert (output / "converted/video/b.webm").is_file()
    report = json.loads((output / "reports/media.json").read_text(encoding="utf-8"))
    assert report == {"status": {"conversion_failed": 1, "complete": 1}}


def test_output_store_path_failure_does_not_stop_batch(tmp_path: Path, monkeypatch):
    source = tmp_path / "in"
    source.mkdir()
    (source / "a.h264.usm").write_bytes(b"h264")
    (source / "b.vp9.usm").write_bytes(b"vp9")
    monkeypatch.setattr("bwp_extractor.media.subprocess.run", successful_ffmpeg([]))
    output = tmp_path / "out"
    pipeline = MediaPipeline(output, ffmpeg="fake-ffmpeg")
    original_path = pipeline.store.path

    def fail_first_path(relative):
        if relative == "converted/video/a.mp4":
            raise ValueError("Output escapes root")
        return original_path(relative)

    monkeypatch.setattr(pipeline.store, "path", fail_first_path)

    records = pipeline.run(source)

    assert [(record.source, record.status) for record in records] == [
        ("a.h264.usm", "conversion_failed"), ("b.vp9.usm", "complete"),
    ]
    assert records[0].error == "Output escapes root"
    assert (output / "converted/video/b.webm").is_file()
    report = json.loads((output / "reports/media.json").read_text(encoding="utf-8"))
    assert report == {"status": {"conversion_failed": 1, "complete": 1}}


def media_source(tmp_path: Path) -> Path:
    source = tmp_path / "in"
    source.mkdir(exist_ok=True)
    (source / "a.h264.usm").write_bytes(b"h264")
    return source


def conversion_count(calls: list[list[str]]) -> int:
    return sum("-i" in command and command[-1] != "-" for command in calls)


def test_tampered_media_output_is_rebuilt(tmp_path: Path, monkeypatch):
    source = media_source(tmp_path)
    output = tmp_path / "out"
    calls = []
    monkeypatch.setattr("bwp_extractor.media.subprocess.run", successful_ffmpeg(calls))
    pipeline = MediaPipeline(output, ffmpeg="fake-ffmpeg")
    pipeline.run(source)
    target = output / "converted/video/a.mp4"
    target.write_bytes(b"tampered")

    record = pipeline.run(source)[0]

    assert conversion_count(calls) == 2
    assert target.read_bytes() == b"\x00\x00\x00\x18ftypisom"
    assert record.output_sha256 == hashlib.sha256(target.read_bytes()).hexdigest()


def test_media_converter_version_change_invalidates_cache(tmp_path: Path, monkeypatch):
    source = media_source(tmp_path)
    calls = []
    monkeypatch.setattr("bwp_extractor.media.subprocess.run", successful_ffmpeg(calls))
    pipeline = MediaPipeline(tmp_path / "out", ffmpeg="fake-ffmpeg")
    pipeline.run(source)

    monkeypatch.setattr(MediaPipeline, "VERSION", "media-v2")
    pipeline.run(source)

    assert conversion_count(calls) == 2


def test_ffmpeg_path_change_invalidates_cache(tmp_path: Path, monkeypatch):
    source = media_source(tmp_path)
    output = tmp_path / "out"
    calls = []
    monkeypatch.setattr("bwp_extractor.media.subprocess.run", successful_ffmpeg(calls))
    MediaPipeline(output, ffmpeg="first-ffmpeg").run(source)

    MediaPipeline(output, ffmpeg="second-ffmpeg").run(source)

    assert conversion_count(calls) == 2


def test_ffmpeg_version_change_invalidates_cache(tmp_path: Path, monkeypatch):
    source = media_source(tmp_path)
    output = tmp_path / "out"
    calls = []
    state = {"version": "ffmpeg version 1"}
    run = successful_ffmpeg(calls)

    def versioned_ffmpeg(command, **kwargs):
        if "-version" in command:
            return fake_result(stdout=state["version"])
        return run(command, **kwargs)

    monkeypatch.setattr("bwp_extractor.media.subprocess.run", versioned_ffmpeg)
    pipeline = MediaPipeline(output, ffmpeg="fake-ffmpeg")
    pipeline.run(source)
    state["version"] = "ffmpeg version 2"

    pipeline.run(source)

    assert conversion_count(calls) == 2


def test_old_media_manifest_without_identity_is_rebuilt(tmp_path: Path, monkeypatch):
    source = media_source(tmp_path)
    output = tmp_path / "out"
    calls = []
    monkeypatch.setattr("bwp_extractor.media.subprocess.run", successful_ffmpeg(calls))
    pipeline = MediaPipeline(output, ffmpeg="fake-ffmpeg")
    pipeline.run(source)
    manifest = output / "manifest/media.jsonl"
    old = json.loads(manifest.read_text(encoding="utf-8"))
    for field in ("converter_version", "ffmpeg_path", "ffmpeg_version", "output_sha256"):
        old.pop(field, None)
    manifest.write_text(json.dumps(old) + "\n", encoding="utf-8")

    pipeline.run(source)

    assert conversion_count(calls) == 2


def test_media_manifest_records_tool_and_output_identity(tmp_path: Path, monkeypatch):
    source = media_source(tmp_path)
    output = tmp_path / "out"
    monkeypatch.setattr("bwp_extractor.media.subprocess.run", successful_ffmpeg([]))

    record = MediaPipeline(output, ffmpeg="fake-ffmpeg").run(source)[0]

    row = json.loads((output / "manifest/media.jsonl").read_text(encoding="utf-8"))
    expected_output_hash = hashlib.sha256(b"\x00\x00\x00\x18ftypisom").hexdigest()
    assert row["converter_version"] == MediaPipeline.VERSION
    assert row["ffmpeg_path"] == "fake-ffmpeg"
    assert row["ffmpeg_version"] == "ffmpeg test"
    assert row["output_sha256"] == expected_output_hash
    assert record.output_sha256 == expected_output_hash


@pytest.mark.parametrize("cached_line", ["[]", "null", "123"])
def test_non_object_media_cache_line_is_a_miss(tmp_path: Path, monkeypatch, cached_line: str):
    source = media_source(tmp_path)
    output = tmp_path / "out"
    manifest = output / "manifest/media.jsonl"
    manifest.parent.mkdir(parents=True)
    manifest.write_text(cached_line + "\n", encoding="utf-8")
    monkeypatch.setattr("bwp_extractor.media.subprocess.run", successful_ffmpeg([]))

    records = MediaPipeline(output, ffmpeg="fake-ffmpeg").run(source)

    assert [record.status for record in records] == ["complete"]


@pytest.mark.parametrize("source_name", ["missing", "wrong.txt"])
def test_invalid_media_input_fails_without_success_report(tmp_path: Path, source_name: str):
    source = tmp_path / source_name
    if source_name == "wrong.txt":
        source.write_bytes(b"not a video")
    output = tmp_path / "out"

    with pytest.raises((FileNotFoundError, ValueError)):
        MediaPipeline(output, ffmpeg="fake-ffmpeg").run(source)

    assert not (output / "reports/media.json").exists()
    assert not (output / "manifest/media.jsonl").exists()


def test_container_validation_reads_only_header(tmp_path: Path, monkeypatch):
    target = tmp_path / "video.mp4"
    target.write_bytes(b"\x00\x00\x00\x18ftypisom" + bytes(128))

    def fail_read_bytes(self):
        raise AssertionError("container validation read the entire file")

    monkeypatch.setattr(Path, "read_bytes", fail_read_bytes)

    MediaPipeline._validate_container(target, "h264")
