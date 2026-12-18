"""Diagnostics: persistent logs, error classification, and failure details
(spec 2026-12-17-logging-and-error-handling.md).

- app.log: rotating Python log for the app, pywebview's own logger (which is
  where uncaught js_api exceptions land — invisible in the windowed exe
  without this), uncaught thread exceptions, and forwarded JS errors.
- jobs/<timestamp>-<album>.jsonl: one structured line per job event.
- classify(): every failure becomes one code + short message + next step,
  with the raw error kept alongside, never replaced."""
from __future__ import annotations
import json
import logging
import logging.handlers
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

from .fsnames import fs_safe

KEEP_JOB_LOGS = 50
log = logging.getLogger("hibyloader")

# ---------- classification ----------

_CODES = {
    "NOT_FOUND": ("Not found on YouTube",
                  "Right-click → Search on YouTube, then Retry with YouTube URL."),
    "UNAVAILABLE": ("Video unavailable (removed or restricted)",
                    "Right-click → Retry tries the next-best source, or use your own URL."),
    "BLOCKED": ("YouTube blocked the download",
                "Check for updates, then right-click → Retry."),
    "RATE_LIMITED": ("YouTube is throttling downloads",
                     "Wait a few minutes, then Retry."),
    "NETWORK": ("Network problem", "Check your connection, then Retry."),
    "CARD": ("Couldn't write to the Micro SD Card",
             "Check the card is inserted and has free space, then Retry."),
    "DOWNLOAD": ("Download was incomplete", "Retry; if it repeats, use a different source."),
    "UNKNOWN": ("Unexpected error", "Retry; if it repeats, right-click → Copy details."),
}

# First match wins: order matters ("Sign in … not a bot" is BLOCKED, while
# "Sign in to confirm your age" is UNAVAILABLE).
_RULES = [
    ("NOT_FOUND", ("no usable youtube results",)),
    ("CARD", ("micro sd card", "no space left", "errno 28", "disk full")),
    ("RATE_LIMITED", ("429", "too many requests")),
    ("BLOCKED", ("403", "not a bot", "forbidden")),
    ("UNAVAILABLE", ("not available", "unavailable", "private video", "confirm your age",
                     "has been removed", "account associated", "terminated", "copyright")),
    ("NETWORK", ("getaddrinfo", "timed out", "timeout", "connection", "name resolution",
                 "temporary failure", "unreachable", "network")),
    ("DOWNLOAD", ("no usable file", "ffmpeg", "postprocess")),
]


def classify(err) -> dict:
    """err: an exception or error text -> {code, message, hint}."""
    text = str(err).lower()
    code = next((c for c, needles in _RULES if any(n in text for n in needles)), None)
    if code is None and isinstance(err, OSError) and getattr(err, "errno", None):
        code = "CARD"                       # file-system errors: the card write path
    code = code or "UNKNOWN"
    message, hint = _CODES[code]
    return {"code": code, "message": message, "hint": hint}


def describe(code: str) -> dict:
    message, hint = _CODES.get(code, _CODES["UNKNOWN"])
    return {"code": code, "message": message, "hint": hint}

# ---------- app.log ----------

_handler: logging.Handler | None = None
_prev_hooks: tuple | None = None


def logs_dir(data_dir: Path) -> Path:
    return Path(data_dir) / "logs"


def setup_logging(data_dir: Path) -> Path:
    """Idempotent. Returns the logs directory."""
    global _handler, _prev_hooks
    d = logs_dir(data_dir)
    if _handler is not None:
        return d
    d.mkdir(parents=True, exist_ok=True)
    h = logging.handlers.RotatingFileHandler(d / "app.log", maxBytes=1_000_000,
                                             backupCount=5, encoding="utf-8")
    h.setFormatter(logging.Formatter(
        "%(asctime)s %(levelname)-7s [%(threadName)s] %(name)s: %(message)s"))
    h.setLevel(logging.INFO)
    root = logging.getLogger()
    root.addHandler(h)
    if root.level > logging.INFO or root.level == logging.NOTSET:
        root.setLevel(logging.INFO)
    _handler = h

    prev_sys, prev_thread = sys.excepthook, threading.excepthook

    def sys_hook(t, v, tb):
        log.critical("uncaught exception", exc_info=(t, v, tb))
        prev_sys(t, v, tb)

    def thread_hook(args):
        log.critical("uncaught exception in thread %s", args.thread.name if args.thread else "?",
                     exc_info=(args.exc_type, args.exc_value, args.exc_traceback))
        prev_thread(args)

    sys.excepthook, threading.excepthook = sys_hook, thread_hook
    _prev_hooks = (prev_sys, prev_thread)
    return d


