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
