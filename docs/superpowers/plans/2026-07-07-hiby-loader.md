# HiBy Loader Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Portable Windows desktop app: pick HiBy card → paste Spotify link → confirm tracks → auto-download audio/art/lyrics onto the card.

**Architecture:** Python 3.12 package `hibyloader` of small testable modules (scrape → match → download → tag → place), a pywebview HTML UI over a `js_api` facade, PyInstaller onedir bundle with ffmpeg in `tools\`. Specs: `docs/superpowers/specs/2026-07-07-hiby-desktop-app-{functional,technical}-requirements.md` (FR-x / TR-x references below).

**Tech Stack:** Python 3.12, requests, mutagen, pillow, yt-dlp (as library), pywebview 5.x, pytest, PyInstaller.

**Conventions for every task:** run commands from `app\`; `python -m pytest tests -q` must be green before each commit; commit messages `feat|test|fix|chore: ...` ending with the Claude co-author trailer. All source files LF. Type hints everywhere. No module imports the GUI (`api`/`main` only import down).

**File structure (locked):**

```
app/
├─ hibyloader/
│  ├─ __init__.py      __version__
│  ├─ norm.py          normalize(), similarity()
│  ├─ fsnames.py       fs_safe()
│  ├─ linkparser.py    parse() -> LinkRef
│  ├─ models.py        dataclasses shared by all modules
│  ├─ spotify.py       parse_*/resolve() for embed + artist page
│  ├─ matcher.py       score(), decide() -> auto/ask/none
│  ├─ library.py       scan(), find_dupe(), suggest_artist_folder()
│  ├─ art.py           prepare_cover()
│  ├─ tagger.py        write_tags()
│  ├─ lyrics.py        fetch()
│  ├─ appconfig.py     Config load/save (data\config.json)
│  ├─ downloader.py    yt-dlp search + download w/ retries
│  ├─ jobs.py          JobRunner state machine, copy_verify()
│  └─ api.py           pywebview js_api facade
├─ ui/index.html, ui/app.css, ui/app.js
├─ main.py
├─ requirements.txt
├─ HibyLoader.spec
├─ build.ps1
└─ tests/
   ├─ fixtures/ (captured spotify pages, tone.m4a, big.jpg)
   ├─ capture_fixtures.py (one-time live capture)
   └─ test_<module>.py per module
```

---

## Phase A — pure core (offline-testable)

### Task 1: Scaffold `app/` package + pytest wiring

**Files:** Create `app/hibyloader/__init__.py`, `app/requirements.txt`, `app/tests/test_smoke.py`, `app/pytest.ini`

- [ ] Step 1: files:

```python
# app/hibyloader/__init__.py
__version__ = "0.1.0"
```

```
# app/requirements.txt
requests>=2.32
mutagen>=1.48
pillow>=12
yt-dlp>=2026.7.4
pywebview>=5.4
pytest>=8
```

```ini
# app/pytest.ini
[pytest]
testpaths = tests
```

```python
# app/tests/test_smoke.py
import hibyloader

def test_version():
    assert hibyloader.__version__.count(".") == 2
```

- [ ] Step 2: `pip install -r requirements.txt` then `python -m pytest tests -q` → `1 passed`.
- [ ] Step 3: Commit `chore: scaffold hibyloader package`.

### Task 2: `norm` — normalize + similarity (TR-5.1/5.2)

**Files:** Create `app/hibyloader/norm.py`, `app/tests/test_norm.py`

- [ ] Step 1: failing tests:

```python
# app/tests/test_norm.py
from hibyloader.norm import normalize, similarity

def test_normalize_cases():
    assert normalize("Golden (from KPop Demon Hunters)") == "golden"
    assert normalize("Beyoncé") == "beyonce"
    assert normalize("Baby Beluga (Remastered 2011)") == "baby beluga"
    assert normalize("Party Hard feat. Someone") == "party hard"
    assert normalize("Takedown [Sped Up] ft. X") == "takedown"
    assert normalize("What's Up?  / Where?") == "what s up where"
    assert normalize("") == ""

def test_similarity():
    assert similarity("Golden", "Golden (Sing-Along)") == 1.0        # parens stripped
    assert similarity("Takedown", "Fakedown") < 0.92
    assert similarity("a", "") == 0.0
    # token containment shortcut: all tokens of shorter in longer -> >= 0.90
    assert similarity("Night Night", "Bluey Night Night Song") >= 0.90
    assert similarity("x", "y") == similarity("y", "x")
```

- [ ] Step 2: run → FAIL (module missing).
- [ ] Step 3: implement:

```python
# app/hibyloader/norm.py
"""Shared text normalization and similarity (TR-5.1, TR-5.2)."""
import difflib
import re
import unicodedata

_GROUPS = re.compile(r"\(.*?\)|\[.*?\]")
_FEAT = re.compile(r"\b(?:feat|ft|featuring)\b.*$")
_NONALNUM = re.compile(r"[^a-z0-9 ]")
_WS = re.compile(r"\s+")

def normalize(s: str) -> str:
    s = unicodedata.normalize("NFKD", s.lower())
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = _GROUPS.sub(" ", s)
    s = _FEAT.sub(" ", s)
    s = _NONALNUM.sub(" ", s)
    return _WS.sub(" ", s).strip()

