from pathlib import Path

import pytest
from PIL import Image

from bwp_extractor.animation_sheets import (
    FRAME_PAGE_SIZE,
    natural_frame_paths,
    write_sprite_sheet,
)


def make_frame(path: Path, index: int, size: tuple[int, int] = (8, 12)) -> None:
    image = Image.new("RGBA", size, (0, 0, 0, 0))
    image.putpixel((0, 0), (index, 255 - index, index * 3 % 256, 255))
    image.save(path)
    image.close()


def test_natural_frame_paths_sorts_png_names_numerically(tmp_path):
    for name in ("10.png", "frame2.png", "1.png", "frame10.png", "2.png", "frame1.png"):
        make_frame(tmp_path / name, 1)

    assert [path.name for path in natural_frame_paths(tmp_path)] == [
        "1.png",
        "2.png",
        "10.png",
        "frame1.png",
        "frame2.png",
        "frame10.png",
    ]


def test_write_sprite_sheet_paginates_frames_and_writes_metadata(tmp_path):
    frames_dir = tmp_path / "frames"
    frames_dir.mkdir()
    for index in (10, 2, 18, 1, 15, 7, 3, 17, 4, 12, 9, 5, 16, 6, 13, 8, 14, 11):
        make_frame(frames_dir / f"{index}.png", index)

    metadata = write_sprite_sheet(frames_dir, "cutin", 30, False)

    assert FRAME_PAGE_SIZE == 16
    assert metadata["name"] == "cutin"
    assert metadata["file"] == "cutin.png"
    assert metadata["image"] == "cutin.png"
    assert metadata["frame_width"] == 8
    assert metadata["frame_height"] == 12
    assert metadata["columns"] == 4
    assert metadata["frame_count"] == 18
    assert metadata["fps"] == 30
    assert metadata["loop"] is False
    assert metadata["source_rect"] == [0, 0, 2048, 2048]
    assert metadata["pages"] == [
        {"page": 0, "file": "cutin.png", "frames": list(range(16))},
        {"page": 1, "file": "cutin-02.png", "frames": [16, 17]},
    ]
    assert metadata["frames"][0] == {
        "file": "1.png",
        "page": 0,
        "rect": [0, 0, 8, 12],
        "duration_ms": 33,
        "index": 0,
    }
    assert metadata["frames"][4]["rect"] == [0, 12, 8, 12]
    assert metadata["frames"][16] == {
        "file": "17.png",
        "page": 1,
        "rect": [0, 0, 8, 12],
        "duration_ms": 33,
        "index": 16,
    }

    with Image.open(tmp_path / "cutin.png") as first_page:
        assert first_page.size == (32, 48)
        assert first_page.getpixel((0, 0)) == (1, 254, 3, 255)
        assert first_page.getpixel((8, 0)) == (2, 253, 6, 255)
    with Image.open(tmp_path / "cutin-02.png") as second_page:
        assert second_page.size == (32, 12)
        assert second_page.getpixel((0, 0)) == (17, 238, 51, 255)
        assert second_page.getpixel((8, 0)) == (18, 237, 54, 255)


def test_write_sprite_sheet_saves_pages_with_fast_png_compression(
    tmp_path, monkeypatch
):
    make_frame(tmp_path / "1.png", 1)
    original_save = Image.Image.save
    sheet_save_params = []

    def recording_save(image, fp, format=None, **params):
        if Path(fp).name == "cutin.png":
            sheet_save_params.append(params)
        return original_save(image, fp, format=format, **params)

    monkeypatch.setattr(Image.Image, "save", recording_save)
    write_sprite_sheet(tmp_path, "cutin", 30, False)

    assert sheet_save_params == [{"compress_level": 1}]


def test_write_sprite_sheet_rejects_empty_directory(tmp_path):
    with pytest.raises(ValueError):
        write_sprite_sheet(tmp_path, "cutin", 30, False)


def test_write_sprite_sheet_rejects_non_png_files(tmp_path):
    make_frame(tmp_path / "1.png", 1)
    (tmp_path / "notes.txt").write_text("not a frame", encoding="utf-8")

    with pytest.raises(ValueError):
        write_sprite_sheet(tmp_path, "cutin", 30, False)


def test_write_sprite_sheet_rejects_mismatched_frame_sizes(tmp_path):
    make_frame(tmp_path / "1.png", 1)
    make_frame(tmp_path / "2.png", 2, size=(9, 12))

    with pytest.raises(ValueError):
        write_sprite_sheet(tmp_path, "cutin", 30, False)
