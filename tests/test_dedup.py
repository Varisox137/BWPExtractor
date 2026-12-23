import os
from pathlib import Path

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