def similarity(a: str, b: str) -> float:
    na, nb = normalize(a), normalize(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    ratio = difflib.SequenceMatcher(None, na, nb).ratio()
    ta, tb = set(na.split()), set(nb.split())
    if ta <= tb or tb <= ta:
        ratio = max(ratio, 0.90)
    return ratio
```

- [ ] Step 4: run → PASS. Commit `feat: norm module`.

### Task 3: `fsnames` — FAT-safe names (FR-5.6)

**Files:** Create `app/hibyloader/fsnames.py`, `app/tests/test_fsnames.py`

- [ ] Step 1: tests:

```python
# app/tests/test_fsnames.py
from hibyloader.fsnames import fs_safe

def test_fs_safe():
    assert fs_safe('What\'s Up? / Where?') == "What's Up_ _ Where_"
    assert fs_safe("AC/DC") == "AC_DC"
    assert fs_safe('a\\b:c*d?e"f<g>h|i') == "a_b_c_d_e_f_g_h_i"
    assert fs_safe("ends with dot.") == "ends with dot"
    assert fs_safe("  pad  ") == "pad"
    assert fs_safe("...") == "_"          # never empty
    assert fs_safe("") == "_"
```

- [ ] Step 2: FAIL → implement:

```python
# app/hibyloader/fsnames.py
"""FAT/exFAT-safe file and folder names (FR-5.6). Same rules as scripts/ fs_safe."""
import re

_BAD = re.compile(r'[\\/:*?"<>|]')

def fs_safe(s: str) -> str:
    out = _BAD.sub("_", s).strip()
    out = out.rstrip(". ").strip()
    return out or "_"
```

- [ ] Step 3: PASS → commit `feat: fsnames module`.

### Task 4: `models` — shared dataclasses

**Files:** Create `app/hibyloader/models.py`, `app/tests/test_models.py`

- [ ] Step 1: implement (with a round-trip test — these are load-bearing types for every later task):

```python
# app/hibyloader/models.py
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
```

```python
# app/tests/test_models.py
from hibyloader.models import Resolved, TrackInfo

def test_resolved_to_dict_round_trips():
    r = Resolved(kind="album", name="X", tracks=[TrackInfo("id1", "T", ["A"], 1000, 1)])
    d = r.to_dict()
    assert d["tracks"][0]["title"] == "T" and d["truncated"] is False
```

- [ ] Step 2: PASS → commit `feat: shared models`.

### Task 5: `linkparser` (FR-2.1)

**Files:** Create `app/hibyloader/linkparser.py`, `app/tests/test_linkparser.py`

- [ ] Step 1: tests:

```python
# app/tests/test_linkparser.py
import pytest
from hibyloader.linkparser import parse, ParseError

GOOD = [
    ("https://open.spotify.com/album/14JkAa6IiFaOh5s0nMyMU9", "album", "14JkAa6IiFaOh5s0nMyMU9"),
    ("https://open.spotify.com/album/14JkAa6IiFaOh5s0nMyMU9?si=abc&x=1", "album", "14JkAa6IiFaOh5s0nMyMU9"),
    ("https://open.spotify.com/intl-de/artist/2yNNYQBChuox9A5Ka93BIn", "artist", "2yNNYQBChuox9A5Ka93BIn"),
    ("http://open.spotify.com/playlist/37i9dQZF1DX4o1oenSJRJd", "playlist", "37i9dQZF1DX4o1oenSJRJd"),
    ("spotify:track:0MHStU0muAIEMbwdnebYu2", "track", "0MHStU0muAIEMbwdnebYu2"),
    ("  https://open.spotify.com/track/0MHStU0muAIEMbwdnebYu2  ", "track", "0MHStU0muAIEMbwdnebYu2"),
]

@pytest.mark.parametrize("text,kind,sid", GOOD)
def test_accepts(text, kind, sid):
    ref = parse(text)
    assert (ref.kind, ref.spotify_id) == (kind, sid)

@pytest.mark.parametrize("text", [
    "", "hello", "https://example.com/album/14JkAa6IiFaOh5s0nMyMU9",
    "https://open.spotify.com/show/abc123abc123abc123abc1",      # podcast
    "https://open.spotify.com/album/short",                       # bad id
])
def test_rejects(text):
    with pytest.raises(ParseError):
        parse(text)
```

- [ ] Step 2: FAIL → implement:

```python
# app/hibyloader/linkparser.py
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
```

- [ ] Step 3: PASS → commit `feat: linkparser`.

### Task 6: Capture live Spotify fixtures (one-time, network)

**Files:** Create `app/tests/capture_fixtures.py`; produces `app/tests/fixtures/{album,playlist,artist,track}.html`

- [ ] Step 1: script:

```python
# app/tests/capture_fixtures.py
"""Run once (live network) to snapshot Spotify pages used by test_spotify.py.
Re-run only to refresh fixtures after a Spotify layout change."""
from pathlib import Path
import requests

UA = {"User-Agent": "Mozilla/5.0"}
DEST = Path(__file__).parent / "fixtures"
PAGES = {
    "album.html": "https://open.spotify.com/embed/album/2IUydgYcN7LLZgsw5mTiJG",     # Raffi, 16 tracks
    "playlist.html": "https://open.spotify.com/embed/playlist/37i9dQZF1DX4o1oenSJRJd", # 150+ -> caps at 100
    "track.html": "https://open.spotify.com/embed/track/0MHStU0muAIEMbwdnebYu2",     # Takedown
    "artist.html": "https://open.spotify.com/artist/2yNNYQBChuox9A5Ka93BIn",         # HUNTR/X full page
}

if __name__ == "__main__":
    DEST.mkdir(exist_ok=True)
    for name, url in PAGES.items():
        r = requests.get(url, headers=UA, timeout=30)
        r.raise_for_status()
        (DEST / name).write_text(r.text, encoding="utf-8")
        print(f"{name}: {len(r.text)} bytes")
```

- [ ] Step 2: run `python tests\capture_fixtures.py` → 4 files written; eyeball sizes (each >20 KB).
- [ ] Step 3: Commit fixtures `test: captured spotify page fixtures (2026-07-07)`.

### Task 7: `spotify` — parsers + resolver (FR-2.2..2.5)

**Files:** Create `app/hibyloader/spotify.py`, `app/tests/test_spotify.py`

- [ ] Step 1: tests against fixtures (offline):

```python
# app/tests/test_spotify.py
from pathlib import Path
import pytest
from hibyloader.spotify import parse_embed, parse_artist_page, ScrapeError

FIX = Path(__file__).parent / "fixtures"

def read(name):
    return (FIX / name).read_text(encoding="utf-8")

def test_album_fixture():
    r = parse_embed(read("album.html"))
    assert r.kind == "album" and r.name == "One Light, One Sun"
    assert len(r.tracks) == 16
    t1 = r.tracks[0]
    assert t1.title == "Time to Sing" and t1.artists == ["Raffi"]
    assert t1.duration_ms > 0 and t1.number == 1
    assert r.art_url and r.art_url.startswith("https://")
    assert r.year == 1985 or r.year is None  # embed may omit original year; must not crash

def test_playlist_fixture_caps_and_flags():
    r = parse_embed(read("playlist.html"))
    assert r.kind == "playlist" and len(r.tracks) == 100 and r.truncated

def test_track_fixture():
    r = parse_embed(read("track.html"))
    assert r.kind == "track" and r.tracks[0].title == "Takedown"
    assert r.tracks[0].duration_ms == 182016

def test_artist_page_fixture():
    r = parse_artist_page(read("artist.html"))
    assert r.kind == "artist" and r.name == "HUNTR/X"
    kinds = {rel.kind for rel in r.releases}
    assert {"ALBUM", "SINGLE"} <= kinds
    assert all(rel.spotify_id and rel.name for rel in r.releases)
    assert any(rel.year == 2025 for rel in r.releases)

def test_garbage_raises():
    with pytest.raises(ScrapeError):
        parse_embed("<html>nothing here</html>")
```

- [ ] Step 2: FAIL → implement:

```python
# app/hibyloader/spotify.py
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
    for img in (visual or {}).get("image", []):
        if img.get("maxWidth") == 640:
            return img["url"]
    imgs = (visual or {}).get("image", [])
    return imgs[-1]["url"] if imgs else None

def _split_artists(subtitle: str) -> list[str]:
    return [a.strip() for a in subtitle.replace(" ", " ").split(",") if a.strip()]

def parse_embed(html: str) -> Resolved:
    e = _entity(html)
    kind = e.get("type")
    if kind == "track":
        return Resolved(
            kind="track", name=e["name"], art_url=_art(e.get("visualIdentity")),
            year=_year(e), tracks=[TrackInfo(e["id"], e["name"],
                _split_artists_from_entity(e), e.get("duration", 0), 1)])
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

def _year(e: dict) -> int | None:
    iso = (e.get("releaseDate") or {}).get("isoString", "")
    return int(iso[:4]) if iso[:4].isdigit() else None

def _split_artists_from_entity(e: dict) -> list[str]:
    names = [a.get("name", "") for a in e.get("artists", [])]
    return [n for n in names if n] or [""]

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
    top = []
    for i, t in enumerate((disc.get("topTracks", {}) or {}).get("items", []), 1):
        tr = t.get("track", {})
        if tr.get("uri"):
            top.append(TrackInfo(tr["uri"].rsplit(":", 1)[-1], tr.get("name", ""),
                                 [p.get("profile", {}).get("name", "")
                                  for p in tr.get("artists", {}).get("items", [])] or [""],
                                 (tr.get("duration") or {}).get("totalMilliseconds", 0), i))
    name = a.get("profile", {}).get("name", "")
    if not releases and not top:
        raise ScrapeError("artist discography empty")
    return Resolved(kind="artist", name=name, releases=releases, tracks=top)

def resolve(ref: LinkRef, timeout: int = 30) -> Resolved:
    """Live fetch + parse. Raises ScrapeError or requests exceptions (FR-2.6)."""
    if ref.kind == "artist":
        url = f"https://open.spotify.com/artist/{ref.spotify_id}"
        html = requests.get(url, headers=UA, timeout=timeout).text
        return parse_artist_page(html)
    url = f"https://open.spotify.com/embed/{ref.kind}/{ref.spotify_id}"
    html = requests.get(url, headers=UA, timeout=timeout).text
    return parse_embed(html)
```

Note for implementer: the track-embed artists live in `e["artists"]` (list of
`{name, uri}`) — verified in the probe; if a fixture assertion fails, print the
entity keys and adjust the helper, not the tests.

- [ ] Step 3: PASS (adjust parser — never fixtures — if reality disagrees) → commit `feat: spotify parsers + resolver`.

### Task 8: `matcher` — scoring + decision (FR-4, TR-5.3/5.4)

**Files:** Create `app/hibyloader/matcher.py`, `app/tests/test_matcher.py`

- [ ] Step 1: tests:

```python
# app/tests/test_matcher.py
from hibyloader.matcher import score, decide, NEGATIVE_TERMS
from hibyloader.models import Candidate, TrackInfo

TRACK = TrackInfo("sid", "Takedown", ["HUNTR/X", "EJAE"], 182016, 1)

def c(title, uploader, dur):
    return Candidate(url="u", title=title, uploader=uploader, duration=dur)

def test_topic_channel_exact_wins_auto():
    cands = [c("Takedown", "HUNTR/X - Topic", 182), c("Takedown (Lyrics)", "RandomLyrics", 182)]
    r = decide(TRACK, cands, label="Republic Records")
    assert r.decision == "auto" and r.candidates[0].uploader == "HUNTR/X - Topic"

def test_label_channel_beats_lyric_video():       # AT-4.e Takedown regression
    cands = [c("Takedown (Color Coded Lyrics)", "Jaeguchi", 179),
             c("Takedown KPop Demon Hunters", "Republic Records", 181)]
    r = decide(TRACK, cands, label="Republic Records")
    assert r.candidates[0].uploader == "Republic Records"

def test_near_tie_asks():                          # margin rule TR-5.4
    cands = [c("Takedown (Lyrics)", "ChannelA", 182), c("Takedown (Lyrics)", "ChannelB", 182)]
    assert decide(TRACK, cands, label=None).decision == "ask"

def test_no_candidates_none():
    assert decide(TRACK, [], label=None).decision == "none"

def test_all_garbage_none():
    cands = [c("Takedown 10 hour loop", "Loops", 36000)]
    assert decide(TRACK, cands, label=None).decision == "none"

def test_karaoke_penalized():
    good, bad = c("Takedown", "X", 182), c("Takedown karaoke", "X", 182)
    assert score(bad, TRACK, None) < score(good, TRACK, None)

def test_duration_bands():
    assert score(c("Takedown", "X", 182), TRACK, None) > score(c("Takedown", "X", 188), TRACK, None) \
           > score(c("Takedown", "X", 200), TRACK, None) > score(c("Takedown", "X", 300), TRACK, None)
```

- [ ] Step 2: FAIL → implement:

```python
# app/hibyloader/matcher.py
"""Score YouTube candidates against a Spotify track and decide
auto / ask / none (TR-5.3, TR-5.4)."""
from __future__ import annotations
from .models import Candidate, MatchResult, TrackInfo
from .norm import normalize, similarity

AUTO_MIN = 25   # best must reach this ...
MARGIN = 8      # ... and lead runner-up by this to skip the user (TR-5.4)
ASK_MIN = 5     # below this even the best is junk -> none

NEGATIVE_TERMS = [
    ("karaoke", -25), ("cover by", -20), ("instrumental cover", -15),
    ("tutorial", -25), ("lesson", -20), ("8 bit", -20), ("8-bit", -20),
    ("chipmunk", -20), ("1 hour", -25), ("10 hour", -25), ("nightcore", -25),
    ("slowed", -15), ("sped up", -15), ("remix by", -10), ("reaction", -20),
    ("sing-along", -15), ("sing along", -15), ("music box", -20),
    ("lullaby version", -15), ("live at", -10),
]

def score(cand: Candidate, track: TrackInfo, label: str | None) -> int:
    s = 0
    up = (cand.uploader or "").lower()
    n_up = normalize(cand.uploader or "")
    if up.endswith(" - topic"):
        s += 25
    if any(normalize(a) and normalize(a) in n_up for a in track.artists):
        s += 20
    if label and normalize(label) in n_up:
        s += 20
    if "official" in up:
        s += 5

    nt, nw = normalize(cand.title), normalize(track.title)
    if nt == nw:
        s += 15
    elif nw and (nw in nt or nt in nw):
        s += 8
    else:
        s += round(similarity(cand.title, track.title) * 10)

    want = round(track.duration_ms / 1000)
    if cand.duration and want:
        diff = abs(cand.duration - want)
        s += 15 if diff <= 3 else 8 if diff <= 8 else 2 if diff <= 20 else -10

    low = f"{up} | {(cand.title or '').lower()}"
    for term, pen in NEGATIVE_TERMS:
        if term in low:
            s += pen
    return s

def decide(track: TrackInfo, cands: list[Candidate], label: str | None) -> MatchResult:
    for cand in cands:
        cand.score = score(cand, track, label)
    ranked = sorted(cands, key=lambda c: -c.score)
    if not ranked or ranked[0].score < ASK_MIN:
        return MatchResult(decision="none", candidates=ranked)
    if ranked[0].score >= AUTO_MIN and (len(ranked) == 1 or ranked[0].score - ranked[1].score >= MARGIN):
        return MatchResult(decision="auto", candidates=ranked)
    return MatchResult(decision="ask", candidates=ranked)
```

- [ ] Step 3: PASS → commit `feat: matcher scoring with margin rule`.

## Phase B — library, media, jobs

### Task 9: `library` — card scan + dupe verdicts (FR-1.4, FR-6)

**Files:** Create `app/hibyloader/library.py`, `app/tests/test_library.py`

- [ ] Step 1: tests build a fake card in `tmp_path` (no mutagen needed for filename-only entries; tag-read path covered in Task 11 with the fixture m4a):

```python
# app/tests/test_library.py
from pathlib import Path
from hibyloader.library import LibraryIndex, scan
from hibyloader.models import TrackInfo

def make_card(tmp_path: Path) -> Path:
    d = tmp_path / "Music" / "HUNTR_X" / "KPop Demon Hunters"
    d.mkdir(parents=True)
    (d / "01 - Golden.m4a").write_bytes(b"\x00" * 2048)
    r = tmp_path / "Music" / "Raffi" / "Baby Beluga"
    r.mkdir(parents=True)
    (r / "03 - Baby Beluga.m4a").write_bytes(b"\x00" * 2048)
    return tmp_path

def test_scan_counts(tmp_path):
    idx = scan(make_card(tmp_path))
    assert idx.stats() == {"artists": 2, "albums": 2, "tracks": 2}

def test_dupe_certain(tmp_path):
    idx = scan(make_card(tmp_path))
    t = TrackInfo("x", "Golden (from KPop Demon Hunters)", ["HUNTR/X"], 194000, 1)
    v = idx.find_dupe(t)
    assert v.verdict == "certain" and "01 - Golden" in v.existing

def test_dupe_maybe_on_gray_similarity(tmp_path):
    idx = scan(make_card(tmp_path))
    t = TrackInfo("x", "Baby Beluga Reprise", ["Raffi"], 60000, 1)
    assert idx.find_dupe(t).verdict == "maybe"

def test_dupe_none_for_stranger(tmp_path):
    idx = scan(make_card(tmp_path))
    t = TrackInfo("x", "Fireflies", ["Owl City"], 228000, 1)
    assert idx.find_dupe(t).verdict == "none"

def test_artist_folder_reuse(tmp_path):          # FR-6.4 / AT-6.c
    idx = scan(make_card(tmp_path))
    assert idx.suggest_artist_folder("Raffi, Ken Whiteley") == "Raffi"
    assert idx.suggest_artist_folder("Owl City") is None
```

- [ ] Step 2: FAIL → implement:

```python
# app/hibyloader/library.py
"""Scan the card's Music tree into an index; duplicate verdicts (FR-6, TR-5.5).
Tags are authoritative when readable; filename `NN - Title` is the fallback."""
from __future__ import annotations
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Callable
from .norm import normalize, similarity
from .models import TrackInfo

ARTIST_GATE = 0.85
TITLE_CERTAIN = 0.92
TITLE_MAYBE = 0.80
DUR_TOL_S = 5

_FNAME = re.compile(r"^(?:\d+\s*-\s*)?(.+)$")

@dataclass
class Entry:
    artist_folder: str
    album_folder: str
    title: str
    duration_s: int      # 0 = unknown
    path: str

@dataclass
class DupeVerdict:
    verdict: str         # certain | maybe | none
    existing: str = ""   # relative path of the matched file

class LibraryIndex:
    def __init__(self, entries: list[Entry]):
        self.entries = entries

    def stats(self) -> dict:
        return {"artists": len({e.artist_folder for e in self.entries}),
                "albums": len({(e.artist_folder, e.album_folder) for e in self.entries}),
                "tracks": len(self.entries)}

    def find_dupe(self, t: TrackInfo) -> DupeVerdict:
        best, best_sim = None, 0.0
        for e in self.entries:
            if not any(similarity(a, e.artist_folder) >= ARTIST_GATE for a in t.artists):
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

def scan(root: Path, progress_cb: Callable[[int], None] | None = None) -> LibraryIndex:
    """root = card root or any folder containing Music\\."""
    music = root / "Music" if (root / "Music").is_dir() else root
    entries: list[Entry] = []
    for i, f in enumerate(sorted(music.glob("*/*/*.m4a"))):
        title, dur = _read_tags(f)
        entries.append(Entry(f.parent.parent.name, f.parent.name, title, dur,
                             str(f.relative_to(music))))
        if progress_cb and i % 25 == 0:
            progress_cb(i)
    return LibraryIndex(entries)

def _read_tags(f: Path) -> tuple[str, int]:
    try:
        from mutagen.mp4 import MP4
        m = MP4(f)
        title = (m.tags.get("\xa9nam") or [""])[0] if m.tags else ""
        dur = int(m.info.length) if m.info else 0
        if title:
            return title, dur
    except Exception:
        pass
    return _FNAME.match(f.stem).group(1), 0
```

- [ ] Step 3: PASS → commit `feat: library index + dupe verdicts`.

### Task 10: `art` — cover prep (FR-5.3)

**Files:** Create `app/hibyloader/art.py`, `app/tests/test_art.py`; fixture `big.jpg` generated in-test.

- [ ] Step 1: tests:

```python
# app/tests/test_art.py
import io
import pytest
from PIL import Image
from hibyloader.art import prepare_cover, ArtError

def jpeg_bytes(w, h, quality=95):
    buf = io.BytesIO()
    Image.new("RGB", (w, h), (200, 30, 90)).save(buf, "JPEG", quality=quality)
    return buf.getvalue()

def test_resizes_to_spec():
    out = prepare_cover(jpeg_bytes(1200, 1200))
    img = Image.open(io.BytesIO(out))
    assert max(img.size) <= 500 and len(out) < 150_000 and img.format == "JPEG"

def test_small_image_kept_small():
    out = prepare_cover(jpeg_bytes(300, 300))
    assert max(Image.open(io.BytesIO(out)).size) <= 300

def test_non_image_raises():
    with pytest.raises(ArtError):
        prepare_cover(b"not an image")
```

- [ ] Step 2: FAIL → implement:

```python
# app/hibyloader/art.py
"""Cover art to HiBy spec: <=500 px, <150 KB JPEG (FR-5.3)."""
import io
from PIL import Image, UnidentifiedImageError

MAX_PX = 500
MAX_BYTES = 150_000

class ArtError(RuntimeError):
    pass

def prepare_cover(data: bytes) -> bytes:
    try:
        img = Image.open(io.BytesIO(data)).convert("RGB")
    except (UnidentifiedImageError, OSError) as e:
        raise ArtError(f"not a decodable image: {e}") from e
    img.thumbnail((MAX_PX, MAX_PX))
    for quality in (90, 80, 70, 60, 50):
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=quality)
        if buf.tell() < MAX_BYTES:
            return buf.getvalue()
    raise ArtError("could not compress under 150 KB")

