from collections import defaultdict
from hashlib import sha256
import os
from pathlib import Path
import tempfile

from bwp_extractor.output import OutputStore


PREFIXES = ("animation-", "spine-batch-", "spine-verify-")


def sha256_file(path: Path) -> str:
    digest = sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(8 * 1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _relink(canonical: Path, target: Path) -> None:
    fd, temporary = tempfile.mkstemp(dir=target.parent)
    os.close(fd)
    os.unlink(temporary)
    try:
        os.link(canonical, temporary)
        os.replace(temporary, target)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def dedup_outputs(root: Path) -> dict:
    if not root.is_dir():
        raise ValueError(f"Output root not found: {root}")
    groups = defaultdict(list)
    for directory in sorted(root.iterdir(), key=lambda path: path.name):
        if not directory.is_dir() or directory.is_symlink() or not directory.name.startswith(PREFIXES):
            continue
        for path in sorted(directory.rglob("*")):
            if not path.is_file() or path.is_symlink():
                continue
            groups[sha256_file(path)].append(path)
    relinked = 0
    reclaimable = 0
    errors = []
    for digest, paths in groups.items():
        canonical = paths[0]
        for path in paths[1:]:
            try:
                if path.stat().st_ino == canonical.stat().st_ino:
                    continue
                if sha256_file(canonical) != digest:
                    raise ValueError("Canonical content changed during deduplication")
                _relink(canonical, path)
                if sha256_file(path) != digest or path.stat().st_ino != canonical.stat().st_ino:
                    raise ValueError("Hardlink verification failed")
                relinked += 1
                reclaimable += path.stat().st_size
            except (OSError, ValueError) as exc:
                errors.append(f"{path}: {exc}")
    result = {
        "files": sum(len(paths) for paths in groups.values()),
        "unique_hashes": len(groups),
        "relinked_files": relinked,
        "reclaimable_bytes": reclaimable,
        "errors": errors,
    }
    OutputStore(root).write_json("reports/dedup.json", result)
    return result
