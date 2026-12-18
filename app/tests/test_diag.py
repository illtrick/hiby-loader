import json
import logging
import pytest
from hibyloader import diag


@pytest.mark.parametrize("raw,code", [
    ("no usable YouTube results", "NOT_FOUND"),
    ("ERROR: [youtube] gRZp0qDmFOE: This video is not available", "UNAVAILABLE"),
    ("ERROR: [youtube] x: Private video. Sign in if you've been granted access", "UNAVAILABLE"),
    ("ERROR: [youtube] x: Video unavailable. The uploader has not made this video available in your country", "UNAVAILABLE"),
    ("ERROR: [youtube] x: Sign in to confirm your age", "UNAVAILABLE"),
    ("ERROR: unable to download video data: HTTP Error 403: Forbidden", "BLOCKED"),
    ("ERROR: [youtube] x: Sign in to confirm you’re not a bot", "BLOCKED"),
    ("HTTP Error 429: Too Many Requests", "RATE_LIMITED"),
    ("<urlopen error [Errno 11001] getaddrinfo failed>", "NETWORK"),
    ("Read timed out. (read timeout=20)", "NETWORK"),
    ("verify failed copying sid.m4a to the Micro SD Card", "CARD"),
    ("[Errno 28] No space left on device", "CARD"),
    ("download produced no usable file", "DOWNLOAD"),
    ("something nobody anticipated", "UNKNOWN"),
])
def test_classify(raw, code):
    c = diag.classify(raw)
    assert c["code"] == code
    assert c["message"] and c["hint"]


def test_classify_card_from_exception_type():
    assert diag.classify(FileNotFoundError(2, "No such file", "E:\\Music\\x.m4a"))["code"] == "CARD"


def test_job_log_writes_jsonl(tmp_path):
    log = diag.JobLog.create(tmp_path, "Holiday Mix")
    log.event("job_start", tracks=3)
    log.event("search", sid="s7", query="Artist Song", candidates=[{"title": "x", "score": 4}])
    lines = [json.loads(l) for l in log.path.read_text(encoding="utf-8").splitlines()]
    assert [l["event"] for l in lines] == ["job_start", "search"]
    assert lines[1]["query"] == "Artist Song" and "ts" in lines[1]
    assert log.path.parent == tmp_path / "logs" / "jobs"
    assert "Holiday Mix" in log.path.name


def test_job_log_prunes_old_files(tmp_path):
    jobs = tmp_path / "logs" / "jobs"
    jobs.mkdir(parents=True)
    for i in range(55):
        (jobs / f"2026010{i:03d}-old.jsonl").write_text("{}", encoding="utf-8")
    diag.JobLog.create(tmp_path, "new")
    assert len(list(jobs.glob("*.jsonl"))) == diag.KEEP_JOB_LOGS


def test_job_log_never_raises(tmp_path):
    log = diag.JobLog(None)                 # logging must not take a job down
    log.event("anything", x=object())


def test_setup_logging_captures_pywebview_logger(tmp_path):
    logs = diag.setup_logging(tmp_path)
    try:
        logging.getLogger("pywebview").error("Traceback: boom in js_api")
        logging.getLogger("hibyloader.test").info("hello")
        for h in logging.getLogger().handlers:
            h.flush()
        text = (logs / "app.log").read_text(encoding="utf-8")
        assert "boom in js_api" in text and "hello" in text
    finally:
        diag.teardown_logging()


def test_track_details_text():
    text = diag.track_details({
        "title": "Song", "number": 7, "status": "failed", "code": "NOT_FOUND",
        "note": "Not found on YouTube", "detail": "no usable YouTube results",
        "queries": ["Artist Song", "Song Artist official audio"],
        "candidates": [{"title": "Song (karaoke)", "uploader": "X", "duration": 200, "score": 3}],
        "attempts": [{"url": "https://yt/a", "error": "ERROR: gone"}],
    })
    assert "Track 7: Song" in text and "NOT_FOUND" in text
    assert "Song Artist official audio" in text and "Song (karaoke)" in text
    assert "https://yt/a" in text and "ERROR: gone" in text