def fetch_cover(url: str, timeout: int = 30) -> bytes:
    import requests
    r = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=timeout)
    r.raise_for_status()
    return prepare_cover(r.content)
```

- [ ] Step 3: PASS → commit `feat: art module`.

### Task 11: `tagger` + tone fixture (FR-5.2)

**Files:** Create `app/hibyloader/tagger.py`, `app/tests/test_tagger.py`, fixture `app/tests/fixtures/tone.m4a`

- [ ] Step 1: generate the 1-second fixture once (uses the winget ffmpeg already on PATH; committed so tests stay offline):
  `ffmpeg -f lavfi -i "sine=frequency=440:duration=1" -c:a aac tests\fixtures\tone.m4a`
- [ ] Step 2: tests:

```python
# app/tests/test_tagger.py
import io
import shutil
from pathlib import Path
from PIL import Image
from mutagen.mp4 import MP4
from hibyloader.tagger import write_tags
from hibyloader.models import TrackInfo

FIX = Path(__file__).parent / "fixtures" / "tone.m4a"

def cover():
    buf = io.BytesIO()
    Image.new("RGB", (10, 10)).save(buf, "JPEG")
    return buf.getvalue()

def test_write_and_reread(tmp_path):
    f = tmp_path / "t.m4a"
    shutil.copy(FIX, f)
    t = TrackInfo("sid", "Takedown", ["HUNTR/X", "EJAE"], 182016, 2)
    write_tags(f, t, album="KPop Demon Hunters", album_artist="Various Artists",
               year=2025, genre="soundtrack", track_total=2, cover_jpeg=cover())
    m = MP4(f)
    assert m["\xa9nam"] == ["Takedown"]
    assert m["\xa9ART"] == ["HUNTR/X, EJAE"]
    assert m["aART"] == ["Various Artists"]
    assert m["\xa9alb"] == ["KPop Demon Hunters"]
    assert m["\xa9day"] == ["2025"]
    assert m["trkn"] == [(2, 2)]
    assert m["\xa9gen"] == ["soundtrack"]
    assert len(m["covr"]) == 1
