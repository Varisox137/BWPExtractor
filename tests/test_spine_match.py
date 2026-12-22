import json
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from bwp_extractor.spine_match import SpineImageMatcher, parse_atlas_geometry


def make_extract(tmp_path, atlas_xy=(2, 2), atlas_size=(4, 5)):
    root = tmp_path / "extract"
    raw = root / "raw/sample.npk"
    raw.mkdir(parents=True)
    x, y = atlas_xy
    w, h = atlas_size
    (raw / "001bc587.atlas").write_text(
        "\n17709.png\nsize: 8,8\nformat: RGBA8888\nfilter: Linear,Linear\n"
        "repeat: none\n17709\n  rotate: false\n"
        f"  xy: {x}, {y}\n  size: {w}, {h}\n  orig: {w}, {h}\n"
        "  offset: 0, 0\n  index: -1\n",
        encoding="utf-8",
    )
    (root / "manifest").mkdir()
    (root / "manifest/entries.jsonl").write_text(json.dumps({
        "archive": "sample.npk", "signature": "001bc587", "status": "success",
        "kind": "atlas", "raw_path": "raw/sample.npk/001bc587.atlas",
        "converted_path": None,
    }) + "\n", encoding="utf-8")
    return root


def make_png(root, signature, size, bbox, archive="sample.npk"):
    path = root / "converted" / archive / f"{signature}.png"
    path.parent.mkdir(parents=True, exist_ok=True)
    image = Image.new("RGBA", size, (0, 0, 0, 0))
    ImageDraw.Draw(image).rectangle(
        (bbox[0], bbox[1], bbox[2] - 1, bbox[3] - 1), fill=(255, 0, 0, 255),
    )
    image.save(path)
    with (root / "manifest/entries.jsonl").open("a", encoding="utf-8") as stream:
        stream.write(json.dumps({
            "archive": archive, "signature": signature, "status": "success",
            "kind": "png", "raw_path": None,
            "converted_path": path.relative_to(root).as_posix(),
        }) + "\n")


def test_unique_exact_geometry_is_auto_selected(tmp_path: Path):
    root = make_extract(tmp_path)
    make_png(root, "aaaaaaaa", size=(8, 8), bbox=(2, 2, 6, 7))
    make_png(root, "bbbbbbbb", size=(8, 8), bbox=(1, 1, 4, 4))
    make_png(root, "cccccccc", size=(16, 16), bbox=(2, 2, 6, 7))

    result = SpineImageMatcher(root, tmp_path / "out").run("001bc587")

    assert result["status"] == "exact"
    assert result["selected"] == "aaaaaaaa"
    assert json.loads((tmp_path / "out/manifest/names.json").read_text()) == {
        "aaaaaaaa": "17709.png",
    }
    assert len(result["candidates"]) == 2
    assert result["candidates"][0]["directory"] == "sample.npk"


def test_near_and_duplicate_exact_matches_require_review(tmp_path: Path):
    root = make_extract(tmp_path)
    make_png(root, "aaaaaaaa", size=(8, 8), bbox=(2, 2, 6, 7))
    make_png(root, "bbbbbbbb", size=(8, 8), bbox=(2, 2, 6, 7))
    make_png(root, "cccccccc", size=(8, 8), bbox=(2, 2, 6, 6))

    result = SpineImageMatcher(root, tmp_path / "out").run("001bc587")

    assert result["status"] == "needs_review"
    assert result["selected"] is None
    assert not (tmp_path / "out/manifest/names.json").exists()
    assert result["candidates"][-1]["signature"] == "cccccccc"
    assert result["candidates"][-1]["score"] == 1
    with Image.open(tmp_path / "out/reports/spine-image-match.png") as image:
        image.verify()


def test_contact_sheet_shows_archive_once_at_top(tmp_path: Path, monkeypatch):
    root = make_extract(tmp_path)
    make_png(root, "cccccccc", size=(8, 8), bbox=(2, 2, 6, 6))
    labels = []
    monkeypatch.setattr(
        ImageDraw.ImageDraw, "text",
        lambda self, xy, text, **kwargs: labels.append(text),
    )

    SpineImageMatcher(root, tmp_path / "out").run("001bc587")

    assert labels[0] == "sample.npk"
    assert labels.count("sample.npk") == 1
    assert "cccccccc" in labels
    assert "sample.npk/cccccccc" not in labels


def test_unmatched_and_other_archive_images_do_not_match(tmp_path: Path):
    root = make_extract(tmp_path)
    make_png(root, "aaaaaaaa", size=(16, 16), bbox=(2, 2, 6, 7))
    make_png(root, "bbbbbbbb", size=(8, 8), bbox=(2, 2, 6, 7), archive="other.npk")

    result = SpineImageMatcher(root, tmp_path / "out").run("001bc587")

    assert result["status"] == "unmatched"
    assert result["candidates"] == []
    assert not (tmp_path / "out/manifest/names.json").exists()


