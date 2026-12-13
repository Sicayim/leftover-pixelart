"""Minimal GIF decoder used by the tests to check the encoder independently."""
import struct


def _lzw_decode(data, min_size, npix):
    clear, eoi = 1 << min_size, (1 << min_size) + 1
    size = min_size + 1
    table = [[i] for i in range(clear)] + [[], []]
    out, prev = [], None
    pos = acc = nbits = 0
    while True:
        while nbits < size:
            if pos >= len(data):
                return out
            acc |= data[pos] << nbits
            pos += 1
            nbits += 8
        code = acc & ((1 << size) - 1)
        acc >>= size
        nbits -= size
        if code == clear:
            size = min_size + 1
            table = table[:clear + 2]
            prev = None
            continue
        if code == eoi:
            return out
        if prev is None:
            entry = table[code]
        else:
            if code < len(table):
                entry = table[code]
                new = prev + entry[:1]
            else:
                entry = prev + prev[:1]
                new = entry
            if len(table) < 4096:
                table.append(new)
                if len(table) == (1 << size) and size < 12:
                    size += 1
        out.extend(entry)
        prev = entry


def decode(data):
    """Return (width, height, [(rgba bytes, delay_cs)]). Assumes full-size frames (what our encoder writes)."""
    assert data[:6] == b"GIF89a", data[:6]
    w, h, packed, _, _ = struct.unpack_from("<HHBBB", data, 6)
    pos = 13
    gct = []
    if packed & 0x80:
        n = 2 << (packed & 7)
        gct = [tuple(data[pos + i * 3:pos + i * 3 + 3]) for i in range(n)]
        pos += 3 * n
    frames, trans, delay = [], None, 0
    while True:
        b = data[pos]
        pos += 1
        if b == 0x3B:
            return w, h, frames
        if b == 0x21:
            label = data[pos]
            pos += 1
            if label == 0xF9:
                _, pk, delay, ti = struct.unpack_from("<BBHB", data, pos)
                trans = ti if pk & 1 else None
            while data[pos]:
                pos += data[pos] + 1
            pos += 1
        elif b == 0x2C:
            _, _, fw, fh, pk = struct.unpack_from("<HHHHB", data, pos)
            pos += 9
            min_size = data[pos]
            pos += 1
            sub = bytearray()
            while data[pos]:
                sub += data[pos + 1:pos + 1 + data[pos]]
                pos += data[pos] + 1
            pos += 1
            idx = _lzw_decode(bytes(sub), min_size, fw * fh)
            assert len(idx) == fw * fh, (len(idx), fw * fh)
            rgba = bytearray()
            for i in idx:
                rgba += bytes((0, 0, 0, 0)) if i == trans else bytes(gct[i]) + b"\xff"
            frames.append((bytes(rgba), delay))
        else:
            raise ValueError(f"bad block {b:#x} at {pos}")
