import argparse
from collections import Counter
import json
from pathlib import Path
import sys

from bwp_extractor.media import MediaPipeline
from bwp_extractor.pipeline import ExtractionPipeline
from bwp_extractor.spine_batch import SpineMatchBatch
from bwp_extractor.spine_match import SpineImageMatcher


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(prog="bwp-extractor")
    sub = result.add_subparsers(dest="command", required=True)
    for name in ("inspect", "extract"):
        command = sub.add_parser(name)
        command.add_argument("input", type=Path)
        command.add_argument("--platform", choices=["android"], default="android")
        if name == "extract":
            command.add_argument("--output", type=Path, required=True)
            command.add_argument("--names", type=Path)
            command.add_argument(
                "--patch", action="append", default=[],
                help="Archive relative name; repeat from low to high priority",
            )
    media = sub.add_parser("media")
    media.add_argument("input", type=Path)
    media.add_argument("--output", type=Path, required=True)
    media.add_argument("--ffmpeg")
    spine_match = sub.add_parser("spine-match")
    spine_match.add_argument("input", type=Path)
    spine_match.add_argument("--atlas", required=True)
    spine_match.add_argument("--output", type=Path, required=True)
    spine_match.add_argument("--select")
    spine_batch = sub.add_parser("spine-match-batch")
    spine_batch.add_argument("input", type=Path)
    spine_batch.add_argument("--output", type=Path, required=True)
    return result


def main(argv=None) -> int:
    args = parser().parse_args(argv)
    if args.command == "inspect":
        records, issues = ExtractionPipeline.inspect(args.input)
        summary = {
            "entries": len(records),
            "status": dict(Counter(r.status.value for r in records)),
            "kinds": dict(Counter(r.kind.value for r in records if r.kind)),
            "archive_issues": issues,
        }
        print(json.dumps(summary, ensure_ascii=False))
        return 1 if issues or any(r.status != "success" for r in records) else 0
    if args.command == "media":
        try:
            records = MediaPipeline(args.output, args.ffmpeg).run(args.input)
        except (OSError, ValueError) as error:
            print(f"media: {error}", file=sys.stderr)
            return 1
        return 1 if any(record.status != "complete" for record in records) else 0
    if args.command == "spine-match":
        try:
            SpineImageMatcher(args.input, args.output).run(args.atlas, args.select)
        except (OSError, ValueError) as error:
            print(f"spine-match: {error}", file=sys.stderr)
            return 1
        return 0
    if args.command == "spine-match-batch":
        try:
            summary = SpineMatchBatch(args.input, args.output).run()
        except (OSError, ValueError) as error:
            print(f"spine-match-batch: {error}", file=sys.stderr)
            return 1
        return 1 if summary["counts"]["error"] else 0
    pipeline = ExtractionPipeline(args.output, args.names, args.patch)
    records = pipeline.run(args.input)
    counts = Counter(r.status.value for r in records)
    pipeline.store.write_json("reports/run.json", {
        "status": dict(counts),
        "kinds": dict(Counter(r.kind.value for r in records if r.kind)),
        "failures": [r.to_dict() for r in records if r.status != "success"],
        "archive_issues": pipeline.issues,
        "patch_issues": pipeline.patch_issues,
        "spine_issues": pipeline.spine_issues,
        "spine_recovery": pipeline.spine_recovery,
        "duplicates": pipeline.duplicates,
        "unresolved": sum(r.name_status == "unresolved" for r in records),
    })
    failed = counts["unsupported"] or counts["corrupt"] or counts["conversion_failed"]
    return 1 if failed or pipeline.issues or pipeline.patch_issues else 0
