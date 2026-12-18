"""Job runner: per-track pipeline with parked 'ask' queue, staging->card
copy+verify, cancellation, retries (FR-5.5/5.7, FR-7, TR-6). All I/O deps
injected for testability; resume = dedupe re-scan (FR-7.2).

Diagnostics (spec 2026-12-17): every track keeps what was searched, the
candidates, each download attempt and a classified error, and the whole
story is written to a per-job JSON-lines log."""
from __future__ import annotations
import hashlib
import logging
import shutil
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable
from . import diag
from .fsnames import fs_safe
from .models import TrackInfo

MAX_WORKERS = 3
MAX_DOWNLOADS = 2
FALLBACK_MIN_SCORE = 5   # auto path may fall back to lower-ranked candidates down to this

log = logging.getLogger("hibyloader.jobs")


@dataclass
class PlanTrack:
    track: TrackInfo
    status: str = "waiting"   # waiting|searching|needs_pick|downloading|tagging|lyrics|copying|done|failed|skipped
    note: str = ""
    code: str = ""            # diag code when failed
    detail: str = ""          # raw error text when failed
    queries: list[str] = field(default_factory=list)
    candidates: list[dict] = field(default_factory=list)
    attempts: list[dict] = field(default_factory=list)   # [{url, error}]


@dataclass
class JobPlan:
    artist_folder: str
    album_folder: str
    album_artist: str
    year: int | None
    genre: str
    art_url: str | None
    tracks: list[PlanTrack] = field(default_factory=list)
    label: str | None = None


def copy_verify(src: Path, dst: Path) -> None:
    """Copy to <dst>.part, sha1-verify, rename (FR-5.5, TR-6.4)."""
    part = dst.with_name(dst.name + ".part")
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, part)
    if _sha1(part) != _sha1(src):
        part.unlink(missing_ok=True)
        raise IOError(f"verify failed copying {src.name} to the Micro SD Card")
    part.replace(dst)


def _sha1(p: Path) -> str:
    h = hashlib.sha1()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


