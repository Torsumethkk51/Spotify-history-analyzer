"""CSV / PNG / JSON export. No GUI imports; files are never overwritten silently.

Callers pass overwrite=False first; on ExportFileExists they ask the user and may retry
with overwrite=True. Writes go to a temporary file first, then replace the target,
so a failed write cannot leave a half-written file behind.

CSV details: UTF-8 with BOM (opens correctly in Excel), missing values are empty cells,
and text cells starting with = + - @ are prefixed with ' so spreadsheets do not run
them as formulas.
"""
from __future__ import annotations

import csv
import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from models.result_models import AnalysisResult, RankedItem
from services.formatting import ms_to_hours


class ExportError(Exception):
    """User-facing message."""


class ExportFileExists(ExportError):
    def __init__(self, path: Path):
        super().__init__(f"'{path.name}' already exists.")
        self.path = path


@dataclass(frozen=True)
class Table:
    title: str
    headers: tuple[str, ...]
    rows: tuple[tuple, ...]


# ------------------------------------------------------------------ table building
def _ranked_table(title: str, items, subtitle_header: str | None) -> Table:
    headers = ["rank", "name"] + ([subtitle_header] if subtitle_header else []) + \
              ["play_count", "ms_played", "hours_played"]
    rows = []
    for i, it in enumerate(items, start=1):
        row = [i, it.name]
        if subtitle_header:
            row.append(it.subtitle)
        row += [it.play_count, it.ms_played,
                round(ms_to_hours(it.ms_played), 4) if it.ms_played is not None else None]
        rows.append(tuple(row))
    return Table(title, tuple(headers), tuple(rows))


def _trend_table(title: str, points) -> Table:
    return Table(title, ("period", "ms_played", "hours_played"),
                 tuple((p.period, p.ms_played, round(ms_to_hours(p.ms_played), 4)) for p in points))


def _hourly_table(title: str, values) -> Table:
    return Table(title, ("hour_of_day", "ms_played", "hours_played"),
                 tuple((h, v, round(ms_to_hours(v), 4)) for h, v in enumerate(values)))


def available_tables(result: AnalysisResult) -> dict[str, Table]:
    """Only tables that have at least one row; unavailable/empty data is skipped."""
    tables: dict[str, Table] = {}

    def add(key: str, table: Table | None) -> None:
        if table is not None and table.rows:
            tables[key] = table

    def ranked(key, title, items, sub):
        add(key, _ranked_table(title, items, sub) if items is not None else None)

    def trend(key, title, pts):
        add(key, _trend_table(title, pts) if pts is not None else None)

    m, o = result.music, result.overview
    if o is not None:
        trend("overview_trend", "Overall listening trend", o.trend)
        add("overview_activity_by_hour",
            _hourly_table("Overall activity by hour", o.activity_by_hour) if o.activity_by_hour else None)
    if m is not None:
        ranked("music_top_songs", "Top songs", m.top_songs, "artist")
        ranked("music_top_artists", "Top artists", m.top_artists, None)
        ranked("music_top_albums", "Top albums", m.top_albums, "artist")
        ranked("music_genres", "Genres", m.genres, None)
        trend("music_trend", "Music listening trend", m.trend)
        add("music_activity_by_hour",
            _hourly_table("Music activity by hour", m.activity_by_hour) if m.activity_by_hour else None)
    return tables


# ------------------------------------------------------------------ file writing
def _safe_cell(value):
    if value is None:
        return ""
    if isinstance(value, str) and value.startswith(("=", "+", "-", "@", "\t", "\r")):
        return "'" + value
    return value


def _write_atomic(path: str | Path, write: Callable[[Path], None], overwrite: bool) -> Path:
    target = Path(path)
    if target.exists() and not overwrite:
        raise ExportFileExists(target)
    tmp = target.with_name(target.name + ".tmp")
    try:
        write(tmp)
        os.replace(tmp, target)
    except PermissionError:
        _cleanup(tmp)
        raise ExportError(f"Permission denied for '{target}'. Please choose a different folder.") from None
    except FileNotFoundError:
        _cleanup(tmp)
        raise ExportError("That folder does not exist. Please choose a valid location.") from None
    except OSError as exc:
        _cleanup(tmp)
        raise ExportError(f"The file could not be saved ({exc.strerror or 'disk error'}).") from None
    return target


def _cleanup(tmp: Path) -> None:
    try:
        tmp.unlink(missing_ok=True)
    except OSError:
        pass


def export_csv(table: Table, path: str | Path, overwrite: bool = False) -> Path:
    def write(tmp: Path) -> None:
        with tmp.open("w", newline="", encoding="utf-8-sig") as fh:
            writer = csv.writer(fh)
            writer.writerow(table.headers)
            for row in table.rows:
                writer.writerow([_safe_cell(v) for v in row])
    return _write_atomic(path, write, overwrite)


EXPORT_SIZE_INCHES = (8.0, 4.8)  # 1600 x 960 px at 200 dpi, independent of the on-screen widget size


def export_figure_png(figure, path: str | Path, overwrite: bool = False, dpi: int = 200,
                      size_inches: tuple[float, float] = EXPORT_SIZE_INCHES) -> Path:
    """Save a figure as PNG at a fixed, readable size; the figure's on-screen size is restored."""
    def write(tmp: Path) -> None:
        original = tuple(figure.get_size_inches())
        figure.set_size_inches(*size_inches)
        try:
            figure.savefig(tmp, format="png", dpi=dpi, facecolor=figure.get_facecolor())
        finally:
            figure.set_size_inches(*original)
    return _write_atomic(path, write, overwrite)


def save_results_json(result: AnalysisResult, path: str | Path, overwrite: bool = False) -> Path:
    """Save exactly what the analysis returned (schema: docs/integration_contract.md)."""
    def write(tmp: Path) -> None:
        with tmp.open("w", encoding="utf-8") as fh:
            json.dump(result.raw, fh, ensure_ascii=False, indent=2)
    return _write_atomic(path, write, overwrite)
