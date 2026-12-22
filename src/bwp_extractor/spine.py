from dataclasses import dataclass
from hashlib import sha256
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import re
import shutil
import tempfile

from bwp_extractor.names import NameResolver
from bwp_extractor.output import OutputStore


PAGE = re.compile(rb"(?m)^([^\r\n:]+\.(?:png|jpg|jpeg))\s*$")
REGION = re.compile(rb"(?m)^([^\r\n \t][^\r\n]*)\r?\n[ \t]+(?:rotate|bounds):")
SPINE_VERSION = re.compile(r"\d+\.\d+\.\d+")


def parse_atlas_pages(data: bytes) -> list[str]:
    return [m.group(1).decode("utf-8") for m in PAGE.finditer(data)]


@dataclass(frozen=True)
class AtlasInfo:
    pages: tuple[str, ...]
    regions: tuple[str, ...]


@dataclass(frozen=True)
class SpinePair:
    atlas: str
    skeleton: str | None
    status: str
    evidence: tuple[str, ...]
    candidates: tuple[str, ...]


def parse_atlas(data: bytes) -> AtlasInfo:
    return AtlasInfo(
        tuple(parse_atlas_pages(data)),
        tuple(match.group(1).decode("utf-8") for match in REGION.finditer(data)),
    )


def _read_spine_string(data: bytes, offset: int) -> tuple[str, int] | None:
    length = 0
    shift = 0
    for _ in range(5):
        if offset >= len(data):
            return None
        byte = data[offset]
        offset += 1
        length |= (byte & 0x7f) << shift
        if not byte & 0x80:
            break
        shift += 7
    else:
        return None
    if length <= 0:
        return None
    end = offset + length - 1
    if end > len(data):
        return None
    try:
        value = data[offset:end].decode("utf-8")
    except UnicodeDecodeError:
        return None
    if end < len(data) and data[end] == 0:
        end += 1
    return value, end


def is_spine_skeleton(data: bytes) -> bool:
    first = _read_spine_string(data, 0)
    if first is None:
        return False
    second = _read_spine_string(data, first[1])
    return second is not None and SPINE_VERSION.fullmatch(second[0]) is not None


def recover_spine_pairs(atlases: dict[str, bytes],
                        skeletons: dict[str, bytes]) -> list[SpinePair]:
    atlas_regions = {name: set(parse_atlas(data).regions) for name, data in atlases.items()}
    tokens = set().union(*(regions for regions in atlas_regions.values()))
    encoded_tokens = {token.encode("utf-8"): token for token in tokens}
    lengths = {len(token) + 1 for token in encoded_tokens}
    token_to_skeletons = {token: set() for token in tokens}

    for name, data in skeletons.items():
        if not is_spine_skeleton(data):
            continue
        for offset, prefix in enumerate(data):
            if prefix not in lengths:
                continue
            token = encoded_tokens.get(data[offset + 1:offset + prefix])
            if token is not None:
                token_to_skeletons[token].add(name)

    pairs = []
    unique_owners = {}
    for atlas_name in sorted(atlas_regions):
        regions = atlas_regions[atlas_name]
        unique_claims = {
            skeleton
            for token in regions
            if len(token_to_skeletons[token]) == 1
            for skeleton in token_to_skeletons[token]
        }
        all_candidates = set().union(*(token_to_skeletons[token] for token in regions))
        evidence = tuple(sorted(token for token in regions if token_to_skeletons[token]))
        if len(unique_claims) == 1:
            skeleton = next(iter(unique_claims))
            status = "unique"
        elif unique_claims:
            skeleton = None
            status = "conflicting"
        elif all_candidates:
            skeleton = None
            status = "ambiguous"
        else:
            skeleton = None
            status = "unmatched"
        if status == "unique":
            unique_owners.setdefault(skeleton, []).append(len(pairs))
        pairs.append(SpinePair(
            atlas_name, skeleton, status, evidence, tuple(sorted(all_candidates)),
        ))

    for owners in unique_owners.values():
        if len(owners) < 2:
            continue
        for index in owners:
            pair = pairs[index]
            pairs[index] = SpinePair(
                pair.atlas, None, "conflicting", pair.evidence, pair.candidates,
            )
    return pairs


