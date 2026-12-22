import gc
import json
from pathlib import Path
import struct
import sys
import zlib

import pytest

from bwp_extractor import pipeline as pipeline_module
from bwp_extractor.pipeline import ExtractionPipeline
from test_spine import atlas, skeleton
from test_textures import make_png


def npk_with(entries: list[tuple[int, bytes]]) -> bytes:
    payloads = bytearray()
    indices = bytearray()
    for signature, raw in entries:
        packed = zlib.compress(raw)
        offset = 24 + len(payloads)
        payloads.extend(packed)
        indices.extend(struct.pack("<7I", signature, offset, len(packed), len(raw),
                                   0, 0, 0))
    header = b"NXPK" + struct.pack("<5I", len(entries), 0, 0, 0, 24 + len(payloads))
    return bytes(header + payloads + indices)


def read_animations(output: Path) -> list[dict]:
    return [json.loads(line) for line in (
        output / "manifest/animations.jsonl"
    ).read_text(encoding="utf-8").splitlines()]


def test_spine_recovery_does_not_guess_texture_or_name_status(tmp_path: Path):
    source = tmp_path / "sample.npk"
    source.write_bytes(npk_with([
        (1, atlas("unique_part")),
        (2, skeleton("unique_part")),
        (3, make_png()),
    ]))
    output = tmp_path / "out"
    pipeline = ExtractionPipeline(output)

    records = pipeline.run(source)

    assert all(r.name_status == "unresolved" for r in records)
    assert pipeline.spine_recovery["counts"] == {"unique": 1}
    animations = read_animations(output)
    assert animations[0]["type"] == "spine"
    assert animations[0]["status"] == "incomplete"
    assert animations[0]["missing"] == ["page.png"]
    assert (output / "curated/spine/page/page.atlas").is_file()
    assert (output / "curated/spine/page/page.skel").is_file()


def test_spine_recovery_uses_explicit_texture(tmp_path: Path):
    source = tmp_path / "sample.npk"
    source.write_bytes(npk_with([
        (1, atlas("unique_part")),
        (2, skeleton("unique_part")),
        (3, make_png()),
    ]))
    names = tmp_path / "names.json"
    names.write_text('{"00000003":"page.png"}', encoding="utf-8")
    output = tmp_path / "out"

    records = ExtractionPipeline(output, names).run(source)

    assert all(r.name_status == "unresolved" for r in records if r.signature != "00000003")
    animation = read_animations(output)[0]
    assert animation["status"] == "complete"
    assert animation["missing"] == []
    assert (output / "curated/spine/page/page.png").is_file()


@pytest.mark.parametrize("paths, expected_status", [
    (["textures/page.png"], "complete"),
    (["first/page.png", "second/page.png"], "incomplete"),
])
def test_spine_recovery_uses_only_unique_basename_texture(
    tmp_path: Path, paths: list[str], expected_status: str,
):
    entries = [(1, atlas("unique_part")), (2, skeleton("unique_part"))]
    mapping = {}
    for index, path in enumerate(paths, 3):
        entries.append((index, make_png()))
        mapping[f"{index:08x}"] = path
    source = tmp_path / "sample.npk"
    source.write_bytes(npk_with(entries))
    names = tmp_path / "names.json"
    names.write_text(json.dumps(mapping), encoding="utf-8")
    output = tmp_path / "out"

    ExtractionPipeline(output, names).run(source)

    animation = read_animations(output)[0]
    assert animation["status"] == expected_status
    assert animation["missing"] == ([] if expected_status == "complete" else ["page.png"])


def test_spine_recovery_does_not_choose_ambiguous_skeleton(tmp_path: Path):
    source = tmp_path / "sample.npk"
    source.write_bytes(npk_with([
        (1, atlas("shared")),
        (2, skeleton("shared")),
        (3, skeleton("shared")),
    ]))
    output = tmp_path / "out"
    pipeline = ExtractionPipeline(output)

    pipeline.run(source)

    assert pipeline.spine_recovery["counts"] == {"ambiguous": 1}
    assert pipeline.spine_recovery["pairs"][0]["candidates"] == ["00000002", "00000003"]
    assert not list((output / "curated/spine").rglob("*.skel"))
    assert read_animations(output)[0]["status"] == "incomplete"


def test_spine_recovery_disambiguates_duplicate_labels(tmp_path: Path):
    source = tmp_path / "sample.npk"
    source.write_bytes(npk_with([
        (1, atlas("first_part")),
        (2, skeleton("first_part")),
        (3, atlas("second_part")),
        (4, skeleton("second_part")),
    ]))
    output = tmp_path / "out"

    ExtractionPipeline(output).run(source)

    assert (output / "curated/spine/page/page.atlas").is_file()
    assert (output / "curated/spine/page_00000003/page_00000003.atlas").is_file()


