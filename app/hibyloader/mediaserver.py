"""Loopback-only media server with HTTP Range support (TR-M). Streams m4a /
jpg / lrc from the card's Music tree for the <audio> player. Spike-validated
2026-07-07: WebView2 plays+seeks via this; file:// media is blocked, so this
server is the only playback path."""
from __future__ import annotations
import http.server
import re
import threading
from pathlib import Path
from urllib.parse import unquote

from .library import is_junk

_RANGE = re.compile(r"bytes=(\d*)-(\d*)")
_TYPES = {".m4a": "audio/mp4", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
          ".lrc": "text/plain; charset=utf-8", ".png": "image/png"}
_CHUNK = 1 << 16


class _Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):  # quiet
        pass

    def _resolve(self) -> Path | None:
        raw = unquote(self.path.split("?", 1)[0])
        root: Path = self.server.media_root  # type: ignore[attr-defined]
        try:
            p = (root / raw.lstrip("/")).resolve()
        except OSError:
            return None
        if not p.is_relative_to(root.resolve()):
            return None
        return p

    def _deny(self, code: int) -> None:
        self.send_response(code)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):
        self._serve(head=False)

    def do_HEAD(self):
        self._serve(head=True)

    def _serve(self, head: bool) -> None:
        p = self._resolve()
        if p is None:
            return self._deny(403)
        if not p.is_file() or is_junk(p.name) or p.suffix.lower() not in _TYPES:
            return self._deny(404)
        size = p.stat().st_size
        ctype = _TYPES[p.suffix.lower()]
        rng = self.headers.get("Range")
        m = _RANGE.match(rng) if rng else None
        if m and (m.group(1) or m.group(2)):
            start = int(m.group(1)) if m.group(1) else max(0, size - int(m.group(2)))
            end = int(m.group(2)) if m.group(1) and m.group(2) else size - 1
            end = min(end, size - 1)
            if start > end or start >= size:
                return self._deny(416)
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            length = end - start + 1
        else:
            self.send_response(200)
            start, length = 0, size
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(length))
        self.end_headers()
        if head:
            return
        with open(p, "rb") as f:      # close promptly (TR-M4: Windows locks)
            f.seek(start)
            remaining = length
            while remaining > 0:
                chunk = f.read(min(_CHUNK, remaining))
                if not chunk:
                    break
                try:
                    self.wfile.write(chunk)
                except (ConnectionAbortedError, BrokenPipeError):
                    break
                remaining -= len(chunk)


class MediaServer:
    def __init__(self, root: Path):
        self._root = Path(root)
        self._srv: http.server.ThreadingHTTPServer | None = None

    def start(self) -> int:
        self._srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self._srv.media_root = self._root  # type: ignore[attr-defined]
        self._srv.daemon_threads = True
        threading.Thread(target=self._srv.serve_forever, daemon=True).start()
        return self._srv.server_address[1]

    @property
    def port(self) -> int | None:
        return self._srv.server_address[1] if self._srv else None

    def set_root(self, root: Path) -> None:
        self._root = Path(root)
        if self._srv:
            self._srv.media_root = self._root  # type: ignore[attr-defined]

    def stop(self) -> None:
        if self._srv:
            self._srv.shutdown()
            self._srv.server_close()
            self._srv = None
