# HiBy Loader — Functional Requirements & Acceptance Tests

**Date:** 2026-07-07
**Status:** Draft for review
**Scope:** A fully portable Windows desktop app that loads music onto a HiBy
player's SD card from a pasted Spotify share link: resolve tracks → user
confirms → auto-source audio from YouTube → tag + cover art + synced lyrics →
write to card. Successor UI to the `scripts/` CLI pipeline in this repo.

Working name: **HiBy Loader** (final name TBD by user).

---

## Research findings this spec relies on

Verified empirically on 2026-07-07 (see §Risks for fragility notes):

- `open.spotify.com/embed/album/<id>` returns the **full track list** with
  title, artists (`subtitle`), duration (ms), release date, and cover art URLs
  (300/640 px) — no API key, plain HTTP GET.
- `open.spotify.com/embed/playlist/<id>` returns the same per-track fields but
  is **capped at 100 tracks** (verified: 150-track editorial playlist returns
  exactly 100).
- `open.spotify.com/artist/<id>` (full page, not embed) contains a
  base64-encoded `initialState` JSON with the **discography**: sections
  `albums`, `singles`, `compilations`, each release with name, year, uri, and
  cover art URLs. The artist *embed* only has top-10 tracks — not sufficient.
- lrclib.net and YouTube-via-yt-dlp behave as in the existing pipeline (proven
  across 340 library tracks).

---

## FR-1 — Setup & card selection

| ID | Requirement |
|----|-------------|
| FR-1.1 | A folder-picker button lets the user select the HiBy drive root (or any folder). The app uses/creates a `Music\` subfolder under it. |
| FR-1.2 | The selected path persists across app restarts (config stored inside the app's own folder — portable, no registry, no %APPDATA%). |
| FR-1.3 | On selection the app validates the path is writable and shows library stats (artist/album/track counts, free space). If the drive letter from last session is missing, the user is prompted to re-pick, never silently defaulted. |
| FR-1.4 | The app scans the card's existing `Music\` tree (folder names + audio tags) into an in-memory index used for duplicate detection. Scan of a ~500-track card completes in under 10 s and shows progress. |

**Acceptance tests**
- AT-1.a Pick `E:\` → app shows "Music folder: E:\Music — 34 artists / 62 albums / 340 tracks", free-space figure matches Explorer.
- AT-1.b Pick a read-only folder → clear error, picker re-opens; app never crashes.
- AT-1.c Restart app with card present → previous path restored without prompting. Restart with card removed → prompted to pick, no stale writes attempted.
- AT-1.d Card with an empty `Music\` → stats show zeros; app fully functional.

## FR-2 — Spotify link input & resolution

| ID | Requirement |
|----|-------------|
| FR-2.1 | A text box accepts pasted Spotify share links. Accepted forms: `https://open.spotify.com/{album,playlist,artist,track}/<id>` including `?si=` junk, `/intl-xx/` locale segments, and `spotify:<type>:<id>` URIs. Anything else → "not a recognized Spotify link" with the accepted forms shown. |
| FR-2.2 | **Album link** → resolves to album title, year, cover art, and full ordered track list (number, title, artists, duration). |
| FR-2.3 | **Playlist link** → resolves to playlist name and up to 100 tracks. If exactly 100 come back, the UI warns: "Spotify's public interface caps playlists at 100 tracks — longer playlists are truncated. Split the playlist or paste album links for full coverage." |
| FR-2.4 | **Artist link** → resolves to the discography: albums, singles, compilations (name, year, art). The user picks releases; each expands to its track list via FR-2.2. Top-10 popular tracks are also offered as a quick-pick section. |
| FR-2.5 | **Track link** → resolves to a single track (with its album context for foldering). |
| FR-2.6 | Resolution failures (network down, Spotify layout change, deleted/region-blocked content) show a human-readable error and a Retry button; the app stays usable. |

**Acceptance tests**
- AT-2.a Paste each accepted URL form for the same album → identical resolution.
- AT-2.b Paste `https://open.spotify.com/album/14JkAa6IiFaOh5s0nMyMU9?si=xyz` (KPop Demon Hunters soundtrack) → shows correct title, 2025, cover, and full track list with durations.
- AT-2.c Paste a 150-track playlist → 100 tracks shown **and** truncation warning visible.
- AT-2.d Paste `https://open.spotify.com/artist/2yNNYQBChuox9A5Ka93BIn` → discography shows ≥1 album + singles + compilations with years and art; selecting the album loads its tracks.
- AT-2.e Paste `https://example.com/foo` and `open.spotify.com/show/<id>` (podcast) → rejected with guidance, no crash.
- AT-2.f Disconnect network, paste valid link → error + Retry; reconnect, Retry succeeds.

## FR-3 — Review & confirm

