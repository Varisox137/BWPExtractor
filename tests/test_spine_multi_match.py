import json
from pathlib import Path
import runpy

import pytest
from PIL import Image, ImageDraw

from bwp_extractor.spine_multi_match import (
    MultiImageCandidate,
    SpineMultiBatch,
    SpineMultiMatcher,
    parse_multi_atlas_geometry,
    score_multi_candidate,
)

multi_main = runpy.run_path("scripts/match_spine_multi.py")["main"]


def make_multi_atlas(*, regions: str | None = None) -> bytes:
    if regions is None:
        regions = (
            "region-a\n"
            "  rotate: false\n"
            "  xy: 0, 0\n"
            "  size: 4, 6\n"
            "  orig: 6, 8\n"
            "  offset: 1, 1\n"
            "  index: -1\n"
            "region-b\n"
            "  rotate: true\n"
            "  xy: 4, 0\n"
            "  size: 5, 3\n"
            "  orig: 5, 3\n"
            "  offset: 0, 0\n"
            "  index: -1\n"
        )
    return (
        "\npage.png\nsize: 8,8\nformat: RGBA8888\nfilter: Linear,Linear\n"
        "repeat: none\n" + regions
    ).encode("utf-8")


def write_geometry_image(path: Path, geometry) -> Path:
    image = Image.new("RGBA", geometry.page_size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    for index, region in enumerate(geometry.regions):
        left, top, right, bottom = region.packed_rect
        draw.rectangle(
            (left, top, right - 1, bottom - 1),
            fill=(40 + index * 80, 80, 160, 255),
        )
    image.save(path)
    return path


def test_parse_multi_atlas_geometry_reads_rotation_and_trim():
    geometry = parse_multi_atlas_geometry(make_multi_atlas())

    assert geometry.page == "page.png"
    assert geometry.page_size == (8, 8)
    assert geometry.regions[0].packed_rect == (0, 0, 4, 6)
    assert geometry.regions[0].orig == (6, 8)
    assert geometry.regions[0].offset == (1, 1)
    assert geometry.regions[1].packed_rect == (4, 0, 7, 5)
    assert geometry.regions[1].rotate is True


def test_single_region_atlas_uses_multi_candidate_scoring(tmp_path: Path):
    geometry = parse_multi_atlas_geometry(make_multi_atlas(
        regions="only\n  rotate: false\n  xy: 2, 2\n  size: 4, 4\n  orig: 4, 4\n  offset: 0, 0\n"
    ))

    assert geometry.page_size == (8, 8)
    assert len(geometry.regions) == 1
    assert geometry.regions[0].packed_rect == (2, 2, 6, 6)
    result = score_multi_candidate(write_geometry_image(tmp_path / "single.png", geometry), geometry)
    assert result.missing_regions == 0
    assert result.matched_regions == 1
    assert result.region_error == 0
    assert result.outside_alpha == 0


def test_score_multi_candidate_uses_packed_rotation_and_outside_alpha(tmp_path: Path):
    geometry = parse_multi_atlas_geometry(make_multi_atlas())
    correct = write_geometry_image(tmp_path / "correct.png", geometry)

    result = score_multi_candidate(correct, geometry)

    assert result.region_error == 0
    assert result.missing_regions == 0
    assert result.matched_regions == 2
    assert result.outside_alpha == 0
    assert result.outside_ratio == 0

    with Image.open(correct) as source:
        image = source.convert("RGBA")
        image.putpixel((7, 0), (255, 255, 255, 255))
        image.save(tmp_path / "outside.png")
    polluted = score_multi_candidate(tmp_path / "outside.png", geometry)
    assert polluted.outside_alpha == 255
    assert polluted.outside_ratio > 0


def test_score_multi_candidate_counts_missing_regions(tmp_path: Path):
    geometry = parse_multi_atlas_geometry(make_multi_atlas())
    image = Image.new("RGBA", geometry.page_size, (0, 0, 0, 0))
    ImageDraw.Draw(image).rectangle((0, 0, 3, 5), fill=(255, 255, 255, 255))
    path = tmp_path / "missing.png"
    image.save(path)

    result = score_multi_candidate(path, geometry)

    assert result.missing_regions == 1
    assert result.matched_regions == 1


def test_score_multi_candidate_rejects_wrong_page_size(tmp_path: Path):
    geometry = parse_multi_atlas_geometry(make_multi_atlas())
    path = tmp_path / "wrong-size.png"
    Image.new("RGBA", (4, 4), (255, 255, 255, 255)).save(path)

    assert score_multi_candidate(path, geometry) is None


@pytest.mark.parametrize("regions", [
    "",
    "a\n  rotate: false\n  size: 4, 4\n  orig: 4, 4\n  offset: 0, 0\n"
    "b\n  rotate: false\n  xy: 4, 0\n  size: 4, 4\n  orig: 4, 4\n  offset: 0, 0\n",
])
def test_parse_multi_atlas_geometry_rejects_unsupported(regions: str):
    with pytest.raises(ValueError, match="Unsupported multi atlas geometry"):
        parse_multi_atlas_geometry(make_multi_atlas(regions=regions))



def make_multi_extract(tmp_path: Path):
    extract = tmp_path / "extract"
    raw = extract / "raw/sample.npk"
    converted = extract / "converted/sample.npk"
    raw.mkdir(parents=True)
    converted.mkdir(parents=True)
    atlas_data = make_multi_atlas()
    (raw / "aaaaaaaa.atlas").write_bytes(atlas_data)
    (raw / "bbbbbbbb.atlas").write_bytes(make_multi_atlas(
        regions="only\n  rotate: false\n  xy: 0, 0\n  size: 4, 4\n  orig: 4, 4\n  offset: 0, 0\n"
    ))
    geometry = parse_multi_atlas_geometry(atlas_data)
    write_geometry_image(converted / "cccccccc.png", geometry)
    with Image.open(converted / "cccccccc.png") as source:
        image = source.convert("RGBA")
        image.putpixel((7, 0), (255, 255, 255, 255))
        image.save(converted / "dddddddd.png")
    Image.new("RGBA", (4, 4), (255, 255, 255, 255)).save(converted / "eeeeeeee.png")
    records = [
        {"signature": "aaaaaaaa", "kind": "atlas", "status": "success",
         "archive": "sample.npk", "raw_path": "raw/sample.npk/aaaaaaaa.atlas"},
        {"signature": "bbbbbbbb", "kind": "atlas", "status": "success",
         "archive": "sample.npk", "raw_path": "raw/sample.npk/bbbbbbbb.atlas"},
        {"signature": "cccccccc", "kind": "texture", "status": "success",
         "archive": "sample.npk", "converted_path": "converted/sample.npk/cccccccc.png"},
        {"signature": "dddddddd", "kind": "texture", "status": "success",
         "archive": "sample.npk", "converted_path": "converted/sample.npk/dddddddd.png"},
        {"signature": "eeeeeeee", "kind": "texture", "status": "success",
         "archive": "sample.npk", "converted_path": "converted/sample.npk/eeeeeeee.png"},
    ]
    manifest = extract / "manifest/entries.jsonl"
    manifest.parent.mkdir(parents=True)
    manifest.write_text("\n".join(json.dumps(record) for record in records) + "\n", encoding="utf-8")
    report = extract / "reports/run.json"
    report.parent.mkdir(parents=True)
    report.write_text(json.dumps({"spine_recovery": {"pairs": [
        {"atlas": "aaaaaaaa", "skeleton": "skel", "status": "unique", "archive": "sample.npk"},
        {"atlas": "bbbbbbbb", "skeleton": "skel", "status": "unique", "archive": "sample.npk"},
        {"atlas": "ffffffff", "skeleton": "skel", "status": "unique", "archive": "sample.npk"},
        {"atlas": "00000000", "skeleton": "skel", "status": "ambiguous", "archive": "sample.npk"},
    ]}}), encoding="utf-8")
    return extract


def test_multi_matcher_writes_unique_exact_without_names(tmp_path: Path):
    extract = make_multi_extract(tmp_path)
    output = tmp_path / "match"

    result = SpineMultiMatcher(extract, output).run("aaaaaaaa", archive="sample.npk")

    assert result["status"] == "exact"
    assert result["selected"] == "cccccccc"
    assert result["candidates"][0]["missing_regions"] == 0
    assert result["candidates"][1]["outside_alpha"] == 255
    assert (output / "reports/spine-multi-match.json").is_file()
    assert (output / "reports/spine-multi-match.png").is_file()
    assert not (output / "manifest/names.json").exists()


def test_multi_batch_continues_errors_and_explicit_atlas_bypasses_limit(tmp_path: Path):
    extract = make_multi_extract(tmp_path)
    output = tmp_path / "batch"

    summary = SpineMultiBatch(extract, output).run()

    assert summary["counts"] == {
        "exact": 1, "needs_review": 1, "unmatched": 0,
        "unsupported": 0, "skipped": 1, "error": 1,
    }
    assert summary["eligible"] == 2
    assert (output / "reports/summary.json").is_file()
    assert not (output / "manifest/names.json").exists()

    explicit = SpineMultiBatch(extract, tmp_path / "explicit").run(
        atlases=["aaaaaaaa"], limit=0, max_regions=0,
    )
    assert explicit["counts"]["exact"] == 1


def test_multi_cli_returns_success_and_writes_summary(tmp_path: Path, capsys):
    extract = make_multi_extract(tmp_path)
    output = tmp_path / "cli"

    result = multi_main([
        str(extract), "--output", str(output), "--atlas", "aaaaaaaa",
    ])

    assert result == 0
    printed = json.loads(capsys.readouterr().out)
    assert printed["counts"]["exact"] == 1
    assert (output / "reports/summary.json").is_file()


def test_multi_matcher_multiple_exact_candidates_require_review(tmp_path: Path):
    extract = make_multi_extract(tmp_path)
    manifest = extract / "manifest/entries.jsonl"
    duplicate = {
        "signature": "99999999", "kind": "texture", "status": "success",
        "archive": "sample.npk", "converted_path": "converted/sample.npk/cccccccc.png",
    }
    with manifest.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(duplicate) + "\n")

    result = SpineMultiMatcher(extract, tmp_path / "tied").run("aaaaaaaa")

    assert result["status"] == "needs_review"
    assert result["selected"] is None
    assert result["exact_candidates"] == ["99999999", "cccccccc"]


