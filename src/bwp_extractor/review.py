from collections import Counter
from datetime import datetime
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

from PIL import Image

from bwp_extractor.alpha import normalize_straight_alpha
from bwp_extractor.output import OutputStore
from bwp_extractor.spine import build_spine_bundle, recovered_label


def _natural_name_key(value: str) -> tuple:
    return tuple(
        (0, int(part)) if part.isdigit() else (1, part.casefold())
        for part in re.split(r"(\d+)", value)
    )


class ReviewSession:
    def __init__(
        self,
        batch: Path,
        resources: Path | None = None,
        viewer: Path | None = None,
        viewer_gui: Path | None = None,
        unpremultiply: bool = True,
    ):
        self.batch = batch
        self.resources = resources
        self.unpremultiply = unpremultiply
        self.viewer = viewer or (
            Path(__file__).resolve().parents[2]
            / ".tools/SpineViewer/SpineViewerCLI.exe"
        )
        self.viewer_gui = viewer_gui or self.viewer.with_name("SpineViewer.exe")
        self.store = OutputStore(batch)
        self.archive = self._load_summary()["archive"]
        self.items = self._load_items()
        self.progress = self._load_progress()
        self.used_candidates, self.saved_atlases = self._load_saved_usage()
        self.filter = "needs_review"
        self.query = ""
        self.index = 0
        self.candidate_index = 0
        if self.progress["selections"]:
            atlas, selection = next(reversed(list(self.progress["selections"].items())))
            restored_index = next(
                (index for index, item in enumerate(self.filtered_items)
                 if item["atlas"] == atlas),
                None,
            )
            if restored_index is not None:
                self.index = restored_index
                self.candidate_index = selection["selected_index"]
        self.used = set()
        self.recovered_labels = {
            item["atlas"]: recovered_label(
                item["atlas"], (item["page"],), self.used, self.archive
            )
            for item in self.items
        }

    def _load_summary(self) -> dict:
        path = self.batch / "reports/summary.json"
        if not path.is_file():
            raise ValueError(f"Batch summary not found: {path}")
        summary = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(summary, dict) or not isinstance(summary.get("archive"), str):
            raise ValueError("Invalid batch summary")
        return summary

    def _load_items(self) -> list[dict]:
        summary = self._load_summary()
        result = []
        for pair in summary["pairs"]:
            atlas = pair["atlas"]
            single_path = self.batch / atlas / "reports/spine-image-match.json"
            multi_path = self.batch / atlas / "reports/spine-multi-match.json"
            if single_path.is_file():
                report = json.loads(single_path.read_text(encoding="utf-8"))
                match_type = "single"
            elif multi_path.is_file():
                report = json.loads(multi_path.read_text(encoding="utf-8"))
                match_type = "multi"
            else:
                report = {"page": atlas, "candidates": []}
                match_type = "single"
            result.append({**pair, **report, "match_type": match_type})
        return result

    def _load_progress(self) -> dict:
        path = self.batch / "reports/review-progress.json"
        if not path.is_file():
            return {"archive": self.archive, "selections": {}}
        progress = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(progress, dict) or not isinstance(progress.get("selections"), dict):
            raise ValueError("Invalid review progress")
        return progress

    def _load_saved_usage(self) -> tuple[set[str], set[str]]:
        batches = {self.batch}
        for pattern in ("spine-batch-*", "spine-multi-match-*"):
            batches.update(self.batch.parent.glob(pattern))
        used = set()
        saved_atlases = set()
        for batch in batches:
            summary_path = batch / "reports/summary.json"
            progress_path = batch / "reports/review-progress.json"
            if not summary_path.is_file() or not progress_path.is_file():
                continue
            summary = json.loads(summary_path.read_text(encoding="utf-8"))
            if summary.get("archive") != self.archive:
                continue
            progress = json.loads(progress_path.read_text(encoding="utf-8"))
            selections = progress.get("selections", {})
            saved_atlases.update(selections)
            used.update(selection["selected"] for selection in selections.values())
        return used, saved_atlases

    @property
    def filtered_items(self) -> list[dict]:
        query = self.query.casefold()
        items = [
            item for item in self.items
            if (
                (self.filter == "saved" and item["atlas"] in self.progress["selections"])
                or (self.filter == "needs_review" and item["status"] == "needs_review"
                    and item["atlas"] not in self.saved_atlases)
                or (self.filter not in {"saved", "needs_review"}
                    and (self.filter == "all" or item["status"] == self.filter))
            )
            and (not query or query in item["atlas"].casefold()
                 or query in item.get("page", "").casefold())
        ]
        items.sort(key=lambda item: (_natural_name_key(item.get("page", "")), item["atlas"]))
        return items

    @property
    def current(self) -> dict:
        items = self.filtered_items
        if not items:
            raise ValueError("No atlas matches the current filter")
        self.index = max(0, min(self.index, len(items) - 1))
        return items[self.index]

    @property
    def visible_candidates(self) -> list[dict]:
        candidates = self.current["candidates"]
        if self.filter != "needs_review":
            return candidates
        return [
            candidate for candidate in candidates
            if candidate["signature"] not in self.used_candidates
        ]

    @property
    def selected_atlas(self) -> str:
        return self.current["atlas"]

    @property
    def selected_candidate(self) -> str:
        candidates = self.visible_candidates
        if not candidates:
            raise ValueError("No candidates for current atlas")
        self.candidate_index = max(0, min(self.candidate_index, len(candidates) - 1))
        return candidates[self.candidate_index]["signature"]

    def restore_candidate(self) -> None:
        if not self.filtered_items:
            self.candidate_index = 0
            return
        selection = self.progress["selections"].get(self.selected_atlas)
        if not selection:
            self.candidate_index = 0
            return
        self.candidate_index = next(
            index for index, candidate in enumerate(self.visible_candidates)
            if candidate["signature"] == selection["selected"]
        )

    def move_atlas(self, delta: int) -> None:
        self.index = max(0, min(self.index + delta, len(self.filtered_items) - 1))
        self.restore_candidate()

    def move_candidate(self, delta: int) -> None:
        if not self.filtered_items:
            self.candidate_index = 0
            return
        count = len(self.visible_candidates)
        self.candidate_index = max(0, min(self.candidate_index + delta, count - 1))

    def set_filter(self, value: str) -> None:
        if value not in {"needs_review", "saved", "exact", "unsupported", "error", "misc", "all"}:
            raise ValueError(f"Invalid filter: {value}")
        self.filter = value
        self.index = 0
        self.restore_candidate()

    def save_selection(self) -> None:
        current = self.current
        if current["status"] == "exact":
            raise ValueError("Algorithm exact mappings cannot be manually saved")
        selected = self.selected_candidate
        atlas = current["atlas"]
        page = current["page"]
        OutputStore(self.batch / atlas).write_json("manifest/names.json", {selected: page})
        self.progress["selections"][atlas] = {
            "page": page,
            "selected": selected,
            "selected_index": self.candidate_index,
            "status": "selected",
            "updated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        }
        self.store.write_json("reports/review-progress.json", self.progress)
        self.used_candidates.add(selected)
        self.saved_atlases.add(atlas)
        self.restore_candidate()

    def next_unreviewed(self) -> None:
        for index, item in enumerate(self.filtered_items):
            if item["atlas"] not in self.progress["selections"]:
                self.index = index
                self.candidate_index = 0
                return

    def _read_resource(self, relative: str) -> Path:
        if self.resources is None:
            raise ValueError("Resources are required for preview or playback")
        root = self.resources.resolve()
        target = root.joinpath(*Path(relative).parts).resolve()
        if root not in target.parents or not target.is_file():
            raise ValueError(f"Invalid resource: {relative}")
        return target

    def _output_path(self, relative: str) -> Path:
        root = self.batch.resolve()
        target = root.joinpath(*Path(relative).parts).resolve()
        if root not in target.parents or not target.is_file():
            raise ValueError(f"Invalid preview resource: {relative}")
        return target

    def _candidate_bundle(self) -> tuple[Path, Path, str]:
        if self.resources is None:
            raise ValueError("Resources are required for preview or playback")
        atlas = self.selected_atlas
        selected = self.selected_candidate
        archive = self.archive
        atlas_path = self._read_resource(f"raw/{archive}/{atlas}.atlas")
        skeleton_path = self._read_resource(f"raw/{archive}/{self.current['skeleton']}.binary")
        image_path = self._read_resource(f"converted/{archive}/{selected}.png")
        if self.unpremultiply:
            image_path, _ = normalize_straight_alpha(
                image_path, self.store, f"normalized/spine/{archive}"
            )
        label = self.recovered_labels[atlas]
        bundle = build_spine_bundle(
            self.store, f"{label}.atlas", atlas_path.read_bytes(), {
                f"{label}.atlas": atlas_path,
                f"{label}.skel": skeleton_path,
                self.current["page"]: image_path,
            },
        )
        if bundle.missing:
            raise ValueError(f"Incomplete Spine bundle: {', '.join(bundle.missing)}")
        paths = [self._output_path(relative) for relative in bundle.files]
        skel = next(path for path in paths if path.suffix == ".skel")
        bundled_atlas = next(path for path in paths if path.suffix == ".atlas")
        return skel, bundled_atlas, label

    def play(self) -> Path:
        try:
            skel, _, _ = self._candidate_bundle()
            if not self.viewer_gui.is_file():
                raise ValueError(f"SpineViewer GUI not found: {self.viewer_gui}")
            subprocess.Popen(
                [str(self.viewer_gui), str(skel)],
                cwd=self.viewer_gui.parent,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return skel
        except Exception as exc:
            self.current["error"] = f"{type(exc).__name__}: {exc}"
            raise

    def preview(self) -> str:
        try:
            skel, bundled_atlas, label = self._candidate_bundle()
            query = subprocess.run(
                [str(self.viewer), "query", str(skel), "--animation"],
                capture_output=True, text=True,
            )
            if query.returncode != 0:
                raise RuntimeError(f"Spine query failed: {query.returncode}")
            names = []
            for line in (query.stdout or "").splitlines():
                value = line.strip()
                if value and "\t" in value and not value.startswith(">") and value != "Name\tDuration":
                    names.append(value.split("\t", 1)[0].strip())
            if not names:
                raise RuntimeError("No animations found")
            animation = "born" if "born" in names else names[0]
            frame = self.store.path(f"reports/previews/{label}.png")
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
                os.replace(temporary_frame, frame)
            return f"reports/previews/{label}.png"
        except Exception as exc:
            self.current["error"] = f"{type(exc).__name__}: {exc}"
            raise

    @property
    def shared_exact(self) -> dict:
        shared = {}
        for item in self.items:
            if item["status"] == "exact":
                shared.setdefault(item["selected"], []).append(item["atlas"])
        return {selected: atlases for selected, atlases in shared.items() if len(atlases) > 1}

    @property
    def frequent_top_candidates(self) -> list[dict]:
        counts = Counter()
        for item in self.items:
            if item.get("candidates"):
                counts[item["candidates"][0]["signature"]] += 1
        return [
            {"signature": signature, "count": count}
            for signature, count in sorted(counts.items(), key=lambda value: (-value[1], value[0]))
        ]

    @property
    def status(self) -> dict:
        counts = Counter(item["status"] for item in self.items)
        return {
            "selected": len(self.progress["selections"]),
            "remaining": sum(item["atlas"] not in self.progress["selections"] for item in self.items),
            "total": len(self.items),
            **{name: counts[name] for name in ("needs_review", "exact", "unsupported", "error", "misc")},
        }
