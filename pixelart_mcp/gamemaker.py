"""Write sprites straight into a GameMaker project (.yyp), no import dialog needed.

Supports the GameMaker 2.3 / 2022 project format (resourceVersion "1.0") and the
2023.x+ format ("$GMSprite" type keys, resourceVersion "2.0"). The project file is
edited as text so everything else in it stays exactly as GameMaker wrote it.
"""
import json
import re
import shutil
import uuid
from pathlib import Path

from . import png
from .canvas import SpriteError

ORIGINS = {"top-left": 0, "top-center": 1, "top-right": 2, "center-left": 3, "center": 4,
           "center-right": 5, "bottom-left": 6, "bottom-center": 7, "bottom-right": 8}


def _gm_json(text):
    """GameMaker's .yy/.yyp files are JSON with trailing commas."""
    return json.loads(re.sub(r",(\s*[}\]])", r"\1", text))


def _dump(v, indent=0, top=True):
    """GameMaker style: trailing commas, nested objects on one line."""
    if isinstance(v, dict):
        if top:
            inner = "".join(f'  "{k}":{_dump(x, indent + 1, False)},\n' for k, x in v.items())
            return "{\n" + inner + "}"
        return "{" + "".join(f'"{k}":{_dump(x, indent + 1, False)},' for k, x in v.items()) + "}"
    if isinstance(v, list):
        if not v:
            return "[]"
        if indent <= 1:
            pad = "  " * (indent + 1)
            return "[\n" + "".join(f"{pad}{_dump(x, indent + 1, False)},\n" for x in v) + "  " * indent + "]"
        return "[" + "".join(f"{_dump(x, indent + 1, False)}," for x in v) + "]"
    if isinstance(v, bool):
        return "true" if v else "false"
    if v is None:
        return "null"
    if isinstance(v, float):
        return repr(v)
    return json.dumps(v)


def find_project(path):
    p = Path(path).expanduser()
    if p.is_dir():
        found = sorted(p.glob("*.yyp"))
        if not found:
            raise SpriteError(f"no .yyp project file in {p}")
        p = found[0]
    if p.suffix.lower() != ".yyp" or not p.is_file():
        raise SpriteError(f"not a GameMaker project file: {p} (give the .yyp file or its folder)")
    return p


def _bbox(frames, w, h):
    x0, y0, x1, y1 = w, h, -1, -1
    for buf in frames:
        for y in range(h):
            row = buf[y * w * 4:(y + 1) * w * 4]
            if not any(row[3::4]):
                continue
            xs = [x for x in range(w) if row[x * 4 + 3]]
            x0, x1 = min(x0, xs[0]), max(x1, xs[-1])
            y0, y1 = min(y0, y), max(y1, y)
    if x1 < 0:
        return 0, 0, w - 1, h - 1
    return x0, y0, x1, y1


