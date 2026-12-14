"""LO PixelArt: a local editor window that shares sprites live with the AI.

The studio process runs a small HTTP server on 127.0.0.1 and owns the sprites while it is open.
MCP server processes (started by Claude Desktop, Gemini CLI, ...) find it through
~/.pixelart-mcp/studio.json and forward every tool call to it, so the editor shows each AI
change as it happens and the user's own painting goes to the same sprites.
"""
import base64
import binascii
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlparse

from . import __version__, gif, native, updater
from .canvas import SpriteError
from .tools import NAME_RE, REF_NAME_RE, Workspace, lineup_animation, sprite_gif

SETTINGS_DIR = Path(os.environ.get("PIXELART_HOME") or (Path.home() / ".pixelart-mcp")).expanduser()
STUDIO_FILE = SETTINGS_DIR / "studio.json"
CONFIG_FILE = SETTINGS_DIR / "config.json"
DEFAULT_PORT = 47823
WEB_DIR = Path(__file__).resolve().parent / "web"
IDLE_EXIT_SECONDS = 30 * 60
MAX_BODY = 64 * 1024 * 1024
PNG_SIG = b"\x89PNG\r\n\x1a\n"


def log(*args):
    try:
        print("[pixelart-studio]", *args, file=sys.stderr, flush=True)
    except (OSError, ValueError):
        pass


# ---- settings shared by the MCP server and the studio ----------------------

def remember_out_dir(out):
    try:
        SETTINGS_DIR.mkdir(parents=True, exist_ok=True)
        CONFIG_FILE.write_text(json.dumps({"out": str(out)}), "utf-8")
    except OSError:
        pass


def remembered_out_dir():
    try:
        return Path(json.loads(CONFIG_FILE.read_text("utf-8"))["out"])
    except (OSError, ValueError, KeyError):
        return None


def read_studio_info():
    try:
        info = json.loads(STUDIO_FILE.read_text("utf-8"))
        return info if "port" in info and "token" in info else None
    except (OSError, ValueError):
        return None


def _request(info, path, body=None, source=None, timeout=120):
    url = f"http://127.0.0.1:{info['port']}{path}"
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(url, data=data, method="POST" if body is not None else "GET")
    req.add_header("X-Token", info["token"])
    req.add_header("Content-Type", "application/json")
    if source:
        req.add_header("X-Source", source)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


def studio_alive(info=None):
    info = info or read_studio_info()
    if not info:
        return None
    try:
        if _request(info, "/api/ping", timeout=1.0).get("ok"):
            return info
    except (OSError, ValueError, urllib.error.URLError):
        pass
    return None


def call_studio(info, name, args):
    """Forward an MCP tool call to the running studio. Raises OSError if it is not reachable."""
    return _request(info, "/api/tool", {"name": name, "args": args}, source="AI")


def studio_url(info, page="editor", sprite=None):
    base = f"http://127.0.0.1:{info['port']}"
    if page == "reference":
        return base + "/reference"
    return base + "/" + (f"?sprite={quote(sprite)}" if sprite else "")


# ---- opening a window --------------------------------------------------------

def _chromium_candidates():
    if sys.platform == "win32":
        roots = [os.environ.get(k) for k in ("PROGRAMFILES(X86)", "PROGRAMFILES", "LOCALAPPDATA")]
        rels = [r"Microsoft\Edge\Application\msedge.exe", r"Google\Chrome\Application\chrome.exe",
                r"BraveSoftware\Brave-Browser\Application\brave.exe"]
        return [str(Path(r) / rel) for r in roots if r for rel in rels if (Path(r) / rel).exists()]
    if sys.platform == "darwin":
        return []
    return [p for p in (shutil.which(n) for n in ("google-chrome", "chromium", "chromium-browser",
                                                  "microsoft-edge", "brave-browser")) if p]


