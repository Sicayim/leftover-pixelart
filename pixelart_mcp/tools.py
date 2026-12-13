"""MCP tool definitions and their handlers."""
import base64
import json
import math
import os
import re
import struct
from pathlib import Path

from . import aseprite, png
from .canvas import (INDEX_CHARS, TRANSPARENT, Painter, Sprite, SpriteError, color_hex,
                     parse_color, transform_buffer)
from .palettes import PALETTES

NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
REF_NAME_RE = re.compile(r"^[A-Za-z0-9_\- ]{1,64}$")
MAX_SIZE = 1024

# ---- shared schema pieces ---------------------------------------------------
S_SPRITE = {"type": "string", "description": "Sprite name. Defaults to the sprite created or opened last."}
S_FRAME = {"type": "integer", "description": "Frame index, 0-based (negative counts from the end). Default 0."}
S_ALL_FRAMES = {"type": "boolean", "description": "Apply to every frame instead of one. Default false."}
S_LAYER = {"type": "string", "description": "Layer name or index (0 = bottom layer). Default 0."}
S_COLOR = {"type": "string", "description": "'#rrggbb', '#rrggbbaa', a palette index ('3', or the draw_rows character like 'a' = 10), or 'transparent'."}
S_MIRROR = {"type": "string", "enum": ["none", "x", "y", "xy"],
            "description": "Symmetry: also paint the mirror image across the vertical (x) and/or horizontal (y) center line."}


def _obj(props, required=()):
    return {"type": "object", "properties": props, "required": list(required)}


