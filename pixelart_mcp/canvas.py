"""Sprite model: frames x layers of RGBA pixel buffers, plus drawing operations."""
import base64
import zlib

TRANSPARENT = (0, 0, 0, 0)

# Characters used for palette indexes in draw_rows / get_pixels when no legend is given.
INDEX_CHARS = "0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"

# Layer blend modes (the same names and numbers Aseprite uses).
BLEND_MODES = {"normal": 0, "multiply": 1, "screen": 2, "overlay": 3, "darken": 4, "lighten": 5,
               "difference": 10, "add": 16, "subtract": 17}
TAG_DIRECTIONS = ("forward", "reverse", "pingpong")


class SpriteError(ValueError):
    """An error caused by bad input from the caller; shown to the AI as a tool error."""


def parse_color(value, palette=None):
    """Turn a color spec into an (r, g, b, a) tuple.

    Accepts '#rgb', '#rrggbb', '#rrggbbaa' (with or without '#'), a palette index
    (int or digit string like '3'), '[r,g,b]' / '[r,g,b,a]' lists, or 'transparent'.
    """
    if isinstance(value, bool):
        raise SpriteError(f"invalid color {value!r}")
    if isinstance(value, int):
        return _palette_color(value, palette)
    if isinstance(value, (list, tuple)):
        if len(value) not in (3, 4):
            raise SpriteError(f"invalid color {value!r}: need [r,g,b] or [r,g,b,a]")
        vals = [max(0, min(255, int(v))) for v in value]
        return tuple(vals) if len(vals) == 4 else (*vals, 255)
    if not isinstance(value, str):
        raise SpriteError(f"invalid color {value!r}")
    raw = value.strip()
    if palette and len(raw) == 1 and raw in INDEX_CHARS and INDEX_CHARS.index(raw) < len(palette):
        # single palette character, same as in draw_rows ('a' = index 10)
        return _palette_color(INDEX_CHARS.index(raw), palette)
    s = raw.lower()
    if s in ("transparent", "none", "clear", "erase"):
        return TRANSPARENT
    if s.isdigit() and not s.startswith("#"):
        if palette and len(s) <= 3:
            return _palette_color(int(s), palette)
    h = s[1:] if s.startswith("#") else s
    try:
        if len(h) == 3:
            return (int(h[0] * 2, 16), int(h[1] * 2, 16), int(h[2] * 2, 16), 255)
        if len(h) == 4:
            return (int(h[0] * 2, 16), int(h[1] * 2, 16), int(h[2] * 2, 16), int(h[3] * 2, 16))
        if len(h) == 6:
            return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), 255)
        if len(h) == 8:
            return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), int(h[6:8], 16))
    except ValueError:
        pass
    raise SpriteError(f"invalid color {value!r}: use '#rrggbb', '#rrggbbaa', a palette index or 'transparent'")


def _palette_color(index, palette):
    if not palette:
        raise SpriteError("palette index used but the sprite has no palette; call set_palette first")
    if not 0 <= index < len(palette):
        raise SpriteError(f"palette index {index} out of range 0..{len(palette) - 1}")
    return tuple(palette[index])


def color_hex(c):
    r, g, b, a = c
    return f"#{r:02x}{g:02x}{b:02x}" + ("" if a == 255 else f"{a:02x}")


