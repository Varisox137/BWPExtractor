import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image, ImageDraw

from bwp_extractor.spine_verify import SpineVerifier


def make_batch(tmp_path, exact):
    batch = tmp_path / "batch"
    (batch / "reports").mkdir(parents=True)
    (batch / "manifest").mkdir()
    pairs = [{"atlas": atlas, "selected": selected, "status": "exact",
              "skeleton": "skel", "error": None} for atlas, selected in exact]
    (batch / "reports/summary.json").write_text(json.dumps({
        "archive": "sample.npk", "total_pairs": len(pairs),
        "eligible": len(pairs), "counts": {"exact": len(pairs)},
        "exact_rate": 1, "pairs": pairs,
    }), encoding="utf-8")
    (batch / "manifest/names.json").write_text(json.dumps({
        selected: f"{atlas}.png" for atlas, selected in exact
    }), encoding="utf-8")
    for atlas, _ in exact:
        report = batch / atlas / "reports"
        report.mkdir(parents=True)
        (report / "spine-image-match.json").write_text(json.dumps({
            "candidates": [{"signature": "top"}],
        }), encoding="utf-8")
    (tmp_path / "source.npk").write_bytes(b"npk")
    (tmp_path / "viewer.exe").write_bytes(b"viewer")
    return batch


def fake_spine_tools(command, **kwargs):
    if command[:3] == ["uv", "run", "bwp-extractor"]:
        output = Path(command[command.index("--output") + 1])
        (output / "manifest").mkdir(parents=True, exist_ok=True)
        rows = []
        for atlas in ("aaaaaaaa", "bbbbbbbb", "cccccccc"):
            status = "incomplete" if atlas == "cccccccc" else "complete"
            files = [] if status == "incomplete" else [
                f"curated/spine/{atlas}/{atlas}.atlas",
                f"curated/spine/{atlas}/{atlas}.skel",
                f"curated/spine/{atlas}/{atlas}.png",
            ]
            rows.append({"id": atlas, "status": status, "missing": [], "files": files})
            for relative in files:
                path = output / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b"resource")
        (output / "manifest/animations.jsonl").write_text(
            "".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8",
        )
        return SimpleNamespace(returncode=0)
    if "query" in command:
        return SimpleNamespace(returncode=0, stdout="Name\tDuration\nborn\t1.1\nidle\t2.0\n")
    if "export" in command:
        target = Path(command[command.index("-o") + 1])
        target.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGBA", (10, 10), (255, 0, 0, 255)).save(target)
        return SimpleNamespace(returncode=0)
    raise AssertionError(command)


def test_verify_exports_and_marks_shared_candidates(tmp_path: Path, monkeypatch):
    batch = make_batch(tmp_path, exact=[
        ("aaaaaaaa", "shared01"), ("bbbbbbbb", "shared01"), ("cccccccc", "broken00"),
    ])
    output = tmp_path / "verify"
    labels = []
    monkeypatch.setattr("bwp_extractor.spine_verify.subprocess.run", fake_spine_tools)
    monkeypatch.setattr(
        ImageDraw.ImageDraw, "text", lambda self, xy, text, **kwargs: labels.append(text),
    )

    result = SpineVerifier(batch, tmp_path / "source.npk", output,
                           viewer=tmp_path / "viewer.exe").run()

    assert result["total"] == 3
    assert result["exported"] == 2
    assert result["error"] == 1
    assert result["shared_exact"] == {"shared01": ["aaaaaaaa", "bbbbbbbb"]}
    assert result["frequent_top_candidates"] == [{"signature": "top", "count": 3}]
    assert labels[0] == "sample.npk"
    assert labels.count("sample.npk") == 1
    assert (output / "reports/contact-sheet.png").is_file()