TOOLS = [
    {"name": "new_sprite",
     "description": "Create a new sprite (canvas) and make it the active one. Name it like a GameMaker asset, e.g. 'spr_player_run'.",
     "inputSchema": _obj({
         "name": {"type": "string", "description": "Letters, digits and underscores; must not start with a digit."},
         "width": {"type": "integer", "description": "Width in pixels (1-1024)."},
         "height": {"type": "integer", "description": "Height in pixels (1-1024)."},
         "frames": {"type": "integer", "description": "Number of animation frames. Default 1."},
         "frame_duration_ms": {"type": "integer", "description": "Duration of each frame in milliseconds. Default 100 (10 fps)."},
         "palette": {"type": "string", "description": "Built-in palette name (see list_palettes). Optional."},
         "colors": {"type": "array", "items": {"type": "string"}, "description": "Custom palette as hex colors. Optional; overrides 'palette'."},
         "background": {"type": "string", "description": "Fill color for layer 0. Default transparent."},
         "overwrite": {"type": "boolean", "description": "Replace an existing sprite of the same name. Default false."},
     }, ["name", "width", "height"])},
    {"name": "list_palettes",
     "description": "List the built-in palettes and their colors.",
     "inputSchema": _obj({})},
    {"name": "set_palette",
     "description": "Set the sprite's palette. Palette colors can then be used by index ('0', '1', ...) and as single characters in draw_rows (0-9, then a-z, then A-Z).",
     "inputSchema": _obj({"sprite": S_SPRITE,
                          "palette": {"type": "string", "description": "Built-in palette name."},
                          "colors": {"type": "array", "items": {"type": "string"}, "description": "Custom hex colors (max 62)."}})},
    {"name": "list_sprites",
     "description": "List sprites open in memory and sprites saved in the output folder.",
     "inputSchema": _obj({})},
    {"name": "open_sprite",
     "description": "Reopen a sprite saved earlier (from list_sprites) and make it active.",
     "inputSchema": _obj({"name": {"type": "string"}}, ["name"])},
    {"name": "sprite_info",
     "description": "Show size, palette, layers, frames and colors used.",
     "inputSchema": _obj({"sprite": S_SPRITE})},
    {"name": "draw_rows",
     "description": ("Paint a block of pixels from text rows, one character per pixel. This is the fastest way to draw. "
                     "'.' and ' ' leave pixels unchanged. Other characters map through 'legend' if given, otherwise to palette "
                     "indexes (0-9 = 0-9, a-z = 10-35, A-Z = 36-61). Map a character to 'transparent' to erase. "
                     "Example rows: ['..11..', '.1221.', '122221'] with legend {'1': '#000000', '2': '#ff004d'}."),
     "inputSchema": _obj({
         "sprite": S_SPRITE, "frame": S_FRAME, "all_frames": S_ALL_FRAMES, "layer": S_LAYER,
         "rows": {"type": "array", "items": {"type": "string"}, "description": "Text rows, top to bottom."},
         "legend": {"type": "object", "additionalProperties": {"type": "string"},
                    "description": "Map of single character to color, e.g. {\"o\": \"#222034\", \"s\": \"#eec39a\"}."},
         "x": {"type": "integer", "description": "Left position of the block. Default 0."},
         "y": {"type": "integer", "description": "Top position of the block. Default 0."},
         "mirror": S_MIRROR,
     }, ["rows"])},
    {"name": "draw_pixels",
     "description": "Set individual pixels.",
     "inputSchema": _obj({
         "sprite": S_SPRITE, "frame": S_FRAME, "all_frames": S_ALL_FRAMES, "layer": S_LAYER, "mirror": S_MIRROR,
         "pixels": {"type": "array", "description": "Pixels to set.",
                    "items": _obj({"x": {"type": "integer"}, "y": {"type": "integer"}, "color": S_COLOR},
                                  ["x", "y", "color"])},
     }, ["pixels"])},
    {"name": "draw_shapes",
     "description": ("Draw a list of shapes in order. Types: 'line' (x,y to x2,y2), 'rect' (x,y,w,h, filled), "
                     "'ellipse' (bounding box x,y,w,h, filled), 'fill' (flood fill from x,y; contiguous=false replaces that color everywhere), "
                     "'pixel' (x,y)."),
     "inputSchema": _obj({
         "sprite": S_SPRITE, "frame": S_FRAME, "all_frames": S_ALL_FRAMES, "layer": S_LAYER, "mirror": S_MIRROR,
         "shapes": {"type": "array", "items": _obj({
             "type": {"type": "string", "enum": ["line", "rect", "ellipse", "fill", "pixel"]},
             "x": {"type": "integer"}, "y": {"type": "integer"},
             "x2": {"type": "integer"}, "y2": {"type": "integer"},
             "w": {"type": "integer"}, "h": {"type": "integer"},
             "color": S_COLOR,
             "filled": {"type": "boolean", "description": "For rect/ellipse. Default true."},
             "contiguous": {"type": "boolean", "description": "For fill. Default true."},
         }, ["type", "color"])},
     }, ["shapes"])},
    {"name": "outline",
     "description": "Add an outline around everything drawn on a layer (paints transparent pixels next to opaque ones).",
     "inputSchema": _obj({"sprite": S_SPRITE, "frame": S_FRAME, "all_frames": S_ALL_FRAMES, "layer": S_LAYER,
                          "color": S_COLOR,
                          "diagonal": {"type": "boolean", "description": "Also count diagonal neighbours (thicker corners). Default false."}},
                         ["color"])},
    {"name": "replace_color",
     "description": "Replace one color with another on a layer.",
     "inputSchema": _obj({"sprite": S_SPRITE, "frame": S_FRAME, "all_frames": S_ALL_FRAMES, "layer": S_LAYER,
                          "from_color": S_COLOR, "to_color": S_COLOR,
                          "tolerance": {"type": "integer", "description": "Per-channel tolerance 0-255. Default 0."}},
                         ["from_color", "to_color"])},
    {"name": "transform",
     "description": ("Transform a layer: flip_h, flip_v, rotate_cw, rotate_ccw, rotate_180, shift (by dx,dy), "
                     "mirror_left_to_right (copy left half onto right half), mirror_top_to_bottom."),
     "inputSchema": _obj({"sprite": S_SPRITE, "frame": S_FRAME, "all_frames": S_ALL_FRAMES, "layer": S_LAYER,
                          "op": {"type": "string", "enum": ["flip_h", "flip_v", "rotate_cw", "rotate_ccw", "rotate_180",
                                                            "shift", "mirror_left_to_right", "mirror_top_to_bottom"]},
                          "dx": {"type": "integer"}, "dy": {"type": "integer"},
                          "wrap": {"type": "boolean", "description": "For shift: wrap pixels around the edges. Default false."}},
                         ["op"])},
    {"name": "clear",
     "description": "Clear a layer to transparent (or fill it with a color).",
     "inputSchema": _obj({"sprite": S_SPRITE, "frame": S_FRAME, "all_frames": S_ALL_FRAMES, "layer": S_LAYER,
                          "color": {"type": "string", "description": "Fill color. Default transparent."}})},
    {"name": "get_pixels",
     "description": "Read pixels back as text rows plus a legend (same format draw_rows accepts). Use it to check or edit existing art.",
     "inputSchema": _obj({"sprite": S_SPRITE, "frame": S_FRAME,
                          "layer": {"type": "string", "description": "Layer name/index, or 'composite' for all visible layers merged. Default 'composite'."},
                          "x": {"type": "integer"}, "y": {"type": "integer"},
                          "w": {"type": "integer"}, "h": {"type": "integer"}})},
    {"name": "preview",
     "description": "Render the sprite (all frames side by side, scaled up, on a checkerboard) and return it as an image so you can look at your work.",
     "inputSchema": _obj({"sprite": S_SPRITE,
                          "frames": {"type": "array", "items": {"type": "integer"}, "description": "Frame indexes to show. Default all."},
                          "scale": {"type": "integer", "description": "Zoom factor. Default chosen automatically."},
                          "grid": {"type": "boolean", "description": "Draw a pixel grid. Default false."}})},
    {"name": "add_frame",
     "description": "Add an animation frame, empty or copied from another frame.",
     "inputSchema": _obj({"sprite": S_SPRITE,
                          "copy_from": {"type": "integer", "description": "Frame to duplicate. Omit for an empty frame."},
                          "at": {"type": "integer", "description": "Insert position. Default end."},
                          "duration_ms": {"type": "integer"},
                          "count": {"type": "integer", "description": "How many frames to add. Default 1."}})},
    {"name": "delete_frame",
     "description": "Delete a frame.",
     "inputSchema": _obj({"sprite": S_SPRITE, "frame": S_FRAME}, ["frame"])},
    {"name": "set_frame_duration",
     "description": "Set how long a frame shows, in milliseconds.",
     "inputSchema": _obj({"sprite": S_SPRITE, "frame": S_FRAME, "all_frames": S_ALL_FRAMES,
                          "duration_ms": {"type": "integer"}}, ["duration_ms"])},
    {"name": "add_layer",
     "description": "Add a layer (on top by default). Layers are merged when exporting PNGs and kept in .aseprite files.",
     "inputSchema": _obj({"sprite": S_SPRITE, "name": {"type": "string"},
                          "at": {"type": "integer", "description": "Stack position (0 = bottom). Default top."}}, ["name"])},
    {"name": "delete_layer",
     "description": "Delete a layer.",
     "inputSchema": _obj({"sprite": S_SPRITE, "layer": S_LAYER}, ["layer"])},
    {"name": "update_layer",
     "description": "Rename a layer, show/hide it, change its opacity, or merge it into the layer below.",
     "inputSchema": _obj({"sprite": S_SPRITE, "layer": S_LAYER,
                          "rename": {"type": "string"}, "visible": {"type": "boolean"},
                          "opacity": {"type": "integer", "description": "0-255"},
                          "merge_down": {"type": "boolean"}}, ["layer"])},
    {"name": "resize_canvas",
     "description": "Change the canvas size without scaling the art (crops or pads).",
     "inputSchema": _obj({"sprite": S_SPRITE, "width": {"type": "integer"}, "height": {"type": "integer"},
                          "anchor": {"type": "string", "enum": ["center", "top-left", "top-center", "top-right",
                                                                "center-left", "center-right", "bottom-left",
                                                                "bottom-center", "bottom-right"],
                                     "description": "Where the existing art stays. Default center."}},
                         ["width", "height"])},
    {"name": "undo",
     "description": "Undo the last change to a sprite (up to 30 steps).",
     "inputSchema": _obj({"sprite": S_SPRITE, "steps": {"type": "integer", "description": "Default 1."}})},
    {"name": "redo",
     "description": "Redo the last undone change.",
     "inputSchema": _obj({"sprite": S_SPRITE})},
    {"name": "move_frame",
     "description": "Move a frame to another position in the animation.",
     "inputSchema": _obj({"sprite": S_SPRITE, "frame": S_FRAME, "to": {"type": "integer"}}, ["frame", "to"])},
    {"name": "open_studio",
     "description": ("Open PixelArt Studio, the editor window, on the user's screen. It shows every frame live while you draw, "
                     "and the user can paint frames themselves. page='reference' opens the sketch page where the user draws references."),
     "inputSchema": _obj({"page": {"type": "string", "enum": ["editor", "reference"]}, "sprite": S_SPRITE})},
    {"name": "list_references",
     "description": "List reference sketches the user drew on the studio's Reference page.",
     "inputSchema": _obj({})},
    {"name": "get_reference",
     "description": "Look at one of the user's reference sketches (returned as an image) to use as a guide.",
     "inputSchema": _obj({"name": {"type": "string"}}, ["name"])},
    {"name": "export",
     "description": ("Export for GameMaker. Formats: 'strip' (one horizontal PNG named <name>_strip<N>.png, which GameMaker "
                     "splits into N frames automatically on import), 'png' (single image of frame 0), 'frames' (one PNG per frame), "
                     "'sheet' (grid PNG + JSON), 'aseprite' (.aseprite file with layers, opens in Aseprite and imports into GameMaker). "
                     "Default: strip (or png for one frame) + aseprite."),
     "inputSchema": _obj({"sprite": S_SPRITE,
                          "formats": {"type": "array", "items": {"type": "string", "enum": ["strip", "png", "frames", "sheet", "aseprite"]}},
                          "out_dir": {"type": "string", "description": "Folder to write to. Default: <output folder>/<sprite name>/."},
                          "scale": {"type": "integer", "description": "Integer upscale for PNGs. Default 1 (keep 1 for GameMaker)."},
                          "columns": {"type": "integer", "description": "Columns for 'sheet'. Default about square."},
                          "padding": {"type": "integer", "description": "Pixels between cells in 'sheet'. Default 0."},
                          "tags": {"type": "array", "description": "Animation tags stored in the .aseprite file.",
                                   "items": _obj({"name": {"type": "string"}, "from": {"type": "integer"}, "to": {"type": "integer"},
                                                  "direction": {"type": "string", "enum": ["forward", "reverse", "pingpong"]}},
                                                 ["name", "from", "to"])}})},
    {"name": "import_png",
     "description": "Load a PNG (for example an existing GameMaker sprite or strip) as a new sprite so it can be edited.",
     "inputSchema": _obj({"path": {"type": "string", "description": "Absolute path to the PNG."},
                          "name": {"type": "string", "description": "Sprite name. Default from the file name."},
                          "frame_width": {"type": "integer", "description": "Split a strip/sheet into frames of this width. Default: from a _stripN suffix, else no split."},
                          "frame_height": {"type": "integer", "description": "Frame height for sheets. Default full height."},
                          "frame_count": {"type": "integer", "description": "Number of frames to take from a sheet. Default all cells."},
                          "overwrite": {"type": "boolean"}},
                         ["path"])},
]