```

- [ ] Step 3: FAIL → implement:

```python
# app/hibyloader/tagger.py
"""MP4 tag writing per library convention (FR-5.2)."""
from pathlib import Path
from mutagen.mp4 import MP4, MP4Cover
from .models import TrackInfo

def write_tags(path: Path, track: TrackInfo, *, album: str, album_artist: str,
               year: int | None, genre: str, track_total: int,
               cover_jpeg: bytes | None) -> None:
    m = MP4(path)
    m.clear()
    m["\xa9nam"] = [track.title]
    m["\xa9ART"] = [", ".join(track.artists)]
    m["aART"] = [album_artist]
    m["\xa9alb"] = [album]
    if year:
        m["\xa9day"] = [str(year)]
    m["trkn"] = [(track.number, track_total)]
    m["\xa9gen"] = [genre]
    if cover_jpeg:
        m["covr"] = [MP4Cover(cover_jpeg, imageformat=MP4Cover.FORMAT_JPEG)]
    m.save()
```

- [ ] Step 4: PASS → commit `feat: tagger + tone fixture`.

### Task 12: `lyrics` — lrclib client (FR-5.4)

**Files:** Create `app/hibyloader/lyrics.py`, `app/tests/test_lyrics.py`

- [ ] Step 1: tests with an injected fake HTTP getter (module takes `get=` callable for testability):

```python
# app/tests/test_lyrics.py
from hibyloader.lyrics import fetch

SYNCED = {"syncedLyrics": "[00:01.00] hi", "plainLyrics": "hi"}
PLAIN = {"syncedLyrics": None, "plainLyrics": "words"}

def test_exact_hit_synced():
    kind, text = fetch("A", "T", "Alb", 180, get=lambda path, params: SYNCED)
    assert kind == "synced" and text.startswith("[00:01.00]")

def test_search_fallback_prefers_synced():
    def get(path, params):
        return None if path == "/api/get" else [PLAIN, SYNCED]
    kind, _ = fetch("A", "T", "Alb", 180, get=get)
    assert kind == "synced"

def test_none_found():
    assert fetch("A", "T", "Alb", 180, get=lambda *a: None) == (None, None)

def test_plain_fallback():
    def get(path, params):
        return None if path == "/api/get" else [PLAIN]
    assert fetch("A", "T", "Alb", 180, get=get)[0] == "plain"
```

- [ ] Step 2: FAIL → implement:

```python
# app/hibyloader/lyrics.py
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
```

- [ ] Step 3: PASS → commit `feat: lyrics client`.

### Task 13: `appconfig` — portable config (FR-1.2, FR-8.4, TR-2.4)

**Files:** Create `app/hibyloader/appconfig.py`, `app/tests/test_appconfig.py`

- [ ] Step 1: tests:

```python
# app/tests/test_appconfig.py
from hibyloader.appconfig import Config

