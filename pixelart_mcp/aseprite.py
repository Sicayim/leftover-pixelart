"""Write .aseprite files directly (no Aseprite install needed).

Follows the official spec: https://github.com/aseprite/aseprite/blob/main/docs/ase-file-specs.md
Sprites are written in RGBA mode with one layer chunk per layer, one cel per
non-empty layer/frame (cropped to its content), the palette, and optional tags.
"""
import struct
import zlib

from .canvas import BLEND_MODES


def _string(s: str) -> bytes:
    b = s.encode("utf-8")
    return struct.pack("<H", len(b)) + b


def _chunk(ctype: int, data: bytes) -> bytes:
    return struct.pack("<IH", len(data) + 6, ctype) + data


def _bbox(buf, w, h):
    xs, ys = [], []
    for y in range(h):
        row = y * w * 4
        for x in range(w):
            if buf[row + x * 4 + 3]:
                xs.append(x)
                ys.append(y)
    if not xs:
        return None
    return min(xs), min(ys), max(xs) + 1, max(ys) + 1


def _cel_chunk(layer_index, buf, w, h):
    box = _bbox(buf, w, h)
    if box is None:
        return None
    x0, y0, x1, y1 = box
    pixels = bytearray()
    for y in range(y0, y1):
        pixels += buf[(y * w + x0) * 4:(y * w + x1) * 4]
    data = struct.pack("<HhhBHh5x", layer_index, x0, y0, 255, 2, 0)
    data += struct.pack("<HH", x1 - x0, y1 - y0) + zlib.compress(bytes(pixels))
    return _chunk(0x2005, data)


def encode(sprite, tags=None) -> bytes:
    """Encode a canvas.Sprite as .aseprite bytes.

    tags: optional list of {"name", "from", "to", "direction"} (direction: forward,
    reverse, pingpong).
    """
    w, h = sprite.width, sprite.height
    if tags is None:
        tags = getattr(sprite, "tags", None) or None
    frames_bytes = []
    for fi, frame in enumerate(sprite.frames):
        chunks = []
        if fi == 0:
            # Color profile: sRGB
            chunks.append(_chunk(0x2007, struct.pack("<HHI8x", 1, 0, 0)))
            pal = list(sprite.palette) or [(0, 0, 0, 255)]
            pal_data = struct.pack("<III8x", len(pal), 0, len(pal) - 1)
            for (r, g, b, a) in pal:
                pal_data += struct.pack("<HBBBB", 0, r, g, b, a)
            chunks.append(_chunk(0x2019, pal_data))
            for layer in sprite.layers:
                flags = 2 | (1 if layer.get("visible", True) else 0)
                data = struct.pack("<HHHHHHB3x", flags, 0, 0, 0, 0, BLEND_MODES.get(layer.get("blend", "normal"), 0),
                                   layer.get("opacity", 255))
                chunks.append(_chunk(0x2004, data + _string(layer["name"])))
            if tags:
                dirs = {"forward": 0, "reverse": 1, "pingpong": 2}
                tdata = struct.pack("<H8x", len(tags))
                for t in tags:
                    # from, to, direction, repeat, 6 reserved, deprecated RGB, 1 extra
                    tdata += struct.pack("<HHBH6xBBBx", int(t["from"]), int(t["to"]),
                                         dirs.get(t.get("direction", "forward"), 0), 0, 0, 0, 0)
                    tdata += _string(t["name"])
                chunks.append(_chunk(0x2018, tdata))
        for li, cel in enumerate(frame["cels"]):
            c = _cel_chunk(li, cel, w, h)
            if c is not None:
                chunks.append(c)
        body = b"".join(chunks)
        n = len(chunks)
        header = struct.pack("<IHHH2xI", 16 + len(body), 0xF1FA, min(n, 0xFFFF),
                             int(frame["duration"]), n)
        frames_bytes.append(header + body)

    frames_blob = b"".join(frames_bytes)
    total = 128 + len(frames_blob)
    speed = int(sprite.frames[0]["duration"])
    header = struct.pack("<IHHHHHIHII", total, 0xA5E0, len(sprite.frames), w, h, 32, 1, speed, 0, 0)
    header += struct.pack("<B3xHBBhhHH", 0, len(sprite.palette) or 1, 1, 1, 0, 0, 16, 16)
    header += b"\x00" * (128 - len(header))
    assert len(header) == 128
    return header + frames_blob


def write(path, sprite, tags=None):
    with open(path, "wb") as f:
        f.write(encode(sprite, tags))