INSTRUCTIONS = """Pixel-art editor for making GameMaker sprites.
Workflow: new_sprite (pick a palette) -> draw with draw_rows (text rows, one char per pixel) and draw_shapes -> preview to look at the result -> fix -> add_frame(copy_from=...) for animation frames and edit them -> export.
Tips: keep sprites small (16x16, 32x32, 48x48, 64x64). Use a limited palette, a dark outline, 2-3 shades per material, light from the top-left.
Always call preview after drawing and check the image before exporting.
The user may have sketched references in PixelArt Studio: call list_references / get_reference when they mention a sketch or reference.
open_studio shows the editor window so the user can watch you draw live and touch up frames themselves; their edits are saved to the same sprites. Export writes <name>_stripN.png for GameMaker plus an .aseprite file, and returns the file paths."""


class Workspace:
    def __init__(self, out_dir):
        self.out_dir = Path(out_dir).expanduser()
        self.state_dir = self.out_dir / ".pixelart"
        self.ref_dir = self.out_dir / "references"
        self.sprites = {}
        self.mtimes = {}
        self.revs = {}
        self.rev = 0
        self.active = None
        self.studio_opener = None  # set by the server: fn(page, sprite) -> message

    # ---- sprite lookup & persistence -----------------------------------
    def _path(self, name):
        return self.state_dir / f"{name}.json"

    def get(self, name=None) -> Sprite:
        name = name or self.active
        if not name:
            raise SpriteError("no sprite yet; call new_sprite first")
        path = self._path(name)
        disk = path.stat().st_mtime_ns if path.exists() else None
        if name not in self.sprites or (disk is not None and disk != self.mtimes.get(name)):
            # not loaded yet, or changed on disk by another process (the studio or another AI client)
            if disk is None:
                raise SpriteError(f"no sprite named {name!r}; sprites: {self.all_names()}")
            self.sprites[name] = Sprite.from_dict(json.loads(path.read_text("utf-8")))
            self.mtimes[name] = disk
            self._bump(name)
        return self.sprites[name]

    def _bump(self, name):
        self.rev += 1
        self.revs[name] = self.rev

    def save(self, sprite):
        self.state_dir.mkdir(parents=True, exist_ok=True)
        tmp = self.state_dir / f"{sprite.name}.json.tmp"
        tmp.write_text(json.dumps(sprite.to_dict()), "utf-8")
        os.replace(tmp, self._path(sprite.name))
        self.mtimes[sprite.name] = self._path(sprite.name).stat().st_mtime_ns
        self._bump(sprite.name)

    def saved_names(self):
        if not self.state_dir.exists():
            return []
        return sorted(p.name[:-5] for p in self.state_dir.glob("*.json"))

    def all_names(self):
        return sorted(set(self.sprites) | set(self.saved_names()))

    def delete(self, name):
        self.sprites.pop(name, None)
        p = self._path(name)
        if p.exists():
            p.unlink()
        if self.active == name:
            self.active = None
        self._bump(name)

    def reference_names(self):
        if not self.ref_dir.exists():
            return []
        return sorted(p.stem for p in self.ref_dir.glob("*.png"))

    # ---- dispatch ------------------------------------------------------
    def call(self, name, args):
        handler = getattr(self, "t_" + name, None)
        if handler is None:
            raise SpriteError(f"unknown tool {name!r}")
        return handler(**(args or {}))


