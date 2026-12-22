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
        selected: f"page-{atlas}.png" for atlas, selected in exact
    }), encoding="utf-8")
    for atlas, selected in exact:
        report = batch / atlas / "reports"
        report.mkdir(parents=True)
        (report / "spine-image-match.json").write_text(json.dumps({
            "selected": selected,
            "page": f"page-{atlas}.png",
            "candidates": [{"signature": "top"}],
        }), encoding="utf-8")
    (tmp_path / "sample.npk").write_bytes(b"npk")
    (tmp_path / "viewer.exe").write_bytes(b"viewer")
    return batch


def fake_spine_tools(command, **kwargs):
    if command[:3] == ["uv", "run", "bwp-extractor"]:
        output = Path(command[command.index("--output") + 1])
        for atlas, selected in (("aaaaaaaa", "aaa00001"), ("bbbbbbbb", "aaa00001"),
                                ("cccccccc", "ccc00003")):
            raw = output / "raw/sample.npk"
            raw.mkdir(parents=True, exist_ok=True)
            if atlas != "cccccccc":
                (raw / f"{atlas}.atlas").write_text(
                    f"\npage-{atlas}.png\nsize: 8,8\nformat: RGBA8888\n"
                    "filter: Linear,Linear\nrepeat: none\nregion\n"
                    "  rotate: false\n  xy: 2, 2\n  size: 4, 5\n"
                    "  orig: 4, 5\n  offset: 0, 0\n",
                    encoding="utf-8",
                )
            (raw / "skel.binary").write_bytes(b"resource")
            converted = output / "converted/sample.npk"
            converted.mkdir(parents=True, exist_ok=True)
            Image.new("RGBA", (8, 8), (255, 0, 0, 255)).save(converted / f"{selected}.png")
        (output / "manifest").mkdir(parents=True, exist_ok=True)
        rows = []
        for atlas in ("aaaaaaaa", "bbbbbbbb", "cccccccc"):
            status = "incomplete" if atlas == "cccccccc" else "complete"
            page = f"page-{atlas}"
            files = [] if status == "incomplete" else [
                f"curated/spine/{page}/{page}.atlas",
                f"curated/spine/{page}/{page}.skel",
                f"curated/spine/{page}/{page}.png",
            ]
            rows.append({
                "id": page, "status": status, "missing": [], "files": files,
                "source": {"archive": "sample.npk", "atlas": atlas, "skeleton": "skel"},
            })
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
        ("aaaaaaaa", "aaa00001"), ("bbbbbbbb", "aaa00001"), ("cccccccc", "ccc00003"),
    ])
    output = tmp_path / "verify"
    labels = []
    monkeypatch.setattr("bwp_extractor.spine_verify.subprocess.run", fake_spine_tools)
    monkeypatch.setattr(
        ImageDraw.ImageDraw, "text", lambda self, xy, text, **kwargs: labels.append(text),
    )

    result = SpineVerifier(batch, tmp_path / "sample.npk", output,
                           viewer=tmp_path / "viewer.exe").run()

    assert result["total"] == 3
    assert result["exported"] == 2
    assert result["error"] == 1
    assert result["shared_exact"] == {"aaa00001": ["aaaaaaaa", "bbbbbbbb"]}
    assert result["frequent_top_candidates"] == [{"signature": "top", "count": 3}]
    assert result["items"][0]["visual_status"] == "needs_visual_review"
    assert labels[0] == "sample.npk"
    assert labels.count("sample.npk") == 1
    assert (output / "reports/contact-sheet.png").is_file()


def test_verify_query_and_export_failures_are_isolated(tmp_path: Path, monkeypatch):
    batch = make_batch(tmp_path, exact=[
        ("aaaaaaaa", "aaa00001"), ("bbbbbbbb", "aaa00001"), ("cccccccc", "ccc00003"),
    ])

    def fail_query(command, **kwargs):
        if "query" in command and any("aaaaaaaa" in part for part in command):
            return SimpleNamespace(returncode=1, stdout="")
        return fake_spine_tools(command, **kwargs)

    monkeypatch.setattr("bwp_extractor.spine_verify.subprocess.run", fail_query)
    result = SpineVerifier(batch, tmp_path / "sample.npk", tmp_path / "verify",
                           viewer=tmp_path / "viewer.exe").run()

    assert result["exported"] == 1
    assert result["error"] == 2
    assert result["items"][0]["status"] == "error"
    assert result["items"][1]["status"] == "exported"


