"""MP4 tag writing per library convention (FR-5.2)."""
from pathlib import Path
from mutagen.mp4 import MP4, MP4Cover
from .models import TrackInfo

def write_tags(path: Path, track: TrackInfo, *, album: str, album_artist: str,
               year: int | None, genre: str, track_total: int,
               cover_jpeg: bytes | None) -> None:
    m = MP4(path)
    m.clear()
    m["\xa9nam"] = [track.title]
    m["\xa9ART"] = [", ".join(track.artists)]
    m["aART"] = [album_artist]
    m["\xa9alb"] = [album]
    if year:
        m["\xa9day"] = [str(year)]
    m["trkn"] = [(track.number, track_total)]
    m["\xa9gen"] = [genre]
    if cover_jpeg:
        m["covr"] = [MP4Cover(cover_jpeg, imageformat=MP4Cover.FORMAT_JPEG)]
    m.save()