def assert_animation_files_exist(output: Path) -> list[dict]:
    animations = read_animations(output)
    assert animations
    for animation in animations:
        assert animation["files"]
        for relative in animation["files"]:
            assert (output / relative).is_file(), relative
    return animations


def test_spine_recovery_does_not_replace_same_named_resolved_bundle(tmp_path: Path):
    resolved_atlas = atlas("resolved_part")
    source = tmp_path / "sample.npk"
    source.write_bytes(npk_with([
        (1, resolved_atlas),
        (2, make_png()),
        (3, b"resolved skeleton"),
        (4, atlas("unique_part")),
        (5, skeleton("unique_part")),
    ]))
    names = tmp_path / "names.json"
    names.write_text(json.dumps({
        "00000001": "page.atlas",
        "00000002": "page.png",
        "00000003": "page.skel",
    }), encoding="utf-8")
    output = tmp_path / "out"

    ExtractionPipeline(output, names).run(source)

    assert (output / "curated/spine/page/page.atlas").read_bytes() == resolved_atlas
    assert (output / "curated/spine/page/page.skel").read_bytes() == b"resolved skeleton"
    animations = assert_animation_files_exist(output)
    assert animations[0]["id"] == "page_00000004"


def test_spine_recovery_does_not_replace_resolved_bundle_descendant(tmp_path: Path):
    resolved_atlas = atlas("resolved_part")
    source = tmp_path / "sample.npk"
    source.write_bytes(npk_with([
        (1, resolved_atlas),
        (2, make_png()),
        (3, b"resolved skeleton"),
        (4, atlas("unique_part").replace(b"page.png", b"foo.png")),
        (5, skeleton("unique_part")),
    ]))
    names = tmp_path / "names.json"
    names.write_text(json.dumps({
        "00000001": "foo/bar/resolved.atlas",
        "00000002": "foo/bar/page.png",
        "00000003": "foo/bar/resolved.skel",
    }), encoding="utf-8")
    output = tmp_path / "out"

    ExtractionPipeline(output, names).run(source)

    resolved = output / "curated/spine/foo/bar/resolved"
    assert (resolved / "resolved.atlas").read_bytes() == resolved_atlas
    assert (resolved / "resolved.skel").read_bytes() == b"resolved skeleton"
    assert (resolved / "page.png").is_file()
    animations = assert_animation_files_exist(output)
    assert animations[0]["id"] == "foo_00000004"


def test_spine_recovery_uses_final_basename_of_backslash_page(tmp_path: Path):
    source = tmp_path / "sample.npk"
    source.write_bytes(npk_with([
        (1, atlas("unique_part").replace(b"page.png", rb"dir\page.png")),
        (2, skeleton("unique_part")),
    ]))
    output = tmp_path / "out"

    ExtractionPipeline(output).run(source)

    animations = assert_animation_files_exist(output)
    assert animations[0]["id"] == "page"
    assert (output / "curated/spine/page/page.atlas").is_file()
    assert not (output / "curated/spine/dir").exists()


def test_spine_recovery_disambiguates_windows_case_insensitive_labels(tmp_path: Path):
    first_atlas = atlas("first_part")
    source = tmp_path / "sample.npk"
    source.write_bytes(npk_with([
        (1, first_atlas),
        (2, skeleton("first_part")),
        (3, atlas("second_part").replace(b"page.png", b"PAGE.png")),
        (4, skeleton("second_part")),
    ]))
    output = tmp_path / "out"

    ExtractionPipeline(output).run(source)

    animations = assert_animation_files_exist(output)
    assert [animation["id"] for animation in animations] == ["page", "PAGE_00000003"]
    assert (output / "curated/spine/page/page.atlas").read_bytes() == first_atlas


def test_extracts_and_reuses_valid_output(tmp_path: Path):
    source = tmp_path / "sample.npk"
    source.write_bytes(npk_with([(1, make_png() + bytes(8))]))
    output = tmp_path / "out"
    pipeline = ExtractionPipeline(output)
    first = pipeline.run(source)
    assert first[0].status == "success"
    assert first[0].raw_path == "raw/sample.npk/00000001.png"
    raw = output / first[0].raw_path
    before = raw.stat().st_mtime_ns
    second = ExtractionPipeline(output).run(source)
    assert second[0].raw_path == first[0].raw_path
    assert raw.stat().st_mtime_ns == before