def _int(v, name, default=None, lo=None, hi=None):
    if v is None:
        if default is None:
            raise SpriteError(f"'{name}' is required")
        return default
    try:
        i = int(v)
    except (TypeError, ValueError):
        raise SpriteError(f"'{name}' must be an integer, got {v!r}")
    if lo is not None and i < lo or hi is not None and i > hi:
        raise SpriteError(f"'{name}' must be between {lo} and {hi}, got {i}")
    return i


def _palette_from(palette=None, colors=None):
    if colors:
        if len(colors) > len(INDEX_CHARS):
            raise SpriteError(f"at most {len(INDEX_CHARS)} palette colors")
        return [parse_color(c) for c in colors]
    if palette:
        key = palette.lower().replace("-", "").replace(" ", "").replace("_", "")
        if key not in PALETTES:
            raise SpriteError(f"unknown palette {palette!r}; built-in: {', '.join(PALETTES)}")
        return [parse_color(c) for c in PALETTES[key]["colors"]]
    return None


def _palette_text(pal):
    return ", ".join(f"{INDEX_CHARS[i]}={color_hex(c)}" for i, c in enumerate(pal))


def _text(s):
    return [{"type": "text", "text": s}]


def _check_name(name):
    if not isinstance(name, str) or not NAME_RE.match(name):
        raise SpriteError(f"invalid sprite name {name!r}: use letters, digits and underscores, not starting with a digit (e.g. spr_hero_idle)")


def _register(fn):
    setattr(Workspace, "t_" + fn.__name__, fn)
    return fn


def _targets(sp, frame, all_frames):
    if all_frames:
        return list(range(len(sp.frames)))
    return [sp.frame_index(_int(frame, "frame", 0))]


def _mirror(m):
    m = (m or "none").lower()
    return "x" in m, "y" in m


def _layer_arg(layer):
    return 0 if layer is None or layer == "" else layer


# ---- tools -------------------------------------------------------------------

@_register
def new_sprite(self, name, width, height, frames=None, frame_duration_ms=None, palette=None, colors=None,
               background=None, overwrite=False):
    _check_name(name)
    w = _int(width, "width", lo=1, hi=MAX_SIZE)
    h = _int(height, "height", lo=1, hi=MAX_SIZE)
    n = _int(frames, "frames", 1, 1, 256)
    if not overwrite and (name in self.sprites or name in self.saved_names()):
        raise SpriteError(f"sprite {name!r} already exists; use open_sprite, another name, or overwrite=true")
    sp = Sprite(name, w, h)
    sp.frames[0]["duration"] = _int(frame_duration_ms, "frame_duration_ms", 100, 1, 65535)
    pal = _palette_from(palette, colors)
    if pal:
        sp.palette = pal
    if background:
        c = parse_color(background, sp.palette)
        sp.frames[0]["cels"][0] = bytearray(bytes(c) * (w * h))
    for _ in range(n - 1):
        sp.add_frame(copy_from=0)
    self.sprites[name] = sp
    self.active = name
    self.save(sp)
    msg = f"Created {name}: {w}x{h}, {n} frame(s), active."
    if sp.palette:
        msg += f"\nPalette ({len(sp.palette)}): {_palette_text(sp.palette)}"
    else:
        msg += "\nNo palette set; use hex colors or call set_palette."
    return _text(msg)


@_register
def list_palettes(self):
    lines = [f"{k} - {v['description']}: " + " ".join("#" + c for c in v["colors"]) for k, v in PALETTES.items()]
    return _text("\n".join(lines))


