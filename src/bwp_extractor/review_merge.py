from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
import json
from pathlib import Path
import shutil

from bwp_extractor.output import OutputStore


SOURCES = {
    "all-numeric-main": ("spine.npk", 0, "all-numeric-main"),
    "all-numeric-main-alt": ("spine.npk", 1, "all-numeric-main"),
    "base00-review": ("spine.npk", 2, "all-numeric-main"),
    "base00-review-alt": ("spine.npk", 3, "all-numeric-main"),
    "spine-multi-match-spine": ("spine.npk", 4, "all-numeric-main"),
    "spine-batch-main": ("spine.npk", 5, "all-numeric-main"),
    "all-numeric-hero1": ("spine_hero1.npk", 0, "all-numeric-hero1"),
    "all-numeric-hero1-alt": ("spine_hero1.npk", 1, "all-numeric-hero1"),
    "cutin-review": ("spine_hero1.npk", 2, "all-numeric-hero1"),
    "cutin-review-alt": ("spine_hero1.npk", 3, "all-numeric-hero1"),
    "spine-multi-match-hero1": ("spine_hero1.npk", 4, "all-numeric-hero1"),
    "spine-batch-hero1": ("spine_hero1.npk", 5, "all-numeric-hero1"),
    "all-numeric-hero2": ("spine_hero2.npk", 0, "all-numeric-hero2"),
    "all-numeric-hero2-alt": ("spine_hero2.npk", 1, "all-numeric-hero2"),
    "spine-multi-match-hero2": ("spine_hero2.npk", 2, "all-numeric-hero2"),
    "spine-batch-hero2": ("spine_hero2.npk", 3, "all-numeric-hero2"),
    "all-numeric-hero3": ("spine_hero3.npk", 0, "all-numeric-hero3"),
    "all-numeric-hero3-alt": ("spine_hero3.npk", 1, "all-numeric-hero3"),
    "spine-multi-match-hero3": ("spine_hero3.npk", 2, "all-numeric-hero3"),
    "spine-batch-hero3": ("spine_hero3.npk", 3, "all-numeric-hero3"),
    "spine-multi-match-scenerio": ("scenerio.npk", 0, "all-numeric-scenerio"),
    "spine-batch-scenerio": ("scenerio.npk", 1, "all-numeric-scenerio"),
}


@dataclass(frozen=True)
class CandidateRecord:
    batch: Path
    pair: dict
    report_name: str
    report: dict
    selection: dict | None
    source_rank: int
    names: dict


def is_numeric_report(report: dict) -> bool:
    page = report.get("page", "")
    return bool(page) and Path(page).stem.isdigit()


def select_record(records: list[CandidateRecord]) -> CandidateRecord:
    if not records:
        raise ValueError("No records to merge")
    state_rank = {"needs_review": 4, "misc": 3, "exact": 2}

    def key(record: CandidateRecord):
        state = 0 if record.selection is not None else state_rank.get(record.pair["status"], 5)
        timestamp = datetime.min.replace(tzinfo=timezone.utc)
        if record.selection is not None:
            value = record.selection.get("updated_at")
            if value:
                timestamp = datetime.fromisoformat(value)
                if timestamp.tzinfo is None:
                    timestamp = timestamp.replace(tzinfo=timezone.utc)
                else:
                    timestamp = timestamp.astimezone(timezone.utc)
        return (-state, timestamp, -record.source_rank)

    return max(records, key=key)


