"""File management jailed to the card's Music tree (TR-F): delete, rename
(filesystem + tags kept in sync), junk cleanup. Every op returns a summary
dict for UI confirmations and toasts. Deletes are permanent — FAT has no
recycle bin — so callers must confirm via plan_delete() first."""
from __future__ import annotations
import re
import shutil
import time
from pathlib import Path

from .fsnames import fs_safe
from .library import JUNK_PATTERNS, is_junk

class LibFsError(ValueError):
    pass

_NUM = re.compile(r"^(\d+\s*-\s*)")

def _resolve(root: Path, rel: str) -> Path:
    """Reject anything that escapes the Music root."""
    root = root.resolve()
    if Path(rel).is_absolute():
        raise LibFsError(f"absolute path not allowed: {rel}")
    p = (root / rel).resolve()
    if not p.is_relative_to(root):
        raise LibFsError(f"path escapes Music folder: {rel}")
    if p == root:
        raise LibFsError("refusing to operate on the Music root itself")
    return p

def _with_lrc(p: Path) -> list[Path]:
    out = [p]
    if p.suffix.lower() == ".m4a" and p.with_suffix(".lrc").exists():
        out.append(p.with_suffix(".lrc"))
    return out

def plan_delete(root: Path, rels: list[str]) -> dict:
    files, size = 0, 0
    for rel in rels:
        p = _resolve(root, rel)
        if p.is_dir():
            for f in p.rglob("*"):
                if f.is_file():
                    files += 1
                    size += f.stat().st_size
        elif p.is_file():
            for f in _with_lrc(p):
                files += 1
                size += f.stat().st_size
    return {"files": files, "bytes": size}

def delete(root: Path, rels: list[str]) -> dict:
    plan = plan_delete(root, rels)
    for rel in rels:
        p = _resolve(root, rel)
        if p.is_dir():
            _retry(lambda: shutil.rmtree(p))
        elif p.is_file():
            for f in _with_lrc(p):
                _retry(f.unlink)
    return plan

def rename_track(root: Path, rel: str, new_title: str) -> dict:
    if not new_title.strip():
        raise LibFsError("title cannot be empty")
    src = _resolve(root, rel)
    if not src.is_file():
        raise LibFsError(f"not a file: {rel}")
    prefix = (_NUM.match(src.stem) or [""])[0] if _NUM.match(src.stem) else ""
    dst = src.with_name(f"{prefix}{fs_safe(new_title)}{src.suffix}")
    if dst.exists() and dst != src:
        raise LibFsError(f"already exists: {dst.name}")
    renamed = 0
    for f in _with_lrc(src):
        target = dst.with_suffix(f.suffix)
        _retry(lambda f=f, t=target: f.replace(t))
        renamed += 1
    try:
        from mutagen.mp4 import MP4
        m = MP4(dst)
        m["\xa9nam"] = [new_title]      # tag keeps real punctuation (AT-B6.d)
        m.save()
    except Exception as e:
        raise LibFsError(f"renamed but tag update failed: {e}") from e
    return {"renamed": renamed, "new_path": str(dst.relative_to(root.resolve()))}

def rename_folder(root: Path, rel: str, new_name: str, level: str) -> dict:
    if level not in ("artist", "album"):
        raise LibFsError(f"bad level: {level}")
    safe = fs_safe(new_name)
    src = _resolve(root, rel)
    if not src.is_dir():
        raise LibFsError(f"not a folder: {rel}")
    dst = src.with_name(safe)
    case_only = dst.name.lower() == src.name.lower() and dst.name != src.name
    if dst.exists() and not case_only:
        raise LibFsError(f"already exists: {safe}")
    old_name = src.name
    if case_only:                                   # FAT two-step (TR-F3)
        tmp = src.with_name(safe + ".__renaming__")
        _retry(lambda: src.replace(tmp))
        _retry(lambda: tmp.replace(dst))
    else:
        _retry(lambda: src.replace(dst))
    retagged = 0
    try:
        from mutagen.mp4 import MP4
        for f in dst.rglob("*.m4a"):
            if is_junk(f.name):
                continue
            m = MP4(f)
            changed = False
            if level == "album":
                m["\xa9alb"] = [new_name]
                changed = True
            else:
                for key in ("\xa9ART", "aART"):
                    if m.tags and (m.tags.get(key) or [""])[0] == old_name:
                        m[key] = [new_name]
                        changed = True
            if changed:
                m.save()
                retagged += 1
    except Exception as e:
        raise LibFsError(f"folder renamed but tag update failed: {e}") from e
    return {"renamed": 1, "retagged": retagged,
            "new_path": str(dst.relative_to(root.resolve()))}

def find_junk(root: Path) -> list[str]:
    root = root.resolve()
    return [str(f.relative_to(root)) for f in sorted(root.rglob("*"))
            if f.is_file() and is_junk(f.name)]

def clean_junk(root: Path) -> dict:
    junk = find_junk(root)
    size = 0
    for rel in junk:
        p = root.resolve() / rel
        size += p.stat().st_size
        _retry(p.unlink)
    return {"files": len(junk), "bytes": size}

def _retry(fn):
    """One retry after a beat for Windows file locks (TR-M4/F5)."""
    try:
        fn()
    except PermissionError:
        time.sleep(0.3)
        fn()
