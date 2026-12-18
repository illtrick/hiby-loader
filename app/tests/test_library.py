from pathlib import Path
from hibyloader.library import scan
from hibyloader.models import TrackInfo

def make_card(tmp_path: Path) -> Path:
    d = tmp_path / "Music" / "HUNTR_X" / "KPop Demon Hunters"
    d.mkdir(parents=True)
    (d / "01 - Golden.m4a").write_bytes(b"\x00" * 2048)
    r = tmp_path / "Music" / "Raffi" / "Baby Beluga"
    r.mkdir(parents=True)
    (r / "03 - Baby Beluga.m4a").write_bytes(b"\x00" * 2048)
    return tmp_path

def test_scan_counts(tmp_path):
    idx = scan(make_card(tmp_path))
    assert idx.stats() == {"artists": 2, "albums": 2, "tracks": 2}

def test_dupe_certain(tmp_path):
    idx = scan(make_card(tmp_path))
    t = TrackInfo("x", "Golden (from KPop Demon Hunters)", ["HUNTR/X"], 194000, 1)
    v = idx.find_dupe(t)
    assert v.verdict == "certain" and "01 - Golden" in v.existing

def test_dupe_maybe_on_gray_similarity(tmp_path):
    idx = scan(make_card(tmp_path))
    t = TrackInfo("x", "Baby Beluga Reprise", ["Raffi"], 60000, 1)
    assert idx.find_dupe(t).verdict == "maybe"

def test_dupe_none_for_stranger(tmp_path):
    idx = scan(make_card(tmp_path))
    t = TrackInfo("x", "Fireflies", ["Owl City"], 228000, 1)
    assert idx.find_dupe(t).verdict == "none"

def test_artist_folder_reuse(tmp_path):          # FR-6.4 / AT-6.c
    idx = scan(make_card(tmp_path))
    assert idx.suggest_artist_folder("Raffi, Ken Whiteley") == "Raffi"
    assert idx.suggest_artist_folder("Owl City") is None

# ---- health fields + junk exclusion (Library Browser L2) ----

def test_junk_excluded_from_scan(tmp_path):      # AT-B3.c regression
    root = make_card(tmp_path)
    d = root / "Music" / "Raffi" / "Baby Beluga"
    (d / "._03 - Baby Beluga.m4a").write_bytes(b"\x00" * 4096)   # AppleDouble
    (d / ".DS_Store").write_bytes(b"\x00")
    (d / "Thumbs.db").write_bytes(b"\x00")
    idx = scan(root)
    assert idx.stats()["tracks"] == 2                            # junk not counted
    assert not any("._" in e.path for e in idx.entries)
    assert len(idx.junk) == 3                                    # but reported

def test_health_fields(tmp_path):
    root = make_card(tmp_path)
    d = root / "Music" / "Raffi" / "Baby Beluga"
    (d / "03 - Baby Beluga.lrc").write_text("[00:01.00] baby beluga", encoding="utf-8")
    idx = scan(root)
    beluga = next(e for e in idx.entries if "Beluga" in e.path)
    golden = next(e for e in idx.entries if "Golden" in e.path)
    assert beluga.lyrics == "synced" and golden.lyrics == "none"
    assert beluga.number == 3 and golden.number == 1
    assert beluga.size_bytes == 2048
    assert beluga.has_art is False                               # fake bytes: no tags

def test_dupe_found_in_various_artists_playlist_folder(tmp_path):
    # Playlists save under "Various Artists", so the folder never matches the
    # track's artist; the file's own artist tag must count (2026-12-17).
    import shutil
    from pathlib import Path as _P
    from mutagen.mp4 import MP4
    d = tmp_path / "Music" / "Various Artists" / "Holiday Mix"
    d.mkdir(parents=True)
    f = d / "01 - Caroling, Caroling.m4a"
    shutil.copy(_P(__file__).parent / "fixtures" / "tone.m4a", f)
    m = MP4(f)
    m["\xa9nam"] = ["Caroling, Caroling"]
    m["\xa9ART"] = ["Nat King Cole, The Ralph Carmichael Orchestra"]
    m.save()
    idx = scan(tmp_path)
    t = TrackInfo("x", "Caroling, Caroling", ["Nat King Cole", "The Ralph Carmichael Orchestra"], 1000, 1)
    v = idx.find_dupe(t)
    assert v.verdict == "certain" and "Caroling" in v.existing

def test_subtree_scan(tmp_path):
    root = make_card(tmp_path)
    idx = scan(root, subtree="Raffi")
    assert idx.stats()["artists"] == 1
    assert all(e.artist_folder == "Raffi" for e in idx.entries)
