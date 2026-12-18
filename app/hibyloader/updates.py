"""Self-update for the components that rot (plan 2026-09-13).

yt-dlp is the fast-rotting one (YouTube arms race — see the 0.2.2 incident).
It is pure Python, so the fix is a hot update: fetch the latest wheel from
PyPI, sha256-verify it, extract the package into data\\packages, and activate
that copy via a targeted sys.meta_path finder. The finder is required because
PyInstaller's FrozenImporter sits on meta_path and beats any sys.path entry —
plain path precedence cannot shadow a frozen module. After the swap we purge
yt_dlp* from sys.modules; the downloader imports lazily per call, so the new
version takes effect with no restart. A rollback copy is kept and restored
automatically if the updated package fails to import.

The app updates itself from GitHub releases (plan 2026-12-17): download the
release zip, verify its sha256, stage it, and hand off to a detached
PowerShell helper that swaps the files after the app exits, starts the new
version, and rolls back if it doesn't come up. ffmpeg has no updater: it
churns rarely and rides app releases."""
from __future__ import annotations
import hashlib
import io
import json
import logging
import re
import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path
from typing import Callable

PYPI_JSON = "https://pypi.org/pypi/{name}/json"
log = logging.getLogger("hibyloader.updates")


class UpdateError(RuntimeError):
    pass


def _http_get(url: str, timeout: int = 60):
    import requests
    r = requests.get(url, timeout=timeout, headers={"User-Agent": "HibyLoader"})
    r.raise_for_status()
    return r


# ---------- versions ----------

def parse_version(v: str) -> tuple:
    parts = []
    for p in str(v).strip().lstrip("vV").replace("-", ".").split("."):
        parts.append(int(p) if p.isdigit() else 0)
    return tuple(parts)


def is_newer(candidate: str, current: str) -> bool:
    return parse_version(candidate) > parse_version(current)


# ---------- overlay activation (the FrozenImporter workaround) ----------

class _ShadowFinder:
    """meta_path finder that resolves one package (and its submodules) from a
    specific directory, ahead of PyInstaller's FrozenImporter."""

    def __init__(self, root: str, package: str):
        self.root, self.package = root, package

    def find_spec(self, fullname, path=None, target=None):
        if fullname != self.package and not fullname.startswith(self.package + "."):
            return None
        from importlib.machinery import PathFinder
        search = [self.root] if fullname == self.package else path
        return PathFinder.find_spec(fullname, search)

    def __repr__(self):
        return f"<ShadowFinder {self.package} @ {self.root}>"


def packages_dir(data_dir: Path) -> Path:
    return Path(data_dir) / "packages"


def activate(data_dir: Path, package: str = "yt_dlp") -> bool:
    """Install the ShadowFinder for `package` if an overlay exists. Call at
    startup BEFORE anything imports the package. Idempotent."""
    d = packages_dir(data_dir)
    if not (d / package).is_dir():
        return False
    sys.meta_path[:] = [f for f in sys.meta_path
                        if not (isinstance(f, _ShadowFinder) and f.package == package)]
    sys.meta_path.insert(0, _ShadowFinder(str(d), package))
    return True


def deactivate_all() -> None:
    sys.meta_path[:] = [f for f in sys.meta_path if not isinstance(f, _ShadowFinder)]


def purge_modules(package: str) -> None:
    for k in list(sys.modules):
        if k == package or k.startswith(package + "."):
            del sys.modules[k]


# ---------- fetch + install ----------

def check_pypi(name: str = "yt-dlp", get: Callable = _http_get) -> dict:
    data = get(PYPI_JSON.format(name=name)).json()
    version = data["info"]["version"]
    wheel = next((f for f in data.get("urls", [])
                  if f.get("filename", "").endswith("py3-none-any.whl")), None)
    return {"version": version,
            "wheel_url": wheel["url"] if wheel else None,
            "sha256": (wheel.get("digests") or {}).get("sha256") if wheel else None}


