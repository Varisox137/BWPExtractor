import json
from pathlib import Path

from bwp_extractor import review_merge
from bwp_extractor.review_merge import CandidateRecord, is_numeric_report, select_record


def record(status, source_rank, updated_at=None, candidate="image"):
    selection = None
    if updated_at is not None:
        selection = {"selected": candidate, "selected_index": 0, "updated_at": updated_at}
    return CandidateRecord(
        Path(f"batch-{source_rank}"),
        {"atlas": "aaaaaaaa", "status": status, "skeleton": f"skel-{source_rank}"},
        "spine-multi-match.json",
        {"archive": "sample.npk", "page": "12301.png"},
        selection,
        source_rank,
        {},
    )


def test_select_record_prefers_saved_then_exact_and_keeps_source():
    exact = record("exact", 0)
    saved = record("needs_review", 2, "2027-01-01T01:00:00+08:00", "chosen")
    assert select_record([exact, saved]) is saved


def test_select_record_uses_latest_saved_timestamp():
    older = record("needs_review", 0, "2026-12-30T01:00:00+08:00", "old")
    newer = record("needs_review", 1, "2026-12-31T01:00:00+08:00", "new")
    assert select_record([older, newer]) is newer


def test_numeric_page_requires_a_fully_numeric_stem():
    assert is_numeric_report({"page": "12301.png"})
    assert not is_numeric_report({"page": "12301_effect.png"})
    assert is_numeric_report({"page": "bg/12301.png"})
    assert not is_numeric_report({"page": "effect.png"})


def write_merge_batch(batch, entries, *, selections=None, root_names=None):
    pairs = []
    for entry in entries:
        atlas = entry["atlas"]
        pairs.append({
            "atlas": atlas,
            "status": entry["status"],
            "skeleton": f"skel-{atlas}",
            "selected": entry.get("selected"),
            "error": None,
        })
        report_dir = batch / atlas / "reports"
        report_dir.mkdir(parents=True)
        (batch / atlas / "manifest").mkdir()
        (report_dir / entry["report_name"]).write_text(json.dumps({
            "archive": "spine.npk",
            "page": entry["page"],
            "selected": entry.get("selected"),
            "candidates": entry.get("candidates", []),
        }), encoding="utf-8")
        (batch / atlas / "manifest/names.json").write_text(
            json.dumps(entry.get("names", {})), encoding="utf-8",
        )
    (batch / "reports").mkdir()
    (batch / "reports/summary.json").write_text(json.dumps({
        "archive": "spine.npk",
        "pairs": pairs,
    }), encoding="utf-8")
    if selections is not None:
        (batch / "reports/review-progress.json").write_text(json.dumps({
            "archive": "spine.npk",
            "selections": selections,
        }), encoding="utf-8")
    (batch / "manifest").mkdir()
    (batch / "manifest/names.json").write_text(
        json.dumps(root_names or {}), encoding="utf-8",
    )


def make_merge_input(tmp_path):
    output = tmp_path / "output"
    candidates = [{"signature": "old-image"}, {"signature": "new-image"}]
    write_merge_batch(
        output / "spine-batch-main",
        [
            {
                "atlas": "aaaaaaaa", "status": "needs_review", "page": "12301.png",
                "report_name": "spine-image-match.json", "candidates": candidates,
                "names": {"old-image": "12301.png"},
            },
            {
                "atlas": "bbbbbbbb", "status": "exact", "page": "effect.png",
                "report_name": "spine-image-match.json", "selected": "effect",
                "names": {"effect": "effect.png"},
            },
        ],
        selections={
            "aaaaaaaa": {
                "selected": "old-image", "selected_index": 0,
                "updated_at": "2026-12-30T01:00:00+08:00",
            },
        },
        root_names={"effect": "effect.png"},
    )
    write_merge_batch(
        output / "spine-multi-match-spine",
        [{
            "atlas": "aaaaaaaa", "status": "needs_review", "page": "12301.png",
            "report_name": "spine-multi-match.json", "candidates": candidates,
            "names": {"new-image": "12301.png"},
        }],
        selections={
            "aaaaaaaa": {
                "selected": "new-image", "selected_index": 1,
                "updated_at": "2026-12-31T01:00:00+08:00",
            },
        },
    )
    write_merge_batch(
        output / "all-numeric-main",
        [
            {
                "atlas": "cccccccc", "status": "exact", "page": "12302.png",
                "report_name": "spine-multi-match.json", "selected": "exact-image",
            },
            {
                "atlas": "aaaaaaaa", "status": "exact", "page": "12301.png",
                "report_name": "spine-multi-match.json", "selected": "old-image",
            },
        ],
    )
    return output


def test_merge_numeric_batches(tmp_path):
    output = make_merge_input(tmp_path)

    result = review_merge.merge_numeric_batches(output, tmp_path / "backup")

    merged = output / "all-numeric-main"
    summary = json.loads((merged / "reports/summary.json").read_text(encoding="utf-8"))
    progress = json.loads((merged / "reports/review-progress.json").read_text(encoding="utf-8"))
    names = json.loads((merged / "manifest/names.json").read_text(encoding="utf-8"))
    assert result == {"all-numeric-main": 2}
    assert len(summary["pairs"]) == 2
    assert [pair["atlas"] for pair in summary["pairs"]] == ["aaaaaaaa", "cccccccc"]
    assert progress["selections"]["aaaaaaaa"]["selected"] == "new-image"
    assert (merged / "aaaaaaaa/reports/spine-multi-match.json").is_file()
    assert not (merged / "aaaaaaaa/reports/spine-image-match.json").exists()
    assert not (merged / "bbbbbbbb").exists()
    assert names == {"exact-image": "12302.png"}
    assert (tmp_path / "backup/all-numeric-main/reports/summary.json").is_file()


def test_merge_numeric_batches_is_idempotent(tmp_path):
    output = make_merge_input(tmp_path)
    assert review_merge.merge_numeric_batches(output, tmp_path / "backup-1") == {
        "all-numeric-main": 2,
    }
    before = {
        path.relative_to(output): path.read_bytes()
        for path in output.rglob("*.json")
    }

    assert review_merge.merge_numeric_batches(output, tmp_path / "backup-2") == {
        "all-numeric-main": 2,
    }
    after = {
        path.relative_to(output): path.read_bytes()
        for path in output.rglob("*.json")
    }

    assert after == before
