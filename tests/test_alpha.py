from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from PIL import Image

import bwp_extractor.alpha as alpha_module

from bwp_extractor.alpha import (
    bleed_transparent_rgb,
    is_likely_premultiplied,
    normalize_straight_alpha,
    unpremultiply,
)
from bwp_extractor.output import OutputStore


def solid_image(size: tuple[int, int], color: tuple[int, int, int, int]) -> Image.Image:
    return Image.new("RGBA", size, color)


def pma_test_image() -> Image.Image:
    image = Image.new("RGBA", (8, 8))
    alphas = [32, 48, 64, 80, 96, 112, 120, 144, 160, 176, 192, 208, 224, 240, 128, 136]
    pixels = []
    for index in range(64):
        alpha = alphas[index] if index < len(alphas) else 128
        base = (255, 200, 100) if index < 8 else (200, 100, 50)
        pixels.append((*[round(channel * alpha / 255) for channel in base], alpha))
    image.putdata(pixels)
    return image


def test_premultiplied_image_is_detected_and_unpremultiplied():
    image = pma_test_image()

    assert is_likely_premultiplied(image)
    converted = unpremultiply(image)

    assert converted.getpixel((6, 1)) == (199, 100, 50, 128)
    assert converted.getchannel("A").tobytes() == image.getchannel("A").tobytes()


def test_transparent_rgb_bleeds_without_changing_alpha_or_visible_pixels():
    image = Image.new("RGBA", (5, 5), (0, 0, 0, 0))
    image.putpixel((2, 2), (200, 100, 50, 255))
    original_alpha = image.getchannel("A").tobytes()

    one = bleed_transparent_rgb(image, passes=1)
    assert one.getpixel((2, 1)) == pytest.approx((200, 100, 50, 0), abs=6)
    assert one.getpixel((0, 0)) == (0, 0, 0, 0)
    assert one.getpixel((2, 2)) == (200, 100, 50, 255)
    assert one.getchannel("A").tobytes() == original_alpha

    two = bleed_transparent_rgb(image, passes=2)
    assert two.getpixel((2, 0)) == pytest.approx((200, 100, 50, 0), abs=6)
    assert two.getchannel("A").tobytes() == original_alpha


def test_bleed_round_is_synchronous_for_multiple_colors():
    image = Image.new("RGBA", (3, 2), (0, 0, 0, 0))
    for x, color in enumerate(((255, 0, 0), (0, 255, 0), (0, 0, 255))):
        image.putpixel((x, 0), (*color, 255))

    result = bleed_transparent_rgb(image, passes=1)

    assert result.getpixel((0, 1)) == (127, 127, 0, 0)
    assert result.getpixel((1, 1)) == (85, 85, 85, 0)
    assert result.getpixel((2, 1)) == (0, 127, 127, 0)


def test_bleed_default_stops_after_three_pixels():
    image = Image.new("RGBA", (7, 3), (0, 0, 0, 0))
    image.putpixel((0, 1), (200, 100, 50, 255))

    result = bleed_transparent_rgb(image)

    assert result.getpixel((3, 1)) == pytest.approx((200, 100, 50, 0), abs=1)
    assert result.getpixel((4, 1)) == (0, 0, 0, 0)


