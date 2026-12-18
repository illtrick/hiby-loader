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

def multi_cand_search(decision="auto"):
    cands = [Candidate("http://yt/dead", "Song", "Artist - Topic", 60, 40),
             Candidate("http://yt/alive", "Song (Audio)", "Label", 60, 30),
             Candidate("http://yt/junk", "Song karaoke", "K", 60, 2)]   # below floor
    return lambda track, label: MatchResult(decision, cands)

def test_auto_falls_back_to_next_candidate(tmp_path):
    plan, deps, events, card = fake_env(tmp_path)
    deps["search"] = multi_cand_search()
    def dl(url, dest, progress):
        if url == "http://yt/dead":
            raise IOError("ERROR: [youtube] x: This video is not available")
        dest.write_bytes(b"AUDIO" * 100)
    deps["download"] = dl
    r = run(plan, deps)
    assert r.summary()["done"] == 1
    assert any(p.get("note", "").startswith("backup") for n, p in events
               if n == "job_progress")            # fallback was surfaced

def test_auto_fails_when_all_candidates_dead(tmp_path):
    plan, deps, events, card = fake_env(tmp_path)
    deps["search"] = multi_cand_search()
    def dl(url, dest, progress):
        raise IOError(f"unavailable: {url}")
    deps["download"] = dl
    r = run(plan, deps)
    assert r.summary()["failed"] == 1
    pt = plan.tracks[0]
    assert pt.code == "UNAVAILABLE"               # classified...
    assert pt.note == "Video unavailable (removed or restricted)"   # ...friendly message
    assert "alive" in pt.detail                   # last real attempt's raw error kept
    assert [a["url"] for a in pt.attempts] == ["http://yt/dead", "http://yt/alive"]
    assert all("junk" not in a["url"] for a in pt.attempts)   # below-floor never tried

def test_user_pick_gets_no_fallback(tmp_path):
    plan, deps, events, card = fake_env(tmp_path, decision="ask")
    deps["search"] = multi_cand_search("ask")
    def dl(url, dest, progress):
        raise IOError("This video is not available")
    deps["download"] = dl
    import threading as _t
    r = JobRunner(plan, **deps)
    th = _t.Thread(target=r.run); th.start()
    assert r.wait_parked(timeout=5)
    r.answer("sid1", "http://yt/user-choice")
    th.join(timeout=10)
    assert r.summary()["failed"] == 1             # exactly one attempt, no fallback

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
    assert r.wait_parked(timeout=5)                   # needs_pick emitted
    assert any(n == "needs_pick" for n, _ in events)
    r.answer("sid1", "http://yt/x")                   # user picks
    th.join(timeout=10)
    assert r.summary()["done"] == 1

def wait_until(pred, timeout=10):
    import time
    end = time.time() + timeout
    while time.time() < end:
        if pred():
            return True
        time.sleep(0.05)
    return False

def test_retry_after_job_done_succeeds(tmp_path):
    plan, deps, events, card = fake_env(tmp_path)
    calls = {"n": 0}
    def flaky(url, dest, progress):
        calls["n"] += 1
        if calls["n"] == 1:
            raise IOError("HTTP Error 403: Forbidden")
        dest.write_bytes(b"AUDIO" * 100)
    deps["download"] = flaky
    r = run(plan, deps)
    assert plan.tracks[0].status == "failed" and plan.tracks[0].code == "BLOCKED"
    assert r.retry("sid1") is True
    assert wait_until(lambda: sum(n == "job_done" for n, _ in events) == 2)
    assert plan.tracks[0].status == "done" and plan.tracks[0].code == ""
    assert r.summary()["done"] == 1 and r.summary()["failures"] == []

def test_retry_with_url_skips_search(tmp_path):
    plan, deps, events, card = fake_env(tmp_path)
    searches, urls = [], []
    deps["search"] = lambda track, label: searches.append(1) or MatchResult("none", [])
    def dl(url, dest, progress):
        urls.append(url)
        dest.write_bytes(b"AUDIO" * 100)
    deps["download"] = dl
    r = run(plan, deps)
    assert plan.tracks[0].code == "NOT_FOUND" and len(searches) == 1
    r.retry("sid1", "https://www.youtube.com/watch?v=mine")
    assert wait_until(lambda: plan.tracks[0].status == "done")
    assert len(searches) == 1 and urls == ["https://www.youtube.com/watch?v=mine"]

def test_retry_refuses_finished_track(tmp_path):
    plan, deps, events, card = fake_env(tmp_path)
    r = run(plan, deps)
    assert r.retry("sid1") is False and r.retry("nope") is False

