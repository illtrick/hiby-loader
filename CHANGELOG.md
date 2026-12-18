# Changelog

All notable changes to this project. Format follows
[Keep a Changelog](https://keepachangelog.com); versioning follows
[SemVer](https://semver.org) (see README → Versioning).

## [0.5.1] - 2026-12-17

### Fixed
- The app crashed at start ("Failed to resolve Python.Runtime.Loader.Initialize")
  when unzipped from a browser download. Windows marks such files as coming
  from the internet, and .NET refused to load the app's own components. A
  `HibyLoader.exe.config` next to the exe now allows them to load; Windows'
  marks are left in place.

## [0.5.0] - 2026-12-17

First release from the public repository,
[illtrick/hiby-loader](https://github.com/illtrick/hiby-loader).

### Added
- **The app updates itself.** Check for updates now offers "Update HiBy
  Loader to X": it downloads the release, verifies it against GitHub's
  checksum, and restarts as the new version. If the new version doesn't
  start, the previous one is put back automatically, and the app tells you
  on the next launch. Your `data` folder (settings, logs, yt-dlp updates)
  is never touched.
- Release notes appear inside the app; the app also checks for new
  versions at startup.

### Fixed
- After an app update that bundles a newer yt-dlp, an older yt-dlp you'd
  updated in-app no longer takes precedence.

## [0.4.0] - 2026-12-17

### Added
- **Logs.** `data\logs\app.log` records startup, errors from anywhere in the
  app (including uncaught ones that were previously lost) and errors from
  the page. Each download job also gets its own log in `data\logs\jobs\`:
  what was searched, every YouTube result with its score, each download
  attempt with its full error, and how each track ended. **Open logs** is
  under the link box and in the job summary.
- **Plain-language errors.** Every failure is sorted into one cause (not
  found, video unavailable, blocked by YouTube, throttled, network, Micro
  SD Card, incomplete download, unexpected) with one next step. Hover a
  failed track for the raw error; the summary groups failures by cause.
- **Retry.** Right-click a failed or skipped track: Retry, Retry with
  YouTube URL, Search on YouTube, Show details (copyable). Works during a
  job or after it ends. The summary has a **Retry failed** button.
- **Broader search.** When the first search finds nothing, two broader
  searches run before giving up. Their matches always ask you to confirm
  instead of downloading automatically.

### Fixed
- A page reload during a job blanked the job view ("0 / 0", no tracks)
  while the download kept running, and a reload while a track waited for
  your pick would have stalled the job. The job view now rebuilds itself.
- Right-click outside text fields no longer offers Refresh/Back (the cause
  of those reloads). In text fields it offers only Cut, Copy, Paste and
  Select all; Share, Emoji, Print and the other extras are gone.
- Re-pasting a playlist re-downloaded every track: playlists save under
  `Various Artists`, so duplicate detection never recognized them. It now
  also checks the artist tag inside each file.
- The rename dialog could open without its Cancel button.
- Builds no longer write into `dist\HibyLoader`, so a rebuild can't wipe
  the settings and logs of a copy run from there.
- Bundled yt-dlp updated to 2026.12.12.

## [0.3.1] - 2026-09-13

### Fixed
- Tracks no longer fail outright when the chosen YouTube video is dead
  ("This video is not available" — removed or region-locked uploads).
  Auto-selected downloads now fall back to the next-ranked candidate
  (never below the quality floor), with "backup source #n" shown in the
  track status. Explicit user picks still get exactly one attempt.

## [0.3.0] - 2026-09-13

### Added
- **Self-update for yt-dlp** — the fast-rotting component (see 0.2.2). Check
  for updates under the link box: fetches the latest release from PyPI,
  sha256-verifies it, and hot-swaps it into `data\packages` with **no
  restart needed**; automatic rollback if an update fails to load. A quiet
  startup check toasts when the downloader has gone stale, and job summaries
  with repeated 403 failures point straight at the updater.
- **App update check** — compares against the latest GitHub release (using
  the authenticated `gh` CLI when the repo is private) and links to the
  release page.
- `data\startup.log` records the app and active yt-dlp versions each launch.

## [0.2.2] - 2026-09-13

### Fixed
- Mass `HTTP 403: Forbidden` download failures: the bundled yt-dlp
  (2026.7.4) had rotted against YouTube changes — updated to 2026.8.19
  (the version-rot risk called out in the technical spec, arriving on
  schedule). Re-run a failed job's link; completed tracks are skipped
  by duplicate detection.

## [0.2.1] - 2026-07-07

### Changed
- **Player bar overhaul**: three-zone layout (track identity / transport /
  extras), SVG icons, circular play button, drag-scrubbing seek bar with hover
  thumb, tabular timestamps, persisted volume slider, slide-up entrance, and an
  animated equalizer on the playing row.
- **Lyrics panel**: labeled Lyrics toggle in the player bar, close button,
  auto-close on any navigation; top-aligns with the track list and shares the
  single page scroll (synced-lyric follow nudges the page only when the current
  line is already in view).
- Alignment pass: badge pills in their own aligned column, true-centered mode
  tabs, right-aligned track numbers, ellipsized long paths, filter box moved
  into the library column.

## [0.2.0] - 2026-07-07

### Added
- **Library mode**: browse the card visually (Artists → Albums → Tracks with
  cover art), with breadcrumbs, live filtering, and rescan.
- **Lightweight player**: click-to-play with full seeking, prev/next,
  auto-advance, keyboard shortcuts (space, ←/→), served by a loopback media
  server with HTTP Range support.
- **Lyrics verification**: synced `.lrc` files scroll and highlight in time;
  clicking a line seeks the audio; plain/no-lyrics states are explicit.
- **Health summary**: junk files, missing embedded art, missing lyrics,
  missing cover.jpg, track-number gaps, suspiciously small files.
- **File management**: delete tracks (with paired `.lrc`), albums, or artists
  with size-aware confirmations; rename tracks/albums/artists with tags kept
  in sync with folder/file names; one-click macOS junk cleanup.
- GUI playback contract test (promoted from the WebView2 spike).

- **Eject button**: safely remove the Micro SD Card from the app (Win32
  lock/dismount/eject with retries; refuses fixed drives and active jobs).
- Native right-click Cut/Copy/Paste in all text inputs (devtools stays off).
- HiBy logo as window, taskbar, and exe icon (explicit AppUserModelID).

### Fixed
- Library scan no longer counts macOS AppleDouble (`._*`) junk as tracks.
- Path handling hardened against sibling-prefix escapes (e.g. `Music2`).
- Startup deadlocks: pywebview js-bridge introspection walking Api state, and
  a cross-thread CoreWebView2 call from the loaded handler (~2/3 of launches);
  guarded by a 3-launch responsiveness regression test.
- Rescan button was a no-op; Library now auto-updates once the post-download
  rescan completes.
- Track share links resolve to their parent album (correct folder/art/number).
- All user-facing wording says Micro SD Card.

## [Unreleased]

### Added
- Imported the project from the Mac handoff: CLI pipeline scripts, track
  manifest (`tracks.json`), audit reports, and docs (2026-07-07).
- Cross-platform `scripts/config.py` port verified on Windows 11; library
  restored from the SD card.
- `scripts/add_takedown.py` — added "Takedown" (HUNTR/X) to the KPop Demon
  Hunters album on the card, with label-channel scoring bonus.
- Functional and technical requirement specs for **HiBy Loader**, the fully
  portable Windows desktop app (see `docs/superpowers/specs/`).
