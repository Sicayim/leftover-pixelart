"""Minimal PNG encoder/decoder using only the standard library.

Images are handled as (width, height, bytearray of RGBA bytes).
"""
import struct
import zlib

_SIG = b"\x89PNG\r\n\x1a\n"


def _chunk(kind: bytes, data: bytes) -> bytes:
    return (struct.pack(">I", len(data)) + kind + data
            + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF))


def encode(width: int, height: int, rgba: bytes) -> bytes:
    """Encode RGBA pixels as a PNG file (color type 6, 8 bits)."""
    stride = width * 4
    raw = bytearray()
    for y in range(height):
        raw.append(0)  # filter: none
        raw += rgba[y * stride:(y + 1) * stride]
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return (_SIG + _chunk(b"IHDR", ihdr)
            + _chunk(b"IDAT", zlib.compress(bytes(raw), 9))
            + _chunk(b"IEND", b""))


def write(path, width: int, height: int, rgba: bytes) -> None:
    with open(path, "wb") as f:
        f.write(encode(width, height, rgba))


def _paeth(a, b, c):
    p = a + b - c
    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    return b if pb <= pc else c


def decode(data: bytes):
    """Decode a PNG into (width, height, RGBA bytearray).

    Supports all color types at bit depths 1-16, non-interlaced and Adam7.
    """
    if data[:8] != _SIG:
        raise ValueError("not a PNG file")
    pos = 8
    idat = bytearray()
    palette = None
    trns = None
    width = height = depth = ctype = interlace = None
    while pos < len(data):
        (length,) = struct.unpack(">I", data[pos:pos + 4])
        kind = data[pos + 4:pos + 8]
        body = data[pos + 8:pos + 8 + length]
        pos += 12 + length
        if kind == b"IHDR":
            width, height, depth, ctype, _, _, interlace = struct.unpack(">IIBBBBB", body)
        elif kind == b"PLTE":
            palette = [tuple(body[i:i + 3]) for i in range(0, len(body), 3)]
        elif kind == b"tRNS":
            trns = bytes(body)
        elif kind == b"IDAT":
            idat += body
        elif kind == b"IEND":
            break
    if width is None:
        raise ValueError("PNG has no IHDR chunk")
    channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[ctype]
    bpp_bits = channels * depth
    bpp = max(1, bpp_bits // 8)
    raw = zlib.decompress(bytes(idat))
    out = bytearray(width * height * 4)

    def unfilter(w, h, offset):
        stride = (w * bpp_bits + 7) // 8
        rows = []
        prev = bytearray(stride)
        for _ in range(h):
            ftype = raw[offset]
            line = bytearray(raw[offset + 1:offset + 1 + stride])
            offset += 1 + stride
            if ftype == 1:
                for i in range(bpp, stride):
                    line[i] = (line[i] + line[i - bpp]) & 0xFF
            elif ftype == 2:
                for i in range(stride):
                    line[i] = (line[i] + prev[i]) & 0xFF
            elif ftype == 3:
                for i in range(stride):
                    left = line[i - bpp] if i >= bpp else 0
                    line[i] = (line[i] + ((left + prev[i]) >> 1)) & 0xFF
            elif ftype == 4:
                for i in range(stride):
                    left = line[i - bpp] if i >= bpp else 0
                    upleft = prev[i - bpp] if i >= bpp else 0
                    line[i] = (line[i] + _paeth(left, prev[i], upleft)) & 0xFF
            rows.append(line)
            prev = line
        return rows, offset

    def samples(line, w):
        """Yield per-pixel tuples of channel values scaled to 0-255 (or raw index)."""
        if depth == 8:
            for x in range(w):
                yield line[x * channels:(x + 1) * channels]
        elif depth == 16:
            for x in range(w):
                yield bytes(line[(x * channels + c) * 2] for c in range(channels))
        else:  # 1, 2, 4 bits; only gray or palette (single channel)
            per_byte = 8 // depth
            mask = (1 << depth) - 1
            for x in range(w):
                byte = line[x // per_byte]
                shift = 8 - depth * (x % per_byte + 1)
                v = (byte >> shift) & mask
                if ctype == 0:
                    v = v * 255 // mask
                yield (v,)

    trns_gray = trns_rgb = None
    if trns and ctype == 0:
        trns_gray = struct.unpack(">H", trns[:2])[0]
    if trns and ctype == 2:
        trns_rgb = struct.unpack(">HHH", trns[:6])

    def to_rgba(px, raw_px_line, x):
        if ctype == 6:
            return px[0], px[1], px[2], px[3]
        if ctype == 2:
            a = 255
            if trns_rgb is not None and depth == 8 and tuple(px) == trns_rgb:
                a = 0
            return px[0], px[1], px[2], a
        if ctype == 3:
            i = px[0]
            r, g, b = palette[i] if palette and i < len(palette) else (0, 0, 0)
            a = trns[i] if trns and i < len(trns) else 255
            return r, g, b, a
        if ctype == 4:
            return px[0], px[0], px[0], px[1]
        # gray
        a = 255
        if trns_gray is not None and depth == 8 and px[0] == trns_gray:
            a = 0
        return px[0], px[0], px[0], a

    if not interlace:
        rows, _ = unfilter(width, height, 0)
        for y, line in enumerate(rows):
            for x, px in enumerate(samples(line, width)):
                r, g, b, a = to_rgba(px, line, x)
                i = (y * width + x) * 4
                out[i:i + 4] = bytes((r, g, b, a))
    else:
        passes = [(0, 0, 8, 8), (4, 0, 8, 8), (0, 4, 4, 8), (2, 0, 4, 4),
                  (0, 2, 2, 4), (1, 0, 2, 2), (0, 1, 1, 2)]
        offset = 0
        for x0, y0, dx, dy in passes:
            w = (width - x0 + dx - 1) // dx
            h = (height - y0 + dy - 1) // dy
            if w <= 0 or h <= 0:
                continue
            rows, offset = unfilter(w, h, offset)
            for j, line in enumerate(rows):
                for k, px in enumerate(samples(line, w)):
                    r, g, b, a = to_rgba(px, line, k)
                    x, y = x0 + k * dx, y0 + j * dy
                    i = (y * width + x) * 4
                    out[i:i + 4] = bytes((r, g, b, a))
    return width, height, out


def read(path):
    with open(path, "rb") as f:
        return decode(f.read())
