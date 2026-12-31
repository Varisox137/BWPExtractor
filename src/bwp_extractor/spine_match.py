from dataclasses import asdict, dataclass
import io
import json
from pathlib import Path
import re

from PIL import Image, ImageDraw

from bwp_extractor.output import OutputStore
from bwp_extractor.spine_multi_match import parse_multi_atlas_geometry


@dataclass(frozen=True)
class AtlasGeometry:
    page: str
    page_size: tuple[int, int]
    xy: tuple[int, int]
    size: tuple[int, int]
    orig: tuple[int, int]
    offset: tuple[int, int]
    rotate: bool


@dataclass(frozen=True)
class ImageCandidate:
    signature: str
    path: Path
    bbox: tuple[int, int, int, int]
    score: int
    position_error: int
    size_error: int

    def to_dict(self) -> dict:
        return {
            "signature": self.signature,
            "directory": self.path.parent.name,
            "bbox": self.bbox,
            "score": self.score,
            "position_error": self.position_error,
            "size_error": self.size_error,
        }


def parse_atlas_geometry(data: bytes) -> AtlasGeometry:
    try:
        geometry = parse_multi_atlas_geometry(data)
        if len(geometry.regions) != 1:
            raise ValueError("Unsupported atlas geometry")
        region = geometry.regions[0]
        if region.rotate or region.size != region.orig or region.offset != (0, 0):
            raise ValueError("Unsupported atlas geometry")
    except ValueError as exc:
        if str(exc).startswith("Unsafe atlas page"):
            raise
        raise ValueError("Unsupported atlas geometry") from exc
    return AtlasGeometry(
        geometry.page,
        geometry.page_size,
        region.xy,
        region.size,
        region.orig,
        region.offset,
        region.rotate,
    )


class SpineImageMatcher:
    def __init__(self, extract_root: Path, output: Path):
        self.extract_root = extract_root
        self.store = OutputStore(output)

    def _input_path(self, relative: str) -> Path:
        root = self.extract_root.resolve()
        target = root.joinpath(*Path(relative).parts).resolve()
        if root not in target.parents or not target.is_file():
            raise ValueError(f"Invalid extract resource: {relative}")
        return target

    def _candidate(self, record: dict, geometry: AtlasGeometry) -> ImageCandidate | None:
        path = self._input_path(record["converted_path"])
        with Image.open(path) as image:
            if image.size != geometry.page_size:
                return None
            bbox = image.convert("RGBA").getchannel("A").getbbox()
        if bbox is None:
            return None
        position_error = abs(bbox[0] - geometry.xy[0]) + abs(bbox[1] - geometry.xy[1])
        size_error = (
            abs((bbox[2] - bbox[0]) - geometry.size[0])
            + abs((bbox[3] - bbox[1]) - geometry.size[1])
        )
        return ImageCandidate(
            record["signature"], path, bbox,
            position_error + size_error, position_error, size_error,
        )

    def _write_contact_sheet(self, archive: str, candidates: list[ImageCandidate]) -> None:
        cell_width, cell_height, header_height = 220, 240, 36
        rows = max(1, (min(12, len(candidates)) + 3) // 4)
        sheet = Image.new("RGB", (cell_width * 4, header_height + cell_height * rows), "#eeeeee")
        draw = ImageDraw.Draw(sheet)
        draw.text((12, 12), archive, fill="black")
        if not candidates:
            draw.text((12, header_height + 12), "No candidates", fill="black")
        for index, candidate in enumerate(candidates[:12]):
            x = (index % 4) * cell_width
            y = header_height + (index // 4) * cell_height
            with Image.open(candidate.path) as source:
                image = source.convert("RGBA")
                image.thumbnail((200, 200))
                sheet.paste(image, (x + (cell_width - image.width) // 2, y + 4), image)
            draw.text((x + 8, y + 208), candidate.signature, fill="black")
            draw.text((x + 8, y + 224), f"score={candidate.score}", fill="black")
        buffer = io.BytesIO()
        sheet.save(buffer, "PNG")
        self.store.write_bytes("reports/spine-image-match.png", buffer.getvalue())

    def run(self, atlas_signature: str, select: str | None = None,
            archive: str | None = None) -> dict:
        if not re.fullmatch(r"[0-9A-Fa-f]{8}", atlas_signature):
            raise ValueError(f"Invalid atlas signature: {atlas_signature}")
        if not self.extract_root.is_dir():
            raise ValueError(f"Extract input not found: {self.extract_root}")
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
        geometry = parse_atlas_geometry(self._input_path(atlas_record["raw_path"]).read_bytes())
        archive = atlas_record["archive"]
        candidates = []
        for record in records:
            if (record.get("archive") != archive or record.get("status") != "success"
                    or not record.get("converted_path")):
                continue
            candidate = self._candidate(record, geometry)
            if candidate is not None:
                candidates.append(candidate)
        candidates.sort(key=lambda item: (
            item.score, item.position_error, item.size_error, item.signature,
        ))
        signatures = {candidate.signature for candidate in candidates}
        if select is not None and select not in signatures:
            raise ValueError(f"Unknown candidate: {select}")
        exact = [candidate for candidate in candidates if candidate.score == 0]
        if select is not None:
            selected, status = select, "selected"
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
            "candidates": [candidate.to_dict() for candidate in candidates],
        }
        self.store.write_json("reports/spine-image-match.json", result)
        self._write_contact_sheet(archive, candidates)
        names_path = self.store.path("manifest/names.json")
        if selected is not None:
            self.store.write_json("manifest/names.json", {selected: geometry.page})
        elif names_path.exists():
            names_path.unlink()
        return result
