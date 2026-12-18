"""lrclib.net client: exact get -> fuzzy search, synced preferred (FR-5.4)."""
from __future__ import annotations
from typing import Callable

UA = {"User-Agent": "HibyLoader/0.1 ( personal-use )"}

def _http_get(path: str, params: dict):
    import requests
    try:
        r = requests.get(f"https://lrclib.net{path}", params=params, headers=UA, timeout=20)
        if r.status_code == 200:
            return r.json()
    except Exception:
        pass
    return None

def fetch(artist: str, title: str, album: str, duration_s: int,
          get: Callable = _http_get) -> tuple[str | None, str | None]:
    data = get("/api/get", {"artist_name": artist, "track_name": title,
                            "album_name": album, "duration": duration_s})
    if not _usable(data):
        results = get("/api/search", {"artist_name": artist, "track_name": title}) or []
        if isinstance(results, list):
            synced = [x for x in results if x.get("syncedLyrics")]
            plain = [x for x in results if x.get("plainLyrics")]
            data = synced[0] if synced else (plain[0] if plain else None)
    if data and data.get("syncedLyrics"):
        return "synced", data["syncedLyrics"]
    if data and data.get("plainLyrics"):
        return "plain", data["plainLyrics"]
    return None, None

def _usable(d) -> bool:
    return bool(d) and bool(d.get("syncedLyrics") or d.get("plainLyrics"))