def teardown_logging() -> None:
    global _handler, _prev_hooks
    if _handler is not None:
        logging.getLogger().removeHandler(_handler)
        _handler.close()
        _handler = None
    if _prev_hooks:
        sys.excepthook, threading.excepthook = _prev_hooks
        _prev_hooks = None

# ---------- per-job structured log ----------

class JobLog:
    """Append-only JSON lines for one job. Never raises: a logging failure
    must not take a download down with it."""

    def __init__(self, path: Path | None):
        self.path = path
        self._lock = threading.Lock()

    @classmethod
    def create(cls, data_dir: Path, album: str) -> "JobLog":
        try:
            d = logs_dir(data_dir) / "jobs"
            d.mkdir(parents=True, exist_ok=True)
            stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
            path = d / f"{stamp}-{fs_safe(album)[:60]}.jsonl"
            path.touch()
            for old in sorted(d.glob("*.jsonl"))[:-KEEP_JOB_LOGS]:
                old.unlink(missing_ok=True)
            return cls(path)
        except OSError:
            log.exception("could not create job log")
            return cls(None)

    def event(self, kind: str, **fields) -> None:
        if self.path is None:
            return
        try:
            line = json.dumps({"ts": datetime.now().isoformat(timespec="milliseconds"),
                               "event": kind, **fields}, ensure_ascii=False, default=str)
            with self._lock, open(self.path, "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except Exception:
            pass

# ---------- failure details (Copy details) ----------

def track_details(t: dict) -> str:
    lines = [f"Track {t.get('number', '?')}: {t.get('title', '')}",
             f"Status: {t.get('status', '')}"
             + (f" ({t['code']}) — {t.get('note', '')}" if t.get("code") else "")]
    if t.get("detail"):
        lines.append(f"Error: {t['detail']}")
    for q in t.get("queries") or []:
        lines.append(f"Searched: {q}")
    cands = t.get("candidates") or []
    if cands:
        lines.append("Candidates (score · duration · uploader · title):")
        for c in cands:
            lines.append(f"  {c.get('score', '?'):>4} · {c.get('duration', '?')}s · "
                         f"{c.get('uploader', '')} · {c.get('title', '')}")
    for i, a in enumerate(t.get("attempts") or [], 1):
        lines.append(f"Attempt {i}: {a.get('url', '')}")
        if a.get("error"):
            lines.append(f"  -> {a['error']}")
    return "\n".join(lines)

# ---------- clipboard (Windows) ----------

def copy_text(text: str) -> bool:
    """Put text on the Windows clipboard. Done natively because the page's
    clipboard API depends on WebView2 permission behavior."""
    try:
        import ctypes
        from ctypes import wintypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        u32 = ctypes.WinDLL("user32", use_last_error=True)
        k32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
        k32.GlobalAlloc.restype = wintypes.HGLOBAL
        k32.GlobalLock.argtypes = [wintypes.HGLOBAL]
        k32.GlobalLock.restype = wintypes.LPVOID
        k32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
        k32.GlobalFree.argtypes = [wintypes.HGLOBAL]
        u32.OpenClipboard.argtypes = [wintypes.HWND]
        u32.OpenClipboard.restype = wintypes.BOOL
        u32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
        u32.SetClipboardData.restype = wintypes.HANDLE
        data = text.encode("utf-16-le") + b"\x00\x00"
        h = k32.GlobalAlloc(0x0002, len(data))          # GMEM_MOVEABLE
        if not h:
            return False
        p = k32.GlobalLock(h)
        ctypes.memmove(p, data, len(data))
        k32.GlobalUnlock(h)
        for _ in range(10):
            if u32.OpenClipboard(None):
                break
            time.sleep(0.05)
        else:
            k32.GlobalFree(h)
            return False
        try:
            u32.EmptyClipboard()
            if not u32.SetClipboardData(13, h):         # CF_UNICODETEXT
                k32.GlobalFree(h)
                return False
            return True                                  # the system owns h now
        finally:
            u32.CloseClipboard()
    except Exception:
        log.exception("clipboard copy failed")
        return False
