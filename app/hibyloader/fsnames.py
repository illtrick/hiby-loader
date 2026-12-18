"""FAT/exFAT-safe file and folder names (FR-5.6). Same rules as scripts/ fs_safe."""
import re

_BAD = re.compile(r'[\\/:*?"<>|]')

def fs_safe(s: str) -> str:
    out = _BAD.sub("_", s).strip()
    out = out.rstrip(". ").strip()
    return out or "_"
