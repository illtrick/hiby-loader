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

def test_set_card_unwritable_errors(tmp_path):
    api = Api(data_dir=tmp_path / "data")
    out = api.set_card(str(tmp_path / ("no" * 40)))   # nonexistent deep path
    assert "error" in out or out.get("card")

# ---- Library browser endpoints (L5) ----

import shutil
from pathlib import Path as _P
FIX = _P(__file__).parent / "fixtures" / "tone.m4a"

def lib_card(tmp_path):
    d = tmp_path / "Music" / "Raffi" / "Baby Beluga"
    d.mkdir(parents=True)
    shutil.copy(FIX, d / "01 - Baby Beluga.m4a")
    (d / "01 - Baby Beluga.lrc").write_text("[00:01.00] baby", encoding="utf-8")
    (d / "cover.jpg").write_bytes(b"\xff\xd8\xff" + b"\x00" * 32)
    (d / "._junk.m4a").write_bytes(b"\x00" * 16)
    return tmp_path

def test_open_library_payload(tmp_path):
    api = make_api(lib_card(tmp_path))
    out = api.open_library()
    assert out["server_port"] > 0
    assert out["artists"][0]["name"] == "Raffi"
    assert out["artists"][0]["tracks"] == 1
    assert out["health"]["junk"] == 1
    assert out["health"]["lyrics_none"] == 0

def test_get_album_payload(tmp_path):
    api = make_api(lib_card(tmp_path))
    api.open_library()
    out = api.get_album("Raffi")
    alb = out["albums"][0]
    assert alb["name"] == "Baby Beluga" and alb["cover_rel"]
    t = alb["tracks"][0]
    assert t["lyrics"] == "synced" and t["number"] == 1

def test_media_url_quoting(tmp_path):
    api = make_api(lib_card(tmp_path))
    api.open_library()
    url = api.media_url("Raffi/Baby Beluga/01 - Baby Beluga.m4a")
    assert url.startswith("http://127.0.0.1:") and "%20" in url

def test_get_lyrics(tmp_path):
    api = make_api(lib_card(tmp_path))
    out = api.get_lyrics("Raffi/Baby Beluga/01 - Baby Beluga.m4a")
    assert out["synced"] and out["lines"][0][1] == "baby"

def test_delete_and_refresh(tmp_path):
    api = make_api(lib_card(tmp_path))
    api.open_library()
    plan = api.plan_delete(["Raffi/Baby Beluga/01 - Baby Beluga.m4a"])
    assert plan["files"] == 2
    out = api.delete_paths(["Raffi/Baby Beluga/01 - Baby Beluga.m4a"])
    assert "error" not in out
    assert api.get_state()["card"]["stats"]["tracks"] == 0

def test_clean_junk_endpoint(tmp_path):
    api = make_api(lib_card(tmp_path))
    out = api.clean_junk()
    assert out["files"] == 1
    assert api.open_library()["health"]["junk"] == 0

def test_rename_endpoints(tmp_path):
    api = make_api(lib_card(tmp_path))
    out = api.rename_track("Raffi/Baby Beluga/01 - Baby Beluga.m4a", "Beluga!")
    assert "error" not in out
    out = api.rename_folder("Raffi", "Raffi Band", "artist")
    assert "error" not in out
    assert api.get_state()["card"]["stats"]["artists"] == 1

def test_rescan_endpoint_picks_up_new_files(tmp_path):
    api = make_api(lib_card(tmp_path))
    assert api.open_library()["artists"][0]["tracks"] == 1
    d = tmp_path / "Music" / "Raffi" / "Baby Beluga"
    shutil.copy(FIX, d / "02 - New Song.m4a")
    assert api.open_library()["artists"][0]["tracks"] == 1   # open_library serves cache
    out = api.rescan_library()                               # rescan forces a fresh scan
    assert out["artists"][0]["tracks"] == 2

def test_job_completion_emits_library_refreshed(tmp_path):
    api = make_api(lib_card(tmp_path))
    api._job_active = True
    api._job_event("job_done", {"done": 1, "failed": 0, "skipped": 0, "failures": []})
    assert api._job_active is False
    calls = api._window.calls
    done_i = next(i for i, c in enumerate(calls) if "py:job_done" in c)
    refreshed_i = next(i for i, c in enumerate(calls) if "py:library_refreshed" in c)
    assert done_i < refreshed_i

