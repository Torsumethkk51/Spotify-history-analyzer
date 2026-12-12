"""Resolve bundled (read-only) and runtime (writable) paths for both source and frozen (.exe) runs."""
from __future__ import annotations

import sys
from pathlib import Path

_SOURCE_ROOT = Path(__file__).resolve().parent.parent


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def bundle_dir() -> Path:
    """Directory holding bundled read-only data (PyInstaller _MEIPASS or source root)."""
    if is_frozen() and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS)
    return _SOURCE_ROOT


def app_dir() -> Path:
    """Writable directory next to the executable (or source root when running from Python)."""
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return _SOURCE_ROOT