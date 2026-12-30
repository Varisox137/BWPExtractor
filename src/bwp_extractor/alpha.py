from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import io
from pathlib import Path
from threading import Lock

from PIL import Image, ImageChops, ImageMath

from bwp_extractor.output import OutputStore


_EXECUTOR = None
_EXECUTOR_LOCK = Lock()


def _executor():
    global _EXECUTOR
    if _EXECUTOR is None:
        with _EXECUTOR_LOCK:
            if _EXECUTOR is None:
                _EXECUTOR = ThreadPoolExecutor(max_workers=4)
    return _EXECUTOR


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
    pixel_step = 8 if rgba.width * rgba.height > 256 * 256 else 1
    for y in range(rgba.height):
        row_start = y * rgba.width * 4
        for index in range(row_start + (y % pixel_step) * 4, row_start + rgba.width * 4, pixel_step * 4):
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
        or within / partial < 0.99 or near_full / partial < 0.01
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


def _neighbor_sum(image: Image.Image) -> Image.Image:
    width, height = image.size
    padded = Image.new(image.mode, (width + 2, height + 2), 0)
    padded.paste(image, (1, 1))
    offsets = [
        ImageChops.offset(padded, dx, dy)
        for dx, dy in (
            (-1, -1), (0, -1), (1, -1),
            (-1, 0), (1, 0),
            (-1, 1), (0, 1), (1, 1),
        )
    ]
    total = ImageMath.unsafe_eval(
        "r1+r2+r3+r4+r5+r6+r7+r8",
        **{f"r{index + 1}": offset for index, offset in enumerate(offsets)},
    )
    return total.crop((1, 1, width + 1, height + 1))


def bleed_transparent_rgb(image: Image.Image, passes: int = 3) -> Image.Image:
    if passes < 0:
        raise ValueError("passes must be non-negative")
    original = image if image.mode == "RGBA" else image.convert("RGBA")
    if passes == 0:
        return original.copy()
    alpha = original.getchannel("A")
    transparent = alpha.point(lambda value: 255 if value == 0 else 0)
    known = alpha.point(lambda value: 31 if value else 0)
    if not transparent.getbbox() or not known.getbbox():
        return original.copy()
    bands = [original.getchannel(name).convert("I") for name in ("R", "G", "B")]
    executor = _executor()
    for _ in range(passes):
        known_binary = known.point(lambda value: 255 if value else 0)
        masked = [Image.composite(band, Image.new("I", band.size, 0), known_binary) for band in bands]
        count, *totals = executor.map(_neighbor_sum, [known, *masked])
        channels = [
            ImageMath.unsafe_eval(
                "convert(r * 31 / (m + (m == 0)), 'L')",
                r=total,
                m=count,
            )
            for total in totals
        ]
        blurred = Image.merge("RGBA", (*channels, alpha))
        expanded = ImageMath.unsafe_eval("convert(m > 0, 'L') * 31", m=count).convert("L")
        frontier = ImageChops.subtract(expanded, known).point(lambda value: 255 if value else 0)
        original = Image.composite(blurred, original, frontier)
        original.putalpha(alpha)
        bands = [original.getchannel(name).convert("I") for name in ("R", "G", "B")]
        known = ImageChops.lighter(known, expanded)
    return original


def unpremultiply(image: Image.Image) -> Image.Image:
    rgba = image if image.mode == "RGBA" else image.convert("RGBA")
    alpha = rgba.getchannel("A")
    bands = []
    for name in ("R", "G", "B"):
        band = rgba.getchannel(name)
        bands.append(ImageMath.unsafe_eval(
            "convert((r * 255 + a / 2) / (a + (a == 0)) * (a > 0), 'L')",
            r=band,
            a=alpha,
        ))
    return Image.merge("RGBA", (*bands, alpha))


def normalize_straight_alpha(
    source: Path,
    store: OutputStore,
    cache_prefix: str,
) -> tuple[Path, bool]:
    source_bytes = source.read_bytes()
    digest = sha256(source_bytes).hexdigest()
    relative = f"{cache_prefix}/{digest}.straight-bleed3-fast-v6.png"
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
    converted = bleed_transparent_rgb(unpremultiply(rgba) if is_likely_premultiplied(rgba) else rgba)
    if converted.tobytes() == rgba.tobytes():
        return source, False
    buffer = io.BytesIO()
    converted.save(buffer, "PNG", compress_level=1)
    store.write_bytes(relative, buffer.getvalue())
    return target, True