def open_window(url, page="editor"):
    """Open url in the studio's own window; without one, a chromeless Chrome/Edge app window or the browser."""
    if native.running():
        try:
            native.open_page(url, page)
            return
        except Exception as e:
            log("native window failed:", e)
    args = [f"--app={url}", "--window-size=1440,900"]
    try:
        if sys.platform == "darwin":
            # Run the browser's own binary: if it is already running it hands --app to the open
            # instance (`open -na ... --args` is ignored by a running Chrome).
            for app, exe in (("Google Chrome", "Google Chrome"), ("Microsoft Edge", "Microsoft Edge"),
                             ("Brave Browser", "Brave Browser"), ("Chromium", "Chromium")):
                for root in (Path("/Applications"), Path.home() / "Applications"):
                    binary = root / f"{app}.app" / "Contents" / "MacOS" / exe
                    if binary.exists():
                        subprocess.Popen([str(binary), *args], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                         stderr=subprocess.DEVNULL, start_new_session=True)
                        return
        else:
            for exe in _chromium_candidates():
                subprocess.Popen([exe, *args], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return
    except OSError as e:
        log("could not open app window:", e)
    webbrowser.open(url)


def launch_studio_process(out_dir, page="editor", sprite=None, wait=10.0):
    """Start the studio as a background process (used by the MCP open_studio tool)."""
    if getattr(sys, "frozen", False):
        cmd = [sys.executable]
        cwd = None
    else:
        cmd = [sys.executable, "-m", "pixelart_mcp"]
        cwd = str(Path(__file__).resolve().parent.parent)
    cmd += ["--studio", "--background", "--out", str(out_dir), "--page", page]
    if sprite:
        cmd += ["--sprite", sprite]
    kw = dict(stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd=cwd)
    if sys.platform == "win32":
        kw["creationflags"] = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    else:
        kw["start_new_session"] = True
    subprocess.Popen(cmd, **kw)
    deadline = time.time() + wait
    while time.time() < deadline:
        info = studio_alive()
        if info:
            return info
        time.sleep(0.2)
    return None


# ---- the hub -----------------------------------------------------------------

class Hub:
    def __init__(self, out_dir, port, token, background=False):
        self.ws = Workspace(out_dir)
        self.port = port
        self.token = token
        self.lock = threading.RLock()
        self.activity = deque(maxlen=60)
        self.last_seen = time.time()
        self.background = background
        self.info = {"port": port, "token": token}
        self.ws.studio_opener = self._open_from_tool
        self._next_id = 1
        self.settings_dir = SETTINGS_DIR
        self._gif_cache = {}
        self.editor = {}          # what the user has open, posted by the editor page
        self.last_poll = 0.0      # when an editor page last asked for the state
        self.video_jobs = {}      # mp4s the AI asked for, rendered by the editor page
        self._job_id = 0
        self.ws.editor_state = self.editor_state
        self.ws.video_renderer = self.render_video

    # ---- the editor page as a helper for the AI ----
    def editor_state(self):
        if time.time() - self.last_poll > 5 or not self.editor:
            return None
        return {k: v for k, v in self.editor.items() if k != "t"}

    def set_editor_state(self, body):
        keep = ("sprite", "frame", "layer", "tool", "color", "color2", "selection", "zoom", "frames_selected", "tag")
        self.editor = {k: body.get(k) for k in keep if body.get(k) is not None}
        self.editor["t"] = time.time()
        return {"ok": True}

    def _wait_unlocked(self, ev, timeout):
        # the AI's tool call holds the lock; let the editor's requests through while it renders
        n = 0
        while True:
            try:
                self.lock.release()
                n += 1
            except RuntimeError:
                break
        try:
            return ev.wait(timeout)
        finally:
            for _ in range(n):
                self.lock.acquire()

    def render_video(self, name, scale, background, repeat):
        """Ask an open editor page to encode an mp4 (WebCodecs). None if no editor is open."""
        if time.time() - self.last_poll > 3:
            return None
        self._job_id += 1
        jid = self._job_id
        job = {"id": jid, "name": name, "scale": scale, "background": background or "", "repeat": repeat,
               "event": threading.Event(), "data": None, "error": None, "claimed": False}
        self.video_jobs[jid] = job
        try:
            if not self._wait_unlocked(job["event"], 180):
                raise SpriteError("the editor did not finish the video in time")
            if job["error"]:
                raise SpriteError("the editor could not make the video: " + job["error"])
            return job["data"]
        finally:
            self.video_jobs.pop(jid, None)

    def video_result(self, body):
        job = self.video_jobs.get(int(body.get("id", 0)))
        if not job:
            return {"ok": False}
        if body.get("error"):
            job["error"] = str(body["error"])[:300]
        else:
            job["data"] = base64.b64decode(body.get("data", ""))
        job["event"].set()
        return {"ok": True}

    def save_video(self, body):
        name = body.get("name")
        if not isinstance(name, str) or not NAME_RE.match(name):
            raise SpriteError("bad sprite name")
        data = base64.b64decode(body.get("data", ""))
        if data[4:8] != b"ftyp":
            raise SpriteError("not an mp4")
        folder = self.ws.out_dir / name
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{name}.mp4"
        path.write_bytes(data)
        with self.lock:
            self._log("you", "export", name, None, False, f"saved {path.name}")
        return {"ok": True, "path": str(path)}

    def _log(self, source, tool, sprite, frame, error, text):
        self.activity.append({"id": self._next_id, "t": time.time(), "source": source, "tool": tool,
                              "sprite": sprite, "frame": frame, "error": error, "text": text})
        self._next_id += 1

    def _open_from_tool(self, page, sprite):
        url = studio_url(self.info, page, sprite)
        open_window(url, page)
        return f"Opened LO PixelArt ({page}) at {url}"

    # ---- GIFs for the drag-out corner and the line-up ----
    def gif_bytes(self, names, scale=None, background=None):
        with self.lock:
            sps = [self.ws.get(n) for n in names]
            key = (tuple(names), tuple(self.ws.revs.get(n, 0) for n in names), scale, background)
            hit = self._gif_cache.get(key)
            if hit:
                return hit
            big = max(max(sp.width, sp.height) for sp in sps)
            s = scale or max(1, min(8, 256 // big))
            if len(sps) == 1:
                data = sprite_gif(sps[0], s, background)
            else:
                from .tools import _bg_color
                W, H, frames, durs = lineup_animation(sps, s, background)
                data = gif.encode(W, H, frames, durs, background=_bg_color(background))
            if len(self._gif_cache) > 12:
                self._gif_cache.pop(next(iter(self._gif_cache)))
            self._gif_cache[key] = data
            return data

    def gif_file(self, body):
        names = body.get("names") or [body.get("name")]
        for n in names:
            if not isinstance(n, str) or not NAME_RE.match(n):
                raise SpriteError("bad sprite name")
        data = self.gif_bytes(names, _opt_int(body.get("scale")), body.get("background") or None)
        # a scratch copy for drag-out/copy: never on top of files the user exported themselves
        folder = self.ws.out_dir / ".preview" / "gif"
        fname = (names[0] if len(names) == 1 else "lineup_" + "_".join(names)[:120]) + ".gif"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / fname
        path.write_bytes(data)
        return {"path": str(path)}

    def is_export_file(self, path):
        try:
            p = Path(path).resolve()
            return p.is_file() and p.suffix.lower() in (".gif", ".png", ".mp4") and self.ws.out_dir.resolve() in p.parents
        except OSError:
            return False

    def reveal(self, body):
        path = Path(body.get("path") or self.ws.out_dir)
        if not (path == self.ws.out_dir or self.is_export_file(path)):
            raise SpriteError("can only show files in the sprites folder")
        if sys.platform == "darwin":
            subprocess.Popen(["open", "-R", str(path)] if path.is_file() else ["open", str(path)])
        elif sys.platform == "win32":
            subprocess.Popen(["explorer", f"/select,{path}"] if path.is_file() else ["explorer", str(path)])
        else:
            subprocess.Popen(["xdg-open", str(path.parent if path.is_file() else path)])
        return {"ok": True}

    def tool(self, name, args, source):
        with self.lock:
            try:
                content = self.ws.call(name, args or {})
                result = {"content": content, "isError": False}
            except (SpriteError, KeyError, TypeError, ValueError, OSError) as e:
                result = {"content": [{"type": "text", "text": f"Error: {e}"}], "isError": True}
            text = next((c["text"] for c in result["content"] if c["type"] == "text"), "")
            sprite = (args or {}).get("sprite") or (args or {}).get("name") or self.ws.active
            self._log(source, name, sprite if isinstance(sprite, str) else None, (args or {}).get("frame"),
                      result["isError"], text.splitlines()[0][:200] if text else "")
            return result

    def state(self):
        self.last_poll = time.time()
        job = next((j for j in self.video_jobs.values() if not j["claimed"]), None)
        if job:
            job["claimed"] = True
            job_info = {k: job[k] for k in ("id", "name", "scale", "background", "repeat")}
        else:
            job_info = None
        with self.lock:
            sprites = []
            for n in self.ws.all_names():
                try:
                    sp = self.ws.get(n)
                except Exception:
                    continue
                sprites.append({"name": n, "width": sp.width, "height": sp.height,
                                "frames": len(sp.frames), "rev": self.ws.revs.get(n, 0)})
            return {"rev": self.ws.rev, "active": self.ws.active, "sprites": sprites,
                    "activity": list(self.activity), "references": self.ws.reference_names(),
                    "out": str(self.ws.out_dir), "version": __version__, "video_job": job_info}

    def sprite_json(self, name):
        with self.lock:
            sp = self.ws.get(name)
            return {"name": sp.name, "width": sp.width, "height": sp.height,
                    "palette": [list(c) for c in sp.palette], "layers": sp.layers, "tags": sp.tags,
                    "frames": [{"duration": f["duration"],
                                "cels": [base64.b64encode(bytes(c)).decode() for c in f["cels"]]}
                               for f in sp.frames],
                    "rev": self.ws.revs.get(sp.name, 0),
                    "canUndo": bool(sp.history), "canRedo": bool(sp.future)}

    def set_cel(self, body):
        with self.lock:
            sp = self.ws.get(body.get("sprite"))
            fi = sp.frame_index(int(body.get("frame", 0)))
            li = sp.layer_index(body.get("layer", 0))
            data = base64.b64decode(body["data"])
            if len(data) != sp.width * sp.height * 4:
                raise SpriteError("cel data has the wrong size (the sprite may have been resized); reload")
            sp.snapshot()
            sp.frames[fi]["cels"][li] = bytearray(data)
            self.ws.save(sp)
            self.ws.active = sp.name
            self._log("you", "paint", sp.name, fi, False, f"painted frame {fi}, layer '{sp.layers[li]['name']}'")
            return {"rev": self.ws.revs[sp.name]}

    def save_reference(self, body):
        name = str(body.get("name", "")).strip()
        if not REF_NAME_RE.match(name):
            raise SpriteError("reference name: letters, digits, spaces, - and _ only (max 64)")
        data = body.get("data", "")
        if "," in data:
            data = data.split(",", 1)[1]
        raw = base64.b64decode(data)
        if not raw.startswith(PNG_SIG):
            raise SpriteError("reference must be a PNG")
        with self.lock:
            self.ws.ref_dir.mkdir(parents=True, exist_ok=True)
            (self.ws.ref_dir / f"{name}.png").write_bytes(raw)
            self._log("you", "reference", None, None, False, f"saved reference '{name}'")
        return {"ok": True, "path": str(self.ws.ref_dir / f"{name}.png")}

    def delete_reference(self, body):
        name = str(body.get("name", ""))
        if not REF_NAME_RE.match(name):
            raise SpriteError("bad reference name")
        p = self.ws.ref_dir / f"{name}.png"
        if p.exists():
            p.unlink()
        return {"ok": True}

    def delete_sprite(self, body):
        with self.lock:
            name = body.get("name")
            self.ws.get(name)
            self.ws.delete(name)
        return {"ok": True}


def _opt_int(v):
    try:
        return max(1, min(16, int(v))) if v not in (None, "") else None
    except (TypeError, ValueError):
        return None


def make_handler(hub):
    allowed_hosts = {f"127.0.0.1:{hub.port}", f"localhost:{hub.port}"}
    pages = {"/": "editor.html", "/index.html": "editor.html", "/reference": "reference.html"}

    class Handler(BaseHTTPRequestHandler):
        server_version = "PixelArtStudio/" + __version__

        def log_message(self, fmt, *args):  # quiet
            pass

        def _send(self, code, body, ctype="application/json", extra=None):
            if isinstance(body, (dict, list)):
                body = json.dumps(body).encode()
            elif isinstance(body, str):
                body = body.encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def _guard(self, api):
            hub.last_seen = time.time()
            if self.headers.get("Host") not in allowed_hosts:
                self._send(403, {"error": "bad host"})
                return False
            if api:
                q = parse_qs(urlparse(self.path).query)
                tok = self.headers.get("X-Token") or (q.get("token") or [""])[0]
                if not secrets.compare_digest(tok, hub.token):
                    self._send(401, {"error": "bad token"})
                    return False
            return True

        def _body(self):
            n = int(self.headers.get("Content-Length") or 0)
            if n > MAX_BODY:
                raise SpriteError("request too large")
            return json.loads(self.rfile.read(n) or b"{}")

        def do_GET(self):
            url = urlparse(self.path)
            if url.path in ("/intro.png", "/intro.wav", "/icon.png"):
                if not self._guard(False):
                    return
                f = WEB_DIR / url.path[1:]
                ctype = "audio/wav" if f.suffix == ".wav" else "image/png"
                return self._send(200, f.read_bytes(), ctype, {"Cache-Control": "max-age=86400"})
            if url.path in pages:
                if not self._guard(False):
                    return
                html = (WEB_DIR / pages[url.path]).read_text("utf-8").replace("__TOKEN__", hub.token)
                return self._send(200, html, "text/html; charset=utf-8",
                                  {"Content-Security-Policy": "default-src 'self'; img-src 'self' data: blob:; "
                                                              "style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'"})
            if not url.path.startswith("/api/") or not self._guard(True):
                if not url.path.startswith("/api/"):
                    self._send(404, {"error": "not found"})
                return
            q = parse_qs(url.query)
            try:
                if url.path == "/api/ping":
                    return self._send(200, {"ok": True, "version": __version__, "out": str(hub.ws.out_dir)})
                if url.path == "/api/state":
                    return self._send(200, hub.state())
                if url.path == "/api/sprite":
                    return self._send(200, hub.sprite_json(q.get("name", [None])[0]))
                if url.path.startswith("/api/gif/"):
                    # /api/gif/<name>.gif or /api/gif/lineup.gif?names=a,b — the file name is what a drag-out saves as
                    names = [n for n in q.get("names", [""])[0].split(",") if n] or [url.path[9:].removesuffix(".gif")]
                    for n in names:
                        if not NAME_RE.match(n):
                            raise SpriteError("bad sprite name")
                    data = hub.gif_bytes(names, _opt_int(q.get("scale", [None])[0]), q.get("bg", [None])[0] or None)
                    return self._send(200, data, "image/gif",
                                      {"Content-Disposition": f'inline; filename="{url.path[9:]}"'})
                if url.path == "/api/update":
                    return self._send(200, updater.check(q.get("force", [""])[0] == "1"))
                if url.path == "/api/style_guide":
                    return self._send(200, hub.ws.style_guide())
                if url.path == "/api/reference":
                    name = q.get("name", [""])[0]
                    if not REF_NAME_RE.match(name):
                        raise SpriteError("bad reference name")
                    p = hub.ws.ref_dir / f"{name}.png"
                    if not p.is_file():
                        return self._send(404, {"error": "no such reference"})
                    return self._send(200, p.read_bytes(), "image/png")
                self._send(404, {"error": "not found"})
            except (SpriteError, ValueError, KeyError, OSError) as e:
                self._send(400, {"error": str(e)})

        def do_POST(self):
            url = urlparse(self.path)
            if not self._guard(True):
                return
            try:
                body = self._body()
                if url.path == "/api/tool":
                    source = "AI" if self.headers.get("X-Source") == "AI" else "you"
                    return self._send(200, hub.tool(body.get("name"), body.get("args") or {}, source))
                if url.path == "/api/cel":
                    return self._send(200, hub.set_cel(body))
                if url.path == "/api/reference":
                    return self._send(200, hub.save_reference(body))
                if url.path == "/api/reference_delete":
                    return self._send(200, hub.delete_reference(body))
                if url.path == "/api/sprite_delete":
                    return self._send(200, hub.delete_sprite(body))
                if url.path == "/api/quit":
                    self._send(200, {"ok": True})
                    threading.Thread(target=hub.httpd.shutdown, daemon=True).start()
                    if native.running():
                        threading.Timer(0.3, native.quit_all).start()
                    return
                if url.path == "/api/open":
                    page = "reference" if body.get("page") == "reference" else "editor"
                    url_ = studio_url(hub.info, page, body.get("sprite"))
                    if body.get("ref"):
                        url_ += "#" + quote(str(body["ref"]))
                    open_window(url_, page)
                    return self._send(200, {"ok": True})
                if url.path == "/api/native":
                    # drag-out, copy and paste through the app window (only when it is running)
                    if not native.running() or native._bridge is None:
                        return self._send(200, {"ok": False, "error": "not in the app window"})
                    b, act = native._bridge, body.get("action")
                    if act == "drag_file":
                        return self._send(200, b.drag_file(str(body.get("path", ""))))
                    if act == "copy_file":
                        return self._send(200, b.copy_file(str(body.get("path", ""))))
                    if act == "copy_png":
                        return self._send(200, b.copy_png(str(body.get("data", ""))))
                    if act == "read_png":
                        return self._send(200, {"ok": True, "data": b.read_png()})
                    if act == "play_intro":
                        return self._send(200, b.play_sound(str(WEB_DIR / "intro.wav")))
                    if act == "stop_sound":
                        return self._send(200, b.stop_sound())
                    if act == "pick_file":
                        return self._send(200, b.pick_file())
                    return self._send(400, {"error": "unknown action"})
                if url.path == "/api/gif_file":
                    return self._send(200, hub.gif_file(body))
                if url.path == "/api/editor_state":
                    return self._send(200, hub.set_editor_state(body))
                if url.path == "/api/video_result":
                    return self._send(200, hub.video_result(body))
                if url.path == "/api/video_save":
                    return self._send(200, hub.save_video(body))
                if url.path == "/api/style_guide":
                    return self._send(200, hub.tool("set_style_guide", body, "you"))
                if url.path == "/api/open_url":
                    u = str(body.get("url", ""))
                    if not u.startswith(f"https://github.com/{updater.REPO}/"):
                        raise SpriteError("only the LO PixelArt release page can be opened")
                    webbrowser.open(u)
                    return self._send(200, {"ok": True})
                if url.path == "/api/update_install":
                    cmd = updater.install()
                    self._send(200, {"ok": True})
                    updater.relaunch(cmd)
                    threading.Thread(target=hub.httpd.shutdown, daemon=True).start()
                    if native.running():
                        threading.Timer(0.3, native.quit_all).start()
                    return
                if url.path == "/api/reveal":
                    return self._send(200, hub.reveal(body))
                self._send(404, {"error": "not found"})
            except (SpriteError, ValueError, KeyError, OSError, binascii.Error, RuntimeError) as e:
                self._send(400, {"error": str(e)})

    return Handler


def _bind(port):
    for p in range(port, port + 20):
        try:
            return ThreadingHTTPServer(("127.0.0.1", p), None), p
        except OSError:
            continue
    raise OSError("no free port for the studio")


def run_studio(out_dir, page="editor", sprite=None, background=False, open_ui=True, port=None):
    existing = studio_alive()
    if existing:
        print(f"LO PixelArt is already running: {studio_url(existing, page, sprite)}", flush=True)
        if open_ui:
            try:
                _request(existing, "/api/open", {"page": page, "sprite": sprite}, timeout=10)
            except (OSError, ValueError):
                open_window(studio_url(existing, page, sprite), page)
        return
    updater.cleanup_old()
    port = port or int(os.environ.get("PIXELART_PORT", DEFAULT_PORT))
    httpd, port = _bind(port)
    token = secrets.token_urlsafe(24)
    hub = Hub(out_dir, port, token, background)
    if sprite:
        try:
            hub.ws.get(sprite)
            hub.ws.active = sprite
        except SpriteError:
            pass
    hub.httpd = httpd
    httpd.RequestHandlerClass = make_handler(hub)
    httpd.daemon_threads = True
    SETTINGS_DIR.mkdir(parents=True, exist_ok=True)
    info = {"port": port, "token": token, "pid": os.getpid(), "out": str(hub.ws.out_dir), "version": __version__}
    STUDIO_FILE.write_text(json.dumps(info), "utf-8")
    remember_out_dir(hub.ws.out_dir)
    url = studio_url(info, page, sprite)
    use_native = open_ui and native.available()
    msg = (f"LO PixelArt {__version__}\n"
           f"  Editor:    {url}\n"
           f"  Reference: {studio_url(info, 'reference')}\n"
           f"  Sprites:   {hub.ws.out_dir}\n"
           + ("Close the studio window to quit.\n" if use_native else
              "Keep this window open while you use the studio. AI apps connected through MCP draw into it live.\n"
              "Press Ctrl+C to quit."))
    try:
        print(msg, flush=True)
    except (OSError, ValueError):
        pass
    server = threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.5}, daemon=True)
    server.start()
    try:
        if use_native:
            try:
                native.run(hub, url, page)  # returns when the last window is closed
                return
            except Exception as e:
                log("native window unavailable, using the browser:", e)
        if open_ui:
            threading.Timer(0.3, open_window, args=(url, page)).start()
        if background:
            def watchdog():
                while server.is_alive():
                    time.sleep(30)
                    if time.time() - hub.last_seen > IDLE_EXIT_SECONDS:
                        httpd.shutdown()
                        return
            threading.Thread(target=watchdog, daemon=True).start()
        while server.is_alive():
            server.join(0.5)
    except KeyboardInterrupt:
        pass
    finally:
        try:
            httpd.shutdown()
        except Exception:
            pass
        httpd.server_close()
        try:
            cur = read_studio_info()
            if cur and cur.get("token") == token:
                STUDIO_FILE.unlink()
        except OSError:
            pass
