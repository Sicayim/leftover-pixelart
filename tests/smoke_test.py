"""End-to-end test: talks to the server over stdio like an AI client would.

Usage:
  python tests/smoke_test.py                 # runs `python -m pixelart_mcp`
  python tests/smoke_test.py dist/pixelart-mcp[.exe]   # runs a built executable
"""
import base64
import json
import re
import os
import struct
import subprocess
import sys
import tempfile
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from pixelart_mcp import png  # noqa: E402
sys.path.insert(0, str(ROOT / "tests"))
from gif_decode import decode as gif_decode  # noqa: E402


HOME = tempfile.mkdtemp(prefix="pixelart_home_")  # isolated settings: never talk to a real running studio


class Client:
    def __init__(self, cmd, out):
        env = dict(os.environ, PYTHONPATH=str(ROOT), PIXELART_HOME=HOME)
        self.p = subprocess.Popen(cmd + ["--out", out], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, env=env)
        self.next_id = 1

    def send(self, method, params=None, notify=False):
        msg = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            msg["params"] = params
        if not notify:
            msg["id"] = self.next_id
            self.next_id += 1
        self.p.stdin.write((json.dumps(msg) + "\n").encode())
        self.p.stdin.flush()
        if notify:
            return None
        line = self.p.stdout.readline()
        if not line:
            raise RuntimeError("server exited: " + self.p.stderr.read().decode(errors="replace"))
        resp = json.loads(line)
        assert resp["id"] == msg["id"], resp
        return resp

    def tool(self, _tool, expect_error=False, **args):
        name = _tool
        r = self.send("tools/call", {"name": name, "arguments": args})
        res = r["result"]
        if res["isError"] != expect_error:
            raise AssertionError(f"{name}{args} -> {res}")
        return res["content"]

    def close(self):
        self.p.stdin.close()
        self.p.wait(timeout=10)


def parse_aseprite(data):
    """Tiny independent reader for checking the writer (header, layers, cels)."""
    size, magic, nframes, w, h, depth = struct.unpack_from("<IHHHHH", data, 0)
    assert magic == 0xA5E0 and size == len(data) and depth == 32
    pos = 128
    layers, cels, durations, tags = [], [], [], []
    for _ in range(nframes):
        fsize, fmagic, _, dur, nchunks = struct.unpack_from("<IHHH2xI", data, pos)
        assert fmagic == 0xF1FA
        durations.append(dur)
        cpos = pos + 16
        for _ in range(nchunks):
            csize, ctype = struct.unpack_from("<IH", data, cpos)
            body = data[cpos + 6:cpos + csize]
            if ctype == 0x2004:
                (n,) = struct.unpack_from("<H", body, 16)
                layers.append(body[18:18 + n].decode())
            elif ctype == 0x2005:
                li, x, y, _, ct = struct.unpack_from("<HhhBH", body, 0)
                cw, chh = struct.unpack_from("<HH", body, 16)
                px = zlib.decompress(body[20:])
                assert ct == 2 and len(px) == cw * chh * 4
                cels.append((len(durations) - 1, li, x, y, cw, chh))
            elif ctype == 0x2018:
                (nt,) = struct.unpack_from("<H", body, 0)
                tp = 10
                for _ in range(nt):
                    fr, to = struct.unpack_from("<HH", body, tp)
                    (n,) = struct.unpack_from("<H", body, tp + 17)
                    tags.append((body[tp + 19:tp + 19 + n].decode(), fr, to))
                    tp += 19 + n
            cpos += csize
        assert cpos == pos + fsize
        pos += fsize
    assert pos == len(data)
    return {"w": w, "h": h, "frames": nframes, "layers": layers, "cels": cels, "durations": durations, "tags": tags}


