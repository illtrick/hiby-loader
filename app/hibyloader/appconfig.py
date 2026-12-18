"""Portable app state under data\\ next to the exe (TR-2.4). Falls back to
%TEMP% when the app folder is read-only (run-from-CD case)."""
from __future__ import annotations
import json
import os
import sys
import tempfile
from pathlib import Path

def default_data_dir() -> Path:
    base = Path(sys.executable).parent if getattr(sys, "frozen", False) \
        else Path(__file__).resolve().parent.parent
    d = base / "data"
    try:
        d.mkdir(exist_ok=True)
        (d / ".w").write_text("", encoding="utf-8")
        (d / ".w").unlink()
        return d
    except OSError:
        d = Path(tempfile.gettempdir()) / "HibyLoader" / "data"
        d.mkdir(parents=True, exist_ok=True)
        return d

class Config:
    def __init__(self, data_dir: Path | None = None):
        self.data_dir = Path(data_dir) if data_dir else default_data_dir()
        self.card_root: str | None = None
        self._load()

    @property
    def path(self) -> Path:
        return self.data_dir / "config.json"

    def _load(self) -> None:
        try:
            d = json.loads(self.path.read_text(encoding="utf-8"))
            self.card_root = d.get("card_root")
        except (OSError, json.JSONDecodeError):
            pass

    def save(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"card_root": self.card_root}, indent=2), encoding="utf-8")
        os.replace(tmp, self.path)
