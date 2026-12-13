"""Build a single-file executable with PyInstaller.

    python build.py              # dist/pixelart-mcp (macOS/Linux) or dist/pixelart-mcp.exe (Windows)
    python build.py --universal2  # macOS: one binary for Apple Silicon and Intel (needs a universal2 Python, e.g. python.org)

Needs: pip install pyinstaller
"""
import subprocess
import sys

args = [sys.executable, "-m", "PyInstaller", "--onefile", "--console", "--clean", "--noconfirm",
        "--name", "pixelart-mcp", "run.py"]
if "--universal2" in sys.argv:
    args[3:3] = ["--target-arch", "universal2"]
subprocess.check_call(args)
print("\nBuilt:", "dist/pixelart-mcp.exe" if sys.platform == "win32" else "dist/pixelart-mcp")