def install_wheel_bytes(wheel: bytes, package: str, data_dir: Path,
                        expect_sha256: str | None = None) -> None:
    if expect_sha256:
        actual = hashlib.sha256(wheel).hexdigest()
        if actual != expect_sha256:
            raise UpdateError("download corrupted (sha256 mismatch) — try again")
    dest = packages_dir(data_dir)
    new = dest.with_name("packages.new")
    if new.exists():
        shutil.rmtree(new)
    new.mkdir(parents=True)
    with zipfile.ZipFile(io.BytesIO(wheel)) as z:
        names = [n for n in z.namelist() if n.startswith(package + "/")]
        if not names:
            raise UpdateError(f"wheel does not contain a {package}/ package")
        for n in names:
            if ".." in n or n.startswith("/") or ":" in n:
                raise UpdateError(f"unsafe path in wheel: {n}")
            z.extract(n, new)
    old = dest.with_name("packages.old")
    if old.exists():
        shutil.rmtree(old)
    if dest.exists():
        dest.rename(old)          # rollback copy
    new.rename(dest)


def _active_version(import_name: str) -> str:
    try:
        mod = __import__(import_name)
        v = getattr(mod, "__version__", None)
        if not v:
            v = getattr(getattr(mod, "version", None), "__version__", None)
        return str(v) if v else "unknown"
    except Exception:
        return "unknown"


def update_package(data_dir: Path, pypi_name: str, import_name: str,
                   get: Callable = _http_get) -> dict:
    """Fetch latest from PyPI, install the overlay, hot-swap the module.
    Rolls back (and re-raises as UpdateError) if the new copy fails to load."""
    info = check_pypi(pypi_name, get=get)
    if not info["wheel_url"]:
        raise UpdateError(f"no universal wheel on PyPI for {pypi_name} {info['version']}")
    wheel = get(info["wheel_url"]).content
    install_wheel_bytes(wheel, import_name, data_dir, info["sha256"])
    activate(data_dir, import_name)
    purge_modules(import_name)
    try:
        __import__(import_name)                     # smoke import
        active = _active_version(import_name)
        if active == "unknown":
            raise RuntimeError("updated package exposes no version")
    except Exception as e:
        d = packages_dir(data_dir)
        old = d.with_name("packages.old")
        if d.exists():
            shutil.rmtree(d)
        if old.exists():
            old.rename(d)
        else:
            deactivate_all()                        # fall back to frozen copy
        purge_modules(import_name)
        raise UpdateError(f"update failed to load and was rolled back ({e})") from e
    return {"version": active}


def update_ytdlp(data_dir: Path, get: Callable = _http_get) -> dict:
    return update_package(data_dir, "yt-dlp", "yt_dlp", get=get)


def active_ytdlp_version() -> str:
    return _active_version("yt_dlp")


# ---------- stale overlay (app update bundled a newer yt-dlp) ----------

_VERSION_RE = re.compile(r"""__version__\s*=\s*['"]([^'"]+)['"]""")


def _overlay_version(data_dir: Path, package: str) -> str | None:
    root = packages_dir(data_dir) / package
    for f in (root / "version.py", root / "__init__.py"):
        try:
            m = _VERSION_RE.search(f.read_text(encoding="utf-8"))
            if m:
                return m.group(1)
        except OSError:
            continue
    return None


def _bundled_version(package: str) -> str:
    """Version of the package the app ships with: imported with any overlay
    finder out of the way, then purged so the real import starts clean."""
    saved = [f for f in sys.meta_path if isinstance(f, _ShadowFinder) and f.package == package]
    sys.meta_path[:] = [f for f in sys.meta_path if f not in saved]
    purge_modules(package)
    try:
        return _active_version(package)
    finally:
        purge_modules(package)
        sys.meta_path[0:0] = saved


def prune_stale_overlay(data_dir: Path, package: str = "yt_dlp") -> str | None:
    """An overlay always shadows the bundled copy, so after an app update that
    ships a newer package, an older overlay would win. Keep it only if newer.
    Returns None (no overlay), "kept" or "removed". Call before activate()."""
    ov = _overlay_version(data_dir, package)
    if ov is None:
        return None
    bundled = _bundled_version(package)
    if bundled == "unknown" or is_newer(ov, bundled):
        return "kept"
    shutil.rmtree(packages_dir(data_dir), ignore_errors=True)
    log.info("removed %s overlay %s: bundled %s is newer or equal", package, ov, bundled)
    return "removed"


