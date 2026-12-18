# HiBy Loader — Library Browser & Player: Functional Requirements & Acceptance Tests

**Date:** 2026-07-07
**Status:** Draft for review
**Scope:** A new **Library** section inside HiBy Loader for browsing the music
already on the card, verifying tracks are what they claim to be (play them),
confirming album art and lyrics actually work, and light file management
(delete / rename / junk cleanup). Explicitly NOT a full-fledged player: no
queues, playlists, shuffle, EQ, or library-wide "now playing" persistence.

## Research findings this spec relies on

Verified by spike on 2026-07-07 (`spike_audio.py`):

- WebView2's `<audio>` element **plays m4a and seeks correctly** when served
  from a loopback HTTP server that supports Range requests (played, then
  seeked 1s → 61s successfully).
- **`file://` audio is blocked** by WebView2 (`NotSupportedError`) — the local
  media server is required, not an optimization.
- Autoplay policy requires a user gesture before first playback — satisfied
  naturally (user clicks a track); auto-advance after that first click is allowed.
- The library (local copy and card) contains **macOS AppleDouble junk**
  (`._*.m4a`, e.g. under Aaron Copland): the current scanner counts them as
  tracks (651 shown vs. real count), and the spike accidentally "played" one.
  Junk handling is therefore in scope, both as a scanner fix and a cleanup tool.

---

## FR-B1 — Navigation & entry

| ID | Requirement |
|----|-------------|
| B1.1 | The app gains two top-level modes: **Add music** (existing Link → Review → Download flow) and **Library**. Switching modes is one click from anywhere and never interrupts a running download job. |
| B1.2 | Library opens to the artist level; navigation is Artists → Albums → Tracks with a clickable breadcrumb (e.g. `Library / Raffi / Baby Beluga`). |
| B1.3 | A search box filters the current level live (artist names at artist level, album/track titles below). Clearing it restores the full list. |
| B1.4 | A Rescan control re-indexes the card on demand; the view also auto-refreshes after any download job or file operation completes. |

**Acceptance tests**
- AT-B1.a Switch to Library mid-download-job → job keeps running (status intact when switching back).
- AT-B1.b Breadcrumb from track list → album grid → artist grid, no dead ends.
- AT-B1.c Type "raf" at artist level → only matching artists; clear → all artists.

## FR-B2 — Browse views

