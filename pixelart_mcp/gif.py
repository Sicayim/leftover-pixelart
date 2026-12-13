"""Animated GIF encoder (GIF89a), standard library only.

Frames are RGBA byte buffers of the same size. Pixels with alpha < 128 become transparent
(unless a background color is given, then everything is flattened onto it).
"""
import struct


def _quantize(frames, background):
    """Map every pixel to a palette index. Returns (palette, index_frames, transparent_index)."""
    import sys
    from array import array
    words = []
    for f in frames:
        a = array("I")
        a.frombytes(bytes(f))
        if sys.byteorder == "big":
            a.byteswap()
        words.append(a)  # each value: r | g << 8 | b << 16 | alpha << 24

    def to_rgb(v):
        r, g, b, al = v & 255, (v >> 8) & 255, (v >> 16) & 255, v >> 24
        if background is not None:
            br, bgc, bb = background
            return ((r * al + br * (255 - al)) // 255, (g * al + bgc * (255 - al)) // 255,
                    (b * al + bb * (255 - al)) // 255)
        return (r, g, b)

    use_transparency = background is None and any(min(w) >> 24 < 128 for w in words if len(w))
    distinct = set()
    for w in words:
        distinct.update(w)
    limit = 255 if use_transparency else 256
    shift = 0
    while True:
        mask = (0xFF << shift) & 0xFF
        colors = {}
        lookup = {}
        ok = True
        for v in distinct:
            if use_transparency and v >> 24 < 128:
                lookup[v] = 0
                continue
            c = to_rgb(v)
            if shift:
                c = (c[0] & mask, c[1] & mask, c[2] & mask)
            k = colors.get(c)
            if k is None:
                if len(colors) >= limit:
                    ok = False
                    break
                k = len(colors) + (1 if use_transparency else 0)
                colors[c] = k
            lookup[v] = k
        if ok:
            break
        shift += 1  # too many colors: drop precision and try again
    out = [bytes(map(lookup.__getitem__, w)) for w in words]
    palette = [(0, 0, 0)] if use_transparency else []
    palette += sorted(colors, key=colors.get)
    return palette, out, (0 if use_transparency else None)


def _lzw(indices, min_size):
    clear = 1 << min_size
    eoi = clear + 1
    out = bytearray()
    acc = 0
    nbits = 0

    def emit(code, size):
        nonlocal acc, nbits
        acc |= code << nbits
        nbits += size
        while nbits >= 8:
            out.append(acc & 0xFF)
            acc >>= 8
            nbits -= 8

    size = min_size + 1
    table = {}
    next_code = eoi + 1
    emit(clear, size)
    if not indices:
        emit(eoi, size)
    else:
        prefix = indices[0]
        for k in indices[1:]:
            key = (prefix << 8) | k
            code = table.get(key)
            if code is not None:
                prefix = code
                continue
            emit(prefix, size)
            if next_code < 4096:
                table[key] = next_code
                next_code += 1
                if next_code > (1 << size) and size < 12:
                    size += 1
            else:
                emit(clear, size)
                table = {}
                next_code = eoi + 1
                size = min_size + 1
            prefix = k
        emit(prefix, size)
        emit(eoi, size)
    if nbits:
        out.append(acc & 0xFF)
    return bytes(out)


def _blocks(data):
    out = bytearray()
    for i in range(0, len(data), 255):
        chunk = data[i:i + 255]
        out.append(len(chunk))
        out += chunk
    out.append(0)
    return bytes(out)


def encode(width, height, frames, durations_ms, background=None, loop=0):
    """Encode RGBA frames as an animated GIF. background: (r, g, b) to flatten onto, or None for transparency."""
    if not frames:
        raise ValueError("no frames")
    palette, idx_frames, transparent = _quantize(frames, background)
    bits = 1
    while (1 << bits) < max(2, len(palette)):
        bits += 1
    min_size = max(2, bits)
    table_size = 1 << bits
    pal = bytearray()
    for c in palette:
        pal += bytes(c)
    pal += b"\x00" * (3 * table_size - len(pal))

    out = bytearray(b"GIF89a")
    out += struct.pack("<HHBBB", width, height, 0x80 | 0x70 | (bits - 1), 0, 0)
    out += pal
    if len(frames) > 1:
        out += b"\x21\xFF\x0BNETSCAPE2.0\x03\x01" + struct.pack("<H", loop) + b"\x00"
    for idx, dur in zip(idx_frames, durations_ms):
        delay = max(2, round(dur / 10))  # centiseconds; browsers treat < 2 as 10
        disposal = 2 if transparent is not None else 1
        packed = (disposal << 2) | (1 if transparent is not None else 0)
        out += struct.pack("<BBBBHBB", 0x21, 0xF9, 4, packed, delay, transparent or 0, 0)
        out += struct.pack("<BHHHHB", 0x2C, 0, 0, width, height, 0)
        out.append(min_size)
        out += _blocks(_lzw(idx, min_size))
    out.append(0x3B)
    return bytes(out)
