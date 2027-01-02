from collections.abc import Callable
from dataclasses import dataclass
import json
import math
from pathlib import Path
import xml.etree.ElementTree as ET

from PIL import Image, ImageDraw

from bwp_extractor.texture_packer import (
    parse_texture_atlas,
    parse_xml_bytes,
    render_packed_frame,
)


CATEGORIES = (
    "invocations",
    "orb",
    "assault_boosts",
    "player_frames",
    "turn_start",
    "battle_themes",
    "cardbacks",
)


@dataclass(frozen=True)
class Sample:
    category: str
    name: str
    metadata: str
    texture: str
    loop: bool


SAMPLES = (
    Sample(
        "orb",
        "friends_battle_fire_partical_02",
        "1b3bd23c.text",
        "f353c292.png",
        True,
    ),
    Sample(
        "turn_start",
        "common_roundlight_hilai_1",
        "84a83a27.text",
        "9af0d477.png",
        False,
    ),
)


def classify_resource(name: str) -> str | None:
    normalized = name.lower().replace("\\", "/")
    stem = Path(normalized).stem
    if stem == "friends_battle_fire_partical_02":
        return "orb"
    if "combat/bg_lingzhou" in normalized:
        return "invocations"
    if "bg_cardbuff" in normalized:
        return "assault_boosts"
    if "touxiangkuang" in normalized or "frame_head" in normalized:
        return "player_frames"
    if "common_roundlight" in normalized:
        return "turn_start"
    if "cardback" in normalized or "card_back" in normalized:
        return "cardbacks"
    if normalized.startswith("battle/") or "/battle/" in normalized:
        return "battle_themes"
    return None


def _read_texture_name(data: bytes) -> str:
    root = parse_xml_bytes(data)
    for dictionary in root.iter("dict"):
        children = iter(dictionary)
        for key, value in zip(children, children):
            if (
                key.tag == "key"
                and key.text == "textureFileName"
                and value.tag == "string"
            ):
                return value.text or ""
    return ""


def build_battle_index(gui_root: Path, exported: set[str]) -> dict:
    index = {category: [] for category in CATEGORIES}
    archive = gui_root / "raw/gui.npk"
    for metadata_path in sorted(archive.glob("*.text")):
        data = metadata_path.read_bytes()
        try:
            atlas = parse_texture_atlas(data)
        except ET.ParseError:
            continue
        except (ValueError, KeyError, TypeError, AttributeError):
            texture_name = _read_texture_name(data)
            frame_count = 0
            notes = ["invalid_metadata"]
        else:
            texture_name = atlas.texture_name
            frame_count = len(atlas.frames)
            notes = []
        classification_name = texture_name or metadata_path.name
        category = classify_resource(classification_name)
        candidates = []
        if category is not None:
            candidates.append((classification_name, category, frame_count, notes))
        elif not notes:
            for frame in atlas.frames:
                frame_category = classify_resource(frame.name)
                if frame_category is not None:
                    candidates.append(
                        (frame.name, frame_category, 1, ["texture_unconfirmed"])
                    )
        for (
            candidate_name,
            candidate_category,
            candidate_frames,
            candidate_notes,
        ) in candidates:
            name = Path(candidate_name.replace("\\", "/")).stem
            is_exported = not candidate_notes and name in exported
            if not candidate_notes and not is_exported:
                candidate_notes = ["texture_unconfirmed"]
            index[candidate_category].append(
                {
                    "name": name,
                    "category": candidate_category,
                    "source_archive": "gui.npk",
                    "source_entry": metadata_path.stem,
                    "metadata_path": metadata_path.name,
                    "texture_references": [texture_name] if texture_name else [],
                    "frame_count": candidate_frames,
                    "status": "exported" if is_exported else "unresolved",
                    "notes": candidate_notes,
                }
            )
    return index


def write_contact_sheet(results: list[dict], destination: Path) -> None:
    padding = 8
    label_width = 280
    tile_width = 120
    tile_height = 120
    row_height = 152
    frame_total = max(
        (len(result["frame_paths"]) for result in results), default=0
    )
    width = label_width + padding + max(1, frame_total) * (tile_width + padding)
    height = padding + max(1, len(results)) * row_height
    contact_sheet = Image.new("RGB", (width, height), (24, 24, 24))
    draw = ImageDraw.Draw(contact_sheet)

    for row, result in enumerate(results):
        row_y = padding + row * row_height
        label = (
            f"{result['name']}\n{result['category']}\n"
            f"frames={result['frame_count']} fps={result['fps']} "
            f"loop={result['loop']}"
        )
        draw.multiline_text((padding, row_y + padding), label, fill="white", spacing=4)
        for column, frame_path in enumerate(result["frame_paths"]):
            with Image.open(frame_path) as source:
                frame = source.convert("RGBA")
            frame.thumbnail((tile_width, tile_height))
            x = label_width + padding + column * (tile_width + padding)
            y = row_y + padding + (tile_height - frame.height) // 2
            contact_sheet.paste(frame, (x, y), frame)

    destination.parent.mkdir(parents=True, exist_ok=True)
    contact_sheet.save(destination)


