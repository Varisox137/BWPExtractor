from dataclasses import asdict, dataclass, replace
import io
import json
from pathlib import Path
import re

from PIL import Image, ImageChops, ImageDraw

from bwp_extractor.output import OutputStore
from bwp_extractor.spine import parse_atlas, safe_atlas_page


@dataclass(frozen=True)
class MultiRegionGeometry:
    name: str
    xy: tuple[int, int]
    size: tuple[int, int]
    orig: tuple[int, int]
    offset: tuple[int, int]
    rotate: bool

    @property
    def packed_rect(self) -> tuple[int, int, int, int]:
        width, height = self.size
        if self.rotate:
            width, height = height, width
        return (self.xy[0], self.xy[1], self.xy[0] + width, self.xy[1] + height)


@dataclass(frozen=True)
class MultiAtlasGeometry:
    page: str
    page_size: tuple[int, int]
    regions: tuple[MultiRegionGeometry, ...]


@dataclass(frozen=True)
class MultiImageCandidate:
    signature: str
    path: Path
    missing_regions: int
    matched_regions: int
    region_error: int
    outside_alpha: int
    outside_ratio: float

    @property
    def sort_key(self) -> tuple:
        return (
            self.missing_regions,
            self.outside_alpha,
            self.region_error,
            -self.matched_regions,
            self.signature,
        )

    def to_dict(self) -> dict:
        return {
            "signature": self.signature,
            "directory": self.path.parent.name,
            "missing_regions": self.missing_regions,
            "matched_regions": self.matched_regions,
            "region_error": self.region_error,
            "outside_alpha": self.outside_alpha,
            "outside_ratio": self.outside_ratio,
        }


def _pair(value: str) -> tuple[int, int]:
    first, second = value.split(",", 1)
    return int(first.strip()), int(second.strip())


def parse_multi_atlas_geometry(data: bytes) -> MultiAtlasGeometry:
    error = ValueError("Unsupported multi atlas geometry")
    try:
        text = data.decode("utf-8")
        lines = text.splitlines()
        pages = [
            line for index, line in enumerate(lines[:-1])
            if re.fullmatch(r"[^\r\n:]+\.(?:png|jpg|jpeg)", line)
            and lines[index + 1].startswith("size:")
        ]
        regions = parse_atlas(data).regions
        if len(pages) != 1 or not regions:
            raise error
        page_index = next(
            index for index, line in enumerate(lines[:-1])
            if line == pages[0] and lines[index + 1].startswith("size:")
        )
        page_size = _pair(lines[page_index + 1].split(":", 1)[1])
        parsed = []
        start = page_index + 1
        for name in regions:
            region_index = next(
                index for index in range(start, len(lines) - 1)
                if lines[index] == name
                and lines[index + 1].lstrip().startswith("rotate:")
            )
            attributes = {}
            for line in lines[region_index + 1:]:
                if line and not line[0].isspace():
                    break
                if ":" in line:
                    key, value = line.strip().split(":", 1)
                    attributes[key] = value.strip()
            xy = _pair(attributes["xy"])
            size = _pair(attributes["size"])
            orig = _pair(attributes["orig"])
            offset = _pair(attributes["offset"])
            rotate = attributes["rotate"] != "false"
            region = MultiRegionGeometry(name, xy, size, orig, offset, rotate)
            left, top, right, bottom = region.packed_rect
            if left < 0 or top < 0 or right > page_size[0] or bottom > page_size[1]:
                raise error
            parsed.append(region)
            start = region_index + 1
        return MultiAtlasGeometry(str(safe_atlas_page(pages[0])), page_size, tuple(parsed))
    except (StopIteration, KeyError, ValueError, IndexError) as exc:
        if str(exc).startswith("Unsafe atlas page"):
            raise
        raise error from exc


def score_multi_candidate(
    path: Path,
    geometry: MultiAtlasGeometry,
) -> MultiImageCandidate | None:
    with Image.open(path) as source:
        if source.size != geometry.page_size:
            return None
        alpha = source.convert("RGBA").getchannel("A")
    if alpha.getbbox() is None:
        return None
    expected = Image.new("L", geometry.page_size, 0)
    draw = ImageDraw.Draw(expected)
    missing = 0
    matched = 0
    region_error = 0
    for region in geometry.regions:
        left, top, right, bottom = region.packed_rect
        draw.rectangle((left, top, right - 1, bottom - 1), fill=255)
        bbox = alpha.crop((left, top, right, bottom)).getbbox()
        width, height = right - left, bottom - top
        if bbox is None:
            missing += 1
            region_error += 2 * (width + height)
            continue
        error = (
            abs(bbox[0]) + abs(bbox[1])
            + abs(bbox[2] - width) + abs(bbox[3] - height)
        )
        region_error += error
        matched += error == 0
    outside = ImageChops.multiply(alpha, ImageChops.invert(expected))
    outside_alpha = sum(value * count for value, count in enumerate(outside.histogram()))
    total_alpha = sum(value * count for value, count in enumerate(alpha.histogram()))
    return MultiImageCandidate(
        path.stem,
        path,
        missing,
        matched,
        region_error,
        outside_alpha,
        outside_alpha / total_alpha,
    )


