"""Plain data passed between modules. No behavior beyond serialization."""
from __future__ import annotations
from dataclasses import dataclass, field, asdict

@dataclass
class LinkRef:
    kind: str          # album | playlist | artist | track
    spotify_id: str

@dataclass
class TrackInfo:
    spotify_id: str
    title: str
    artists: list[str]
    duration_ms: int
    number: int = 0            # position within resolution order

@dataclass
class Release:                  # artist-discography entry
    spotify_id: str
    name: str
    year: int | None
    art_url: str | None
    kind: str                   # ALBUM | SINGLE | COMPILATION

@dataclass
class Resolved:
    kind: str                   # album | playlist | artist | track
    name: str                   # album/playlist/artist display name
    year: int | None = None
    art_url: str | None = None
    album_artist: str | None = None
    tracks: list[TrackInfo] = field(default_factory=list)
    releases: list[Release] = field(default_factory=list)   # artist only
    truncated: bool = False     # playlist hit the 100 cap (FR-2.3)
    selected_sid: str | None = None   # track links: pre-check only this track

    def to_dict(self) -> dict:
        return asdict(self)

@dataclass
class Candidate:
    url: str
    title: str
    uploader: str
    duration: int               # seconds, 0 = unknown
    score: int = 0

@dataclass
class MatchResult:
    decision: str               # auto | ask | none
    candidates: list[Candidate] = field(default_factory=list)  # sorted best-first
    queries: list[str] = field(default_factory=list)           # what was searched, in order
