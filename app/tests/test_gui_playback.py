"""GUI playback contract (promoted from the 2026-07-07 spike): WebView2 must
play and seek m4a served by MediaServer. Opens a real window briefly.
Run explicitly: python -m pytest tests -m gui"""
import json
import os
import shutil
import time
from pathlib import Path
import pytest

pytestmark = pytest.mark.gui

FIX = Path(__file__).parent / "fixtures" / "tone.m4a"

def test_play_and_seek(tmp_path):
    os.environ["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"] = \
        "--autoplay-policy=no-user-gesture-required"
    import webview
    from hibyloader.mediaserver import MediaServer

    d = tmp_path / "Artist" / "Album"
    d.mkdir(parents=True)
    shutil.copy(FIX, d / "01 - Tone.m4a")
    srv = MediaServer(tmp_path)
    port = srv.start()

    html = f"""<!DOCTYPE html><html><body>
    <audio id="a" src="http://127.0.0.1:{port}/Artist/Album/01%20-%20Tone.m4a"></audio>
    <script>
    (async () => {{
      const a = document.getElementById("a"), r = {{}};
      try {{
        await a.play();
        await new Promise(res => setTimeout(res, 600));
        r.playing = a.currentTime > 0.1;
        a.currentTime = 0.5;
        await new Promise(res => setTimeout(res, 300));
        r.seeked = a.currentTime >= 0.45;
        r.duration = a.duration;
      }} catch (e) {{ r.error = String(e); }}
      window.results = r; window.ready = true;
    }})();
    </script></body></html>"""

    results = {}

    def probe(window):
        nonlocal results
        for _ in range(30):
            time.sleep(0.4)
            try:
                if window.evaluate_js("window.ready"):
                    break
            except Exception:
                pass
        results = window.evaluate_js("window.results") or {}
        window.destroy()

    w = webview.create_window("playback test", html=html, width=320, height=120)
    webview.start(probe, w)
    srv.stop()

    assert results.get("playing"), f"no playback: {json.dumps(results)}"
    assert results.get("seeked"), f"seek failed: {json.dumps(results)}"
    assert 0.9 < (results.get("duration") or 0) < 1.5
