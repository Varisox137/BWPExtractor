from dataclasses import dataclass
import re
import xml.etree.ElementTree as ET

from PIL import Image


_XML_ENCODING = re.compile(
    br"^\s*<\?xml\s+[^?]*\bencoding\s*=\s*(['\"])([^'\"]+)\1",
    re.IGNORECASE,
)


def parse_xml_bytes(data: bytes):
    match = _XML_ENCODING.match(data)
    if match is None:
        return ET.fromstring(data)
    try:
        encoding = match.group(2).decode("ascii")
        utf8_data = data.decode(encoding).encode("utf-8")
    except (LookupError, UnicodeError) as exc:
        raise ET.ParseError("Invalid XML encoding") from exc
    utf8_data = (
        utf8_data[: match.start(2)] + b"UTF-8" + utf8_data[match.end(2) :]
    )
    return ET.fromstring(utf8_data)


@dataclass(frozen=True)
class PackedFrame:
    name: str
    rect: tuple[int, int, int, int]
    rotated: bool
    offset: tuple[float, float]
    size: tuple[int, int]
    source_size: tuple[int, int]


@dataclass(frozen=True)
class TextureAtlas:
    frames: list[PackedFrame]
    texture_name: str
    texture_size: tuple[int, int]


def _convert_xml(element):
    if element.tag == "dict":
        children = iter(element)
        return {
            key.text or "": _convert_xml(value)
            for key, value in zip(children, children)
        }
    if element.tag == "array":
        return [_convert_xml(child) for child in element]
    if element.tag == "real":
        return float(element.text or "0")
    if element.tag == "integer":
        return int(element.text or "0")
    if element.tag == "string":
        return element.text or ""
    if element.tag == "true":
        return True
    if element.tag == "false":
        return False
    raise ValueError(f"Unsupported plist element: {element.tag}")


def _parse_numbers(value, count):
    if not isinstance(value, str):
        raise ValueError("Expected a point or rectangle string")
    numbers = re.findall(r"-?\d+(?:\.\d+)?", value)
    if len(numbers) != count:
        raise ValueError(f"Expected {count} numbers, got {len(numbers)}")
    parsed = []
    for number in numbers:
        parsed_number = float(number)
        parsed.append(int(parsed_number) if parsed_number.is_integer() else parsed_number)
    return tuple(parsed)


def parse_texture_atlas(data: bytes) -> TextureAtlas:
    root = parse_xml_bytes(data)
    dictionary = root.find("dict") if root.tag == "plist" else root
    if dictionary is None or dictionary.tag != "dict":
        raise ValueError("Missing plist dictionary")
    document = _convert_xml(dictionary)

    frame_entries = document.get("frames")
    if not isinstance(frame_entries, dict) or not frame_entries:
        raise ValueError("Missing or empty frames")

    frames = []
    for name, values in frame_entries.items():
        if not name:
            raise ValueError("Missing frame name")
        frames.append(
            PackedFrame(
                name=name,
                rect=_parse_numbers(values["textureRect"], 4),
                rotated=values.get("textureRotated", False),
                offset=_parse_numbers(values["spriteOffset"], 2),
                size=_parse_numbers(values["spriteSize"], 2),
                source_size=_parse_numbers(values["spriteSourceSize"], 2),
            )
        )

    metadata = document.get("metadata", {})
    texture_name = metadata.get("textureFileName", "")
    if not isinstance(texture_name, str) or not texture_name:
        raise ValueError("Missing texture_name")
    texture_size = _parse_numbers(metadata.get("size"), 2)
    if texture_size[0] <= 0 or texture_size[1] <= 0:
        raise ValueError("texture_size must be positive")
    return TextureAtlas(frames, texture_name, texture_size)


def render_packed_frame(texture: Image.Image, frame: PackedFrame) -> Image.Image:
    x, y, width, height = frame.rect
    crop_width, crop_height = (height, width) if frame.rotated else (width, height)
    sprite = texture.crop((x, y, x + crop_width, y + crop_height))
    if frame.rotated:
        sprite = sprite.transpose(Image.Transpose.ROTATE_90)
    if sprite.size != frame.size:
        raise ValueError(f"Packed sprite size mismatch: {frame.name}")
    left = round((frame.source_size[0] - frame.size[0]) / 2 + frame.offset[0])
    top = round((frame.source_size[1] - frame.size[1]) / 2 - frame.offset[1])
    canvas = Image.new("RGBA", frame.source_size, (0, 0, 0, 0))
    canvas.paste(sprite, (left, top))
    return canvas
