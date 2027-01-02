import re
from pathlib import Path

from PIL import Image


FRAME_PAGE_SIZE = 16
_COLUMNS = 4


def natural_frame_paths(directory: Path) -> list[Path]:
    paths = [path for path in directory.iterdir() if path.is_file()]
    if any(path.suffix.lower() != ".png" for path in paths):
        raise ValueError("Frame directory must contain only PNG files")
    if not paths:
        raise ValueError("Frame directory contains no PNG frames")
    return sorted(
        paths,
        key=lambda path: [
            int(part) if part.isdigit() else part.casefold()
            for part in re.split(r"(\d+)", path.stem)
        ],
    )


def write_sprite_sheet(frames_dir: Path, stem: str, fps: int, loop: bool) -> dict:
    frame_paths = natural_frame_paths(frames_dir)
    frame_size = None
    for path in frame_paths:
        with Image.open(path) as image:
            if frame_size is None:
                frame_size = image.size
            elif image.size != frame_size:
                raise ValueError("All frames must have the same dimensions")

    frame_width, frame_height = frame_size
    output_dir = frames_dir.parent
    frame_entries = []
    pages = []
    page_files = []

    for page, start in enumerate(range(0, len(frame_paths), FRAME_PAGE_SIZE)):
        page_paths = frame_paths[start : start + FRAME_PAGE_SIZE]
        filename = f"{stem}.png" if page == 0 else f"{stem}-{page + 1:02d}.png"
        page_files.append(filename)
        rows = (len(page_paths) + _COLUMNS - 1) // _COLUMNS
        with Image.new(
            "RGBA",
            (frame_width * _COLUMNS, frame_height * rows),
            (0, 0, 0, 0),
        ) as sheet:
            for local_index, path in enumerate(page_paths):
                index = start + local_index
                x = (local_index % _COLUMNS) * frame_width
                y = (local_index // _COLUMNS) * frame_height
                with Image.open(path) as source:
                    with source.convert("RGBA") as frame:
                        sheet.paste(frame, (x, y))
                frame_entries.append(
                    {
                        "file": path.name,
                        "page": page,
                        "rect": [x, y, frame_width, frame_height],
                        "duration_ms": round(1000 / fps),
                        "index": index,
                    }
                )
            sheet.save(output_dir / filename, compress_level=1)
        pages.append(
            {
                "page": page,
                "file": filename,
                "frames": list(range(start, start + len(page_paths))),
            }
        )

    return {
        "name": stem,
        "file": page_files[0],
        "image": page_files[0],
        "frame_width": frame_width,
        "frame_height": frame_height,
        "columns": _COLUMNS,
        "frame_count": len(frame_paths),
        "fps": fps,
        "loop": loop,
        "source_rect": [0, 0, 2048, 2048],
        "pages": pages,
        "frames": frame_entries,
    }
