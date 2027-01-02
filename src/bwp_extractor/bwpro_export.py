from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from dataclasses import dataclass
import json
import os
from pathlib import Path
import shutil
import subprocess
import threading

from imageio_ffmpeg import get_ffmpeg_exe
from PIL import Image

from bwp_extractor.animation_sheets import FRAME_PAGE_SIZE, write_sprite_sheet
from bwp_extractor.output import OutputStore
from bwp_extractor.review import ReviewSession


BATCHES = (
    "all-numeric-main",
    "all-numeric-hero1",
    "all-numeric-hero2",
    "all-numeric-hero3",
    "all-numeric-scenerio",
    "all-numeric-main-alt",
    "all-numeric-hero1-alt",
    "all-numeric-hero2-alt",
    "all-numeric-hero3-alt",
)
RESOURCE_ROOTS = {
    "all-numeric-main": "animation-spine_20261222_134859",
    "all-numeric-hero1": "animation-spine-hero1_20261222_041656",
    "all-numeric-hero2": "animation-spine-hero2_20261222_041926",
    "all-numeric-hero3": "animation-spine-hero3_20261222_042354",
    "all-numeric-scenerio": "animation-scenerio_20261222_140144",
    "all-numeric-main-alt": "animation-spine_20261222_134859",
    "all-numeric-hero1-alt": "animation-spine-hero1_20261222_041656",
    "all-numeric-hero2-alt": "animation-spine-hero2_20261222_041926",
    "all-numeric-hero3-alt": "animation-spine-hero3_20261222_042354",
}
FIXED_VIEW = "w=2048,h=2048,x=0,y=0,s=2"


@dataclass(frozen=True)
class AnimationSource:
    batch: Path
    archive: str
    atlas: str
    skeleton: str
    candidate: str
    candidate_index: int
    page: str
    status: str

    @property
    def resource_id(self) -> str:
        return Path(self.page).stem

    def to_dict(self) -> dict:
        return {
            "archive": self.archive,
            "atlas": self.atlas,
            "skeleton": self.skeleton,
            "candidate": self.candidate,
            "candidate_index": self.candidate_index,
            "page": self.page,
            "status": self.status,
        }


@dataclass(frozen=True)
class SourceCollection:
    sources: tuple[AnimationSource, ...]
    duplicates: tuple[AnimationSource, ...]
    non_numeric: tuple[AnimationSource, ...]
    skipped: tuple[dict, ...]


def _read_json(path: Path, default):
    if not path.is_file():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, json.JSONDecodeError):
        return default


def _match_report(batch: Path, atlas: str) -> dict:
    single = batch / atlas / "reports/spine-image-match.json"
    if single.is_file():
        return _read_json(single, {})
    return _read_json(batch / atlas / "reports/spine-multi-match.json", {})


