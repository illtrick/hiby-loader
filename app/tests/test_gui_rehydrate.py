"""Regression (2026-12-17): a page reload mid-job blanked the job view ("0 / 0",
no rows) while the backend job kept running — and a reload while a track
waited for a pick would have stranded the job forever. Drives the real UI:
starts a job, reloads the page with a pick pending, asserts the view is
rebuilt from the backend. Also checks right-click is limited to text fields.
Run with: python -m pytest tests -m gui"""
import json
import threading
import time
from pathlib import Path
import pytest

pytestmark = pytest.mark.gui

UI = Path(__file__).resolve().parent.parent / "ui" / "index.html"


def test_reload_mid_job_rehydrates(tmp_path):
    import webview
    from hibyloader.api import Api
    from hibyloader.jobs import JobPlan, JobRunner, PlanTrack
    from hibyloader.models import Candidate, MatchResult, TrackInfo

    (tmp_path / "card" / "Music").mkdir(parents=True)
    staging = tmp_path / "staging"; staging.mkdir()
    api = Api(data_dir=tmp_path / "data")
    api.set_card(str(tmp_path / "card"))

    tracks = [TrackInfo(f"s{i}", f"Song {i}", ["A"], 60000, i) for i in (1, 2, 3)]
    plan = JobPlan(artist_folder="Various Artists", album_folder="Reload Test",
                   album_artist="Various Artists", year=None, genre="", art_url=None,
                   tracks=[PlanTrack(track=t) for t in tracks])
    cand = Candidate("http://yt/x", "Song", "A - Topic", 60, 40)

    def search(track, label):
        return MatchResult("ask" if track.spotify_id == "s3" else "auto", [cand])

    def download(url, dest, progress):
        time.sleep(0.3)
        dest.write_bytes(b"AUDIO" * 100)
        return dest

    def start_fake_job():
        runner = JobRunner(plan, search=search, download=download,
                           write_tags=lambda *a, **k: None, fetch_art=lambda u: None,
                           fetch_lyrics=lambda *a: (None, None),
                           card_root=tmp_path / "card", staging=staging, events=api._emit)
        api._runner = runner
        api._job_meta = {"artist_folder": plan.artist_folder,
                         "album_folder": plan.album_folder, "art_url": None}
        api._job_active = True
        threading.Thread(target=api._run_and_rescan, daemon=True).start()
        return runner

    results = {}

    def js(window, code):
        return window.evaluate_js(code)

    def wait_for(window, code, timeout=15):
        end = time.time() + timeout
        while time.time() < end:
            try:
                if js(window, code):
                    return True
            except Exception:
                pass
            time.sleep(0.25)
        return False

    def probe(window):
        try:
            assert wait_for(window, "!!(window.pywebview && window.pywebview.api)")
            runner = start_fake_job()
            assert runner.wait_parked(timeout=10)        # s3 now waits on a pick
            js(window, "location.reload()")
            time.sleep(1.0)
            results["rebuilt"] = wait_for(
                window, "document.querySelectorAll('#job-tracks tbody tr').length === 3")
            results["state"] = json.loads(js(window, """JSON.stringify({
                title: document.getElementById('job-title').textContent,
                jobVisible: !document.getElementById('view-job').classList.contains('hidden'),
                picks: document.querySelectorAll('#picks .pick').length,
                s3: document.querySelector('#picks .pick')?.dataset.sid || null,
                count: document.getElementById('job-count').textContent
            })"""))
            results["ctx_page_blocked"] = js(window, """!document.body.dispatchEvent(
                new MouseEvent('contextmenu', {bubbles: true, cancelable: true}))""")
            results["ctx_input_allowed"] = js(window, """document.getElementById('linkbox').dispatchEvent(
                new MouseEvent('contextmenu', {bubbles: true, cancelable: true}))""")
            runner.answer("s3", None)                    # unblock so the job ends
        except Exception as e:
            results["error"] = repr(e)
        finally:
            window.destroy()

    w = webview.create_window("rehydrate test", url=str(UI), js_api=api,
                              width=900, height=700)
    api.set_window(w)
    webview.start(probe, w)

    assert "error" not in results, results.get("error")
    assert results["rebuilt"], f"job rows not rebuilt after reload: {results}"
    st = results["state"]
    assert st["title"] == "Various Artists — Reload Test"
    assert st["jobVisible"]
    assert st["picks"] == 1 and st["s3"] == "s3"         # pending pick card restored
    assert results["ctx_page_blocked"] is True
    assert results["ctx_input_allowed"] is True