# ---------- app self-update (plan 2026-12-17-app-self-update.md) ----------

REPO = "illtrick/hiby-loader"
RELEASES_LATEST = f"https://api.github.com/repos/{REPO}/releases/latest"
ASSET_RE = re.compile(r"^HibyLoader-v(.+)-win64\.zip$")
_NO_WINDOW = 0x08000000


def _gh_api(path: str) -> dict | None:
    """Private-repo path: the authenticated gh CLI, when installed."""
    try:
        r = subprocess.run(["gh", "api", path], capture_output=True, text=True,
                           timeout=20, creationflags=_NO_WINDOW)
        return json.loads(r.stdout) if r.returncode == 0 else None
    except Exception:
        return None


def parse_release(data: dict) -> dict:
    tag = (data.get("tag_name") or "").lstrip("vV")
    asset = next((a for a in data.get("assets") or [] if ASSET_RE.match(a.get("name", ""))), None)
    digest = (asset or {}).get("digest") or ""
    return {"latest": tag or None, "url": data.get("html_url"),
            "notes": data.get("body") or "",
            "asset": None if not asset else {
                "name": asset["name"], "size": int(asset.get("size") or 0),
                "sha256": digest.split(":", 1)[1] if digest.startswith("sha256:") else None,
                "download_url": asset.get("browser_download_url")}}


def check_app_latest(get: Callable = _http_get, gh: Callable = _gh_api) -> dict:
    """Latest release: anonymous API first (works once releases are public),
    then the gh CLI (private repo)."""
    try:
        info = parse_release(get(RELEASES_LATEST, timeout=15).json())
        if info["latest"]:
            return {**info, "via": "public"}
    except Exception:
        pass
    data = gh(f"repos/{REPO}/releases/latest")
    if data:
        info = parse_release(data)
        if info["latest"]:
            return {**info, "via": "gh"}
    return {"latest": None, "url": None, "asset": None, "notes": "",
            "note": "App update check unavailable (offline, or the repo is private "
                    "and the GitHub CLI isn't signed in)."}


def _sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _gh_download(tag: str, name: str, dest: Path, total: int,
                 progress: Callable[[float], None]) -> None:
    proc = subprocess.Popen(["gh", "release", "download", f"v{tag}", "-R", REPO,
                             "-p", name, "-D", str(dest), "--clobber"],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                            creationflags=_NO_WINDOW)
    while proc.poll() is None:
        got = sum(f.stat().st_size for f in dest.iterdir() if f.is_file())
        if total:
            progress(min(99.0, 100.0 * got / total))
        time.sleep(0.4)
    if proc.returncode != 0:
        raise UpdateError(f"download failed: {(proc.stderr.read() or '').strip()[:300]}")


def download_app(info: dict, dest: Path, progress: Callable[[float], None],
                 get: Callable = _http_get) -> Path:
    """Fetch the release zip into dest and verify its sha256."""
    asset = info.get("asset")
    if not asset:
        raise UpdateError("the release has no Windows build attached")
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    target = dest / asset["name"]
    target.unlink(missing_ok=True)
    if info.get("via") == "public" and asset.get("download_url"):
        r = get(asset["download_url"], timeout=60)
        done = 0
        with open(target, "wb") as f:
            for chunk in r.iter_content(1 << 16):
                f.write(chunk)
                done += len(chunk)
                if asset["size"]:
                    progress(min(99.0, 100.0 * done / asset["size"]))
    else:
        _gh_download(info["latest"], asset["name"], dest, asset["size"], progress)
    if not target.exists():
        raise UpdateError("download finished but the file is missing")
    if asset.get("sha256") and _sha256_file(target) != asset["sha256"]:
        target.unlink(missing_ok=True)
        raise UpdateError("download corrupted (sha256 mismatch) — try again")
    progress(100.0)
    return target


