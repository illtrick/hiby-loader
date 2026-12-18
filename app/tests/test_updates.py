import io
import json
import sys
import zipfile
from pathlib import Path
import pytest
from hibyloader import updates
from hibyloader.updates import UpdateError


def make_wheel(version="2.0", pkg="fakepkg", body=""):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(f"{pkg}/__init__.py", f'__version__ = "{version}"\n{body}')
        z.writestr(f"{pkg}/util.py", "answer = 42\n")
        z.writestr(f"{pkg}-{version}.dist-info/METADATA", "Name: fakepkg\n")
    return buf.getvalue()


@pytest.fixture(autouse=True)
def clean_fakepkg():
    yield
    updates.purge_modules("fakepkg")
    updates.deactivate_all()


def test_version_compare():
    assert updates.is_newer("2026.8.19", "2026.7.4")
    assert not updates.is_newer("2026.7.4", "2026.8.19")
    assert updates.is_newer("0.3.0", "0.2.2")
    assert updates.is_newer("v0.3.0", "0.2.2")
    assert not updates.is_newer("0.2.2", "0.2.2")


def test_check_pypi_picks_universal_wheel():
    payload = {"info": {"version": "2026.9.1"}, "urls": [
        {"filename": "yt_dlp-2026.9.1.tar.gz", "url": "https://x/sdist"},
        {"filename": "yt_dlp-2026.9.1-py3-none-any.whl",
         "url": "https://x/wheel", "digests": {"sha256": "abc"}},
    ]}
    class R:
        def json(self):
            return payload
    info = updates.check_pypi("yt-dlp", get=lambda url, **k: R())
    assert info == {"version": "2026.9.1", "wheel_url": "https://x/wheel", "sha256": "abc"}


def test_install_verifies_sha(tmp_path):
    wheel = make_wheel()
    with pytest.raises(UpdateError, match="sha256"):
        updates.install_wheel_bytes(wheel, "fakepkg", tmp_path, expect_sha256="0" * 64)


def test_install_rejects_unsafe_paths(tmp_path):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("fakepkg/../evil.py", "boom")
    with pytest.raises(UpdateError):
        updates.install_wheel_bytes(buf.getvalue(), "fakepkg", tmp_path)


def test_shadow_activation_and_purge(tmp_path):
    # decoy "frozen" copy v1 at the END of sys.path
    decoy = tmp_path / "decoy"
    (decoy / "fakepkg").mkdir(parents=True)
    (decoy / "fakepkg" / "__init__.py").write_text('__version__ = "1.0"', encoding="utf-8")
    sys.path.append(str(decoy))
    try:
        updates.install_wheel_bytes(make_wheel("2.0"), "fakepkg", tmp_path)
        updates.activate(tmp_path, "fakepkg")
        updates.purge_modules("fakepkg")
        import fakepkg
        assert fakepkg.__version__ == "2.0"           # overlay beats decoy
        from fakepkg import util
        assert util.answer == 42                       # submodules come from overlay
        updates.deactivate_all()
        updates.purge_modules("fakepkg")
        import fakepkg
        assert fakepkg.__version__ == "1.0"           # decoy visible again
    finally:
        sys.path.remove(str(decoy))


def fake_get_factory(wheel: bytes, version="2.0"):
    import hashlib
    sha = hashlib.sha256(wheel).hexdigest()
    def get(url, **k):
        class R:
            content = wheel
            def json(self):
                return {"info": {"version": version}, "urls": [
                    {"filename": f"fakepkg-{version}-py3-none-any.whl",
                     "url": "https://x/wheel", "digests": {"sha256": sha}}]}
        return R()
    return get


def test_update_package_end_to_end(tmp_path):
    out = updates.update_package(tmp_path, "fakepkg", "fakepkg",
                                 get=fake_get_factory(make_wheel("2.0")))
    assert out["version"] == "2.0"
    import fakepkg
    assert fakepkg.__version__ == "2.0"


def test_update_rolls_back_on_broken_package(tmp_path):
    updates.update_package(tmp_path, "fakepkg", "fakepkg",
                           get=fake_get_factory(make_wheel("2.0")))
    broken = make_wheel("3.0", body="raise RuntimeError('broken update')")
    with pytest.raises(UpdateError, match="rolled back"):
        updates.update_package(tmp_path, "fakepkg", "fakepkg",
                               get=fake_get_factory(broken, "3.0"))
    import fakepkg
    assert fakepkg.__version__ == "2.0"               # previous overlay restored


RELEASE_JSON = {
    "tag_name": "v0.9.0", "html_url": "https://x/rel", "body": "## Added\n- things",
    "assets": [
        {"name": "notes.txt", "size": 1, "browser_download_url": "https://x/n"},
        {"name": "HibyLoader-v0.9.0-win64.zip", "size": 1234,
         "digest": "sha256:" + "ab" * 32,
         "browser_download_url": "https://x/HibyLoader-v0.9.0-win64.zip"},
    ]}


class _Resp:
    def __init__(self, data=None, content=b""):
        self._data, self.content = data, content
    def json(self):
        return self._data
    def iter_content(self, n):
        for i in range(0, len(self.content), 4):
            yield self.content[i:i + 4]
    headers = {}