def test_verify_empty_animation_and_transparent_export_are_errors(tmp_path: Path, monkeypatch):
    batch = make_batch(tmp_path, exact=[
        ("aaaaaaaa", "aaa00001"), ("bbbbbbbb", "aaa00001"), ("cccccccc", "ccc00003"),
    ])

    def empty_and_transparent(command, **kwargs):
        if "query" in command and any("aaaaaaaa" in part for part in command):
            return SimpleNamespace(returncode=0, stdout="Name\tDuration\n")
        if "export" in command and any("bbbbbbbb" in part for part in command):
            target = Path(command[command.index("-o") + 1])
            target.parent.mkdir(parents=True, exist_ok=True)
            Image.new("RGBA", (10, 10), (0, 0, 0, 0)).save(target)
            return SimpleNamespace(returncode=0)
        return fake_spine_tools(command, **kwargs)

    monkeypatch.setattr("bwp_extractor.spine_verify.subprocess.run", empty_and_transparent)
    result = SpineVerifier(batch, tmp_path / "sample.npk", tmp_path / "verify",
                           viewer=tmp_path / "viewer.exe").run()

    assert result["exported"] == 0
    assert result["error"] == 3


def test_verify_missing_resource_writes_report(tmp_path: Path, monkeypatch):
    batch = make_batch(tmp_path, exact=[("aaaaaaaa", "aaa00001")])
    def missing_atlas_tools(command, **kwargs):
        result = fake_spine_tools(command, **kwargs)
        if command[:3] == ["uv", "run", "bwp-extractor"]:
            output = Path(command[command.index("--output") + 1])
            (output / "raw/sample.npk/aaaaaaaa.atlas").unlink()
        return result

    monkeypatch.setattr("bwp_extractor.spine_verify.subprocess.run", missing_atlas_tools)
    output = tmp_path / "verify"
    result = SpineVerifier(batch, tmp_path / "sample.npk", output,
                           viewer=tmp_path / "viewer.exe").run()

    assert result["total"] == 1
    assert result["exported"] == 0
    assert result["error"] == 1
    assert (output / "reports/verify.json").is_file()


def test_verify_known_corrupt_entry_is_allowed(tmp_path: Path, monkeypatch):
    batch = make_batch(tmp_path, exact=[("aaaaaaaa", "aaa00001")])

    def known_corrupt_tools(command, **kwargs):
        result = fake_spine_tools(command, **kwargs)
        if command[:3] == ["uv", "run", "bwp-extractor"]:
            output = Path(command[command.index("--output") + 1])
            report = output / "reports/run.json"
            report.parent.mkdir(parents=True, exist_ok=True)
            report.write_text(json.dumps({
                "failures": [{"signature": "a02fb7d2", "status": "corrupt"}],
                "archive_issues": [],
            }), encoding="utf-8")
            return SimpleNamespace(returncode=1)
        return result

    monkeypatch.setattr("bwp_extractor.spine_verify.subprocess.run", known_corrupt_tools)
    result = SpineVerifier(batch, tmp_path / "sample.npk", tmp_path / "verify",
                           viewer=tmp_path / "viewer.exe").run()

    assert result["exported"] == 1
    assert result["error"] == 0
    assert "a02fb7d2" in json.dumps(result["warnings"])


def test_verify_other_corrupt_entry_is_not_allowed(tmp_path: Path, monkeypatch):
    batch = make_batch(tmp_path, exact=[("aaaaaaaa", "aaa00001")])

    def other_corrupt_tools(command, **kwargs):
        result = fake_spine_tools(command, **kwargs)
        if command[:3] == ["uv", "run", "bwp-extractor"]:
            output = Path(command[command.index("--output") + 1])
            report = output / "reports/run.json"
            report.parent.mkdir(parents=True, exist_ok=True)
            report.write_text(json.dumps({
                "failures": [{"signature": "deadbeef", "status": "corrupt"}],
                "archive_issues": [],
            }), encoding="utf-8")
            return SimpleNamespace(returncode=1)
        return result

    monkeypatch.setattr("bwp_extractor.spine_verify.subprocess.run", other_corrupt_tools)
    result = SpineVerifier(batch, tmp_path / "sample.npk", tmp_path / "verify",
                           viewer=tmp_path / "viewer.exe").run()

    assert result["error"] == 1