def write_sprite(project, name, width, height, frames, durations, origin="bottom-center"):
    """frames: list of RGBA bytes (already composited). Returns (sprite .yy path, created?)."""
    yyp = find_project(project)
    root = yyp.parent
    text = yyp.read_text("utf-8")
    v2 = '"$GMProject"' in text
    rv = "2.0" if v2 else "1.0"
    rel = f"sprites/{name}/{name}.yy"
    folder = root / "sprites" / name
    old = None
    if (folder / f"{name}.yy").is_file():
        try:
            old = _gm_json((folder / f"{name}.yy").read_text("utf-8"))
        except ValueError:
            old = None

    if isinstance(origin, (list, tuple)):
        okind, ox, oy = 9, int(origin[0]), int(origin[1])
    else:
        if origin not in ORIGINS:
            raise SpriteError(f"origin must be one of {list(ORIGINS)} or [x, y]")
        okind = ORIGINS[origin]
        ox = (0, width // 2, width - 1)[okind % 3]
        oy = (0, height // 2, height - 1)[okind // 3]
    parent = (old or {}).get("parent")
    if not parent:
        parent = ({"name": "Sprites", "path": "folders/Sprites.yy"} if '"folders/Sprites.yy"' in text
                  else {"name": yyp.stem, "path": yyp.name})
    tex = (old or {}).get("textureGroupId") or {"name": "Default", "path": "texturegroups/Default"}

    # fresh files: remove the old frame images, keep the folder
    if folder.exists():
        for p in folder.iterdir():
            if p.suffix.lower() == ".png":
                p.unlink()
        if (folder / "layers").exists():
            shutil.rmtree(folder / "layers")
    folder.mkdir(parents=True, exist_ok=True)
    layer_id = str(uuid.uuid4())
    frame_ids = [str(uuid.uuid4()) for _ in frames]
    for fid, buf in zip(frame_ids, frames):
        png.write(folder / f"{fid}.png", width, height, buf)
        (folder / "layers" / fid).mkdir(parents=True, exist_ok=True)
        png.write(folder / "layers" / fid / f"{layer_id}.png", width, height, buf)

    avg = sum(durations) / len(durations)
    fps = round(1000.0 / avg, 3)
    x0, y0, x1, y1 = _bbox(frames, width, height)
    me = {"name": name, "path": rel}

    def keyframe(i, fid):
        kf = {"id": str(uuid.uuid4()), "Key": float(i), "Length": 1.0, "Stretch": False, "Disabled": False,
              "IsCreationKey": False,
              "Channels": {"0": {"Id": {"name": fid, "path": rel}, "resourceVersion": "1.0",
                                 "resourceType": "SpriteFrameKeyframe"}},
              "resourceVersion": "1.0", "resourceType": "Keyframe<SpriteFrameKeyframe>"}
        if v2:
            kf = {"$Keyframe<SpriteFrameKeyframe>": "",
                  "Channels": {"0": {"$SpriteFrameKeyframe": "", "Id": {"name": fid, "path": rel},
                                     "resourceType": "SpriteFrameKeyframe", "resourceVersion": "2.0"}},
                  "Disabled": False, "id": kf["id"], "IsCreationKey": False, "Key": float(i), "Length": 1.0,
                  "resourceType": "Keyframe<SpriteFrameKeyframe>", "resourceVersion": "2.0", "Stretch": False}
        return kf

    keys = [keyframe(i, fid) for i, fid in enumerate(frame_ids)]
    if v2:
        store = lambda t, k: {f"$KeyframeStore<{t}>": "", "Keyframes": k, "resourceType": f"KeyframeStore<{t}>",
                              "resourceVersion": "2.0"}
        track = {"$GMSpriteFramesTrack": "", "builtinName": 0, "events": [], "inheritsTrackColour": True,
                 "interpolation": 1, "isCreationTrack": False, "keyframes": store("SpriteFrameKeyframe", keys),
                 "modifiers": [], "name": "frames", "resourceType": "GMSpriteFramesTrack", "resourceVersion": "2.0",
                 "spriteId": None, "trackColour": 0, "tracks": [], "traits": 0}
        seq = {"$GMSequence": "v1", "%Name": name, "autoRecord": True, "backdropHeight": 768,
               "backdropImageOpacity": 0.5, "backdropImagePath": "", "backdropWidth": 1366, "backdropXOffset": 0.0,
               "backdropYOffset": 0.0, "events": store("MessageEventKeyframe", []), "eventStubScript": None,
               "eventToFunction": {}, "length": float(len(frames)), "lockOrigin": False,
               "moments": store("MomentsEventKeyframe", []), "name": name, "playback": 1, "playbackSpeed": fps,
               "playbackSpeedType": 0, "resourceType": "GMSequence", "resourceVersion": "2.0", "showBackdrop": True,
               "showBackdropImage": False, "timeUnits": 1, "tracks": [track], "visibleRange": None, "volume": 1.0,
               "xorigin": ox, "yorigin": oy}
        yy = {"$GMSprite": "", "%Name": name, "bboxMode": 0, "bbox_bottom": y1, "bbox_left": x0, "bbox_right": x1,
              "bbox_top": y0, "collisionKind": 1, "collisionTolerance": 0, "DynamicTexturePage": False,
              "edgeFiltering": False, "For3D": False,
              "frames": [{"$GMSpriteFrame": "", "%Name": fid, "name": fid, "resourceType": "GMSpriteFrame",
                          "resourceVersion": "2.0"} for fid in frame_ids],
              "gridX": 0, "gridY": 0, "height": height, "HTile": False,
              "layers": [{"$GMImageLayer": "", "%Name": layer_id, "blendMode": 0, "displayName": "default",
                          "isLocked": False, "name": layer_id, "opacity": 100.0, "resourceType": "GMImageLayer",
                          "resourceVersion": "2.0", "visible": True}],
              "name": name, "nineSlice": None, "origin": okind, "parent": parent, "preMultiplyAlpha": False,
              "resourceType": "GMSprite", "resourceVersion": "2.0", "sequence": seq, "swatchColours": None,
              "swfPrecision": 0.5, "textureGroupId": tex, "type": 0, "VTile": False, "width": width}
    else:
        store = lambda t, k: {"Keyframes": k, "resourceVersion": "1.0", "resourceType": f"KeyframeStore<{t}>"}
        bitmap = lambda fid, lid: {"FrameId": {"name": fid, "path": rel},
                                   "LayerId": None if lid is None else {"name": lid, "path": rel},
                                   "resourceVersion": "1.0", "name": "", "tags": [], "resourceType": "GMSpriteBitmap"}
        yy = {"bboxMode": 0, "collisionKind": 1, "type": 0, "origin": okind, "preMultiplyAlpha": False,
              "edgeFiltering": False, "collisionTolerance": 0, "swfPrecision": 2.525, "bbox_left": x0,
              "bbox_right": x1, "bbox_top": y0, "bbox_bottom": y1, "HTile": False, "VTile": False, "For3D": False,
              "width": width, "height": height, "textureGroupId": tex, "swatchColours": None, "gridX": 0, "gridY": 0,
              "frames": [{"compositeImage": bitmap(fid, None), "images": [bitmap(fid, layer_id)], "parent": me,
                          "resourceVersion": "1.0", "name": fid, "tags": [], "resourceType": "GMSpriteFrame"}
                         for fid in frame_ids],
              "sequence": {"spriteId": me, "timeUnits": 1, "playback": 1, "playbackSpeed": fps,
                           "playbackSpeedType": 0, "autoRecord": True, "volume": 1.0, "length": float(len(frames)),
                           "events": store("MessageEventKeyframe", []), "moments": store("MomentsEventKeyframe", []),
                           "tracks": [{"name": "frames", "spriteId": None,
                                       "keyframes": store("SpriteFrameKeyframe", keys), "trackColour": 0,
                                       "inheritsTrackColour": True, "builtinName": 0, "traits": 0, "interpolation": 1,
                                       "tracks": [], "events": [], "modifiers": [], "isCreationTrack": False,
                                       "resourceVersion": "1.0", "tags": [], "resourceType": "GMSpriteFramesTrack"}],
                           "visibleRange": None, "lockOrigin": False, "showBackdrop": True,
                           "showBackdropImage": False, "backdropImagePath": "", "backdropImageOpacity": 0.5,
                           "backdropWidth": 1366, "backdropHeight": 768, "backdropXOffset": 0.0,
                           "backdropYOffset": 0.0, "xorigin": ox, "yorigin": oy, "eventToFunction": {},
                           "eventStubScript": None, "parent": me, "resourceVersion": "1.4", "name": name,
                           "tags": [], "resourceType": "GMSequence"},
              "layers": [{"visible": True, "isLocked": False, "blendMode": 0, "opacity": 100.0,
                          "displayName": "default", "resourceVersion": "1.0", "name": layer_id, "tags": [],
                          "resourceType": "GMImageLayer"}],
              "nineSlice": None, "parent": parent, "resourceVersion": "1.0", "name": name, "tags": [],
              "resourceType": "GMSprite"}
    (folder / f"{name}.yy").write_text(_dump(yy), "utf-8")

    created = f'"{rel}"' not in text
    if created:
        m = re.search(r'"resources"\s*:\s*\[', text)
        if not m:
            raise SpriteError("could not find the resource list in the .yyp file")
        if v2:
            entry = f'\n    {{"id":{{"name":"{name}","path":"{rel}",}},}},'
        else:
            order = len(re.findall(r'"order"\s*:', text))
            entry = f'\n    {{"id":{{"name":"{name}","path":"{rel}",}},"order":{order},}},'
        text = text[:m.end()] + entry + text[m.end():]
        backup = yyp.with_suffix(".yyp.bak")
        if not backup.exists():
            shutil.copy2(yyp, backup)
        yyp.write_text(text, "utf-8")
    return folder / f"{name}.yy", created, rv
