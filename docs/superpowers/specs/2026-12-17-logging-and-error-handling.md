# Logging & Error Handling Strategy

**Date:** 2026-12-17
**Status:** Implementing on `feat/diagnostics`

## Problem

Today the app writes no log at all. A failure lives only as a string in a
job-view row, cut to 200 characters, and is lost when the page reloads or the
app closes. Specific gaps:

- **"Not found" is opaque.** "no usable YouTube results" doesn't say what was
  searched, what came back, or why each candidate was rejected, so nobody can
  tell a matcher problem from a genuinely missing track.
- **Raw yt-dlp errors are the UI.** `ERROR: [youtube] gRZp0qDmFOE: This video
  is not available` is accurate but tells the user nothing about what to do.
- **Errors outside jobs vanish.** pywebview logs uncaught API exceptions to a
  logger with no handler in the windowed exe; JS errors surface only as toasts.
- **No recovery path.** A failed track can't be retried without re-pasting the
  link and hand-picking the track again.

## Design

Three layers, each with one job.

### 1. Persistent logs (`data\logs\`, next to the app — portable)

| File | Contents | Retention |
|------|----------|-----------|
| `app.log` | Python `logging` for the app, pywebview's own logger (uncaught API exceptions with tracebacks), uncaught thread exceptions, and JS errors forwarded from the page | Rotating, 1 MB × 5 |
| `jobs\<timestamp>-<album>.jsonl` | One JSON line per event for one job: start (plan), each search (query, every candidate with uploader/duration/score, decision), each download attempt and its full error, final status per track, summary | Newest 50 kept |

JSON lines rather than prose so a job can be replayed or grepped by field —
e.g. every `NOT_FOUND` search with its candidates, to tune the matcher.

### 2. Error classification (`diag.classify`)

Every failure maps to one code with a short message and one next step. The raw
error is kept, never thrown away.

| Code | Recognized by | Message | Next step |
|------|---------------|---------|-----------|
| `NOT_FOUND` | no candidate above the quality floor | Not found on YouTube | Search on YouTube, then Retry with URL |
| `UNAVAILABLE` | removed, private, region-locked, age-gated | Video unavailable | Retry (tries the next source) or use a URL |
| `BLOCKED` | 403, bot check, sign-in required | YouTube blocked the download | Check for updates, then Retry |
| `RATE_LIMITED` | 429, too many requests | YouTube is throttling | Wait a few minutes, then Retry |
| `NETWORK` | DNS, timeouts, connection resets | Network problem | Check the connection, then Retry |
| `CARD` | write/verify failures, disk full, card removed | Couldn't write to the Micro SD Card | Check the card, then Retry |
| `DOWNLOAD` | download finished but no usable file | Download was incomplete | Retry |
| `UNKNOWN` | anything else | Unexpected error | Retry; Copy details if it repeats |

### 3. Surfacing in the UI

- Failed rows show the short message; hovering shows the raw error.
- **Right-click a failed or skipped row:** Retry · Retry with YouTube URL… ·
  Search on YouTube · Copy details (query, candidates, every attempt, raw error).
- The job summary groups failures by code with each group's next step, plus
  **Retry failed** and **Open logs**.
- Version line gains **Open logs**.
- The native right-click menu on text fields is trimmed to Cut / Copy / Paste /
  Select all (no Share, Emoji, Writing direction, More tools).

## Matching improvement (addresses "unable to find tracks")

When the first search finds nothing usable, try broader queries before giving
up: `artist title` → `title artist official audio` → `title`. Each query and
its candidates go to the job log, so persistent misses become diagnosable.

## Retry semantics

- Retry re-runs one track through the full pipeline, mid-job or after the job
  finishes. The job stays "active" (file ops, eject and updates stay guarded)
  until every in-flight track and retry is done; the summary then refreshes.
- Retry with URL skips search and downloads exactly that URL (no fallback,
  same as a manual pick).
- Retrying after Cancel clears the cancel flag only when nothing else is
  running.

## Non-goals

Remote telemetry or crash upload (everything stays on the machine); a log
viewer inside the app (Open logs uses Explorer); log levels in settings.
