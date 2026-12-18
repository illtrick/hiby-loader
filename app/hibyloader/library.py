"""Scan the card's Music tree into an index; duplicate verdicts (FR-6, TR-5.5)
and per-track health fields (Library Browser TR-I). Tags are authoritative when
readable; filename `NN - Title` is the fallback. Junk files (macOS AppleDouble
etc.) are excluded from the index but reported for cleanup."""
from __future__ import annotations
import fnmatch
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable
from .norm import similarity
from .models import TrackInfo
from . import lrc

ARTIST_GATE = 0.85
TITLE_CERTAIN = 0.92
TITLE_MAYBE = 0.80
DUR_TOL_S = 5

JUNK_PATTERNS = ("._*", ".DS_Store", "Thumbs.db", "desktop.ini")

_FNAME = re.compile(r"^(?:(\d+)\s*-\s*)?(.+)$")

def is_junk(name: str) -> bool:
    return any(fnmatch.fnmatch(name, p) for p in JUNK_PATTERNS)

@dataclass
class Entry:
    artist_folder: str
    album_folder: str
    title: str
    duration_s: int      # 0 = unknown
    path: str
    number: int = 0
    size_bytes: int = 0
    has_art: bool = False
    lyrics: str = "none"  # synced | plain | none
    artists: list[str] = field(default_factory=list)   # ©ART, split on commas

@dataclass
class DupeVerdict:
    verdict: str         # certain | maybe | none
    existing: str = ""   # relative path of the matched file

class LibraryIndex:
    def __init__(self, entries: list[Entry], junk: list[str] | None = None):
        self.entries = entries
        self.junk = junk or []

    def stats(self) -> dict:
        return {"artists": len({e.artist_folder for e in self.entries}),
                "albums": len({(e.artist_folder, e.album_folder) for e in self.entries}),
                "tracks": len(self.entries)}

    def find_dupe(self, t: TrackInfo) -> DupeVerdict:
        best, best_sim = None, 0.0
        for e in self.entries:
            # folder OR the file's own artist tag: playlists live under
            # "Various Artists", which never matches the track's artist
            known = [e.artist_folder, *e.artists]
            if not any(similarity(a, k) >= ARTIST_GATE for a in t.artists for k in known):
                continue
            sim = similarity(t.title, e.title)
            if sim > best_sim:
                best, best_sim = e, sim
        if best is None or best_sim < TITLE_MAYBE:
            return DupeVerdict("none")
        if best_sim >= TITLE_CERTAIN:
            if best.duration_s and t.duration_ms and \
               abs(best.duration_s - t.duration_ms / 1000) > DUR_TOL_S:
                return DupeVerdict("maybe", best.path)
            return DupeVerdict("certain", best.path)
        return DupeVerdict("maybe", best.path)

    def suggest_artist_folder(self, artist: str) -> str | None:
        folders = {e.artist_folder for e in self.entries}
        scored = [(similarity(artist, f), f) for f in folders]
        scored.sort(reverse=True)
        return scored[0][1] if scored and scored[0][0] >= ARTIST_GATE else None

def scan(root: Path, progress_cb: Callable[[int], None] | None = None,
         subtree: str | None = None) -> LibraryIndex:
    """root = card root or any folder containing Music\\. subtree narrows the
    scan to one artist folder (post-file-op refresh, TR-I4)."""
    music = root / "Music" if (root / "Music").is_dir() else root
    base = music / subtree if subtree else music
    entries: list[Entry] = []
    junk: list[str] = []
    pattern = "*/*.m4a" if subtree else "*/*/*.m4a"
    for f in sorted(base.rglob("*")):
        if not f.is_file():
            continue
        rel = str(f.relative_to(music))
        if is_junk(f.name):
            junk.append(rel)
            continue
        if f.suffix.lower() != ".m4a":
            continue
        if len(f.relative_to(music).parts) != 3:   # keep Artist/Album/Track shape
            continue
        title, dur, has_art, artists = _read_tags(f)
        m = _FNAME.match(f.stem)
        number = int(m.group(1)) if m.group(1) else 0
        sidecar = f.with_suffix(".lrc")
        lyr = "none"
        if sidecar.exists():
            parsed = lrc.parse(sidecar.read_text(encoding="utf-8", errors="replace"))
            lyr = "synced" if parsed["synced"] else ("plain" if parsed["lines"] else "none")
        entries.append(Entry(
            f.parent.parent.name, f.parent.name, title, dur, rel,
            number=number, size_bytes=f.stat().st_size, has_art=has_art, lyrics=lyr,
            artists=artists))
        if progress_cb and len(entries) % 25 == 0:
            progress_cb(len(entries))
    return LibraryIndex(entries, junk)

def _read_tags(f: Path) -> tuple[str, int, bool, list[str]]:
    title, dur, has_art, artists = "", 0, False, []
    try:
        from mutagen.mp4 import MP4
        m = MP4(f)
        if m.tags:
            title = (m.tags.get("\xa9nam") or [""])[0]
            has_art = "covr" in m.tags
            art = (m.tags.get("\xa9ART") or [""])[0]
            artists = [a.strip() for a in art.split(",") if a.strip()]
        dur = int(m.info.length) if m.info else 0
    except Exception:
        pass
    if not title:
        title = _FNAME.match(f.stem).group(2)
    return title, dur, has_art, artists