def _read_json(path: Path, default=None):
    if not path.is_file():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def load_records(output_root: Path) -> list[CandidateRecord]:
    records = []
    for batch_name, (archive, source_rank, _) in SOURCES.items():
        batch = output_root / batch_name
        if not batch.exists():
            continue
        summary = _read_json(batch / "reports/summary.json")
        if not isinstance(summary, dict) or summary.get("archive") != archive:
            raise ValueError(f"Invalid batch summary: {batch}")
        if not isinstance(summary.get("pairs"), list):
            raise ValueError(f"Invalid batch pairs: {batch}")
        names = _read_json(batch / "manifest/names.json", {})
        if not isinstance(names, dict):
            raise ValueError(f"Invalid batch manifest: {batch}")
        progress = _read_json(
            batch / "reports/review-progress.json", {"selections": {}},
        )
        if not isinstance(progress, dict) or not isinstance(progress.get("selections"), dict):
            raise ValueError(f"Invalid review progress: {batch}")
        if "archive" in progress and progress["archive"] != archive:
            raise ValueError(f"Invalid review progress: {batch}")
        selections = progress["selections"]
        pair_atlases = {pair["atlas"] for pair in summary["pairs"]}
        orphaned = sorted(selections.keys() - pair_atlases)
        if orphaned:
            raise ValueError(
                f"Orphaned saved selections in {batch_name}: {', '.join(orphaned)}",
            )
        for pair in summary["pairs"]:
            atlas = pair["atlas"]
            selection = selections.get(atlas)
            if atlas in selections:
                selected = selection.get("selected") if isinstance(selection, dict) else None
                selected_index = (
                    selection.get("selected_index") if isinstance(selection, dict) else None
                )
                if (
                    not isinstance(selection, dict)
                    or not isinstance(selected, str) or not selected
                    or type(selected_index) is not int or selected_index < 0
                ):
                    raise ValueError(f"Invalid saved selection: {batch_name}/{atlas}")
            if selection is not None and not pair.get("skeleton"):
                raise ValueError(f"Invalid saved skeleton: {batch_name}/{atlas}")
            single = batch / atlas / "reports/spine-image-match.json"
            multi = batch / atlas / "reports/spine-multi-match.json"
            report_path = single if single.is_file() else multi
            if not report_path.is_file() and pair.get("status") in {"unsupported", "skipped"}:
                if selection is not None:
                    raise ValueError(f"Invalid saved match report: {batch_name}/{atlas}")
                continue
            report = _read_json(report_path)
            if not isinstance(report, dict) or report.get("archive") != archive:
                raise ValueError(f"Invalid match report: {report_path}")
            if not isinstance(report.get("page"), str) or not report["page"]:
                raise ValueError(f"Invalid match report page: {report_path}")
            if selection is not None:
                selected = selection.get("selected")
                candidates = report.get("candidates", [])
                atlas_names = _read_json(batch / atlas / "manifest/names.json")
                if selected not in {candidate.get("signature") for candidate in candidates}:
                    raise ValueError(f"Invalid saved candidate: {batch_name}/{atlas}")
                if not isinstance(atlas_names, dict) or selected not in atlas_names:
                    raise ValueError(f"Invalid saved manifest: {batch_name}/{atlas}")
            if pair.get("status") == "exact":
                selected = pair.get("selected") or report.get("selected")
                if not selected:
                    raise ValueError(f"Invalid exact candidate: {batch_name}/{atlas}")
            if is_numeric_report(report):
                records.append(CandidateRecord(
                    batch,
                    pair,
                    report_path.name,
                    report,
                    selection,
                    source_rank,
                    names,
                ))
    return records


def group_and_select(
    records: list[CandidateRecord],
) -> dict[str, tuple[str, dict[str, CandidateRecord]]]:
    grouped = {}
    for record in records:
        archive, _, target = SOURCES[record.batch.name]
        atlases = grouped.setdefault(target, (archive, {}))[1]
        atlases.setdefault(record.pair["atlas"], []).append(record)
    return {
        target: (archive, {
            atlas: select_record(atlas_records)
            for atlas, atlas_records in atlases.items()
        })
        for target, (archive, atlases) in grouped.items()
    }


def write_staging_batches(staging_root: Path, winners: dict) -> dict[str, int]:
    counts = {}
    for target, (archive, atlas_records) in winners.items():
        ordered = sorted(
            atlas_records.items(),
            key=lambda item: (int(Path(item[1].report["page"]).stem), item[0]),
        )
        target_root = staging_root / target
        store = OutputStore(target_root)
        pairs = []
        selections = {}
        names = {}
        for atlas, record in ordered:
            pairs.append(record.pair)
            if record.selection is not None:
                selections[atlas] = record.selection
            if record.pair.get("status") == "exact":
                selected = record.pair.get("selected") or record.report["selected"]
                names[selected] = record.names.get(selected, record.report["page"])
            for directory in ("reports", "manifest"):
                source = record.batch / atlas / directory
                if source.is_dir():
                    shutil.copytree(source, target_root / atlas / directory)
        store.write_json("manifest/names.json", names)
        store.write_json("reports/review-progress.json", {
            "archive": archive,
            "selections": selections,
        })
        status_counts = Counter(pair["status"] for pair in pairs)
        eligible = (
            status_counts["exact"] + status_counts["needs_review"]
            + status_counts["unmatched"]
        )
        store.write_json("reports/summary.json", {
            "archive": archive,
            "total_pairs": len(pairs),
            "eligible": eligible,
            "counts": dict(status_counts),
            "exact_rate": status_counts["exact"] / eligible if eligible else 0,
            "pairs": pairs,
        })
        counts[target] = len(pairs)
    return counts


def replace_batches(
    output_root: Path,
    backup_root: Path,
    staging_root: Path,
    counts: dict[str, int],
) -> None:
    backup_root.mkdir(parents=True, exist_ok=True)
    moved = []
    try:
        for target in counts:
            destination = output_root / target
            staged = staging_root / target
            backup = backup_root / target
            existed = destination.exists()
            if existed:
                destination.rename(backup)
            moved.append((destination, staged, backup, existed))
            staged.rename(destination)
    except Exception:
        for destination, staged, backup, existed in reversed(moved):
            if destination.exists():
                destination.rename(staged)
            if existed:
                backup.rename(destination)
        raise


def merge_numeric_batches(output_root: Path, backup_root: Path) -> dict[str, int]:
    records = load_records(output_root)
    winners = group_and_select(records)
    staging_root = output_root / f".{backup_root.name}.staging"
    if staging_root.exists():
        shutil.rmtree(staging_root)
    staging_root.mkdir(parents=True)
    try:
        counts = write_staging_batches(staging_root, winners)
        replace_batches(output_root, backup_root, staging_root, counts)
        return counts
    finally:
        if staging_root.exists():
            shutil.rmtree(staging_root)
