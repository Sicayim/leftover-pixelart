# Leftover Pixelart

**Download:** [latest release](https://github.com/GanebC2N14/leftover-pixelart/releases/latest): `pixelart-mcp-macos.zip` (PixelArt Studio.app) or `pixelart-mcp-windows-x64.zip` (pixelart-mcp.exe).


A small program that lets AI assistants (Claude Desktop, Gemini CLI, and any other app that supports
**MCP**, the Model Context Protocol) draw pixel art and save it as **GameMaker-ready sprites**.

You ask the AI something like *"make a 32x32 knight with a 4-frame walk cycle, Endesga 32 palette"*.
The AI then uses this program's tools to draw the frames, look at a preview, fix mistakes, and export:

- `spr_knight_walk_strip4.png`: a horizontal strip. GameMaker splits it into 4 frames automatically because of the `_strip4` name.
- `spr_knight_walk.aseprite`: an Aseprite file with layers, frame timings and tags. Aseprite does **not** need to be installed. The program writes this format itself.
- Optional: single PNG, one PNG per frame, or a grid sprite sheet with a JSON file.

It is one self-contained executable with no dependencies: `pixelart-mcp.exe` on Windows, `pixelart-mcp` on macOS
(plus a double-clickable **PixelArt Studio.app** on macOS).

### PixelArt Studio: the editor window
Double-click the program (Windows: `pixelart-mcp.exe`; macOS: **PixelArt Studio.app**) to open the editor:

- **See every frame**: a timeline of frame thumbnails, a live animation preview, onion skin.
- **Paint frames yourself**: pencil, eraser, fill, line, rectangle, ellipse, color picker (or right-click), mirror
  drawing, palette swatches, layers (show/hide, rename, merge, delete), undo/redo, add/duplicate/move/delete
  frames, frame timing, canvas size, export.
- **Watch the AI draw live**: while the studio is open, every AI tool call goes into it. The canvas updates,
  the frame the AI touched flashes, and the Activity panel shows what the AI (purple) and you (blue) did. With
  *follow AI* on, the editor switches to whatever sprite the AI is working on.
- **Reference page** (✎ Reference): a sketch board with brush, eraser and line (pen pressure supported), plus
  pasted or dropped images to trace over. Sketches save under a name, and the AI can look at them: say
  *"look at my reference 'hero pose' and turn it into a 32x32 sprite"*.

The studio opens in a clean app window (Chrome or Edge app mode; otherwise your default browser) served only to
this computer (127.0.0.1, protected by a random key). The AI can also open it for you with the `open_studio` tool.
Close it with the ⏻ button. If no window is open for 30 minutes, a studio started in the background quits by itself.
On Windows, the console window that opens alongside is the studio itself: keep it open while you use the editor.

---

## 1. Get the executable

### Option A: download a build (after the GitHub repo is set up)
Every push to GitHub builds both versions with GitHub Actions (`.github/workflows/build.yml`) and tests them.
- Open the repo's **Actions** tab, pick the latest run, and download `pixelart-mcp-windows-x64` or `pixelart-mcp-macos`.
- Or push a tag such as `v0.1.0` and both zips are attached to a **Release**.

Unzip it somewhere permanent, for example `C:\Tools\pixelart-mcp.exe`, or on macOS move
`PixelArt Studio.app` to Applications. For MCP on macOS, point the AI app at
`/Applications/PixelArt Studio.app/Contents/MacOS/pixelart-mcp` (the standalone `pixelart-mcp` works too).

**macOS:** the build is not signed, so macOS blocks downloaded copies. Clear the download flag once:
```bash
xattr -dr com.apple.quarantine "/Applications/PixelArt Studio.app" ~/Tools/pixelart-mcp
```
**Windows:** if Windows marks the file as blocked, right-click it → Properties → tick **Unblock**.

### Option B: build it yourself
You need Python 3.10+ (python.org).
```bash
python3 -m venv .venv
.venv/bin/pip install pyinstaller          # Windows: .venv\Scripts\pip install pyinstaller
.venv/bin/python build.py --universal2     # macOS. Windows: .venv\Scripts\python build.py
```
The result is in `dist/` (on macOS also `dist/PixelArt Studio.app`). PyInstaller can't cross-compile, so build the Windows `.exe` on Windows (or with
the GitHub Actions workflow) and the macOS binary on a Mac.

### Option C: run from source (no build)
`python -m pixelart_mcp` from this folder works too. Only the Python standard library is used.

Check the program works:
```bash
./dist/pixelart-mcp --print-config
```
This prints the exact config snippet for the steps below, with your paths filled in.

---

## 2. Connect it to your AI app

The program saves sprites to `Documents/PixelArtMCP` by default. Change this with `--out <folder>` or the
`PIXELART_OUT` environment variable. You can point `--out` straight at a folder inside your GameMaker
project's `datafiles` or any folder you like.

### Claude Desktop (Windows and macOS)
Open Claude Desktop → **Settings → Developer → Edit Config**. That opens `claude_desktop_config.json`:
- macOS: `~/Library/Application Support/Claude/claude_desktop_config.json`
- Windows: `%APPDATA%\Claude\claude_desktop_config.json`

Add `pixelart` inside `"mcpServers"` (keep any servers already there):

macOS
```json
{
  "mcpServers": {
    "pixelart": {
      "command": "/Users/YOU/Tools/pixelart-mcp",
      "args": ["--out", "/Users/YOU/Documents/PixelArtMCP"]
    }
  }
}
```
Windows (note the doubled backslashes)
```json
{
  "mcpServers": {
    "pixelart": {
      "command": "C:\\Tools\\pixelart-mcp.exe",
      "args": ["--out", "C:\\Users\\YOU\\Documents\\PixelArtMCP"]
    }
  }
}
```
Fully quit Claude Desktop (from the tray or menu bar too) and reopen it. The tools then appear under the
**+ / Connectors** menu in a chat. Claude also sees each preview image, so it can check its own work.