def test_verify_query_and_export_failures_are_isolated(tmp_path: Path, monkeypatch):
    batch = make_batch(tmp_path, exact=[
        ("aaaaaaaa", "shared01"), ("bbbbbbbb", "shared01"), ("cccccccc", "broken00"),
    ])

    def fail_query(command, **kwargs):
        if "query" in command and any("aaaaaaaa" in part for part in command):
            return SimpleNamespace(returncode=1, stdout="")
        return fake_spine_tools(command, **kwargs)

    monkeypatch.setattr("bwp_extractor.spine_verify.subprocess.run", fail_query)
    result = SpineVerifier(batch, tmp_path / "source.npk", tmp_path / "verify",
                           viewer=tmp_path / "viewer.exe").run()

    assert result["exported"] == 1
    assert result["error"] == 2
    assert result["items"][0]["status"] == "error"
    assert result["items"][1]["status"] == "exported"


def test_verify_empty_animation_and_transparent_export_are_errors(tmp_path: Path, monkeypatch):
    batch = make_batch(tmp_path, exact=[
        ("aaaaaaaa", "shared01"), ("bbbbbbbb", "shared01"), ("cccccccc", "broken00"),
    ])

    def empty_and_transparent(command, **kwargs):
        if "query" in command and any("aaaaaaaa" in part for part in command):
            return SimpleNamespace(returncode=0, stdout="Name\tDuration\n")
        if "export" in command and any("aaaaaaaa" in part for part in command):
            target = Path(command[command.index("-o") + 1])
            target.parent.mkdir(parents=True, exist_ok=True)
            Image.new("RGBA", (10, 10), (0, 0, 0, 0)).save(target)
            return SimpleNamespace(returncode=0)
        return fake_spine_tools(command, **kwargs)

    monkeypatch.setattr("bwp_extractor.spine_verify.subprocess.run", empty_and_transparent)
    result = SpineVerifier(batch, tmp_path / "source.npk", tmp_path / "verify",
                           viewer=tmp_path / "viewer.exe").run()

    assert result["exported"] == 1
    assert result["error"] == 2


def test_verify_extract_failure_writes_report(tmp_path: Path, monkeypatch):
    batch = make_batch(tmp_path, exact=[("aaaaaaaa", "shared01")])

    def fail_extract(command, **kwargs):
        if command[:3] == ["uv", "run", "bwp-extractor"]:
            return SimpleNamespace(returncode=1)
        return fake_spine_tools(command, **kwargs)

    monkeypatch.setattr("bwp_extractor.spine_verify.subprocess.run", fail_extract)
    output = tmp_path / "verify"
    result = SpineVerifier(batch, tmp_path / "source.npk", output,
                           viewer=tmp_path / "viewer.exe").run()

    assert result["total"] == 1
    assert result["exported"] == 0
    assert result["error"] == 1
    assert (output / "reports/verify.json").is_file()


def test_verify_output_directory_protection_and_reuse(tmp_path: Path, monkeypatch):
    batch = make_batch(tmp_path, exact=[("aaaaaaaa", "shared01")])
    output = tmp_path / "verify"
    output.mkdir()
    manual = output / "manual.txt"
    manual.write_text("keep", encoding="utf-8")

    with pytest.raises(ValueError, match="already exists"):
        SpineVerifier(batch, tmp_path / "source.npk", output,
                      viewer=tmp_path / "viewer.exe").run()
    assert manual.read_text(encoding="utf-8") == "keep"

    monkeypatch.setattr("bwp_extractor.spine_verify.subprocess.run", fake_spine_tools)
    result = SpineVerifier(batch, tmp_path / "source.npk", output,
                           viewer=tmp_path / "viewer.exe", reuse=True).run()
    assert result["exported"] == 1


def test_verify_rejects_missing_summary_and_empty_exact(tmp_path: Path):
    with pytest.raises(ValueError):
        SpineVerifier(tmp_path / "missing", tmp_path / "source.npk", tmp_path / "out",
                      viewer=tmp_path / "viewer.exe").run()
    batch = make_batch(tmp_path, exact=[])
    with pytest.raises(ValueError, match="exact"):
        SpineVerifier(batch, tmp_path / "source.npk", tmp_path / "out",
                      viewer=tmp_path / "viewer.exe").run()
