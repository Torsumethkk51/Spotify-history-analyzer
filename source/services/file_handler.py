"""Validate an uploaded Spotify ZIP and find its listening-history JSON files.

Safety notes
* Nothing is extracted to disk: members are streamed straight from the archive,
  so path traversal ("../x") cannot write anywhere. Unsafe member names are
  ignored entirely.
* Nothing inside the archive is ever executed.
* Per-file size is capped (MAX_MEMBER_BYTES) so a crafted archive cannot
  exhaust memory. Each JSON file is parsed one at a time and released.
* Record contents are never logged.
* ZIP integrity: opening reads the central directory; each history file's CRC
  is verified while it is read. Unrelated members are not read.
"""
from __future__ import annotations

import io
import json
import logging
import re
import zipfile
import zlib
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Callable

from models.analysis_request import CoverageInfo
from services.coverage_service import CoverageCollector
from services.formatting import format_years

log = logging.getLogger(__name__)

MAX_MEMBER_BYTES = 500 * 1024 * 1024  # uncompressed size cap per JSON file

# Basenames (case-insensitive) of listening-history files:
#   Extended streaming history: Streaming_History_Audio_2019-2021_0.json
#   Standard account data:      StreamingHistory0.json, StreamingHistory_music_0.json,
#                               StreamingHistory_podcast_0.json
# Video history and other files are intentionally not treated as audio history.
HISTORY_PATTERNS = (
    re.compile(r"^streaming_history_audio_.*\.json$", re.IGNORECASE),
    re.compile(r"^streaminghistory(_music|_podcast)?_?\d*\.json$", re.IGNORECASE),
)


class FileValidationError(Exception):
    """Message is written for the end user and says what to do next."""


@dataclass(frozen=True)
class ScanResult:
    zip_path: Path
    history_files: tuple[str, ...]
    coverage: CoverageInfo
    ignored_members: int

    def summary(self) -> str:
        c = self.coverage
        n = len(self.history_files)
        text = f"{n} history file{'s' if n != 1 else ''}, {c.record_count:,} records"
        if c.first_date and c.last_date:
            text += f", {c.first_date.isoformat()} to {c.last_date.isoformat()}"
            text += f" (years: {format_years(c.years)})"
        if c.undated_records:
            text += f". {c.undated_records:,} records had no readable date"
        return text


def _is_safe_member_name(name: str) -> bool:
    normalized = name.replace("\\", "/")
    path = PurePosixPath(normalized)
    if path.is_absolute() or ".." in path.parts:
        return False
    if len(normalized) > 1 and normalized[1] == ":":  # Windows drive path
        return False
    return True


def find_history_members(zf: zipfile.ZipFile) -> list[zipfile.ZipInfo]:
    found = []
    for info in zf.infolist():
        if info.is_dir() or not _is_safe_member_name(info.filename):
            continue
        if info.filename.startswith("__MACOSX/"):
            continue
        base = PurePosixPath(info.filename.replace("\\", "/")).name
        if any(p.match(base) for p in HISTORY_PATTERNS):
            found.append(info)
    return found


def _scan_member(zf: zipfile.ZipFile, info: zipfile.ZipInfo, collector: CoverageCollector) -> None:
    base = PurePosixPath(info.filename.replace("\\", "/")).name
    if info.file_size > MAX_MEMBER_BYTES:
        raise FileValidationError(
            f"'{base}' is too large to read safely. Please download a fresh export from Spotify."
        )
    try:
        with zf.open(info) as raw:
            with io.TextIOWrapper(raw, encoding="utf-8-sig") as text:
                data = json.load(text)
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise FileValidationError(
            f"'{base}' is not valid JSON. Please download the export from Spotify again."
        ) from None
    except (zipfile.BadZipFile, zlib.error, EOFError):
        raise FileValidationError(
            "The archive appears to be corrupted. Please download it from Spotify again."
        ) from None
    except RuntimeError:  # password-protected / unsupported encryption
        raise FileValidationError(
            "The archive is password-protected. Please upload the original ZIP from Spotify."
        ) from None

    if not isinstance(data, list):
        raise FileValidationError(
            f"'{base}' has an unexpected structure (a list of play records was expected). "
            "Please upload the original Spotify export."
        )
    for record in data:
        collector.add_record(record)
    del data  # release memory before the next file


