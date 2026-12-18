"""The ONLY module that touches Spotify markup (TR-3). Parsers are pure
(text in, models out) so they're testable offline; resolve() adds HTTP."""
from __future__ import annotations
import base64
import json
import re
import requests
from .models import LinkRef, Release, Resolved, TrackInfo

UA = {"User-Agent": "Mozilla/5.0"}
PLAYLIST_CAP = 100  # verified 2026-07-07: embed returns at most 100 items

class ScrapeError(RuntimeError):
    """Spotify page didn't contain what we expect (layout change / bad id)."""

_NEXT_DATA = re.compile(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', re.S)
_INIT_STATE = re.compile(r'<script id="initialState"[^>]*>(.*?)</script>', re.S)

def _entity(html: str) -> dict:
    m = _NEXT_DATA.search(html)
    if not m:
        raise ScrapeError("page missing __NEXT_DATA__")
    try:
        return json.loads(m.group(1))["props"]["pageProps"]["state"]["data"]["entity"]
    except (KeyError, TypeError, json.JSONDecodeError) as e:
        raise ScrapeError(f"embed entity not found: {e}") from e

def _art(visual: dict | None) -> str | None:
    imgs = (visual or {}).get("image", [])
    for img in imgs:
        if img.get("maxWidth") == 640:
            return img["url"]
    return imgs[-1]["url"] if imgs else None

def _year(e: dict) -> int | None:
    iso = (e.get("releaseDate") or {}).get("isoString", "")
    return int(iso[:4]) if iso[:4].isdigit() else None

def _split_artists(subtitle: str) -> list[str]:
    return [a.strip() for a in subtitle.replace(" ", " ").split(",") if a.strip()]

def _entity_artists(e: dict) -> list[str]:
    names = [a.get("name", "") for a in e.get("artists", [])]
    return [n for n in names if n] or [""]

def parse_embed(html: str) -> Resolved:
    e = _entity(html)
    kind = e.get("type")
    if kind == "track":
        return Resolved(
            kind="track", name=e["name"], art_url=_art(e.get("visualIdentity")),
            year=_year(e),
            tracks=[TrackInfo(e["id"], e["name"], _entity_artists(e),
                              e.get("duration", 0), 1)])
    if kind in ("album", "playlist"):
        tracks = [
            TrackInfo(t["uri"].rsplit(":", 1)[-1], t.get("title") or t.get("name", ""),
                      _split_artists(t.get("subtitle", "")), t.get("duration", 0), i)
            for i, t in enumerate(e.get("trackList", []), 1)]
        if not tracks:
            raise ScrapeError(f"{kind} embed had no trackList")
        return Resolved(kind=kind, name=e["name"], year=_year(e),
                        art_url=_art(e.get("visualIdentity")), tracks=tracks,
                        truncated=(kind == "playlist" and len(tracks) >= PLAYLIST_CAP))
    raise ScrapeError(f"unsupported embed entity type: {kind!r}")

def parse_artist_page(html: str) -> Resolved:
    m = _INIT_STATE.search(html)
    if not m:
        raise ScrapeError("artist page missing initialState")
    raw = m.group(1)
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        try:
            data = json.loads(base64.b64decode(raw))
        except Exception as e:
            raise ScrapeError(f"initialState undecodable: {e}") from e
    items = data.get("entities", {}).get("items", {})
    artist_uri = next((u for u in items if u.startswith("spotify:artist:")), None)
    if not artist_uri:
        raise ScrapeError("no artist entity in initialState")
    a = items[artist_uri]
    disc = a.get("discography", {})
    releases: list[Release] = []
    for section in ("albums", "singles", "compilations"):
        for item in disc.get(section, {}).get("items", []):
            for rel in item.get("releases", {}).get("items", []):
                art = rel.get("coverArt", {}).get("sources", [])
                releases.append(Release(
                    spotify_id=rel["uri"].rsplit(":", 1)[-1], name=rel["name"],
                    year=(rel.get("date") or {}).get("year"),
                    art_url=max(art, key=lambda s: s.get("width", 0))["url"] if art else None,
                    kind=rel.get("type", section.rstrip("s").upper())))
    top: list[TrackInfo] = []
    for i, t in enumerate((disc.get("topTracks", {}) or {}).get("items", []), 1):
        tr = t.get("track", {})
        if tr.get("uri"):
            artists = [p.get("profile", {}).get("name", "")
                       for p in tr.get("artists", {}).get("items", [])]
            top.append(TrackInfo(tr["uri"].rsplit(":", 1)[-1], tr.get("name", ""),
                                 [n for n in artists if n] or [""],
                                 (tr.get("duration") or {}).get("totalMilliseconds", 0), i))
    name = a.get("profile", {}).get("name", "")
    if not releases and not top:
        raise ScrapeError("artist discography empty")
    return Resolved(kind="artist", name=name, releases=releases, tracks=top)

def _decode_init_state(html: str) -> dict:
    m = _INIT_STATE.search(html)
    if not m:
        raise ScrapeError("page missing initialState")
    raw = m.group(1)
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        try:
            return json.loads(base64.b64decode(raw))
        except Exception as e:
            raise ScrapeError(f"initialState undecodable: {e}") from e

def parse_track_page_album(html: str, track_id: str) -> str:
    """Full track page -> parent album spotify id (via entities.items[track].albumOfTrack)."""
    data = _decode_init_state(html)
    items = data.get("entities", {}).get("items", {})
    tr = items.get(f"spotify:track:{track_id}") or {}
    uri = (tr.get("albumOfTrack") or {}).get("uri", "")
    if not uri.startswith("spotify:album:"):
        raise ScrapeError("track page has no albumOfTrack")
    return uri.rsplit(":", 1)[-1]

def resolve(ref: LinkRef, timeout: int = 30) -> Resolved:
    """Live fetch + parse. Raises ScrapeError or requests exceptions (FR-2.6).

    Track links resolve to their PARENT ALBUM (correct album folder, year, art,
    real track numbers) with selected_sid marking the linked track; falls back
    to the bare track embed if the album can't be determined."""
    if ref.kind == "artist":
        url = f"https://open.spotify.com/artist/{ref.spotify_id}"
        return parse_artist_page(requests.get(url, headers=UA, timeout=timeout).text)
    if ref.kind == "track":
        try:
            page = requests.get(f"https://open.spotify.com/track/{ref.spotify_id}",
                                headers=UA, timeout=timeout).text
            album_id = parse_track_page_album(page, ref.spotify_id)
            album = parse_embed(requests.get(
                f"https://open.spotify.com/embed/album/{album_id}",
                headers=UA, timeout=timeout).text)
            if any(t.spotify_id == ref.spotify_id for t in album.tracks):
                album.selected_sid = ref.spotify_id
                return album
        except (ScrapeError, requests.RequestException):
            pass  # fall back to bare track embed below
    url = f"https://open.spotify.com/embed/{ref.kind}/{ref.spotify_id}"
    return parse_embed(requests.get(url, headers=UA, timeout=timeout).text)
