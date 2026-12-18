import urllib.error
import urllib.request
from pathlib import Path
import pytest
from hibyloader.mediaserver import MediaServer

@pytest.fixture
def server(tmp_path):
    d = tmp_path / "Music" / "Artist" / "Album"
    d.mkdir(parents=True)
    (d / "01 - Song.m4a").write_bytes(bytes(range(256)) * 4)   # 1024 known bytes
    (d / "01 - Song.lrc").write_text("[00:01.00] hi", encoding="utf-8")
    (d / "._junk.m4a").write_bytes(b"\x00" * 10)
    (tmp_path / "secret.txt").write_text("no", encoding="utf-8")
    srv = MediaServer(tmp_path / "Music")
    port = srv.start()
    yield srv, port, tmp_path
    srv.stop()

def url(port, path):
    return f"http://127.0.0.1:{port}/{path}"

def get(port, path, headers=None, method="GET"):
    req = urllib.request.Request(url(port, path), headers=headers or {}, method=method)
    return urllib.request.urlopen(req, timeout=5)

def test_full_get(server):
    srv, port, root = server
    r = get(port, "Artist/Album/01%20-%20Song.m4a")
    body = r.read()
    assert r.status == 200 and len(body) == 1024 and body[:4] == bytes([0, 1, 2, 3])
    assert r.headers["Content-Type"] == "audio/mp4"
    assert r.headers["Accept-Ranges"] == "bytes"

def test_range_closed(server):
    srv, port, root = server
    r = get(port, "Artist/Album/01%20-%20Song.m4a", {"Range": "bytes=10-19"})
    assert r.status == 206
    assert r.headers["Content-Range"] == "bytes 10-19/1024"
    assert r.read() == bytes(range(10, 20))

def test_range_open_ended(server):
    srv, port, root = server
    r = get(port, "Artist/Album/01%20-%20Song.m4a", {"Range": "bytes=1000-"})
    assert r.status == 206 and len(r.read()) == 24

def test_head(server):
    srv, port, root = server
    r = get(port, "Artist/Album/01%20-%20Song.m4a", method="HEAD")
    assert r.status == 200 and r.read() == b""
    assert r.headers["Content-Length"] == "1024"

def test_lrc_content_type(server):
    srv, port, root = server
    r = get(port, "Artist/Album/01%20-%20Song.lrc")
    assert "text/plain" in r.headers["Content-Type"]

@pytest.mark.parametrize("path", [
    "../secret.txt", "..%2fsecret.txt", "%2e%2e/secret.txt",
    "Artist/../../secret.txt",
])
def test_traversal_blocked(server, path):
    srv, port, root = server
    with pytest.raises(urllib.error.HTTPError) as e:
        get(port, path)
    assert e.value.code in (403, 404)

def test_sibling_prefix_blocked(server):
    srv, port, root = server
    leak = root / "Musicx" / "leak.m4a"
    leak.parent.mkdir()
    leak.write_bytes(b"\x00" * 8)
    with pytest.raises(urllib.error.HTTPError) as e:
        get(port, "..%2FMusicx%2Fleak.m4a")
    assert e.value.code in (403, 404)

def test_junk_hidden(server):
    srv, port, root = server
    with pytest.raises(urllib.error.HTTPError) as e:
        get(port, "Artist/Album/._junk.m4a")
    assert e.value.code == 404

def test_post_rejected(server):
    srv, port, root = server
    with pytest.raises(urllib.error.HTTPError) as e:
        get(port, "Artist/Album/01%20-%20Song.m4a", method="POST")
    assert e.value.code in (405, 501)          # write methods rejected either way

def test_missing_404(server):
    srv, port, root = server
    with pytest.raises(urllib.error.HTTPError) as e:
        get(port, "Artist/Album/nope.m4a")
    assert e.value.code == 404

def test_set_root(server, tmp_path):
    srv, port, root = server
    other = tmp_path / "Other"
    (other / "A" / "B").mkdir(parents=True)
    (other / "A" / "B" / "x.m4a").write_bytes(b"Z" * 8)
    srv.set_root(other)
    assert get(port, "A/B/x.m4a").read() == b"Z" * 8