def _raise(*a, **k):
    raise OSError("404 private")


def test_app_check_graceful_when_unreachable():
    out = updates.check_app_latest(get=_raise, gh=lambda path: None)
    assert out["latest"] is None and "note" in out


def test_app_check_public_release():
    out = updates.check_app_latest(get=lambda url, **k: _Resp(RELEASE_JSON), gh=lambda p: None)
    assert out["latest"] == "0.9.0" and out["via"] == "public"
    assert out["asset"] == {"name": "HibyLoader-v0.9.0-win64.zip", "size": 1234,
                            "sha256": "ab" * 32,
                            "download_url": "https://x/HibyLoader-v0.9.0-win64.zip"}
    assert out["notes"].startswith("## Added")


def test_app_check_uses_gh_cli_for_private_repo():
    seen = []
    out = updates.check_app_latest(get=_raise, gh=lambda path: seen.append(path) or RELEASE_JSON)
    assert out["latest"] == "0.9.0" and out["via"] == "gh"
    assert seen == ["repos/illtrick/hiby-loader/releases/latest"]


def test_download_public_verifies_sha(tmp_path):
    import hashlib
    payload = b"zipbytes" * 10
    info = {"latest": "0.9.0", "via": "public",
            "asset": {"name": "HibyLoader-v0.9.0-win64.zip", "size": len(payload),
                      "sha256": hashlib.sha256(payload).hexdigest(),
                      "download_url": "https://x/z"}}
    pcts = []
    out = updates.download_app(info, tmp_path, pcts.append,
                               get=lambda url, **k: _Resp(content=payload))
    assert out.read_bytes() == payload and pcts and pcts[-1] == 100
    info["asset"]["sha256"] = "0" * 64
    with pytest.raises(UpdateError, match="sha256"):
        updates.download_app(info, tmp_path, lambda p: None,
                             get=lambda url, **k: _Resp(content=payload))
    assert not (tmp_path / "HibyLoader-v0.9.0-win64.zip").exists()   # bad file removed


def make_build_zip(path, extra=None, sep="/"):
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("HibyLoader.exe", b"MZ fake")
        z.writestr(f"_internal{sep}base.dll", b"x")
        z.writestr(f"tools{sep}ffmpeg.exe", b"y")
        for name, data in (extra or {}).items():
            z.writestr(name, data)
    return path


def test_stage_app_extracts_and_skips_data(tmp_path):
    z = make_build_zip(tmp_path / "u.zip", {"data/config.json": "{}"})
    staged = updates.stage_app(z, tmp_path / "staged")
    assert (staged / "HibyLoader.exe").exists()
    assert (staged / "_internal" / "base.dll").exists()
    assert not (staged / "data").exists()           # never ship or overwrite user data


def test_stage_app_handles_backslash_entries(tmp_path):
    z = make_build_zip(tmp_path / "u.zip", sep="\\")   # PowerShell 5.1 Compress-Archive style
    staged = updates.stage_app(z, tmp_path / "staged")
    assert (staged / "_internal" / "base.dll").exists()


def test_stage_app_rejects_wrong_layout(tmp_path):
    p = tmp_path / "u.zip"
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("readme.txt", "not an app")
    with pytest.raises(UpdateError, match="not a HiBy Loader build"):
        updates.stage_app(p, tmp_path / "staged")


def test_stage_app_rejects_unsafe_paths(tmp_path):
    z = make_build_zip(tmp_path / "u.zip", {"../evil.exe": "x"})
    with pytest.raises(UpdateError, match="unsafe"):
        updates.stage_app(z, tmp_path / "staged")


def _overlay(tmp_path, version):
    d = tmp_path / "packages" / "fakepkg"
    d.mkdir(parents=True)
    (d / "__init__.py").write_text(f'__version__ = "{version}"', encoding="utf-8")


def _decoy(tmp_path, version):
    decoy = tmp_path / "decoy"
    (decoy / "fakepkg").mkdir(parents=True)
    (decoy / "fakepkg" / "__init__.py").write_text(f'__version__ = "{version}"', encoding="utf-8")
    sys.path.append(str(decoy))
    return decoy


def test_stale_overlay_is_removed(tmp_path):
    _overlay(tmp_path, "2.0")
    decoy = _decoy(tmp_path, "3.0")             # the app now bundles something newer
    try:
        assert updates.prune_stale_overlay(tmp_path, "fakepkg") == "removed"
        assert not (tmp_path / "packages").exists()
    finally:
        sys.path.remove(str(decoy))


def test_newer_overlay_is_kept(tmp_path):
    _overlay(tmp_path, "4.0")
    decoy = _decoy(tmp_path, "3.0")
    try:
        assert updates.prune_stale_overlay(tmp_path, "fakepkg") == "kept"
        assert (tmp_path / "packages" / "fakepkg").is_dir()
        assert "fakepkg" not in sys.modules     # probing left no trace behind
    finally:
        sys.path.remove(str(decoy))


@pytest.mark.live
def test_pypi_live_contract():
    info = updates.check_pypi("yt-dlp")
    assert info["wheel_url"] and info["sha256"] and updates.parse_version(info["version"]) > (2026,)