def test_verify_output_directory_protection_and_reuse(tmp_path: Path, monkeypatch):
    batch = make_batch(tmp_path, exact=[("aaaaaaaa", "aaa00001")])
    output = tmp_path / "verify"
    output.mkdir()
    manual = output / "manual.txt"
    manual.write_text("keep", encoding="utf-8")

    with pytest.raises(ValueError, match="already exists"):
        SpineVerifier(batch, tmp_path / "sample.npk", output,
                      viewer=tmp_path / "viewer.exe").run()
    assert manual.read_text(encoding="utf-8") == "keep"

    monkeypatch.setattr("bwp_extractor.spine_verify.subprocess.run", fake_spine_tools)
    result = SpineVerifier(batch, tmp_path / "sample.npk", output,
                           viewer=tmp_path / "viewer.exe", reuse=True).run()
    assert result["exported"] == 1


def test_verify_rejects_missing_summary_and_empty_exact(tmp_path: Path):
    with pytest.raises(ValueError):
        SpineVerifier(tmp_path / "missing", tmp_path / "sample.npk", tmp_path / "out",
                      viewer=tmp_path / "viewer.exe").run()
    batch = make_batch(tmp_path, exact=[])
    with pytest.raises(ValueError, match="exact"):
        SpineVerifier(batch, tmp_path / "sample.npk", tmp_path / "out",
                      viewer=tmp_path / "viewer.exe").run()


def test_verify_export_nonzero_is_isolated(tmp_path: Path, monkeypatch):
    batch = make_batch(tmp_path, exact=[
        ("aaaaaaaa", "aaa00001"), ("bbbbbbbb", "aaa00001"), ("cccccccc", "ccc00003"),
    ])

    def fail_export(command, **kwargs):
        if "export" in command and any("aaaaaaaa" in part for part in command):
            return SimpleNamespace(returncode=1)
        return fake_spine_tools(command, **kwargs)

    monkeypatch.setattr("bwp_extractor.spine_verify.subprocess.run", fail_export)
    result = SpineVerifier(batch, tmp_path / "sample.npk", tmp_path / "verify",
                           viewer=tmp_path / "viewer.exe").run()

    assert result["exported"] == 1
    assert result["error"] == 2


def test_verify_reuse_cannot_accept_stale_frame(tmp_path: Path, monkeypatch):
    batch = make_batch(tmp_path, exact=[("aaaaaaaa", "aaa00001")])
    output = tmp_path / "verify"
    output.mkdir()
    frame = output / "frames/aaaaaaaa.png"
    frame.parent.mkdir()
    Image.new("RGBA", (10, 10), (255, 0, 0, 255)).save(frame)

    def no_new_frame(command, **kwargs):
        if "export" in command:
            return SimpleNamespace(returncode=0)
        return fake_spine_tools(command, **kwargs)

    monkeypatch.setattr("bwp_extractor.spine_verify.subprocess.run", no_new_frame)
    result = SpineVerifier(batch, tmp_path / "sample.npk", output,
                           viewer=tmp_path / "viewer.exe", reuse=True).run()

    assert result["error"] == 1
    assert result["items"][0]["status"] == "error"


def test_verify_names_mapping_is_checked(tmp_path: Path, monkeypatch):
    batch = make_batch(tmp_path, exact=[("aaaaaaaa", "aaa00001")])
    report = batch / "aaaaaaaa/reports/spine-image-match.json"
    data = json.loads(report.read_text(encoding="utf-8"))
    data["selected"] = "deadbeef"
    report.write_text(json.dumps(data), encoding="utf-8")
    monkeypatch.setattr("bwp_extractor.spine_verify.subprocess.run", fake_spine_tools)

    with pytest.raises(ValueError, match="mapping"):
        SpineVerifier(batch, tmp_path / "sample.npk", tmp_path / "verify",
                      viewer=tmp_path / "viewer.exe").run()


