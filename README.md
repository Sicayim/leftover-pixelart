# LO PixelArt (Leftover Pixelart)

**Download:** [latest release](https://github.com/Sicayim/leftover-pixelart/releases/latest): `pixelart-mcp-macos.zip` (**LO PixelArt.app**) or `pixelart-mcp-windows-x64.zip` (**pixelart-mcp.exe**).

A pixel-art editor that AI assistants (Claude Desktop, Gemini CLI, and any other app that supports
**MCP**, the Model Context Protocol) can draw in, and that saves **GameMaker-ready sprites**.

You ask the AI something like *"make a 32x32 knight with a 4-frame walk cycle, Endesga 32 palette"*.
The AI then uses this program's tools to draw the frames, look at a preview, fix mistakes, and export:

- `spr_knight_walk_strip4.png`: a horizontal strip. GameMaker splits it into 4 frames automatically because of the `_strip4` name.
- `spr_knight_walk.aseprite`: an Aseprite file with layers, frame timings and tags. Aseprite does **not** need to be installed. The program writes this format itself.
- Optional: an animated GIF, a single PNG, one numbered PNG per frame (`spr_knight_walk_001.png`...), or a grid sprite sheet with a JSON file.

It is one self-contained program: **LO PixelArt.app** on macOS, `pixelart-mcp.exe` on Windows. The same file is
the editor (when you open it) and the MCP server (when an AI app starts it).

### The editor
Open **LO PixelArt.app** (macOS) or double-click `pixelart-mcp.exe` (Windows). It opens in its own window
(the system WebKit on macOS, Edge WebView2 on Windows; no browser needed):

- **See every frame**: frame thumbnails, a live animation preview, onion skin (several frames before in red and
  after in blue), and a **backdrop color** (e.g. your game's grass `#436D60`) instead of the checkerboard.
- **Paint frames yourself** with **Aseprite-style shortcuts**: B pencil, E eraser, G bucket, I eyedropper, L line,
  U rectangle, Shift+U ellipse, M marquee, V move, H or Space hand, X swap colors, right-click paints the 2nd color,
  Shift+click draws a line, `[` `]` brush size, Ctrl/Cmd+C/X/V copy/cut/paste (also images from other apps),
  Delete, Shift+H/Shift+V flip, Alt+N/Alt+B/Alt+C frames, Shift+N layer, Enter play, F3 onion skin, 1-6 zoom.
  Q lasso, W magic wand (Shift adds to a selection), P pixel-perfect pencil, Shift+D dither brush, T tile mode.
  Press **F1** (or ⌨ Keys) for the full list. Layers with opacity and blend modes (multiply, screen, overlay, …),
  palettes, undo/redo, frame timing, canvas size and export too. Big canvases stay fast: only the pixels you
  touch are redrawn.
- **Tags**: Shift+click frames, then **Tag** to name the range (idle, walk, attack). Click a tag to play only those
  frames. Export can write every tag as its own sprite.
- **Tiles**: tile mode shows the canvas repeated 3x3 so you can draw across the edges, and the tile grid shows
  tile borders. **More → Autotile set** turns 5 drawn tiles into a 47-tile blob set for GameMaker auto tiles.
- **More** menu: **Motion** (in-between frames: move a selection over N frames with easing, idle bob, squash
  and stretch, shake), **Palette swap** (recolored copies with a live preview), **Mirror directions** (make
  `_left` from `_right` and so on), **Send to GameMaker**, **Save MP4** (up to 1080p, for sharing) and the
  project **Style guide**.
- **Updates**: the app checks GitHub for a new version and can install it and restart.
- **Drag the GIF out**: the corner of the canvas shows the animation as a GIF. Drag it into a chat, a folder or
  another app, or use **copy** / **folder**. Drop a PNG or GIF onto the canvas to paste it in.
- **Line-up**: play several sprites side by side (e.g. all four walk directions) on the backdrop color, and drag
  that out as one GIF too.
- **Watch the AI draw live**: while the editor is open, every AI tool call goes into it. The canvas updates,
  the frame the AI touched flashes, and the Activity panel shows what the AI (purple) and you (blue) did. With
  *follow AI* on, the editor switches to whatever sprite the AI is working on. The AI can also see what you have
  open and selected: select a part and say *"make this part shinier"*.
- **Reference page** (✎ Reference): a sketch board with brush, eraser and line (pen pressure supported), plus
  pasted or dropped images to trace over. Sketches save under a name, and the AI can look at them: say
  *"look at my reference 'hero pose' and turn it into a 32x32 sprite"*.

The editor talks to the program over this computer only (127.0.0.1, protected by a random key). The AI can open it
for you with the `open_studio` tool. Close the window to quit. Without the native window (for example
`--no-window`), the editor also works in Chrome, Edge or any browser.

---

## 1. Get the executable

### Option A: download a build (after the GitHub repo is set up)
Every push to GitHub builds both versions with GitHub Actions (`.github/workflows/build.yml`) and tests them.
- Open the repo's **Actions** tab, pick the latest run, and download `pixelart-mcp-windows-x64` or `pixelart-mcp-macos`.
- Or push a tag such as `v0.1.0` and both zips are attached to a **Release**.

Unzip it somewhere permanent, for example `C:\Tools\pixelart-mcp.exe`, or on macOS move
`LO PixelArt.app` to Applications. For MCP on macOS, point the AI app at
`/Applications/LO PixelArt.app/Contents/MacOS/pixelart-mcp` (the standalone `pixelart-mcp` works too).

**macOS:** the build is not signed, so macOS blocks downloaded copies. Clear the download flag once:
```bash
xattr -dr com.apple.quarantine "/Applications/LO PixelArt.app"
```
Or open it once with right-click → **Open**, or **System Settings → Privacy & Security → Open Anyway**.
**Windows:** if SmartScreen warns, click **More info → Run anyway**. If the file is marked as blocked, right-click it
→ Properties → tick **Unblock**. The editor window needs Microsoft Edge WebView2, which Windows 10 and 11 already have.

### Option B: build it yourself
You need Python 3.10+ (python.org).
```bash
python3 -m venv .venv
.venv/bin/pip install pyinstaller pywebview   # Windows: .venv\Scripts\pip install pyinstaller pywebview
.venv/bin/python build.py --universal2     # macOS. Windows: .venv\Scripts\python build.py
```
The result is in `dist/` (on macOS also `dist/LO PixelArt.app`). PyInstaller can't cross-compile, so build the Windows `.exe` on Windows (or with
the GitHub Actions workflow) and the macOS binary on a Mac.

### Option C: run from source (no build)
`python -m pixelart_mcp` from this folder works too. The MCP server uses only the Python standard library; `pip install pywebview` gives the editor its own window (without it the editor opens in a browser).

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
- Set a **style guide** once (palette, outline, light direction, sizes): every new sprite follows it.

### Tools the AI gets
| Tool | What it does |
|---|---|
| `new_sprite`, `open_sprite`, `list_sprites`, `sprite_info` | create, reopen, list, inspect (sprites are saved automatically) |
| `list_palettes`, `set_palette`, `save_palette` | built-in, custom and saved project palettes (`palette="the_core_forest"`) |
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
| `preview` | scaled-up image of all frames, returned to the AI; several sprites side by side and a backdrop color |
| `stamp` | copy a sprite or a region of it into another sprite/layer, with flip and rotate (reuse hand-pixelled parts) |
| `dither_fill`, `shade_edge` | checker/Bayer dithering and gradients; hue-shifted highlight and shadow along the silhouette |
| `export` | strip / png / numbered frames (`{name}_{n:03}`) / sheet / gif / aseprite / mp4; each tag as its own sprite |
| `export_gamemaker` | write the sprite straight into a GameMaker project (.yyp): frames, speed, origin |
| `set_tag` | name frame ranges (idle, walk) with forward, reverse or ping-pong playback |
| `animate` | in-between frames: move a region with easing, idle bob, squash and stretch, shake |
| `palette_swap` | recolored copies (color map, hue, saturation, lightness) shown side by side |
| `mirror_directions` | make the missing `_left` / `_up_left` … sprites by mirroring, shown as a line-up |
| `make_autotile` | a 47-tile (or 16-tile) autotile set from 5 drawn tiles |
| `get_style_guide`, `set_style_guide` | the project's palette, outline, light and size rules |
| `get_editor_state` | what the user has open and selected in the editor, with an image of the selection |
| `import_png`, `import_layer` | load a PNG or strip as a new sprite, or as a new layer of an existing sprite |

---

## 4. Import into GameMaker

**Straight into the project (easiest)**: in the editor use **More → Send to GameMaker** and pick your `.yyp`, or
ask the AI to `export_gamemaker`. The sprite appears in the Asset Browser with all frames, the right speed and
origin (GameMaker asks to reload if the project is open). A backup `.yyp.bak` is kept. Tags can each become
their own sprite (`spr_hero_idle`, `spr_hero_walk`). The steps below are the manual way.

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
python -m pixelart_mcp --studio               # run the editor from source
```
Run modes: started by an AI app (stdin is a pipe) it's an MCP server. Started from a terminal or by double-click,
it opens the studio. `--studio` and `--mcp` force either mode.
Settings live in `~/.pixelart-mcp/` (`studio.json` says where the running studio is; `config.json` remembers the output folder).
Layout: `pixelart_mcp/server.py` (MCP JSON-RPC over stdio; forwards calls to the studio when it's open),
`studio.py` (the editor's local web server, at 127.0.0.1:47823 by default), `native.py` (the app window, drag-out and clipboard), `gif.py` (GIF encoder), `web/editor.html` and
`web/reference.html` (the editor pages), `tools.py` (tool list and handlers), `canvas.py`
(sprite model and drawing), `png.py` (PNG read/write), `aseprite.py` (`.aseprite` writer following the
[official spec](https://github.com/aseprite/aseprite/blob/main/docs/ase-file-specs.md)), `palettes.py`.
