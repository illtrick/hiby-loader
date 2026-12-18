import shutil
from pathlib import Path
import pytest
from mutagen.mp4 import MP4
from hibyloader import libfs
from hibyloader.libfs import LibFsError

FIX = Path(__file__).parent / "fixtures" / "tone.m4a"

def tagged(dst: Path, title="Song", artist="Artist", album="Album"):
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(FIX, dst)
    m = MP4(dst)
    m["\xa9nam"] = [title]; m["\xa9ART"] = [artist]; m["aART"] = [artist]; m["\xa9alb"] = [album]
    m.save()
    return dst

@pytest.fixture
def music(tmp_path):
    root = tmp_path / "Music"
    tagged(root / "Artist" / "Album" / "01 - Song.m4a")
    (root / "Artist" / "Album" / "01 - Song.lrc").write_text("[00:01.00] la", encoding="utf-8")
    tagged(root / "Artist" / "Album" / "02 - Other.m4a", title="Other")
    (root / "Artist" / "Album" / "._03 - junk.m4a").write_bytes(b"\x00" * 64)
    (root / "Artist" / ".DS_Store").write_bytes(b"\x00")
    return root

def test_plan_delete_pairs_lrc(music):
    plan = libfs.plan_delete(music, ["Artist/Album/01 - Song.m4a"])
    assert plan["files"] == 2                      # m4a + lrc
    assert plan["bytes"] > 0

def test_delete_track_removes_lrc(music):
    libfs.delete(music, ["Artist/Album/01 - Song.m4a"])
    assert not (music / "Artist/Album/01 - Song.m4a").exists()
    assert not (music / "Artist/Album/01 - Song.lrc").exists()
    assert (music / "Artist/Album/02 - Other.m4a").exists()

def test_delete_folder_recursive(music):
    r = libfs.delete(music, ["Artist/Album"])
    assert not (music / "Artist/Album").exists()
    assert r["files"] >= 3

def test_rename_track(music):
    r = libfs.rename_track(music, "Artist/Album/01 - Song.m4a", "What? / Really?")
    new = music / "Artist/Album/01 - What_ _ Really_.m4a"
    assert new.exists() and not (music / "Artist/Album/01 - Song.m4a").exists()
    assert new.with_suffix(".lrc").exists()
    assert MP4(new)["\xa9nam"] == ["What? / Really?"]     # tag keeps punctuation
    assert r["renamed"] == 2

def test_rename_album_folder_rewrites_tags(music):
    libfs.rename_folder(music, "Artist/Album", "Great Album", level="album")
    d = music / "Artist" / "Great Album"
    assert d.is_dir()
    assert MP4(d / "01 - Song.m4a")["\xa9alb"] == ["Great Album"]
    assert MP4(d / "02 - Other.m4a")["\xa9alb"] == ["Great Album"]

def test_rename_artist_folder_rewrites_tags(music):
    libfs.rename_folder(music, "Artist", "Band", level="artist")
    f = music / "Band" / "Album" / "01 - Song.m4a"
    m = MP4(f)
    assert m["\xa9ART"] == ["Band"] and m["aART"] == ["Band"]

def test_case_only_rename(music):
    libfs.rename_folder(music, "Artist/Album", "ALBUM", level="album")
    names = [p.name for p in (music / "Artist").iterdir()]
    assert "ALBUM" in names

def test_collision_rejected(music):
    tagged(music / "Artist" / "Album2" / "01 - X.m4a")
    with pytest.raises(LibFsError):
        libfs.rename_folder(music, "Artist/Album", "Album2", level="album")
    assert (music / "Artist/Album").is_dir()       # untouched

def test_escape_rejected(music):
    for bad in ["../outside", "Artist/../../x", "C:\\Windows"]:
        with pytest.raises(LibFsError):
            libfs.delete(music, [bad])

def test_sibling_prefix_escape_rejected(music, tmp_path):
    # "Music2" shares the string prefix of "Music" — must still be jailed
    leak = tmp_path / "Music2" / "leak.m4a"
    leak.parent.mkdir()
    leak.write_bytes(b"\x00" * 64)
    with pytest.raises(LibFsError):
        libfs.delete(music, ["../Music2/leak.m4a"])
    assert leak.exists()

def test_junk_find_and_clean(music):
    found = libfs.find_junk(music)
    assert len(found) == 2
    r = libfs.clean_junk(music)
    assert r["files"] == 2
    assert libfs.find_junk(music) == []
