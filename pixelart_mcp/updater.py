"""Check GitHub for a newer LO PixelArt and install it in place (built app only)."""
import json
import os
import shutil
import ssl
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path

from . import __version__

REPO = "Sicayim/leftover-pixelart"
API = f"https://api.github.com/repos/{REPO}/releases/latest"
PAGE = f"https://github.com/{REPO}/releases/latest"
ASSET = {"darwin": "pixelart-mcp-macos.zip", "win32": "pixelart-mcp-windows-x64.zip"}.get(sys.platform)
_cache = {"t": 0, "data": None}


def _ctx():
    ctx = ssl.create_default_context()
    # python.org builds and frozen apps on macOS have no CA list of their own: use the system's
    for f in ("/etc/ssl/cert.pem", "/private/etc/ssl/cert.pem"):
        if sys.platform == "darwin" and os.path.exists(f):
            try:
                ctx.load_verify_locations(f)
            except (OSError, ssl.SSLError):
                pass
            break
    return ctx


def _ver(v):
    out = []
    for part in str(v).lstrip("vV").split("."):
        digits = "".join(ch for ch in part if ch.isdigit())
        out.append(int(digits or 0))
    return tuple(out + [0] * (3 - len(out)))


def frozen():
    return bool(getattr(sys, "frozen", False))


def check(force=False):
    """Latest release info; cached for 6 hours. Never raises."""
    if not force and _cache["data"] and time.time() - _cache["t"] < 6 * 3600:
        return _cache["data"]
    data = {"current": __version__, "latest": None, "newer": False, "url": PAGE, "can_install": False}
    try:
        req = urllib.request.Request(API, headers={"User-Agent": "LO-PixelArt-updater",
                                                   "Accept": "application/vnd.github+json"})
        with urllib.request.urlopen(req, timeout=8, context=_ctx()) as r:
            rel = json.loads(r.read())
        latest = rel.get("tag_name", "").lstrip("v")
        asset = next((a for a in rel.get("assets", []) if a.get("name") == ASSET), None)
        data.update(latest=latest, newer=_ver(latest) > _ver(__version__), url=rel.get("html_url") or PAGE,
                    notes=(rel.get("body") or "")[:1500],
                    asset=asset.get("browser_download_url") if asset else None)
        data["can_install"] = bool(data["newer"] and asset and frozen() and ASSET)
    except Exception as e:  # offline, rate limited...
        data["error"] = str(e)[:200]
    _cache.update(t=time.time(), data=data)
    return data


def _download(url, dest):
    req = urllib.request.Request(url, headers={"User-Agent": "LO-PixelArt-updater"})
    with urllib.request.urlopen(req, timeout=120, context=_ctx()) as r, open(dest, "wb") as f:
        shutil.copyfileobj(r, f)


def cleanup_old():
    """Remove what the last update left behind (Windows can't delete a running exe)."""
    try:
        old = Path(sys.executable).with_name("pixelart-mcp.old.exe")
        if old.exists():
            old.unlink()
    except OSError:
        pass


def install():
    """Download the new release, swap it in, and return the command that starts it."""
    info = check(force=True)
    if not info.get("can_install"):
        raise RuntimeError(info.get("error") or "no newer version to install (or this copy runs from source)")
    exe = Path(sys.executable).resolve()
    tmp = Path(tempfile.mkdtemp(prefix="lopixelart-update-"))
    zpath = tmp / "update.zip"
    _download(info["asset"], zpath)
    if sys.platform == "darwin":
        out = tmp / "x"
        subprocess.run(["ditto", "-x", "-k", str(zpath), str(out)], check=True)
        app = next(out.rglob("LO PixelArt.app"), None)
        cur_app = next((p for p in exe.parents if p.suffix == ".app"), None)
        if cur_app is not None and app is not None:
            staged = cur_app.with_name(cur_app.name + ".new")
            if staged.exists():
                shutil.rmtree(staged)
            subprocess.run(["ditto", str(app), str(staged)], check=True)
            old = cur_app.with_name(cur_app.name + ".old")
            if old.exists():
                shutil.rmtree(old)
            os.rename(cur_app, old)
            os.rename(staged, cur_app)
            shutil.rmtree(old, ignore_errors=True)
            return ["open", "-n", str(cur_app)]
        new_bin = next(out.rglob("pixelart-mcp"), None)
        if new_bin is None:
            raise RuntimeError("the download has no program in it")
        staged = exe.with_name(exe.name + ".new")
        shutil.copy2(new_bin, staged)
        os.chmod(staged, 0o755)
        os.replace(staged, exe)
        return [str(exe), "--studio"]
    if sys.platform == "win32":
        with zipfile.ZipFile(zpath) as z:
            name = next(n for n in z.namelist() if n.lower().endswith("pixelart-mcp.exe"))
            staged = exe.with_name("pixelart-mcp.new.exe")
            with z.open(name) as src, open(staged, "wb") as dst:
                shutil.copyfileobj(src, dst)
        old = exe.with_name("pixelart-mcp.old.exe")
        if old.exists():
            old.unlink()
        os.rename(exe, old)       # a running exe can be renamed, not overwritten
        os.rename(staged, exe)
        return [str(exe), "--studio"]
    raise RuntimeError("updates are only built for macOS and Windows")


def relaunch(cmd):
    """Start the new version a moment after this one has quit."""
    if sys.platform == "win32":
        subprocess.Popen(["cmd", "/c", "timeout", "/t", "2", "/nobreak", ">nul", "&"] + cmd,
                         creationflags=0x00000008 | 0x00000200, close_fds=True)
    else:
        subprocess.Popen(["/bin/sh", "-c", 'sleep 1.5; exec "$@"', "sh"] + cmd, start_new_session=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