def test_round_trip(tmp_path):
    c = Config(data_dir=tmp_path)
    c.card_root = "E:\\"
    c.save()
    c2 = Config(data_dir=tmp_path)
    assert c2.card_root == "E:\\"

def test_missing_file_defaults(tmp_path):
    assert Config(data_dir=tmp_path).card_root is None

def test_corrupt_file_defaults(tmp_path):
    (tmp_path / "config.json").write_text("{nope", encoding="utf-8")
    assert Config(data_dir=tmp_path).card_root is None
```

- [ ] Step 2: FAIL → implement:

```python
# app/hibyloader/appconfig.py
"""Portable app state under data\\ next to the exe (TR-2.4). Falls back to
%TEMP% when the app folder is read-only (run-from-CD case)."""
from __future__ import annotations
import json
import os
import sys
import tempfile
from pathlib import Path

def default_data_dir() -> Path:
    base = Path(sys.executable).parent if getattr(sys, "frozen", False) \
        else Path(__file__).resolve().parent.parent
    d = base / "data"
    try:
        d.mkdir(exist_ok=True)
        (d / ".w").write_text("", encoding="utf-8")
        (d / ".w").unlink()
        return d
    except OSError:
        d = Path(tempfile.gettempdir()) / "HibyLoader" / "data"
        d.mkdir(parents=True, exist_ok=True)
        return d

class Config:
    def __init__(self, data_dir: Path | None = None):
        self.data_dir = Path(data_dir) if data_dir else default_data_dir()
        self.card_root: str | None = None
        self._load()

    @property
    def path(self) -> Path:
        return self.data_dir / "config.json"

    def _load(self) -> None:
        try:
            d = json.loads(self.path.read_text(encoding="utf-8"))
            self.card_root = d.get("card_root")
        except (OSError, json.JSONDecodeError):
            pass

    def save(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"card_root": self.card_root}, indent=2), encoding="utf-8")
        os.replace(tmp, self.path)
```

- [ ] Step 3: PASS → commit `feat: portable appconfig`.

### Task 14: `jobs` — runner, copy+verify, persistence (FR-5.5/5.7, FR-7, TR-6)

**Files:** Create `app/hibyloader/jobs.py`, `app/tests/test_jobs.py`

The runner is written against **injected callables** (search/download/lyrics/art) so tests run offline with fakes; Task 15 plugs in the real ones.

- [ ] Step 1: tests (core paths — happy, ask-park/answer, skip, fail, cancel, copy-verify):

```python
# app/tests/test_jobs.py
import hashlib
import threading
from pathlib import Path
from hibyloader.jobs import JobRunner, JobPlan, PlanTrack, copy_verify
from hibyloader.models import Candidate, MatchResult, TrackInfo

def fake_env(tmp_path, decision="auto"):
    """Returns (plan, deps dict, events list, card dir)."""
    card = tmp_path / "card"; (card / "Music").mkdir(parents=True)
    staging = tmp_path / "staging"; staging.mkdir()
    events = []
    t = TrackInfo("sid1", "Song", ["Artist"], 60000, 1)
    plan = JobPlan(artist_folder="Artist", album_folder="Album", album_artist="Artist",
                   year=2025, genre="pop", art_url=None,
                   tracks=[PlanTrack(track=t)])
    cand = Candidate("http://yt/x", "Song", "Artist - Topic", 60, 40)
    deps = dict(
        search=lambda track, label: MatchResult(decision, [cand]),
        download=lambda url, dest, progress: dest.write_bytes(b"AUDIO" * 100) or dest,
        write_tags=lambda path, track, **kw: None,
        fetch_art=lambda url: None,
        fetch_lyrics=lambda a, t, alb, d: ("synced", "[00:01.00] la"),
        card_root=card, staging=staging,
        events=lambda name, payload: events.append((name, payload)),
    )
    return plan, deps, events, card

def run(plan, deps):
    r = JobRunner(plan, **deps)
    r.run()          # synchronous convenience; GUI runs it on a thread
    return r

def test_happy_path_places_files(tmp_path):
    plan, deps, events, card = fake_env(tmp_path)
    r = run(plan, deps)
    dst = card / "Music" / "Artist" / "Album" / "01 - Song.m4a"
    lrc = dst.with_suffix(".lrc")
    assert dst.exists() and lrc.read_text(encoding="utf-8").startswith("[00:01")
    assert r.summary()["done"] == 1
    assert not list(deps["staging"].iterdir())        # staging cleaned

def test_ask_parks_then_answer_completes(tmp_path):
    plan, deps, events, card = fake_env(tmp_path, decision="ask")
    r = JobRunner(plan, **deps)
    th = threading.Thread(target=r.run); th.start()
    r.wait_parked(timeout=5)                          # needs_pick emitted
    assert any(n == "needs_pick" for n, _ in events)
    r.answer("sid1", "http://yt/x")                   # user picks
    th.join(timeout=10)
    assert r.summary()["done"] == 1

def test_answer_skip(tmp_path):
    plan, deps, events, card = fake_env(tmp_path, decision="ask")
    r = JobRunner(plan, **deps)
    th = threading.Thread(target=r.run); th.start()
    r.wait_parked(timeout=5)
    r.answer("sid1", None)                            # skip
    th.join(timeout=10)
    assert r.summary()["skipped"] == 1

def test_download_failure_marks_failed(tmp_path):
    plan, deps, events, card = fake_env(tmp_path)
    def boom(url, dest, progress):
        raise RuntimeError("403 x3")
    deps["download"] = boom
    assert run(plan, deps).summary()["failed"] == 1   # job survives (FR-7)

def test_copy_verify_atomic(tmp_path):
    src = tmp_path / "s.bin"; src.write_bytes(b"DATA" * 1000)
    dst = tmp_path / "card" / "f.bin"; dst.parent.mkdir()
    copy_verify(src, dst)
    assert dst.exists() and not dst.with_suffix(".bin.part").exists()
    assert hashlib.sha1(dst.read_bytes()).hexdigest() == hashlib.sha1(src.read_bytes()).hexdigest()

def test_cancel_leaves_no_partials(tmp_path):
    plan, deps, events, card = fake_env(tmp_path)
    r = JobRunner(plan, **deps)
    r.cancel()
    r.run()
    assert r.summary()["done"] == 0
    assert not list((card / "Music").rglob("*.part"))
```

- [ ] Step 2: FAIL → implement:

```python
# app/hibyloader/jobs.py
"""Job runner: per-track pipeline with parked 'ask' queue, staging->card
copy+verify, cancellation, persistence-free v1 core (resume = dedupe re-scan,
FR-7.2). All I/O deps injected for testability (TR-6)."""
from __future__ import annotations
import hashlib
import shutil
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable
from .fsnames import fs_safe
from .models import TrackInfo

MAX_WORKERS = 3
MAX_DOWNLOADS = 2

@dataclass
class PlanTrack:
    track: TrackInfo
    status: str = "waiting"   # waiting|searching|needs_pick|downloading|tagging|lyrics|copying|done|failed|skipped
    note: str = ""

@dataclass
class JobPlan:
    artist_folder: str
    album_folder: str
    album_artist: str
    year: int | None
    genre: str
    art_url: str | None
    tracks: list[PlanTrack] = field(default_factory=list)
    label: str | None = None

def copy_verify(src: Path, dst: Path) -> None:
    """Copy to <dst>.part, sha1-verify, rename (FR-5.5, TR-6.4)."""
    part = dst.with_name(dst.name + ".part")
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, part)
    if _sha1(part) != _sha1(src):
        part.unlink(missing_ok=True)
        raise IOError(f"verify failed copying {src.name} to card")
    part.replace(dst)

def _sha1(p: Path) -> str:
    h = hashlib.sha1()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()

