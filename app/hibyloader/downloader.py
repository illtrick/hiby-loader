"""yt-dlp as a library: search top-5 and download m4a with SponsorBlock,
bounded retries on transient errors (FR-7.3, TR-2.2)."""
from __future__ import annotations
import sys
import time
from pathlib import Path
from typing import Callable
from .models import Candidate, MatchResult, TrackInfo
from . import matcher

RETRY_SLEEPS = [5, 15, 45]
TRANSIENT = ("403", "429", "timed out", "temporary", "connection")

def with_retries(fn: Callable, sleeps: list[int] = RETRY_SLEEPS):
    last = None
    for pause in [0] + list(sleeps):
        if pause:
            time.sleep(pause)
        try:
            return fn()
        except Exception as e:
            if not any(t in str(e).lower() for t in TRANSIENT):
                raise
            last = e
    raise last

def _ffmpeg_dir() -> str | None:
    base = Path(sys.executable).parent if getattr(sys, "frozen", False) \
        else Path(__file__).resolve().parent.parent
    tools = base / "tools"
    return str(tools) if (tools / "ffmpeg.exe").exists() else None

def query_variants(track: TrackInfo) -> list[str]:
    """Most specific first. Later variants run only when earlier ones find
    nothing usable."""
    a = track.artists[0] if track.artists else ""
    out: list[str] = []
    for q in (f"{a} {track.title}", f"{track.title} {a} official audio", track.title):
        q = " ".join(q.split())
        if q and q.lower() not in {x.lower() for x in out}:
            out.append(q)
    return out


def _ytsearch(q: str, n: int) -> list[Candidate]:
    import yt_dlp
    opts = {"quiet": True, "no_warnings": True, "extract_flat": True}
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = with_retries(lambda: ydl.extract_info(f"ytsearch{n}:{q}", download=False))
    return [Candidate(url=e.get("url") or f"https://www.youtube.com/watch?v={e['id']}",
                      title=e.get("title") or "",
                      uploader=e.get("uploader") or e.get("channel") or "",
                      duration=int(e.get("duration") or 0))
            for e in (info.get("entries") or [])
            if (e.get("duration") or 0) < 1200]


def search(track: TrackInfo, label: str | None, n: int = 5,
           ytsearch: Callable[[str, int], list[Candidate]] = _ytsearch) -> MatchResult:
    tried: list[str] = []
    seen: dict[str, Candidate] = {}
    for i, q in enumerate(query_variants(track)):
        tried.append(q)
        result = matcher.decide(track, ytsearch(q, n), label)
        for c in result.candidates:
            seen.setdefault(c.url, c)
        if result.decision != "none":
            # Broader queries can surface a same-titled song by someone else
            # with the right length; never auto-download those.
            if i > 0 and result.decision == "auto":
                result.decision = "ask"
            result.queries = tried
            return result
    every = sorted(seen.values(), key=lambda c: -c.score)
    return MatchResult(decision="none", candidates=every, queries=tried)

def download(url: str, dest: Path, progress: Callable[[float], None]) -> Path:
    import yt_dlp
    def hook(d):
        if d.get("status") == "downloading" and d.get("total_bytes"):
            progress(100.0 * d.get("downloaded_bytes", 0) / d["total_bytes"])
    cats = ["sponsor", "selfpromo", "interaction", "intro", "outro",
            "music_offtopic", "preview"]
    opts = {
        "format": "bestaudio[ext=m4a]/bestaudio",
        "outtmpl": str(dest.with_suffix("")) + ".%(ext)s",
        "quiet": True, "no_warnings": True, "noplaylist": True,
        "progress_hooks": [hook],
        "postprocessors": [
            {"key": "SponsorBlock", "categories": cats},
            {"key": "ModifyChapters", "remove_sponsor_segments": cats},
            {"key": "FFmpegExtractAudio", "preferredcodec": "m4a", "preferredquality": "0"},
        ],
    }
    ff = _ffmpeg_dir()
    if ff:
        opts["ffmpeg_location"] = ff
    def go():
        with yt_dlp.YoutubeDL(opts) as ydl:
            ydl.download([url])
        if not dest.exists() or dest.stat().st_size < 100_000:
            raise IOError("download produced no usable file")
        return dest
    return with_retries(go)
