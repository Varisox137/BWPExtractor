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


def _same_file(first: Path, second: Path) -> bool:
    first_stat = first.stat()
    second_stat = second.stat()
    return (first_stat.st_dev, first_stat.st_ino) == (second_stat.st_dev, second_stat.st_ino)


def _relink(canonical: Path, target: Path, digest: str) -> None:
    if sha256_file(canonical) != digest:
        raise ValueError("Canonical content changed during deduplication")
    if sha256_file(target) != digest:
        raise ValueError("Target content changed during deduplication")
    fd, temporary = tempfile.mkstemp(dir=target.parent)
    os.close(fd)
    os.unlink(temporary)
    fd, backup = tempfile.mkstemp(dir=target.parent)
    os.close(fd)
    os.unlink(backup)
    keep_backup = False
    try:
        os.link(target, backup)
        os.link(canonical, temporary)
        os.replace(temporary, target)
        try:
            if sha256_file(target) != digest or not _same_file(canonical, target):
                raise ValueError("Hardlink verification failed")
        except BaseException:
            try:
                os.replace(backup, target)
            except BaseException:
                keep_backup = True
            raise
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
        if not keep_backup and os.path.exists(backup):
            os.unlink(backup)


def dedup_outputs(root: Path) -> dict:
    if not root.is_dir():
        raise ValueError(f"Output root not found: {root}")
    groups = defaultdict(list)
    errors = []
    for directory in sorted(root.iterdir(), key=lambda path: path.name):
        if not directory.is_dir() or directory.is_symlink() or not directory.name.startswith(PREFIXES):
            continue
        for path in sorted(directory.rglob("*")):
            if not path.is_file() or path.is_symlink():
                continue
            try:
                groups[sha256_file(path)].append(path)
            except (OSError, ValueError) as exc:
                errors.append(f"{path}: {exc}")
    relinked = 0
    reclaimable = 0
    for digest, paths in groups.items():
        canonical = paths[0]
        for path in paths[1:]:
            try:
                if _same_file(canonical, path):
                    continue
                _relink(canonical, path, digest)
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