def stage_app(zip_path: Path, staged_root: Path) -> Path:
    """Validate the build zip and extract it to staged_root/HibyLoader.
    Entries under data\\ are never extracted: user data is not the update's."""
    staged_root = Path(staged_root)
    if staged_root.exists():
        shutil.rmtree(staged_root)
    staged = staged_root / "HibyLoader"
    staged.mkdir(parents=True)
    try:
        z = zipfile.ZipFile(zip_path)
    except zipfile.BadZipFile as e:
        raise UpdateError(f"download is not a valid zip ({e})") from e
    with z:
        bad = z.testzip()
        if bad:
            raise UpdateError(f"download is corrupted ({bad})")
        names = {i.filename: i.filename.replace("\\", "/") for i in z.infolist()}
        norm = set(names.values())
        if "HibyLoader.exe" not in norm or not any(n.startswith("_internal/") for n in norm):
            raise UpdateError("the download is not a HiBy Loader build")
        for raw, n in names.items():
            if n.startswith("/") or ":" in n or ".." in n.split("/"):
                raise UpdateError(f"unsafe path in update: {raw}")
            if n == "data" or n.startswith("data/") or n.endswith("/"):
                continue
            out = staged / Path(*n.split("/"))
            out.parent.mkdir(parents=True, exist_ok=True)
            with z.open(raw) as src, open(out, "wb") as dst:
                shutil.copyfileobj(src, dst)
    return staged


# Runs detached after the app exits. ASCII only (Windows PowerShell 5.1 reads
# BOM-less scripts in the ANSI code page).
HELPER_PS1 = r"""
param(
  [Parameter(Mandatory=$true)][string]$InstallDir,
  [Parameter(Mandatory=$true)][string]$StagedDir,
  [Parameter(Mandatory=$true)][string]$DataDir,
  [Parameter(Mandatory=$true)][string]$NewVersion,
  [string]$OldVersion = "",
  [int]$WaitPid = 0,
  [string]$ExeName = "HibyLoader.exe",
  [string]$WindowStyle = "Normal",
  [int]$TimeoutSec = 45,
  [int]$AliveSec = 4
)
$ErrorActionPreference = "Stop"
$logDir = Join-Path $DataDir "logs"
New-Item -ItemType Directory -Force $logDir | Out-Null
$logFile = Join-Path $logDir "update.log"
$updDir = Join-Path $DataDir "update"
New-Item -ItemType Directory -Force $updDir | Out-Null
$resultFile = Join-Path $updDir "result.json"
$backup = Join-Path $InstallDir ".update-backup"
$items = @($ExeName, "_internal", "tools")

function Log($m) { Add-Content -LiteralPath $logFile -Value ("{0} {1}" -f (Get-Date -Format s), $m) }
function Result($status, $reason, $procId) {
  @{ status = $status; reason = $reason; from = $OldVersion; to = $NewVersion;
     pid = $procId; at = (Get-Date -Format s) } | ConvertTo-Json | Set-Content -LiteralPath $resultFile
}
function Retry([scriptblock]$act, $what) {
  for ($i = 0; $i -lt 40; $i++) { try { & $act; return } catch { Start-Sleep -Milliseconds 250 } }
  throw "could not $what"
}
function Launch {
  $exe = Join-Path $InstallDir $ExeName
  return Start-Process -FilePath $exe -WorkingDirectory $InstallDir -WindowStyle $WindowStyle -PassThru
}
function KillTree($p) {
  if ($p -and -not $p.HasExited) { & taskkill.exe /PID $p.Id /T /F | Out-Null }
}
function Restore($names) {
  foreach ($n in $names) {
    $cur = Join-Path $InstallDir $n
    $bak = Join-Path $backup $n
    if (Test-Path -LiteralPath $bak) {
      if (Test-Path -LiteralPath $cur) { Retry { Remove-Item -LiteralPath $cur -Recurse -Force } "remove $cur" }
      Retry { Move-Item -LiteralPath $bak -Destination $cur -Force } "restore $n"
    }
  }
}

Log "update $OldVersion -> ${NewVersion}: waiting for the app (pid $WaitPid) to close"
if ($WaitPid -gt 0) {
  try { Wait-Process -Id $WaitPid -Timeout 90 -ErrorAction SilentlyContinue } catch {}
  if (Get-Process -Id $WaitPid -ErrorAction SilentlyContinue) {
    Log "the app did not close; update abandoned"
    Result "failed" "the app did not close" 0
    exit 1
  }
}

$newNames = @(Get-ChildItem -LiteralPath $StagedDir -Force | Where-Object { $_.Name -ne "data" } | ForEach-Object { $_.Name })
$allNames = @($items + $newNames | Select-Object -Unique)
if (Test-Path -LiteralPath $backup) { Remove-Item -LiteralPath $backup -Recurse -Force }
New-Item -ItemType Directory $backup | Out-Null

try {
  foreach ($n in $allNames) {
    $p = Join-Path $InstallDir $n
    if (Test-Path -LiteralPath $p) { Retry { Move-Item -LiteralPath $p -Destination (Join-Path $backup $n) -Force } "back up $n" }
  }
  foreach ($n in $newNames) {
    Retry { Move-Item -LiteralPath (Join-Path $StagedDir $n) -Destination (Join-Path $InstallDir $n) -Force } "install $n"
  }
} catch {
  Log "swap failed: $_ ; restoring the previous version"
  Restore $allNames
  $old = Launch
  Result "rolled_back" "files could not be replaced: $_" $old.Id
  exit 1
}

$startup = Join-Path $DataDir "startup.log"
Remove-Item -LiteralPath $startup -ErrorAction SilentlyContinue
Log "installed; starting $NewVersion"
$proc = Launch
$deadline = (Get-Date).AddSeconds($TimeoutSec)
$ok = $false
while ((Get-Date) -lt $deadline) {
  if ((Test-Path -LiteralPath $startup) -and ((Get-Content -LiteralPath $startup -Raw) -match ("app " + [regex]::Escape($NewVersion)))) { $ok = $true; break }
  if ($proc.HasExited) { break }
  Start-Sleep -Milliseconds 300
}
if ($ok) { Start-Sleep -Seconds $AliveSec; if ($proc.HasExited) { $ok = $false } }

if ($ok) {
  Remove-Item -LiteralPath $backup -Recurse -Force -ErrorAction SilentlyContinue
  Remove-Item -LiteralPath (Split-Path $StagedDir -Parent) -Recurse -Force -ErrorAction SilentlyContinue
  Log "update to $NewVersion succeeded"
  Result "ok" "" $proc.Id
  exit 0
}

Log "$NewVersion did not start; rolling back"
KillTree $proc
Start-Sleep -Seconds 1
Restore $allNames
$old = Launch
Log "previous version restored"
Result "rolled_back" "the new version did not start" $old.Id
exit 1
"""


