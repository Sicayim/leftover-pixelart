"""Build LO PixelArt with PyInstaller.

    python build.py              # dist/pixelart-mcp (macOS/Linux) or dist/pixelart-mcp.exe (Windows)
    python build.py --universal2  # macOS: one binary for Apple Silicon and Intel (needs a universal2 Python, e.g. python.org)

On macOS it also makes dist/LO PixelArt.app.
Needs: pip install pyinstaller pywebview
"""
import os
import shutil
import subprocess
import sys

NAME = "LO PixelArt"

args = [sys.executable, "-m", "PyInstaller", "--onefile", "--console", "--clean", "--noconfirm",
        "--name", "pixelart-mcp",
        "--add-data", f"pixelart_mcp/web{os.pathsep}pixelart_mcp/web",  # studio pages and icon
        "--hidden-import", "webview"]
if sys.platform == "darwin":
    args += ["--hidden-import", "webview.platforms.cocoa"]
elif sys.platform == "win32":
    args += ["--hidden-import", "webview.platforms.edgechromium", "--hidden-import", "webview.platforms.winforms",
             "--hidden-import", "clr"]
    if os.path.exists("assets/icon.ico"):
        args += ["--icon", "assets/icon.ico"]
if "--universal2" in sys.argv:
    args += ["--target-arch", "universal2"]
args.append("run.py")
subprocess.check_call(args)
print("\nBuilt:", "dist/pixelart-mcp.exe" if sys.platform == "win32" else "dist/pixelart-mcp")

if sys.platform == "darwin":
    # A double-clickable app with its own Dock icon. The same binary inside it is the MCP server,
    # so one download covers both uses (AI apps start it with a pipe on stdin, Finder without).
    from pixelart_mcp import __version__
    app = f"dist/{NAME}.app"
    shutil.rmtree(app, ignore_errors=True)
    shutil.rmtree("dist/PixelArt Studio.app", ignore_errors=True)
    os.makedirs(app + "/Contents/MacOS")
    os.makedirs(app + "/Contents/Resources")
    shutil.copy2("dist/pixelart-mcp", app + "/Contents/MacOS/pixelart-mcp")
    icon_key = ""
    if os.path.exists("assets/icon_1024.png"):
        iconset = "build/AppIcon.iconset"
        shutil.rmtree(iconset, ignore_errors=True)
        os.makedirs(iconset)
        try:
            for s in (16, 32, 128, 256, 512):
                for k, name in ((1, f"icon_{s}x{s}.png"), (2, f"icon_{s}x{s}@2x.png")):
                    subprocess.check_call(["sips", "-z", str(s * k), str(s * k), "assets/icon_1024.png",
                                           "--out", f"{iconset}/{name}"], stdout=subprocess.DEVNULL)
            subprocess.check_call(["iconutil", "-c", "icns", iconset, "-o", app + "/Contents/Resources/AppIcon.icns"])
            icon_key = "<key>CFBundleIconFile</key><string>AppIcon</string>"
        except (OSError, subprocess.CalledProcessError) as e:
            print("no app icon:", e)
    with open(app + "/Contents/Info.plist", "w") as f:
        f.write(f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleName</key><string>{NAME}</string>
  <key>CFBundleDisplayName</key><string>{NAME}</string>
  <key>CFBundleIdentifier</key><string>io.github.leftover-pixelart</string>
  <key>CFBundleVersion</key><string>{__version__}</string>
  <key>CFBundleShortVersionString</key><string>{__version__}</string>
  <key>CFBundleExecutable</key><string>pixelart-mcp</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  {icon_key}
  <key>NSHighResolutionCapable</key><true/>
  <key>LSMinimumSystemVersion</key><string>11.0</string>
</dict></plist>
""")
    print(f"Built: {app}")
