from collections import Counter
from dataclasses import asdict, dataclass
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import subprocess
import tempfile

import imageio_ffmpeg

from bwp_extractor.output import OutputStore


@dataclass
class MediaRecord:
    source: str
    output: str | None
    codec: str | None
    status: str
    sha256: str | None
    error: str | None


def media_output(relative: str) -> str:
    path = PurePosixPath(relative)
    codec = path.name.split(".")[-2].lower()
    suffix = {"h264": ".mp4", "vp9": ".webm"}[codec]
    basename = path.name.rsplit(".", 2)[0] + suffix
    return str(PurePosixPath("converted/video", *path.parts[:-1], basename))


class MediaPipeline:
    VERSION = "media-v1"

    def __init__(self, output: Path, ffmpeg: str | None = None):
        self.store = OutputStore(output)
        self.ffmpeg = ffmpeg

    def run(self, source: Path) -> list[MediaRecord]:
        files = [source] if source.is_file() else sorted(
            path for path in source.rglob("*")
            if path.is_file() and path.suffix.lower() == ".usm"
        )
        root = source.parent if source.is_file() else source
        cached = self._load_cache()
        records = []
        for path in files:
            relative = path.relative_to(root).as_posix()
            parts = path.name.split(".")
            codec = parts[-2].lower() if len(parts) > 2 else None
            if codec not in {"h264", "vp9"}:
                records.append(MediaRecord(
                    relative, None, None, "unsupported", None,
                    "Unsupported USM codec tag",
                ))
            else:
                records.append(self._convert(path, relative, codec, cached.get(relative)))
        self.store.write_jsonl("manifest/media.jsonl", [asdict(record) for record in records])
        self.store.write_jsonl("manifest/animations.jsonl", [
            self._animation_record(record) for record in records
        ])
        counts = Counter(record.status for record in records)
        self.store.write_json("reports/media.json", {"status": dict(counts)})
        return records

    def _load_cache(self) -> dict[str, dict]:
        path = self.store.path("manifest/media.jsonl")
        if not path.is_file():
            return {}
        try:
            return {
                row["source"]: row
                for row in (json.loads(line) for line in path.read_text(encoding="utf-8").splitlines())
                if row.get("status") == "complete"
            }
        except (OSError, ValueError, KeyError, TypeError):
            return {}

    def _convert(
        self, source: Path, relative: str, codec: str, cached: dict | None,
    ) -> MediaRecord:
        digest = None
        try:
            output = media_output(relative)
            target = self.store.path(output)
            digest = self._sha256(source)
            if (cached and cached.get("sha256") == digest
                    and cached.get("output") == output and target.is_file()):
                return MediaRecord(relative, output, codec, "complete", digest, None)

            target.parent.mkdir(parents=True, exist_ok=True)
            fd, temporary_name = tempfile.mkstemp(
                prefix=f".{target.stem}.", suffix=target.suffix, dir=target.parent,
            )
            os.close(fd)
            os.unlink(temporary_name)
            temporary = Path(temporary_name)
            try:
                ffmpeg = self.ffmpeg or imageio_ffmpeg.get_ffmpeg_exe()
                command = [ffmpeg, "-i", str(source), "-map", "0:v:0", "-c", "copy"]
                if codec == "vp9":
                    command.extend([
                        "-bsf:v", "vp9_superframe_split", "-fflags", "-autobsf",
                    ])
                self._run_ffmpeg([*command, str(temporary)])
                self._validate_container(temporary, codec)
                self._run_ffmpeg([
                    ffmpeg, "-v", "error", "-i", str(temporary),
                    "-c", "copy", "-f", "null", "-",
                ])
                os.replace(temporary, target)
            finally:
                if temporary.exists():
                    temporary.unlink()
            return MediaRecord(relative, output, codec, "complete", digest, None)
        except Exception as error:
            return MediaRecord(relative, None, codec, "conversion_failed", digest, str(error))

    @staticmethod
    def _run_ffmpeg(command: list[str]) -> None:
        result = subprocess.run(command, capture_output=True, text=True)
        if result.returncode:
            message = result.stderr or result.stdout or f"ffmpeg exited with {result.returncode}"
            raise RuntimeError(message.strip())

    @staticmethod
    def _validate_container(path: Path, codec: str) -> None:
        header = path.read_bytes()[:12]
        valid = header[4:8] == b"ftyp" if codec == "h264" else header.startswith(b"\x1aE\xdf\xa3")
        if not valid:
            raise ValueError(f"Invalid {codec} container")

    @staticmethod
    def _sha256(path: Path) -> str:
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()

    @staticmethod
    def _animation_record(record: MediaRecord) -> dict:
        return {
            "schema_version": 1,
            "id": PurePosixPath(record.source).name.split(".", 1)[0],
            "type": "video",
            "status": record.status,
            "files": [record.output] if record.output else [],
            "source": record.source,
            "evidence": {"codec": record.codec},
            "missing": [] if record.status == "complete" else ["converted_video"],
        }
