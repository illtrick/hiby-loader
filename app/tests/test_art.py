import io
import pytest
from PIL import Image
from hibyloader.art import prepare_cover, ArtError

def jpeg_bytes(w, h, quality=95):
    buf = io.BytesIO()
    Image.new("RGB", (w, h), (200, 30, 90)).save(buf, "JPEG", quality=quality)
    return buf.getvalue()

def test_resizes_to_spec():
    out = prepare_cover(jpeg_bytes(1200, 1200))
    img = Image.open(io.BytesIO(out))
    assert max(img.size) <= 500 and len(out) < 150_000 and img.format == "JPEG"

def test_small_image_kept_small():
    out = prepare_cover(jpeg_bytes(300, 300))
    assert max(Image.open(io.BytesIO(out)).size) <= 300

def test_non_image_raises():
    with pytest.raises(ArtError):
        prepare_cover(b"not an image")
