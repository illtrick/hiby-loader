"""Recovery flow in the real UI (spec 2026-12-17): a track fails NOT_FOUND,
the summary groups it with its next step, right-clicking the row opens the
app's menu, and Retry with YouTube URL finishes the track.
Run with: python -m pytest tests -m gui"""
import json
import time
from pathlib import Path
import pytest

pytestmark = pytest.mark.gui

UI = Path(__file__).resolve().parent.parent / "ui" / "index.html"


def test_right_click_retry_with_url(tmp_path):
    import webview
    from hibyloader.api import Api
    from hibyloader.jobs import JobPlan, JobRunner, PlanTrack
    from hibyloader.models import MatchResult, TrackInfo

    (tmp_path / "card" / "Music").mkdir(parents=True)
    staging = tmp_path / "staging"; staging.mkdir()
    api = Api(data_dir=tmp_path / "data")
    api.set_card(str(tmp_path / "card"))
    plan = JobPlan(artist_folder="Various Artists", album_folder="Recovery Test",
                   album_artist="Various Artists", year=None, genre="", art_url=None,
                   tracks=[PlanTrack(track=TrackInfo("s7", "Lost Song", ["Someone"], 60000, 7))])
    downloaded = []

    def download(url, dest, progress):
        downloaded.append(url)
        dest.write_bytes(b"AUDIO" * 100)

    def start_job():
        runner = JobRunner(plan, search=lambda t, l: MatchResult("none", [], queries=["Someone Lost Song"]),
                           download=download, write_tags=lambda *a, **k: None,
                           fetch_art=lambda u: None, fetch_lyrics=lambda *a: (None, None),
                           card_root=tmp_path / "card", staging=staging, events=api._job_event)
        api._runner = runner
        api._job_meta = {"artist_folder": plan.artist_folder,
                         "album_folder": plan.album_folder, "art_url": None}
        api._job_active = True
        # render the job view the way the UI does when a job starts
        return runner

    results = {}

    def js(w, code):
        return w.evaluate_js(code)

    def wait_for(w, code, timeout=15):
        end = time.time() + timeout
        while time.time() < end:
            try:
                if js(w, code):
                    return True
            except Exception:
                pass
            time.sleep(0.2)
        return False

    def probe(w):
        try:
            assert wait_for(w, "!!(window.pywebview && window.pywebview.api)")
            runner = start_job()
            js(w, "location.reload()")               # boot path rehydrates the job view
            time.sleep(1.0)
            assert wait_for(w, "document.querySelectorAll('#job-tracks tbody tr').length === 1")
            runner.run()                             # fails: NOT_FOUND
            assert wait_for(w, "!document.getElementById('job-summary').classList.contains('hidden')")
            results["summary"] = js(w, "document.getElementById('job-summary').innerText")
            results["row"] = js(w, "document.querySelector('#job-tracks .st').innerText")
            results["row_title"] = js(w, "document.querySelector('#job-tracks .st').title")
            # right-click the failed row -> app menu
            js(w, """const r = document.querySelector('#job-tracks tr[data-sid]').getBoundingClientRect();
                     document.querySelector('#job-tracks tr[data-sid] td').dispatchEvent(new MouseEvent(
                       'contextmenu', {bubbles: true, cancelable: true, clientX: r.left + 20, clientY: r.top + 5}))""")
            results["menu"] = json.loads(js(w, """JSON.stringify({
                visible: !document.getElementById('ctxmenu').classList.contains('hidden'),
                items: [...document.querySelectorAll('#ctxmenu button')].map(b => b.textContent)})"""))
            # Retry with YouTube URL…
            js(w, "[...document.querySelectorAll('#ctxmenu button')].find(b => b.textContent.startsWith('Retry with')).click()")
            assert wait_for(w, "!document.getElementById('modal-wrap').classList.contains('hidden')")
            js(w, """document.getElementById('modal-input').value = 'https://www.youtube.com/watch?v=mine';
                     document.getElementById('modal-ok').click()""")
            results["done"] = wait_for(
                w, "document.querySelector('#job-tracks .st').dataset.status === 'done'")
            assert wait_for(w, "!document.getElementById('job-summary').classList.contains('hidden')")
            results["summary_after"] = js(w, "document.getElementById('job-summary').innerText")
        except Exception as e:
            results["error"] = repr(e)
        finally:
            w.destroy()

    w = webview.create_window("recovery test", url=str(UI), js_api=api, width=900, height=700)
    api.set_window(w)
    webview.start(probe, w)

    assert "error" not in results, results
    assert "Not found on YouTube" in results["summary"]
    assert "Retry 1 failed" in results["summary"]
    assert "Not found on YouTube" in results["row"]
    assert "no usable YouTube results" in results["row_title"]      # raw error on hover
    assert results["menu"]["visible"]
    assert results["menu"]["items"] == ["Retry", "Retry with YouTube URL…",
                                        "Search on YouTube", "Show details"]
    assert results["done"]
    assert downloaded == ["https://www.youtube.com/watch?v=mine"]
    assert "All done" in results["summary_after"]
