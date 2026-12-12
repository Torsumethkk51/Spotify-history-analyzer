"""Small per-user settings store (kept in the user's home folder, not in the project source tree).

Currently remembers the last Spotify data folder / ZIP that was loaded successfully, so the
upload page can offer a one-click "Load last data" button that works no matter where the app runs from.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path

log = logging.getLogger(__name__)

SETTINGS_DIR = Path.home() / ".spotify_history_analyzer"
SETTINGS_FILE = SETTINGS_DIR / "settings.json"

_LAST_DATA_KEY = "last_data_path"


def _read() -> dict:
    try:
        if SETTINGS_FILE.exists():
            data = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
    except Exception as exc:  # corrupt file -> behave as empty
        log.warning("Could not read settings file: %s", type(exc).__name__)
    return {}


def _write(data: dict) -> None:
    try:
        SETTINGS_DIR.mkdir(parents=True, exist_ok=True)
        SETTINGS_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception as exc:
        log.warning("Could not save settings file: %s", type(exc).__name__)


def get_last_data_path() -> Path | None:
    """Return the last successfully loaded folder/ZIP, or None if unknown or no longer on disk."""
    raw = _read().get(_LAST_DATA_KEY)
    if not raw:
        return None
    p = Path(raw)
    return p if p.exists() else None


def set_last_data_path(path: str | Path) -> None:
    data = _read()
    data[_LAST_DATA_KEY] = str(Path(path).resolve())
    _write(data)


def clear_last_data_path() -> None:
    data = _read()
    if data.pop(_LAST_DATA_KEY, None) is not None:
        _write(data)