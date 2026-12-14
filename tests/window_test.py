"""Open the real app window (not --no-window) and check it starts and stays open.

    python tests/window_test.py [path/to/pixelart-mcp(.exe)]

The smoke test runs the studio without a window, so a crash inside the native window
(like a bad window icon on Windows) only shows up here.
"""
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main():
    cmd = [str(Path(sys.argv[1]).resolve())] if len(sys.argv) > 1 else [sys.executable, "-m", "pixelart_mcp"]
    home = tempfile.mkdtemp(prefix="pixelart_win_home_")
    out = tempfile.mkdtemp(prefix="pixelart_win_out_")
    env = dict(os.environ, PYTHONPATH=str(ROOT), PIXELART_HOME=home)
    env.pop("PIXELART_NO_NATIVE", None)
    log = Path(home) / "window.log"
    with open(log, "wb") as f:
        p = subprocess.Popen(cmd + ["--studio", "--port", "47915", "--out", out],
                             stdin=subprocess.DEVNULL, stdout=f, stderr=subprocess.STDOUT, env=env)
    try:
        info = Path(home) / "studio.json"
        for _ in range(300):
            if info.exists() or p.poll() is not None:
                break
            time.sleep(0.1)
        time.sleep(15)  # the window and the web view load in this time; a startup crash ends the process
        text = log.read_text(errors="replace")
        assert p.poll() is None, f"the app quit while opening its window (exit {p.returncode}):\n{text}"
        assert "Traceback" not in text and "Exception" not in text, f"error while opening the window:\n{text}"
        d = json.loads(info.read_text())
        req = urllib.request.Request(f"http://127.0.0.1:{d['port']}/api/ping", headers={"X-Token": d["token"]})
        with urllib.request.urlopen(req, timeout=10) as r:
            assert r.status == 200
        print("OK - the app window opened and stayed open")
        print(text)
    finally:
        p.terminate()
        try:
            p.wait(timeout=10)
        except subprocess.TimeoutExpired:
            p.kill()


if __name__ == "__main__":
    main()
