"""Data sent from Stage 1 (upload) to Stage 2 (analysis).

See docs/integration_contract.md for the agreed meaning of every field.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from enum import Enum
from pathlib import Path


class AnalysisMode(str, Enum):
    ALL = "all"                # "Start now": whole supported history, no dates
    DATE_RANGE = "date_range"  # custom inclusive date range


@dataclass(frozen=True)
class CoverageInfo:
    """Which dates exist in the uploaded history (metadata only, no statistics)."""

    years: tuple[int, ...]
    first_date: date | None
    last_date: date | None
    record_count: int
    undated_records: int = 0  # records without a readable timestamp

    @property
    def is_known(self) -> bool:
        return bool(self.years)

    def has_year(self, year: int) -> bool:
        return year in self.years

    def to_dict(self) -> dict:
        return {
            "years": list(self.years),
            "first_date": self.first_date.isoformat() if self.first_date else None,
            "last_date": self.last_date.isoformat() if self.last_date else None,
            "record_count": self.record_count,
            "undated_records": self.undated_records,
        }


@dataclass(frozen=True)
class AnalysisRequest:
    zip_path: Path
    mode: AnalysisMode
    start_date: date | None = None
    end_date: date | None = None
    coverage: CoverageInfo | None = None
    history_files: tuple[str, ...] = ()
    # Both boundaries are INCLUSIVE calendar dates. Spotify "ts" values are UTC.
    date_convention: str = "inclusive"
    # Filter settings according to CPE102 Draft specification:
    filter_settings: dict | None = None

    def __post_init__(self) -> None:
        if self.mode is AnalysisMode.ALL:
            if self.start_date is not None or self.end_date is not None:
                raise ValueError("Dates must not be set when analysing all history.")
        else:
            if self.start_date is None or self.end_date is None:
                raise ValueError("A date range needs both a start and an end date.")
            if self.start_date > self.end_date:
                raise ValueError("Start date is later than end date.")

    def to_dict(self) -> dict:
        out = {
            "zip_path": str(self.zip_path),
            "mode": self.mode.value,
            "start_date": self.start_date.isoformat() if self.start_date else None,
            "end_date": self.end_date.isoformat() if self.end_date else None,
            "date_convention": self.date_convention,
            "history_files": list(self.history_files),
            "coverage": self.coverage.to_dict() if self.coverage else None,
        }
        if self.filter_settings is not None:
            out["filter_settings"] = dict(self.filter_settings)
        return out
