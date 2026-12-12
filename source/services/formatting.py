"""Small display helpers (no GUI imports)."""
from __future__ import annotations

NOT_AVAILABLE = "Not available"
MS_PER_HOUR = 3_600_000


def ms_to_hours(ms: float) -> float:
    return ms / MS_PER_HOUR


def format_duration(ms: float | None) -> str:
    if ms is None:
        return NOT_AVAILABLE
    total = max(0, int(round(ms / 1000)))
    hours, rest = divmod(total, 3600)
    minutes, seconds = divmod(rest, 60)
    if hours:
        return f"{hours:,} h {minutes:02d} m"
    if minutes:
        return f"{minutes} m {seconds:02d} s"
    return f"{seconds} s"


def format_number(value: float | None) -> str:
    if value is None:
        return NOT_AVAILABLE
    if float(value).is_integer():
        return f"{int(value):,}"
    return f"{value:,.1f}"


def format_years(years) -> str:
    """[2019, 2020, 2021, 2023] -> '2019–2021, 2023'."""
    ys = sorted(set(years))
    if not ys:
        return "none"
    parts, start, prev = [], ys[0], ys[0]
    for y in ys[1:] + [None]:
        if y is not None and y == prev + 1:
            prev = y
            continue
        parts.append(str(start) if start == prev else f"{start}–{prev}")
        if y is not None:
            start = prev = y
    return ", ".join(parts)
