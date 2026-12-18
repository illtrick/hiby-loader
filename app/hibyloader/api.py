"""pywebview js_api facade (TR-4). Owns app state: config, library index,
current job. GUI-thread-safe: long work runs on daemon threads and results
flow back via window.evaluate_js events."""
from __future__ import annotations
import json
import logging
import sys
import threading
from pathlib import Path
from typing import Callable
from . import art, diag, downloader, eject, libfs, library, lrc, lyrics, spotify, tagger, updates
from .appconfig import Config
from .jobs import JobPlan, JobRunner, PlanTrack
from .linkparser import ParseError, parse
from .mediaserver import MediaServer
from .models import Resolved, TrackInfo

log = logging.getLogger("hibyloader.api")

class Api:
    def __init__(self, data_dir: Path | None = None,
                 resolver: Callable | None = None):
        self._cfg = Config(data_dir)
        self._resolver = resolver or spotify.resolve
        self._window = None
        self._index: library.LibraryIndex | None = None
        self._runner: JobRunner | None = None
        self._media: MediaServer | None = None
        self._job_active = False
        self._job_dest_rel: str | None = None
        self._job_meta: dict | None = None   # display info for rehydrating the job view
        self._staged_app: dict | None = None  # downloaded app update awaiting restart
        if self._cfg.card_root and Path(self._cfg.card_root).exists():
            self._scan(self._cfg.card_root)

    # -- wiring --
    def set_window(self, window) -> None:
        self._window = window

    def _emit(self, name: str, payload: dict) -> None:
        if self._window:
            self._window.evaluate_js(
                f"window.dispatchEvent(new CustomEvent('py:{name}', "
                f"{{detail: {json.dumps(payload)}}}))")

    # -- js_api surface --
    def pick_card_folder(self) -> dict:
        try:
            import webview
            dialog_kind = getattr(webview, "FileDialog", None)
            dialog_kind = dialog_kind.FOLDER if dialog_kind else webview.FOLDER_DIALOG
            sel = self._window.create_file_dialog(dialog_kind)
        except Exception as e:
            return {"error": f"Folder dialog failed: {e!r}"}
        if not sel:
            return {"cancelled": True}
        return self.set_card(sel[0] if not isinstance(sel, str) else sel)

    def set_card(self, path: str) -> dict:
        p = Path(path)
        try:
            (p / "Music").mkdir(parents=True, exist_ok=True)
            probe = p / "Music" / ".hlwrite"
            probe.write_text("", encoding="utf-8")
            probe.unlink()
        except OSError as e:
            return {"error": f"Folder is not writable: {e}"}
        self._cfg.card_root = str(p)
        self._cfg.save()
        self._scan(str(p))
        if self._media:
            self._media.set_root(self._music_root())
        return self.get_state()

    def _music_root(self) -> Path:
        return Path(self._cfg.card_root) / "Music"

    def _scan(self, root: str) -> None:
        self._index = library.scan(
            Path(root), progress_cb=lambda n: self._emit("scan_progress", {"n": n}))

    def get_state(self) -> dict:
        import shutil as _sh
        card = None
        if self._cfg.card_root:
            free = total = None
            try:
                du = _sh.disk_usage(self._cfg.card_root)
                free, total = du.free, du.total
            except OSError:
                pass
            drive = Path(self._cfg.card_root).drive
            card = {"path": self._cfg.card_root, "free": free, "total": total,
                    "removable": bool(drive) and eject.is_removable(drive),
                    "stats": self._index.stats() if self._index else None}
        from . import __version__
        return {"card": card, "version": __version__}

    def resolve_link(self, text: str) -> dict:
        try:
            ref = parse(text)
        except ParseError as e:
            return {"error": str(e), "retryable": False}
        try:
            res = self._resolver(ref)
        except Exception as e:
            log.warning("resolve failed for %s %s", ref.kind, ref.spotify_id, exc_info=True)
            return {"error": f"Could not load from Spotify: {e}", "retryable": True}
        payload = res.to_dict()
        for td, ti in zip(payload["tracks"], res.tracks):
            v = self._index.find_dupe(ti) if self._index else None
            td["dupe"] = v.verdict if v else "none"
            td["dupe_of"] = v.existing if v else ""
        if res.kind != "artist" and res.tracks:
            artist_guess = res.album_artist or (res.tracks[0].artists[0] if res.tracks[0].artists else "")
            suggestion = self._index.suggest_artist_folder(artist_guess) if self._index else None
            payload["suggested_artist_folder"] = suggestion or artist_guess
        return {"kind": res.kind, "payload": payload}

    def expand_release(self, album_id: str) -> dict:
        return self.resolve_link(f"https://open.spotify.com/album/{album_id}")

    def start_job(self, plan: dict) -> dict:
        if not self._cfg.card_root:
            return {"error": "No Micro SD Card selected"}
        tracks = [PlanTrack(track=TrackInfo(**t)) for t in plan["tracks"]]
        jp = JobPlan(artist_folder=plan["artist_folder"], album_folder=plan["album_folder"],
                     album_artist=plan.get("album_artist") or plan["artist_folder"],
                     year=plan.get("year"), genre=plan.get("genre", ""),
                     art_url=plan.get("art_url"), label=plan.get("label"), tracks=tracks)
        staging = self._cfg.data_dir / "staging"
        staging.mkdir(parents=True, exist_ok=True)
        joblog = diag.JobLog.create(self._cfg.data_dir, jp.album_folder)
        self._runner = JobRunner(
            jp, search=downloader.search, download=downloader.download,
            write_tags=tagger.write_tags, fetch_art=art.fetch_cover,
            fetch_lyrics=lyrics.fetch, card_root=Path(self._cfg.card_root),
            staging=staging, events=self._job_event, joblog=joblog)
        from .fsnames import fs_safe
        self._job_dest_rel = f"{fs_safe(jp.artist_folder)}/{fs_safe(jp.album_folder)}"
        self._job_meta = {"artist_folder": jp.artist_folder, "album_folder": jp.album_folder,
                          "art_url": jp.art_url}
        self._job_active = True
        log.info("job start: %s / %s, %d tracks, log %s", jp.artist_folder, jp.album_folder,
                 len(tracks), joblog.path)
        threading.Thread(target=self._run_and_rescan, daemon=True, name="job").start()
        return {"ok": True}

    def _run_and_rescan(self) -> None:
        self._runner.run()            # completion handling lives in _job_event

    def _job_event(self, name: str, payload: dict) -> None:
        """Runner events pass through here. job_done can fire more than once
        (retries after the job ended), and each time the card is rescanned."""
        if name != "job_done":
            return self._emit(name, payload)
        self._job_active = False
        log.info("job done: %s", {k: v for k, v in payload.items() if k != "failures"})
        self._emit(name, payload)
        if self._cfg.card_root:
            try:
                self._scan(self._cfg.card_root)   # keep dupe index fresh (FR-7.2)
            except Exception:
                log.warning("post-job rescan failed", exc_info=True)
            self._emit("library_refreshed", {})   # UI re-renders Library (FR-B1.4)

    # ---- recovery & diagnostics (spec 2026-12-17) ----

    def retry_track(self, sid: str, url: str = "") -> dict:
        if not self._runner:
            return {"error": "No job to retry."}
        url = (url or "").strip()
        if url and not url.lower().startswith(("http://", "https://")):
            return {"error": "That doesn't look like a link — paste a full YouTube URL."}
        self._job_active = True
        if not self._runner.retry(sid, url or None):
            self._job_active = self._runner.is_active()
            return {"error": "Only failed or skipped tracks can be retried."}
        return {"ok": True}

    def retry_failed(self) -> dict:
        if not self._runner:
            return {"error": "No job to retry."}
        sids = [t["sid"] for t in self._runner.snapshot()["tracks"] if t["status"] == "failed"]
        self._job_active = True
        n = sum(1 for sid in sids if self._runner.retry(sid))
        if not n:
            self._job_active = self._runner.is_active()
        return {"ok": True, "count": n}

    def track_details(self, sid: str) -> dict:
        if not self._runner:
            return {"error": "No job."}
        t = next((t for t in self._runner.snapshot()["tracks"] if t["sid"] == sid), None)
        if not t:
            return {"error": "Unknown track."}
        return {"text": diag.track_details(t), "hint": diag.describe(t["code"])["hint"]
                if t["code"] else ""}

    def copy_text(self, text: str) -> dict:
        return {"ok": diag.copy_text(text)}

    def search_youtube(self, sid: str) -> dict:
        import webbrowser
        from urllib.parse import quote_plus
        pt = next((p for p in (self._runner.plan.tracks if self._runner else [])
                   if p.track.spotify_id == sid), None)
        if not pt:
            return {"error": "Unknown track."}
        q = f"{pt.track.artists[0] if pt.track.artists else ''} {pt.track.title}".strip()
        webbrowser.open(f"https://www.youtube.com/results?search_query={quote_plus(q)}")
        return {"ok": True}

    def open_logs(self) -> dict:
        import os
        d = diag.logs_dir(self._cfg.data_dir)
        d.mkdir(parents=True, exist_ok=True)
        try:
            os.startfile(d)          # Explorer
        except Exception as e:
            return {"error": f"Could not open {d}: {e}"}
        return {"ok": True, "path": str(d)}

    def log_client_error(self, message: str, where: str = "") -> dict:
        logging.getLogger("hibyloader.ui").error("%s %s", message, where)
        return {"ok": True}

    def choose_candidate(self, sid: str, url_or_empty: str) -> dict:
        if self._runner:
            self._runner.answer(sid, url_or_empty or None)
        return {"ok": True}

    def get_job(self) -> dict:
        """The current or last job, for a UI that (re)loads mid-job. None once
        the user has dismissed it with New link."""
        if not self._runner or not self._job_meta:
            return {"job": None}
        return {"job": {**self._job_meta, "active": self._job_active,
                        **self._runner.snapshot()}}

    def dismiss_job(self) -> dict:
        if not self._job_active:
            self._job_meta = None
        return {"ok": True}

    def cancel_job(self) -> dict:
        if self._runner:
            self._runner.cancel()
        return {"ok": True}

    # ---- self-update (plan 2026-09-13) ----

    def check_updates(self) -> dict:
        from . import __version__
        yt = {"current": updates.active_ytdlp_version()}
        try:
            info = updates.check_pypi()
            yt["latest"] = info["version"]
            yt["update_available"] = updates.is_newer(info["version"], yt["current"])
        except Exception as e:
            yt["error"] = f"Could not reach PyPI: {e}"
        app = {"current": __version__, **updates.check_app_latest()}
        app["update_available"] = bool(app.get("latest")) and \
            updates.is_newer(app["latest"], __version__)
        app["size"] = (app.get("asset") or {}).get("size", 0)
        reason = self._cannot_install_reason() if app["update_available"] else None
        app["can_install"] = app["update_available"] and bool(app.get("asset")) and not reason
        if app["update_available"] and reason:
            app["install_note"] = reason
        return {"app": app, "yt_dlp": yt}

    # ---- app self-update (plan 2026-12-17-app-self-update.md) ----

    @staticmethod
    def _install_dir() -> Path | None:
        """The folder holding HibyLoader.exe; None when running from source."""
        return Path(sys.executable).parent if getattr(sys, "frozen", False) else None

    def _cannot_install_reason(self) -> str | None:
        d = self._install_dir()
        if d is None:
            return "Updates install from the packaged app, not from source."
        try:
            probe = d / ".hl-write-test"
            probe.write_text("", encoding="utf-8")
            probe.unlink()
        except OSError:
            return f"Can't write to {d}; move HiBy Loader to a folder you own."
        return None

    def download_app_update(self) -> dict:
        """Download, verify and stage the latest release. Emits
        app_update_progress events; the install happens on restart."""
        if self._job_active:
            return {"error": "A download job is running — wait for it to finish."}
        from . import __version__
        info = updates.check_app_latest()
        if not info.get("latest") or not updates.is_newer(info["latest"], __version__):
            return {"error": "HiBy Loader is already up to date."}
        if (self._staged_app or {}).get("version") == info["latest"]:
            return {"ok": True, "version": info["latest"]}        # already downloaded
        upd = self._cfg.data_dir / "update"
        try:
            zp = updates.download_app(
                info, upd / "download",
                lambda pct: self._emit("app_update_progress", {"pct": round(pct, 1)}))
            self._emit("app_update_progress", {"pct": 100, "stage": "unpacking"})
            staged = updates.stage_app(zp, upd / "staged")
            zp.unlink(missing_ok=True)
        except Exception as e:
            log.warning("app update download failed", exc_info=True)
            return {"error": str(e)}
        self._staged_app = {"version": info["latest"], "dir": staged}
        log.info("app update %s staged at %s", info["latest"], staged)
        return {"ok": True, "version": info["latest"]}

    def install_app_update(self) -> dict:
        """Hand off to the helper, then close: it swaps the files once this
        process exits, starts the new version, and rolls back on failure."""
        import os
        from . import __version__
        reason = self._cannot_install_reason()
        if reason:
            return {"error": reason}
        if not self._staged_app:
            return {"error": "Download the update first."}
        if self._job_active:
            return {"error": "A download job is running — wait for it to finish."}
        self._emit("stop_playback", {"paths": []})
        if self._media:
            self._media.stop()
            self._media = None
        try:
            updates.launch_update_helper(
                self._install_dir(), self._staged_app["dir"], self._cfg.data_dir,
                new_version=self._staged_app["version"], old_version=__version__,
                wait_pid=os.getpid())
        except Exception as e:
            log.warning("could not start the update helper", exc_info=True)
            return {"error": f"Could not start the installer: {e}"}
        log.info("installing %s: helper started, closing", self._staged_app["version"])
        if self._window:
            threading.Timer(0.6, self._window.destroy).start()   # let this call return first
        return {"ok": True}

    def update_ytdlp(self) -> dict:
        if self._job_active:
            return {"error": "A download job is running — wait for it to finish."}
        try:
            out = updates.update_ytdlp(self._cfg.data_dir)
        except Exception as e:
            log.warning("yt-dlp update failed", exc_info=True)
            return {"error": str(e)}
        log.info("yt-dlp updated to %s", out["version"])
        return {"ok": True, "version": out["version"]}

    def startup_update_check(self) -> None:
        """Silent background check shortly after launch (called from a daemon
        thread in main.py); only speaks when there is something to say."""
        import time
        from . import __version__
        time.sleep(2.5)
        result = updates.read_update_result(self._cfg.data_dir)
        if result:
            log.info("last update: %s", result)
            if result.get("status") == "ok":
                self._emit("toast", {"message": f"Updated to HiBy Loader {result.get('to')}",
                                     "ok": True})
            else:
                self._emit("toast", {"error": f"The update to {result.get('to')} didn't work "
                                              f"({result.get('reason')}), so you're still on "
                                              f"{__version__}. Details: Open logs → update.log"})
        try:
            app = updates.check_app_latest()
            if app.get("latest") and updates.is_newer(app["latest"], __version__):
                self._emit("update_available", {
                    "component": "HiBy Loader", "current": __version__, "latest": app["latest"]})
        except Exception:
            log.warning("app update check failed", exc_info=True)
        try:
            info = updates.check_pypi()
            current = updates.active_ytdlp_version()
            if updates.is_newer(info["version"], current):
                self._emit("update_available", {
                    "component": "yt-dlp", "current": current, "latest": info["version"]})
        except Exception:
            log.warning("yt-dlp update check failed", exc_info=True)

    def open_external(self, url: str) -> dict:
        import webbrowser
        if url.startswith("https://"):
            webbrowser.open(url)
        return {"ok": True}

    def eject_card(self) -> dict:
        if not self._cfg.card_root:
            return {"error": "No Micro SD Card selected"}
        if self._job_active:
            return {"error": "A download job is still writing to the Micro SD Card."}
        drive = Path(self._cfg.card_root).drive
        self._emit("stop_playback", {"paths": []})
        if self._media:                    # close streaming sockets/handles
            self._media.stop()
            self._media = None
        import time
        time.sleep(0.4)
        try:
            eject.eject_drive(drive)
        except eject.EjectError as e:
            log.warning("eject failed: %s", e)
            return {"error": str(e)}
        self._index = None
        return {"ok": True}

    # ---- Library browser (specs 2026-07-07-hiby-library-browser-*) ----

    def rescan_library(self) -> dict:
        """Force a fresh scan (open_library serves the cached index)."""
        if not self._cfg.card_root:
            return {"error": "No Micro SD Card selected"}
        self._scan(self._cfg.card_root)
        return self.open_library()

    def open_library(self) -> dict:
        if not self._cfg.card_root:
            return {"error": "No Micro SD Card selected"}
        if self._media is None:
            self._media = MediaServer(self._music_root())
            self._media.start()
        else:
            self._media.set_root(self._music_root())
        if self._index is None:
            self._scan(self._cfg.card_root)
        by_artist: dict[str, list] = {}
        for e in self._index.entries:
            by_artist.setdefault(e.artist_folder, []).append(e)
        artists = []
        for name in sorted(by_artist, key=str.lower):
            es = by_artist[name]
            albums = sorted({e.album_folder for e in es})
            art_rel = None
            for alb in albums:
                c = self._music_root() / name / alb / "cover.jpg"
                if c.exists():
                    art_rel = f"{name}/{alb}/cover.jpg"
                    break
            artists.append({"name": name, "albums": len(albums),
                            "tracks": len(es), "art_rel": art_rel})
        return {"server_port": self._media.port, "artists": artists,
                "health": self._health()}

    def _health(self) -> dict:
        es = self._index.entries if self._index else []
        albums = {(e.artist_folder, e.album_folder) for e in es}
        missing_cover = [f"{a}/{b}" for a, b in sorted(albums)
                         if not (self._music_root() / a / b / "cover.jpg").exists()]
        gaps = []
        for a, b in sorted(albums):
            nums = sorted(e.number for e in es
                          if (e.artist_folder, e.album_folder) == (a, b) and e.number)
            if nums and nums != list(range(nums[0], nums[0] + len(nums))):
                gaps.append(f"{a}/{b}")
        return {
            "junk": len(self._index.junk) if self._index else 0,
            "missing_art": sum(1 for e in es if not e.has_art),
            "lyrics_none": sum(1 for e in es if e.lyrics == "none"),
            "lyrics_plain": sum(1 for e in es if e.lyrics == "plain"),
            "missing_cover": missing_cover,
            "number_gaps": gaps,
            "tiny_files": [e.path for e in es if e.size_bytes < 100_000],
        }

    def get_album(self, artist: str) -> dict:
        if not self._index:
            return {"error": "library not scanned"}
        albums: dict[str, list] = {}
        for e in self._index.entries:
            if e.artist_folder == artist:
                albums.setdefault(e.album_folder, []).append(e)
        out = []
        for name in sorted(albums, key=str.lower):
            es = sorted(albums[name], key=lambda e: (e.number, e.path))
            cover = self._music_root() / artist / name / "cover.jpg"
            out.append({
                "name": name,
                "cover_rel": f"{artist}/{name}/cover.jpg" if cover.exists() else None,
                "year": None,
                "tracks": [{
                    "title": e.title, "number": e.number, "path": e.path,
                    "duration_s": e.duration_s, "size_bytes": e.size_bytes,
                    "has_art": e.has_art, "lyrics": e.lyrics,
                } for e in es],
            })
        return {"artist": artist, "albums": out}

    def media_url(self, rel: str) -> str:
        from urllib.parse import quote
        port = self._media.port if self._media else 0
        return f"http://127.0.0.1:{port}/{quote(rel.replace(chr(92), '/'))}"

    def get_lyrics(self, rel: str) -> dict:
        p = (self._music_root() / rel).with_suffix(".lrc")
        if not p.exists():
            return {"synced": False, "lines": []}
        return lrc.parse(p.read_text(encoding="utf-8", errors="replace"))

    def get_embedded_art(self, rel: str):
        try:
            from mutagen.mp4 import MP4
            import base64
            m = MP4(self._music_root() / rel)
            cover = (m.tags or {}).get("covr")
            if cover:
                return "data:image/jpeg;base64," + base64.b64encode(bytes(cover[0])).decode()
        except Exception:
            pass
        return None

    def _guard_fileop(self, rels: list[str]):
        if self._job_active and self._job_dest_rel:
            dest = self._job_dest_rel.lower()
            for rel in rels:
                r = rel.replace("\\", "/").lower()
                if dest.startswith(r) or r.startswith(dest):
                    return {"error": "A download job is writing to that folder — wait for it to finish."}
        self._emit("stop_playback", {"paths": rels})
        return None

    def _fileop(self, rels: list[str], fn):
        err = self._guard_fileop(rels)
        if err:
            return err
        try:
            result = fn()
        except (libfs.LibFsError, OSError) as e:
            log.warning("file operation on %s failed: %s", rels, e)
            return {"error": str(e)}
        log.info("file operation on %s: %s", rels, result)
        self._scan(self._cfg.card_root)
        return result

    def plan_delete(self, rels: list[str]) -> dict:
        try:
            return libfs.plan_delete(self._music_root(), rels)
        except libfs.LibFsError as e:
            return {"error": str(e)}

    def delete_paths(self, rels: list[str]) -> dict:
        return self._fileop(rels, lambda: libfs.delete(self._music_root(), rels))

    def rename_track(self, rel: str, new_title: str) -> dict:
        return self._fileop([rel], lambda: libfs.rename_track(self._music_root(), rel, new_title))

    def rename_folder(self, rel: str, new_name: str, level: str) -> dict:
        return self._fileop([rel], lambda: libfs.rename_folder(self._music_root(), rel, new_name, level))

    def clean_junk(self) -> dict:
        return self._fileop([], lambda: libfs.clean_junk(self._music_root()))
