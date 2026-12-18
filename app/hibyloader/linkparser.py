"""Pasted text -> LinkRef (FR-2.1). Accepts open.spotify.com URLs (with ?si,
intl-xx) and spotify: URIs for album/playlist/artist/track."""
import re
from .models import LinkRef

class ParseError(ValueError):
    pass

_KINDS = "album|playlist|artist|track"
_URL = re.compile(
    rf"(?:https?://)?open\.spotify\.com/(?:intl-[a-z]+/)?({_KINDS})/([A-Za-z0-9]{{22}})(?:[/?#]|$)")
_URI = re.compile(rf"spotify:({_KINDS}):([A-Za-z0-9]{{22}})$")

def parse(text: str) -> LinkRef:
    text = text.strip()
    m = _URL.search(text) or _URI.match(text)
    if not m:
        raise ParseError(
            "Not a recognized Spotify link. Paste an album, playlist, artist, "
            "or track share link like https://open.spotify.com/album/...")
    return LinkRef(kind=m.group(1), spotify_id=m.group(2))