def test_verify_query_parser_ignores_log_lines(tmp_path: Path, monkeypatch):
    batch = make_batch(tmp_path, exact=[("aaaaaaaa", "aaa00001")])
    calls = []

    def query_with_log(command, **kwargs):
        if "query" in command:
            return SimpleNamespace(
                returncode=0,
                stdout="[I] viewer started\nName\tDuration\nborn\t1.1\nidle\t2.0\n",
            )
        if "export" in command:
            calls.append(command)
        return fake_spine_tools(command, **kwargs)

    monkeypatch.setattr("bwp_extractor.spine_verify.subprocess.run", query_with_log)
    result = SpineVerifier(batch, tmp_path / "sample.npk", tmp_path / "verify",
                           viewer=tmp_path / "viewer.exe").run()

    assert result["items"][0]["animation"] == "born"
    assert calls[0][calls[0].index("-a") + 1] == "born"


def test_verify_same_page_name_uses_atlas_disambiguation(tmp_path: Path, monkeypatch):
    batch = make_batch(tmp_path, exact=[
        ("aaaaaaaa", "aaa00001"), ("bbbbbbbb", "aaa00001"),
    ])
    report = batch / "bbbbbbbb/reports/spine-image-match.json"
    data = json.loads(report.read_text(encoding="utf-8"))
    data["page"] = "page-aaaaaaaa.png"
    report.write_text(json.dumps(data), encoding="utf-8")
    def same_page_tools(command, **kwargs):
        result = fake_spine_tools(command, **kwargs)
        if command[:3] == ["uv", "run", "bwp-extractor"]:
            output = Path(command[command.index("--output") + 1])
            (output / "raw/sample.npk/bbbbbbbb.atlas").write_text(
                (output / "raw/sample.npk/aaaaaaaa.atlas").read_text(encoding="utf-8"),
                encoding="utf-8",
            )
        return result

    monkeypatch.setattr("bwp_extractor.spine_verify.subprocess.run", same_page_tools)
    output = tmp_path / "verify"

    result = SpineVerifier(batch, tmp_path / "sample.npk", output,
                           viewer=tmp_path / "viewer.exe").run()

    assert result["exported"] == 2
    ids = {
        json.loads(line)["id"]
        for line in (output / "manifest/animations.jsonl").read_text(encoding="utf-8").splitlines()
    }
    assert len(ids) == 2
    assert (output / "curated/spine/page-aaaaaaaa/page-aaaaaaaa.atlas").is_file()
    assert (output / "curated/spine/page-aaaaaaaa_bbbbbbbb/page-aaaaaaaa_bbbbbbbb.atlas").is_file()


def test_verify_first_animation_fallback(tmp_path: Path, monkeypatch):
    batch = make_batch(tmp_path, exact=[("aaaaaaaa", "aaa00001")])
    calls = []

    def query_without_born(command, **kwargs):
        if "query" in command:
            return SimpleNamespace(returncode=0, stdout="Name\tDuration\nidle\t2.0\n")
        if "export" in command:
            calls.append(command)
        return fake_spine_tools(command, **kwargs)

    monkeypatch.setattr("bwp_extractor.spine_verify.subprocess.run", query_without_born)
    result = SpineVerifier(batch, tmp_path / "sample.npk", tmp_path / "verify",
                           viewer=tmp_path / "viewer.exe").run()

    assert result["items"][0]["animation"] == "idle"
    assert calls[0][calls[0].index("-a") + 1] == "idle"


def test_verify_script_exit_codes(tmp_path: Path, monkeypatch):
    import runpy

    main = runpy.run_path("scripts/verify_spine_batch.py")["main"]
    batch = make_batch(tmp_path, exact=[("aaaaaaaa", "aaa00001")])
    monkeypatch.setattr(
        "bwp_extractor.spine_verify.SpineVerifier.run",
        lambda self: {"error": 0},
    )
    assert main([str(batch), "--npk", str(tmp_path / "sample.npk"),
                 "--output", str(tmp_path / "out")]) == 0
    monkeypatch.setattr(
        "bwp_extractor.spine_verify.SpineVerifier.run",
        lambda self: {"error": 1},
    )
    assert main([str(batch), "--npk", str(tmp_path / "sample.npk"),
                 "--output", str(tmp_path / "out")]) == 1