| ID | Requirement |
|----|-------------|
| B2.1 | **Artist grid**: card per artist with representative art (first album's cover), name, album/track counts. |
| B2.2 | **Album grid**: cover.jpg thumbnail (placeholder when missing), album name, year (from tags), track count. |
| B2.3 | **Track list**: track number, title, artist (when ≠ album artist), duration, file size, and health badges (FR-B3). Ordered by filename (the order the HiBy shows). |
| B2.4 | Thumbnails lazy-load; browsing a 1,000-track library stays responsive (level renders < 500 ms after index is in memory). |

**Acceptance tests**
- AT-B2.a Current card (~650 real tracks) renders each level without visible jank; albums show covers.
- AT-B2.b Album with no cover.jpg shows placeholder, not a broken image.

## FR-B3 — Health verification (the "is it actually right?" layer)

| ID | Requirement |
|----|-------------|
| B3.1 | Per-track badges: **art** (embedded cover present / missing), **lyrics** (synced ♪ / plain / none), computed from the files themselves, not the manifest. |
| B3.2 | Per-album flags: cover.jpg missing; track-number gaps (e.g. 01,02,04); junk files present in folder. |
| B3.3 | A library **Health summary** (one panel): totals for tracks missing embedded art, missing/plain lyrics, albums missing cover.jpg, junk files found, zero-byte or suspiciously small (<100 KB) audio files. Each total links to a filtered list of the offenders. |
| B3.4 | Junk files (`._*`, `.DS_Store`, `Thumbs.db`, `desktop.ini`) are **excluded** from track counts and browse views everywhere (also fixes the Add-music scanner). |

**Acceptance tests**
- AT-B3.a A track whose `.lrc` starts with `[mm:ss.xx]` shows the synced badge; plain text shows plain; absent shows none.
- AT-B3.b Album with files 01,02,04 flags a numbering gap.
- AT-B3.c Health summary on the current card counts the Aaron Copland `._*` files as junk; card stats drop to the real track count (no `._` entries in any view).
- AT-B3.d Strip `covr` from one file's tags → art badge flips to missing after rescan.

## FR-B4 — Playback (the lightweight player)

| ID | Requirement |
|----|-------------|
| B4.1 | Clicking a track plays it immediately. A persistent **player bar** (bottom) shows: cover thumb, title — artist, elapsed/total time, play/pause, prev/next (within the album), and a **seek bar** (click/drag anywhere in the track). |
| B4.2 | Audio streams from the card via a loopback-only media server; playback and seeking work for every m4a the pipeline produces. |
| B4.3 | Auto-advance to the next track in the album; stops at album end. |
| B4.4 | Playback state survives navigation (browse elsewhere in Library, or switch to Add-music mode, while a track keeps playing). |
| B4.5 | Spot-check ergonomics: keyboard space = play/pause; ←/→ = seek −/+10 s (this is a verification tool — jumping around a track quickly matters more than hi-fi features). |

**Acceptance tests**
- AT-B4.a Click track → audio within 1 s; seek to 80% → plays from there.
- AT-B4.b Track ends → next track in album starts; last track ends → player idles.
- AT-B4.c Start playback, navigate to another artist, switch to Add-music and back → audio never stops; player bar always reflects the playing track.
- AT-B4.d Space toggles pause; arrows jump ±10 s.

## FR-B5 — Lyrics & art verification

| ID | Requirement |
|----|-------------|
| B5.1 | A lyrics panel accompanies playback: **synced** lyrics scroll and highlight the current line in time (approximating the HiBy's on-device display); **plain** lyrics render statically; **none** shows an explicit "no lyrics file" state. |
| B5.2 | Clicking a line of synced lyrics seeks playback to that timestamp (fast way to verify sync correctness mid-song). |
| B5.3 | Album view shows cover.jpg at large size; the track view can show the **embedded** art for any track, so cover.jpg vs embedded mismatches are visible. |

**Acceptance tests**
- AT-B5.a Play a synced-lyrics track → highlighted line changes on time; clicking a later line jumps audio there.
- AT-B5.b Plain-lyrics track renders full text, no highlighting, labeled "plain (not synced)".
- AT-B5.c Track with embedded art ≠ cover.jpg (byte-different) → both viewable.

## FR-B6 — File management

| ID | Requirement |
|----|-------------|
| B6.1 | **Delete a track**: removes the `.m4a` and its matching `.lrc` together. **Delete an album or artist folder**: removes the folder recursively. Every delete shows a confirmation naming exactly what's affected (file/track counts and total size); deletes are permanent (FAT has no recycle bin) and the confirmation says so. |
| B6.2 | **Rename**: artist folder, album folder, or a track's title. Track title rename updates the filename (`NN - New Title.m4a`), the paired `.lrc` filename, and the title tag; folder renames update the corresponding album/artist tags inside contained files so names and tags never drift. Track numbers are not editable in v1. |
| B6.3 | All names are FAT-validated with live preview (same `fs_safe` rules as downloads); collisions (target exists) are rejected with a clear message. |
| B6.4 | **Junk cleanup**: one action from the Health summary deletes all detected junk files, with the same confirm-with-counts pattern. |
| B6.5 | Safety: file operations refuse paths outside the card's `Music\` tree; deleting/renaming the currently-playing file stops playback first; file ops are disabled for paths a running download job is writing into. |
| B6.6 | After any file operation the index and all visible views refresh; Add-music duplicate detection sees the change immediately. |

**Acceptance tests**
- AT-B6.a Delete a track → its `.lrc` is gone too; album stats update; a rescan finds nothing stale.
- AT-B6.b Delete an album → confirmation showed track count + MB; folder gone from card and view.
- AT-B6.c Rename album folder → folder renamed on card AND every contained file's album tag now matches; HiBy-visible layout intact.
- AT-B6.d Rename a track to `What? / Really?` → preview shows `What_ _ Really_`; on confirm the m4a + lrc are renamed and the title tag reads `What? / Really?` (tag keeps the real punctuation; only filenames are sanitized). |
- AT-B6.e Rename to a name that already exists in the folder → rejected, nothing changed.
- AT-B6.f Junk cleanup removes all `._*`/`.DS_Store` files; second run reports "nothing to clean".
- AT-B6.g Delete the playing track → playback stops gracefully, then file is removed; no error, no zombie player.

## FR-B7 — Non-functional

| ID | Requirement |
|----|-------------|
| B7.1 | Media server binds 127.0.0.1 only, serves read-only, and only from the card's Music tree. |
| B7.2 | Everything works in the packaged portable build with no new external dependencies. |
| B7.3 | Removing the card mid-playback degrades gracefully (player stops with a toast; no crash). |

## Out of scope (this feature)

Playlists/queues/shuffle; editing tags beyond the renames above; re-downloading
or replacing audio (use Add-music); moving tracks between albums; editing track
numbers; waveform displays; gapless playback.