def test_retry_mid_job_does_not_end_job_early(tmp_path):
    card = tmp_path / "card"; (card / "Music").mkdir(parents=True)
    staging = tmp_path / "staging"; staging.mkdir()
    events = []
    t1 = TrackInfo("s1", "Fails First", ["A"], 60000, 1)
    t2 = TrackInfo("s2", "Needs Pick", ["A"], 60000, 2)
    plan = JobPlan(artist_folder="A", album_folder="B", album_artist="A", year=None,
                   genre="", art_url=None, tracks=[PlanTrack(track=t1), PlanTrack(track=t2)])
    cand = Candidate("http://yt/x", "x", "A - Topic", 60, 40)
    ok = {"s1": False}
    def dl(url, dest, progress):
        if dest.stem == "s1" and not ok["s1"]:
            raise IOError("timed out")
        dest.write_bytes(b"AUDIO" * 100)
    r = JobRunner(plan, search=lambda t, l: MatchResult("ask" if t.spotify_id == "s2" else "auto", [cand]),
                  download=dl, write_tags=lambda *a, **k: None, fetch_art=lambda u: None,
                  fetch_lyrics=lambda *a: (None, None), card_root=card, staging=staging,
                  events=lambda n, p: events.append((n, p)))
    th = threading.Thread(target=r.run); th.start()
    assert r.wait_parked(timeout=5)
    assert wait_until(lambda: plan.tracks[0].status == "failed")
    ok["s1"] = True
    r.retry("s1")
    assert wait_until(lambda: plan.tracks[0].status == "done")
    assert not any(n == "job_done" for n, _ in events)   # s2 still waiting on the user
    assert r.is_active()
    r.answer("s2", None)
    th.join(timeout=10)
    assert wait_until(lambda: any(n == "job_done" for n, _ in events))
    assert sum(n == "job_done" for n, _ in events) == 1
    assert r.summary()["done"] == 1 and r.summary()["skipped"] == 1

def test_job_log_tells_the_whole_story(tmp_path):
    import json
    from hibyloader import diag
    plan, deps, events, card = fake_env(tmp_path)
    def dl(url, dest, progress):
        raise IOError("ERROR: [youtube] abc: This video is not available")
    deps["download"] = dl
    jl = diag.JobLog.create(tmp_path, "Album")
    JobRunner(plan, joblog=jl, **deps).run()
    lines = [json.loads(l) for l in jl.path.read_text(encoding="utf-8").splitlines()]
    kinds = [l["event"] for l in lines]
    assert kinds[0] == "job_start" and kinds[-1] == "job_done"
    assert "search" in kinds and "attempt" in kinds
    failed = next(l for l in lines if l["event"] == "track_failed")
    assert failed["code"] == "UNAVAILABLE" and "not available" in failed["error"]
    done = lines[-1]["summary"]
    assert done["failures"][0]["code"] == "UNAVAILABLE" and done["failures"][0]["hint"]

def test_snapshot_reflects_progress(tmp_path):
    plan, deps, events, card = fake_env(tmp_path)
    r = run(plan, deps)
    snap = r.snapshot()
    assert snap["tracks"][0]["sid"] == "sid1"
    assert snap["tracks"][0]["status"] == "done"
    assert snap["tracks"][0]["title"] == "Song" and snap["tracks"][0]["number"] == 1
    assert snap["summary"]["done"] == 1 and snap["picks"] == []

def test_snapshot_keeps_pending_pick_for_reloaded_ui(tmp_path):
    plan, deps, events, card = fake_env(tmp_path, decision="ask")
    r = JobRunner(plan, **deps)
    th = threading.Thread(target=r.run); th.start()
    assert r.wait_parked(timeout=5)
    snap = r.snapshot()                               # what a reloaded UI sees
    assert snap["tracks"][0]["status"] == "needs_pick"
    assert snap["picks"][0]["sid"] == "sid1"
    assert snap["picks"][0]["candidates"][0]["url"] == "http://yt/x"
    r.answer("sid1", "http://yt/x")                   # answered from the rebuilt card
    th.join(timeout=10)
    assert r.snapshot()["picks"] == []
    assert r.summary()["done"] == 1

def test_answer_skip(tmp_path):
    plan, deps, events, card = fake_env(tmp_path, decision="ask")
    r = JobRunner(plan, **deps)
    th = threading.Thread(target=r.run); th.start()
    assert r.wait_parked(timeout=5)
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
    assert dst.exists()
    assert not list(dst.parent.glob("*.part"))
    assert hashlib.sha1(dst.read_bytes()).hexdigest() == hashlib.sha1(src.read_bytes()).hexdigest()

def test_cancel_leaves_no_partials(tmp_path):
    plan, deps, events, card = fake_env(tmp_path)
    r = JobRunner(plan, **deps)
    r.cancel()
    r.run()
    assert r.summary()["done"] == 0
    assert not list((card / "Music").rglob("*.part"))