def _scan_directory_file(fpath: Path, collector: CoverageCollector) -> None:
    base = fpath.name
    try:
        size = fpath.stat().st_size
    except OSError:
        raise FileValidationError(f"'{base}' could not be read.") from None
    if size > MAX_MEMBER_BYTES:
        raise FileValidationError(
            f"'{base}' is too large to read safely. Please download a fresh export from Spotify."
        )
    try:
        with fpath.open("r", encoding="utf-8-sig") as fh:
            data = json.load(fh)
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise FileValidationError(
            f"'{base}' is not valid JSON. Please download the export from Spotify again."
        ) from None
    except OSError:
        raise FileValidationError(f"'{base}' could not be read.") from None

    if not isinstance(data, list):
        raise FileValidationError(
            f"'{base}' has an unexpected structure (a list of play records was expected). "
            "Please upload the original Spotify export."
        )
    for record in data:
        collector.add_record(record)
    del data


def validate_and_scan_folder(
    path: str | Path,
    progress: Callable[[int, int, str], None] | None = None,
) -> ScanResult:
    """Validate a folder containing Spotify Extended Streaming History JSON files."""
    p = Path(path)
    if not p.exists():
        raise FileValidationError("The selected folder could not be found. Please select the folder again.")
    if p.is_file():
        return validate_and_scan(p, progress=progress)
    if not p.is_dir():
        raise FileValidationError("The selected path is not a valid folder or ZIP archive.")

    candidates: list[Path] = []
    all_files = 0
    for root_dir in [p] + [d for d in sorted(p.iterdir()) if d.is_dir() and not d.name.startswith(".")]:
        try:
            for item in sorted(root_dir.iterdir()):
                if item.is_file():
                    all_files += 1
                    if any(pat.match(item.name) for pat in HISTORY_PATTERNS):
                        candidates.append(item)
        except OSError:
            continue
        if candidates:
            break

    if not candidates:
        raise FileValidationError(
            "No supported listening history (Streaming_History_Audio_*.json) was found in this folder."
        )

    collector = CoverageCollector()
    for index, fpath in enumerate(candidates, start=1):
        if progress:
            progress(index, len(candidates), fpath.name)
        _scan_directory_file(fpath, collector)

    if collector.record_count == 0:
        raise FileValidationError("The listening history in this folder is empty.")
    if collector.dated_records == 0:
        raise FileValidationError("No valid timestamps (ts) were found in the history files.")

    names = tuple(f.name for f in candidates)
    ignored = max(0, all_files - len(candidates))
    log.info("Validated folder: %d history file(s)", len(names))
    return ScanResult(p, names, collector.build(), ignored)


def validate_and_scan(
    path: str | Path,
    progress: Callable[[int, int, str], None] | None = None,
) -> ScanResult:
    """Validate the archive and collect coverage. Raises FileValidationError."""
    p = Path(path)
    if not p.exists():
        raise FileValidationError("The selected file could not be found. Please choose the file again.")
    if not p.is_file():
        raise FileValidationError("The selected path is not a file. Please choose the ZIP file from Spotify.")
    if p.suffix.lower() != ".zip":
        raise FileValidationError(
            "The selected file is not a ZIP archive. Please select the .zip file exactly as Spotify sent it."
        )
    try:
        with p.open("rb"):
            pass
    except OSError:
        raise FileValidationError(
            "The file cannot be opened (it may be in use or you lack permission). "
            "Close other programs using it or choose another copy."
        ) from None

    if not zipfile.is_zipfile(p):
        raise FileValidationError(
            "The selected file is not a valid ZIP archive. Please select the ZIP file downloaded from Spotify."
        )

    try:
        with zipfile.ZipFile(p) as zf:
            infos = zf.infolist()
            if not any(not i.is_dir() for i in infos):
                raise FileValidationError("The ZIP archive is empty. Please upload your Spotify export.")

            members = find_history_members(zf)
            if not members:
                raise FileValidationError(
                    "No supported listening history was found in this archive. "
                    "Request 'Extended streaming history' from Spotify and upload that ZIP."
                )

            collector = CoverageCollector()
            for index, info in enumerate(members, start=1):
                if progress:
                    progress(index, len(members), PurePosixPath(info.filename).name)
                _scan_member(zf, info, collector)

            ignored = sum(1 for i in infos if not i.is_dir()) - len(members)
    except zipfile.BadZipFile:
        raise FileValidationError(
            "The archive appears to be corrupted. Please download it from Spotify again."
        ) from None
    except OSError:
        raise FileValidationError(
            "The file could not be read. Please check that it is still available and try again."
        ) from None

    if collector.record_count == 0:
        raise FileValidationError(
            "The listening history in this archive is empty. Please upload an export that contains plays."
        )
    if collector.dated_records == 0:
        raise FileValidationError(
            "The history files use an unsupported structure (no recognizable timestamps). "
            "Please upload the original Spotify export."
        )

    names = tuple(PurePosixPath(i.filename.replace("\\", "/")).name for i in members)
    log.info("Validated archive: %d history file(s)", len(names))  # no record data logged
    return ScanResult(p, names, collector.build(), ignored)