@_register
def set_palette(self, sprite=None, palette=None, colors=None):
    sp = self.get(sprite)
    pal = _palette_from(palette, colors)
    if not pal:
        raise SpriteError("give 'palette' (a built-in name) or 'colors' (hex list)")
    sp.snapshot()
    sp.palette = pal
    self.save(sp)
    return _text(f"Palette of {sp.name} ({len(pal)}): {_palette_text(pal)}")


@_register
def list_sprites(self):
    names = self.all_names()
    if not names:
        return _text(f"No sprites yet. Output folder: {self.out_dir}")
    lines = []
    for n in names:
        try:
            sp = self.get(n)
            lines.append(f"{n}: {sp.width}x{sp.height}, {len(sp.frames)} frame(s), {len(sp.layers)} layer(s)"
                         + (" (active)" if n == self.active else ""))
        except Exception as e:  # corrupt state file
            lines.append(f"{n}: unreadable ({e})")
    return _text(f"Output folder: {self.out_dir}\n" + "\n".join(lines))


@_register
def open_sprite(self, name):
    sp = self.get(name)
    self.active = sp.name
    return sprite_info(self, sp.name)


@_register
def sprite_info(self, sprite=None):
    sp = self.get(sprite)
    used = sp.used_colors()
    lines = [f"{sp.name}: {sp.width}x{sp.height}",
             "Frames: " + ", ".join(f"{i} ({f['duration']}ms)" for i, f in enumerate(sp.frames)),
             "Layers (bottom to top): " + ", ".join(
                 f"{i} '{l['name']}'" + ("" if l["visible"] else " hidden") + ("" if l["opacity"] == 255 else f" opacity {l['opacity']}")
                 for i, l in enumerate(sp.layers)),
             f"Palette ({len(sp.palette)}): " + (_palette_text(sp.palette) if sp.palette else "none"),
             f"Colors used ({len(used)}): " + " ".join(color_hex(tuple(c)) for c in list(used)[:64])]
    return _text("\n".join(lines))


def _paint(self, sprite, frame, all_frames, layer, mirror, fn):
    sp = self.get(sprite)
    li = sp.layer_index(_layer_arg(layer))
    mx, my = _mirror(mirror)
    frames = _targets(sp, frame, all_frames)
    sp.snapshot()
    total = 0
    try:
        for fi in frames:
            p = Painter(sp.frames[fi]["cels"][li], sp.width, sp.height, mx, my)
            fn(sp, p)
            total += p.count
    except Exception:
        sp.rollback()
        raise
    self.save(sp)
    where = "all frames" if all_frames else f"frame {frames[0]}"
    return _text(f"{total} pixel(s) painted on {sp.name}, {where}, layer '{sp.layers[li]['name']}'.")


@_register
def draw_rows(self, rows, sprite=None, frame=None, all_frames=False, layer=None, legend=None, x=None, y=None, mirror=None):
    if isinstance(rows, str):
        rows = rows.splitlines()
    if isinstance(legend, str):  # tolerate "a:#fff b:#000"
        legend = dict(part.split(":", 1) for part in legend.replace(",", " ").split() if ":" in part)
    legend = legend or {}
    x0, y0 = _int(x, "x", 0), _int(y, "y", 0)

    def fn(sp, p):
        cmap = {}
        for ch, val in legend.items():
            if len(ch) != 1:
                raise SpriteError(f"legend keys must be single characters, got {ch!r}")
            cmap[ch] = parse_color(val, sp.palette)
        for j, row in enumerate(rows):
            for i, ch in enumerate(row):
                if ch in cmap:
                    c = cmap[ch]
                elif ch in ". ":
                    continue
                elif ch in INDEX_CHARS and sp.palette and INDEX_CHARS.index(ch) < len(sp.palette):
                    c = sp.palette[INDEX_CHARS.index(ch)]
                else:
                    raise SpriteError(f"row {j}, column {i}: character {ch!r} is not in the legend"
                                      + (" or the palette" if sp.palette else " (no palette set)"))
                p.put(x0 + i, y0 + j, c)
    return _paint(self, sprite, frame, all_frames, layer, mirror, fn)


@_register
def draw_pixels(self, pixels, sprite=None, frame=None, all_frames=False, layer=None, mirror=None):
    def fn(sp, p):
        for px in pixels:
            if isinstance(px, (list, tuple)):
                px = {"x": px[0], "y": px[1], "color": px[2]}
            p.put(_int(px.get("x"), "x"), _int(px.get("y"), "y"), parse_color(px.get("color"), sp.palette))
    return _paint(self, sprite, frame, all_frames, layer, mirror, fn)


@_register
def draw_shapes(self, shapes, sprite=None, frame=None, all_frames=False, layer=None, mirror=None):
    def fn(sp, p):
        for s in shapes:
            t = s.get("type")
            c = parse_color(s.get("color"), sp.palette)
            x, y = _int(s.get("x"), "x", 0), _int(s.get("y"), "y", 0)
            filled = s.get("filled", True)
            if t == "line":
                p.line(x, y, _int(s.get("x2"), "x2"), _int(s.get("y2"), "y2"), c)
            elif t == "rect":
                p.rect(x, y, _int(s.get("w"), "w"), _int(s.get("h"), "h"), c, filled)
            elif t == "ellipse":
                p.ellipse(x, y, _int(s.get("w"), "w"), _int(s.get("h"), "h"), c, filled)
            elif t == "fill":
                p.flood_fill(x, y, c, s.get("contiguous", True))
            elif t == "pixel":
                p.put(x, y, c)
            else:
                raise SpriteError(f"unknown shape type {t!r}")
    return _paint(self, sprite, frame, all_frames, layer, mirror, fn)