def test_changed_source_does_not_use_stale_cache(tmp_path: Path):
    source = tmp_path / "sample.npk"
    source.write_bytes(npk_with([(1, make_png() + bytes(8))]))
    output = tmp_path / "out"
    ExtractionPipeline(output).run(source)
    changed = make_png() + bytes(9)
    source.write_bytes(npk_with([(1, changed)]))
    record = ExtractionPipeline(output).run(source)[0]
    assert (output / record.raw_path).read_bytes() == changed


def test_patch_priority_controls_curated_output(tmp_path: Path):
    base = make_png() + b"base"
    patch = make_png() + b"patch"
    (tmp_path / "base.npk").write_bytes(npk_with([(1, base)]))
    (tmp_path / "patch.npk").write_bytes(npk_with([(1, patch)]))
    names = tmp_path / "names.json"
    names.write_text('{"00000001": "cards/a.png"}', encoding="utf-8")
    output = tmp_path / "out"
    pipeline = ExtractionPipeline(output, names, ["patch.npk"])
    records = pipeline.run(tmp_path)
    patch_record = next(r for r in records if r.archive == "patch.npk")
    assert (output / patch_record.curated_path).read_bytes() == patch
    assert pipeline.duplicates[0]["signature"] == "00000001"


def test_base_change_keeps_cached_patch_curated_without_reconversion(tmp_path: Path):
    original = make_png() + b"base-one"
    changed = make_png() + b"base-two"
    patch = make_png() + b"patch"
    base = tmp_path / "base.npk"
    base.write_bytes(npk_with([(1, original)]))
    (tmp_path / "patch.npk").write_bytes(npk_with([(1, patch)]))
    names = tmp_path / "names.json"
    names.write_text('{"00000001": "cards/a.png"}', encoding="utf-8")
    output = tmp_path / "out"
    first = ExtractionPipeline(output, names, ["patch.npk"]).run(tmp_path)
    patch_record = next(r for r in first if r.archive == "patch.npk")
    converted = output / patch_record.converted_path
    before = converted.stat().st_mtime_ns

    base.write_bytes(npk_with([(1, changed)]))
    records = ExtractionPipeline(output, names, ["patch.npk"]).run(tmp_path)

    patch_record = next(r for r in records if r.archive == "patch.npk")
    assert (output / patch_record.curated_path).read_bytes() == patch
    assert converted.stat().st_mtime_ns == before


def test_cached_raw_provides_name_for_reextracted_entry(tmp_path: Path):
    from bwp_extractor.names import NameResolver

    candidate = "ui/cached.txt"
    signature = NameResolver.signature(candidate)
    source = tmp_path / "sample.npk"
    source.write_bytes(npk_with([(1, candidate.encode()), (signature, b"target")]))
    output = tmp_path / "out"
    first = ExtractionPipeline(output).run(source)
    target = next(r for r in first if r.signature == f"{signature:08x}")
    target_raw = output / target.raw_path
    target_raw.unlink()
    target_raw.write_bytes(b"tampered")

    records = ExtractionPipeline(output).run(source)

    target = next(r for r in records if r.signature == f"{signature:08x}")
    assert target.name_status == "resolved"
    assert target.curated_path == "ui/ui/cached.txt"
    assert (output / target.curated_path).read_bytes() == b"target"


def test_tampered_converted_and_curated_outputs_are_rebuilt(tmp_path: Path):
    from hashlib import sha256

    payload = make_png() + b"image"
    source = tmp_path / "sample.npk"
    source.write_bytes(npk_with([(1, payload)]))
    names = tmp_path / "names.json"
    names.write_text('{"00000001": "cards/a.png"}', encoding="utf-8")
    output = tmp_path / "out"
    record = ExtractionPipeline(output, names).run(source)[0]

    for relative in (record.converted_path, record.curated_path):
        tampered = output / relative
        tampered.unlink()
        tampered.write_bytes(b"tampered")
        record = ExtractionPipeline(output, names).run(source)[0]
        assert tampered.read_bytes() == payload
        assert record.converted_sha256 == sha256(payload).hexdigest()
        assert record.curated_sha256 == sha256(payload).hexdigest()


def test_changed_names_mapping_rebuilds_curated_output(tmp_path: Path):
    payload = make_png() + b"image"
    source = tmp_path / "sample.npk"
    source.write_bytes(npk_with([(1, payload)]))
    names = tmp_path / "names.json"
    names.write_text('{"00000001": "cards/a.png"}', encoding="utf-8")
    output = tmp_path / "out"
    ExtractionPipeline(output, names).run(source)

    names.write_text('{"00000001": "cards/b.png"}', encoding="utf-8")
    record = ExtractionPipeline(output, names).run(source)[0]

    assert record.curated_path == "cards/cards/b.png"
    assert (output / record.curated_path).read_bytes() == payload


