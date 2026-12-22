import hashlib
import json
from pathlib import Path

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
