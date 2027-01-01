from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path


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