def main():
    cmd = [str(Path(sys.argv[1]).resolve())] if len(sys.argv) > 1 else [sys.executable, "-m", "pixelart_mcp"]
    out = tempfile.mkdtemp(prefix="pixelart_test_")
    c = Client(cmd, out)
    try:
        init = c.send("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                     "clientInfo": {"name": "smoke", "version": "0"}})
        assert init["result"]["serverInfo"]["name"] == "pixelart-mcp"
        c.send("notifications/initialized", notify=True)
        tools = {t["name"] for t in c.send("tools/list")["result"]["tools"]}
        assert {"new_sprite", "draw_rows", "preview", "export"} <= tools, tools

        c.tool("new_sprite", name="spr_slime", width=16, height=16, frames=1, palette="pico8")
        c.tool("draw_rows", x=3, y=6, rows=[
            "....0000....",
            "..00bbbb00..",
            ".0bbb7bbbb0.",
            "0bbb77bbbbb0",
            "0bbbbbbbbbb0",
            "0bb0bbbb0bb0",
            "0bbbbbbbbbb0",
            ".0bbbbbbbb0.",
            "..00000000..",
        ])
        c.tool("draw_shapes", shapes=[{"type": "line", "x": 4, "y": 15, "x2": 11, "y2": 15, "color": "#1d2b53"}])
        c.tool("add_layer", name="shine")
        c.tool("draw_pixels", layer="shine", pixels=[{"x": 6, "y": 8, "color": "#fff1e8"}], mirror="x")
        c.tool("add_frame", copy_from=0, count=3)
        c.tool("transform", frame=1, layer=0, op="shift", dy=1)
        c.tool("transform", frame=2, layer=0, op="shift", dy=2)
        c.tool("transform", frame=3, layer=0, op="shift", dy=1)
        c.tool("set_frame_duration", all_frames=True, duration_ms=125)
        c.tool("draw_rows", rows=["zz"], expect_error=True)  # 'z' not in a 16-color palette
        c.tool("draw_pixels", pixels=[{"x": 0, "y": 0, "color": "#ff0000"}])
        c.tool("undo")

        px = json.loads(c.tool("get_pixels", frame=0)[0]["text"])
        assert px["rows"][0] == "." * 16, px["rows"][0]
        assert px["rows"][6][3:15] == "....0000....".replace(".", "."), px["rows"][6]
        assert px["rows"][15][4:12] == "1" * 8

        prev = c.tool("preview", grid=True)
        img = base64.b64decode(prev[0]["data"])
        pw, ph, _ = png.decode(img)
        assert prev[0]["type"] == "image" and pw > 64 and ph > 16

        res = c.tool("export", formats=["strip", "png", "frames", "sheet", "aseprite"],
                     tags=[{"name": "bounce", "from": 0, "to": 3, "direction": "pingpong"}])[0]["text"]
        folder = Path(out) / "spr_slime"
        sw, sh, strip = png.read(folder / "spr_slime_strip4.png")
        assert (sw, sh) == (64, 16), (sw, sh)
        # outline pixel of frame 0 at (3, 9) is black (pico8 index 0)
        assert tuple(strip[(9 * sw + 3) * 4:(9 * sw + 3) * 4 + 4]) == (0, 0, 0, 255)
        # mirrored shine pixel at (16-1-6, 8)
        assert tuple(strip[(8 * sw + 9) * 4:(8 * sw + 9) * 4 + 4]) == (0xff, 0xf1, 0xe8, 255)
        assert png.read(folder / "spr_slime_sheet.png")[:2] == (32, 32)
        assert (folder / "spr_slime_frames" / "spr_slime_3.png").exists()
        ase = parse_aseprite((folder / "spr_slime.aseprite").read_bytes())
        assert ase["frames"] == 4 and ase["layers"] == ["Layer 1", "shine"], ase
        assert ase["durations"] == [125] * 4 and ase["tags"] == [("bounce", 0, 3)], ase
        assert len(ase["cels"]) == 8, ase["cels"]

        c.tool("import_png", path=str(folder / "spr_slime_strip4.png"), name="spr_slime_copy")
        info = c.tool("sprite_info", sprite="spr_slime_copy")[0]["text"]
        assert "16x16" in info and "3 (100ms)" in info, info

        # state survives a restart
        c.close()
        c = Client(cmd, out)
        c.send("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "smoke", "version": "0"}})
        listing = c.tool("list_sprites")[0]["text"]
        assert "spr_slime: 16x16, 4 frame(s), 2 layer(s)" in listing, listing
        c.tool("open_sprite", name="spr_slime")
        c.tool("outline", all_frames=True, color="#29adff", diagonal=True)
        c.tool("undo")
        c.tool("redo")
        c.tool("move_frame", frame=0, to=3)
        c.tool("move_frame", frame=3, to=0)

        # 0.3 tools: project palettes, stamping, layers from PNGs, dithering, edge shading, gif, numbered frames
        c.tool("save_palette", name="forest_test", colors=["#1a1c2c", "#436d60", "#7fb069", "#e6aa68", "#ffffff"])
        c.tool("save_palette", name="forest_test", colors=["#000000"], expect_error=True)  # no overwrite by accident
        assert "forest_test" in c.tool("list_palettes")[0]["text"]
        c.tool("new_sprite", name="spr_bush", width=6, height=6, palette="forest_test")
        c.tool("draw_rows", rows=[".2222.", "222222", "222222", "222222", ".2222.", "..33.."])
        c.tool("shade_edge", light="top-left")
        bush = json.loads(c.tool("get_pixels")[0]["text"])
        assert bush["rows"][1][0] != "2" and bush["rows"][3][5] != "2", bush  # lit left edge, shaded right edge
        c.tool("new_sprite", name="spr_field", width=20, height=10, palette="forest_test", frames=2)
        c.tool("dither_fill", color="1", pattern="checker", h=2)
        field = json.loads(c.tool("get_pixels", sprite="spr_field")[0]["text"])
        assert field["rows"][0].startswith("1.1.1.") and field["rows"][1].startswith(".1.1.1"), field["rows"][:2]
        c.tool("stamp", source="spr_bush", sprite="spr_field", to_x=2, to_y=4, all_frames=True)
        c.tool("stamp", source="spr_bush", sprite="spr_field", to_x=12, to_y=4, flip_x=True, frame=1)
        f1 = json.loads(c.tool("get_pixels", sprite="spr_field", frame=1)[0]["text"])
        assert f1["rows"][9][4:6] != ".." and f1["rows"][9][14:16] != "..", f1["rows"]
        c.tool("stamp", source="spr_bush", to_x=0, to_y=0, rotate=45, expect_error=True)
        ground = bytearray(40 * 10 * 4)
        for x in range(40):
            ground[(9 * 40 + x) * 4:(9 * 40 + x) * 4 + 4] = bytes((90, 60, 30, 255))
        png.write(Path(out) / "ground_strip2.png", 40, 10, ground)
        c.tool("import_layer", path=str(Path(out) / "ground_strip2.png"), layer="ground", sprite="spr_field", at=0)
        info = c.tool("sprite_info", sprite="spr_field")[0]["text"]
        assert "0 'ground'" in info, info
        prev = c.tool("preview", sprites=["spr_bush", "spr_field"], background="#436D60")
        pw, ph, pbuf = png.decode(base64.b64decode(prev[0]["data"]))
        assert ph > pw / 4 and tuple(pbuf[(2 * pw + 2) * 4:(2 * pw + 2) * 4 + 3]) != (0x43, 0x6d, 0x60)
        c.tool("export", sprite="spr_field", formats=["frames", "gif"], frame_name="{name}_{n:03}", first_number=1,
               frames_folder=False)
        ff = Path(out) / "spr_field"
        assert (ff / "spr_field_001.png").exists() and (ff / "spr_field_002.png").exists()
        gw, gh, gframes = gif_decode((ff / "spr_field.gif").read_bytes())
        assert len(gframes) == 2 and gw % 20 == 0 and gw // 20 == gh // 10, (gw, gh, len(gframes))
        c.tool("export", sprite="spr_field", formats=["frames"], frame_name="../x_{n}", expect_error=True)
        new_tools(c, out)
        print(res)
    finally:
        c.close()
    studio_test(cmd, out)
    print("OK - all checks passed. Output in", out)


def new_tools(c, out):
    """Tags, blend modes, motion, palette swaps, directions, autotiles, GameMaker and the style guide."""
    c.tool("set_style_guide", palette="pico8", light="top-left", notes="chunky outlines")
    assert "chunky outlines" in c.tool("get_style_guide")[0]["text"]
    c.tool("new_sprite", name="spr_hero_right", width=16, height=16)
    c.tool("draw_shapes", shapes=[{"type": "rect", "x": 4, "y": 6, "w": 8, "h": 10, "color": "8", "filled": True},
                                  {"type": "rect", "x": 10, "y": 8, "w": 2, "h": 2, "color": "0", "filled": True}])
    c.tool("animate", kind="bob", frames=4, amount=1, split_y=10)
    c.tool("set_tag", name="idle", from_frame=0, to_frame=3, direction="pingpong")
    c.tool("add_frame", copy_from=0)
    c.tool("animate", kind="move", from_frame=4, frames=3, dx=4, dy=0, x=4, y=6, w=8, h=10)
    c.tool("set_tag", name="walk", from_frame=4, to_frame=7)
    info = c.tool("sprite_info")[0]["text"]
    assert "idle" in info and "walk" in info, info
    c.tool("add_layer", name="shade")
    c.tool("update_layer", layer="shade", blend="multiply", opacity=128)
    c.tool("update_layer", layer="shade", blend="nonsense", expect_error=True)
    c.tool("palette_swap", variants=[{"name": "spr_hero_blue_right", "hue": 180}])
    res = " ".join(x.get("text", "") for x in c.tool("mirror_directions", base="spr_hero"))
    assert "spr_hero_left" in res, res
    c.tool("export", sprite="spr_hero_right", formats=["strip", "aseprite"], split_tags=True)
    hf = Path(out) / "spr_hero_right"
    assert (hf / "spr_hero_right_idle_strip6.png").exists() and (hf / "spr_hero_right_walk_strip4.png").exists(), list(hf.iterdir())
    ase = (hf / "spr_hero_right.aseprite").read_bytes()
    assert b"idle" in ase and b"walk" in ase
    # 5 source tiles -> a 47-tile blob set
    c.tool("new_sprite", name="spr_ground", width=40, height=8)
    for i in range(5):
        c.tool("draw_shapes", shapes=[{"type": "rect", "x": i * 8 + 1, "y": 1, "w": 6, "h": 6, "color": "3", "filled": True}])
    c.tool("make_autotile", tile_size=8, layout="47")
    at = json.loads((Path(out) / "spr_ground_autotile" / "spr_ground_autotile_autotile.json").read_text())
    assert len(at["tiles"]) == 47, at.keys()
    c.tool("preview", sprite="spr_ground_autotile", tiled=True)
    # a GameMaker 2023+ project
    gm = Path(out) / "gm"
    (gm / "sprites").mkdir(parents=True)
    (gm / "game.yyp").write_text('{\n  "$GMProject":"",\n  "%Name":"game",\n  "resources":[\n  ],\n  "resourceType":"GMProject",\n  "resourceVersion":"2.0",\n}')
    c.tool("export_gamemaker", sprite="spr_hero_right", project=str(gm / "game.yyp"), split_tags=True)
    yyp = (gm / "game.yyp").read_text()
    for n in ("spr_hero_right", "spr_hero_right_idle", "spr_hero_right_walk"):
        assert f'sprites/{n}/{n}.yy' in yyp, yyp
        yy = json.loads(re.sub(r",(\s*[}\]])", r"\1", (gm / "sprites" / n / f"{n}.yy").read_text()))
        assert yy["width"] == 16 and len(yy["frames"]) == len(list((gm / "sprites" / n).glob("*.png")))
    c.tool("export", sprite="spr_hero_right", formats=["mp4"], expect_error=True)  # no editor, no ffmpeg here
    c.tool("set_style_guide", clear=True)


def studio_test(cmd, out):
    """Start the studio hub and check that MCP calls go through it and the web API works."""
    import time
    import urllib.error
    import urllib.request
    env = dict(os.environ, PYTHONPATH=str(ROOT), PIXELART_HOME=HOME)
    hub = subprocess.Popen(cmd + ["--studio", "--no-window", "--port", "47911", "--out", out],
                           stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, env=env)
    try:
        info_path = Path(HOME) / "studio.json"
        for _ in range(300):
            if info_path.exists() or hub.poll() is not None:
                break
            time.sleep(0.1)
        if not info_path.exists():
            hub.terminate()
            err = hub.communicate(timeout=10)[1].decode(errors="replace")
            raise AssertionError(f"studio did not start (exit {hub.returncode}):\n{err}")
        time.sleep(0.2)
        info = json.loads(info_path.read_text())
        base = f"http://127.0.0.1:{info['port']}"

        def http(path, body=None, token=info["token"], host=None):
            req = urllib.request.Request(base + path, data=None if body is None else json.dumps(body).encode(),
                                         method="POST" if body is not None else "GET")
            if token:
                req.add_header("X-Token", token)
            if host:
                req.add_header("Host", host)
            try:
                with urllib.request.urlopen(req, timeout=10) as r:
                    data = r.read()
                    return r.status, (json.loads(data) if r.headers.get_content_type() == "application/json" else data)
            except urllib.error.HTTPError as e:
                return e.code, None

        for _ in range(50):
            try:
                if http("/api/ping")[0] == 200:
                    break
            except OSError:
                time.sleep(0.1)
        assert http("/api/state", token="wrong")[0] == 401
        assert http("/api/state", host="evil.example:47911")[0] == 403
        code, page = http("/", token=None)
        assert code == 200 and info["token"].encode() in page and b"LO PixelArt" in page
        assert http("/reference", token=None)[0] == 200

        # an MCP client now forwards to the studio
        c = Client(cmd, out)
        c.send("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "smoke", "version": "0"}})
        c.tool("new_sprite", name="spr_live", width=8, height=8, palette="db16")
        c.tool("draw_shapes", shapes=[{"type": "rect", "x": 0, "y": 0, "w": 8, "h": 8, "color": "c", "filled": False}])
        st = http("/api/state")[1]
        assert any(s["name"] == "spr_live" for s in st["sprites"]), st
        assert [a["tool"] for a in st["activity"] if a["source"] == "AI"][-2:] == ["new_sprite", "draw_shapes"], st["activity"]
        sp = http("/api/sprite?name=spr_live")[1]
        assert sp["width"] == 8 and len(sp["frames"]) == 1

        # the user paints a pixel in the studio; the AI sees it
        cel = bytearray(base64.b64decode(sp["frames"][0]["cels"][0]))
        cel[(4 * 8 + 4) * 4:(4 * 8 + 4) * 4 + 4] = bytes((255, 0, 0, 255))
        assert http("/api/cel", {"sprite": "spr_live", "frame": 0, "layer": 0, "data": base64.b64encode(bytes(cel)).decode()})[0] == 200
        px = json.loads(c.tool("get_pixels", sprite="spr_live")[0]["text"])
        assert px["legend"][px["rows"][4][4]] == "#ff0000", px

        # references: saved by the user, read by the AI
        ref_png = png.encode(4, 4, bytes((10, 20, 30, 255)) * 16)
        assert http("/api/reference", {"name": "my knight", "data": "data:image/png;base64," + base64.b64encode(ref_png).decode()})[0] == 200
        assert "my knight: 4x4" in c.tool("list_references")[0]["text"]
        img = c.tool("get_reference", name="my knight")
        assert img[0]["type"] == "image" and base64.b64decode(img[0]["data"]) == ref_png
        assert http("/api/reference", {"name": "../evil", "data": base64.b64encode(ref_png).decode()})[0] == 400

        # animated GIFs for the drag-out corner and the line-up
        code, data = http("/api/gif/spr_live.gif")
        assert code == 200 and gif_decode(data)[2], code
        code, data = http("/api/gif/lineup.gif?names=spr_live,spr_slime&bg=%23436d60")
        assert code == 200 and len(gif_decode(data)[2]) >= 1
        assert http("/api/gif/..%2Fevil.gif")[0] == 400
        code, r = http("/api/gif_file", {"names": ["spr_live"]})
        assert code == 200 and Path(r["path"]).read_bytes()[:6] == b"GIF89a", r
        assert ".preview" in Path(r["path"]).parts, r  # must not overwrite exported GIFs
        assert http("/api/native", {"action": "drag_file", "path": r["path"]})[1]["ok"] is False  # no app window here
        assert http("/api/reveal", {"path": "/etc/passwd"})[0] == 400

        # what the user has open and selected reaches the AI
        assert http("/api/editor_state", {"sprite": "spr_live", "frame": 0, "layer": "Layer 1",
                                          "selection": {"x": 2, "y": 2, "w": 3, "h": 3}})[0] == 200
        http("/api/state")
        es = c.tool("get_editor_state")
        assert "spr_live" in " ".join(x.get("text", "") for x in es) and any(x["type"] == "image" for x in es), es
        assert http("/api/open_url", {"url": "https://evil.example/"})[0] == 400
        assert http("/api/video_save", {"name": "spr_live", "data": base64.b64encode(b"not a video").decode()})[0] == 400
        code, sg = http("/api/style_guide", {"clear": True, "light": "top-right"})
        assert code == 200 and http("/api/style_guide")[1] == {"light": "top-right"}, sg
        http("/api/style_guide", {"clear": True})
        assert http("/intro.png", token=None)[0] == 200 and http("/intro.wav", token=None)[0] == 200
        c.close()
    finally:
        hub.terminate()
        hub.wait(timeout=10)


if __name__ == "__main__":
    main()
