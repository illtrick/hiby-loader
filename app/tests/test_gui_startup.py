"""Regression: app must become responsive after launch (the loaded-handler
deadlock of 2026-07-07 hung the UI ~50% of launches). Launches the real app
three times and asserts the window responds. Run with: pytest -m gui"""
import subprocess
import sys
import time
from pathlib import Path
import pytest

pytestmark = pytest.mark.gui

APP = Path(__file__).resolve().parent.parent

def _responding(pid: int) -> bool:
    out = subprocess.run(
        ["powershell", "-NoProfile", "-Command",
         f"(Get-Process -Id {pid} -ErrorAction SilentlyContinue).Responding"],
        capture_output=True, text=True, timeout=30)
    return "True" in out.stdout

@pytest.mark.parametrize("attempt", [1, 2, 3])
def test_window_becomes_responsive(attempt):
    p = subprocess.Popen([sys.executable, "main.py"], cwd=APP,
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    try:
        time.sleep(12)                       # window + WebView2 init + loaded handlers
        if p.poll() is not None:             # capture WHY it exited, not just that it did
            out = (p.stdout.read() or "")[-2000:]
            pytest.fail(f"app exited during startup (code {p.returncode}); output:\n{out}")
        assert _responding(p.pid), f"window not responding on attempt {attempt}"
    finally:
        p.kill()
        p.wait(timeout=10)
        try:
            p.stdout.close()
        except Exception:
            pass
        time.sleep(1)
