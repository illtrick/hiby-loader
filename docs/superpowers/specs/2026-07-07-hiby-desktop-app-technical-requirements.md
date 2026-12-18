# HiBy Loader — Technical Requirements & Test Plan

**Date:** 2026-07-07
**Status:** Draft for review
**Companion doc:** `2026-07-07-hiby-desktop-app-functional-requirements.md`

---

## 1. Stack decision

**Recommended: Python 3.12 + pywebview GUI, packaged with PyInstaller.**

Rationale and alternatives considered:

| Option | Verdict |
|--------|---------|
| **Python + pywebview (HTML/JS UI over Edge WebView2)** — recommended | Reuses the proven pipeline code (requests/mutagen/pillow/yt-dlp are all Python). WebView2 is a built-in Windows 11 component and ships with Edge on Win10, so the bundle stays lean while the UI can render cover-art grids, progress lists, and candidate pickers properly. |
| Python + tkinter/CustomTkinter | Zero runtime dependency beyond the bundle, but building an art-heavy review/disambiguation UI in tkinter is slow to develop and clunky to use. Kept as fallback if WebView2 proves unreliable. |
| Tauri/Electron + Node | Best-in-class UI, but the entire pipeline would be rewritten or awkwardly bridged to Python subprocesses; Electron alone is ~200 MB. Rejected. |
| C#/.NET WPF | Clean native result but a full rewrite of scraping/scoring/tagging logic and a second language to maintain. Rejected. |

TR-1.1 GUI: pywebview ≥ 5.x using the EdgeChromium (WebView2) backend; single-window app; frontend is static HTML/CSS/JS bundled as data files (no Node build step — vanilla JS, one page, view-switching via JS).
TR-1.2 On startup, if the WebView2 runtime is missing (rare; Win10 without Edge updates), show a native message box linking Microsoft's Evergreen Runtime installer rather than crashing.
TR-1.3 Backend↔frontend bridge: `js_api` object exposing the API in §4; backend→frontend push via `window.evaluate_js` event dispatch (JSON payloads).

## 2. Packaging & portability

TR-2.1 PyInstaller **onedir** build (onefile self-extracts to %TEMP% on every launch — slower start and less honest portability). Distributed as a zip:

```
HibyLoader\
├─ HibyLoader.exe
├─ _internal\            (PyInstaller runtime, Python stdlib, wheels)
├─ tools\
│  ├─ ffmpeg.exe         (gyan.dev "essentials" build, pinned version)
│  └─ ffprobe.exe
├─ ui\                   (index.html, app.css, app.js)
└─ data\                 (created at runtime: config.json, jobs\, logs\, staging\)
```