### Gemini CLI
```bash
gemini mcp add --scope user pixelart /Users/YOU/Tools/pixelart-mcp --out /Users/YOU/Documents/PixelArtMCP
```
On Windows use `C:\Tools\pixelart-mcp.exe`. Add `--trust` to skip the approval prompt on every tool call.
Check it with `gemini mcp list`, which should show `pixelart ... Connected`. You can also edit
`~/.gemini/settings.json` (Windows: `%USERPROFILE%\.gemini\settings.json`) by hand, using the same
`"mcpServers"` block as Claude Desktop.

### Claude Code
```bash
claude mcp add pixelart -- /Users/YOU/Tools/pixelart-mcp --out /Users/YOU/Documents/PixelArtMCP
```

### Other apps (Cursor, ChatGPT desktop with MCP, LM Studio, …)
Any MCP client that can start a **stdio** server works: the command is the executable, and the args are `--out <folder>`.

---

## 3. Ask for sprites

Example prompts:
- *"Make a 16x16 coin sprite named spr_coin, PICO-8 palette, 6-frame spin animation at 12 fps. Preview, then export."*
- *"Draw a 32x32 top-down player, Endesga 32, 4-direction idle. Put each direction in its own sprite."*
- *"Open spr_coin and make the outline darker, then export again."*
- *"Import C:\\Game\\sprites\\spr_tree.png and add a snowy version."*

Tips for better results:
- Name sprites like GameMaker assets (`spr_...`).
- Pick a size and a palette up front (`list_palettes` shows the built-ins: pico8, db16, db32, endesga32, sweetie16, gameboy, grayscale8, or give your own hex colors).
- Ask the AI to **preview and check** after each step. It gets the image back.
- For animation, ask it to draw frame 0, then `add_frame` with `copy_from` and change only what moves.

### Tools the AI gets
| Tool | What it does |
|---|---|
| `new_sprite`, `open_sprite`, `list_sprites`, `sprite_info` | create, reopen, list, inspect (sprites are saved automatically) |
| `list_palettes`, `set_palette` | built-in or custom palettes |
| `draw_rows` | paint from text rows, one character per pixel (the main drawing tool) |
| `draw_pixels`, `draw_shapes` | pixels, lines, rects, ellipses, flood fill, with optional x/y mirror symmetry |
| `outline`, `replace_color`, `transform`, `clear` | outline, recolor, flip/rotate/shift/mirror, clear |
| `add_frame`, `delete_frame`, `set_frame_duration` | animation frames and timing |
| `add_layer`, `delete_layer`, `update_layer` | layers (rename, hide, opacity, merge down) |
| `resize_canvas`, `undo` | canvas size, undo (50 steps) |
| `get_pixels` | read pixels back as text rows |
| `redo`, `move_frame` | redo, reorder frames |
| `open_studio` | open the editor window (or the reference page) on the user's screen |
| `list_references`, `get_reference` | the user's reference sketches, returned as images |
| `preview` | scaled-up image of all frames, returned to the AI |
| `export` | strip / png / frames / sheet / aseprite |
| `import_png` | load an existing PNG or `_stripN` strip to edit |

---

## 4. Import into GameMaker

**Animation strip (recommended)**
1. In GameMaker, create a sprite (right-click **Sprites → Create → Sprite**) and name it, e.g. `spr_coin`.
2. In the Sprite Editor click **Import** and pick `spr_coin_strip6.png`. GameMaker reads `_strip6` and makes 6 frames.
   You can also drag the PNG from Explorer or Finder into the Asset Browser.
3. Set the **FPS** (frames per second) in the sprite editor. The export message tells you the speed matching the frame timings.
4. Set the **Origin** (e.g. *Middle Centre*, or *Bottom Centre* for characters) and the collision mask if needed.

**Single sprite**: import `spr_name.png` the same way.

**Sprite sheet**: import `spr_name_sheet.png`, then in the Sprite Editor use **Image → Convert to Frames**
and enter the frame width, height, frame count and frames per row from `spr_name_sheet.json` (the export
message lists them too).

**Aseprite file**: newer GameMaker versions can import `.aseprite` files directly (Sprite Editor →
Import, or drag it in), and the file opens in Aseprite if you get it later. If your GameMaker version
doesn't accept it, use the PNG strip.

Keep **scale = 1** when exporting for GameMaker. Scale the sprite in game (`image_xscale`) or with the camera instead.

---

## Development

```bash
python tests/smoke_test.py                    # tests the source version over MCP stdio
python tests/smoke_test.py dist/pixelart-mcp  # tests a built executable
python -m pixelart_mcp --studio               # run the studio from source
```
Run modes: started by an AI app (stdin is a pipe) it's an MCP server. Started from a terminal or by double-click,
it opens the studio. `--studio` and `--mcp` force either mode.
Settings live in `~/.pixelart-mcp/` (`studio.json` says where the running studio is; `config.json` remembers the output folder).
Layout: `pixelart_mcp/server.py` (MCP JSON-RPC over stdio; forwards calls to the studio when it's open),
`studio.py` (the studio's local web server, at 127.0.0.1:47823 by default), `web/editor.html` and
`web/reference.html` (the editor pages), `tools.py` (tool list and handlers), `canvas.py`
(sprite model and drawing), `png.py` (PNG read/write), `aseprite.py` (`.aseprite` writer following the
[official spec](https://github.com/aseprite/aseprite/blob/main/docs/ase-file-specs.md)), `palettes.py`.
