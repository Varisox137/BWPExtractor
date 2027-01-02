import xml.etree.ElementTree as ET

import pytest
from PIL import Image

from bwp_extractor.texture_packer import parse_texture_atlas, render_packed_frame


PLIST = b'''<?xml version="1.0"?><plist><dict>
<key>frames</key><dict><key>demo.png</key><dict>
<key>spriteOffset</key><string>{1,-1}</string>
<key>spriteSize</key><string>{2,3}</string>
<key>spriteSourceSize</key><string>{6,7}</string>
<key>textureRect</key><string>{{7,11},{2,3}}</string>
<key>textureRotated</key><true/>
</dict></dict>
<key>metadata</key><dict><key>textureFileName</key><string>demo.png</string>
<key>size</key><string>{20,20}</string></dict>
</dict></plist>'''


def make_texture():
    texture = Image.new("RGBA", (20, 20), (0, 0, 0, 0))
    texture.putpixel((7, 11), (200, 100, 50, 128))
    texture.putpixel((8, 12), (0, 255, 0, 255))
    return texture


def test_parse_and_render_rotated_frame():
    atlas = parse_texture_atlas(PLIST)
    frame = atlas.frames[0]
    assert frame.name == "demo.png"
    assert frame.rect == (7, 11, 2, 3)
    assert frame.rotated is True
    assert frame.offset == (1, -1)
    assert frame.size == (2, 3)
    assert frame.source_size == (6, 7)
    assert atlas.texture_name == "demo.png"
    assert atlas.texture_size == (20, 20)

    result = render_packed_frame(make_texture(), frame)
    assert result.size == (6, 7)
    assert result.getpixel((3, 5)) == (200, 100, 50, 128)
    assert result.getpixel((4, 4)) == (0, 255, 0, 255)
    assert result.getpixel((0, 0)) == (0, 0, 0, 0)


def test_parse_and_render_fractional_offset_preserves_geometry():
    plist = PLIST.replace(
        b"<key>spriteOffset</key><string>{1,-1}</string>",
        b"<key>spriteOffset</key><string>{17.5,0}</string>",
    ).replace(
        b"<key>spriteSourceSize</key><string>{6,7}</string>",
        b"<key>spriteSourceSize</key><string>{44,30}</string>",
    )

    atlas = parse_texture_atlas(plist)
    frame = atlas.frames[0]
    result = render_packed_frame(make_texture(), frame)

    assert frame.offset == (17.5, 0)
    assert frame.rect == (7, 11, 2, 3)
    assert frame.size == (2, 3)
    assert frame.source_size == (44, 30)
    assert all(
        isinstance(value, int)
        for value in (*frame.rect, *frame.size, *frame.source_size)
    )
    assert result.size == (44, 30)
    assert result.getpixel((38, 16)) == (200, 100, 50, 128)
    assert result.getpixel((39, 15)) == (0, 255, 0, 255)


def test_render_unrotated_frame_does_not_swap_dimensions():
    plist = PLIST.replace(b"<true/>", b"<false/>")
    frame = parse_texture_atlas(plist).frames[0]

    result = render_packed_frame(make_texture(), frame)

    assert result.size == (6, 7)
    assert result.getpixel((3, 3)) == (200, 100, 50, 128)
    assert result.getpixel((4, 4)) == (0, 255, 0, 255)
    assert result.getpixel((0, 0)) == (0, 0, 0, 0)


def test_packed_sprite_size_mismatch_fails_explicitly():
    plist = PLIST.replace(
        b"<key>spriteSize</key><string>{2,3}</string>",
        b"<key>spriteSize</key><string>{9,9}</string>",
    )
    frame = parse_texture_atlas(plist).frames[0]

    with pytest.raises(ValueError, match="Packed sprite size mismatch"):
        render_packed_frame(make_texture(), frame)


def test_malformed_xml_fails_explicitly():
    with pytest.raises(ET.ParseError):
        parse_texture_atlas(b"<plist><dict>")


def test_missing_frames_fails_explicitly():
    plist = b'''<?xml version="1.0"?><plist><dict>
<key>metadata</key><dict><key>textureFileName</key><string>demo.png</string>
<key>size</key><string>{20,20}</string></dict>
</dict></plist>'''

    with pytest.raises(ValueError, match="frames"):
        parse_texture_atlas(plist)


def test_empty_frame_name_fails_explicitly():
    plist = PLIST.replace(b"<key>demo.png</key><dict>", b"<key></key><dict>")

    with pytest.raises(ValueError, match="frame name"):
        parse_texture_atlas(plist)


def test_empty_texture_name_fails_explicitly():
    plist = PLIST.replace(
        b"<key>textureFileName</key><string>demo.png</string>",
        b"<key>textureFileName</key><string></string>",
    )

    with pytest.raises(ValueError, match="texture_name"):
        parse_texture_atlas(plist)


@pytest.mark.parametrize("size", [b"{0,20}", b"{20,-1}"])
def test_non_positive_texture_size_fails_explicitly(size):
    plist = PLIST.replace(
        b"<key>size</key><string>{20,20}</string>",
        b"<key>size</key><string>" + size + b"</string>",
    )

    with pytest.raises(ValueError, match="texture_size"):
        parse_texture_atlas(plist)
