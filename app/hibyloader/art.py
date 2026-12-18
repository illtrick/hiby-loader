"""Cover art to HiBy spec: <=500 px, <150 KB JPEG (FR-5.3)."""
import io
from PIL import Image, UnidentifiedImageError

MAX_PX = 500
MAX_BYTES = 150_000

class ArtError(RuntimeError):
    pass

def prepare_cover(data: bytes) -> bytes:
    try:
        img = Image.open(io.BytesIO(data)).convert("RGB")
    except (UnidentifiedImageError, OSError) as e:
        raise ArtError(f"not a decodable image: {e}") from e
    img.thumbnail((MAX_PX, MAX_PX))
    for quality in (90, 80, 70, 60, 50):
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=quality)
        if buf.tell() < MAX_BYTES:
            return buf.getvalue()
    raise ArtError("could not compress under 150 KB")

def fetch_cover(url: str, timeout: int = 30) -> bytes:
    import requests
    r = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=timeout)
    r.raise_for_status()
    return prepare_cover(r.content)