def test_changed_patch_order_rebuilds_curated_output(tmp_path: Path):
    base = make_png() + b"base"
    first_patch = make_png() + b"first"
    second_patch = make_png() + b"second"
    (tmp_path / "base.npk").write_bytes(npk_with([(1, base)]))
    (tmp_path / "first.npk").write_bytes(npk_with([(1, first_patch)]))
    (tmp_path / "second.npk").write_bytes(npk_with([(1, second_patch)]))
    names = tmp_path / "names.json"
    names.write_text('{"00000001": "cards/a.png"}', encoding="utf-8")
    output = tmp_path / "out"
    ExtractionPipeline(output, names, ["first.npk", "second.npk"]).run(tmp_path)

    records = ExtractionPipeline(output, names, ["second.npk", "first.npk"]).run(tmp_path)

    record = next(r for r in records if r.archive == "first.npk")
    assert (output / record.curated_path).read_bytes() == first_patch


def test_conversion_failure_is_not_reused_as_success(tmp_path: Path, monkeypatch):
    from bwp_extractor.textures import TextureConverter

    source = tmp_path / "sample.npk"
    source.write_bytes(npk_with([(1, make_png() + b"image")]))
    output = tmp_path / "out"
    original = TextureConverter.convert

    def fail_conversion(*args):
        raise RuntimeError("conversion unavailable")

    monkeypatch.setattr(TextureConverter, "convert", fail_conversion)
    failed = ExtractionPipeline(output).run(source)[0]
    assert failed.status == "conversion_failed"

    monkeypatch.setattr(TextureConverter, "convert", original)
    recovered = ExtractionPipeline(output).run(source)[0]
    assert recovered.status == "success"
    assert (output / recovered.converted_path).is_file()


def install_versioned_ktx_tool(monkeypatch, state):
    import subprocess

    monkeypatch.setattr("bwp_extractor.textures.shutil.which", lambda name: f"tools/{name}")

    def fake_run(command, check, capture_output, text):
        if command[1] == "--version":
            if state.get("version_error"):
                raise subprocess.CalledProcessError(1, command)
            return subprocess.CompletedProcess(command, 0, stdout=state["version"], stderr="")
        Path(command[-1]).write_bytes(state["version"].encode())
        state.setdefault("extractions", 0)
        state["extractions"] += 1
        return subprocess.CompletedProcess(command, 0, stdout="", stderr="")

    monkeypatch.setattr("bwp_extractor.textures.subprocess.run", fake_run)


def test_ktx_tool_version_change_invalidates_cached_output(tmp_path: Path, monkeypatch):
    state = {"version": "ktx-v1"}
    install_versioned_ktx_tool(monkeypatch, state)
    source = tmp_path / "sample.npk"
    source.write_bytes(npk_with([(1, b"\xabKTX 20\xbb\r\n\x1a\n" + bytes(8))]))
    output = tmp_path / "out"

    first = ExtractionPipeline(output).run(source)[0]
    converted = output / first.converted_path
    assert converted.read_bytes() == b"ktx-v1"
    ExtractionPipeline(output).run(source)
    assert state["extractions"] == 1

    state["version"] = "ktx-v2"
    changed = ExtractionPipeline(output).run(source)[0]

    assert changed.status == "success"
    assert converted.read_bytes() == b"ktx-v2"
    assert state["extractions"] == 2


@pytest.mark.parametrize("failure", ["missing", "version_error"])
def test_unavailable_ktx_tool_does_not_reuse_cached_output(tmp_path: Path, monkeypatch, failure):
    import subprocess

    state = {"version": "ktx-v1"}
    install_versioned_ktx_tool(monkeypatch, state)
    source = tmp_path / "sample.npk"
    source.write_bytes(npk_with([(1, b"\xabKTX 20\xbb\r\n\x1a\n" + bytes(8))]))
    output = tmp_path / "out"
    assert ExtractionPipeline(output).run(source)[0].status == "success"

    if failure == "missing":
        monkeypatch.setattr("bwp_extractor.textures.shutil.which", lambda name: None)
    else:
        state["version_error"] = True
    record = ExtractionPipeline(output).run(source)[0]

    assert record.status == "conversion_failed"
    assert record.converted_path is None


