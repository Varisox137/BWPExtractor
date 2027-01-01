from pathlib import Path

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
