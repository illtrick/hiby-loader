# Self-Update Implementation Plan (branch: feat/self-update)

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:executing-plans.

**Goal:** Check-for-updates + self-update for the components that rot, per the
0.2.2 incident (bundled yt-dlp went stale → mass YouTube 403s).

**Strategy per component:**
- **yt-dlp** (rots fastest, pure-Python): hot-update. Fetch latest from PyPI
  (JSON API), sha256-verify the `py3-none-any` wheel, extract the `yt_dlp/`
  package into `data\packages\`, and activate it via a targeted
  `sys.meta_path` finder inserted ahead of PyInstaller's FrozenImporter
  (plain `sys.path` precedence loses to the frozen archive). Purge
  `yt_dlp*` from `sys.modules` after swap — the downloader imports lazily
  per call, so the update takes effect without restart. Rollback kept
  (`packages.old`) and auto-restored if the new copy fails to import.
- **App**: check-only. GitHub latest-release API, best-effort (private repo →
  graceful "unavailable" note); newer version links to the releases page.
- **ffmpeg**: no updater — churns rarely; new app builds carry it.

**Tasks (TDD):**
- U1 `updates.py`: `parse_version`/`is_newer`; `check_pypi` (wheel url +
  sha256); `install_wheel_bytes` (verify, unsafe-path guard, atomic-ish swap
  with `.old` rollback); `activate` (ShadowFinder on meta_path);
  `purge_modules`; `update_package` (fetch→install→activate→purge→smoke
  import→rollback on failure); `update_ytdlp` wrapper; `check_app_latest`.
  Tests use a synthetic `fakepkg` wheel; live PyPI check marked `live`.
- U2 api: `check_updates()` (component versions + availability),
  `update_ytdlp()` (job-active guard), `startup_update_check()` (silent;
  emits `update_available` event). Tests with injected getter.
- U3 main.py: `updates.activate(default_data_dir())` before anything can
  import yt_dlp; post-load daemon thread runs the silent startup check
  (thread spawn only in the event handler — no COM access, per the deadlock
  lesson).
- U4 UI: version + "Check for updates" line under the paste hero; results
  modal with per-component rows and an Update button for yt-dlp; ok-toast on
  the startup check when an update exists; job summaries with repeated 403
  failures point at the updater.
- U5 Full suite; packaged build smoke (frozen-shadowing is the risky bit);
  push branch.
