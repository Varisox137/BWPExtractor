import json
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from bwp_extractor.output import OutputStore
from bwp_extractor.spine_batch import SpineMatchBatch


def make_batch_root(tmp_path):
    root = tmp_path / "extract"
    (root / "manifest").mkdir(parents=True)
    (root / "reports").mkdir()
    (root / "manifest/entries.jsonl").write_text("", encoding="utf-8")
    (root / "reports/run.json").write_text(json.dumps({
        "spine_recovery": {"pairs": []},
    }), encoding="utf-8")
    return root


def add_atlas(root, signature, rotated=False, page_size=(8, 8), atlas_size=(4, 5),
              archive="sample.npk", pair=True):
    path = root / "raw" / archive
    path.mkdir(parents=True, exist_ok=True)
    (path / f"{signature}.atlas").write_text(
        f"\n17709.png\nsize: {page_size[0]},{page_size[1]}\n"
        "format: RGBA8888\nfilter: Linear,Linear\n"
        f"repeat: none\n17709\n  rotate: {str(rotated).lower()}\n"
        f"  xy: 2, 2\n  size: {atlas_size[0]}, {atlas_size[1]}\n"
        f"  orig: {atlas_size[0]}, {atlas_size[1]}\n  offset: 0, 0\n",
        encoding="utf-8",
    )
    with (root / "manifest/entries.jsonl").open("a", encoding="utf-8") as stream:
        stream.write(json.dumps({
            "archive": archive, "signature": signature, "status": "success",
            "kind": "atlas", "raw_path": f"raw/{archive}/{signature}.atlas",
            "converted_path": None,
        }) + "\n")
    if pair:
        add_pair(root, signature, "unique", archive=archive)


def add_pair(root, signature, status, archive="sample.npk"):
    report_path = root / "reports/run.json"
    report = json.loads(report_path.read_text(encoding="utf-8"))
    report["spine_recovery"]["pairs"].append({
        "archive": archive, "atlas": signature, "skeleton": "skeleton",
        "status": status,
    })
    report_path.write_text(json.dumps(report), encoding="utf-8")


def add_png(root, signature, size, bbox, archive="sample.npk"):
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


def test_batch_counts_and_combines_only_exact(tmp_path: Path):
    root = make_batch_root(tmp_path)
    add_atlas(root, "aaaaaaaa")
    add_png(root, "11111111", size=(8, 8), bbox=(2, 2, 6, 7))
    add_atlas(root, "bbbbbbbb", atlas_size=(2, 3))
    add_png(root, "22222222", size=(8, 8), bbox=(2, 2, 5, 6))
    add_atlas(root, "cccccccc", page_size=(16, 16))
    add_atlas(root, "dddddddd", rotated=True)
    add_pair(root, "eeeeeeee", status="ambiguous")

    result = SpineMatchBatch(root, tmp_path / "out").run()

    assert result["total_pairs"] == 5
    assert result["eligible"] == 3
    assert result["counts"] == {
        "exact": 1, "needs_review": 1, "unmatched": 1,
        "unsupported": 1, "skipped": 1, "error": 0,
    }
    assert result["exact_rate"] == 1 / 3
    assert json.loads((tmp_path / "out/manifest/names.json").read_text()) == {
        "11111111": "17709.png",
    }
    for signature in ("aaaaaaaa", "bbbbbbbb", "cccccccc"):
        assert (tmp_path / f"out/{signature}/reports/spine-image-match.json").is_file()