class SpineMultiMatcher:
    def __init__(self, extract_root: Path, output: Path):
        self.extract_root = extract_root
        self.output = output
        self.store = None

    def _input_path(self, relative: str) -> Path:
        root = self.extract_root.resolve()
        target = root.joinpath(*Path(relative).parts).resolve()
        if root not in target.parents or not target.is_file():
            raise ValueError(f"Invalid extract resource: {relative}")
        return target

    def _write_contact_sheet(
        self,
        archive: str,
        geometry: MultiAtlasGeometry,
        candidates: list[MultiImageCandidate],
    ) -> None:
        cell_width, cell_height, header_height = 260, 310, 36
        rows = max(1, (min(12, len(candidates)) + 3) // 4)
        sheet = Image.new("RGB", (cell_width * 4, header_height + cell_height * rows), "#eeeeee")
        draw = ImageDraw.Draw(sheet)
        draw.text((12, 12), f"{archive} · regions={len(geometry.regions)}", fill="black")
        if not candidates:
            draw.text((12, header_height + 12), "No candidates", fill="black")
        for index, candidate in enumerate(candidates[:12]):
            x = (index % 4) * cell_width
            y = header_height + (index // 4) * cell_height
            with Image.open(candidate.path) as source:
                image = source.convert("RGBA")
            overlay = ImageDraw.Draw(image)
            for region in geometry.regions:
                left, top, right, bottom = region.packed_rect
                overlay.rectangle((left, top, right - 1, bottom - 1), outline=(0, 255, 0, 255))
            image.thumbnail((240, 220))
            sheet.paste(image, (x + (cell_width - image.width) // 2, y + 4), image)
            draw.text((x + 8, y + 230), candidate.signature, fill="black")
            draw.text((x + 8, y + 246), f"missing={candidate.missing_regions} · matched={candidate.matched_regions}", fill="black")
            draw.text((x + 8, y + 262), f"region_error={candidate.region_error}", fill="black")
            draw.text((x + 8, y + 278), f"outside={candidate.outside_ratio:.2%}", fill="black")
        buffer = io.BytesIO()
        sheet.save(buffer, "PNG")
        self.store.write_bytes("reports/spine-multi-match.png", buffer.getvalue())

    def run(self, atlas_signature: str, archive: str | None = None) -> dict:
        if not re.fullmatch(r"[0-9A-Fa-f]{8}", atlas_signature):
            raise ValueError(f"Invalid atlas signature: {atlas_signature}")
        self.store = OutputStore(self.output)
        manifest = self.extract_root / "manifest/entries.jsonl"
        if not manifest.is_file():
            raise ValueError(f"Extract manifest not found: {manifest}")
        records = [json.loads(line) for line in manifest.read_text(encoding="utf-8").splitlines()]
        atlases = [
            record for record in records
            if record.get("signature") == atlas_signature
            and (archive is None or record.get("archive") == archive)
            and record.get("kind") == "atlas" and record.get("status") == "success"
        ]
        if not atlases:
            raise ValueError(f"Atlas not found: {atlas_signature}")
        if len(atlases) != 1:
            raise ValueError(f"Atlas is ambiguous: {atlas_signature}")
        atlas_record = atlases[0]
        geometry = parse_multi_atlas_geometry(
            self._input_path(atlas_record["raw_path"]).read_bytes()
        )
        archive = atlas_record["archive"]
        candidates = []
        candidate_errors = []
        for record in records:
            if (record.get("archive") != archive or record.get("status") != "success"
                    or not record.get("converted_path")):
                continue
            try:
                path = self._input_path(record["converted_path"])
                candidate = score_multi_candidate(path, geometry)
            except Exception as exc:
                candidate_errors.append({
                    "signature": record.get("signature"),
                    "error": f"{type(exc).__name__}: {exc}",
                })
                continue
            if candidate is not None:
                candidates.append(replace(candidate, signature=record["signature"]))
        candidates.sort(key=lambda candidate: candidate.sort_key)
        exact = [
            candidate for candidate in candidates
            if candidate.missing_regions == 0
            and candidate.region_error == 0 and candidate.outside_alpha == 0
        ]
        if candidate_errors:
            selected, status = None, "error"
        elif len(exact) == 1:
            selected, status = exact[0].signature, "exact"
        elif candidates:
            selected, status = None, "needs_review"
        else:
            selected, status = None, "unmatched"
        result = {
            "atlas": atlas_signature,
            "archive": archive,
            "page": geometry.page,
            "geometry": asdict(geometry),
            "status": status,
            "selected": selected,
            "exact_candidates": [candidate.signature for candidate in exact],
            "candidate_errors": candidate_errors,
            "candidates": [candidate.to_dict() for candidate in candidates],
        }
        self.store.write_json("reports/spine-multi-match.json", result)
        self._write_contact_sheet(archive, geometry, candidates)
        return result


class SpineMultiBatch:
    def __init__(self, extract_root: Path, output: Path):
        self.extract_root = extract_root
        self.output = output
        self.store = OutputStore(output)

    def _input_path(self, relative: str) -> Path:
        root = self.extract_root.resolve()
        target = root.joinpath(*Path(relative).parts).resolve()
        if root not in target.parents or not target.is_file():
            raise ValueError(f"Invalid extract resource: {relative}")
        return target

    def run(
        self,
        atlases: list[str] | tuple[str, ...] = (),
        limit: int = 20,
        max_regions: int = 20,
    ) -> dict:
        if limit < 0 or max_regions < 0:
            raise ValueError("limit and max_regions must be non-negative")
        manifest = self.extract_root / "manifest/entries.jsonl"
        report_path = self.extract_root / "reports/run.json"
        if not manifest.is_file() or not report_path.is_file():
            raise ValueError("Extract manifest or run.json not found")
        records = [json.loads(line) for line in manifest.read_text(encoding="utf-8").splitlines()]
        report = json.loads(report_path.read_text(encoding="utf-8"))
        pairs = report.get("spine_recovery", {}).get("pairs")
        if not isinstance(pairs, list) or not pairs:
            raise ValueError("No Spine pairs found")
        archive_values = {pair.get("archive") for pair in pairs}
        if len(archive_values) != 1 or not next(iter(archive_values)):
            raise ValueError("Batch input must contain exactly one archive")
        archive = next(iter(archive_values))
        atlas_records = {}
        for record in records:
            if (record.get("archive") == archive and record.get("kind") == "atlas"
                    and record.get("status") == "success"):
                atlas_records.setdefault(record.get("signature"), []).append(record)
        requested = set(atlases)
        known = {pair.get("atlas") for pair in pairs}
        if requested - known:
            raise ValueError(f"Atlas not found in batch: {sorted(requested - known)}")
        counts = {
            "exact": 0, "needs_review": 0, "unmatched": 0,
            "unsupported": 0, "skipped": 0, "error": 0,
        }
        results = []
        processed = 0
        for pair in pairs:
            signature = pair.get("atlas")
            if requested and signature not in requested:
                continue
            status = None
            selected = None
            error = None
            region_count = None
            try:
                if pair.get("status") != "unique":
                    status, error = "skipped", pair.get("status")
                elif not requested and processed >= limit:
                    status, error = "skipped", "batch_limit"
                else:
                    if not isinstance(signature, str) or not re.fullmatch(r"[0-9A-Fa-f]{8}", signature):
                        raise ValueError("Invalid atlas signature")
                    matches = atlas_records.get(signature, [])
                    if not matches:
                        raise ValueError("Atlas record not found")
                    if len(matches) != 1:
                        raise ValueError("Duplicate atlas record")
                    geometry = parse_multi_atlas_geometry(
                        self._input_path(matches[0]["raw_path"]).read_bytes()
                    )
                    region_count = len(geometry.regions)
                    if not requested and max_regions and region_count > max_regions:
                        status, error = "skipped", "region_limit"
                    else:
                        result = SpineMultiMatcher(
                            self.extract_root, self.output / signature,
                        ).run(signature, archive=archive)
                        status = result["status"]
                        selected = result["selected"]
                        if result["candidate_errors"]:
                            error = f"Candidate errors: {len(result['candidate_errors'])}"
                        processed += 1
            except ValueError as exc:
                if str(exc) == "Unsupported multi atlas geometry":
                    status = "unsupported"
                else:
                    status, error = "error", f"{type(exc).__name__}: {exc}"
            except Exception as exc:
                status, error = "error", f"{type(exc).__name__}: {exc}"
            counts[status] += 1
            results.append({
                "atlas": signature,
                "status": status,
                "selected": selected,
                "skeleton": pair.get("skeleton"),
                "regions": region_count,
                "error": error,
            })
        eligible = counts["exact"] + counts["needs_review"] + counts["unmatched"]
        summary = {
            "archive": archive,
            "total_pairs": len(results),
            "eligible": eligible,
            "counts": counts,
            "exact_rate": counts["exact"] / eligible if eligible else 0,
            "pairs": results,
        }
        self.store.write_json("reports/summary.json", summary)
        return summary