def collect_animation_sources(output_root: Path) -> SourceCollection:
    selected = []
    duplicates = []
    non_numeric = []
    skipped = []
    seen = set()

    def append(source: AnimationSource) -> None:
        if not source.resource_id.isdigit():
            non_numeric.append(source)
        elif source.resource_id in seen:
            duplicates.append(source)
        else:
            seen.add(source.resource_id)
            selected.append(source)

    for source_status in ("saved", "exact"):
        for batch_name in BATCHES:
            batch = output_root / batch_name
            if source_status == "saved":
                progress = _read_json(batch / "reports/review-progress.json", {"selections": {}})
                for atlas, selection in progress.get("selections", {}).items():
                    names = _read_json(batch / atlas / "manifest/names.json", {})
                    candidate = selection["selected"]
                    if candidate not in names:
                        skipped.append({"atlas": atlas, "reason": "saved manifest missing", "candidate": candidate})
                        continue
                    page = Path(names[candidate]).name
                    report = _match_report(batch, atlas)
                    source = AnimationSource(
                        batch,
                        report.get("archive", batch.name),
                        atlas,
                        report.get("skeleton") or next(
                            (pair.get("skeleton") for pair in _read_json(
                                batch / "reports/summary.json", {"pairs": []}
                            )["pairs"] if pair.get("atlas") == atlas),
                            None,
                        ),
                        candidate,
                        selection["selected_index"],
                        page,
                        "saved",
                    )
                    append(source)
            else:
                summary = _read_json(batch / "reports/summary.json", {"pairs": []})
                root_names = _read_json(batch / "manifest/names.json", {})
                for pair in summary.get("pairs", []):
                    if pair.get("status") != "exact":
                        continue
                    atlas = pair["atlas"]
                    report = _match_report(batch, atlas)
                    candidate = pair.get("selected")
                    if candidate is None:
                        candidate = next((
                            key for key, value in root_names.items()
                            if Path(value).name == Path(report.get("page", "")).name
                        ), None)
                    if candidate is None:
                        skipped.append({"atlas": atlas, "reason": "exact candidate unresolved"})
                        continue
                    source = AnimationSource(
                        batch,
                        report.get("archive", summary.get("archive", batch.name)),
                        atlas,
                        pair.get("skeleton"),
                        candidate,
                        0,
                        report.get("page", root_names.get(candidate, "")),
                        "exact",
                    )
                    append(source)
    return SourceCollection(tuple(selected), tuple(duplicates), tuple(non_numeric), tuple(skipped))


def parse_animation_names(output: str) -> list[str]:
    names = []
    for line in output.splitlines():
        value = line.strip()
        if value and "\t" in value and not value.startswith(">") and value != "Name\tDuration":
            names.append(value.split("\t", 1)[0].strip())
    if not names:
        raise RuntimeError("No animations found")
    return names


def select_field_track(names: list[str]) -> str:
    return next((name for name in ("battlestand", "idle1") if name in names), names[0])


def select_cutin_track(names: list[str], field: str | None = None) -> str | None:
    for preferred in ("born_break", "born"):
        if preferred in names:
            return preferred
    born = next((name for name in names if name.startswith("born_")), None)
    if born is not None:
        return born
    candidates = [name for name in names if name != field]
    return next((name for name in candidates if not is_loop_track(name)), None)


def is_loop_track(name: str) -> bool:
    return name in {"battlestand", "idle1", "deck_idle", "idle"}


def _subprocess_env() -> dict:
    env = os.environ.copy()
    tool_dir = Path("output/.tools/ffmpeg")
    tool_dir.mkdir(parents=True, exist_ok=True)
    executable = tool_dir / "ffmpeg.exe"
    if not executable.is_file():
        try:
            os.link(get_ffmpeg_exe(), executable)
        except OSError:
            shutil.copy2(get_ffmpeg_exe(), executable)
    env["PATH"] = str(tool_dir.resolve()) + os.pathsep + env.get("PATH", "")
    return env


def _query_animations(viewer: Path, skel: Path, env: dict | None = None) -> list[str]:
    result = subprocess.run(
        [str(viewer), "query", str(skel), "--animation"],
        capture_output=True,
        text=True,
        env=env if env is not None else _subprocess_env(),
        timeout=300,
    )
    if result.returncode != 0:
        raise RuntimeError(f"Spine query failed: {result.returncode}: {result.stderr or result.stdout or ''}")
    return parse_animation_names(result.stdout or "")


def _export_webm(viewer: Path, skel: Path, atlas: Path, animation: str, output: Path, env: dict | None = None) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    result = subprocess.run([
        str(viewer), "export", str(skel), "--atlas", str(atlas),
        "-f", "Custom", "-o", str(output), "-a", animation,
        "--time", "0", "--no-progress", "--fixed-view", FIXED_VIEW,
        "--color", "#00000000",
        "--ff-format", "webm", "--ff-codec", "libvpx-vp9",
        "--ff-pixfmt", "yuva420p", "--ff-args", "-strict experimental -crf 4",
    ], env=env if env is not None else _subprocess_env(), timeout=300, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"Spine export failed: {result.returncode}: {result.stderr or result.stdout or ''}")
    if not output.is_file() or output.stat().st_size == 0:
        raise RuntimeError(f"WebM missing or empty: {output}")