@_register
def outline(self, color, sprite=None, frame=None, all_frames=False, layer=None, diagonal=False):
    return _paint(self, sprite, frame, all_frames, layer, None,
                  lambda sp, p: p.outline(parse_color(color, sp.palette), bool(diagonal)))


@_register
def replace_color(self, from_color, to_color, sprite=None, frame=None, all_frames=False, layer=None, tolerance=None):
    tol = _int(tolerance, "tolerance", 0, 0, 255)
    return _paint(self, sprite, frame, all_frames, layer, None,
                  lambda sp, p: p.replace_color(parse_color(from_color, sp.palette), parse_color(to_color, sp.palette), tol))


@_register
def transform(self, op, sprite=None, frame=None, all_frames=False, layer=None, dx=None, dy=None, wrap=False):
    def fn(sp, p):
        p.buf[:] = transform_buffer(p.buf, sp.width, sp.height, op, _int(dx, "dx", 0), _int(dy, "dy", 0), bool(wrap))
        p.count += sp.width * sp.height
    _paint(self, sprite, frame, all_frames, layer, None, fn)
    return _text(f"Applied {op}.")


@_register
def clear(self, sprite=None, frame=None, all_frames=False, layer=None, color=None):
    def fn(sp, p):
        c = parse_color(color, sp.palette) if color else TRANSPARENT
        p.buf[:] = bytes(c) * (sp.width * sp.height)
    _paint(self, sprite, frame, all_frames, layer, None, fn)
    return _text("Cleared.")


@_register
def get_pixels(self, sprite=None, frame=None, layer=None, x=None, y=None, w=None, h=None):
    sp = self.get(sprite)
    fi = sp.frame_index(_int(frame, "frame", 0))
    if layer is None or str(layer).lower() == "composite":
        buf = sp.composite(fi)
    else:
        buf = sp.frames[fi]["cels"][sp.layer_index(layer)]
    x0, y0 = _int(x, "x", 0, 0, sp.width - 1), _int(y, "y", 0, 0, sp.height - 1)
    ww = _int(w, "w", sp.width - x0, 1, sp.width - x0)
    hh = _int(h, "h", sp.height - y0, 1, sp.height - y0)
    pal = {tuple(c): INDEX_CHARS[i] for i, c in enumerate(sp.palette)}
    extra = iter("!#$%&*+=?@^~<>/\\|;:'\"`ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz")
    legend, rev = {}, {}
    rows = []
    for yy in range(y0, y0 + hh):
        row = []
        for xx in range(x0, x0 + ww):
            i = (yy * sp.width + xx) * 4
            c = tuple(buf[i:i + 4])
            if c[3] == 0:
                row.append(".")
                continue
            if c not in rev:
                ch = pal.get(c)
                if ch is None or ch in legend:
                    ch = next((e for e in extra if e not in legend and e not in pal.values()), None)
                    if ch is None:
                        raise SpriteError("too many colors to show as text; ask for a smaller region")
                rev[c] = ch
                legend[ch] = color_hex(c)
            row.append(rev[c])
        rows.append("".join(row))
    out = {"x": x0, "y": y0, "w": ww, "h": hh, "frame": fi, "legend": legend, "rows": rows}
    return _text(json.dumps(out, indent=1))


def _upscale(buf, w, h, s):
    if s == 1:
        return bytearray(buf), w, h
    out = bytearray(w * s * h * s * 4)
    for y in range(h):
        line = bytearray()
        for x in range(w):
            line += bytes(buf[(y * w + x) * 4:(y * w + x) * 4 + 4]) * s
        for k in range(s):
            o = ((y * s + k) * w * s) * 4
            out[o:o + len(line)] = line
    return out, w * s, h * s


