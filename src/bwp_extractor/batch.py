import argparse
from collections import Counter
from datetime import datetime
import json
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import sys

from bwp_extractor.media import MediaPipeline
from bwp_extractor.output import OutputStore


ANIMATION_ARCHIVES = {
    "Documents/res/spine.npk": "animation-spine",
    "Documents/res/spine_hero1.npk": "animation-spine-hero1",
    "Documents/res/spine_hero2.npk": "animation-spine-hero2",
    "Documents/res/spine_hero3.npk": "animation-spine-hero3",
    "Documents/res/scenerio.npk": "animation-scenerio",
}
ANIMATION_BASES = {
    "_".join(PurePosixPath(relative).with_suffix("").parts): prefix
    for relative, prefix in ANIMATION_ARCHIVES.items()
}


def output_name(relative: str, started: datetime) -> str:
    base = "_".join(PurePosixPath(relative).with_suffix("").parts)
    prefix = ANIMATION_ARCHIVES.get(relative, base)
    return f"{prefix}_{started:%Y%m%d_%H%M%S}"


def _source_ids(root: Path) -> set[str]:
    result = set()
    for line in (root / "manifest/entries.jsonl").read_text(encoding="utf-8").splitlines():
        record = json.loads(line)
        identity = record.get("cache_identity")
        if identity:
            parsed = json.loads(identity)
            if not isinstance(parsed, list) or not parsed or not isinstance(parsed[0], str) or not parsed[0]:
                raise ValueError("Invalid cache identity")
            result.add(parsed[0])
    return result


def _output_files(root: Path) -> set[str]:
    return {
        path.relative_to(root).as_posix()
        for layer in ("raw", "converted")
        for path in (root / layer).rglob("*") if path.is_file()
    }


def same_extracted_content(old: Path, new: Path) -> bool:
    try:
        new_report = json.loads((new / "reports/run.json").read_text(encoding="utf-8"))
        if new_report.get("archive_issues"):
            return False
        old_ids = _source_ids(old)
        new_ids = _source_ids(new)
        return bool(new_ids) and old_ids == new_ids and _output_files(old) == _output_files(new)
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        return False


def cleanup_duplicates(output_root: Path, current: Path, base: str,
                       errors: list[str] | None = None) -> list[str]:
    if not current.is_dir() or not (current / "reports/run.json").is_file():
        return []
    removed = []
    aliases = {base, ANIMATION_BASES.get(base, base)}
    pattern = re.compile(
        rf"^\.?(?:{'|'.join(re.escape(alias) for alias in sorted(aliases))})"
        rf"_\d{{8}}_\d{{6}}$"
    )
    for candidate in output_root.iterdir():
        if not candidate.is_dir() or candidate.resolve() == current.resolve():
            continue
        if not pattern.fullmatch(candidate.name):
            continue
        if same_extracted_content(candidate, current):
            try:
                shutil.rmtree(candidate)
            except OSError:
                if errors is not None:
                    errors.append(candidate.name)
                continue
            removed.append(candidate.name)
    return sorted(removed)


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(description="Extract all BWP NPK and USM resources")
    result.add_argument("source_root", type=Path)
    result.add_argument("--output", type=Path, required=True)
    result.add_argument("--ffmpeg")
    result.add_argument("--cleanup-duplicates", action="store_true")
    return result


def main(argv=None) -> int:
    args = parser().parse_args(argv)
    source_root = args.source_root
    if not source_root.is_dir():
        print(f"Source directory not found: {source_root}", file=sys.stderr)
        return 1
    output_root = args.output
    store = OutputStore(output_root)
    archives = sorted(source_root.rglob("*.npk"))
    results = []
    for archive in archives:
        started = datetime.now().astimezone()
        relative = archive.relative_to(source_root).as_posix()
        base = "_".join(PurePosixPath(relative).with_suffix("").parts)
        output = output_root / output_name(relative, started)
        completed = None
        error = None
        removed = []
        cleanup_errors = []
        try:
            completed = subprocess.run([
                "uv", "run", "bwp-extractor", "extract", str(archive),
                "--output", str(output),
            ])
            if not output.is_dir():
                raise FileNotFoundError(f"Extraction output missing: {output}")
            if not (output / "converted").is_dir():
                hidden = output.with_name(f".{output.name}")
                if hidden.exists():
                    raise FileExistsError(f"Hidden output already exists: {hidden}")
                output.rename(hidden)
                output = hidden
            if args.cleanup_duplicates:
                removed = cleanup_duplicates(output_root, output, base, cleanup_errors)
        except (OSError, ValueError) as exc:
            error = str(exc)
        results.append({
            "source": relative,
            "output": output.name,
            "returncode": completed.returncode if completed is not None else 1,
            "started_at": started.isoformat(timespec="seconds"),
            "duplicates_removed": removed,
            "cleanup_errors": cleanup_errors,
            "error": error,
        })
    media_started = datetime.now().astimezone()
    media_output = output_root / f"animation-media_{media_started:%Y%m%d_%H%M%S}"
    media_records = MediaPipeline(media_output, args.ffmpeg).run(source_root)
    media_counts = Counter(record.status for record in media_records)
    summary = {
        "total": len(results),
        "succeeded": sum(item["returncode"] == 0 and not item["error"] for item in results),
        "failed": sum(item["returncode"] != 0 or bool(item["error"]) for item in results),
        "archives": results,
        "media": {"output": media_output.name, "status": dict(media_counts)},
    }
    store.write_json("batch-summary.json", summary)
    failed = any(item["returncode"] != 0 or bool(item["error"]) for item in results)
    failed = failed or any(record.status != "complete" for record in media_records)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