def _finished_job(api, tmp_path, fail_with="no usable YouTube results"):
    from hibyloader.jobs import JobPlan, JobRunner, PlanTrack
    from hibyloader.models import Candidate, MatchResult
    staging = tmp_path / "stg"; staging.mkdir(exist_ok=True)
    plan = JobPlan(artist_folder="VA", album_folder="Mix", album_artist="VA",
                   year=None, genre="", art_url=None,
                   tracks=[PlanTrack(track=TrackInfo("s7", "Song", ["Artist"], 60000, 7))])
    state = {"fail": True}
    def dl(url, dest, progress):
        if state["fail"]:
            raise IOError(fail_with)
        dest.write_bytes(b"AUDIO" * 100)
    runner = JobRunner(
        plan, search=lambda t, l: MatchResult("auto", [Candidate("https://yt/a", "Song", "Artist - Topic", 60, 40)],
                                              queries=["Artist Song"]),
        download=dl, write_tags=lambda *a, **k: None, fetch_art=lambda u: None,
        fetch_lyrics=lambda *a: (None, None), card_root=tmp_path, staging=staging,
        events=api._job_event)
    runner.run()
    api._runner = runner
    api._job_meta = {"artist_folder": "VA", "album_folder": "Mix", "art_url": None}
    return runner, state

def test_retry_endpoints(tmp_path):
    import time
    api = make_api(lib_card(tmp_path))
    assert "error" in api.retry_track("s7")                          # no job yet
    runner, state = _finished_job(api, tmp_path, "HTTP Error 403: Forbidden")
    assert "error" in api.retry_track("s7", "not a url")
    assert "error" in api.retry_track("nope")
    state["fail"] = False
    out = api.retry_failed()
    assert out["count"] == 1 and api._job_active is True
    end = time.time() + 10
    while api._job_active and time.time() < end:
        time.sleep(0.05)
    assert api._job_active is False                                  # job_done fired again
    assert api.get_job()["job"]["tracks"][0]["status"] == "done"

def test_track_details_endpoint(tmp_path):
    api = make_api(lib_card(tmp_path))
    _finished_job(api, tmp_path, "ERROR: [youtube] abc: This video is not available")
    out = api.track_details("s7")
    assert "Track 7: Song" in out["text"] and "UNAVAILABLE" in out["text"]
    assert "Artist Song" in out["text"] and "https://yt/a" in out["text"]
    assert out["hint"]

def test_log_client_error_reaches_app_log(tmp_path):
    from hibyloader import diag
    logs = diag.setup_logging(tmp_path / "data")
    try:
        api = make_api(lib_card(tmp_path))
        api.log_client_error("TypeError: x is undefined", "app.js:42")
        for h in __import__("logging").getLogger().handlers:
            h.flush()
        assert "x is undefined" in (logs / "app.log").read_text(encoding="utf-8")
    finally:
        diag.teardown_logging()

def test_check_updates_shape(tmp_path, monkeypatch):
    from hibyloader import updates
    monkeypatch.setattr(updates, "check_pypi",
                        lambda *a, **k: {"version": "9999.1.1", "wheel_url": "u", "sha256": "s"})
    monkeypatch.setattr(updates, "check_app_latest",
                        lambda **k: {"latest": None, "url": None, "note": "unavailable"})
    api = make_api(lib_card(tmp_path))
    out = api.check_updates()
    assert out["yt_dlp"]["update_available"] is True
    assert out["yt_dlp"]["current"] not in ("", None)
    assert out["app"]["update_available"] is False and out["app"]["note"]

def test_app_update_not_installable_from_source(tmp_path, monkeypatch):
    from hibyloader import updates
    monkeypatch.setattr(updates, "check_pypi",
                        lambda *a, **k: {"version": "1.0", "wheel_url": "u", "sha256": "s"})
    monkeypatch.setattr(updates, "check_app_latest", lambda **k: {
        "latest": "99.0.0", "url": None, "notes": "n", "via": "gh",
        "asset": {"name": "HibyLoader-v99.0.0-win64.zip", "size": 5, "sha256": None,
                  "download_url": None}})
    api = make_api(lib_card(tmp_path))
    app = api.check_updates()["app"]
    assert app["update_available"] and not app["can_install"]
    assert "packaged app" in app["install_note"]
    assert "error" in api.install_app_update()

