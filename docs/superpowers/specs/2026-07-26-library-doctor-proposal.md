# Proposal: Library Doctor — one source of truth for library organization

**Date:** 2026-07-26
**Status:** Revised after counter-analysis — see "The counter-perspective"
and "Decision" sections; the policy table below is superseded by the
consensus rule in the Decision.
**Trigger:** the "Free" incident — a track moved between album folders in
Explorer kept its old ©alb/aART tags, and the HiBy showed one folder as two
albums.

## The problem, generalized

The library has two independent descriptions of its organization:

1. **The folder tree** (`Music\Artist\Album\NN - Title.m4a`) — what the user
   sees, and what they manipulate (including outside the app).
2. **The embedded tags** (©alb, aART, ©nam, trkn, art) — what the HiBy device
   actually groups and displays by.

Every operation that touches one but not the other creates silent drift, and
drift only becomes visible later, on the device, as phantom albums, split
artists, or wrong ordering. Known drift sources: Explorer moves/copies, files
added by other tools, partial-album downloads picking up variant album names
(standard vs deluxe), historical tagging bugs (track totals = selected count,
empty genre), and sanitized folder names diverging from tag punctuation.

## Principle

**The folder tree is the single source of truth; tags are derived artifacts
that must conform to it.** This matches how the user actually works (dragging
files and folders around) and makes correctness checkable by construction:
a file is either conformant with its location or it isn't.

The alternative — an app-owned manifest/database as truth (what the old
`tracks.json` was) — is rejected: it adds a third description that can drift
from the other two, breaks when anything else touches the card, and
contradicts the app's portable, no-hidden-state design.

## Conformance policy (per file, checkable during scan)

| Field | Must equal |
|-------|-----------|
| ©alb | album folder name |
| aART | artist folder name (verbatim; "Various Artists" folders make this explicit) |
| trkn | (NN from filename, count of tracks in the folder) |
| ©nam | filename title part, modulo FAT sanitization (tag may keep real punctuation — sanitized(tag) == filename) |
| covr | present, and byte-equal to the folder's cover.jpg when one exists |
| ©day / ©gen | non-empty when any folder sibling has a value (backfill from folder majority) |
| .lrc sidecar | same basename as its .m4a |

©ART (per-track artists) is deliberately **not** policed — per-track artist
variety within an album is correct.

## Mechanism: detect → repair → prevent

**Detect.** The scanner records tag values alongside each entry (it already
opens every file). Conformance is computed as pure functions over the index —
cheap, offline-testable. The Health panel gains one rollup chip
("N files out of sync with their folders") linking to a **Drift view**: each
offender with a side-by-side of location vs tags.

**Repair.** Two per-item actions, defaulting to the first:
- *Conform tags to folder* — rewrite the offending fields (the Free fix,
  automated).
- *Move file to where its tags say it belongs* — for the accidental-drop case
  where the tags are right and the location is wrong.

Plus **Doctor**, a one-shot card-wide pass: dry-run report first (counts per
fix category, exactly like plan_delete confirmations), then apply. Doctor is
what makes this "long-term": run it any time, after any amount of outside
meddling, and the card converges back to a consistent state.

**Prevent.**
- The app already writes tag-equals-folder at download time; fix the known
  gaps so new files are conformant by construction (trkn totals from the
  album, not the selected subset; year/genre always written).
- Post-job and post-file-op subtree rescans mark new drift immediately, so
  the chip appears the session it happens, not weeks later on the device.
- Optional setting (off by default): auto-conform silently after every scan.
  Off by default because rewriting tags without showing the user is exactly
  the kind of magic that erodes trust in a verification tool.

## Rollout increments

1. **Mismatch chip** (already spawned as a task): ©alb/aART conformance check
   + one-click align — the narrow fix for the incident class.
2. **Full policy + Drift view + Doctor dry-run/apply** (v0.3.0 candidate).
3. **Write-path hardening** (trkn/year/genre) — small, can ship with either.

Rough size: comparable to the file-management feature (scanner fields,
pure-function policy module + tests, two libfs operations, one view).

## The counter-perspective: tags as truth

The steelman against folder-as-truth, argued honestly:

1. **The device reads tags, not folders.** The HiBy's album/artist views —
   the output whose quality this project exists to protect — are built from
   tags. Folders are transport. The thing consumed should be the thing
   canonical, and the entire mainstream library world (iTunes, Plex, beets,
   MusicBrainz Picard) agrees: metadata is truth, folder layout is *derived*.
2. **Folder-as-truth destroys information.** FAT sanitization is lossy:
   conforming tags to folder strings turns "AC/DC" into "AC_DC" *on the
   device screen*, permanently — you cannot recover the slash from the
   underscore. The original proposal's policy table ("©alb = album folder
   name", "aART = artist folder name") quietly downgrades display quality,
   violating the quality-of-output principle in the name of consistency.
