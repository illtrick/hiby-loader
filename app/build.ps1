# build.ps1 - build the portable HibyLoader zip. Run from app\.
# Builds into build\release (never dist\HibyLoader): people run the app from
# dist\HibyLoader, and PyInstaller deletes its output folder on every build,
# which would wipe that install's data\ (settings, logs, yt-dlp updates) and
# fail outright while the app is open.
$ErrorActionPreference = "Stop"

$version = (Select-String -Path "hibyloader\__init__.py" -Pattern '__version__ = "(.+)"').Matches.Groups[1].Value
Write-Host "Building HibyLoader v$version"
$out = "build\release"
$app = "$out\HibyLoader"

python -m pytest tests -q -m "not live"
if ($LASTEXITCODE -ne 0) { throw "tests failed" }

pip install -q pyinstaller
pyinstaller HibyLoader.spec --noconfirm --distpath $out
if ($LASTEXITCODE -ne 0) { throw "pyinstaller failed" }

# Bundle ffmpeg + ffprobe (resolve winget shims/symlinks to the real files)
New-Item -ItemType Directory -Force "$app\tools" | Out-Null
foreach ($tool in "ffmpeg", "ffprobe") {
    $src = (Get-Command $tool -ErrorAction Stop).Source
    $item = Get-Item $src
    if ($item.Target) { $src = $item.Target }   # symlink -> real exe
    Copy-Item $src "$app\tools\$tool.exe" -Force
    $len = (Get-Item "$app\tools\$tool.exe").Length
    if ($len -lt 1MB) { throw "$tool.exe looks like a shim ($len bytes) - point PATH at the real binaries" }
}

# Without this next to the exe, a copy unzipped from a browser download crashes
# at start (.NET won't load internet-marked assemblies). See the file itself.
Copy-Item "HibyLoader.exe.config" "$app\HibyLoader.exe.config" -Force
if (-not (Test-Path "$app\HibyLoader.exe.config")) { throw "HibyLoader.exe.config missing from build" }

# A release must never carry anyone's settings or logs
if (Test-Path "$app\data") { throw "$app\data exists - refusing to ship user data" }

# Release builds: git tag (if exactly on one) must match __version__ (README Versioning)
$tag = $null
try { $tag = git describe --tags --exact-match 2>$null } catch {}
if ($tag -and ($tag -ne "v$version")) { throw "git tag $tag != v$version - bump __version__ or retag" }

New-Item -ItemType Directory -Force "dist" | Out-Null
$zip = "dist\HibyLoader-v$version-win64.zip"
Compress-Archive -Path "$app\*" -DestinationPath $zip -Force
$mb = [math]::Round((Get-Item $zip).Length / 1MB, 1)
Write-Host "$zip ready ($mb MB); unpacked build in $app"
exit 0   # don't leak the exit code of the git-describe probe above
