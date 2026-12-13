"""Build a single-file executable with PyInstaller.

    python build.py              # dist/pixelart-mcp (macOS/Linux) or dist/pixelart-mcp.exe (Windows)
    python build.py --universal2  # macOS: one binary for Apple Silicon and Intel (needs a universal2 Python, e.g. python.org)

Needs: pip install pyinstaller
"""
import os
import subprocess
import sys

args = [sys.executable, "-m", "PyInstaller", "--onefile", "--console", "--clean", "--noconfirm",
        "--name", "pixelart-mcp",
        "--add-data", f"pixelart_mcp/web{os.pathsep}pixelart_mcp/web",  # studio editor pages
        "run.py"]
if sys.platform == "win32" and os.path.exists("assets/icon.ico"):
    args[3:3] = ["--icon", "assets/icon.ico"]
if "--universal2" in sys.argv:
    args[3:3] = ["--target-arch", "universal2"]
subprocess.check_call(args)
print("\nBuilt:", "dist/pixelart-mcp.exe" if sys.platform == "win32" else "dist/pixelart-mcp")

if sys.platform == "darwin":
    # A double-clickable "PixelArt Studio.app" that opens the editor without a Terminal window.
    # The MCP binary lives inside it too, so one download covers both uses.
    import shutil
    from pixelart_mcp import __version__
    app = "dist/PixelArt Studio.app/Contents"
    shutil.rmtree("dist/PixelArt Studio.app", ignore_errors=True)
    os.makedirs(app + "/MacOS")
    shutil.copy2("dist/pixelart-mcp", app + "/MacOS/pixelart-mcp")
    with open(app + "/MacOS/PixelArtStudio", "w") as f:
        f.write('#!/bin/sh\nexec "$(dirname "$0")/pixelart-mcp" --studio --background\n')
    os.chmod(app + "/MacOS/PixelArtStudio", 0o755)
    with open(app + "/Info.plist", "w") as f:
        f.write(f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleName</key><string>PixelArt Studio</string>
  <key>CFBundleDisplayName</key><string>PixelArt Studio</string>
  <key>CFBundleIdentifier</key><string>local.pixelart-mcp.studio</string>
  <key>CFBundleVersion</key><string>{__version__}</string>
  <key>CFBundleShortVersionString</key><string>{__version__}</string>
  <key>CFBundleExecutable</key><string>PixelArtStudio</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>LSUIElement</key><true/>
  <key>LSMinimumSystemVersion</key><string>11.0</string>
</dict></plist>
""")
    print("Built: dist/PixelArt Studio.app")
