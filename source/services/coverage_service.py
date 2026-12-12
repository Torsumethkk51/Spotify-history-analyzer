"""Metadata-only coverage scan: which dates appear in the history?

This reads ONLY the timestamp of each record.  It never counts plays per
song/artist, never sums durations - that is Stage 2's job.

Timestamp keys seen in Spotify exports (checked, in order):
  * "ts"       - Extended streaming history, ISO 8601 UTC, e.g. "2021-03-04T12:34:56Z"
  * "endTime"  - Standard account-data export, e.g. "2021-03-04 12:34"
  * "end_time" - tolerated variant
Only the first 10 characters (YYYY-MM-DD) are used. Other export versions may
use different fields; such records are counted as "undated", never guessed.
"""
from __future__ import annotations

from datetime import date

from models.analysis_request import CoverageInfo

TIMESTAMP_KEYS = ("ts", "endTime", "end_time")


def extract_date(record) -> date | None:
    if not isinstance(record, dict):
        return None
    for key in TIMESTAMP_KEYS:
        value = record.get(key)
        if isinstance(value, str) and len(value) >= 10:
            try:
                return date.fromisoformat(value[:10])
            except ValueError:
                continue
    return None


class CoverageCollector:
    """Feed it records one by one; call build() at the end."""

    def __init__(self) -> None:
        self._years: set[int] = set()
        self._first: date | None = None
        self._last: date | None = None
        self.record_count = 0
        self.undated_records = 0

    @property
    def dated_records(self) -> int:
        return self.record_count - self.undated_records

    def add_record(self, record) -> None:
        self.record_count += 1
        d = extract_date(record)
        if d is None:
            self.undated_records += 1
            return
        self._years.add(d.year)
        if self._first is None or d < self._first:
            self._first = d
        if self._last is None or d > self._last:
            self._last = d

    def build(self) -> CoverageInfo:
        return CoverageInfo(
            years=tuple(sorted(self._years)),
            first_date=self._first,
            last_date=self._last,
            record_count=self.record_count,
            undated_records=self.undated_records,
        )
