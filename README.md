# HiBy Loader

Portable Windows desktop app for curating the music library on a HiBy portable
audio player's Micro SD Card:

- **Add Music** — paste a Spotify share link (album, playlist, artist, or
  track), review and confirm, and the app sources the audio from YouTube,
  tags it, embeds resized cover art, fetches synced `.lrc` lyrics, and writes
  verified files to the card in a clean `Music\Artist\Album\NN - Title.m4a`
  layout.
- **Library** — browse the card visually with cover art, play tracks with
  synced-lyric highlighting to verify they're what they claim, check health
  (missing art/lyrics, junk files, numbering gaps), and manage files
  (delete / rename / junk cleanup) with tags kept in sync.
- Safely eject the card when done.

**[Download the latest release](https://github.com/illtrick/hiby-loader/releases/latest)** —
unzip anywhere and run `HibyLoader.exe`. No installer, no admin rights,
nothing else to install (ffmpeg is bundled). Windows 10/11 x64. After that,
**Check for updates** (below the link box) installs new versions from inside
the app; your settings and logs in the `data` folder are kept.

> HiBy Loader is an independent project, not affiliated with or endorsed by
> HiBy. It downloads audio from YouTube; you're responsible for using it in
> line with the terms of the services involved.

| What | Where |
|------|-------|
| App source | [app/](app/) |
| Functional / technical specs | [docs/superpowers/specs/](docs/superpowers/specs/) |
| Implementation plans | [docs/superpowers/plans/](docs/superpowers/plans/) |
| Change history | [CHANGELOG.md](CHANGELOG.md) |

## Development

```powershell
cd app
pip install -r requirements.txt
python -m pytest tests -q -m "not live and not gui"   # offline suite
python -m pytest tests -q -m live                     # live network contracts
python -m pytest tests -q -m gui                      # opens real windows
python main.py                                        # run from source
.\build.ps1                                           # portable zip in dist\
```

## Versioning

- **Scheme:** [SemVer](https://semver.org) — `MAJOR.MINOR.PATCH`.
  - `0.x.y` during initial development; breaking changes allowed at `0.x` minor bumps.
  - `1.0.0` = first build that passes the packaged-app acceptance tests
    (FR-8 / §8.3 of the technical spec) on a clean Windows VM.
  - After 1.0: MAJOR = breaking change to on-card layout or app data format,
    MINOR = features, PATCH = fixes.
- **Source of truth:** `app/hibyloader/__init__.py` → `__version__`. Git tags
  (`vX.Y.Z`) must match it; `build.ps1` refuses to build a release when the
  tag ≠ `__version__`.
- **Releases:** GitHub Releases with the portable zip attached, named
  `HibyLoader-vX.Y.Z-win64.zip`. Every release gets a CHANGELOG entry.
- **Branching:** `main` always works; feature work on short-lived branches.

## History

The app grew out of a set of CLI pipeline scripts (the original Mac-era
workflow), retired after v0.2.1. This repository starts from a clean snapshot
of v0.5.0; the earlier development history is kept privately.