class JobRunner:
    def __init__(self, plan: JobPlan, *, search, download, write_tags, fetch_art,
                 fetch_lyrics, card_root: Path, staging: Path,
                 events: Callable[[str, dict], None]):
        self.plan, self.search, self.download = plan, search, download
        self.write_tags, self.fetch_art, self.fetch_lyrics = write_tags, fetch_art, fetch_lyrics
        self.card_root, self.staging, self.events = Path(card_root), Path(staging), events
        self._cancel = threading.Event()
        self._dl_sem = threading.Semaphore(MAX_DOWNLOADS)
        self._answers: dict[str, str | None] = {}
        self._parked = threading.Event()
        self._answer_cv = threading.Condition()
        self._cover: bytes | None = None

    # -- public control surface (called from GUI thread) --
    def cancel(self) -> None:
        self._cancel.set()
        with self._answer_cv:
            self._answer_cv.notify_all()

    def answer(self, spotify_id: str, url_or_none: str | None) -> None:
        with self._answer_cv:
            self._answers[spotify_id] = url_or_none
            self._answer_cv.notify_all()

    def wait_parked(self, timeout: float) -> bool:
        return self._parked.wait(timeout)

    def summary(self) -> dict:
        out = {"done": 0, "failed": 0, "skipped": 0, "needs_pick": 0}
        for pt in self.plan.tracks:
            key = pt.status if pt.status in out else None
            if key:
                out[key] += 1
        return out

    # -- execution --
    def run(self) -> None:
        if self.plan.art_url and not self._cancel.is_set():
            try:
                self._cover = self.fetch_art(self.plan.art_url)
            except Exception:
                self._cover = None
        with ThreadPoolExecutor(max_workers=MAX_WORKERS) as ex:
            list(ex.map(self._run_track, self.plan.tracks))
        self._write_album_cover()
        self.events("job_done", self.summary())

    def _set(self, pt: PlanTrack, status: str, note: str = "") -> None:
        pt.status, pt.note = status, note
        self.events("job_progress", {"sid": pt.track.spotify_id, "status": status, "note": note})

    def _run_track(self, pt: PlanTrack) -> None:
        try:
            self._pipeline(pt)
        except Exception as e:                     # worker boundary (TR-7)
            self._set(pt, "failed", str(e)[:200])

    def _pipeline(self, pt: PlanTrack) -> None:
        if self._cancel.is_set():
            return self._set(pt, "skipped", "cancelled")
        self._set(pt, "searching")
        result = self.search(pt.track, self.plan.label)
        if result.decision == "none":
            return self._set(pt, "failed", "no usable YouTube results")
        url = result.candidates[0].url
        if result.decision == "ask":
            self._set(pt, "needs_pick")
            self.events("needs_pick", {"sid": pt.track.spotify_id,
                                       "candidates": [vars(c) for c in result.candidates[:5]]})
            self._parked.set()
            url = self._await_answer(pt.track.spotify_id)
            if self._cancel.is_set():
                return self._set(pt, "skipped", "cancelled")
            if url is None:
                return self._set(pt, "skipped", "user skipped")
        if self._cancel.is_set():
            return self._set(pt, "skipped", "cancelled")

        stage = self.staging / f"{pt.track.spotify_id}.m4a"
        try:
            self._set(pt, "downloading")
            with self._dl_sem:
                self.download(url, stage, lambda pct: self.events(
                    "job_progress", {"sid": pt.track.spotify_id, "status": "downloading", "pct": pct}))
            self._set(pt, "tagging")
            total = len(self.plan.tracks)
            self.write_tags(stage, pt.track, album=self.plan.album_folder,
                            album_artist=self.plan.album_artist, year=self.plan.year,
                            genre=self.plan.genre, track_total=total, cover_jpeg=self._cover)
            self._set(pt, "lyrics")
            kind, text = self.fetch_lyrics(pt.track.artists[0], pt.track.title,
                                           self.plan.album_folder,
                                           round(pt.track.duration_ms / 1000))
            self._set(pt, "copying")
            dst = self._dest(pt)
            copy_verify(stage, dst)
            if text:
                dst.with_suffix(".lrc").write_text(text, encoding="utf-8")
            self._set(pt, "done", f"lyrics: {kind or 'none'}")
        finally:
            stage.unlink(missing_ok=True)

    def _await_answer(self, sid: str) -> str | None:
        with self._answer_cv:
            while sid not in self._answers and not self._cancel.is_set():
                self._answer_cv.wait(timeout=0.5)
            return self._answers.get(sid)

    def _dest(self, pt: PlanTrack) -> Path:
        return (self.card_root / "Music" / fs_safe(self.plan.artist_folder)
                / fs_safe(self.plan.album_folder)
                / f"{pt.track.number:02d} - {fs_safe(pt.track.title)}.m4a")

    def _write_album_cover(self) -> None:
        if self._cover and any(pt.status == "done" for pt in self.plan.tracks):
            d = (self.card_root / "Music" / fs_safe(self.plan.artist_folder)
                 / fs_safe(self.plan.album_folder))
            d.mkdir(parents=True, exist_ok=True)
            (d / "cover.jpg").write_bytes(self._cover)
```

- [ ] Step 3: PASS (this is the hardest task; iterate until all 7 tests green) → commit `feat: job runner with ask-queue and copy+verify`.

## Phase C — live edges, GUI, packaging

### Task 15: `downloader` — real yt-dlp search + download (FR-4.1, FR-5.1, FR-7.3)

**Files:** Create `app/hibyloader/downloader.py`, `app/tests/test_downloader.py` (unit: retry logic w/ fake runner), `app/tests/test_integration_live.py` (marked `live`)

- [ ] Step 1: unit tests for retry/backoff with injected clock+runner:

```python
# app/tests/test_downloader.py
import pytest
from hibyloader.downloader import with_retries

def test_retries_then_succeeds():
    calls = []
    def flaky():
        calls.append(1)
        if len(calls) < 3:
            raise IOError("HTTP Error 403")
        return "ok"
    assert with_retries(flaky, sleeps=[0, 0]) == "ok" and len(calls) == 3

def test_gives_up_after_budget():
    def always():
        raise IOError("HTTP Error 403")
    with pytest.raises(IOError):
        with_retries(always, sleeps=[0, 0])

def test_non_transient_raises_immediately():
    calls = []
    def bad():
        calls.append(1)
        raise ValueError("bad url")
    with pytest.raises(ValueError):
        with_retries(bad, sleeps=[0, 0])
    assert len(calls) == 1
```

- [ ] Step 2: FAIL → implement:

```python
# app/hibyloader/downloader.py
"""yt-dlp as a library: search top-5 and download m4a with SponsorBlock,
bounded retries on transient errors (FR-7.3, TR-2.2)."""
from __future__ import annotations
import time
from pathlib import Path
from typing import Callable
from .models import Candidate, MatchResult, TrackInfo
from . import matcher

RETRY_SLEEPS = [5, 15, 45]
TRANSIENT = ("403", "429", "timed out", "temporary", "connection")

def with_retries(fn: Callable, sleeps: list[int] = RETRY_SLEEPS):
    last = None
    for i, pause in enumerate([0] + list(sleeps)):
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
    import sys
    base = Path(sys.executable).parent if getattr(sys, "frozen", False) \
        else Path(__file__).resolve().parent.parent
    tools = base / "tools"
    return str(tools) if (tools / "ffmpeg.exe").exists() else None

def search(track: TrackInfo, label: str | None, n: int = 5) -> MatchResult:
    import yt_dlp
    q = f"{track.artists[0]} {track.title}"
    opts = {"quiet": True, "no_warnings": True, "extract_flat": True,
            "match_filter": yt_dlp.utils.match_filter_func("duration < 1200")}
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = with_retries(lambda: ydl.extract_info(f"ytsearch{n}:{q}", download=False))
    cands = [Candidate(url=e.get("url") or f"https://www.youtube.com/watch?v={e['id']}",
                       title=e.get("title") or "", uploader=e.get("uploader") or e.get("channel") or "",
                       duration=int(e.get("duration") or 0))
             for e in (info.get("entries") or [])]
    return matcher.decide(track, cands, label)

