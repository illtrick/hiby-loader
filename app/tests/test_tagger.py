import io
import shutil
from pathlib import Path
from PIL import Image
from mutagen.mp4 import MP4
from hibyloader.tagger import write_tags
from hibyloader.models import TrackInfo

FIX = Path(__file__).parent / "fixtures" / "tone.m4a"

def cover():
    buf = io.BytesIO()
    Image.new("RGB", (10, 10)).save(buf, "JPEG")
    return buf.getvalue()

def test_write_and_reread(tmp_path):
    f = tmp_path / "t.m4a"
    shutil.copy(FIX, f)
    t = TrackInfo("sid", "Takedown", ["HUNTR/X", "EJAE"], 182016, 2)
    write_tags(f, t, album="KPop Demon Hunters", album_artist="Various Artists",
               year=2025, genre="soundtrack", track_total=2, cover_jpeg=cover())
    m = MP4(f)
    assert m["\xa9nam"] == ["Takedown"]
    assert m["\xa9ART"] == ["HUNTR/X, EJAE"]
    assert m["aART"] == ["Various Artists"]
    assert m["\xa9alb"] == ["KPop Demon Hunters"]
    assert m["\xa9day"] == ["2025"]
    assert m["trkn"] == [(2, 2)]
    assert m["\xa9gen"] == ["soundtrack"]
    assert len(m["covr"]) == 1