def _decode_frames(webm: Path, output_dir: Path, environment: dict | None = None) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    result = subprocess.run([
        get_ffmpeg_exe(), "-y", "-c:v", "libvpx-vp9", "-i", str(webm),
        "-fps_mode", "passthrough", str(output_dir / "%06d.png"),
    ], env=environment if environment is not None else _subprocess_env(), timeout=300, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"ffmpeg frame decode failed: {result.returncode}: {result.stderr or result.stdout or ''}")


def _link_file(source: Path, destination: Path) -> None:
    try:
        os.link(source, destination)
    except OSError:
        shutil.copy2(source, destination)


def _track_complete(root: Path, kind: str, track: dict) -> bool:
    if track.get("file") != f"{kind}.webm":
        return False
    webm = root / track["file"]
    if not webm.is_file() or webm.stat().st_size == 0:
        return False
    if not isinstance(track.get("name"), str) or not track["name"]:
        return False
    if not isinstance(track.get("loop"), bool) or track["loop"] != is_loop_track(track["name"]):
        return False
    if kind == "cutin" and track["loop"]:
        return False
    if track.get("fps") != 30 or track.get("source_rect") != [0, 0, 2048, 2048]:
        return False
    if kind == "field" and (track.get("target") != "art_window" or track.get("fit") != "cover"):
        return False
    width, height = track.get("frame_width"), track.get("frame_height")
    if type(width) is not int or type(height) is not int or width <= 0 or height <= 0:
        return False
    if track.get("columns") != 4:
        return False
    pages, frames = track.get("pages"), track.get("frames")
    if not isinstance(pages, list) or not isinstance(frames, list) or not frames:
        return False
    if track.get("frame_count") != len(frames):
        return False
    expected_page_count = (len(frames) + FRAME_PAGE_SIZE - 1) // FRAME_PAGE_SIZE
    if len(pages) != expected_page_count:
        return False
    for page_index, page in enumerate(pages):
        expected_file = f"{kind}.png" if page_index == 0 else f"{kind}-{page_index + 1:02d}.png"
        start = page_index * FRAME_PAGE_SIZE
        expected_frames = list(range(start, min(start + FRAME_PAGE_SIZE, len(frames))))
        if not isinstance(page, dict) or page.get("page") != page_index:
            return False
        if page.get("file") != expected_file or page.get("frames") != expected_frames:
            return False
        sheet = root / expected_file
        if not sheet.is_file() or sheet.stat().st_size == 0:
            return False
        rows = (len(expected_frames) + track["columns"] - 1) // track["columns"]
        expected_size = (width * track["columns"], height * rows)
        try:
            with Image.open(sheet) as image:
                if image.size != expected_size:
                    return False
                image.verify()
        except (OSError, SyntaxError, ValueError):
            return False
    if track.get("image") != pages[0].get("file"):
        return False
    for index, frame in enumerate(frames):
        if not isinstance(frame, dict) or frame.get("index") != index:
            return False
        page_index, local_index = divmod(index, FRAME_PAGE_SIZE)
        expected_rect = [
            (local_index % 4) * width,
            (local_index // 4) * height,
            width,
            height,
        ]
        frame_file = frame.get("file")
        if not isinstance(frame_file, str) or Path(frame_file).name != frame_file or not frame_file.endswith(".png"):
            return False
        if frame.get("page") != page_index or frame.get("rect") != expected_rect:
            return False
        if frame.get("duration_ms") != 33:
            return False
    return True


def _manifest_complete(path: Path) -> bool:
    document = _read_json(path, None)
    if not isinstance(document, dict) or document.get("schema_version") != 2:
        return False
    if document.get("pixel_format") != "yuva420p":
        return False
    if document.get("view_size") != [2048, 2048] or document.get("view_scale") != 2:
        return False
    if document.get("crf") != 4:
        return False
    resource_id = document.get("id")
    if not isinstance(resource_id, str) or resource_id != path.parent.name or not resource_id.isdigit():
        return False
    if not isinstance(document.get("source"), dict):
        return False
    tracks = document.get("tracks")
    if not isinstance(tracks, dict) or set(tracks) not in ({"field"}, {"field", "cutin"}):
        return False
    if not isinstance(tracks["field"], dict) or not _track_complete(path.parent, "field", tracks["field"]):
        return False
    if "cutin" in tracks:
        if document.get("cutin_status") != "exported":
            return False
        return isinstance(tracks["cutin"], dict) and _track_complete(path.parent, "cutin", tracks["cutin"])
    return document.get("cutin_status") == "missing_cutin"


def _replace_directory(temporary: Path, destination: Path) -> None:
    backup = destination.with_name(f".{destination.name}.backup")
    if backup.exists():
        shutil.rmtree(backup)
    if destination.exists():
        os.replace(destination, backup)
    try:
        os.replace(temporary, destination)
    except Exception:
        if backup.exists():
            os.replace(backup, destination)
        raise
    if backup.exists():
        shutil.rmtree(backup)


def export_source(
    source: AnimationSource,
    session: ReviewSession,
    output_root: Path,
    *,
    force: bool = False,
    environment: dict | None = None,
) -> str:
    destination = output_root / source.resource_id
    if not force and _manifest_complete(destination / "animation.json"):
        return "skipped"
    session.set_filter("all")
    session.index = next(
        index for index, item in enumerate(session.filtered_items)
        if item["atlas"] == source.atlas
    )
    session.candidate_index = next(
        index for index, candidate in enumerate(session.current["candidates"])
        if candidate["signature"] == source.candidate
    )
    skel, atlas, _ = session._candidate_bundle()
    names = _query_animations(session.viewer, skel, environment)
    field = select_field_track(names)
    cutin = select_cutin_track(names, field=field)
    temporary = destination.with_name(f".{destination.name}.tmp")
    if temporary.exists():
        shutil.rmtree(temporary)
    try:
        selected_tracks = [("field", field)]
        if cutin is not None:
            selected_tracks.append(("cutin", cutin))
        tracks = {}
        rendered = {}
        for kind, animation in selected_tracks:
            if animation in rendered:
                source_kind = rendered[animation]
                source_track = tracks[source_kind]
                _link_file(temporary / f"{source_kind}.webm", temporary / f"{kind}.webm")
                track = deepcopy(source_track)
                track["file"] = f"{kind}.webm"
                track["image"] = f"{kind}.png"
                for page_index, page in enumerate(track["pages"]):
                    page_file = f"{kind}.png" if page_index == 0 else f"{kind}-{page_index + 1:02d}.png"
                    source_file = source_track["pages"][page_index]["file"]
                    _link_file(temporary / source_file, temporary / page_file)
                    page["file"] = page_file
                if kind == "field":
                    track.update({"target": "art_window", "fit": "cover"})
                else:
                    track.pop("target", None)
                    track.pop("fit", None)
                    track["loop"] = False
                tracks[kind] = track
                continue
            webm = temporary / f"{kind}.webm"
            _export_webm(session.viewer, skel, atlas, animation, webm, environment)
            frames_dir = temporary / f"{kind}-frames"
            _decode_frames(webm, frames_dir, environment)
            sheet = write_sprite_sheet(frames_dir, kind, 30, is_loop_track(animation))
            tracks[kind] = {
                **sheet,
                "name": animation,
                "file": f"{kind}.webm",
                "loop": is_loop_track(animation),
            }
            if kind == "field":
                tracks[kind].update({"target": "art_window", "fit": "cover"})
            else:
                tracks[kind]["loop"] = False
            shutil.rmtree(frames_dir)
            rendered[animation] = kind
        document = {
            "schema_version": 2,
            "pixel_format": "yuva420p",
            "view_size": [2048, 2048],
            "view_scale": 2,
            "crf": 4,
            "id": source.resource_id,
            "source": source.to_dict(),
            "cutin_status": "exported" if cutin is not None else "missing_cutin",
            "tracks": tracks,
        }
        OutputStore(temporary).write_json("animation.json", document)
        _replace_directory(temporary, destination)
    finally:
        if temporary.exists():
            shutil.rmtree(temporary)
    return "exported"


def _update_loop_metadata(path: Path) -> None:
    document = _read_json(path, None)
    if not isinstance(document, dict):
        return
    track = document.get("tracks", {}).get("field")
    if not isinstance(track, dict) or not track.get("name"):
        return
    loop = is_loop_track(track["name"])
    if track.get("loop") != loop:
        track["loop"] = loop
        OutputStore(path.parent).write_json(path.name, document)


def write_player_files(sources: list[AnimationSource], output_root: Path) -> None:
    store = OutputStore(output_root)
    existing = _read_json(output_root / "animations.json", [])
    by_id = {}
    if isinstance(existing, list):
        for document in existing:
            if not isinstance(document, dict):
                continue
            resource_id = document.get("id")
            if not isinstance(resource_id, str) or not resource_id:
                continue
            manifest = output_root / resource_id / "animation.json"
            _update_loop_metadata(manifest)
            if _manifest_complete(manifest):
                by_id[resource_id] = _read_json(manifest, None)
    for source in sources:
        manifest = output_root / source.resource_id / "animation.json"
        _update_loop_metadata(manifest)
        if _manifest_complete(manifest):
            by_id[source.resource_id] = _read_json(manifest, None)
    documents = [by_id[key] for key in sorted(by_id)]
    store.write_json("animations.json", documents)
    store.write_bytes(
        "animations.js",
        ("const animations = " + json.dumps(documents, ensure_ascii=False, indent=2) + ";\n").encode("utf-8"),
    )
    mapping_path = output_root / "id-map.json"
    mapping = _read_json(mapping_path, {})
    if not isinstance(mapping, dict):
        mapping = {}
    for source in sources:
        entry = mapping.setdefault(source.resource_id, {
            "field": {"kind": "shikigami", "id": None},
            "card_art": {"kind": "card", "id": None},
            "cutin": {"kind": "card", "id": None},
        })
        if isinstance(entry, dict):
            entry.setdefault("cutin", {"kind": "card", "id": None})
    store.write_json("id-map.json", mapping)
    store.write_bytes("index.html", _player_html().encode("utf-8"))


def _player_html() -> str:
    return """<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>BWPro 动画预览</title><style>
body{font-family:system-ui,"Microsoft YaHei",sans-serif;background:#10151d;color:#e9edf3;margin:24px}main{max-width:1200px;margin:auto}section{background:#1c2633;border-radius:10px;padding:14px;margin:14px 0}button{margin:6px 6px 6px 0;padding:7px 14px}video{display:block;width:min(100%,720px);max-height:75vh;background:#000;margin-top:10px}small{color:#aab6c5}code{color:#9fd3ff}
</style></head><body><main><h1>BWPro 动画预览</h1><p>点击“在场”播放。所有资源 ID 与 BWPro ID 的映射请编辑 <code>id-map.json</code>。</p><div id="player"></div><video id="video" controls playsinline preload="none"></video><script src="animations.js"></script><script>
const root=document.getElementById('player'),video=document.getElementById('video');
function play(item){video.src=`${item.id}/field.webm`;video.loop=!!item.tracks.field.loop;video.play();}
function playCutin(item){video.src=`${item.id}/cutin.webm`;video.loop=false;video.play();}
for(const item of animations){const section=document.createElement('section');section.innerHTML=`<strong>${item.id}</strong> <small>${item.source.archive} · ${item.source.atlas}</small><br><button>在场</button>${item.tracks.cutin?'<button>Cut-in</button>':''}`;const buttons=section.querySelectorAll('button');buttons[0].onclick=()=>play(item);if(item.tracks.cutin){buttons[1].onclick=()=>playCutin(item);}root.appendChild(section);}
</script></main></body></html>"""


def export_all(
    output_root: Path,
    destination: Path,
    *,
    atlases: tuple[str, ...] = (),
    limit: int = 0,
    force: bool = False,
    unpremultiply: bool = True,
    viewer: Path | None = None,
    workers: int = 4,
) -> dict:
    if workers < 1:
        raise ValueError("workers must be positive")
    collection = collect_animation_sources(output_root)
    sources = [source for source in collection.sources if not atlases or source.atlas in atlases]
    if limit:
        sources = sources[:limit]
    environment = _subprocess_env()
    local = threading.local()

    def export_one(source: AnimationSource) -> tuple[str, str | None, str]:
        try:
            if not hasattr(local, "sessions"):
                local.sessions = {}
            if source.batch not in local.sessions:
                resources = output_root / RESOURCE_ROOTS[source.batch.name]
                local.sessions[source.batch] = ReviewSession(
                    source.batch, resources, viewer=viewer, unpremultiply=unpremultiply
                )
            result = export_source(
                source,
                local.sessions[source.batch],
                destination,
                force=force,
                environment=environment,
            )
            document = _read_json(destination / source.resource_id / "animation.json", {})
            cutin_status = document.get("cutin_status") if isinstance(document, dict) else None
            if cutin_status not in {"exported", "missing_cutin"}:
                tracks = document.get("tracks", {}) if isinstance(document, dict) else {}
                cutin_status = "exported" if "cutin" in tracks else "missing_cutin"
            return result, None, cutin_status
        except Exception as exc:
            return "failed", f"{type(exc).__name__}: {exc}", "failed"

    succeeded = []
    results = []
    errors = []
    with ThreadPoolExecutor(max_workers=workers) as executor:
        outcomes = executor.map(export_one, sources)
        for position, (source, (result, error, cutin_status)) in enumerate(zip(sources, outcomes), 1):
            if result in {"exported", "skipped"}:
                succeeded.append(source)
            if error is not None:
                errors.append({"id": source.resource_id, "error": error})
            results.append({"id": source.resource_id, "status": result, "cutin_status": cutin_status})
            if position % 25 == 0 or position == len(sources):
                print(json.dumps({
                    "progress": position, "total": len(sources),
                    "id": source.resource_id, "status": result, "cutin_status": cutin_status,
                }, ensure_ascii=False), flush=True)
    write_player_files(succeeded, destination)
    summary = {
        "succeeded": sum(result["status"] == "exported" for result in results),
        "skipped": sum(result["status"] == "skipped" for result in results),
        "failed": sum(result["status"] not in {"exported", "skipped"} for result in results),
        "field": {
            "exported": sum(result["status"] == "exported" for result in results),
            "skipped": sum(result["status"] == "skipped" for result in results),
            "missing": 0,
            "failed": sum(result["status"] == "failed" for result in results),
        },
        "cutin": {
            "exported": sum(
                result["status"] == "exported" and result["cutin_status"] == "exported"
                for result in results
            ),
            "skipped": sum(
                result["status"] == "skipped" and result["cutin_status"] == "exported"
                for result in results
            ),
            "missing": sum(result["cutin_status"] == "missing_cutin" for result in results),
            "failed": sum(result["status"] == "failed" for result in results),
        },
        "sprite_sheet": {
            "exported": sum(result["status"] == "exported" for result in results),
            "skipped": sum(result["status"] == "skipped" for result in results),
            "missing": 0,
            "failed": sum(result["status"] == "failed" for result in results),
        },
        "errors": errors,
        "skipped_sources": list(collection.skipped),
        "duplicates": [
            source.to_dict() for source in collection.duplicates
            if not atlases or source.atlas in atlases
        ],
        "non_numeric": [
            source.to_dict() for source in collection.non_numeric
            if not atlases or source.atlas in atlases
        ],
        "results": results,
    }
    OutputStore(destination / "reports").write_json("export.json", summary)
    return summary