def download(url: str, dest: Path, progress: Callable[[float], None]) -> Path:
    import yt_dlp
    def hook(d):
        if d.get("status") == "downloading" and d.get("total_bytes"):
            progress(100.0 * d.get("downloaded_bytes", 0) / d["total_bytes"])
    opts = {
        "format": "bestaudio[ext=m4a]/bestaudio",
        "outtmpl": str(dest.with_suffix("")) + ".%(ext)s",
        "quiet": True, "no_warnings": True, "noplaylist": True,
        "progress_hooks": [hook],
        "postprocessors": [
            {"key": "SponsorBlock", "categories": ["sponsor", "selfpromo", "interaction",
                                                   "intro", "outro", "music_offtopic", "preview"]},
            {"key": "ModifyChapters", "remove_sponsor_segments": ["sponsor", "selfpromo",
                "interaction", "intro", "outro", "music_offtopic", "preview"]},
            {"key": "FFmpegExtractAudio", "preferredcodec": "m4a", "preferredquality": "0"},
        ],
    }
    if _ffmpeg_dir():
        opts["ffmpeg_location"] = _ffmpeg_dir()
    def go():
        with yt_dlp.YoutubeDL(opts) as ydl:
            ydl.download([url])
        if not dest.exists() or dest.stat().st_size < 100_000:
            raise IOError("download produced no usable file")
        return dest
    return with_retries(go)
```

- [ ] Step 3: unit tests PASS. Live smoke (`pytest -m live`, requires network; add `live` marker to pytest.ini `markers`):

```python
# app/tests/test_integration_live.py
import pytest
from pathlib import Path
from hibyloader.models import TrackInfo
from hibyloader import downloader, spotify, linkparser

pytestmark = pytest.mark.live

def test_scrape_contract_album():
    r = spotify.resolve(linkparser.parse("https://open.spotify.com/album/2IUydgYcN7LLZgsw5mTiJG"))
    assert len(r.tracks) == 16

def test_search_and_download_topic_track(tmp_path):
    t = TrackInfo("x", "Takedown", ["HUNTR/X"], 182016, 1)
    res = downloader.search(t, label="Republic Records")
    assert res.decision in ("auto", "ask") and res.candidates
    out = downloader.download(res.candidates[0].url, tmp_path / "t.m4a", lambda p: None)
    assert out.stat().st_size > 500_000
```

- [ ] Step 4: `python -m pytest tests -q -m "not live"` all green; run live once → green. Commit `feat: real downloader + live contract tests`.

### Task 16: `api` — js_api facade (TR-4)

**Files:** Create `app/hibyloader/api.py`, `app/tests/test_api.py`

- [ ] Step 1: tests (window injected as a fake; verifies threading + event emission + plan building incl. dupe flags FR-3.2):

```python
# app/tests/test_api.py
import json
import time
from pathlib import Path
from hibyloader.api import Api
from hibyloader.models import Resolved, TrackInfo

class FakeWindow:
    def __init__(self):
        self.calls = []
    def evaluate_js(self, code):
        self.calls.append(code)

def make_api(tmp_path, resolver=None):
    (tmp_path / "Music").mkdir(parents=True, exist_ok=True)
    api = Api(data_dir=tmp_path / "data", resolver=resolver)
    api.set_window(FakeWindow())
    api.set_card(str(tmp_path))
    return api

def test_set_card_scans_and_persists(tmp_path):
    api = make_api(tmp_path)
    st = api.get_state()
    assert st["card"]["path"] == str(tmp_path)
    assert st["card"]["stats"]["tracks"] == 0

def test_resolve_link_returns_payload_with_dupes(tmp_path):
    res = Resolved(kind="album", name="A", year=2025, album_artist="X",
                   tracks=[TrackInfo("s1", "T1", ["X"], 60000, 1)])
    api = make_api(tmp_path, resolver=lambda ref: res)
    out = api.resolve_link("https://open.spotify.com/album/" + "1" * 22)
    assert out["payload"]["name"] == "A"
    assert out["payload"]["tracks"][0]["dupe"] == "none"

def test_resolve_bad_link_error(tmp_path):
    api = make_api(tmp_path)
    out = api.resolve_link("garbage")
    assert "error" in out
```

- [ ] Step 2: FAIL → implement:

```python
# app/hibyloader/api.py
"""pywebview js_api facade (TR-4). Owns app state: config, library index,
current job. GUI-thread-safe: long work runs on daemon threads and results
flow back via window.evaluate_js events."""
from __future__ import annotations
import json
import threading
from pathlib import Path
from typing import Callable
from . import art, downloader, library, lyrics, spotify, tagger
from .appconfig import Config
from .jobs import JobPlan, JobRunner, PlanTrack
from .linkparser import ParseError, parse
from .models import Resolved, TrackInfo

class Api:
    def __init__(self, data_dir: Path | None = None,
                 resolver: Callable | None = None):
        self.cfg = Config(data_dir)
        self.resolver = resolver or spotify.resolve
        self.window = None
        self.index: library.LibraryIndex | None = None
        self.runner: JobRunner | None = None
        self._last_resolved: Resolved | None = None
        if self.cfg.card_root and Path(self.cfg.card_root).exists():
            self._scan(self.cfg.card_root)

    # -- wiring --
    def set_window(self, window) -> None:
        self.window = window

    def _emit(self, name: str, payload: dict) -> None:
        if self.window:
            self.window.evaluate_js(
                f"window.dispatchEvent(new CustomEvent('py:{name}', "
                f"{{detail: {json.dumps(payload)}}}))")

    # -- js_api surface --
    def pick_card_folder(self) -> dict:
        import webview
        sel = self.window.create_file_dialog(webview.FOLDER_DIALOG)
        if not sel:
            return {"cancelled": True}
        return self.set_card(sel[0])

    def set_card(self, path: str) -> dict:
        p = Path(path)
        try:
            (p / "Music").mkdir(exist_ok=True)
            probe = p / "Music" / ".hlwrite"
            probe.write_text("", encoding="utf-8"); probe.unlink()
        except OSError as e:
            return {"error": f"Folder is not writable: {e}"}
        self.cfg.card_root = str(p)
        self.cfg.save()
        self._scan(str(p))
        return self.get_state()

    def _scan(self, root: str) -> None:
        self.index = library.scan(Path(root),
                                  progress_cb=lambda n: self._emit("scan_progress", {"n": n}))

    def get_state(self) -> dict:
        import shutil as _sh
        card = None
        if self.cfg.card_root:
            free = None
            try:
                free = _sh.disk_usage(self.cfg.card_root).free
            except OSError:
                pass
            card = {"path": self.cfg.card_root, "free": free,
                    "stats": self.index.stats() if self.index else None}
        from . import __version__
        return {"card": card, "version": __version__}

    def resolve_link(self, text: str) -> dict:
        try:
            ref = parse(text)
        except ParseError as e:
            return {"error": str(e), "retryable": False}
        try:
            res = self.resolver(ref)
        except Exception as e:
            return {"error": f"Could not load from Spotify: {e}", "retryable": True}
        self._last_resolved = res
        payload = res.to_dict()
        for td, ti in zip(payload["tracks"], res.tracks):
            v = self.index.find_dupe(ti) if self.index else None
            td["dupe"] = v.verdict if v else "none"
            td["dupe_of"] = v.existing if v else ""
        if res.kind != "artist" and self.index and payload["tracks"]:
            artist_guess = res.album_artist or (res.tracks[0].artists[0] if res.tracks[0].artists else "")
            suggestion = self.index.suggest_artist_folder(artist_guess)
            payload["suggested_artist_folder"] = suggestion or artist_guess
        return {"kind": res.kind, "payload": payload}

    def expand_release(self, album_id: str) -> dict:
        from .models import LinkRef
        return self.resolve_link(f"https://open.spotify.com/album/{album_id}")

    def start_job(self, plan: dict) -> dict:
        tracks = [PlanTrack(track=TrackInfo(**t)) for t in plan["tracks"]]
        jp = JobPlan(artist_folder=plan["artist_folder"], album_folder=plan["album_folder"],
                     album_artist=plan.get("album_artist") or plan["artist_folder"],
                     year=plan.get("year"), genre=plan.get("genre", ""),
                     art_url=plan.get("art_url"), label=plan.get("label"), tracks=tracks)
        staging = self.cfg.data_dir / "staging"
        staging.mkdir(exist_ok=True)
        self.runner = JobRunner(
            jp, search=downloader.search, download=downloader.download,
            write_tags=tagger.write_tags, fetch_art=art.fetch_cover,
            fetch_lyrics=lyrics.fetch, card_root=Path(self.cfg.card_root),
            staging=staging, events=self._emit)
        threading.Thread(target=self.runner.run, daemon=True).start()
        return {"ok": True}

    def choose_candidate(self, sid: str, url_or_empty: str) -> dict:
        if self.runner:
            self.runner.answer(sid, url_or_empty or None)
        return {"ok": True}

    def cancel_job(self) -> dict:
        if self.runner:
            self.runner.cancel()
        return {"ok": True}

    def open_external(self, url: str) -> dict:
        import webbrowser
        if url.startswith("https://"):
            webbrowser.open(url)
        return {"ok": True}