def test_multi_candidate_sort_prioritizes_outside_before_region_error():
    wrong_full_page = MultiImageCandidate("11111111", Path("wrong.png"), 0, 2, 0, 1000, 0.5)
    correct_sparse_page = MultiImageCandidate("22222222", Path("right.png"), 0, 1, 8, 31, 0.0001)

    ordered = sorted([wrong_full_page, correct_sparse_page], key=lambda item: item.sort_key)

    assert ordered == [correct_sparse_page, wrong_full_page]


def test_multi_matcher_rejects_signature_before_creating_output(tmp_path: Path):
    extract = make_multi_extract(tmp_path)
    output = tmp_path / "not-created"
    matcher = SpineMultiMatcher(extract, output)

    with pytest.raises(ValueError, match="Invalid atlas signature"):
        matcher.run("../escape")

    assert not output.exists()


def test_multi_batch_stops_before_reading_atlases_beyond_limit(tmp_path: Path):
    extract = make_multi_extract(tmp_path)

    summary = SpineMultiBatch(extract, tmp_path / "limited").run(limit=1)

    assert summary["counts"]["error"] == 0
    assert summary["eligible"] == 1
    later = {pair["atlas"]: pair for pair in summary["pairs"]}
    assert later["ffffffff"]["status"] == "skipped"
    assert later["ffffffff"]["error"] == "batch_limit"