def export_sample(
    sample: Sample,
    gui_root: Path,
    output_root: Path,
    run_ffmpeg: Callable[[list[str]], None],
    fps: int = 24,
) -> dict:
    archive = gui_root / "raw/gui.npk"
    atlas = parse_texture_atlas((archive / sample.metadata).read_bytes())
    with Image.open(archive / sample.texture) as image:
        texture = image.convert("RGBA")
    rendered = [render_packed_frame(texture, frame) for frame in atlas.frames]

    frame_width, frame_height = rendered[0].size
    if any(frame.size != (frame_width, frame_height) for frame in rendered):
        raise ValueError("All frames must have the same spriteSourceSize")

    asset_dir = output_root / sample.category / sample.name
    frames_dir = asset_dir / "frames"
    frames_dir.mkdir(parents=True, exist_ok=True)
    frame_count = len(rendered)
    columns = math.ceil(math.sqrt(frame_count))
    rows = math.ceil(frame_count / columns)
    sheet = Image.new(
        "RGBA", (frame_width * columns, frame_height * rows), (0, 0, 0, 0)
    )

    frame_entries = []
    frame_paths = []
    for index, (packed_frame, image) in enumerate(zip(atlas.frames, rendered)):
        filename = f"{Path(packed_frame.name).stem}.png"
        frame_path = frames_dir / filename
        image.save(frame_path)
        frame_paths.append(str(frame_path))
        tile_x = (index % columns) * frame_width
        tile_y = (index // columns) * frame_height
        sheet.paste(image, (tile_x, tile_y))
        frame_entries.append(
            {
                "file": f"frames/{filename}",
                "duration_ms": round(1000 / fps),
                "page": 0,
                "rect": [tile_x, tile_y, frame_width, frame_height],
            }
        )
    sheet.save(asset_dir / "sheet.png")

    concat_path = asset_dir / "frames.txt"
    concat_lines = ["ffconcat version 1.0"]
    for entry in frame_entries:
        concat_lines.extend(
            [f"file '{entry['file']}'", f"duration {1 / fps}"]
        )
    concat_lines.append(f"file '{frame_entries[-1]['file']}'")
    concat_path.write_text("\n".join(concat_lines) + "\n", encoding="utf-8")

    preview_path = asset_dir / "preview.webm"
    asset = {
        "schema_version": 1,
        "name": sample.name,
        "category": sample.category,
        "animated": True,
        "fps": fps,
        "loop": sample.loop,
        "canvas_size": [frame_width, frame_height],
        "frame_count": frame_count,
        "image": "sheet.png",
        "frame_width": frame_width,
        "frame_height": frame_height,
        "columns": columns,
        "pages": [
            {
                "page": 0,
                "file": "sheet.png",
                "frames": list(range(frame_count)),
            }
        ],
        "frames": frame_entries,
        "preview": "preview.webm",
        "source": {
            "archive": "gui.npk",
            "metadata": sample.metadata,
            "texture": sample.texture,
        },
    }
    asset_path = asset_dir / "asset.json"
    asset_path.write_text(
        json.dumps(asset, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    command = [
        "ffmpeg",
        "-y",
        "-f",
        "concat",
        "-safe",
        "0",
        "-i",
        str(concat_path),
        "-r",
        str(fps),
        "-frames:v",
        str(frame_count),
        "-c:v",
        "libvpx-vp9",
        "-pix_fmt",
        "yuva420p",
        "-crf",
        "4",
        "-b:v",
        "0",
        str(preview_path),
    ]
    try:
        run_ffmpeg(command)
    except Exception as exc:
        asset_path.unlink(missing_ok=True)
        preview_path.unlink(missing_ok=True)
        raise RuntimeError(
            f"ffmpeg failed for {sample.category}/{sample.name}"
        ) from exc
    finally:
        concat_path.unlink(missing_ok=True)

    return {
        "status": "exported",
        "category": sample.category,
        "name": sample.name,
        "frame_count": frame_count,
        "frame_paths": frame_paths,
        "fps": fps,
        "loop": sample.loop,
    }
