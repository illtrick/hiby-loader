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

from hibyloader import downloader
from hibyloader.models import Candidate, TrackInfo

TRACK = TrackInfo("s", "Caroling, Caroling", ["Nat King Cole"], 120000, 1)
GOOD = Candidate("https://yt/good", "Caroling, Caroling", "Nat King Cole - Topic", 120)

def test_search_first_query_wins():
    seen = []
    def yt(q, n):
        seen.append(q)
        return [GOOD]
    r = downloader.search(TRACK, None, ytsearch=yt)
    assert r.decision == "auto" and seen == ["Nat King Cole Caroling, Caroling"]
    assert r.queries == seen

def test_search_falls_back_and_never_auto_accepts_broad_matches():
    def yt(q, n):
        return [GOOD] if q == "Caroling, Caroling" else []      # only title-only finds it
    r = downloader.search(TRACK, None, ytsearch=yt)
    assert r.queries == ["Nat King Cole Caroling, Caroling",
                         "Caroling, Caroling Nat King Cole official audio",
                         "Caroling, Caroling"]
    assert r.decision == "ask"                                  # user confirms broad matches
    assert r.candidates[0].url == "https://yt/good"

def test_search_none_keeps_every_candidate_for_diagnosis():
    junk = {"Nat King Cole Caroling, Caroling": [Candidate("https://yt/k", "Caroling karaoke", "X", 999)],
            "Caroling, Caroling Nat King Cole official audio": [Candidate("https://yt/r", "Reaction!", "Y", 30)]}
    r = downloader.search(TRACK, None, ytsearch=lambda q, n: junk.get(q, []))
    assert r.decision == "none" and len(r.queries) == 3
    assert {c.url for c in r.candidates} == {"https://yt/k", "https://yt/r"}

def test_non_transient_raises_immediately():
    calls = []
    def bad():
        calls.append(1)
        raise ValueError("bad url")
    with pytest.raises(ValueError):
        with_retries(bad, sleeps=[0, 0])
    assert len(calls) == 1
