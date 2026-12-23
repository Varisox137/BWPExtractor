import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

from bwp_extractor.review import ReviewSession


def make_review_batch(tmp_path: Path):
    batch = tmp_path / "batch"
    resources = tmp_path / "resources"
    pairs = []
    for index, atlas in enumerate(("aaaaaaaa", "bbbbbbbb")):
        page = f"page-{atlas}.png"
        pairs.append({
            "archive": "sample.npk", "atlas": atlas, "skeleton": "skel",
            "status": "needs_review" if index == 0 else "exact",
            "selected": "cccccccc", "error": None,
        })
        report_dir = batch / atlas / "reports"
        report_dir.mkdir(parents=True, exist_ok=True)
        (report_dir / "spine-image-match.json").write_text(json.dumps({
            "archive": "sample.npk", "page": page,
            "selected": "cccccccc",
            "candidates": [
                {"signature": "dddddddd", "bbox": [2, 2, 6, 7],
                 "score": 2, "position_error": 1, "size_error": 1},
                {"signature": "cccccccc", "bbox": [2, 2, 6, 6],
                 "score": 4, "position_error": 2, "size_error": 2},
            ],
        }), encoding="utf-8")
        raw = resources / "raw/sample.npk"
        raw.mkdir(parents=True, exist_ok=True)
        (raw / f"{atlas}.atlas").write_text(
            f"\n{page}\nsize: 8,8\nformat: RGBA8888\nfilter: Linear,Linear\n"
            "repeat: none\nregion\n  rotate: false\n  xy: 2, 2\n"
            "  size: 4, 5\n  orig: 4, 5\n  offset: 0, 0\n",
            encoding="utf-8",
        )
        (raw / "skel.binary").write_bytes(b"skeleton")
        converted = resources / "converted/sample.npk"
        converted.mkdir(parents=True, exist_ok=True)
        for signature in ("cccccccc", "dddddddd"):
            Image.new("RGBA", (8, 8), (255, 0, 0, 255)).save(converted / f"{signature}.png")
    (batch / "reports").mkdir(exist_ok=True)
    (batch / "reports/summary.json").write_text(json.dumps({
        "archive": "sample.npk", "total_pairs": 2, "eligible": 2,
        "counts": {"exact": 1, "needs_review": 1}, "exact_rate": 0.5,
        "pairs": pairs,
    }), encoding="utf-8")
    (tmp_path / "viewer.exe").write_bytes(b"viewer")
    return batch, resources


def test_review_session_save_resume_and_navigation(tmp_path: Path):
    batch, resources = make_review_batch(tmp_path)
    session = ReviewSession(batch, resources, tmp_path / "viewer.exe")
    session.filter = "needs_review"
    session.candidate_index = 1

    session.save_selection()
    session.set_filter("all")
    session.next_unreviewed()

    assert (batch / "manifest/names.json").is_file()
    assert session.selected_atlas == "bbbbbbbb"
    resumed = ReviewSession(batch, resources)
    assert resumed.selected_atlas == "aaaaaaaa"
    assert resumed.selected_candidate == "cccccccc"
    resumed.set_filter("all")
    resumed.move_atlas(1)
    assert resumed.selected_atlas == "bbbbbbbb"
    resumed.move_candidate(-1)
    assert resumed.candidate_index == 0
    resumed.move_candidate(-1)
    assert resumed.candidate_index == 0


def test_review_preview_and_shared_statistics(tmp_path: Path, monkeypatch):
    batch, resources = make_review_batch(tmp_path)
    calls = []

    def fake_run(command, **kwargs):
        calls.append(command)
        if "query" in command:
            return SimpleNamespace(returncode=0, stdout="Name\tDuration\nborn\t1.1\n")
        if "export" in command:
            target = Path(command[command.index("-o") + 1])
            target.parent.mkdir(parents=True, exist_ok=True)
            Image.new("RGBA", (10, 10), (255, 0, 0, 255)).save(target)
            return SimpleNamespace(returncode=0)
        raise AssertionError(command)

    monkeypatch.setattr("bwp_extractor.review.subprocess.run", fake_run)
    session = ReviewSession(batch, resources, tmp_path / "viewer.exe")
    session.items[0]["status"] = "exact"
    session.set_filter("all")

    frame = session.preview()

    assert frame == "reports/previews/page-aaaaaaaa.png"
    assert (batch / frame).is_file()
    assert session.shared_exact == {"cccccccc": ["aaaaaaaa", "bbbbbbbb"]}
    assert session.frequent_top_candidates == [{"signature": "dddddddd", "count": 2}]
    assert calls[0][:2] == [str(tmp_path / "viewer.exe"), "query"]
    assert calls[1][calls[1].index("-a") + 1] == "born"


def test_review_preview_requires_resources(tmp_path: Path):
    batch, _ = make_review_batch(tmp_path)
    session = ReviewSession(batch)
    with pytest.raises(ValueError, match="Resources"):
        session.preview()


def test_tkinter_dependencies_available():
    import tkinter
    from PIL import ImageTk

    assert tkinter.TkVersion >= 8.6
    assert ImageTk is not None


def test_missing_atlas_report_is_an_empty_candidate_group(tmp_path: Path):
    batch, resources = make_review_batch(tmp_path)
    summary_path = batch / "reports/summary.json"
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    summary["pairs"].append({
        "archive": "sample.npk", "atlas": "dddddddd", "skeleton": "skel",
        "status": "unsupported", "selected": None, "error": None,
    })
    summary_path.write_text(json.dumps(summary), encoding="utf-8")
    session = ReviewSession(batch, resources)

    session.set_filter("unsupported")

    assert session.current["atlas"] == "dddddddd"
    assert session.current["candidates"] == []