class JobRunner:
    def __init__(self, plan: JobPlan, *, search, download, write_tags, fetch_art,
                 fetch_lyrics, card_root: Path, staging: Path,
                 events: Callable[[str, dict], None], joblog: diag.JobLog | None = None):
        self.plan, self.search, self.download = plan, search, download
        self.write_tags, self.fetch_art, self.fetch_lyrics = write_tags, fetch_art, fetch_lyrics
        self.card_root, self.staging, self.events = Path(card_root), Path(staging), events
        self.joblog = joblog or diag.JobLog(None)
        self._cancel = threading.Event()
        self._dl_sem = threading.Semaphore(MAX_DOWNLOADS)
        self._answers: dict[str, str | None] = {}
        self._parked = threading.Event()
        self._answer_cv = threading.Condition()
        self._cover: bytes | None = None
        self._pending_picks: dict[str, list[dict]] = {}   # sid -> candidates awaiting the user
        self._flight_lock = threading.Lock()
        self._inflight = 0          # run() + retries still working; job_done fires at 0

    # -- public control surface (called from GUI thread) --
    def cancel(self) -> None:
        self._cancel.set()
        self.joblog.event("cancel")
        with self._answer_cv:
            self._answer_cv.notify_all()

    def answer(self, spotify_id: str, url_or_none: str | None) -> None:
        with self._answer_cv:
            self._answers[spotify_id] = url_or_none
            self._pending_picks.pop(spotify_id, None)
            self._answer_cv.notify_all()

    def retry(self, spotify_id: str, url: str | None = None) -> bool:
        """Re-run one failed/skipped track, mid-job or after the job ended.
        With url: skip search and download exactly that (like a manual pick)."""
        pt = next((p for p in self.plan.tracks if p.track.spotify_id == spotify_id), None)
        if pt is None or pt.status not in ("failed", "skipped"):
            return False
        with self._flight_lock:
            if self._inflight == 0:
                self._cancel.clear()       # retry after Cancel works once nothing else runs
            self._inflight += 1
        with self._answer_cv:
            self._answers.pop(spotify_id, None)       # a stale answer must not auto-resolve
            self._pending_picks.pop(spotify_id, None)
        self.joblog.event("retry", sid=spotify_id, url=url)
        self._set(pt, "waiting", "retrying")

        def go():
            try:
                self._run_track(pt, url)
            finally:
                self._end()

        threading.Thread(target=go, daemon=True, name=f"retry-{spotify_id}").start()
        return True

    def is_active(self) -> bool:
        with self._flight_lock:
            return self._inflight > 0

    def snapshot(self) -> dict:
        """Full job state, so a reloaded UI can rebuild the job view — including
        candidate cards for parked tracks, without which the job would wait
        forever on an answer no one can give."""
        with self._answer_cv:
            picks = [{"sid": sid, "candidates": cands}
                     for sid, cands in self._pending_picks.items()]
        return {"tracks": [self._track_view(pt) for pt in self.plan.tracks],
                "summary": self.summary(), "picks": picks}

    def wait_parked(self, timeout: float) -> bool:
        return self._parked.wait(timeout)

    def summary(self) -> dict:
        out = {"done": 0, "failed": 0, "skipped": 0, "needs_pick": 0}
        codes: dict[str, int] = {}
        for pt in self.plan.tracks:
            if pt.status in out:
                out[pt.status] += 1
            if pt.status == "failed":
                codes[pt.code or "UNKNOWN"] = codes.get(pt.code or "UNKNOWN", 0) + 1
        out["failures"] = [{**diag.describe(c), "count": n} for c, n in sorted(codes.items())]
        return out

    # -- execution --
    def run(self) -> None:
        self._begin()
        try:
            self.joblog.event("job_start", artist_folder=self.plan.artist_folder,
                              album_folder=self.plan.album_folder,
                              tracks=[{"sid": p.track.spotify_id, "number": p.track.number,
                                       "title": p.track.title, "artists": p.track.artists,
                                       "duration_ms": p.track.duration_ms}
                                      for p in self.plan.tracks])
            if self.plan.art_url and not self._cancel.is_set():
                try:
                    self._cover = self.fetch_art(self.plan.art_url)
                except Exception as e:
                    self._cover = None
                    self.joblog.event("art_failed", error=str(e))
            with ThreadPoolExecutor(max_workers=MAX_WORKERS) as ex:
                list(ex.map(self._run_track, self.plan.tracks))
        finally:
            self._end()

    def _begin(self) -> None:
        with self._flight_lock:
            self._inflight += 1

    def _end(self) -> None:
        with self._flight_lock:
            self._inflight -= 1
            last = self._inflight == 0
        if last:
            self._write_album_cover()
            s = self.summary()
            self.joblog.event("job_done", summary=s)
            self.events("job_done", s)

    @staticmethod
    def _track_view(pt: PlanTrack) -> dict:
        return {"sid": pt.track.spotify_id, "title": pt.track.title,
                "number": pt.track.number, "duration_ms": pt.track.duration_ms,
                "status": pt.status, "note": pt.note, "code": pt.code, "detail": pt.detail,
                "queries": pt.queries, "candidates": pt.candidates, "attempts": pt.attempts}

    def _set(self, pt: PlanTrack, status: str, note: str = "") -> None:
        pt.status, pt.note = status, note
        if status != "failed":
            pt.code = pt.detail = ""
        self.events("job_progress", {"sid": pt.track.spotify_id, "status": status,
                                     "note": note, "code": pt.code, "detail": pt.detail})

    def _fail(self, pt: PlanTrack, err) -> None:
        c = diag.classify(err)
        pt.code, pt.detail = c["code"], str(err)[:2000]
        self.joblog.event("track_failed", sid=pt.track.spotify_id, number=pt.track.number,
                          title=pt.track.title, code=c["code"], error=pt.detail,
                          attempts=pt.attempts)
        log.warning("track %s %r failed: %s — %s", pt.track.number, pt.track.title,
                    c["code"], pt.detail.splitlines()[0] if pt.detail else "")
        self._set(pt, "failed", c["message"])

    def _run_track(self, pt: PlanTrack, forced_url: str | None = None) -> None:
        try:
            self._pipeline(pt, forced_url)
        except Exception as e:                     # worker boundary (TR-7)
            if diag.classify(e)["code"] == "UNKNOWN":
                log.exception("unexpected error on track %s %r", pt.track.number, pt.track.title)
            self._fail(pt, e)

    def _pipeline(self, pt: PlanTrack, forced_url: str | None = None) -> None:
        sid = pt.track.spotify_id
        pt.attempts, pt.code, pt.detail = [], "", ""
        if self._cancel.is_set():
            return self._set(pt, "skipped", "cancelled")
        if forced_url:
            urls = [forced_url]
            self.joblog.event("manual_source", sid=sid, url=forced_url)
        else:
            self._set(pt, "searching")
            result = self.search(pt.track, self.plan.label)
            pt.queries = list(getattr(result, "queries", []) or [])
            pt.candidates = [vars(c) for c in result.candidates[:8]]
            self.joblog.event("search", sid=sid, number=pt.track.number, title=pt.track.title,
                              queries=pt.queries, decision=result.decision,
                              candidates=pt.candidates)
            if result.decision == "none":
                return self._fail(pt, "no usable YouTube results")
            # Auto path: try candidates best-first — chosen videos are sometimes
            # dead ("This video is not available": removed/region-locked), and the
            # runner-up is usually fine. A user's explicit pick gets no fallback.
            urls = [c.url for c in result.candidates if c.score >= FALLBACK_MIN_SCORE][:5]
            if result.decision == "ask":
                cands = [vars(c) for c in result.candidates[:5]]
                with self._answer_cv:
                    self._pending_picks[sid] = cands
                self._set(pt, "needs_pick")
                self.events("needs_pick", {"sid": sid, "candidates": cands})
                self._parked.set()
                picked = self._await_answer(sid)
                with self._answer_cv:
                    self._pending_picks.pop(sid, None)   # cancel path too
                if self._cancel.is_set():
                    return self._set(pt, "skipped", "cancelled")
                if picked is None:
                    return self._set(pt, "skipped", "user skipped")
                self.joblog.event("picked", sid=sid, url=picked)
                urls = [picked]
        if self._cancel.is_set():
            return self._set(pt, "skipped", "cancelled")

        stage = self.staging / f"{sid}.m4a"
        try:
            last_err: Exception | None = None
            for i, url in enumerate(urls):
                if self._cancel.is_set():
                    return self._set(pt, "skipped", "cancelled")
                self._set(pt, "downloading", "" if i == 0 else f"backup source #{i + 1}")
                try:
                    with self._dl_sem:
                        self.download(url, stage, lambda pct: self.events(
                            "job_progress", {"sid": sid, "status": "downloading", "pct": pct}))
                    pt.attempts.append({"url": url, "error": None})
                    self.joblog.event("attempt", sid=sid, url=url, ok=True)
                    last_err = None
                    break
                except Exception as e:
                    last_err = e
                    pt.attempts.append({"url": url, "error": str(e)[:1000]})
                    self.joblog.event("attempt", sid=sid, url=url, ok=False, error=str(e))
                    stage.unlink(missing_ok=True)
            if last_err is not None:
                raise last_err
            self._set(pt, "tagging")
            total = len(self.plan.tracks)
            self.write_tags(stage, pt.track, album=self.plan.album_folder,
                            album_artist=self.plan.album_artist, year=self.plan.year,
                            genre=self.plan.genre, track_total=total, cover_jpeg=self._cover)
            self._set(pt, "lyrics")
            kind, text = self.fetch_lyrics(pt.track.artists[0], pt.track.title,
                                           self.plan.album_folder,
                                           round(pt.track.duration_ms / 1000))
            self._set(pt, "copying")
            dst = self._dest(pt)
            copy_verify(stage, dst)
            if text:
                dst.with_suffix(".lrc").write_text(text, encoding="utf-8")
            self.joblog.event("track_done", sid=sid, number=pt.track.number,
                              path=str(dst), lyrics=kind or "none")
            self._set(pt, "done", f"lyrics: {kind or 'none'}")
        finally:
            stage.unlink(missing_ok=True)

    def _await_answer(self, sid: str) -> str | None:
        with self._answer_cv:
            while sid not in self._answers and not self._cancel.is_set():
                self._answer_cv.wait(timeout=0.5)
            return self._answers.get(sid)

    def _dest(self, pt: PlanTrack) -> Path:
        return (self.card_root / "Music" / fs_safe(self.plan.artist_folder)
                / fs_safe(self.plan.album_folder)
                / f"{pt.track.number:02d} - {fs_safe(pt.track.title)}.m4a")

    def _write_album_cover(self) -> None:
        if self._cover and any(pt.status == "done" for pt in self.plan.tracks):
            d = (self.card_root / "Music" / fs_safe(self.plan.artist_folder)
                 / fs_safe(self.plan.album_folder))
            d.mkdir(parents=True, exist_ok=True)
            (d / "cover.jpg").write_bytes(self._cover)