def test_batch_error_continues_and_preserves_old_mapping(tmp_path: Path):
    root = make_batch_root(tmp_path)
    add_pair(root, "deadbeef", status="unique")
    add_atlas(root, "aaaaaaaa")
    add_png(root, "11111111", size=(8, 8), bbox=(2, 2, 6, 7))
    output = tmp_path / "out"
    OutputStore(output).write_json("manifest/names.json", {"old": "old.png"})

    result = SpineMatchBatch(root, output).run()

    assert result["counts"]["error"] == 1
    assert result["counts"]["exact"] == 1
    assert json.loads((output / "manifest/names.json").read_text()) == {"old": "old.png"}
    assert result["pairs"][0]["status"] == "error"
    disk = json.loads((output / "reports/summary.json").read_text(encoding="utf-8"))
    assert disk["counts"]["error"] == 1
    assert disk["counts"]["exact"] == 1
    assert [pair["status"] for pair in disk["pairs"]] == ["error", "exact"]


def test_empty_eligible_has_zero_rate_and_removes_stale_mapping(tmp_path: Path):
    root = make_batch_root(tmp_path)
    add_pair(root, "eeeeeeee", status="ambiguous")
    output = tmp_path / "out"
    OutputStore(output).write_json("manifest/names.json", {"old": "old.png"})

    result = SpineMatchBatch(root, output).run()

    assert result["eligible"] == result["exact_rate"] == 0
    assert not (output / "manifest/names.json").exists()


def test_missing_input_files_are_rejected(tmp_path: Path):
    with pytest.raises(ValueError, match="manifest|run.json"):
        SpineMatchBatch(tmp_path / "missing", tmp_path / "out").run()
    assert not (tmp_path / "out/reports/summary.json").exists()


def test_multiple_archives_are_rejected(tmp_path: Path):
    root = make_batch_root(tmp_path)
    add_pair(root, "aaaaaaaa", status="unique", archive="one.npk")
    add_pair(root, "bbbbbbbb", status="unique", archive="two.npk")

    with pytest.raises(ValueError, match="one archive"):
        SpineMatchBatch(root, tmp_path / "out").run()
    assert not (tmp_path / "out/reports/summary.json").exists()


def test_atlas_from_other_archive_is_not_used(tmp_path: Path):
    root = make_batch_root(tmp_path)
    add_pair(root, "aaaaaaaa", status="unique")
    add_atlas(root, "aaaaaaaa", archive="other.npk", pair=False)

    result = SpineMatchBatch(root, tmp_path / "out").run()

    assert result["counts"]["error"] == 1
    assert result["counts"]["exact"] == 0
    assert result["pairs"][0]["error"].endswith("Atlas record not found")
    assert not (tmp_path / "out/manifest/names.json").exists()


def test_duplicate_atlas_in_one_archive_is_item_error(tmp_path: Path):
    root = make_batch_root(tmp_path)
    add_atlas(root, "aaaaaaaa")
    add_atlas(root, "aaaaaaaa", pair=False)

    result = SpineMatchBatch(root, tmp_path / "out").run()

    assert result["counts"]["error"] == 1
    assert (tmp_path / "out/reports/summary.json").is_file()


def test_invalid_signature_cannot_escape_output_root(tmp_path: Path):
    root = make_batch_root(tmp_path)
    add_pair(root, "../outside", status="unique")
    add_atlas(root, "../outside", pair=False)

    result = SpineMatchBatch(root, tmp_path / "out").run()

    assert result["counts"]["error"] == 1
    assert not (tmp_path / "outside").exists()
    assert (tmp_path / "out/reports/summary.json").is_file()


def test_non_exact_status_removes_stale_single_atlas_outputs(tmp_path: Path):
    root = make_batch_root(tmp_path)
    add_atlas(root, "dddddddd", rotated=True)
    output = tmp_path / "out"
    store = OutputStore(output / "dddddddd")
    store.write_json("reports/spine-image-match.json", {"status": "exact"})
    store.write_bytes("reports/spine-image-match.png", b"old")
    store.write_json("manifest/names.json", {"old": "old.png"})

    result = SpineMatchBatch(root, output).run()

    assert result["counts"]["unsupported"] == 1
    assert not (output / "dddddddd/reports/spine-image-match.json").exists()
    assert not (output / "dddddddd/reports/spine-image-match.png").exists()
    assert not (output / "dddddddd/manifest/names.json").exists()


