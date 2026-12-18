# Library Browser & Player Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Library mode in HiBy Loader: browse card music with art, play/seek tracks with synced-lyric highlighting, health badges, and delete/rename/junk-cleanup file management.

**Architecture:** Extends the shipped app. New pure modules (`lrc`, `mediaserver`, `libfs`) + health fields in `library` + api endpoints + UI Library mode with a persistent `<audio>` player fed by a loopback Range server (spike-validated 2026-07-07; `file://` is blocked in WebView2). Specs: `docs/superpowers/specs/2026-07-07-hiby-library-browser-{functional,technical}-requirements.md`.

**Tech Stack:** Python 3.12 stdlib (http.server, mutagen already present), pytest, vanilla JS.

**Conventions:** run from `app\`; `python -m pytest tests -q -m "not live"` green before every commit; branch `feat/hiby-loader` (continues the app branch); commits `feat|test|fix: ...` + Claude trailer.

### Task L1: `lrc` parser (TR-L)
Files: `app/hibyloader/lrc.py`, `app/tests/test_lrc.py`
- [ ] Tests: `[01:02.34] line` → synced with (62.34, "line"); forms `[mm:ss]`, `[mm:ss.x]`, `[mm:ss.xxx]`; multi-stamp `[00:12.00][00:44.00] chorus` → two entries; metadata `[ar:X]` skipped; plain text → synced=False, lines kept; empty → synced=False, no lines; CRLF tolerated; lines sorted by time.
- [ ] Implement `parse(text) -> dict` with `_STAMP = re.compile(r"\[(\d+):(\d{2}(?:\.\d{1,3})?)\]")`; a line's stamps are stripped, remainder is the text; metadata = stamp-less `[tag:...]` at line start.
- [ ] Green → commit `feat: lrc parser`.

### Task L2: `library` health fields + junk exclusion (TR-I, fixes live bug)
Files: `app/hibyloader/library.py` (modify), `app/tests/test_library.py` (extend)
- [ ] Tests: `._01 - X.m4a` and `.DS_Store` in a fake card are not counted (regression AT-B3.c); entries expose `has_art` (False for fake bytes), `lyrics` ("synced"/"plain"/"none" from a sidecar written in-test), `size_bytes`, `number` (3 for `03 - Baby Beluga.m4a`); `scan(root, subtree="Raffi")` touches only that artist folder (assert via entries).
- [ ] Implement: shared `JUNK_PATTERNS` constant (`._*`, `.DS_Store`, `Thumbs.db`, `desktop.ini`), skip in glob loop; `Entry` gains fields; `has_art` via `"covr" in m.tags`; lyrics via `lrc.parse` on sidecar; `scan(..., subtree: str | None)` narrows the glob; junk files counted separately into `LibraryIndex.junk` (list of rel paths).
- [ ] Green (all existing tests too) → commit `fix: exclude junk from scan; health fields`.

### Task L3: `mediaserver` (TR-M)
Files: `app/hibyloader/mediaserver.py`, `app/tests/test_mediaserver.py`
- [ ] Tests (real socket, ephemeral port, tmp music dir): GET full file 200 + right bytes/type; `Range: bytes=10-19` → 206, `Content-Range: bytes 10-19/<size>`, 10 bytes; open-ended `bytes=100-`; HEAD 200 no body; `../secret`, `%2e%2e%2f`, absolute → 403/404 (never escapes root); dotfile `._x.m4a` → 404; POST → 405; `.lrc` → text/plain utf-8; `set_root()` re-roots live.
- [ ] Implement `MediaServer(root)`: `start() -> port`, `stop()`, `set_root(path)`; handler subclasses `BaseHTTPRequestHandler` (not Simple*, we do our own path resolve against `self.server.media_root` via `Path.resolve()` prefix check); chunked copy, handles closed promptly (TR-M4).
- [ ] Green → commit `feat: loopback media server with Range support`.

### Task L4: `libfs` file operations (TR-F)
Files: `app/hibyloader/libfs.py`, `app/tests/test_libfs.py`
- [ ] Tests (tmp card with real tagged m4as copied from `tone.m4a`): `plan_delete` counts files+bytes incl. lrc pairing; `delete` track removes m4a+lrc; folder delete recursive; `rename_track` renames m4a+lrc, title tag = unsanitized, filename sanitized (AT-B6.d); `rename_folder(album)` renames dir + rewrites `©alb` in all files; `rename_folder(artist)` rewrites `©ART`/`aART` only where equal to old name; case-only rename works (two-step); collision → `LibFsError`, fs untouched; `../` escape → `LibFsError`; `find_junk`/`clean_junk` idempotent.
- [ ] Implement per TR-F1..F4; all ops take `(music_root, rel_path, ...)`; `_resolve(root, rel)` guard shared by all.
- [ ] Green → commit `feat: libfs delete/rename/junk operations`.

### Task L5: api endpoints (TR-A)
Files: `app/hibyloader/api.py` (extend), `app/tests/test_api.py` (extend)
- [ ] Tests (fake card tmp dir): `open_library()` returns port + artists list + health rollup (junk count present); `get_album("Raffi")` payload has albums→tracks with health fields; `media_url` quotes spaces; `get_lyrics` returns parse result; `delete`/`rename_track`/`rename_folder`/`clean_junk` mutate fs and refresh index; ops on a folder matching a fake running job's dest → `{"error": ...}` (TR-F5); `get_embedded_art` returns data URL for a covr-tagged file, null otherwise.
- [ ] Implement: lazy `MediaServer` singleton in Api; health rollup computed from index entries + per-album cover.jpg/`number` gaps; playback-stop event `py:stop_playback` emitted before mutating ops.
- [ ] Green → commit `feat: library api endpoints`.

### Task L6: UI — Library mode, player, lyrics, file ops
Files: `app/ui/index.html`, `app/ui/app.css`, `app/ui/app.js`, `app/main.py` (no changes expected)
- [ ] Header gains mode tabs `Add music | Library` (steps nav shows only in Add-music mode). Library view: breadcrumb + search box; artist grid → album grid → track table (badges: art ✓/—, ♪ synced / plain / —; size; duration). Health summary card at library root with clean-junk button.
- [ ] Persistent player bar (hidden until first play): art thumb, title—artist, prev/play/next, elapsed/total, seek bar, keyboard space/←/→. Single `<audio>` outside view containers; auto-advance on `ended`.
- [ ] Lyrics panel beside track table while playing: synced → highlight current line on `timeupdate`, click line → seek; plain → static + label; none → explicit state.
- [ ] File ops: per-row ⋯ menu (rename, delete) + folder-level actions; confirm dialog rendered from `plan_delete`; rename inline input with live `fsSafe` preview; all ops toast results and re-render from fresh payloads.
- [ ] Manual smoke vs local Music copy, then vs card: AT-B1.a-c, B2.a-b, B4.a-d, B5.a-b, B6.a/d/g.
- [ ] Commit `feat: Library mode UI with player, lyrics, file management`.

### Task L7: GUI playback test, version, package
Files: `app/tests/test_gui_playback.py` (marked `gui`), `app/hibyloader/__init__.py`, `CHANGELOG.md`, `app/pytest.ini` (add `gui` marker)
- [ ] Promote spike: pytest `gui`-marked test that opens a hidden window, plays + seeks a real file via MediaServer, asserts via `evaluate_js` (autoplay flag env var), destroys window.
- [ ] `__version__ = "0.2.0"`; CHANGELOG `## [0.2.0]` entry; full suite + live + gui green; `.\build.ps1`; packaged smoke (browse, play, delete a scratch file).
- [ ] Commit `chore: v0.2.0 — library browser & player`.

## Self-review
- Spec coverage: B1→L6, B2→L2/L6, B3→L2/L5/L6, B4→L3/L6/L7, B5→L1/L5/L6, B6→L4/L5/L6, B7→L3/L7. All TR sections have a task.
- Types: `Entry` fields named identically in L2 tests/impl and L5 payloads; `LibFsError` shared; `JUNK_PATTERNS` single constant imported by `library` and `libfs`.
