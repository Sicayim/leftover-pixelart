"""End-to-end test: talks to the server over stdio like an AI client would.

Usage:
  python tests/smoke_test.py                 # runs `python -m pixelart_mcp`
  python tests/smoke_test.py dist/pixelart-mcp[.exe]   # runs a built executable
"""
import base64
import json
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


class Client:
    def __init__(self, cmd, out):
        env = dict(os.environ, PYTHONPATH=str(ROOT))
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
        print(res)
        print("OK - all checks passed. Output in", out)
    finally:
        c.close()


if __name__ == "__main__":
    main()
