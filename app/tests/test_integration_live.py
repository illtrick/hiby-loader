import pytest
from hibyloader.models import TrackInfo
from hibyloader import downloader, spotify, linkparser

pytestmark = pytest.mark.live

def test_scrape_contract_album():
    r = spotify.resolve(linkparser.parse("https://open.spotify.com/album/2IUydgYcN7LLZgsw5mTiJG"))
    assert len(r.tracks) == 16

def test_scrape_contract_artist():
    r = spotify.resolve(linkparser.parse("https://open.spotify.com/artist/2yNNYQBChuox9A5Ka93BIn"))
    assert r.releases

def test_search_and_download_topic_track(tmp_path):
    t = TrackInfo("x", "Takedown", ["HUNTR/X"], 182016, 1)
    res = downloader.search(t, label="Republic Records")
    assert res.decision in ("auto", "ask") and res.candidates
    out = downloader.download(res.candidates[0].url, tmp_path / "t.m4a", lambda p: None)
    assert out.stat().st_size > 500_000
