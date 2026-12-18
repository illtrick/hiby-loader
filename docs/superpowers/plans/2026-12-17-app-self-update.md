# App Self-Update Plan (branch: feat/app-self-update)

**Goal:** HiBy Loader updates itself from GitHub releases the way yt-dlp
already does: check, download, verify, install, restart, without the user
touching files.

## Constraints found up front

- The repo is **private**: anonymous GitHub requests 404 (as the release
  link did in a signed-out browser). The authenticated `gh` CLI works, and
  the app already uses it for the version check. Updates use the REST
  release JSON from either source; anonymous first (works if releases ever
  become public), `gh` second.
- GitHub publishes a **sha256 digest** per release asset; downloads are
  verified against it.
- A running onedir exe can't overwrite its own `HibyLoader.exe` /
  `_internal`. A small PowerShell helper, started detached, finishes the
  swap after the app exits.
- `data\` (settings, logs, yt-dlp overlay) is never touched by an update.

## Flow

1. **Check** (startup + Check for updates): latest release tag, asset
   name/size/digest, release notes.
2. **Download** `HibyLoader-v<ver>-win64.zip` to `data\update\` with
   progress; verify sha256; check the zip's CRCs and layout (`HibyLoader.exe`
   and `_internal\` at the root, nothing under `data\`).
3. **Stage**: extract to `data\update\staged\`.
4. **Install** (user confirms restart): write the helper, launch it detached
   with the app's PID, close the app. The helper waits for the exit, moves
   the current `HibyLoader.exe`, `_internal`, `tools` into a backup, moves
   the staged files in, and starts the new exe.
5. **Verify or roll back**: the helper waits for `data\startup.log` to say
   `app <new version>` and for the process to still be alive a few seconds
   later. Otherwise it restores the backup and restarts the old version.
   The outcome goes to `data\update\result.json` and `data\logs\update.log`;
   the app reports it on next start.

## Related fix

After an app update bundles a newer yt-dlp, an older hot-updated copy in
`data\packages` would still win (the overlay always shadows the bundled
copy). Startup now keeps the overlay only when it's newer than the
bundled version, and deletes it otherwise.

## Tests

- updates: release JSON parsing (anonymous + gh), digest verification,
  zip validation (layout, unsafe paths, `data\` entries), staging,
  overlay-vs-bundled decision.
- Helper script, run for real against fake installs (a `.cmd` stands in for
  the exe): successful swap keeps `data\` and removes the backup; a new
  version that never starts is rolled back and the old one relaunched.
- End-to-end with the real frozen build: swap a packaged install with a
  staged packaged build and verify it relaunches.

## Bootstrapping

0.4.0 can't update itself; the first version with this feature (0.5.0) is
installed by hand once. Every release after that installs in-app.
