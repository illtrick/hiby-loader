"""Shared text normalization and similarity (TR-5.1, TR-5.2)."""
import difflib
import re
import unicodedata

_GROUPS = re.compile(r"\(.*?\)|\[.*?\]")
_FEAT = re.compile(r"\b(?:feat|ft|featuring)\b.*$")
_NONALNUM = re.compile(r"[^a-z0-9 ]")
_WS = re.compile(r"\s+")

def normalize(s: str) -> str:
    s = unicodedata.normalize("NFKD", s.lower())
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = _GROUPS.sub(" ", s)
    s = _FEAT.sub(" ", s)
    s = _NONALNUM.sub(" ", s)
    return _WS.sub(" ", s).strip()

def similarity(a: str, b: str) -> float:
    na, nb = normalize(a), normalize(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    ratio = difflib.SequenceMatcher(None, na, nb).ratio()
    ta, tb = set(na.split()), set(nb.split())
    if ta <= tb or tb <= ta:
        ratio = max(ratio, 0.90)
    return ratio
