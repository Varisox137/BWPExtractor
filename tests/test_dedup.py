import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from bwp_extractor.dedup import dedup_outputs, sha256_file


def write(root: Path, relative: str, data: bytes) -> Path:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def test_dedup_links_identical_content_and_preserves_paths(tmp_path: Path):
    a = write(tmp_path, "animation-spine/raw/a.png", b"same")
    b = write(tmp_path, "spine-verify-hero1/raw/b.png", b"same")
    c = write(tmp_path, "spine-batch-hero1/reports/c.json", b"different")

    first = dedup_outputs(tmp_path)
    second = dedup_outputs(tmp_path)

    assert a.read_bytes() == b.read_bytes() == b"same"
    assert a.stat().st_ino == b.stat().st_ino
    assert c.read_bytes() == b"different"
    assert first["relinked_files"] == 1
    assert first["reclaimable_bytes"] == 4
    assert second["relinked_files"] == second["reclaimable_bytes"] == 0
    assert (tmp_path / "reports/dedup.json").is_file()
    assert sha256_file(a) == sha256_file(b)


def test_dedup_skips_symlinked_directories(tmp_path: Path):
    external = tmp_path / "external"
    external.mkdir()
    write(external, "a.png", b"same")
    link = tmp_path / "animation-link"
    try:
        os.symlink(external, link, target_is_directory=True)
    except OSError as exc:
        pytest.skip(f"Directory symlink unavailable: {exc}")

    result = dedup_outputs(tmp_path)

    assert result["relinked_files"] == 0
    assert result["files"] == 0


def test_dedup_rejects_missing_root(tmp_path: Path):
    with pytest.raises(ValueError, match="not found"):
        dedup_outputs(tmp_path / "missing")


def test_dedup_script_accepts_absolute_output_root(tmp_path: Path, monkeypatch):
    import runpy
    import sys

    write(tmp_path, "animation-spine/raw/a.png", b"same")
    main = runpy.run_path("scripts/dedup_output.py")["main"]
    monkeypatch.setattr(sys, "argv", ["dedup_output.py", str(tmp_path)])

    assert main() == 0
    assert (tmp_path / "reports/dedup.json").is_file()


def test_dedup_scan_error_is_reported_and_other_files_continue(tmp_path: Path, monkeypatch):
    a = write(tmp_path, "animation-spine/raw/a.png", b"same")
    b = write(tmp_path, "spine-verify-hero1/raw/b.png", b"same")
    write(tmp_path, "spine-batch-hero1/raw/bad.png", b"unreadable")
    real_sha256 = sha256_file

    def fail_bad_file(path: Path):
        if path.name == "bad.png":
            raise OSError("injected read failure")
        return real_sha256(path)

    monkeypatch.setattr("bwp_extractor.dedup.sha256_file", fail_bad_file)
    result = dedup_outputs(tmp_path)

    assert result["files"] == 2
    assert result["relinked_files"] == 1
    assert len(result["errors"]) == 1
    assert "bad.png" in result["errors"][0]
    assert os.path.samefile(a, b)
    report = json.loads((tmp_path / "reports/dedup.json").read_text(encoding="utf-8"))
    assert report["errors"] == result["errors"]


def test_dedup_rechecks_target_before_replacing_it(tmp_path: Path, monkeypatch):
    canonical = write(tmp_path, "animation-spine/raw/a.png", b"same")
    target = write(tmp_path, "spine-verify-hero1/raw/b.png", b"same")
    real_sha256 = sha256_file
    target_reads = 0

    def mutate_target_before_replacement(path: Path):
        nonlocal target_reads
        if path == target:
            target_reads += 1
            if target_reads == 2:
                target.write_bytes(b"changed")
        return real_sha256(path)

    monkeypatch.setattr("bwp_extractor.dedup.sha256_file", mutate_target_before_replacement)
    result = dedup_outputs(tmp_path)

    assert target.read_bytes() == b"changed"
    assert canonical.read_bytes() == b"same"
    assert not os.path.samefile(canonical, target)
    assert result["relinked_files"] == 0
    assert len(result["errors"]) == 1
    assert "Target content changed" in result["errors"][0]


def test_dedup_restores_target_when_post_replace_verification_fails(tmp_path: Path, monkeypatch):
    canonical = write(tmp_path, "animation-spine/raw/a.png", b"same")
    target = write(tmp_path, "spine-verify-hero1/raw/b.png", b"same")
    real_sha256 = sha256_file

    def fail_verification_after_replace(path: Path):
        if path == target and os.path.samefile(canonical, target):
            return "0" * 64
        return real_sha256(path)

    monkeypatch.setattr("bwp_extractor.dedup.sha256_file", fail_verification_after_replace)
    result = dedup_outputs(tmp_path)

    assert target.read_bytes() == b"same"
    assert not os.path.samefile(canonical, target)
    assert result["relinked_files"] == 0
    assert len(result["errors"]) == 1
    assert "Hardlink verification failed" in result["errors"][0]


def test_dedup_does_not_skip_same_inode_on_another_device(tmp_path: Path, monkeypatch):
    canonical = write(tmp_path, "animation-spine/raw/a.png", b"same")
    target = write(tmp_path, "spine-verify-hero1/raw/b.png", b"same")
    real_stat = Path.stat
    real_link = os.link
    linked = False

    def fake_link(source, destination):
        nonlocal linked
        result = real_link(source, destination)
        linked = True
        return result

    def fake_stat(path: Path, *args, **kwargs):
        stat = real_stat(path, *args, **kwargs)
        if not linked and path in {canonical, target}:
            return SimpleNamespace(
                st_dev=1 if path == canonical else 2,
                st_ino=7,
                st_size=stat.st_size,
                st_mode=stat.st_mode,
            )
        return stat

    monkeypatch.setattr("bwp_extractor.dedup.os.link", fake_link)
    monkeypatch.setattr(Path, "stat", fake_stat)
    result = dedup_outputs(tmp_path)

    assert result["relinked_files"] == 1
    assert result["errors"] == []
    assert os.path.samefile(canonical, target)


def test_dedup_post_replace_identity_check_compares_device(tmp_path: Path, monkeypatch):
    canonical = write(tmp_path, "animation-spine/raw/a.png", b"same")
    target = write(tmp_path, "spine-verify-hero1/raw/b.png", b"same")
    real_stat = Path.stat
    real_link = os.link
    linked = False

    def fake_link(source, destination):
        nonlocal linked
        result = real_link(source, destination)
        linked = True
        return result

    def fake_stat(path: Path, *args, **kwargs):
        stat = real_stat(path, *args, **kwargs)
        if path == canonical:
            return SimpleNamespace(
                st_dev=1, st_ino=7, st_size=stat.st_size, st_mode=stat.st_mode
            )
        if path == target:
            return SimpleNamespace(
                st_dev=2 if linked else 1,
                st_ino=7 if linked else 8,
                st_size=stat.st_size,
                st_mode=stat.st_mode,
            )
        return stat

    monkeypatch.setattr("bwp_extractor.dedup.os.link", fake_link)
    monkeypatch.setattr(Path, "stat", fake_stat)
    result = dedup_outputs(tmp_path)

    assert result["relinked_files"] == 0
    assert len(result["errors"]) == 1
    assert "Hardlink verification failed" in result["errors"][0]
    assert not os.path.samefile(canonical, target)