def test_missing_pair_field_does_not_stop_later_exact_match(tmp_path: Path):
    root = make_batch_root(tmp_path)
    report_path = root / "reports/run.json"
    report = json.loads(report_path.read_text(encoding="utf-8"))
    report["spine_recovery"]["pairs"].append({"archive": "sample.npk", "status": "unique"})
    report_path.write_text(json.dumps(report), encoding="utf-8")
    add_atlas(root, "aaaaaaaa")
    add_png(root, "11111111", size=(8, 8), bbox=(2, 2, 6, 7))

    result = SpineMatchBatch(root, tmp_path / "out").run()

    assert result["counts"]["error"] == 1
    assert result["counts"]["exact"] == 1
    assert (tmp_path / "out/reports/summary.json").is_file()


def test_corrupt_png_does_not_stop_later_exact_match(tmp_path: Path):
    root = make_batch_root(tmp_path)
    add_atlas(root, "bbbbbbbb", page_size=(16, 16))
    bad = root / "converted/sample.npk/bad.png"
    bad.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGBA", (16, 16), (255, 0, 0, 255)).save(bad)
    bad.write_bytes(bad.read_bytes()[:64])
    with (root / "manifest/entries.jsonl").open("a", encoding="utf-8") as stream:
        stream.write(json.dumps({
            "archive": "sample.npk", "signature": "badbad00", "status": "success",
            "kind": "png", "raw_path": None,
            "converted_path": "converted/sample.npk/bad.png",
        }) + "\n")
    add_atlas(root, "aaaaaaaa")
    add_png(root, "11111111", size=(8, 8), bbox=(2, 2, 6, 7))

    result = SpineMatchBatch(root, tmp_path / "out").run()

    assert result["counts"]["error"] == 1
    assert result["counts"]["exact"] == 1
    assert (tmp_path / "out/reports/summary.json").is_file()


def test_non_object_json_structures_are_rejected(tmp_path: Path):
    root = make_batch_root(tmp_path)
    (root / "manifest/entries.jsonl").write_text("[]\n", encoding="utf-8")
    with pytest.raises(ValueError):
        SpineMatchBatch(root, tmp_path / "out").run()

    root = make_batch_root(tmp_path / "other")
    (root / "reports/run.json").write_text('{"spine_recovery": []}', encoding="utf-8")
    with pytest.raises(ValueError):
        SpineMatchBatch(root, tmp_path / "other-out").run()


def test_unhashable_json_fields_are_rejected_as_value_errors(tmp_path: Path):
    root = make_batch_root(tmp_path)
    add_pair(root, "aaaaaaaa", status="unique", archive=["bad"])
    with pytest.raises(ValueError):
        SpineMatchBatch(root, tmp_path / "out").run()

    root = make_batch_root(tmp_path / "other")
    add_atlas(root, ["bad"], pair=False)
    with pytest.raises(ValueError):
        SpineMatchBatch(root, tmp_path / "other-out").run()


def test_cleanup_io_error_becomes_item_error_and_summary_is_written(tmp_path: Path, monkeypatch):
    root = make_batch_root(tmp_path)
    add_atlas(root, "dddddddd", rotated=True)
    output = tmp_path / "out"
    store = OutputStore(output / "dddddddd")
    store.write_json("reports/spine-image-match.json", {"status": "exact"})
    original_unlink = Path.unlink

    def fail_unlink(path):
        if path.name == "spine-image-match.json":
            raise OSError("locked report")
        return original_unlink(path)

    monkeypatch.setattr(Path, "unlink", fail_unlink)

    result = SpineMatchBatch(root, output).run()

    assert result["counts"]["error"] == 1
    assert (output / "dddddddd/reports/spine-image-match.json").is_file()
    disk = json.loads((output / "reports/summary.json").read_text(encoding="utf-8"))
    assert disk["counts"]["error"] == 1