class Sprite:
    def __init__(self, name, width, height):
        self.name = name
        self.width = width
        self.height = height
        self.palette = []  # list of (r,g,b,a)
        self.layers = [{"name": "Layer 1", "visible": True, "opacity": 255}]
        self.frames = [{"duration": 100, "cels": [self._blank()]}]
        self.tags = []  # [{"name", "from", "to", "direction"}], frame ranges like Aseprite tags
        self.history = []
        self.future = []
        self._pool = {}  # undo snapshots share identical cels: (len, crc) -> bytes
        self._enc = {}   # saved cels: (len, crc) -> compressed base64, so saving skips unchanged cels

    # ---- basics -------------------------------------------------------
    def _blank(self):
        return bytearray(self.width * self.height * 4)

    def _frozen(self, cel):
        # undo keeps cels as shared read-only bytes: unchanged cels cost nothing per step,
        # which matters for big canvases with many frames
        key = (len(cel), zlib.crc32(cel))
        b = self._pool.get(key)
        if b is None or b != cel:
            b = bytes(cel)
            self._pool[key] = b
        return b

    def _state(self):
        frames = [{"duration": f["duration"], "cels": [self._frozen(c) for c in f["cels"]]} for f in self.frames]
        return ([tuple(c) for c in self.palette], [dict(l) for l in self.layers], frames,
                self.width, self.height, [dict(t) for t in self.tags])

    def _restore(self, st):
        pal, layers, frames, self.width, self.height, tags = st
        self.palette = list(pal)
        self.layers = [dict(l) for l in layers]
        self.frames = [{"duration": f["duration"], "cels": [bytearray(c) for c in f["cels"]]} for f in frames]
        self.tags = [dict(t) for t in tags]

    def _prune_pool(self):
        if len(self._pool) < 256:
            return
        live = {id(c) for st in self.history + self.future for f in st[2] for c in f["cels"]}
        self._pool = {k: b for k, b in self._pool.items() if id(b) in live}

    def snapshot(self):
        """Save state for undo (kept to the last 50 steps)."""
        self.history.append(self._state())
        del self.history[:-50]
        self.future.clear()
        self._prune_pool()

    def rollback(self):
        """Drop the last snapshot and restore it (used when an edit fails halfway)."""
        self._restore(self.history.pop())

    def undo(self):
        if not self.history:
            raise SpriteError("nothing to undo")
        self.future.append(self._state())
        self.rollback()

    def redo(self):
        if not self.future:
            raise SpriteError("nothing to redo")
        self.history.append(self._state())
        self._restore(self.future.pop())

    def frame_index(self, frame):
        n = len(self.frames)
        f = n + frame if frame < 0 else frame
        if not 0 <= f < n:
            raise SpriteError(f"frame {frame} out of range 0..{n - 1}")
        return f

    def layer_index(self, layer):
        if isinstance(layer, str) and not layer.lstrip("-").isdigit():
            for i, l in enumerate(self.layers):
                if l["name"] == layer:
                    return i
            raise SpriteError(f"no layer named {layer!r}; layers: {[l['name'] for l in self.layers]}")
        i = int(layer)
        n = len(self.layers)
        i = n + i if i < 0 else i
        if not 0 <= i < n:
            raise SpriteError(f"layer {layer} out of range 0..{n - 1}")
        return i

    def cel(self, frame, layer):
        return self.frames[self.frame_index(frame)]["cels"][self.layer_index(layer)]

    # ---- frames & layers ---------------------------------------------
    def add_frame(self, copy_from=None, duration=None, at=None):
        if copy_from is None:
            cels = [self._blank() for _ in self.layers]
            dur = self.frames[-1]["duration"]
        else:
            src = self.frames[self.frame_index(copy_from)]
            cels = [bytearray(c) for c in src["cels"]]
            dur = src["duration"]
        frame = {"duration": int(duration) if duration else dur, "cels": cels}
        if at is None:
            self.frames.append(frame)
            return len(self.frames) - 1
        at = max(0, min(len(self.frames), int(at)))
        self.frames.insert(at, frame)
        for t in self.tags:  # a frame added inside a tag joins it; tags after it shift right
            if t["from"] >= at and not (t["from"] == at == len(self.frames) - 1):
                t["from"] += 1
                t["to"] += 1
            elif t["from"] < at <= t["to"] + 1 and at <= t["to"]:
                t["to"] += 1
        return at

    def move_frame(self, frame, to):
        f = self.frame_index(frame)
        to = max(0, min(len(self.frames) - 1, int(to)))
        self.frames.insert(to, self.frames.pop(f))
        return to

    def delete_frame(self, frame):
        if len(self.frames) == 1:
            raise SpriteError("cannot delete the only frame")
        f = self.frame_index(frame)
        del self.frames[f]
        keep = []
        for t in self.tags:
            if t["from"] == t["to"] == f:
                continue
            if t["from"] > f:
                t["from"] -= 1
            if t["to"] >= f:
                t["to"] -= 1
            keep.append(t)
        self.tags = keep

    # ---- tags ---------------------------------------------------------
    def set_tag(self, name, start, end, direction="forward"):
        a, b = sorted((self.frame_index(start), self.frame_index(end)))
        if direction not in TAG_DIRECTIONS:
            raise SpriteError(f"direction must be one of {list(TAG_DIRECTIONS)}")
        self.tags = [t for t in self.tags if t["name"] != name]
        self.tags.append({"name": name, "from": a, "to": b, "direction": direction})
        self.tags.sort(key=lambda t: (t["from"], t["to"]))

    def tag(self, name):
        for t in self.tags:
            if t["name"] == name:
                return t
        raise SpriteError(f"no tag named {name!r}; tags: {[t['name'] for t in self.tags]}")

    def add_layer(self, name, at=None):
        if any(l["name"] == name for l in self.layers):
            raise SpriteError(f"layer {name!r} already exists")
        at = len(self.layers) if at is None else max(0, min(len(self.layers), int(at)))
        self.layers.insert(at, {"name": name, "visible": True, "opacity": 255, "blend": "normal"})
        for f in self.frames:
            f["cels"].insert(at, self._blank())
        return at

    def delete_layer(self, layer):
        if len(self.layers) == 1:
            raise SpriteError("cannot delete the only layer")
        i = self.layer_index(layer)
        del self.layers[i]
        for f in self.frames:
            del f["cels"][i]

    def merge_down(self, layer):
        i = self.layer_index(layer)
        if i == 0:
            raise SpriteError("layer 0 is the bottom layer; nothing to merge into")
        top = self.layers[i]
        for f in self.frames:
            _blend_into(f["cels"][i - 1], f["cels"][i], top["opacity"] if top["visible"] else 0,
                        top.get("blend", "normal"))
        self.delete_layer(i)

    def resize(self, width, height, anchor="center"):
        """Change canvas size, keeping pixels (crop or pad) around the anchor."""
        ax = {"left": 0, "center": 0.5, "right": 1}
        ay = {"top": 0, "center": 0.5, "bottom": 1}
        parts = anchor.split("-") if "-" in anchor else [anchor, anchor]
        vy = ay.get(parts[0], 0.5)
        vx = ax.get(parts[-1], 0.5)
        dx = round((width - self.width) * vx)
        dy = round((height - self.height) * vy)
        for f in self.frames:
            f["cels"] = [_copy_region(c, self.width, self.height, width, height, dx, dy) for c in f["cels"]]
        self.width, self.height = width, height

    # ---- composition --------------------------------------------------
    def composite(self, frame):
        out = self._blank()
        f = self.frames[self.frame_index(frame)]
        for layer, cel in zip(self.layers, f["cels"]):
            if layer["visible"] and layer["opacity"] > 0:
                _blend_into(out, cel, layer["opacity"], layer.get("blend", "normal"))
        return out

    def used_colors(self):
        seen = {}
        for f in self.frames:
            for c in f["cels"]:
                for i in range(0, len(c), 4):
                    if c[i + 3]:
                        seen[bytes(c[i:i + 4])] = seen.get(bytes(c[i:i + 4]), 0) + 1
        return seen

    # ---- persistence --------------------------------------------------
    def _encode_cel(self, c):
        key = (len(c), zlib.crc32(c))
        hit = self._enc.get(key)
        if hit is None:
            hit = base64.b64encode(zlib.compress(bytes(c), 1)).decode()
            if len(self._enc) > 512:
                self._enc.clear()
            self._enc[key] = hit
        return hit

    def to_dict(self):
        d = {
            "format": "pixelart-mcp/1",
            "name": self.name, "width": self.width, "height": self.height,
            "palette": [list(c) for c in self.palette],
            "layers": self.layers,
            "frames": [{"duration": f["duration"], "cels": [self._encode_cel(c) for c in f["cels"]]}
                       for f in self.frames],
        }
        if self.tags:
            d["tags"] = self.tags
        return d

    @classmethod
    def from_dict(cls, d):
        s = cls(d["name"], d["width"], d["height"])
        s.palette = [tuple(c) for c in d.get("palette", [])]
        s.layers = [dict(l, blend=l.get("blend", "normal")) for l in d["layers"]]
        s.tags = [dict(t) for t in d.get("tags", [])]
        s.frames = [{"duration": f["duration"],
                     "cels": [bytearray(zlib.decompress(base64.b64decode(c))) for c in f["cels"]]}
                    for f in d["frames"]]
        return s