| ID | Requirement |
|----|-------------|
| FR-3.1 | Review screen shows cover art, artist, album/playlist name, year, and per-track rows (number, title, artists, mm:ss duration) with checkboxes. |
| FR-3.2 | Tracks already on the card are auto-detected (see FR-6), shown flagged ("already on card: <artist>/<album>/<file>") and **unchecked** by default. All others default checked. |
| FR-3.3 | The destination Artist and Album folder names are editable text fields, pre-filled from metadata (album-artist for albums; "Various Artists" convention supported). A live preview shows the final FAT-sanitized path, e.g. `E:\Music\HUNTR_X\KPop Demon Hunters\01 - Golden.m4a`. |
| FR-3.4 | A Confirm button starts the job for checked tracks only. Zero-checked → button disabled. |

**Acceptance tests**
- AT-3.a Resolve the KPop Demon Hunters album against the current card → "Golden" and "Takedown" rows flagged as already-on-card and unchecked; the rest checked.
- AT-3.b Type `AC/DC` as artist → preview shows `AC_DC` (FAT-safe); confirm produces exactly that folder.
- AT-3.c Uncheck all → Confirm disabled; check one → enabled.

## FR-4 — Audio sourcing & match confidence

| ID | Requirement |
|----|-------------|
| FR-4.1 | For each confirmed track the app searches YouTube (top 5) and scores candidates on: channel authority ("- Topic", artist/label channel), title similarity (normalized fuzzy match), duration proximity to Spotify's figure, and negative terms (karaoke, cover, sped up, 8-bit, reaction, sing-along, …). Same proven heuristic as the CLI pipeline, plus a runner-up margin rule. |
| FR-4.2 | **Auto path:** best score ≥ high-confidence threshold *and* leads the runner-up by a clear margin → download automatically, no user interaction. |
| FR-4.3 | **Disambiguation path:** below threshold, or two candidates within the margin → track is queued in a "Needs your pick" panel showing each candidate's title, uploader, duration (with ± delta vs Spotify), score, and a link to open the video in the browser. User picks one, pastes their own YouTube URL, or skips the track. Downloads for unambiguous tracks proceed meanwhile — disambiguation never blocks the queue. |
| FR-4.4 | Zero usable candidates → track marked Failed ("no results") and retryable later. |

**Acceptance tests**
- AT-4.a A track whose top candidate is an official "- Topic" upload with exact title + duration → downloaded with no prompt.
- AT-4.b A track where the best result is a lyric-video re-upload scoring below threshold → appears in Needs-your-pick with ≥2 candidates; choosing candidate #2 downloads that URL.
- AT-4.c Paste-own-URL in the picker with a valid YouTube link → that video is downloaded and tagged normally.
- AT-4.d Skip in the picker → track ends as Skipped in the summary; no file written.
- AT-4.e (Regression guard from Takedown episode) Two near-tie candidates where one uploader is the record label → label/artist channel outranks a lyric-video channel.

## FR-5 — Download, tag, art, lyrics, placement

| ID | Requirement |
|----|-------------|
| FR-5.1 | Audio downloads as best-quality m4a via bundled yt-dlp + ffmpeg, with SponsorBlock segment stripping (sponsor/intro/outro/etc.), into a **local staging folder** — never directly onto the card. |
| FR-5.2 | Tags written per library convention: title, artist (joined names), album artist, album, year, track number/total, genre, embedded cover. |
| FR-5.3 | Cover art comes from the Spotify 640 px image, resized to ≤500 px / <150 KB JPEG (HiBy spec); embedded in every file and written once per album folder as `cover.jpg`. |
| FR-5.4 | Lyrics fetched from lrclib.net (synced preferred, plain fallback) into `NN - Title.lrc` next to the track. No lyrics found is a per-track note, never an error. |
| FR-5.5 | Finished files are copied staging → card and **verified** (size + hash) before staging cleanup; a track is only "Done" after verification. Card never contains partial files. |
| FR-5.6 | Filenames/folders are FAT-sanitized (`\ / : * ? " < > \|` → `_`, trailing dots/spaces trimmed). |
| FR-5.7 | Live per-track status: Waiting → Searching → Downloading (with %) → Tagging → Lyrics → Copying → Done / Failed / Skipped / Needs-pick. Job is cancellable; cancel finishes or discards the in-flight track cleanly, never leaves partials on the card. |

**Acceptance tests**
- AT-5.a Complete an album job → every card file plays on the HiBy, shows correct tags + art; each album folder has one `cover.jpg` ≤500 px and <150 KB.
- AT-5.b For a track with synced lyrics on lrclib → `.lrc` exists next to the m4a, first line has a `[mm:ss.xx]` timestamp.
- AT-5.c Pull the card mid-download (staging phase) → no partial file on card; job reports copy failures; re-run after re-insert completes.
- AT-5.d Cancel mid-job → completed tracks remain valid on card; no `.part`/temp files on card; staging folder cleaned.
- AT-5.e Track titled `What's Up? / Where?` → filename `What_s Up_ _ Where_.m4a`, tag title unchanged.