```

- [ ] Step 3: PASS → commit `feat: js_api facade`.

### Task 17: UI — `ui/index.html`, `ui/app.css`, `ui/app.js` + `main.py` (FR-1/2/3, FR-5.7)

Single page, four views toggled by JS: **Setup** (card picker + stats), **Paste** (link box), **Review** (art, editable folder fields, path preview, track checkboxes with dupe flags, truncation warning), **Job** (per-track status rows, needs-pick cards with candidate buttons + custom-URL box + skip, cancel button, summary). Listens for `py:job_progress`, `py:needs_pick`, `py:job_done`, `py:toast`. ~300 lines total; keep it dependency-free vanilla JS. Function over polish for 0.1.0.

- [ ] Step 1: write the three `ui/` files implementing exactly the views/events above and `app/main.py`:

```python
# app/main.py
"""HiBy Loader entry point."""
import sys
from pathlib import Path
import webview
from hibyloader.api import Api

def ui_dir() -> Path:
    base = Path(sys.executable).parent if getattr(sys, "frozen", False) \
        else Path(__file__).resolve().parent
    return base / "ui"

def selfcheck() -> str | None:
    import subprocess
    base = Path(sys.executable).parent if getattr(sys, "frozen", False) \
        else Path(__file__).resolve().parent
    ff = base / "tools" / "ffmpeg.exe"
    if ff.exists():
        try:
            subprocess.run([str(ff), "-version"], capture_output=True, timeout=10, check=True)
        except Exception as e:
            return f"Bundled ffmpeg failed to run: {e}"
    return None   # dev machines use PATH ffmpeg; packaged builds carry tools\

def main():
    err = selfcheck()
    api = Api()
    window = webview.create_window(
        "HiBy Loader", url=str(ui_dir() / "index.html"), js_api=api,
        width=1000, height=760, min_size=(800, 600))
    api.set_window(window)
    if err:
        window.events.loaded += lambda: api._emit("toast", {"error": err})
    webview.start()

if __name__ == "__main__":
    main()
```

UI contract (app.js must implement — this is the reviewable spec for the file):
- On load: `pywebview.api.get_state()` → card set? show Paste view : Setup view.
- Setup: button → `pick_card_folder()` → render stats/free space; errors inline.
- Paste: textarea + Load button → `resolve_link(text)`; on `{error}` show message (+Retry if retryable); artist payload renders release grid (name/year/art, click → `expand_release(id)`); album/playlist payload → Review.
- Review: header (art img, editable `artist_folder` prefilled from `suggested_artist_folder`, editable `album_folder` prefilled name, year); path preview line recomputed on input using JS mirror of fs_safe regex `[\\/:*?"<>|]` → `_`; track rows: checkbox (checked unless `dupe=="certain"`), number, title, artists, mm:ss, dupe note when `dupe!="none"`; truncation warning banner when `truncated`; Confirm → `start_job({...})` → Job view.
- Job: rows update on `py:job_progress` (status + % during download); `py:needs_pick` renders candidate cards (title, uploader, duration ±delta, score, Open button → `open_external`, Choose button → `choose_candidate(sid, url)`), plus custom-URL input and Skip (`choose_candidate(sid, "")`); Cancel button → `cancel_job()`; `py:job_done` shows summary counts + lyrics notes.

- [ ] Step 2: manual smoke `python main.py` on the dev machine against a temp folder standing in for the card: pick folder → paste the KPop Demon Hunters album link → review shows Golden/Takedown flagged as dupes (card copy) → confirm 1 cheap track → job completes; screenshot-check each view.
- [ ] Step 3: Commit `feat: pywebview UI + entry point`.

### Task 18: Packaging — PyInstaller onedir + build script (FR-8, TR-2)

**Files:** Create `app/HibyLoader.spec`, `app/build.ps1`; Modify `README.md` (release how-to)

- [ ] Step 1: spec:

```python
# app/HibyLoader.spec
# PyInstaller onedir bundle (TR-2.1). Build via build.ps1, not directly.
a = Analysis(["main.py"], pathex=["."],
             datas=[("ui", "ui")],
             hiddenimports=["hibyloader"])
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, name="HibyLoader", console=False, icon=None)
coll = COLLECT(exe, a.binaries, a.datas, name="HibyLoader")
```

- [ ] Step 2: build script:

```powershell
# app/build.ps1 — build the portable zip. Run from app\.
$ErrorActionPreference = "Stop"
$version = (Select-String -Path "hibyloader\__init__.py" -Pattern '__version__ = "(.+)"').Matches.Groups[1].Value
Write-Host "Building HibyLoader v$version"
python -m pytest tests -q -m "not live"; if ($LASTEXITCODE -ne 0) { throw "tests failed" }
pip install pyinstaller | Out-Null
pyinstaller HibyLoader.spec --noconfirm
# bundle ffmpeg from the winget install (or set $env:FFMPEG_DIR)
$ff = (Get-Command ffmpeg).Source; $fp = (Get-Command ffprobe).Source
New-Item -ItemType Directory -Force "dist\HibyLoader\tools" | Out-Null
Copy-Item $ff, $fp "dist\HibyLoader\tools\"
# git tag must match __version__ for release builds (README Versioning)
$tag = git describe --tags --exact-match 2>$null
if ($tag -and ($tag -ne "v$version")) { throw "tag $tag != v$version" }
Compress-Archive -Path "dist\HibyLoader\*" -DestinationPath "dist\HibyLoader-v$version-win64.zip" -Force
Write-Host "dist\HibyLoader-v$version-win64.zip ready"
```

- [ ] Step 3: run `.\build.ps1` → zip produced; unzip to a fresh folder **outside** the repo; run `HibyLoader.exe`; complete a 1-track job against a temp card folder.
- [ ] Step 4: Commit `chore: packaging (PyInstaller onedir + build.ps1)`.

### Task 19: Release v0.1.0

- [ ] Step 1: full suite `python -m pytest tests -q` (incl. `-m live` once) → green; update `CHANGELOG.md` (`## [0.1.0] - <date>` section listing the app).
- [ ] Step 2: `git tag v0.1.0 && git push --tags`; rebuild via `build.ps1` (tag check passes); `gh release create v0.1.0 dist\HibyLoader-v0.1.0-win64.zip --title "HiBy Loader 0.1.0" --notes-file <changelog excerpt>`.
- [ ] Step 3: AT-8.a clean-machine test is the v1.0.0 gate, not required for 0.1.0 — note results in the release notes either way.

---

## Self-review notes (done at plan time)

- **Spec coverage:** FR-1 (T13/16/17), FR-2 (T5/6/7/16/17), FR-3 (T16/17), FR-4 (T8/15/14), FR-5 (T10/11/12/14/15/3), FR-6 (T9/16), FR-7 (T14/15, logs deferred to a follow-up — v0.1 logs = stderr + job events; acceptable gap, note in CHANGELOG), FR-8 (T13/18). AT-8.c ProcMon audit and FR-7.4 file logs are consciously deferred past 0.1.0.
- **Types:** `TrackInfo`/`Resolved`/`Candidate`/`MatchResult` defined in T4 and used consistently in T7/8/9/14/15/16. `write_tags` signature identical in T11 and T14/16 call sites.
- **Placeholders:** UI file contents are specified by contract rather than full listing (only place where code isn't verbatim); acceptable because the executor writes it against the explicit event/API contract in T17 and verifies via the manual smoke in T17-Step 2.
