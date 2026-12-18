"""Run once (live network) to snapshot Spotify pages used by test_spotify.py.
Re-run only to refresh fixtures after a Spotify layout change."""
from pathlib import Path
import requests

UA = {"User-Agent": "Mozilla/5.0"}
DEST = Path(__file__).parent / "fixtures"
PAGES = {
    "album.html": "https://open.spotify.com/embed/album/2IUydgYcN7LLZgsw5mTiJG",       # Raffi, 16 tracks
    "playlist.html": "https://open.spotify.com/embed/playlist/37i9dQZF1DX4o1oenSJRJd",  # 150+ -> caps at 100
    "track.html": "https://open.spotify.com/embed/track/0MHStU0muAIEMbwdnebYu2",        # Takedown
    "artist.html": "https://open.spotify.com/artist/2yNNYQBChuox9A5Ka93BIn",            # HUNTR/X full page
    "track_page.html": "https://open.spotify.com/track/0MHStU0muAIEMbwdnebYu2",         # Takedown full page (albumOfTrack)
}

if __name__ == "__main__":
    DEST.mkdir(exist_ok=True)
    for name, url in PAGES.items():
        r = requests.get(url, headers=UA, timeout=30)
        r.raise_for_status()
        (DEST / name).write_text(r.text, encoding="utf-8")
        print(f"{name}: {len(r.text)} bytes")
