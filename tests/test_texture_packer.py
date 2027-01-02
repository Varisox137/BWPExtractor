import pytest
from PIL import Image

from bwp_extractor.texture_packer import parse_texture_atlas, render_packed_frame


PLIST = b'''<?xml version="1.0"?><plist><dict>
<key>frames</key><dict><key>demo.png</key><dict>
<key>spriteOffset</key><string>{2,3}</string>
<key>spriteSize</key><string>{2,2}</string>
<key>spriteSourceSize</key><string>{5,6}</string>
<key>textureRect</key><string>{{7,11},{2,3}}</string>
<key>textureRotated</key><true/>
</dict></dict>
<key>metadata</key><dict><key>textureFileName</key><string>demo.png</string>
<key>size</key><string>{20,20}</string></dict>
</dict></plist>'''


def make_texture():
    texture = Image.new("RGBA", (20, 20), (0, 0, 0, 0))
    texture.putpixel((7, 11), (255, 0, 0, 255))
    texture.putpixel((8, 13), (0, 255, 0, 255))
    return texture


def test_parse_and_render_rotated_frame():
    atlas = parse_texture_atlas(PLIST)
    frame = atlas.frames[0]
    assert frame.name == "demo.png"
    assert frame.rect == (7, 11, 2, 3)
    assert frame.rotated is True
    assert frame.offset == (2, 3)
    assert frame.size == (2, 2)
    assert frame.source_size == (5, 6)
    assert atlas.texture_name == "demo.png"
    assert atlas.texture_size == (20, 20)

    result = render_packed_frame(make_texture(), frame)
    assert result.size == (5, 6)
    assert result.getpixel((2, 4)) == (255, 0, 0, 255)
    assert result.getpixel((4, 3)) == (0, 255, 0, 255)
    assert result.getpixel((0, 0)) == (0, 0, 0, 0)


def test_render_unrotated_frame_does_not_swap_dimensions():
    plist = PLIST.replace(b"<true/>", b"<false/>").replace(
        b"<key>spriteSize</key><string>{2,2}</string>",
        b"<key>spriteSize</key><string>{2,3}</string>",
    )
    frame = parse_texture_atlas(plist).frames[0]

    result = render_packed_frame(make_texture(), frame)

    assert result.size == (5, 6)
    assert result.getpixel((2, 3)) == (255, 0, 0, 255)
    assert result.getpixel((3, 5)) == (0, 255, 0, 255)
    assert result.getpixel((0, 0)) == (0, 0, 0, 0)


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