def launch_update_helper(install_dir: Path, staged_dir: Path, data_dir: Path,
                         new_version: str, old_version: str, wait_pid: int,
                         exe_name: str = "HibyLoader.exe", window_style: str = "Normal",
                         timeout_s: int = 45, alive_s: int = 4) -> subprocess.Popen:
    """Write the helper and start it detached, so it outlives the app."""
    upd = Path(data_dir) / "update"
    upd.mkdir(parents=True, exist_ok=True)
    (upd / "result.json").unlink(missing_ok=True)
    script = upd / "apply_update.ps1"
    script.write_text(HELPER_PS1, encoding="ascii")
    args = ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
            "-File", str(script),
            "-InstallDir", str(install_dir), "-StagedDir", str(staged_dir),
            "-DataDir", str(data_dir), "-NewVersion", new_version,
            "-OldVersion", old_version, "-WaitPid", str(wait_pid), "-ExeName", exe_name,
            "-WindowStyle", window_style, "-TimeoutSec", str(timeout_s),
            "-AliveSec", str(alive_s)]
    # Hidden console of its own (DETACHED_PROCESS has none, and PowerShell
    # exits at once without one). Windows doesn't end children when the parent
    # exits; breaking away from any job object covers launchers that would.
    flags = _NO_WINDOW | 0x00000200             # + CREATE_NEW_PROCESS_GROUP
    try:
        return subprocess.Popen(args, creationflags=flags | 0x01000000,   # + BREAKAWAY_FROM_JOB
                                close_fds=True)
    except OSError:
        return subprocess.Popen(args, creationflags=flags, close_fds=True)


def read_update_result(data_dir: Path) -> dict | None:
    """The helper's outcome from the last update, once; the file is removed."""
    f = Path(data_dir) / "update" / "result.json"
    try:
        data = json.loads(f.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None
    f.unlink(missing_ok=True)
    return data