def test_sparse_saturated_edges_are_accepted_when_other_pma_evidence_is_strong():
    image = pma_test_image()
    for index in range(1, 8):
        alpha = 32 + (index % 16) * 8
        base = (200, 100, 50)
        image.putpixel((index % 8, index // 8), (*[round(channel * alpha / 255) for channel in base], alpha))

    assert is_likely_premultiplied(image)


def test_unpremultiply_clears_nonzero_rgb_when_alpha_is_zero():
    image = Image.new("RGBA", (1, 1), (10, 20, 30, 0))

    assert unpremultiply(image).getpixel((0, 0)) == (0, 0, 0, 0)


def test_bleed_ignores_nonblack_transparent_rgb():
    image = Image.new("RGBA", (2, 2), (0, 0, 0, 0))
    image.putpixel((0, 0), (255, 0, 0, 255))
    image.putpixel((0, 1), (0, 0, 255, 0))

    result = bleed_transparent_rgb(image, passes=1)

    assert result.getpixel((1, 0)) == (255, 0, 0, 0)


def test_large_image_sampling_covers_all_column_phases():
    image = Image.new("RGBA", (300, 300), (0, 0, 0, 0))
    for y in range(300):
        alpha = 32 + (y // 8 % 16) * 8
        base = (255, 200, 100) if (y // 8) % 4 == 0 else (200, 100, 50)
        image.putpixel((1, y), (*[round(channel * alpha / 255) for channel in base], alpha))

    assert is_likely_premultiplied(image)


def test_bleed_without_transparent_pixels_is_noop():
    image = pma_test_image()

    result = bleed_transparent_rgb(image)

    assert result.tobytes() == image.tobytes()


def test_bleed_known_set_is_cumulative_across_rounds():
    image = Image.new("RGBA", (1, 4), (0, 0, 0, 0))
    image.putpixel((0, 0), (255, 0, 0, 255))

    result = bleed_transparent_rgb(image)

    assert [result.getpixel((0, y)) for y in range(4)] == [
        (255, 0, 0, 255), (255, 0, 0, 0), (255, 0, 0, 0), (255, 0, 0, 0),
    ]


def test_bleed_does_not_recompute_existing_visible_colors():
    image = Image.new("RGBA", (3, 1), (0, 0, 0, 0))
    image.putpixel((0, 0), (255, 0, 0, 255))
    image.putpixel((1, 0), (0, 255, 0, 255))

    result = bleed_transparent_rgb(image, passes=1)

    assert result.getpixel((0, 0)) == (255, 0, 0, 255)
    assert result.getpixel((1, 0)) == (0, 255, 0, 255)


def test_bleed_preserves_separated_visible_colors_across_rounds():
    image = Image.new("RGBA", (3, 1), (0, 0, 0, 0))
    image.putpixel((0, 0), (255, 0, 0, 255))
    image.putpixel((2, 0), (0, 255, 0, 255))

    result = bleed_transparent_rgb(image)

    assert result.getpixel((0, 0)) == (255, 0, 0, 255)
    assert result.getpixel((2, 0)) == (0, 255, 0, 255)


def test_normalize_applies_bleed_to_straight_alpha(tmp_path: Path):
    source = tmp_path / "straight.png"
    image = Image.new("RGBA", (3, 1), (0, 0, 0, 0))
    image.putpixel((0, 0), (255, 0, 0, 255))
    image.save(source)
    store = OutputStore(tmp_path / "output")
    original_bytes = source.read_bytes()

    normalized, changed = normalize_straight_alpha(source, store, "normalized/spine/sample.npk")

    assert changed
    assert normalized != source
    with Image.open(normalized) as result:
        assert result.getpixel((1, 0)) == (255, 0, 0, 0)
    assert source.read_bytes() == original_bytes


def test_bright_straight_alpha_is_not_premultiplied():
    image = solid_image((8, 8), (255, 200, 100, 128))

    assert not is_likely_premultiplied(image)


def test_dark_straight_alpha_is_not_misclassified():
    for color in ((200, 180, 160, 200), (160, 140, 120, 200)):
        image = solid_image((8, 8), color)
        assert not is_likely_premultiplied(image)


def test_median_uses_upper_middle_and_rejects_half_full_ratio():
    image = Image.new("RGBA", (8, 8))
    pixels = []
    for index in range(64):
        alpha = 32 + (index % 16) * 8
        red = alpha * 9 // 10 if index < 32 else alpha
        pixels.append((red, 0, 0, alpha))
    image.putdata(pixels)

    assert not is_likely_premultiplied(image)


def test_too_few_partial_alpha_pixels_disable_auto_detection():
    image = solid_image((2, 2), (102, 64, 32, 128))

    assert not is_likely_premultiplied(image)


def test_executor_lazy_initialization_is_thread_safe():
    previous = alpha_module._EXECUTOR
    alpha_module._EXECUTOR = None
    try:
        with ThreadPoolExecutor(max_workers=8) as executor:
            pools = list(executor.map(lambda _: alpha_module._executor(), range(32)))
        assert len({id(pool) for pool in pools}) == 1
        assert alpha_module._executor() is pools[0]
    finally:
        alpha_module._EXECUTOR = previous


def test_normalize_caches_by_source_hash_and_leaves_unchanged_source_uncached(tmp_path: Path):
    source = tmp_path / "source.png"
    pma_test_image().save(source)
    store = OutputStore(tmp_path / "output")

    normalized, changed = normalize_straight_alpha(source, store, "normalized/spine/sample.npk")
    assert changed
    assert normalized != source
    assert normalized.name.endswith(".straight-bleed3-fast-v6.png")
    assert normalized.is_file()
    first_bytes = normalized.read_bytes()
    second, changed_again = normalize_straight_alpha(source, store, "normalized/spine/sample.npk")
    assert changed_again
    assert second == normalized
    assert second.read_bytes() == first_bytes
    normalized.write_bytes(b"corrupt")
    repaired, _ = normalize_straight_alpha(source, store, "normalized/spine/sample.npk")
    assert repaired == normalized
    assert repaired.read_bytes() == first_bytes

    pma_test_image().transpose(Image.Transpose.ROTATE_90).save(source)
    third, _ = normalize_straight_alpha(source, store, "normalized/spine/sample.npk")
    assert third != normalized
    assert third.is_file()

    straight = tmp_path / "straight.png"
    solid_image((8, 8), (255, 200, 100, 128)).save(straight)
    unchanged, changed_straight = normalize_straight_alpha(straight, store, "normalized/spine/sample.npk")
    assert unchanged == straight
    assert not changed_straight