## FR-6 — Duplicate & name matching (the fuzzy layer)

| ID | Requirement |
|----|-------------|
| FR-6.1 | Matching uses a normalized form: lowercase, diacritics stripped, parenthetical/bracket suffixes removed ("(Remastered 2011)"), "feat./ft." clauses dropped, punctuation collapsed. Applied to artist, album, and title on both sides (Spotify vs card index). |
| FR-6.2 | **Certain duplicate** (normalized artist+title equal, or similarity ≥ 0.92 with duration within 5 s when card duration is known) → flagged per FR-3.2 automatically. |
| FR-6.3 | **Uncertain** (similarity in the gray band, ~0.80–0.92) → not silently decided: the review row shows "possible duplicate of <existing file>" and lets the user keep it checked (download anyway) or uncheck. |
| FR-6.4 | Artist-folder reuse: if a close-but-not-identical artist folder exists on the card (e.g. card has `Raffi`, Spotify says `Raffi, Ken Whiteley`), the app proposes the **existing** folder as destination rather than creating a near-duplicate sibling. User can override via FR-3.3. |

**Acceptance tests**
- AT-6.a Card has `01 - Golden.m4a` (HUNTR/X); paste deluxe album where the same song is "Golden (from KPop Demon Hunters)" → flagged as certain duplicate.
- AT-6.b Same title, different song lengths (>15 s apart, e.g. a reprise) → gray band → shown as "possible duplicate", user decides.
- AT-6.c Spotify artist "Raffi, Ken Whiteley" with `Raffi` folder on card → destination pre-filled `Raffi`; no `Raffi, Ken Whiteley` sibling folder created unless user edits it.

## FR-7 — Job summary & resilience

| ID | Requirement |
|----|-------------|
| FR-7.1 | End-of-job summary: counts + expandable lists for Done / user-picked / Failed (with reasons) / Skipped / duplicates skipped, and lyrics stats (synced/plain/none). |
| FR-7.2 | Jobs are resumable: re-pasting the same link after a partial/failed run flags verified-on-card tracks as duplicates and only offers the remainder. |
| FR-7.3 | Transient YouTube HTTP 403s retry automatically (bounded, with backoff) before surfacing as Failed. |
| FR-7.4 | A per-job log file (human-readable) is written under the app folder for troubleshooting. |

**Acceptance tests**
- AT-7.a Kill the app mid-job; relaunch; re-paste link → completed tracks show as on-card duplicates; remainder downloadable; no double files.
- AT-7.b Simulated one-off 403 (fixture/mock) → automatic retry succeeds; summary shows Done, log shows the retry.

## FR-8 — Portability & environment

| ID | Requirement |
|----|-------------|
| FR-8.1 | The app ships as a single folder (or single exe) runnable from any location including a USB stick: no installer, no admin rights, no Python/ffmpeg/yt-dlp preinstall, nothing written outside its own folder + the chosen card. |
| FR-8.2 | No Spotify account, login, or API key required. No YouTube account required. |
| FR-8.3 | Windows 10/11 x64 supported. |
| FR-8.4 | All state (config, job history, logs) lives in the app folder → moving the folder moves the app wholly. |

**Acceptance tests**
- AT-8.a Copy the app folder to a clean Windows 11 VM (no Python, no ffmpeg) → full album job succeeds end-to-end.
- AT-8.b Run from a USB stick; move the stick to another machine → remembered settings intact (card path re-prompt allowed per FR-1.3).
- AT-8.c Process Monitor during a job → no writes outside app folder, Windows temp for staging, and the card.

---

## Out of scope (v1)

- Editing/deleting music already on the card (curation is add-only).
- Spotify OAuth / private playlists / >100-track playlist pagination.
- Audio format choices (m4a only, matching the existing library).
- macOS/Linux builds.
- Auto-update.

## Risks (functional)

| Risk | Mitigation |
|------|-----------|
| Spotify embed/page layout changes break resolution | Isolated parser module + FR-2.6 error path; a "scrape contract" smoke test (see technical doc) detects breakage early. |
| Playlist 100-track cap surprises users | Explicit warning in UI (FR-2.3); future: CSV import (Exportify) as v2 feature. |
| YouTube throttling / bot checks | Bounded retries (FR-7.3); optional Deno bundling for JS-challenge solving (technical doc §risks). |
| Obscure tracks have no lyrics | Non-fatal by design (FR-5.4), reported in summary. |
