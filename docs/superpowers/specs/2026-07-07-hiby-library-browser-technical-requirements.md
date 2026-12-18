# HiBy Loader — Library Browser & Player: Technical Requirements & Test Plan

**Date:** 2026-07-07
**Status:** Draft for review
**Companion:** `2026-07-07-hiby-library-browser-functional-requirements.md`
**Base:** extends the shipped HiBy Loader app (`app/hibyloader/`, pywebview + vanilla JS UI). No new external dependencies.

## 1. Architecture additions

```
hibyloader/
├─ mediaserver.py   loopback HTTP server w/ Range support (audio/art streaming)
├─ libfs.py         delete / rename / junk ops, jailed to Music root
├─ lrc.py           .lrc parsing -> [(seconds, line)] (Python-side, unit-tested)
├─ library.py       EXTEND: health fields per entry; ignore junk (bug fix)
├─ api.py           EXTEND: library/browse/play/file-op endpoints
└─ ui/              EXTEND: Library mode views + player bar + lyrics panel
```

Data flow: `library.scan()` builds the index (now with health fields) →
`api.get_library()/get_album()` feed the browse views → `mediaserver` streams
bytes for `<audio>`/art → `libfs` mutates files → api triggers subtree rescan →
UI events refresh views.

## 2. `mediaserver` (TR-M)

- TR-M1 `ThreadingHTTPServer` on `127.0.0.1:<ephemeral>`, daemon thread, started
  lazily on first Library open; port exposed to JS via `get_state()`.
  **Range support is mandatory** — spike-validated (`bytes=start-end`, 206,
  `Accept-Ranges`, correct `Content-Range`); without it WebView2 can play but
  not seek. `file://` is confirmed blocked, so this server is the only path.
- TR-M2 Read-only `GET`/`HEAD` only; requests resolve against the card's Music
  root; any resolved path outside it → 403 (traversal guard tested, including
  `..%2f` forms). Dotfiles/junk → 404. No directory listings.
- TR-M3 Serves `.m4a` (audio/mp4), `.jpg`, `.lrc` (text/plain; UTF-8). Card
  root changes (user re-picks card) re-root the server without restart.
- TR-M4 Windows file-lock note: handler must close file handles promptly
  (stream in chunks, close on connection end) so deletes/renames right after
  playback don't hit `PermissionError`; `libfs` additionally retries once
  after 300 ms.

## 3. `libfs` (TR-F)

- TR-F1 All ops take paths **relative to Music root**; absolute/`..`/symlink
  escapes rejected (`LibFsError`). Every op returns a summary dict
  (what changed / counts / bytes) for the UI confirmation + toasts.
- TR-F2 `plan_delete(paths) -> {files, bytes}` (dry run for the confirm dialog);
  `delete(paths)` removes files or folders recursively; deleting an `.m4a`
  always deletes its same-stem `.lrc`.
- TR-F3 `rename_track(rel, new_title)`: sanitized filename `NN - fs_safe(title)`,
  renames `.m4a` + `.lrc`, sets title tag to the **unsanitized** title.
  `rename_folder(rel, new_name, level)`: renames dir; for `level="album"`
  rewrites `©alb` in contained files, for `"artist"` rewrites `©ART`/`aART`
  where they matched the old folder name. FAT case-only renames go via a
  temp name (two-step). Collision → error, nothing touched.
- TR-F4 `find_junk(root)` / `clean_junk(root)`: patterns `._*`, `.DS_Store`,
  `Thumbs.db`, `desktop.ini` (shared constant with `library.py`).