def test_spine_recovery_isolates_same_region_token_by_archive(tmp_path: Path):
    source = tmp_path / "in"
    source.mkdir()
    entries = [(1, atlas("shared")), (2, skeleton("shared"))]
    (source / "a.npk").write_bytes(npk_with(entries))
    (source / "b.npk").write_bytes(npk_with([
        (3, atlas("shared")), (4, skeleton("shared")),
    ]))
    output = tmp_path / "out"
    pipeline = ExtractionPipeline(output)

    pipeline.run(source)

    assert pipeline.spine_recovery["counts"] == {"unique": 2}
    assert [pair["archive"] for pair in pipeline.spine_recovery["pairs"]] == [
        "a.npk", "b.npk",
    ]
    animations = read_animations(output)
    assert [animation["source"]["archive"] for animation in animations] == [
        "a.npk", "b.npk",
    ]
    assert [animation["status"] for animation in animations] == ["incomplete", "incomplete"]


def test_spine_recovery_keeps_same_signature_archives_separate(tmp_path: Path):
    source = tmp_path / "in"
    source.mkdir()
    first_skeleton = skeleton("shared") + b"first"
    second_skeleton = skeleton("shared") + b"second"
    (source / "a.npk").write_bytes(npk_with([
        (1, atlas("shared")), (2, first_skeleton),
    ]))
    (source / "b.npk").write_bytes(npk_with([
        (1, atlas("shared")), (2, second_skeleton),
    ]))
    output = tmp_path / "out"
    pipeline = ExtractionPipeline(output)

    pipeline.run(source)

    animations = read_animations(output)
    assert len(animations) == 2
    assert len({animation["id"] for animation in animations}) == 2
    assert pipeline.spine_recovery["counts"] == {"unique": 2}
    for animation, expected_archive, expected_skeleton in zip(
        animations, ["a.npk", "b.npk"], [first_skeleton, second_skeleton], strict=True,
    ):
        assert animation["source"] == {
            "archive": expected_archive, "atlas": "00000001", "skeleton": "00000002",
        }
        skeleton_path = next(path for path in animation["files"] if path.endswith(".skel"))
        assert (output / skeleton_path).read_bytes() == expected_skeleton


def test_spine_recovery_does_not_use_texture_from_another_archive(tmp_path: Path):
    source = tmp_path / "in"
    source.mkdir()
    entries = [(1, atlas("shared")), (2, skeleton("shared"))]
    (source / "a.npk").write_bytes(npk_with(entries))
    (source / "b.npk").write_bytes(npk_with([*entries, (3, make_png())]))
    names = tmp_path / "names.json"
    names.write_text('{"00000003":"page.png"}', encoding="utf-8")
    output = tmp_path / "out"

    ExtractionPipeline(output, names).run(source)

    animations = read_animations(output)
    first, second = animations
    assert first["source"]["archive"] == "a.npk"
    assert first["status"] == "incomplete"
    assert first["missing"] == ["page.png"]
    assert not any(path.endswith(".png") for path in first["files"])
    assert second["source"]["archive"] == "b.npk"
    assert second["status"] == "complete"
    assert any(path.endswith("/page.png") for path in second["files"])


def test_spine_recovery_releases_noncandidate_bytes_before_pairing(
    tmp_path: Path, monkeypatch,
):
    source = tmp_path / "sample.npk"
    source.write_bytes(npk_with([
        (1, atlas("unique_part")),
        (2, skeleton("unique_part")),
        (3, b"unrelated text"),
    ]))
    tracked = {}
    original_read_bytes = Path.read_bytes

    def read_tracked_bytes(self):
        data = original_read_bytes(self)
        if self.parent.name == "sample.npk" and self.parent.parent.name == "raw":
            tracked[self.stem] = data
        return data

    original_recover = pipeline_module.recover_spine_pairs
    observed = {}

    def observe_live_bytes(atlases, skeletons):
        gc.collect()
        observed["atlas"] = sys.getrefcount(tracked["00000001"]) > 2
        observed["skeleton"] = sys.getrefcount(tracked["00000002"]) > 2
        observed["unrelated"] = sys.getrefcount(tracked["00000003"]) > 2
        return original_recover(atlases, skeletons)

    monkeypatch.setattr(Path, "read_bytes", read_tracked_bytes)
    monkeypatch.setattr(pipeline_module, "recover_spine_pairs", observe_live_bytes)
    pipeline = ExtractionPipeline(tmp_path / "out")

    pipeline.run(source)

    assert pipeline.spine_recovery["counts"] == {"unique": 1}
    assert observed == {"atlas": True, "skeleton": True, "unrelated": False}
