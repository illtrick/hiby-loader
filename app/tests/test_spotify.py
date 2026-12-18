from pathlib import Path
import pytest
from hibyloader.spotify import parse_embed, parse_artist_page, ScrapeError

FIX = Path(__file__).parent / "fixtures"

def read(name):
    return (FIX / name).read_text(encoding="utf-8")

def test_album_fixture():
    r = parse_embed(read("album.html"))
    assert r.kind == "album" and r.name == "One Light, One Sun"
    assert len(r.tracks) == 16
    t1 = r.tracks[0]
    assert t1.title == "Time to Sing" and t1.artists == ["Raffi"]
    assert t1.duration_ms > 0 and t1.number == 1
    assert r.art_url and r.art_url.startswith("https://")
    assert r.year == 1985 or r.year is None  # embed may omit original year; must not crash

def test_playlist_fixture_caps_and_flags():
    r = parse_embed(read("playlist.html"))
    assert r.kind == "playlist" and len(r.tracks) == 100 and r.truncated

def test_track_fixture():
    r = parse_embed(read("track.html"))
    assert r.kind == "track" and r.tracks[0].title == "Takedown"
    assert r.tracks[0].duration_ms == 182016

def test_artist_page_fixture():
    r = parse_artist_page(read("artist.html"))
    assert r.kind == "artist" and r.name == "HUNTR/X"
    kinds = {rel.kind for rel in r.releases}
    assert {"ALBUM", "SINGLE"} <= kinds
    assert all(rel.spotify_id and rel.name for rel in r.releases)
    assert any(rel.year == 2025 for rel in r.releases)

def test_garbage_raises():
    with pytest.raises(ScrapeError):
        parse_embed("<html>nothing here</html>")

def test_track_page_album_extraction():
    from hibyloader.spotify import parse_track_page_album
    album_id = parse_track_page_album(read("track_page.html"), "0MHStU0muAIEMbwdnebYu2")
    assert album_id == "14JkAa6IiFaOh5s0nMyMU9"   # KPop Demon Hunters soundtrack

def test_track_page_missing_album_raises():
    from hibyloader.spotify import parse_track_page_album
    with pytest.raises(ScrapeError):
        parse_track_page_album(read("artist.html"), "0MHStU0muAIEMbwdnebYu2")
