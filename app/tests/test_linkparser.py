import pytest
from hibyloader.linkparser import parse, ParseError

GOOD = [
    ("https://open.spotify.com/album/14JkAa6IiFaOh5s0nMyMU9", "album", "14JkAa6IiFaOh5s0nMyMU9"),
    ("https://open.spotify.com/album/14JkAa6IiFaOh5s0nMyMU9?si=abc&x=1", "album", "14JkAa6IiFaOh5s0nMyMU9"),
    ("https://open.spotify.com/intl-de/artist/2yNNYQBChuox9A5Ka93BIn", "artist", "2yNNYQBChuox9A5Ka93BIn"),
    ("http://open.spotify.com/playlist/37i9dQZF1DX4o1oenSJRJd", "playlist", "37i9dQZF1DX4o1oenSJRJd"),
    ("spotify:track:0MHStU0muAIEMbwdnebYu2", "track", "0MHStU0muAIEMbwdnebYu2"),
    ("  https://open.spotify.com/track/0MHStU0muAIEMbwdnebYu2  ", "track", "0MHStU0muAIEMbwdnebYu2"),
]

@pytest.mark.parametrize("text,kind,sid", GOOD)
def test_accepts(text, kind, sid):
    ref = parse(text)
    assert (ref.kind, ref.spotify_id) == (kind, sid)

@pytest.mark.parametrize("text", [
    "", "hello", "https://example.com/album/14JkAa6IiFaOh5s0nMyMU9",
    "https://open.spotify.com/show/abc123abc123abc123abc1",      # podcast
    "https://open.spotify.com/album/short",                       # bad id
])
def test_rejects(text):
    with pytest.raises(ParseError):
        parse(text)
