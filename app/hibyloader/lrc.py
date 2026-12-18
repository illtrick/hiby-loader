""".lrc lyrics parsing (TR-L): Python-side so it's unit-tested; the UI only
highlights pre-parsed [seconds, text] pairs."""
from __future__ import annotations
import re

_STAMP = re.compile(r"\[(\d+):(\d{2}(?:\.\d{1,3})?)\]")
_META = re.compile(r"^\[[a-zA-Z#]+:.*\]\s*$")

def parse(text: str) -> dict:
    """-> {"synced": bool, "lines": [[seconds, text], ...]} sorted by time.
    Plain (stamp-less) input keeps every non-empty line at time 0."""
    synced_lines: list[list] = []
    plain_lines: list[list] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        stamps = _STAMP.findall(line)
        if stamps:
            body = _STAMP.sub("", line).strip()
            for mm, ss in stamps:
                synced_lines.append([round(int(mm) * 60 + float(ss), 3), body])
        elif not _META.match(line):
            plain_lines.append([0, line])
    if synced_lines:
        synced_lines.sort(key=lambda x: x[0])
        return {"synced": True, "lines": synced_lines}
    return {"synced": False, "lines": plain_lines}