def test_download_app_update_stages_once(tmp_path, monkeypatch):
    from hibyloader import updates
    calls = []
    monkeypatch.setattr(updates, "check_app_latest", lambda **k: {
        "latest": "99.0.0", "via": "gh", "notes": "",
        "asset": {"name": "HibyLoader-v99.0.0-win64.zip", "size": 5, "sha256": None,
                  "download_url": None}})
    def fake_download(info, dest, progress, **k):
        calls.append(1)
        dest.mkdir(parents=True, exist_ok=True)
        zp = dest / "x.zip"
        zp.write_bytes(b"zip")
        progress(50)
        return zp
    monkeypatch.setattr(updates, "download_app", fake_download)
    monkeypatch.setattr(updates, "stage_app", lambda zp, root: root / "HibyLoader")
    api = make_api(lib_card(tmp_path))
    assert api.download_app_update() == {"ok": True, "version": "99.0.0"}
    assert api.download_app_update() == {"ok": True, "version": "99.0.0"}
    assert calls == [1]                                  # second call reuses the staged copy
    assert any("py:app_update_progress" in c for c in api._window.calls)
    api._job_active = True
    api._staged_app = None
    assert "error" in api.download_app_update()          # never mid-job

def test_update_ytdlp_guarded_during_job(tmp_path):
    api = make_api(lib_card(tmp_path))
    api._job_active = True
    assert "error" in api.update_ytdlp()

def test_get_job_rehydrates_and_dismisses(tmp_path):
    from hibyloader.jobs import JobPlan, JobRunner, PlanTrack
    from hibyloader.models import Candidate, MatchResult
    api = make_api(lib_card(tmp_path))
    assert api.get_job() == {"job": None}             # nothing yet
    staging = tmp_path / "stg"; staging.mkdir()
    plan = JobPlan(artist_folder="VA", album_folder="Mix", album_artist="VA",
                   year=None, genre="", art_url="https://img/x.jpg",
                   tracks=[PlanTrack(track=TrackInfo("s1", "Song", ["A"], 60000, 7))])
    cand = Candidate("http://yt/x", "Song", "A - Topic", 60, 40)
    runner = JobRunner(
        plan, search=lambda t, l: MatchResult("none", []),
        download=lambda *a: None, write_tags=lambda *a, **k: None,
        fetch_art=lambda u: None, fetch_lyrics=lambda *a: (None, None),
        card_root=tmp_path, staging=staging, events=lambda *a: None)
    runner.run()
    api._runner = runner
    api._job_meta = {"artist_folder": "VA", "album_folder": "Mix", "art_url": "https://img/x.jpg"}
    job = api.get_job()["job"]
    assert job["album_folder"] == "Mix" and job["art_url"] == "https://img/x.jpg"
    assert job["active"] is False
    t = job["tracks"][0]
    assert t["number"] == 7 and t["status"] == "failed" and t["note"]   # the failure reason survives
    assert job["summary"]["failed"] == 1
    api.dismiss_job()
    assert api.get_job() == {"job": None}

def test_dismiss_ignored_while_job_running(tmp_path):
    api = make_api(lib_card(tmp_path))
    api._runner = object()
    api._job_meta = {"artist_folder": "a", "album_folder": "b", "art_url": None}
    api._job_active = True
    api.dismiss_job()
    assert api._job_meta is not None

def test_job_conflict_refused(tmp_path):
    api = make_api(lib_card(tmp_path))
    class FakeRunner:
        pass
    api._runner = FakeRunner()
    api._job_active = True
    api._job_dest_rel = "Raffi/Baby Beluga"
    out = api.delete_paths(["Raffi/Baby Beluga/01 - Baby Beluga.m4a"])
    assert "error" in out
    out2 = api.delete_paths(["Raffi"])                # ancestor also blocked
    assert "error" in out2