def test_explicit_select_only_accepts_reported_candidate(tmp_path: Path):
    root = make_extract(tmp_path)
    make_png(root, "cccccccc", size=(8, 8), bbox=(2, 2, 6, 6))

    result = SpineImageMatcher(root, tmp_path / "out").run(
        "001bc587", select="cccccccc",
    )

    assert result["status"] == "selected"
    assert result["selected"] == "cccccccc"
    assert json.loads((tmp_path / "out/manifest/names.json").read_text()) == {
        "cccccccc": "17709.png",
    }
    with pytest.raises(ValueError, match="Unknown candidate"):
        SpineImageMatcher(root, tmp_path / "other").run("001bc587", select="deadbeef")


def test_missing_atlas_is_an_error(tmp_path: Path):
    root = make_extract(tmp_path)
    with pytest.raises(ValueError, match="Atlas not found"):
        SpineImageMatcher(root, tmp_path / "out").run("deadbeef")


@pytest.mark.parametrize("mutation", ["pages", "regions", "rotate", "offset", "orig"])
def test_unsupported_atlas_geometry_is_rejected(mutation: str):
    data = (
        "\n17709.png\nsize: 8,8\nformat: RGBA8888\nfilter: Linear,Linear\n"
        "repeat: none\n17709\n  rotate: false\n  xy: 2, 2\n"
        "  size: 4, 5\n  orig: 4, 5\n  offset: 0, 0\n  index: -1\n"
    )
    if mutation == "pages":
        data += "\nother.png\nsize: 8,8\nformat: RGBA8888\nfilter: Linear,Linear\nrepeat: none\n"
    elif mutation == "regions":
        data += "other\n  rotate: false\n  xy: 0, 0\n  size: 1, 1\n  orig: 1, 1\n"
    elif mutation == "rotate":
        data = data.replace("rotate: false", "rotate: true")
    elif mutation == "offset":
        data = data.replace("offset: 0, 0", "offset: 1, 0")
    else:
        data = data.replace("orig: 4, 5", "orig: 6, 7")

    with pytest.raises(ValueError, match="Unsupported atlas geometry"):
        parse_atlas_geometry(data.encode())


@pytest.mark.parametrize("value", ["90", "yes", "True"])
def test_non_false_rotation_is_rejected(value: str):
    data = (
        "\n17709.png\nsize: 8,8\nformat: RGBA8888\nfilter: Linear,Linear\n"
        f"repeat: none\n17709\n  rotate: {value}\n  xy: 2, 2\n"
        "  size: 4, 5\n  orig: 4, 5\n  offset: 0, 0\n"
    )
    with pytest.raises(ValueError, match="Unsupported atlas geometry"):
        parse_atlas_geometry(data.encode())


def test_page_name_may_equal_region_name():
    data = (
        "\npage.png\nsize: 8,8\nformat: RGBA8888\nfilter: Linear,Linear\n"
        "repeat: none\npage.png\n  rotate: false\n  xy: 2, 2\n"
        "  size: 4, 5\n  orig: 4, 5\n  offset: 0, 0\n"
    )
    assert parse_atlas_geometry(data.encode()).page == "page.png"


def test_unsafe_atlas_page_is_rejected():
    data = (
        "\n../outside.png\nsize: 8,8\nformat: RGBA8888\nfilter: Linear,Linear\n"
        "repeat: none\npage\n  rotate: false\n  xy: 2, 2\n"
        "  size: 4, 5\n  orig: 4, 5\n  offset: 0, 0\n"
    )
    with pytest.raises(ValueError, match="Unsafe atlas page"):
        parse_atlas_geometry(data.encode())


def test_unselected_analysis_removes_stale_mapping_but_error_preserves_it(tmp_path: Path):
    root = make_extract(tmp_path)
    make_png(root, "cccccccc", size=(8, 8), bbox=(2, 2, 6, 6))
    output = tmp_path / "out"
    matcher = SpineImageMatcher(root, output)
    matcher.store.write_json("manifest/names.json", {"deadbeef": "old.png"})

    result = matcher.run("001bc587")

    assert result["status"] == "needs_review"
    assert not (output / "manifest/names.json").exists()
    matcher.store.write_json("manifest/names.json", {"deadbeef": "old.png"})
    with pytest.raises(ValueError, match="Unknown candidate"):
        matcher.run("001bc587", select="deadbeef")
    assert (output / "manifest/names.json").is_file()