def _recovered_label_conflicts(label: str, used: set[str]) -> bool:
    candidate = label.replace("\\", "/").casefold()
    for occupied in used:
        occupied = occupied.replace("\\", "/").casefold()
        if (candidate == occupied or candidate.startswith(occupied + "/")
                or occupied.startswith(candidate + "/")):
            return True
    return False


def recovered_label(atlas_signature: str, pages: tuple[str, ...], used: set[str],
                    archive: str | None = None) -> str:
    base = PurePosixPath(pages[0].replace("\\", "/")).stem if pages else atlas_signature
    label = base
    if _recovered_label_conflicts(label, used):
        label = f"{base}_{atlas_signature}"
    if _recovered_label_conflicts(label, used) and archive is not None:
        archive_tag = sha256(archive.encode("utf-8")).hexdigest()
        label = f"{base}_{atlas_signature}_{archive_tag}"
    safe = NameResolver.safe(label)
    if safe is None:
        raise ValueError(f"Invalid recovered Spine label: {label}")
    try:
        pure = safe_atlas_page(safe)
        if len(pure.parts) != 1:
            raise ValueError(f"Nested recovered Spine label: {label}")
        label = str(pure)
    except ValueError as exc:
        raise ValueError(f"Invalid recovered Spine label: {label}") from exc
    if _recovered_label_conflicts(label, used):
        raise ValueError(f"Conflicting recovered Spine label: {label}")
    used.add(label)
    return label


@dataclass(frozen=True)
class SpineBundle:
    directory: str
    files: tuple[str, ...]
    missing: tuple[str, ...]


def safe_atlas_page(page: str) -> PurePosixPath:
    normalized = page.replace("\\", "/")
    pure = PurePosixPath(normalized)
    windows = PureWindowsPath(page)
    if (windows.drive or windows.root or pure.is_absolute()
            or ".." in pure.parts or not pure.parts):
        raise ValueError(f"Unsafe atlas page: {page}")
    return pure


def build_spine_bundle(store: OutputStore, atlas_path: str, atlas_data: bytes,
                       available: dict[str, Path]) -> SpineBundle:
    atlas = PurePosixPath(atlas_path)
    expected = [(str(atlas), PurePosixPath(atlas.name))]
    for page in parse_atlas_pages(atlas_data):
        relative = safe_atlas_page(page)
        expected.append((str(atlas.parent / relative), relative))
    skel = atlas.with_suffix(".skel")
    json_skeleton = atlas.with_suffix(".json")
    skeleton = json_skeleton if str(skel) not in available and str(json_skeleton) in available else skel
    expected.append((str(skeleton), PurePosixPath(skeleton.name)))

    destination = PurePosixPath("curated/spine", atlas.parent, atlas.stem)
    destination_path = store.path(str(destination))
    destination_path.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=f".{atlas.stem}-", dir=destination_path.parent))
    backup = None
    files = []
    missing = []
    try:
        staging_store = OutputStore(staging)
        for name, relative in expected:
            source = available.get(name)
            if source is None:
                missing.append(name)
                continue
            staging_store.link_or_copy(source, str(relative))
            files.append(str(destination / relative))
        if destination_path.exists():
            backup = Path(tempfile.mkdtemp(
                prefix=f".{atlas.stem}-backup-", dir=destination_path.parent,
            ))
            backup.rmdir()
            os.replace(destination_path, backup)
        os.replace(staging, destination_path)
    except Exception:
        if backup is not None and backup.exists():
            if destination_path.exists():
                shutil.rmtree(destination_path)
            os.replace(backup, destination_path)
        raise
    else:
        if backup is not None:
            shutil.rmtree(backup)
    finally:
        if staging.exists():
            shutil.rmtree(staging)
    return SpineBundle(str(destination), tuple(files), tuple(missing))