TR-2.2 yt-dlp used **as a Python library** (`import yt_dlp`), not a subprocess exe — it packs cleanly under PyInstaller and yields progress hooks natively.
TR-2.3 ffmpeg/ffprobe invoked via `tools\` path passed to yt-dlp's `ffmpeg_location`; never PATH-dependent.
TR-2.4 All writes confined to `data\` (config/jobs/logs), OS temp (staging), and the user-chosen card path. `data\staging` default; fall back to `%TEMP%` if the app folder is read-only (e.g. run from read-only media) — config then also falls back with a visible "settings won't persist" notice.
TR-2.5 Pinned versions in `requirements.lock`; yt-dlp pin reviewed at build time (it rots fastest).
TR-2.6 Build script `build.ps1`: venv → pip install → pyinstaller spec → smoke-launch → zip. Target bundle ≤ 220 MB unzipped.

## 3. Module architecture

Single package `hibyloader/`, each module independently testable, no module imports the GUI:

| Module | Responsibility | Key interface |
|--------|----------------|---------------|
| `linkparser` | Normalize pasted text → `(kind, spotify_id)` | `parse(text) -> LinkRef \| ParseError` |
| `spotify` | Fetch+parse embed pages (album/playlist/track) and artist-page `initialState` (base64+JSON) → dataclasses | `resolve(ref) -> Album \| Playlist \| Artist \| Track` |
| `library` | Scan card `Music\` tree (tags via mutagen, filename fallback) → index | `scan(root, progress_cb) -> LibraryIndex`; `find_dupe(track) -> DupeVerdict` |
| `norm` | Shared normalization + similarity (stdlib `difflib`, no new dep) | `normalize(s)`, `similarity(a, b) -> float` |
| `matcher` | YouTube search (yt_dlp) + scoring + margin rule | `find_candidates(track) -> ScoredCandidates` (`.decision`: auto / ask / none) |
| `downloader` | yt_dlp download to staging, progress hooks, bounded 403 retries | `download(url, dest, progress_cb) -> Path` |
| `tagger` | MP4 tags + cover embed (mutagen) | `write_tags(path, meta, cover_jpeg)` |
| `art` | Fetch Spotify art URL, resize ≤500 px / <150 KB (pillow) | `prepare_cover(url) -> bytes` |
| `lyrics` | lrclib client (get exact → search fallback; synced preferred) | `fetch(artist, title, album, dur) -> LyricsResult` |
| `jobs` | Job state machine, worker pool, persistence, card copy+verify | `JobRunner(job, index, events_cb)` |
| `fsnames` | FAT sanitization (port of `fs_safe`, plus trailing-dot/space trim) | `fs_safe(s)` |
| `config` | Load/save `data\config.json` | `Config.load()/save()` |
| `api` | The pywebview `js_api` facade wiring modules to the UI | §4 |

Scraping fragility is quarantined: **only `spotify` touches Spotify markup**, and it parses to plain dataclasses so a layout change is a one-module fix (mirrors how `config.py` isolates machine specifics today).

## 4. Backend↔UI API (js_api surface)

```
pick_card_folder()                 -> {path, stats} | {error}
get_state()                        -> {card, last_job, version}
resolve_link(text)                 -> {kind, payload} | {error, retryable}
expand_release(album_id)           -> {album}                     # artist flow
start_job(plan)                    -> {job_id}                    # plan = edited names + checked track list
choose_candidate(job_id, track_id, url_or_skip)
cancel_job(job_id)
open_external(url)                 # candidate preview in default browser
```

Events pushed to JS: `job_progress` (per-track status/percent), `needs_pick`
(candidate list), `job_done` (summary), `scan_progress`, `toast` (errors).

## 5. Matching & scoring (normative)

TR-5.1 `normalize(s)`: lowercase → Unicode NFKD, drop combining marks → remove
`(...)`/`[...]` groups → drop `feat./ft./featuring …` clause → non-alphanumerics
to spaces → collapse whitespace.
TR-5.2 `similarity(a, b)`: `difflib.SequenceMatcher(None, na, nb).ratio()` where
`na, nb = normalize(a), normalize(b)`; plus token-set containment shortcut (all
tokens of the shorter in the longer → min 0.90). No fuzzy-matching dependency;
stdlib is sufficient at this scale (hundreds of comparisons, not millions).

TR-5.3 YouTube candidate score (extends the proven CLI heuristic):
- Channel: `- Topic` +25; uploader contains artist name (normalized) +20; uploader is the release label +20; "official" in channel +5.
- Title: exact normalized match +15; containment +8; else `similarity*10` rounded.
- Duration vs Spotify: ≤3 s +15; ≤8 s +8; ≤20 s +2; else −10.
- Negative terms (karaoke, cover, live, tutorial, 8-bit, nightcore, slowed, sped up, reaction, sing-along, piano, music box, 1 hour, …): −10 to −25 each.

TR-5.4 Decision rule: **auto** if best ≥ 25 **and** (best − runnerUp) ≥ 8;
**ask** if best ≥ 5 otherwise; **none/fail** below that. (The margin rule is new;
it would have caught the Takedown lyric-video tie.)

TR-5.5 Duplicate verdicts (`library.find_dupe`): artist-sim ≥ 0.85 gates the
comparison; then title-sim ≥ 0.92 (with duration within 5 s when known) →
`certain`; 0.80–0.92 → `maybe` (user decides, FR-6.3); else `none`. Artist
folder reuse (FR-6.4): destination = existing folder when artist-sim ≥ 0.85,
choosing the highest-similarity folder.

## 6. Concurrency & job model

TR-6.1 Pipeline stages per track: `resolve → search → (auto|ask) → download →
tag → lyrics → copy+verify`. A `ThreadPoolExecutor(max_workers=3)` runs tracks
independently (I/O-bound); **downloads throttled to 2 concurrent** via semaphore
(politeness + bandwidth); lyrics/art fetches unthrottled.
TR-6.2 "ask" tracks park in a queue without occupying a worker; user answers
re-enqueue them. Job completes only when no track is parked or in flight.
TR-6.3 Job state persisted to `data\jobs\<id>.json` on every transition
(write-temp-then-rename); crash recovery = FR-7.2's resume-by-dedupe (no
mid-track resume in v1).
TR-6.4 Cancellation: cooperative flag checked between stages; yt-dlp in-flight
download aborted via its progress-hook exception mechanism; staging files
deleted; card untouched (copy+verify is atomic-ish: copy to `<name>.part` on
card, verify hash, rename).
TR-6.5 GUI thread never blocks: all api calls that do I/O run on worker threads
and return via events.

## 7. Error handling taxonomy

| Class | Examples | Behavior |
|-------|----------|----------|
| User-recoverable | bad link, card removed, read-only card | Inline message + retry affordance (FR-1.3, FR-2.6) |
| Transient | YouTube 403/429, network blips, lrclib timeouts | Auto-retry ×3, backoff 5/15/45 s, then per-track Failed with reason (FR-7.3) |
| Content | no search results, no lyrics, region-blocked | Per-track status; job continues (FR-4.4, FR-5.4) |
| Environmental | WebView2 missing, ffmpeg missing/corrupt | Startup self-check with actionable dialog (TR-1.2) |
| Bug/unexpected | any uncaught exception | Caught at worker boundary → track Failed + stack trace to `data\logs\`, never a process crash |

TR-7.1 Startup self-check: ffmpeg/ffprobe run `-version`, staging writable,
config readable → any failure = dialog before UI loads.
TR-7.2 Logs: rotating per-job log `data\logs\job-<id>.log` (FR-7.4) + one app log.

## 8. Test plan

Test framework: **pytest**, tests in `tests/`, fixtures (recorded HTML/JSON
payloads, tiny sample m4a) in `tests/fixtures/`. Network- and yt-dlp-touching
code is injected via interfaces so unit tests run offline and fast.

### 8.1 Unit tests (offline, run on every change)

| Area | Cases |
|------|-------|
| `linkparser` | every accepted URL form (FR-2.1), si/intl variants, spotify: URIs, rejects (podcast, garbage, empty); property: parse→rebuild id round-trips |
| `norm` | diacritics, feat-clauses, "(Remastered 2011)", punctuation, token-containment shortcut; similarity symmetry |
| `spotify` parsers | recorded fixture pages: album (16-track Raffi), playlist (100-cap Today's Top Hits), artist initialState (HUNTR/X, base64), track; deleted/404 page → ParseError; **fixtures include the exact pages captured 2026-07-07** |
| `matcher` scoring | table-driven: Topic-channel win, label-channel win (Takedown regression, AT-4.e), lyric-video tie → `ask` (margin rule), karaoke penalty, no-results → `none`; threshold boundary values 24/25, margin 7/8 |
| `library.find_dupe` | certain/maybe/none bands incl. AT-6.a/b cases; artist-folder reuse choice (AT-6.c); duration gate |
| `fsnames` | AT-5.e cases, trailing dots/spaces, reserved-char table, empty result guard |
| `tagger` | writes+rereads all tag atoms on a 1-second fixture m4a; cover embed size |
| `art` | oversize source → ≤500 px and <150 KB; non-JPEG source rejected |
| `lyrics` | mocked lrclib: exact hit, search fallback synced>plain, none, timeout → retryable |
| `jobs` state machine | transitions incl. ask-park/resume, cancel mid-stage, persistence file schema round-trip, copy+verify rename-on-card protocol (against a temp dir standing in for the card) |

### 8.2 Integration tests (live network, run before release / on demand)

- **Scrape contract**: live fetch of one album, one playlist, one artist page →
  parsers still produce complete dataclasses (early warning for Spotify layout
  changes; failure here = fix `spotify` module, not callers).
- **lrclib contract**: known synced-lyrics track returns timestamps.
- **End-to-end mini-job**: 2-track public-domain-ish album → staging → temp
  "card" dir; asserts files, tags, art size, lrc, hash verification, summary.
- **yt-dlp smoke**: search + download one known Topic-channel track.

### 8.3 Packaged-app tests (per release build)

- AT-8.a on a clean Windows 11 VM (no dev tools): full album job.
- Startup self-check triggers correctly with `tools\ffmpeg.exe` renamed away.
- Process-write audit (AT-8.c) with Process Monitor.
- Manual GUI script covering AT-1.x, AT-2.x, AT-3.x, AT-4.b/c/d, AT-5.d, AT-7.a.

### 8.4 Regression anchors

The two real defects seen in this project become permanent tests: the Takedown
label-vs-lyric-video tie (margin rule) and the 100-track playlist truncation
warning.

## 9. Technical risks

| Risk | Likelihood | Mitigation |
|------|-----------|------------|
| Spotify markup/`initialState` schema changes | Medium, ongoing | Quarantined parser + contract tests (§8.2); parsers fail soft to FR-2.6 error path |
| YouTube JS-challenge requiring Deno (`--remote-components ejs:github` equivalent) | Low today, rises over time | v1 ships without Deno; if challenge errors appear, drop `deno.exe` into `tools\` — downloader detects and uses it (design the hook now, bundle later) |
| PyInstaller antivirus false positives | Low-medium | onedir (not onefile) reduces heuristic flags; document SmartScreen "More info → Run anyway"; optional code-signing later |
| WebView2 absent on old Win10 | Low | TR-1.2 dialog + link; tkinter fallback explicitly out of scope v1 |
| yt-dlp version rot | Certain over months | Pinned at build; "check for tool updates" button out of scope v1, re-zip releases instead |
| Playlist >100 tracks | Certain for big playlists | Warned in UI (FR-2.3); Exportify-CSV import is the designed v2 escape hatch |

## 10. Suggested build order (for the implementation plan)

1. Core pure modules + tests: `norm`, `fsnames`, `linkparser` (fast, offline).
2. `spotify` parsers against recorded fixtures (capture fixtures first).
3. `library`, `matcher`, `lyrics`, `art`, `tagger` (+ fixture m4a).
4. `jobs` runner against a temp-dir card, fake downloader.
5. Real `downloader` (yt_dlp) + integration smoke.
6. GUI (`ui\` + `api`) wired to real backend.
7. PyInstaller packaging + clean-VM validation.

Each step lands with its tests green before the next starts (TDD per step).