@_register
def preview(self, sprite=None, frames=None, scale=None, grid=False):
    sp = self.get(sprite)
    idx = [sp.frame_index(_int(f, "frame")) for f in frames] if frames else list(range(len(sp.frames)))
    s = _int(scale, "scale", max(1, min(16, 320 // max(sp.width, sp.height))), 1, 32)
    per_row = max(1, min(len(idx), 8, 1600 // (sp.width * s + 4)))
    nrows = math.ceil(len(idx) / per_row)
    gap = 4
    cw, ch = sp.width * s, sp.height * s
    W = per_row * cw + (per_row + 1) * gap
    H = nrows * ch + (nrows + 1) * gap
    out = bytearray(bytes((40, 40, 48, 255)) * (W * H))
    for n, fi in enumerate(idx):
        img, _, _ = _upscale(sp.composite(fi), sp.width, sp.height, s)
        ox = gap + (n % per_row) * (cw + gap)
        oy = gap + (n // per_row) * (ch + gap)
        for yy in range(ch):
            for xx in range(cw):
                i = (yy * cw + xx) * 4
                checker = 204 if ((xx // 8) + (yy // 8)) % 2 else 160
                a = img[i + 3]
                px = tuple((img[i + k] * a + checker * (255 - a)) // 255 for k in range(3))
                if grid and s >= 4 and (xx % s == 0 or yy % s == 0):
                    px = tuple(v * 3 // 4 for v in px)
                o = ((oy + yy) * W + ox + xx) * 4
                out[o:o + 4] = bytes((*px, 255))
    data = png.encode(W, H, out)
    prev_dir = self.out_dir / ".preview"
    prev_dir.mkdir(parents=True, exist_ok=True)
    path = prev_dir / f"{sp.name}.png"
    path.write_bytes(data)
    text = (f"{sp.name} {sp.width}x{sp.height} at {s}x, frames {idx} left to right. "
            f"Preview saved to {path}")
    return [{"type": "image", "data": base64.b64encode(data).decode(), "mimeType": "image/png"},
            {"type": "text", "text": text}]


@_register
def add_frame(self, sprite=None, copy_from=None, at=None, duration_ms=None, count=None):
    sp = self.get(sprite)
    n = _int(count, "count", 1, 1, 256)
    sp.snapshot()
    added = []
    pos = None if at is None else _int(at, "at")
    for k in range(n):
        i = sp.add_frame(None if copy_from is None else _int(copy_from, "copy_from"),
                         duration_ms, None if pos is None else pos + k)
        added.append(i)
    self.save(sp)
    return _text(f"Added frame(s) {added}; {sp.name} now has {len(sp.frames)} frames.")


@_register
def delete_frame(self, frame, sprite=None):
    sp = self.get(sprite)
    sp.snapshot()
    sp.delete_frame(_int(frame, "frame"))
    self.save(sp)
    return _text(f"Deleted frame {frame}; {len(sp.frames)} left.")


@_register
def set_frame_duration(self, duration_ms, sprite=None, frame=None, all_frames=False):
    sp = self.get(sprite)
    d = _int(duration_ms, "duration_ms", lo=1, hi=65535)
    sp.snapshot()
    for fi in _targets(sp, frame, all_frames):
        sp.frames[fi]["duration"] = d
    self.save(sp)
    return _text(f"Duration set to {d}ms.")


@_register
def add_layer(self, name, sprite=None, at=None):
    sp = self.get(sprite)
    sp.snapshot()
    i = sp.add_layer(str(name), at)
    self.save(sp)
    return _text(f"Added layer {i} '{name}'. Layers bottom to top: {[l['name'] for l in sp.layers]}")


@_register
def delete_layer(self, layer, sprite=None):
    sp = self.get(sprite)
    sp.snapshot()
    sp.delete_layer(layer)
    self.save(sp)
    return _text(f"Deleted layer. Layers: {[l['name'] for l in sp.layers]}")


@_register
def update_layer(self, layer, sprite=None, rename=None, visible=None, opacity=None, merge_down=False):
    sp = self.get(sprite)
    i = sp.layer_index(layer)
    sp.snapshot()
    if rename:
        if any(l["name"] == rename for k, l in enumerate(sp.layers) if k != i):
            sp.rollback()
            raise SpriteError(f"layer {rename!r} already exists")
        sp.layers[i]["name"] = rename
    if visible is not None:
        sp.layers[i]["visible"] = bool(visible)
    if opacity is not None:
        sp.layers[i]["opacity"] = _int(opacity, "opacity", lo=0, hi=255)
    if merge_down:
        sp.merge_down(i)
    self.save(sp)
    return _text("Layers: " + ", ".join(f"{k} '{l['name']}'" + ("" if l["visible"] else " hidden")
                                        for k, l in enumerate(sp.layers)))


@_register
def resize_canvas(self, width, height, sprite=None, anchor="center"):
    sp = self.get(sprite)
    w = _int(width, "width", lo=1, hi=MAX_SIZE)
    h = _int(height, "height", lo=1, hi=MAX_SIZE)
    sp.snapshot()
    sp.resize(w, h, anchor or "center")
    self.save(sp)
    return _text(f"{sp.name} is now {w}x{h}.")


@_register
def undo(self, sprite=None, steps=None):
    sp = self.get(sprite)
    n = _int(steps, "steps", 1, 1, 50)
    done = 0
    for _ in range(n):
        if not sp.history:
            break
        sp.undo()
        done += 1
    if not done:
        raise SpriteError("nothing to undo")
    self.save(sp)
    return _text(f"Undid {done} step(s).")


@_register
def redo(self, sprite=None):
    sp = self.get(sprite)
    sp.redo()
    self.save(sp)
    return _text("Redone.")


@_register
def move_frame(self, frame, to, sprite=None):
    sp = self.get(sprite)
    sp.snapshot()
    i = sp.move_frame(_int(frame, "frame"), _int(to, "to"))
    self.save(sp)
    return _text(f"Moved frame {frame} to {i}.")


@_register
def list_references(self):
    names = self.reference_names()
    if not names:
        return _text("No reference sketches yet. The user can draw them on the Reference page of the studio "
                     "(open_studio with page='reference').")
    lines = []
    for n in names:
        p = self.ref_dir / f"{n}.png"
        try:
            w, h = struct.unpack(">II", p.read_bytes()[16:24])
            lines.append(f"{n}: {w}x{h}  {p}")
        except OSError:
            continue
    return _text("Reference sketches (look at one with get_reference):\n" + "\n".join(lines))


@_register
def get_reference(self, name):
    if not isinstance(name, str) or not REF_NAME_RE.match(name):
        raise SpriteError(f"invalid reference name {name!r}")
    p = self.ref_dir / f"{name}.png"
    if not p.is_file():
        raise SpriteError(f"no reference named {name!r}; references: {self.reference_names()}")
    data = p.read_bytes()
    return [{"type": "image", "data": base64.b64encode(data).decode(), "mimeType": "image/png"},
            {"type": "text", "text": f"Reference sketch '{name}' ({p}). Use it as a guide for shapes, colors and pose; "
                                     f"redraw it as clean pixel art at the sprite's size."}]


@_register
def open_studio(self, page="editor", sprite=None):
    if self.studio_opener is None:
        raise SpriteError("the studio can't be opened from here")
    if sprite:
        self.get(sprite)
        self.active = sprite
    return _text(self.studio_opener(page if page in ("editor", "reference") else "editor", sprite or self.active))


@_register
def export(self, sprite=None, formats=None, out_dir=None, scale=None, columns=None, padding=None, tags=None):
    sp = self.get(sprite)
    n = len(sp.frames)
    formats = formats or (["png", "aseprite"] if n == 1 else ["strip", "aseprite"])
    s = _int(scale, "scale", 1, 1, 16)
    folder = Path(out_dir).expanduser() if out_dir else self.out_dir / sp.name
    folder.mkdir(parents=True, exist_ok=True)
    comps = [sp.composite(i) for i in range(n)]
    fw, fh = sp.width * s, sp.height * s
    written = []

    def scaled(i):
        return _upscale(comps[i], sp.width, sp.height, s)[0]

    for fmt in formats:
        if fmt == "png":
            p = folder / f"{sp.name}.png"
            png.write(p, fw, fh, scaled(0))
            written.append(p)
        elif fmt == "strip":
            W = fw * n
            out = bytearray(W * fh * 4)
            for i in range(n):
                img = scaled(i)
                for y in range(fh):
                    o = (y * W + i * fw) * 4
                    out[o:o + fw * 4] = img[y * fw * 4:(y + 1) * fw * 4]
            p = folder / f"{sp.name}_strip{n}.png"
            png.write(p, W, fh, out)
            written.append(p)
        elif fmt == "frames":
            sub = folder / f"{sp.name}_frames"
            sub.mkdir(exist_ok=True)
            for i in range(n):
                p = sub / f"{sp.name}_{i}.png"
                png.write(p, fw, fh, scaled(i))
                written.append(p)
        elif fmt == "sheet":
            cols = _int(columns, "columns", math.ceil(math.sqrt(n)), 1, n)
            rows = math.ceil(n / cols)
            pad = _int(padding, "padding", 0, 0, 64)
            W, H = cols * fw + (cols - 1) * pad, rows * fh + (rows - 1) * pad
            out = bytearray(W * H * 4)
            for i in range(n):
                img = scaled(i)
                ox, oy = (i % cols) * (fw + pad), (i // cols) * (fh + pad)
                for y in range(fh):
                    o = ((oy + y) * W + ox) * 4
                    out[o:o + fw * 4] = img[y * fw * 4:(y + 1) * fw * 4]
            p = folder / f"{sp.name}_sheet.png"
            png.write(p, W, H, out)
            meta = {"image": p.name, "frame_width": fw, "frame_height": fh, "columns": cols, "rows": rows,
                    "frame_count": n, "padding": pad, "durations_ms": [f["duration"] for f in sp.frames]}
            mp = folder / f"{sp.name}_sheet.json"
            mp.write_text(json.dumps(meta, indent=2), "utf-8")
            written += [p, mp]
        elif fmt == "aseprite":
            p = folder / f"{sp.name}.aseprite"
            aseprite.write(p, sp, tags)
            written.append(p)
        else:
            raise SpriteError(f"unknown format {fmt!r}")
    avg = sum(f["duration"] for f in sp.frames) / n
    fps = round(1000 / avg, 2)
    hint = (f"GameMaker: import {sp.name}_strip{n}.png (it splits into {n} frames by its name), "
            if "strip" in formats else "GameMaker: import the PNG, ")
    hint += f"then set the sprite speed to {fps} frames per second" + (" and set the origin (e.g. Bottom Centre for characters)." if n > 1 else ".")
    if "sheet" in formats:
        hint += (f" For the sheet: Sprite Editor > Image > Convert to Frames with frame size {fw}x{fh}, "
                 f"{n} frames, {math.ceil(n / _int(columns, 'columns', math.ceil(math.sqrt(n)), 1, n))} per row.")
    return _text("Wrote:\n" + "\n".join(str(p) for p in written) + "\n" + hint)


@_register
def import_png(self, path, name=None, frame_width=None, frame_height=None, frame_count=None, overwrite=False):
    p = Path(path).expanduser()
    if not p.is_file():
        raise SpriteError(f"file not found: {p}")
    w, h, buf = png.read(p)
    stem = p.stem
    m = re.search(r"_strip(\d+)$", stem)
    if name is None:
        name = re.sub(r"[^A-Za-z0-9_]", "_", stem[:m.start()] if m else stem)
        if name[:1].isdigit():
            name = "spr_" + name
    _check_name(name)
    if not overwrite and (name in self.sprites or name in self.saved_names()):
        raise SpriteError(f"sprite {name!r} already exists; pass another name or overwrite=true")
    fw = _int(frame_width, "frame_width", (w // int(m.group(1))) if m and int(m.group(1)) else w, 1, w)
    fh = _int(frame_height, "frame_height", h, 1, h)
    cols, rows = w // fw, h // fh
    count = _int(frame_count, "frame_count", cols * rows, 1, cols * rows)
    if fw > MAX_SIZE or fh > MAX_SIZE:
        raise SpriteError(f"frames larger than {MAX_SIZE}px are not supported")
    sp = Sprite(name, fw, fh)
    sp.frames = []
    for k in range(count):
        ox, oy = (k % cols) * fw, (k // cols) * fh
        cel = bytearray(fw * fh * 4)
        for y in range(fh):
            cel[y * fw * 4:(y + 1) * fw * 4] = buf[((oy + y) * w + ox) * 4:((oy + y) * w + ox + fw) * 4]
        sp.frames.append({"duration": 100, "cels": [cel]})
    self.sprites[name] = sp
    self.active = name
    self.save(sp)
    return _text(f"Imported {p.name} as {name}: {fw}x{fh}, {count} frame(s). {len(sp.used_colors())} colors.")
