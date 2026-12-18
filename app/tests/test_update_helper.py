"""The real PowerShell update helper, run against throwaway installs. A .cmd
file stands in for HibyLoader.exe: it writes data\\startup.log the way the
app does and stays alive (ping), so the helper's verify step is exercised."""
import json
import subprocess
import sys
import time
from pathlib import Path
import pytest
from hibyloader import updates

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows helper")

GOOD_CMD = ('@echo off\r\nif not exist "%~dp0data" mkdir "%~dp0data"\r\n'
            'echo app {v}> "%~dp0data\\startup.log"\r\nping -n 60 127.0.0.1 > nul\r\n')
BROKEN_CMD = "@echo off\r\nexit /b 1\r\n"


def make_install(root: Path, exe_text: str, marker: str) -> Path:
    root.mkdir(parents=True)
    (root / "HibyLoader.cmd").write_text(exe_text, encoding="ascii")
    (root / "_internal").mkdir()
    (root / "_internal" / marker).write_text(marker, encoding="ascii")
    (root / "tools").mkdir()
    (root / "tools" / "ffmpeg.exe").write_text(marker, encoding="ascii")
    return root


def run_helper(tmp_path, new_exe_text):
    install = make_install(tmp_path / "HibyLoader", GOOD_CMD.format(v="0.1.0"), "old.txt")
    data = install / "data"
    (data / "logs").mkdir(parents=True)
    (data / "config.json").write_text('{"card_root": "E:\\\\"}', encoding="utf-8")
    staged = make_install(data / "update" / "staged" / "HibyLoader", new_exe_text, "new.txt")
    app = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(1.5)"])   # "the app"
    helper = updates.launch_update_helper(
        install, staged, data, new_version="0.2.0", old_version="0.1.0", wait_pid=app.pid,
        exe_name="HibyLoader.cmd", window_style="Hidden", timeout_s=15, alive_s=2)
    helper.wait(timeout=90)
    result = updates.read_update_result(data)
    return install, data, result


def kill(pid):
    if pid:
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True)


def test_helper_swaps_in_new_version_and_keeps_data(tmp_path):
    install, data, result = run_helper(tmp_path, GOOD_CMD.format(v="0.2.0"))
    try:
        assert result and result["status"] == "ok", result
        assert (install / "_internal" / "new.txt").exists()
        assert not (install / "_internal" / "old.txt").exists()
        assert (data / "config.json").read_text(encoding="utf-8").startswith('{"card_root"')
        assert not (install / ".update-backup").exists()
        assert not (data / "update" / "staged").exists()
        assert "succeeded" in (data / "logs" / "update.log").read_text()
        assert "app 0.2.0" in (data / "startup.log").read_text()
    finally:
        kill(result and result.get("pid"))


def test_helper_rolls_back_when_new_version_does_not_start(tmp_path):
    install, data, result = run_helper(tmp_path, BROKEN_CMD)
    try:
        assert result and result["status"] == "rolled_back", result
        assert (install / "_internal" / "old.txt").exists()          # previous version back
        assert not (install / "_internal" / "new.txt").exists()
        assert (data / "config.json").exists()
        time.sleep(1.5)
        assert "app 0.1.0" in (data / "startup.log").read_text()    # and it was restarted
        assert "rolling back" in (data / "logs" / "update.log").read_text()
    finally:
        kill(result and result.get("pid"))
