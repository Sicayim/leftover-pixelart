"""MCP server over stdio (JSON-RPC 2.0, one message per line). Standard library only."""
import argparse
import json
import os
import stat
import sys
import traceback
from pathlib import Path

from . import __version__
from . import studio
from .canvas import SpriteError
from .tools import INSTRUCTIONS, TOOLS, Workspace

SUPPORTED_PROTOCOLS = ["2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05"]


def log(*args):
    print("[pixelart-mcp]", *args, file=sys.stderr, flush=True)


def default_out_dir():
    env = os.environ.get("PIXELART_OUT")
    if env:
        return Path(env).expanduser()
    return Path.home() / "Documents" / "PixelArtMCP"


class Server:
    def __init__(self, out_dir):
        self.ws = Workspace(out_dir)
        self.ws.studio_opener = self._open_studio

    def _open_studio(self, page, sprite):
        info = studio.studio_alive()
        if info:
            studio._request(info, "/api/open", {"page": page, "sprite": sprite}, timeout=10)
            return f"Opened LO PixelArt ({page}): {studio.studio_url(info, page, sprite)}"
        info = studio.launch_studio_process(self.ws.out_dir, page, sprite)
        if not info:
            raise SpriteError("the studio did not start; the user can start it by double-clicking pixelart-mcp")
        return (f"Started LO PixelArt ({page}): {studio.studio_url(info, page, sprite)}. "
                "From now on every tool call shows up live in the editor.")

    def handle(self, msg):
        """Return a response dict, or None for notifications."""
        method = msg.get("method")
        mid = msg.get("id")
        params = msg.get("params") or {}
        if mid is None:  # notification (initialized, cancelled, ...)
            return None
        try:
            if method == "initialize":
                asked = params.get("protocolVersion")
                version = asked if asked in SUPPORTED_PROTOCOLS else SUPPORTED_PROTOCOLS[0]
                result = {
                    "protocolVersion": version,
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {"name": "pixelart-mcp", "title": "Pixel Art for GameMaker", "version": __version__},
                    "instructions": INSTRUCTIONS + f"\nOutput folder: {self.ws.out_dir}" + ("\n" + self.ws.style_guide_text() if self.ws.style_guide() else ""),
                }
            elif method == "ping":
                result = {}
            elif method == "tools/list":
                result = {"tools": TOOLS}
            elif method == "tools/call":
                result = self.call_tool(params.get("name"), params.get("arguments") or {})
            elif method in ("resources/list", "prompts/list"):
                result = {method.split("/")[0]: []}
            else:
                return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"method not found: {method}"}}
        except Exception as e:  # protocol-level failure
            log(traceback.format_exc())
            return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32603, "message": str(e)}}
        return {"jsonrpc": "2.0", "id": mid, "result": result}

    def call_tool(self, name, args):
        # While the studio is open it owns the sprites: forward the call so the editor updates live.
        info = studio.read_studio_info()
        if info and name != "open_studio":
            try:
                return studio.call_studio(info, name, args)
            except (OSError, ValueError) as e:
                log(f"studio not reachable ({e}); working locally")
        try:
            content = self.ws.call(name, args)
            return {"content": content, "isError": False}
        except (SpriteError, KeyError, TypeError, ValueError, OSError) as e:
            if not isinstance(e, SpriteError):
                log(traceback.format_exc())
            msg = str(e)
            if isinstance(e, TypeError) and "argument" in msg:
                msg = f"bad arguments for {name}: {msg.split(') ', 1)[-1]}"
            return {"content": [{"type": "text", "text": f"Error: {msg}"}], "isError": True}


def serve(out_dir):
    server = Server(out_dir)
    log(f"v{__version__} ready, output folder {server.ws.out_dir}")
    stdin = sys.stdin.buffer
    stdout = sys.stdout.buffer
    for raw in stdin:
        line = raw.strip()
        if not line:
            continue
        try:
            msg = json.loads(line.decode("utf-8"))
        except ValueError:
            resp = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}}
        else:
            if isinstance(msg, list):  # batch (older protocol versions)
                resp = [r for r in (server.handle(m) for m in msg) if r is not None] or None
            else:
                resp = server.handle(msg)
        if resp is not None:
            stdout.write(json.dumps(resp, separators=(",", ":")).encode("utf-8") + b"\n")
            stdout.flush()


def _started_by_user():
    """True when a person started us (terminal, double-click, Dock) rather than an AI app.
    AI apps talk MCP over a pipe on stdin; a terminal is a tty, Finder/Dock give /dev/null."""
    try:
        if sys.stdin is None or sys.stdin.isatty():
            return True
        mode = os.fstat(sys.stdin.fileno()).st_mode
        return not (stat.S_ISFIFO(mode) or stat.S_ISSOCK(mode) or stat.S_ISREG(mode))
    except (OSError, ValueError, AttributeError):
        return sys.stdin is None


def main(argv=None):
    ap = argparse.ArgumentParser(prog="pixelart-mcp", description="MCP server that lets AI assistants draw pixel art for GameMaker.")
    ap.add_argument("--out", help="Output folder (default: $PIXELART_OUT or ~/Documents/PixelArtMCP)")
    ap.add_argument("--version", action="version", version=f"pixelart-mcp {__version__}")
    ap.add_argument("--print-config", action="store_true",
                    help="Print the JSON snippet to paste into Claude Desktop / Gemini CLI settings, then exit.")
    ap.add_argument("--studio", action="store_true",
                    help="Open LO PixelArt, the editor window (the default when started from a terminal or by double-click).")
    ap.add_argument("--mcp", action="store_true", help="Run as an MCP stdio server even when started from a terminal.")
    ap.add_argument("--page", default="editor", choices=["editor", "reference"], help=argparse.SUPPRESS)
    ap.add_argument("--sprite", help=argparse.SUPPRESS)
    ap.add_argument("--background", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--no-window", action="store_true", help="Studio: don't open a window.")
    ap.add_argument("--port", type=int, help="Studio: port to listen on (default 47823).")
    args = ap.parse_args(argv)
    if args.out:
        out = Path(args.out).expanduser()
    elif os.environ.get("PIXELART_OUT"):
        out = default_out_dir()
    else:
        out = studio.remembered_out_dir() or default_out_dir()
    if args.print_config:
        exe = sys.executable if getattr(sys, "frozen", False) else None
        entry = {"command": exe, "args": ["--out", str(out)]} if exe else \
            {"command": sys.executable, "args": ["-m", "pixelart_mcp", "--out", str(out)],
             "env": {"PYTHONPATH": str(Path(__file__).resolve().parent.parent)}}
        print(json.dumps({"mcpServers": {"pixelart": entry}}, indent=2))
        return
    if args.studio or (not args.mcp and _started_by_user()):
        studio.run_studio(out, args.page, args.sprite, background=args.background,
                          open_ui=not args.no_window, port=args.port)
        return
    studio.remember_out_dir(out)
    try:
        serve(out)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
