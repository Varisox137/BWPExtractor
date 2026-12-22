from collections import Counter
import json
from pathlib import Path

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

    def run(self) -> dict:
        manifest = self.extract_root / "manifest/entries.jsonl"
        report_path = self.extract_root / "reports/run.json"
        if not manifest.is_file() or not report_path.is_file():
            raise ValueError("Extract manifest or run.json not found")
        records = [json.loads(line) for line in manifest.read_text(encoding="utf-8").splitlines()]
        report = json.loads(report_path.read_text(encoding="utf-8"))
        pairs = report.get("spine_recovery", {}).get("pairs")
        if not isinstance(pairs, list) or not pairs:
            raise ValueError("No Spine pairs found")
        archives = {pair.get("archive") for pair in pairs}
        if len(archives) != 1:
            raise ValueError("Batch input must contain exactly one archive")
        archive = next(iter(archives))
        atlas_records = {}
        for record in records:
            if record.get("kind") == "atlas" and record.get("status") == "success":
                signature = record.get("signature")
                if signature in atlas_records:
                    raise ValueError(f"Duplicate atlas signature: {signature}")
                atlas_records[signature] = record

        counts = Counter({
            "exact": 0, "needs_review": 0, "unmatched": 0,
            "unsupported": 0, "skipped": 0, "error": 0,
        })
        results = []
        mapping = {}
        for pair in pairs:
            signature = pair["atlas"]
            status = None
            selected = None
            error = None
            if pair.get("status") != "unique":
                status, error = "skipped", pair.get("status")
            else:
                record = atlas_records.get(signature)
                if record is None:
                    status, error = "error", "Atlas record not found"
                else:
                    try:
                        parse_atlas_geometry(self._input_path(record["raw_path"]).read_bytes())
                        result = SpineImageMatcher(
                            self.extract_root, self.output / signature,
                        ).run(signature)
                        status = result["status"]
                        selected = result["selected"]
                        if status == "exact":
                            mapping[selected] = result["page"]
                    except (OSError, ValueError) as exc:
                        if str(exc) == "Unsupported atlas geometry":
                            status = "unsupported"
                        else:
                            status, error = "error", str(exc)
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
