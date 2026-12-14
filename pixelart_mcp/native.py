"""LO PixelArt as its own program: native windows through pywebview.

macOS uses the system WebKit, Windows uses Edge WebView2 (built into Windows 10/11).
Everything here is optional: if pywebview is missing or cannot start, the studio falls
back to a Chrome/Edge app window or the default browser.
"""
import os
import sys
import threading

from . import __version__

APP_NAME = "LO PixelArt"
_windows = {}          # page -> pywebview window
_lock = threading.Lock()
_started = threading.Event()
webview = None


def _log(*a):
    try:
        print("[pixelart-studio]", *a, file=sys.stderr, flush=True)
    except (OSError, ValueError):
        pass


def available():
    global webview
    if os.environ.get("PIXELART_NO_NATIVE"):
        return False
    try:
        import webview as _wv  # noqa: F401
        webview = _wv
        return True
    except Exception:
        return False


def running():
    return _started.is_set()


class Bridge:
    """Native actions the page asks for through the studio's /api/native endpoint."""

    def __init__(self, hub):
        self._hub = hub

    def drag_file(self, path):
        """Start dragging a file out of the window (the mouse button is still held down)."""
        path = os.path.abspath(path)
        if not self._hub.is_export_file(path):
            return {"ok": False, "error": "not an export file"}
        _log("drag", path)
        try:
            if sys.platform == "darwin":
                _mac_drag(path)
            elif sys.platform == "win32":
                _win_drag(path)
            else:
                return {"ok": False, "error": "not supported on this system"}
            return {"ok": True}
        except Exception as e:  # pragma: no cover - platform specific
            _log("drag failed:", repr(e))
            return {"ok": False, "error": str(e)}

    def copy_file(self, path):
        """Put a file on the system clipboard, so it can be pasted into chats and folders."""
        path = os.path.abspath(path)
        if not self._hub.is_export_file(path):
            return {"ok": False, "error": "not an export file"}
        try:
            if sys.platform == "darwin":
                _mac_copy(path)
            elif sys.platform == "win32":
                _win_copy(path)
            else:
                return {"ok": False, "error": "not supported on this system"}
            return {"ok": True}
        except Exception as e:  # pragma: no cover
            return {"ok": False, "error": str(e)}


    def copy_png(self, b64):
        """Put a PNG image on the system clipboard (copying pixels to other apps)."""
        import base64
        data = base64.b64decode(b64)
        if not data.startswith(b"\x89PNG"):
            return {"ok": False, "error": "not a PNG"}
        try:
            if sys.platform == "darwin":
                import AppKit
                import Foundation
                pb = AppKit.NSPasteboard.generalPasteboard()
                pb.clearContents()
                pb.setData_forType_(Foundation.NSData.dataWithBytes_length_(data, len(data)), AppKit.NSPasteboardTypePNG)
            elif sys.platform == "win32":
                _win_copy_png(data)
            return {"ok": True}
        except Exception as e:  # pragma: no cover
            return {"ok": False, "error": str(e)}

    def play_sound(self, path):
        """Play a short sound file (the startup intro) without waiting for it."""
        try:
            if sys.platform == "darwin":
                import AppKit
                snd = AppKit.NSSound.alloc().initWithContentsOfFile_byReference_(path, True)
                self._sound = snd  # keep it alive while it plays
                snd.play()
            elif sys.platform == "win32":
                import winsound
                winsound.PlaySound(path, winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
            else:
                return {"ok": False, "error": "not supported on this system"}
            return {"ok": True}
        except Exception as e:  # pragma: no cover
            return {"ok": False, "error": str(e)}

    def stop_sound(self):
        try:
            if sys.platform == "darwin" and getattr(self, "_sound", None) is not None:
                self._sound.stop()
            elif sys.platform == "win32":
                import winsound
                winsound.PlaySound(None, 0)
        except Exception:
            pass
        return {"ok": True}

    def pick_file(self, kind="yyp"):
        """A native Open dialog for the GameMaker project file."""
        import webview
        wins = [w for w in webview.windows if w.title and "Reference" not in w.title] or webview.windows
        if not wins:
            return {"ok": False, "error": "no window"}
        dialog = getattr(getattr(webview, "FileDialog", None), "OPEN", None)
        if dialog is None:
            dialog = webview.OPEN_DIALOG
        r = wins[0].create_file_dialog(dialog, file_types=("GameMaker project (*.yyp)", "All files (*.*)"))
        if not r:
            return {"ok": True, "path": ""}
        return {"ok": True, "path": r[0] if isinstance(r, (list, tuple)) else str(r)}

    def read_png(self):
        """The image on the system clipboard as base64 PNG, or '' if there is none."""
        import base64
        try:
            if sys.platform == "darwin":
                import AppKit
                pb = AppKit.NSPasteboard.generalPasteboard()
                data = pb.dataForType_(AppKit.NSPasteboardTypePNG)
                if data is None:
                    tiff = pb.dataForType_(AppKit.NSPasteboardTypeTIFF)
                    if tiff is None:
                        return ""
                    rep = AppKit.NSBitmapImageRep.imageRepWithData_(tiff)
                    data = rep.representationUsingType_properties_(AppKit.NSBitmapImageFileTypePNG, {})
                return base64.b64encode(bytes(data)).decode()
            if sys.platform == "win32":
                return _win_read_png()
        except Exception:
            pass
        return ""


def open_page(url, page):
    """Open or focus a native window for page ('editor' or 'reference'). Thread-safe after start."""
    with _lock:
        w = _windows.get(page)
        if w is not None:
            try:
                w.load_url(url)
                w.restore()
                w.show()
                _focus(w)
                return True
            except Exception:
                _windows.pop(page, None)
        title = APP_NAME if page == "editor" else f"Reference – {APP_NAME}"
        w = webview.create_window(title, url, width=1440 if page == "editor" else 1300,
                                  height=900, min_size=(900, 600),
                                  background_color="#17171C", text_select=True)
        w.events.closed += lambda: _closed(page, w)
        _windows[page] = w
        return True


def _closed(page, w):
    with _lock:
        if _windows.get(page) is w:
            _windows.pop(page, None)
        editor_open = "editor" in _windows
    # Closing the editor window quits the program (like any app). The reference window may stay alone.
    if page == "editor" and not editor_open:
        for other in list(_windows.values()):
            try:
                other.destroy()
            except Exception:
                pass


def _focus(w):
    if sys.platform == "darwin":
        try:
            import AppKit
            AppKit.NSApp.activateIgnoringOtherApps_(True)
            w.native.makeKeyAndOrderFront_(None)
        except Exception:
            pass


def quit_all():
    for w in list(_windows.values()):
        try:
            w.destroy()
        except Exception:
            pass


_bridge = None


def run(hub, url, page="editor"):
    """Run the GUI loop on this (main) thread until every window is closed."""
    global _bridge
    _bridge = Bridge(hub)
    storage = str(hub.settings_dir / "webview")
    os.makedirs(storage, exist_ok=True)
    title = APP_NAME if page == "editor" else f"Reference – {APP_NAME}"
    w = webview.create_window(title, url, width=1440 if page == "editor" else 1300, height=900,
                              min_size=(900, 600), background_color="#17171C", text_select=True)
    w.events.closed += lambda: _closed(page, w)
    _windows[page] = w
    if sys.platform == "darwin":
        _mac_app_setup()
    if sys.platform == "win32":
        _win_hide_own_console()
    webview.start(func=_started.set, private_mode=False, storage_path=storage,
                  icon=_icon_path())
    _started.clear()


def _icon_path():
    # On Windows, pywebview loads the icon with System.Drawing.Icon, which only takes .ico files: a PNG makes
    # the window crash at startup. Pass nothing there and it uses the icon built into the .exe.
    if sys.platform == "win32":
        return None
    from pathlib import Path
    p = Path(__file__).resolve().parent / "web" / "icon.png"
    return str(p) if p.exists() else None


# ---- macOS -------------------------------------------------------------------

def _mac_app_setup():
    """Show a normal Dock icon and app name even when started from a plain binary."""
    try:
        import AppKit
        app = AppKit.NSApplication.sharedApplication()
        app.setActivationPolicy_(AppKit.NSApplicationActivationPolicyRegular)
        icon = _icon_path()
        if icon:
            img = AppKit.NSImage.alloc().initWithContentsOfFile_(icon)
            if img:
                app.setApplicationIconImage_(img)
    except Exception:
        pass


_drag_source = None


def _mac_drag(path):
    import AppKit
    import Foundation
    from PyObjCTools import AppHelper
    global _drag_source
    if _drag_source is None:
        class DragSource(AppKit.NSObject):
            def draggingSession_sourceOperationMaskForDraggingContext_(self, session, context):
                return AppKit.NSDragOperationCopy

        _drag_source = DragSource.alloc().init()
    done = threading.Event()
    err = []

    def start():
        try:
            w = _windows.get("editor") or next(iter(_windows.values()))
            win = w.native
            view = win.contentView()
            from webview.platforms.cocoa import BrowserView
            target = BrowserView.instances[w.uid].webview
            ev = AppKit.NSApp.currentEvent()
            loc = win.mouseLocationOutsideOfEventStream()
            if ev is None or ev.type() not in (AppKit.NSEventTypeLeftMouseDown, AppKit.NSEventTypeLeftMouseDragged):
                ev = AppKit.NSEvent.mouseEventWithType_location_modifierFlags_timestamp_windowNumber_context_eventNumber_clickCount_pressure_(
                    AppKit.NSEventTypeLeftMouseDragged, loc, 0, AppKit.NSProcessInfo.processInfo().systemUptime(),
                    win.windowNumber(), None, 0, 1, 1.0)
            url = Foundation.NSURL.fileURLWithPath_(path)
            item = AppKit.NSDraggingItem.alloc().initWithPasteboardWriter_(url)
            img = AppKit.NSImage.alloc().initWithContentsOfFile_(path) or AppKit.NSWorkspace.sharedWorkspace().iconForFile_(path)
            size = img.size()
            k = min(1.0, 128.0 / max(size.width, size.height, 1))
            w_, h_ = max(32, size.width * k), max(32, size.height * k)
            p = target.convertPoint_fromView_(loc, None)
            item.setDraggingFrame_contents_(Foundation.NSMakeRect(p.x - w_ / 2, p.y - h_ / 2, w_, h_), img)
            target.beginDraggingSessionWithItems_event_source_([item], ev, _drag_source)
        except Exception as e:
            err.append(e)
        finally:
            done.set()

    AppHelper.callAfter(start)
    done.wait(5)
    if err:
        raise err[0]


def _mac_copy(path):
    import AppKit
    import Foundation
    pb = AppKit.NSPasteboard.generalPasteboard()
    pb.clearContents()
    pb.writeObjects_([Foundation.NSURL.fileURLWithPath_(path)])


# ---- Windows -----------------------------------------------------------------

def _win_form():
    w = _windows.get("editor") or next(iter(_windows.values()))
    return w.native


def _win_drag(path):
    import clr  # noqa: F401  (pythonnet, installed with pywebview on Windows)
    from System import Action
    from System.Collections.Specialized import StringCollection
    from System.Windows.Forms import DataObject, DragDropEffects
    form = _win_form()

    def start():
        files = StringCollection()
        files.Add(path)
        data = DataObject()
        data.SetFileDropList(files)
        form.DoDragDrop(data, DragDropEffects.Copy)

    form.BeginInvoke(Action(start))


def _win_copy(path):
    import clr  # noqa: F401
    from System import Action
    from System.Collections.Specialized import StringCollection
    from System.Windows.Forms import Clipboard
    form = _win_form()

    def put():
        files = StringCollection()
        files.Add(path)
        Clipboard.SetFileDropList(files)

    form.Invoke(Action(put))


def _win_hide_own_console():
    """Double-clicking the .exe opens a console next to the window: hide it, unless the user started
    us from a terminal they want to keep (then other processes share the console)."""
    try:
        import ctypes
        k32 = ctypes.windll.kernel32
        procs = (ctypes.c_uint * 4)()
        # A one-file build runs as two processes (launcher + app) on the same console.
        own = 2 if getattr(sys, "frozen", False) else 1
        if k32.GetConsoleProcessList(procs, 4) <= own:
            hwnd = k32.GetConsoleWindow()
            if hwnd:
                ctypes.windll.user32.ShowWindow(hwnd, 0)
    except Exception:
        pass


def _win_copy_png(data):
    import clr  # noqa: F401
    from System import Action, Array, Byte
    from System.IO import MemoryStream
    from System.Drawing import Bitmap
    from System.Windows.Forms import Clipboard, DataObject
    form = _win_form()

    def put():
        stream = MemoryStream(Array[Byte](data))
        obj = DataObject()
        obj.SetData("PNG", False, stream)          # keeps transparency for apps that read PNG
        obj.SetImage(Bitmap(MemoryStream(Array[Byte](data))))
        Clipboard.SetDataObject(obj, True)

    form.Invoke(Action(put))


def _win_read_png():
    import base64
    import clr  # noqa: F401
    from System import Func, Object
    from System.Drawing.Imaging import ImageFormat
    from System.IO import MemoryStream
    from System.Windows.Forms import Clipboard
    form = _win_form()
    out = []

    def get():
        if Clipboard.ContainsData("PNG"):
            st = Clipboard.GetData("PNG")
            ms = MemoryStream()
            st.CopyTo(ms)
            out.append(bytes(ms.ToArray()))
        elif Clipboard.ContainsImage():
            ms = MemoryStream()
            Clipboard.GetImage().Save(ms, ImageFormat.Png)
            out.append(bytes(ms.ToArray()))
        return None

    form.Invoke(Func[Object](get))
    return base64.b64encode(out[0]).decode() if out else ""