def test_multi_matcher_isolates_bad_candidate_and_still_writes_report(tmp_path: Path):
    extract = make_multi_extract(tmp_path)
    bad = extract / "converted/sample.npk/bad.png"
    bad.write_bytes(b"not-a-png")
    record = {
        "signature": "badbadba", "kind": "texture", "status": "success",
        "archive": "sample.npk", "converted_path": "converted/sample.npk/bad.png",
    }
    manifest = extract / "manifest/entries.jsonl"
    with manifest.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(record) + "\n")
    output = tmp_path / "bad-candidate"

    result = SpineMultiMatcher(extract, output).run("aaaaaaaa")

    assert result["status"] == "error"
    assert result["selected"] is None
    assert result["exact_candidates"] == ["cccccccc"]
    assert result["candidate_errors"][0]["signature"] == "badbadba"
    assert (output / "reports/spine-multi-match.json").is_file()
    assert (output / "reports/spine-multi-match.png").is_file()


def test_multi_batch_rejects_unsafe_pair_signature_without_escaping_output(tmp_path: Path):
    extract = make_multi_extract(tmp_path)
    report = extract / "reports/run.json"
    data = json.loads(report.read_text(encoding="utf-8"))
    data["spine_recovery"]["pairs"][0]["atlas"] = "../escape"
    report.write_text(json.dumps(data), encoding="utf-8")
    output = tmp_path / "safe"

    summary = SpineMultiBatch(extract, output).run()

    assert summary["pairs"][0]["status"] == "error"
    assert not (tmp_path / "escape").exists()
