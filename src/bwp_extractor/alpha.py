from hashlib import sha256
import io
from pathlib import Path

from PIL import Image

from bwp_extractor.output import OutputStore


def is_likely_premultiplied(image: Image.Image) -> bool:
    rgba = image if image.mode == "RGBA" else image.convert("RGBA")
    partial = 0
    within = 0
    near_full = 0
    zero = 0
    black_zero = 0
    alpha_seen = bytearray(256)
    alpha_variety = 0
    ratio_buckets = [0] * 1001
    data = rgba.tobytes()
    for index in range(0, len(data), 4):
        red, green, blue, alpha = data[index:index + 4]
        maximum = max(red, green, blue)
        if alpha == 0:
            zero += 1
            black_zero += maximum == 0
        elif alpha < 255:
            partial += 1
            within += maximum <= alpha
            near_full += maximum * 100 >= alpha * 95
            if not alpha_seen[alpha]:
                alpha_seen[alpha] = 1
                alpha_variety += 1
            ratio_buckets[min(1000, (maximum * 1000 + alpha - 1) // alpha)] += 1
    if (
        partial < 32 or alpha_variety < 16
        or within / partial < 0.99 or near_full / partial < 0.05
    ):
        return False
    median_target = partial // 2 + 1
    cumulative = 0
    median_bucket = 1000
    for bucket, count in enumerate(ratio_buckets):
        cumulative += count
        if cumulative >= median_target:
            median_bucket = bucket
            break
    if median_bucket > 900:
        return False
    return zero == 0 or black_zero / zero >= 0.99


def _neighbors(pixel: int, width: int, height: int):
    x, y = pixel % width, pixel // width
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            if dx == 0 and dy == 0:
                continue
            nx, ny = x + dx, y + dy
            if 0 <= nx < width and 0 <= ny < height:
                yield ny * width + nx


def bleed_transparent_rgb(image: Image.Image, passes: int = 4) -> Image.Image:
    if passes < 0:
        raise ValueError("passes must be non-negative")
    rgba = image if image.mode == "RGBA" else image.convert("RGBA")
    if passes == 0:
        return rgba.copy()
    data = bytearray(rgba.tobytes())
    width, height = rgba.size
    count = width * height
    state = bytearray(count)
    for pixel in range(count):
        if data[pixel * 4 + 3]:
            state[pixel] = 1
    frontier = []
    for pixel in range(count):
        if state[pixel] != 1:
            continue
        for neighbor in _neighbors(pixel, width, height):
            if state[neighbor] == 0:
                state[neighbor] = 2
                frontier.append(neighbor)
    for _ in range(passes):
        if not frontier:
            break
        next_frontier = []
        for pixel in frontier:
            red = green = blue = known = 0
            for neighbor in _neighbors(pixel, width, height):
                if state[neighbor] == 1:
                    offset = neighbor * 4
                    red += data[offset]
                    green += data[offset + 1]
                    blue += data[offset + 2]
                    known += 1
            if known:
                offset = pixel * 4
                data[offset] = red // known
                data[offset + 1] = green // known
                data[offset + 2] = blue // known
            for neighbor in _neighbors(pixel, width, height):
                if state[neighbor] == 0:
                    state[neighbor] = 2
                    next_frontier.append(neighbor)
        for pixel in frontier:
            state[pixel] = 1
        frontier = next_frontier
    return Image.frombytes("RGBA", rgba.size, bytes(data))


def unpremultiply(image: Image.Image) -> Image.Image:
    rgba = image if image.mode == "RGBA" else image.convert("RGBA")
    data = bytearray(rgba.tobytes())
    for index in range(0, len(data), 4):
        alpha = data[index + 3]
        if alpha == 0:
            data[index:index + 3] = b"\0\0\0"
            continue
        for channel in range(3):
            offset = index + channel
            data[offset] = min(255, (data[offset] * 255 + alpha // 2) // alpha)
    return Image.frombytes("RGBA", rgba.size, bytes(data))


def premultiply(image: Image.Image) -> Image.Image:
    rgba = image if image.mode == "RGBA" else image.convert("RGBA")
    data = bytearray(rgba.tobytes())
    for index in range(0, len(data), 4):
        alpha = data[index + 3]
        for channel in range(3):
            offset = index + channel
            data[offset] = (data[offset] * alpha + 127) // 255
    return Image.frombytes("RGBA", rgba.size, bytes(data))


def fill_low_alpha_from_lower_level(
    image: Image.Image,
    factor: int = 2,
    alpha_threshold: int = 128,
) -> Image.Image:
    if factor < 2:
        raise ValueError("factor must be at least 2")
    if not 0 <= alpha_threshold <= 255:
        raise ValueError("alpha_threshold must be between 0 and 255")
    rgba = image if image.mode == "RGBA" else image.convert("RGBA")
    small_size = (max(1, rgba.width // factor), max(1, rgba.height // factor))
    lower = premultiply(rgba).resize(small_size, Image.Resampling.LANCZOS)
    lower = lower.resize(rgba.size, Image.Resampling.LANCZOS)
    lower = unpremultiply(lower).tobytes()
    data = bytearray(rgba.tobytes())
    for index in range(0, len(data), 4):
        if data[index + 3] < alpha_threshold and lower[index + 3] > 0:
            data[index:index + 3] = lower[index:index + 3]
    return Image.frombytes("RGBA", rgba.size, bytes(data))


def normalize_straight_alpha(
    source: Path,
    store: OutputStore,
    cache_prefix: str,
) -> tuple[Path, bool]:
    source_bytes = source.read_bytes()
    digest = sha256(source_bytes).hexdigest()
    relative = f"{cache_prefix}/{digest}.straight-bleed4-mip2-v4.png"
    target = store.path(relative)
    if target.is_file():
        try:
            with Image.open(target) as cached:
                cached.verify()
        except (OSError, SyntaxError):
            target.unlink()
        else:
            return target, True
    with Image.open(io.BytesIO(source_bytes)) as image:
        rgba = image.convert("RGBA")
    if not is_likely_premultiplied(rgba):
        return source, False
    converted = fill_low_alpha_from_lower_level(bleed_transparent_rgb(unpremultiply(rgba)))
    buffer = io.BytesIO()
    converted.save(buffer, "PNG")
    store.write_bytes(relative, buffer.getvalue())
    return target, True