3. **Drift asymmetry.** Files usually arrive with *rich, correct tags* and a
   *wrong or varied location*. Tags-as-truth repairs that case natively
   (move the file where it belongs) instead of overwriting good metadata
   with folder-derived guesses.

And the counter-counter: tags-as-truth fails exactly where this project
lives. The user's manipulation surface **is** the folder tree — the Free
incident was the user deliberately expressing "this track belongs to this
album now" *by placing the file in the folder*. A tags-as-truth Doctor would
have "repaired" that by moving Free back out — mechanically correct,
intentionally wrong. It also makes repair invasive (file moves and folder
churn instead of in-place tag rewrites) on a FAT card where every write is
risk.

## Decision

Scored against the project's principles:

| | Folders as truth (original) | Tags as truth | **Membership by folder, names by consensus** |
|---|---|---|---|
| Simplicity | simplest rule, lossy result | most complex consequences (moves, intent conflicts) | one rule, no new state |
| Reliability | deterministic | fights user intent → users route around the tool | deterministic; ties ask the user |
| Quality of output | degrades device display (sanitized strings leak into tags) | preserves tags, breaks curation | preserves both |

**Chosen: the hybrid.** The folder tree decides *membership* — which album
and artist a file belongs to, because that is how the user expresses intent.
The folder's *display names* are decided by **tag consensus among its
members** — the majority ©alb/aART within the folder, which preserves rich
punctuation and full titles that FAT names cannot hold.

The conformance policy reduces to four rules, simpler than the original
table:

1. All files in an album folder must agree on ©alb and aART. Outliers
   conform to the folder majority; a tie is presented to the user, never
   auto-resolved.
2. trkn = (NN from filename, count of tracks in the folder).
3. Every .m4a has embedded art (matching cover.jpg when present) and its
   same-stem .lrc accounted for.
4. Folder-name vs tag-name divergence (e.g. a deliberately shortened folder)
   is informational only — flagged, never auto-fixed.

This is exactly the repair applied manually in the Free incident: the file
conformed to its *siblings*, not to the literal folder string. Doctor
automates that judgment. Everything else in the original proposal — detect
via scan-computed pure functions, Drift view with side-by-side, dry-run
Doctor, write-path hardening, opt-in-only auto-conform — carries over
unchanged.

## Final revision after industry survey

Two reference points from the wider ecosystem:

- **The established way** (MusicBrainz Picard, beets): match files against a
  canonical database, identify audio by *fingerprint* so identity survives
  missing or wrong tags — and, crucially, **write the permanent IDs (MBIDs)
  into the file itself**, so identity travels with the file forever and any
  future tool can pick up where the last one left off.
- **The current frontier**: identity and metadata derived from the audio
  *content* (fingerprinting everywhere, AI auto-tagging) — the text fields
  are treated as disposable projections of a durable content identity.

The idea worth stealing is not the external database (a network dependency
and a second source of truth — fails our simplicity principle) but the
**identity-travels-inside-the-file pattern**. Our app has something Picard
has to reconstruct: at download time it holds the ground truth with
certainty — Spotify track ID, canonical title/album/artists, expected
duration, source URL. Today that provenance is discarded; only the mutable
display tags remain.

**Change: stamp provenance into every file the app writes.** A compact
freeform MP4 atom (`----:com.hibyloader:provenance`, JSON: spotify track id,
canonical title/album/album-artist, track number/total, expected duration,
source URL, written-at) — invisible to the HiBy, costs ~300 bytes, no
network, no new binaries, and the file itself becomes the record.

Doctor's repair precedence becomes:

1. **Stamp** (exact): a stamped file knows what it is and where it came
   from — repairs in either direction are certain, and consensus ties for
   stamped files cannot occur. The Free incident becomes: "this is *Free*,
   track 8 of the Deluxe soundtrack, placed in *KPop Demon Hunters* —
   conform display tags to this folder's names, keep provenance intact."
2. **Consensus** (heuristic): the folder-majority rule, now needed only for
   foreign files that arrived without a stamp.
3. **Ask**: unresolvable ties, as before.

Bonus from the stamp, serving the verification mission directly: Doctor can
flag files whose actual audio duration deviates materially from the stamped
expected duration — catching wrong-video downloads *after* the fact, not
just at match time.

AcoustID/Chromaprint fingerprinting for identifying *foreign* files stays a
non-goal for now (bundled binary + network service + API key against a
personal library that is overwhelmingly app-written) — the design leaves
room for it as a future optional enrichment behind the same Drift view.

## Non-goals

Watching the filesystem live (complexity, card removal races), policing
©ART, editing lyrics content, or any persistent database.