# ---- pixel buffer helpers --------------------------------------------------

def _mix(mode, b, s):
    """One color channel (0..255) of the blend modes; b = below, s = the layer."""
    if mode == "multiply":
        return b * s // 255
    if mode == "screen":
        return 255 - (255 - b) * (255 - s) // 255
    if mode == "overlay":
        return 2 * b * s // 255 if b < 128 else 255 - 2 * (255 - b) * (255 - s) // 255
    if mode == "darken":
        return min(b, s)
    if mode == "lighten":
        return max(b, s)
    if mode == "difference":
        return abs(b - s)
    if mode == "add":
        return min(255, b + s)
    if mode == "subtract":
        return max(0, b - s)
    return s


def _blend_into(dst, src, opacity=255, mode="normal"):
    """Composite src over dst in place (both RGBA buffers of equal size), with a blend mode."""
    if mode not in BLEND_MODES:
        mode = "normal"
    for i in range(0, len(src), 4):
        sa = src[i + 3]
        if not sa:
            continue
        sa = sa * opacity // 255
        da = dst[i + 3]
        if mode == "normal" or not da:
            if sa == 255:
                dst[i:i + 4] = src[i:i + 4]
                continue
            rgb = src[i:i + 3]
        else:
            # blended color where there is something below, the layer's own color where there isn't
            rgb = [(_mix(mode, dst[i + k], src[i + k]) * da + src[i + k] * (255 - da)) // 255 for k in range(3)]
            if sa == 255:
                dst[i:i + 3] = bytes(rgb)
                dst[i + 3] = 255
                continue
        oa = sa + da * (255 - sa) // 255
        if oa == 0:
            continue
        for k in range(3):
            dst[i + k] = (rgb[k] * sa + dst[i + k] * da * (255 - sa) // 255) // oa
        dst[i + 3] = oa


def _copy_region(src, sw, sh, dw, dh, dx, dy):
    out = bytearray(dw * dh * 4)
    for y in range(sh):
        ty = y + dy
        if not 0 <= ty < dh:
            continue
        x0 = max(0, -dx)
        x1 = min(sw, dw - dx)
        if x1 <= x0:
            continue
        out[(ty * dw + x0 + dx) * 4:(ty * dw + x1 + dx) * 4] = src[(y * sw + x0) * 4:(y * sw + x1) * 4]
    return out


class Painter:
    """Drawing operations on one cel."""

    def __init__(self, buf, width, height, mirror_x=False, mirror_y=False):
        self.buf = buf
        self.w = width
        self.h = height
        self.mirror_x = mirror_x
        self.mirror_y = mirror_y
        self.count = 0

    def get(self, x, y):
        i = (y * self.w + x) * 4
        return tuple(self.buf[i:i + 4])

    def _put(self, x, y, c):
        if 0 <= x < self.w and 0 <= y < self.h:
            i = (y * self.w + x) * 4
            self.buf[i:i + 4] = bytes(c)
            self.count += 1

    def put(self, x, y, c):
        self._put(x, y, c)
        if self.mirror_x:
            self._put(self.w - 1 - x, y, c)
        if self.mirror_y:
            self._put(x, self.h - 1 - y, c)
        if self.mirror_x and self.mirror_y:
            self._put(self.w - 1 - x, self.h - 1 - y, c)

    def line(self, x0, y0, x1, y1, c):
        dx, dy = abs(x1 - x0), -abs(y1 - y0)
        sx, sy = (1 if x0 < x1 else -1), (1 if y0 < y1 else -1)
        err = dx + dy
        while True:
            self.put(x0, y0, c)
            if x0 == x1 and y0 == y1:
                break
            e2 = 2 * err
            if e2 >= dy:
                err += dy
                x0 += sx
            if e2 <= dx:
                err += dx
                y0 += sy

    def rect(self, x, y, w, h, c, filled=True):
        if w <= 0 or h <= 0:
            return
        if filled:
            for yy in range(y, y + h):
                for xx in range(x, x + w):
                    self.put(xx, yy, c)
        else:
            for xx in range(x, x + w):
                self.put(xx, y, c)
                self.put(xx, y + h - 1, c)
            for yy in range(y + 1, y + h - 1):
                self.put(x, yy, c)
                self.put(x + w - 1, yy, c)

    def ellipse(self, x, y, w, h, c, filled=True):
        """Ellipse inscribed in the box (x, y, w, h), pixel-perfect for small sizes."""
        if w <= 0 or h <= 0:
            return
        cx, cy = x + (w - 1) / 2, y + (h - 1) / 2
        rx, ry = w / 2, h / 2
        inside = set()
        for yy in range(y, y + h):
            for xx in range(x, x + w):
                nx, ny = (xx - cx) / rx, (yy - cy) / ry
                if nx * nx + ny * ny <= 1.0 + 0.5 / max(rx, ry):
                    inside.add((xx, yy))
        for (xx, yy) in inside:
            if filled or any(n not in inside for n in ((xx + 1, yy), (xx - 1, yy), (xx, yy + 1), (xx, yy - 1))):
                self.put(xx, yy, c)

    def flood_fill(self, x, y, c, contiguous=True):
        if not (0 <= x < self.w and 0 <= y < self.h):
            raise SpriteError(f"fill point ({x},{y}) is outside the canvas")
        target = self.get(x, y)
        if target == tuple(c):
            return
        if not contiguous:
            for yy in range(self.h):
                for xx in range(self.w):
                    if self.get(xx, yy) == target:
                        self.put(xx, yy, c)
            return
        stack = [(x, y)]
        seen = set()
        while stack:
            px, py = stack.pop()
            if (px, py) in seen or not (0 <= px < self.w and 0 <= py < self.h):
                continue
            seen.add((px, py))
            if self.get(px, py) != target:
                continue
            self._put(px, py, c)
            stack.extend(((px + 1, py), (px - 1, py), (px, py + 1), (px, py - 1)))

    def replace_color(self, old, new, tolerance=0):
        for yy in range(self.h):
            for xx in range(self.w):
                p = self.get(xx, yy)
                if all(abs(p[k] - old[k]) <= tolerance for k in range(4)):
                    self._put(xx, yy, new)

    def outline(self, c, diagonal=False):
        """Paint c on transparent pixels touching opaque ones."""
        src = bytes(self.buf)
        nbrs = [(1, 0), (-1, 0), (0, 1), (0, -1)]
        if diagonal:
            nbrs += [(1, 1), (-1, -1), (1, -1), (-1, 1)]
        for yy in range(self.h):
            for xx in range(self.w):
                if src[(yy * self.w + xx) * 4 + 3]:
                    continue
                for ox, oy in nbrs:
                    nx, ny = xx + ox, yy + oy
                    if 0 <= nx < self.w and 0 <= ny < self.h and src[(ny * self.w + nx) * 4 + 3]:
                        self._put(xx, yy, c)
                        break


def transform_buffer(buf, w, h, op, dx=0, dy=0, wrap=False):
    out = bytearray(len(buf))
    for y in range(h):
        for x in range(w):
            if op == "flip_h":
                sx, sy = w - 1 - x, y
            elif op == "flip_v":
                sx, sy = x, h - 1 - y
            elif op == "shift":
                sx, sy = x - dx, y - dy
                if wrap:
                    sx, sy = sx % w, sy % h
                elif not (0 <= sx < w and 0 <= sy < h):
                    continue
            elif op == "rotate_180":
                sx, sy = w - 1 - x, h - 1 - y
            elif op in ("rotate_cw", "rotate_ccw"):
                if w != h:
                    raise SpriteError("rotate_cw / rotate_ccw need a square canvas")
                sx, sy = (y, w - 1 - x) if op == "rotate_cw" else (w - 1 - y, x)
            elif op == "mirror_left_to_right":
                sx, sy = (x if x < (w + 1) // 2 else w - 1 - x), y
            elif op == "mirror_top_to_bottom":
                sx, sy = x, (y if y < (h + 1) // 2 else h - 1 - y)
            else:
                raise SpriteError(f"unknown transform {op!r}")
            i, j = (y * w + x) * 4, (sy * w + sx) * 4
            out[i:i + 4] = buf[j:j + 4]
    return out