- TR-F5 Concurrency guards: api refuses file ops under a path an active
  JobRunner is writing to (compare against the running plan's dest folder) and
  stops playback via UI event before mutating the playing file.

## 4. `lrc` parser (TR-L)

- TR-L1 `parse(text) -> {"synced": bool, "lines": [[sec, text], ...]}`.
  Timestamp forms: `[mm:ss]`, `[mm:ss.x]`, `[mm:ss.xx]`, `[mm:ss.xxx]`,
  multiple timestamps per line (`[00:12.00][00:44.00] chorus`), metadata tags
  (`[ar:…]`, `[ti:…]`) skipped. No timestamps → `synced: false`, lines whole.
- TR-L2 Python-side so it's unit-tested; JS receives ready-to-render JSON and
  only does highlight-on-timeupdate + click-to-seek.

## 5. `library` extensions (TR-I)

- TR-I1 Entry gains: `has_art` (covr atom present), `lyrics` (`synced|plain|none`
  via `lrc.parse` on the sidecar), `size_bytes`, `number` (parsed from filename).
- TR-I2 Junk excluded from scan via shared patterns (**fixes current inflated
  count — regression test**). Suspicious entries (< 100 KB audio) flagged.
- TR-I3 Album/health rollups computed from entries in `api` (no schema change):
  cover.jpg presence checked per album dir; numbering gaps from `number` sets.
- TR-I4 Scan of ~1,000 tracks < 10 s cold (tag reads), and a subtree-only
  rescan (`scan(root, subtree=rel)`) for post-file-op refresh so single-album
  changes don't re-read the whole card.

## 6. `api` + UI (TR-A)

New js_api methods (all non-blocking, events for slow paths):

```
open_library()            -> {server_port, health, artists:[{name, albums, tracks, art_rel}]}
get_album(artist)         -> {albums:[{name, year, cover_rel, tracks:[entry…]}]}   # per-artist payload
media_url(rel)            -> "http://127.0.0.1:<port>/<quoted rel>"                 # audio/art/lrc
get_lyrics(rel)           -> lrc.parse result for the track's sidecar
get_embedded_art(rel)     -> data URL (base64 jpeg) or null
plan_delete(rels)         -> dry-run summary        delete(rels)      -> result + rescan
rename_track(rel, title)  -> result + rescan        rename_folder(rel, name, level) -> result + rescan
clean_junk()              -> result + rescan
```

- TR-A1 UI mode switch (`Add music | Library`) in the header; Library state
  (breadcrumb, scroll, playing track) preserved across mode switches (FR-B4.4:
  the `<audio>` element lives outside the swapped views).
- TR-A2 Player bar: single persistent `<audio>`; `timeupdate` drives seek bar +
  lyric highlight; `ended` drives auto-advance; keyboard handlers global to the
  window (space/←/→) except when a text input is focused.
- TR-A3 Confirm dialogs for destructive ops rendered from `plan_delete` output
  (never a bare "are you sure").
- TR-A4 Grids virtualize nothing in v1 (650 tracks is fine) but thumbnails use
  `loading="lazy"` and album payloads load per-artist on demand (TR-I4 keeps
  rescans scoped; full-library payload stays < 1 MB JSON).

## 7. Test plan

### 7.1 Unit (offline, pytest)

| Module | Cases |
|--------|-------|
| `mediaserver` | 200 full read; 206 with correct `Content-Range`/length for open/closed/suffix ranges; HEAD; traversal attempts (`../`, encoded, absolute) → 403; dotfile → 404; non-GET → 405; content-types |
| `libfs` | delete track removes lrc; plan_delete dry-run math; recursive folder delete; rename track (file+lrc+tag, unsanitized tag preserved); album rename rewrites ©alb; artist rename rewrites ©ART/aART; case-only rename; collision rejected; escape paths rejected; junk find/clean idempotent |
| `lrc` | all timestamp forms; multi-stamp lines; metadata skipped; plain text; empty file; CRLF |
| `library` | junk exclusion (regression: `._01 - X.m4a` not counted); has_art/lyrics/size fields; subtree rescan only touches subtree (mtime probe); numbering-gap data |
| `api` new methods | against a tmp fake card: payload shapes, media_url quoting, file-op + rescan wiring, job-conflict refusal (fake running job) |

### 7.2 Integration / GUI (on demand)

- Automated spike-style playback check (extend `spike_audio.py` into
  `tests/test_gui_playback.py`, marked `gui`): serve real card copy, assert
  play + seek via `evaluate_js` — the 2026-07-07 spike becomes a permanent test.
- Manual script: AT-B4.a–d, AT-B5.a–c, AT-B6.g (delete-while-playing), card
  pull mid-playback (FR-B7.3).

### 7.3 Regression guard

The full existing suite (62 tests) must stay green — especially Add-music dupe
detection, which now consumes the junk-filtered index.

## 8. Risks

| Risk | Mitigation |
|------|-----------|
| File locks on delete/rename right after playback (Windows) | TR-M4 prompt handle close + one retry; stop playback before mutating playing file (TR-F5) |
| AAC codec support varies in stripped-down Windows (N editions) | Same WebView2 codec set as Edge — spike passed on target machine; note in README that N editions may need the Media Feature Pack |
| Long paths (>260 chars) on deep album names | Already FAT-sanitized on write; libfs uses `\\?\`-free relative ops under the card root which stays shallow (`Music\Artist\Album\NN - Title.m4a`) |
| Accidental bulk deletes | plan_delete confirmations with counts/bytes; permanent-delete wording; no multi-select-all in v1 |
| Media server port conflicts / firewalls | Ephemeral port on loopback; no inbound firewall prompt expected (loopback), verified in packaged build test |

## 9. Suggested build order

1. `lrc` + tests (pure, tiny).
2. `library` health fields + junk exclusion + regression tests (fixes live bug immediately).
3. `mediaserver` + tests (promote the spike's Range handler).
4. `libfs` + tests.
5. `api` endpoints + tests.
6. UI: Library browse views → player bar + lyrics panel → file-op dialogs.
7. GUI playback test; packaged build; manual script; version bump to 0.2.0.
