"""HiBy Loader entry point."""
import sys
import threading
from pathlib import Path
import logging
import webview
from hibyloader import diag, updates
from hibyloader.api import Api
from hibyloader.appconfig import default_data_dir

log = logging.getLogger("hibyloader.main")
MENU_KEEP = {"cut", "copy", "paste", "selectAll"}

def base_dir() -> Path:
    """Folder holding tools\\ (next to the exe when frozen)."""
    return Path(sys.executable).parent if getattr(sys, "frozen", False) \
        else Path(__file__).resolve().parent

def resource_dir() -> Path:
    """Folder holding bundled data files (ui\\): _internal when frozen."""
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parent

def selfcheck() -> str | None:
    import subprocess
    ff = base_dir() / "tools" / "ffmpeg.exe"
    if ff.exists():
        try:
            subprocess.run([str(ff), "-version"], capture_output=True, timeout=10, check=True)
        except Exception as e:
            return f"Bundled ffmpeg failed to run: {e}"
    return None   # dev machines use PATH ffmpeg; packaged builds carry tools\

def _log_versions():
    """data\\startup.log: what actually loaded this launch (support + proof
    that a hot-updated yt-dlp overlay took effect in the frozen app)."""
    try:
        from hibyloader import __version__
        yt = updates.active_ytdlp_version()
        (default_data_dir() / "startup.log").write_text(
            f"app {__version__}\nyt-dlp {yt}\n", encoding="utf-8")
        log.info("start: app %s, yt-dlp %s, frozen=%s", __version__, yt,
                 getattr(sys, "frozen", False))
    except Exception:
        log.exception("could not record versions")

def _claim_taskbar_identity():
    """Own AppUserModelID so the taskbar shows our icon, not python.exe's."""
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("illtrick.HibyLoader")
    except Exception:
        pass

def _enable_edit_context_menu():
    """pywebview enables WebView2's right-click menu only in debug mode (which
    would also ship devtools). We want native Cut/Copy/Paste without devtools.

    Two constraints, both learned empirically (2026-07-07):
    - The flag must be set BEFORE the first navigation: WebView2's renderer
      latches it, so flipping it after page load reads back True but shows no
      menu. The only viable hook is on_webview_ready, where pywebview itself
      sets the flag and then navigates.
    - Never touch CoreWebView2 from pywebview's event-handler threads: that
      cross-thread COM call deadlocks against create_window (~2/3 of launches,
      py-spy-proven). on_webview_ready is a WinForms event on the UI thread,
      so this wrap is safe.

    The page itself suppresses the menu outside text fields (app.js); here the
    text-field menu is trimmed to MENU_KEEP — no Share, Emoji, Print, Writing
    direction or More tools. ContextMenuRequested also fires on the UI thread."""
    try:
        from webview.platforms import edgechromium
    except Exception:
        return                            # non-Windows backend
    orig = edgechromium.EdgeChrome.on_webview_ready

    def trim_menu(_sender, args):
        try:
            items = args.MenuItems
            for i in range(items.Count - 1, -1, -1):
                if items[i].Name not in MENU_KEEP:
                    items.RemoveAt(i)
        except Exception:
            log.warning("could not trim the context menu", exc_info=True)

    def patched(self, sender, args):
        orig(self, sender, args)
        try:
            sender.CoreWebView2.Settings.AreDefaultContextMenusEnabled = True
            sender.CoreWebView2.ContextMenuRequested += trim_menu
        except Exception:
            log.warning("context menu setup failed", exc_info=True)   # lose the menu, not the app

    edgechromium.EdgeChrome.on_webview_ready = patched

def main():
    diag.setup_logging(default_data_dir())     # first, so everything after is captured
    _claim_taskbar_identity()
    _enable_edit_context_menu()
    # Activate any hot-updated yt-dlp BEFORE anything can import the frozen copy,
    # unless an app update has since bundled a newer one
    try:
        updates.prune_stale_overlay(default_data_dir())
    except Exception:
        log.warning("could not compare yt-dlp versions", exc_info=True)
    updates.activate(default_data_dir())
    _log_versions()
    err = selfcheck()
    api = Api()
    window = webview.create_window(
        "HiBy Loader", url=str(resource_dir() / "ui" / "index.html"), js_api=api,
        width=1000, height=760, min_size=(800, 600))
    api.set_window(window)
    # thread spawn only — never touch COM from event-handler threads
    window.events.loaded += lambda *a: threading.Thread(
        target=api.startup_update_check, daemon=True).start()
    if err:
        window.events.loaded += lambda *a: api._emit("toast", {"error": err})
    icon = resource_dir() / "assets" / "logo.ico"
    webview.start(icon=str(icon) if icon.exists() else None)

if __name__ == "__main__":
    main()
