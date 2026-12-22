from collections import Counter
import json
from pathlib import Path
import re

from bwp_extractor.output import OutputStore
from bwp_extractor.spine_match import SpineImageMatcher, parse_atlas_geometry


class SpineMatchBatch:
    def __init__(self, extract_root: Path, output: Path):
        self.extract_root = extract_root
        self.store = OutputStore(output)
        self.output = output

    def _input_path(self, relative: str) -> Path:
        root = self.extract_root.resolve()
        target = root.joinpath(*Path(relative).parts).resolve()
        if root not in target.parents or not target.is_file():
            raise ValueError(f"Invalid extract resource: {relative}")
        return target

    def _clear_atlas_outputs(self, signature: str) -> None:
        for relative in (
            "reports/spine-image-match.json",
            "reports/spine-image-match.png",
            "manifest/names.json",
        ):
            path = self.output / signature / relative
            if path.is_file():
                path.unlink()

    def run(self) -> dict:
        manifest = self.extract_root / "manifest/entries.jsonl"
        report_path = self.extract_root / "reports/run.json"
        if not manifest.is_file() or not report_path.is_file():
            raise ValueError("Extract manifest or run.json not found")
        records = []
        for line in manifest.read_text(encoding="utf-8").splitlines():
            record = json.loads(line)
            if not isinstance(record, dict):
                raise ValueError("Invalid entry record")
            records.append(record)
        report = json.loads(report_path.read_text(encoding="utf-8"))
        if not isinstance(report, dict):
            raise ValueError("Invalid run report")
        recovery = report.get("spine_recovery")
        if not isinstance(recovery, dict):
            raise ValueError("Invalid Spine recovery report")
        pairs = recovery.get("pairs")
        if not isinstance(pairs, list) or not pairs:
            raise ValueError("No Spine pairs found")
        if any(not isinstance(pair, dict) for pair in pairs):
            raise ValueError("Invalid Spine pair")
        for pair in pairs:
            if not isinstance(pair.get("archive"), str) or not pair["archive"]:
                raise ValueError("Invalid pair archive")
        archives = {pair.get("archive") for pair in pairs}
        if len(archives) != 1:
            raise ValueError("Batch input must contain exactly one archive")
        archive = next(iter(archives))
        if not isinstance(archive, str) or not archive:
            raise ValueError("Batch input must contain exactly one archive")
        atlas_records = {}
        for record in records:
            if (record.get("archive") == archive and record.get("kind") == "atlas"
                    and record.get("status") == "success"):
                signature = record.get("signature")
                if not isinstance(signature, str):
                    raise ValueError("Invalid atlas record signature")
                atlas_records.setdefault(signature, []).append(record)

        counts = Counter({
            "exact": 0, "needs_review": 0, "unmatched": 0,
            "unsupported": 0, "skipped": 0, "error": 0,
        })
        results = []
        mapping = {}
        for pair in pairs:
            signature = None
            status = None
            selected = None
            error = None
            try:
                signature = pair["atlas"]
                if not isinstance(signature, str) or not re.fullmatch(r"[0-9A-Fa-f]{8}", signature):
                    raise ValueError("Invalid atlas signature")
                if pair.get("status") != "unique":
                    status, error = "skipped", pair.get("status")
                else:
                    matches = atlas_records.get(signature, [])
                    if not matches:
                        raise ValueError("Atlas record not found")
                    if len(matches) != 1:
                        raise ValueError("Duplicate atlas record")
                    try:
                        parse_atlas_geometry(
                            self._input_path(matches[0]["raw_path"]).read_bytes()
                        )
                    except ValueError as exc:
                        if str(exc) == "Unsupported atlas geometry":
                            status = "unsupported"
                        else:
                            raise
                    else:
                        result = SpineImageMatcher(
                            self.extract_root, self.output / signature,
                        ).run(signature, archive=archive)
                        status = result["status"]
                        selected = result["selected"]
                        if status == "exact":
                            mapping[selected] = result["page"]
                if status in {"unsupported", "skipped"}:
                    self._clear_atlas_outputs(signature)
            except Exception as exc:
                status, error = "error", f"{type(exc).__name__}: {exc}"
            counts[status] += 1
            results.append({
                "atlas": signature,
                "status": status,
                "selected": selected,
                "skeleton": pair.get("skeleton"),
                "error": error,
            })

        eligible = counts["exact"] + counts["needs_review"] + counts["unmatched"]
        summary = {
            "archive": archive,
            "total_pairs": len(pairs),
            "eligible": eligible,
            "counts": dict(counts),
            "exact_rate": counts["exact"] / eligible if eligible else 0,
            "pairs": results,
        }
        self.store.write_json("reports/summary.json", summary)
        names_path = self.store.path("manifest/names.json")
        if not counts["error"]:
            if mapping:
                self.store.write_json("manifest/names.json", mapping)
            elif names_path.exists():
                names_path.unlink()
        return summary
