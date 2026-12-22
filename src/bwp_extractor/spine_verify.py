from collections import Counter
import io
import json
from pathlib import Path
import subprocess

from PIL import Image, ImageDraw

from bwp_extractor.output import OutputStore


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
        if not isinstance(summary, dict) or not isinstance(summary.get("archive"), str):
            raise ValueError("Invalid batch summary")
        pairs = summary.get("pairs")
        if not isinstance(pairs, list):
            raise ValueError("Invalid batch pairs")
        exact = [pair for pair in pairs if pair.get("status") == "exact"]
        if not exact:
            raise ValueError("No exact resources found")
        summary["exact"] = exact
        return summary

    def _animations(self) -> dict:
        path = self.output / "manifest/animations.jsonl"
        if not path.is_file():
            raise ValueError(f"Animation manifest not found: {path}")
        result = {}
        for line in path.read_text(encoding="utf-8").splitlines():
            record = json.loads(line)
            if isinstance(record, dict) and isinstance(record.get("id"), str):
                result[record["id"]] = record
        return result

    def _resource_path(self, relative: str) -> Path:
        root = self.output.resolve()
        target = root.joinpath(*Path(relative).parts).resolve()
        if root not in target.parents or not target.is_file():
            raise ValueError(f"Invalid animation resource: {relative}")
        return target

    def _verify_item(self, pair: dict, animations: dict) -> dict:
        atlas = pair["atlas"]
        selected = pair.get("selected")
        try:
            record = animations.get(atlas)
            if record is None or record.get("status") != "complete" or record.get("missing"):
                raise ValueError("Animation is incomplete")
            files = record.get("files")
            if not isinstance(files, list) or not files:
                raise ValueError("Animation files are missing")
            paths = [self._resource_path(relative) for relative in files]
            skel = next(path for path in paths if path.suffix == ".skel")
            atlas_path = next(path for path in paths if path.suffix == ".atlas")
            query = subprocess.run(
                [str(self.viewer), "query", str(skel), "--animation"],
                capture_output=True, text=True,
            )
            if query.returncode != 0:
                raise RuntimeError(f"Spine query failed: {query.returncode}")
            names = []
            for line in query.stdout.splitlines():
                value = line.strip()
                if not value or value.startswith(">") or value == "Name\tDuration":
                    continue
                names.append(value.split("\t", 1)[0].strip())
            if not names:
                raise RuntimeError("No Spine animations found")
            animation = "born" if "born" in names else names[0]
            frame = self.store.path(f"frames/{atlas}.png")
            frame.parent.mkdir(parents=True, exist_ok=True)
            exported = subprocess.run([
                str(self.viewer), "export", str(skel), "--atlas", str(atlas_path),
                "-f", "Png", "-o", str(frame), "-a", animation,
                "--time", "0", "--no-progress",
            ])
            if exported.returncode != 0:
                raise RuntimeError(f"Spine export failed: {exported.returncode}")
            with Image.open(frame) as image:
                image.verify()
            with Image.open(frame) as image:
                if not image.width or not image.height:
                    raise ValueError("Empty rendered image")
                if image.convert("RGBA").getchannel("A").getbbox() is None:
                    raise ValueError("Rendered image is fully transparent")
            return {
                "atlas": atlas, "selected": selected, "status": "exported",
                "animation": animation, "frame": f"frames/{atlas}.png", "error": None,
            }
        except Exception as exc:
            return {
                "atlas": atlas, "selected": selected, "status": "error",
                "animation": None, "frame": None,
                "error": f"{type(exc).__name__}: {exc}",
            }

    def _frequent_candidates(self, pairs: list[dict]) -> list[dict]:
        counts = Counter()
        for pair in pairs:
            path = self.batch / pair["atlas"] / "reports/spine-image-match.json"
            if not path.is_file():
                continue
            report = json.loads(path.read_text(encoding="utf-8"))
            candidates = report.get("candidates")
            if isinstance(candidates, list) and candidates:
                counts[candidates[0]["signature"]] += 1
        return [
            {"signature": signature, "count": count}
            for signature, count in sorted(counts.items(), key=lambda item: (-item[1], item[0]))
        ]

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
        exact = batch_summary["exact"]
        extracted = subprocess.run([
            "uv", "run", "bwp-extractor", "extract", str(self.npk),
            "--output", str(self.output), "--names", str(self.batch / "manifest/names.json"),
        ])
        if extracted.returncode != 0:
            items = [{
                "atlas": pair["atlas"], "selected": pair.get("selected"),
                "status": "error", "animation": None, "frame": None,
                "error": f"Extract failed: {extracted.returncode}",
            } for pair in exact]
        else:
            try:
                animations = self._animations()
            except Exception as exc:
                items = [{
                    "atlas": pair["atlas"], "selected": pair.get("selected"),
                    "status": "error", "animation": None, "frame": None,
                    "error": f"{type(exc).__name__}: {exc}",
                } for pair in exact]
            else:
                items = [self._verify_item(pair, animations) for pair in exact]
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
        }
        self.store.write_json("reports/verify.json", result)
        self._write_contact_sheet(archive, items)
        return result
