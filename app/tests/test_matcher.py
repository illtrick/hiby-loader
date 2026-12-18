from hibyloader.matcher import score, decide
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
