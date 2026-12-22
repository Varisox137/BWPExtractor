from collections import Counter
import io
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

from PIL import Image, ImageDraw

from bwp_extractor.output import OutputStore
from bwp_extractor.spine import build_spine_bundle, recovered_label


class SpineVerifier:
    def __init__(self, batch: Path, npk: Path, output: Path,
                 viewer: Path | None = None, reuse: bool = False):
        self.batch = batch
        self.npk = npk
        self.output = output
        self.viewer = viewer or (
            Path(__file__).resolve().parents[2]
            / ".tools/SpineViewer/SpineViewerCLI.exe"
        )
        self.reuse = reuse
        self.store = OutputStore(output)

    def _summary(self) -> dict:
        path = self.batch / "reports/summary.json"
        if not path.is_file():
            raise ValueError(f"Batch summary not found: {path}")
        summary = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(summary, dict) or not summary.get("archive"):
            raise ValueError("Invalid batch summary")
        pairs = summary.get("pairs")
        if not isinstance(pairs, list):
            raise ValueError("Invalid batch pairs")
        exact = []
        seen = set()
        for pair in pairs:
            if not isinstance(pair, dict):
                raise ValueError("Invalid batch pair")
            atlas = pair.get("atlas")
            if not isinstance(atlas, str) or not re.fullmatch(r"[0-9A-Fa-f]{8}", atlas):
                raise ValueError("Invalid atlas signature")
            if atlas in seen:
                raise ValueError(f"Duplicate atlas: {atlas}")
            seen.add(atlas)
            if pair.get("status") != "exact":
                continue
            selected = pair.get("selected")
            skeleton = pair.get("skeleton")
            if not isinstance(selected, str) or not re.fullmatch(r"[0-9A-Fa-f]{8}", selected):
                raise ValueError("Invalid selected signature")
            if not isinstance(skeleton, str) or not skeleton:
                raise ValueError("Invalid skeleton signature")
            report_path = self.batch / atlas / "reports/spine-image-match.json"
            report = json.loads(report_path.read_text(encoding="utf-8"))
            if report.get("selected") != selected or not report.get("page"):
                raise ValueError(f"Invalid names mapping for {atlas}")
            pair["page"] = report["page"]
            exact.append(pair)
        if not exact:
            raise ValueError("No exact resources found")
        summary["exact"] = exact
        return summary

    def _resource_path(self, relative: str) -> Path:
        root = self.output.resolve()
        target = root.joinpath(*Path(relative).parts).resolve()
        if root not in target.parents or not target.is_file():
            raise ValueError(f"Invalid animation resource: {relative}")
        return target

    def _extract_error(self, returncode: int) -> str | None:
        if returncode == 0:
            return None
        try:
            report = json.loads((self.output / "reports/run.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return f"Extract failed: {returncode}"
        failures = report.get("failures")
        if (failures and not report.get("archive_issues") and not report.get("patch_issues")
                and all(isinstance(failure, dict)
                        and failure.get("signature") == "a02fb7d2"
                        and failure.get("status") == "corrupt"
                        for failure in failures)):
            self.warnings.append({
                "archive": self._archive,
                "error": "Known corrupt entry a02fb7d2 skipped",
            })
            return None
        return f"Extract failed: {returncode}"

    def _verify_item(self, pair: dict, used: set[str]) -> dict:
        atlas = pair["atlas"]
        selected = pair.get("selected")
        try:
            archive = self._archive
            atlas_path = self._resource_path(f"raw/{archive}/{atlas}.atlas")
            skeleton_path = self._resource_path(f"raw/{archive}/{pair['skeleton']}.binary")
            image_path = self._resource_path(f"converted/{archive}/{selected}.png")
            stem = recovered_label(atlas, (pair["page"],), used, archive)
            bundle = build_spine_bundle(
                self.store, f"{stem}.atlas", atlas_path.read_bytes(), {
                    f"{stem}.atlas": atlas_path,
                    f"{stem}.skel": skeleton_path,
                    pair["page"]: image_path,
                },
            )
            if bundle.missing:
                raise ValueError(f"Animation is incomplete: {', '.join(bundle.missing)}")
            record = {
                "schema_version": 1,
                "id": stem,
                "type": "spine",
                "status": "complete",
                "files": list(bundle.files),
                "source": {
                    "archive": archive,
                    "atlas": atlas,
                    "skeleton": pair["skeleton"],
                },
                "missing": [],
            }
            paths = [self._resource_path(relative) for relative in record["files"]]
            skel = next(path for path in paths if path.suffix == ".skel")
            bundled_atlas = next(path for path in paths if path.suffix == ".atlas")
            query = subprocess.run(
                [str(self.viewer), "query", str(skel), "--animation"],
                capture_output=True, text=True,
            )
            if query.returncode != 0:
                raise RuntimeError(f"Spine query failed: {query.returncode}")
            names = []
            for line in (query.stdout or "").splitlines():
                value = line.strip()
                if (not value or "\t" not in value or value.startswith(">")
                        or value == "Name\tDuration"):
                    continue
                names.append(value.split("\t", 1)[0].strip())
            if not names:
                raise RuntimeError("No Spine animations found")
            animation = "born" if "born" in names else names[0]
            frame = self.store.path(f"frames/{atlas}.png")
            frame.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=frame.parent) as temporary:
                temporary_frame = Path(temporary) / "frame.png"
                exported = subprocess.run([
                    str(self.viewer), "export", str(skel), "--atlas", str(bundled_atlas),
                    "-f", "Png", "-o", str(temporary_frame), "-a", animation,
                    "--time", "0", "--no-progress",
                ])
                if exported.returncode != 0:
                    raise RuntimeError(f"Spine export failed: {exported.returncode}")
                with Image.open(temporary_frame) as image:
                    image.verify()
                with Image.open(temporary_frame) as image:
                    if not image.width or not image.height:
                        raise ValueError("Empty rendered image")
                    if image.convert("RGBA").getchannel("A").getbbox() is None:
                        raise ValueError("Rendered image is fully transparent")
                os.replace(temporary_frame, frame)
            return {
                "atlas": atlas, "selected": selected, "status": "exported",
                "visual_status": "needs_visual_review",
                "animation": animation, "frame": f"frames/{atlas}.png", "error": None,
                "record": record,
            }
        except Exception as exc:
            return {
                "atlas": atlas, "selected": selected, "status": "error",
                "visual_status": "not_reviewed",
                "animation": None, "frame": None,
                "error": f"{type(exc).__name__}: {exc}",
            }

    def _frequent_candidates(self, pairs: list[dict]) -> list[dict]:
        counts = Counter()
        warnings = []
        for pair in pairs:
            path = self.batch / pair["atlas"] / "reports/spine-image-match.json"
            if not path.is_file():
                continue
            try:
                report = json.loads(path.read_text(encoding="utf-8"))
                candidates = report.get("candidates")
                if isinstance(candidates, list) and candidates:
                    counts[candidates[0]["signature"]] += 1
            except Exception as exc:
                warnings.append({
                    "atlas": pair["atlas"],
                    "error": f"{type(exc).__name__}: {exc}",
                })
        result = [
            {"signature": signature, "count": count}
            for signature, count in sorted(counts.items(), key=lambda item: (-item[1], item[0]))
        ]
        self.warnings.extend(warnings)
        return result

    def _write_contact_sheet(self, archive: str, items: list[dict]) -> None:
        cell_width, cell_height, header = 220, 250, 36
        rows = max(1, (len(items) + 3) // 4)
        sheet = Image.new("RGB", (cell_width * 4, header + cell_height * rows), "#eeeeee")
        draw = ImageDraw.Draw(sheet)
        draw.text((12, 12), archive, fill="black")
        for index, item in enumerate(items):
            x = index % 4 * cell_width
            y = header + index // 4 * cell_height
            if item["frame"]:
                with Image.open(self.store.path(item["frame"])) as source:
                    image = source.convert("RGBA")
                    image.thumbnail((200, 190))
                    sheet.paste(image, (x + (cell_width - image.width) // 2, y + 4), image)
            else:
                draw.text((x + 8, y + 8), "No frame", fill="black")
            draw.text((x + 8, y + 202), item["atlas"], fill="black")
            draw.text((x + 8, y + 220), str(item["selected"]), fill="black")
            draw.text((x + 8, y + 236), item["status"], fill="black")
        buffer = io.BytesIO()
        sheet.save(buffer, "PNG")
        self.store.write_bytes("reports/contact-sheet.png", buffer.getvalue())

    def run(self) -> dict:
        if not self.npk.is_file():
            raise ValueError(f"NPK not found: {self.npk}")
        if not self.viewer.is_file():
            raise ValueError(f"SpineViewer not found: {self.viewer}")
        if self.output.exists() and not self.reuse:
            if not self.output.is_dir() or any(self.output.iterdir()):
                raise ValueError(f"Output directory already exists: {self.output}")
        if not (self.batch / "manifest/names.json").is_file():
            raise ValueError("Batch names mapping not found")
        batch_summary = self._summary()
        archive = batch_summary["archive"]
        if archive != self.npk.name:
            raise ValueError("Batch archive does not match NPK")
        self._archive = archive
        exact = batch_summary["exact"]
        self.warnings = []
        try:
            extracted = subprocess.run([
                "uv", "run", "bwp-extractor", "extract", str(self.npk),
                "--output", str(self.output),
            ])
            extract_error = self._extract_error(extracted.returncode)
        except Exception as exc:
            extract_error = f"{type(exc).__name__}: {exc}"
        if extract_error:
            items = [{
                "atlas": pair["atlas"], "selected": pair.get("selected"),
                "status": "error", "visual_status": "not_reviewed",
                "animation": None, "frame": None,
                "error": extract_error,
            } for pair in exact]
        else:
            used = set()
            items = [self._verify_item(pair, used) for pair in exact]
        records = []
        for item in items:
            record = item.pop("record", None)
            if record is not None:
                records.append(record)
        self.store.write_jsonl("manifest/animations.jsonl", records)
        shared = {}
        for pair in exact:
            shared.setdefault(pair.get("selected"), []).append(pair["atlas"])
        shared_exact = {
            selected: atlases for selected, atlases in shared.items() if len(atlases) > 1
        }
        result = {
            "archive": archive,
            "total": len(exact),
            "exported": sum(item["status"] == "exported" for item in items),
            "error": sum(item["status"] == "error" for item in items),
            "items": items,
            "shared_exact": shared_exact,
            "frequent_top_candidates": self._frequent_candidates(batch_summary["pairs"]),
            "warnings": self.warnings,
        }
        self.store.write_json("reports/verify.json", result)
        self._write_contact_sheet(archive, items)
        return result
