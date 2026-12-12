"""Date parsing and validation for the Start / End date controls.

Order of fields is Year -> Month -> Day. Uses the real system date (never hard-coded)
and Python's calendar module for Gregorian leap-year rules.

"Year not in the uploaded history" (rejected) is deliberately different from
"valid day with no plays" (accepted).
"""
from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date

from models.analysis_request import CoverageInfo
from services.formatting import format_years

MONTH_NAMES = (
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
)
MONTH_PLACEHOLDER = "Month"


@dataclass(frozen=True)
class DateParts:
    """Raw text exactly as the user entered it."""
    year: str = ""
    month: str = ""   # month name, or "" when not chosen
    day: str = ""

    @property
    def is_blank(self) -> bool:
        return not (self.year.strip() or self.month.strip() or self.day.strip())


@dataclass(frozen=True)
class RangeResult:
    start: date | None
    end: date | None
    errors: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()

    @property
    def ok(self) -> bool:
        return not self.errors


def is_leap_year(year: int) -> bool:
    return calendar.isleap(year)  # Gregorian: /400 yes, /100 no, /4 yes


def days_in_month(year: int, month: int) -> int:
    return calendar.monthrange(year, month)[1]


def _ascii_int(text: str) -> int | None:
    t = text.strip()
    return int(t) if t and t.isascii() and t.isdigit() else None


def parse_year(text: str) -> int | None:
    t = text.strip()
    if len(t) != 4:
        return None
    y = _ascii_int(t)
    return y if y and y >= 1 else None


def parse_month(text: str) -> int | None:
    t = text.strip()
    if not t or t == MONTH_PLACEHOLDER:
        return None
    n = _ascii_int(t)
    if n is not None:
        return n if 1 <= n <= 12 else None
    for i, name in enumerate(MONTH_NAMES, start=1):
        if name.lower() == t.lower():
            return i
    return None


def day_limit(year_text: str, month_text: str) -> int | None:
    """Highest valid day for the typed year+month, or None if either is not valid yet."""
    y, m = parse_year(year_text), parse_month(month_text)
    return days_in_month(y, m) if y and m else None


def validate_date(label: str, parts: DateParts, coverage: CoverageInfo | None = None) -> tuple[date | None, str | None]:
    """Return (date, None) or (None, user-facing error)."""
    year = parse_year(parts.year)
    if year is None:
        return None, f"{label}: please enter a valid 4-digit year (for example 2024)."
    if coverage is not None and coverage.is_known and not coverage.has_year(year):
        return None, (
            f"{label}: the selected year ({year}) is not available in your Spotify listening history. "
            f"Please choose another year (available: {format_years(coverage.years)})."
        )
    month = parse_month(parts.month)
    if month is None:
        return None, f"{label}: please select a valid month."
    day = _ascii_int(parts.day)
    if day is None:
        return None, f"{label}: please enter a valid day number."
    limit = days_in_month(year, month)
    if not 1 <= day <= limit:
        if month == 2 and day == 29:
            return None, (
                f"{label}: February 29 is not valid for {year} because it is not a leap year. "
                "Please enter 28 or choose a leap year."
            )
        return None, (
            f"{label}: the selected day does not exist in {MONTH_NAMES[month - 1]} {year}. "
            f"Please enter a day between 1 and {limit}."
        )
    return date(year, month, day), None


def validate_range(
    start: DateParts,
    end: DateParts,
    coverage: CoverageInfo | None = None,
    today: date | None = None,
) -> RangeResult:
    """Validate both dates and the range. Boundaries are inclusive."""
    today = today or date.today()
    errors: list[str] = []
    warnings: list[str] = []

    s, s_err = validate_date("Start Date", start, coverage)
    e, e_err = validate_date("End Date", end, coverage)
    errors += [x for x in (s_err, e_err) if x]

    if s and s > today:
        errors.append("Start Date cannot be in the future. Please choose today's date or earlier.")
    if e and e > today:
        errors.append("End Date cannot be in the future. Please choose today's date or earlier.")
    if s and e and s > e:
        errors.append("Start Date cannot be later than End Date. Please swap the dates or pick an earlier start.")

    if coverage is None or not coverage.is_known:
        warnings.append("Available years could not be determined, so the dates were not checked against your history.")
    elif s and e and not errors and coverage.first_date and coverage.last_date:
        # Compatible = the range overlaps the period the history spans.
        # A day/month without plays INSIDE that period is still accepted.
        if e < coverage.first_date or s > coverage.last_date:
            errors.append(
                "The requested date range is not supported: your history only covers "
                f"{coverage.first_date.isoformat()} to {coverage.last_date.isoformat()}. "
                "Please choose dates that overlap that period."
            )

    if errors:
        return RangeResult(None, None, tuple(errors), tuple(warnings))
    return RangeResult(s, e, (), tuple(warnings))


def date_feedback(
    label: str,
    parts: DateParts,
    coverage: CoverageInfo | None = None,
    today: date | None = None,
) -> tuple[str, str] | None:
    """Live hint for the UI: ('error'|'hint', text) or None. Quiet until enough is typed."""
    if parts.is_blank:
        return None
    today = today or date.today()
    year = parse_year(parts.year)
    if year is not None and coverage is not None and coverage.is_known and not coverage.has_year(year):
        return "error", (
            f"Year {year} is not in your listening history (available: {format_years(coverage.years)})."
        )
    limit = day_limit(parts.year, parts.month)
    if not parts.day.strip():
        return ("hint", f"Day: 1–{limit}") if limit else None
    if year is None or parse_month(parts.month) is None:
        return None  # still typing year/month
    d, err = validate_date(label, parts, coverage)
    if err:
        return "error", err.split(": ", 1)[-1][0].upper() + err.split(": ", 1)[-1][1:]
    if d and d > today:
        return "error", "This date is in the future."
    return None


def parse_time_hhmm(text: str) -> tuple[int, int] | None:
    """Parse 'HH:MM' into (hour, minute) or return None if invalid."""
    t = (text or "").strip()
    if not t:
        return None
    parts = t.split(":")
    if len(parts) != 2:
        return None
    h_str, m_str = parts[0].strip(), parts[1].strip()
    if not (h_str.isascii() and h_str.isdigit() and m_str.isascii() and m_str.isdigit()):
        return None
    if len(h_str) > 2 or len(m_str) != 2:
        return None
    h, m = int(h_str), int(m_str)
    if not (0 <= h <= 23 and 0 <= m <= 59):
        return None
    return h, m


def validate_draft_filter(
    all_time: bool,
    year_text: str = "",
    month_text: str = "0",
    day_text: str = "",
    start_time_text: str = "",
    end_time_text: str = "",
    coverage: CoverageInfo | None = None,
    min_ms_played: int = 30000,
    top_n_repeat: int = 10,
    top_m_artists: int = 5,
    folder_path: str = "",
) -> tuple[dict | None, tuple[str, ...]]:
    """
    Validate filter form according to the CPE102 Final Project Draft:
    - ตั้งแต่เริ่มใช้ (all_time): หากติ๊กอันนี้อันข้างล่างจะเลือกไม่ได้อีก
    - ปี (year): ต้องบังคับใส่หากไม่ได้ติ๊ก 'ตั้งแต่เริ่มใช้'
    - เดือน (month): 0 <= เดือน <= 12 ไม่บังคับใส่ (ถ้าไม่เลือกปีจะเลือกเดือนไม่ได้, 0 หรือไม่เลือก = เอาทั้งปี)
    - วัน (day): ไม่บังคับใส่ (ถ้าไม่เลือกเดือนจะเลือกวันไม่ได้, ต้องอยู่ใน Range ของเดือนนั้น ระวัง Leap Year)
    - ช่วงเวลาเริ่มต้น - สิ้นสุด (start_time < end_time ไม่บังคับใส่ ถ้าไม่เลือกจะค้นทั้งวันนั้นแทน)
    """
    if all_time:
        return {
            "folder_path": folder_path,
            "all_time": True,
            "year": None,
            "month": 0,
            "day": None,
            "start_time": None,
            "end_time": None,
            "min_ms_played": min_ms_played,
            "top_n_repeat": top_n_repeat,
            "top_m_artists": top_m_artists,
        }, ()

    errors: list[str] = []
    year = parse_year(year_text)
    if year is None:
        errors.append("Please enter a valid 4-digit year (e.g. 2024) when 'All-Time' is not selected.")
        return None, tuple(errors)

    if coverage is not None and coverage.is_known and not coverage.has_year(year):
        errors.append(
            f"The selected year ({year}) is not available in your Spotify listening history "
            f"(available: {format_years(coverage.years)})."
        )
        return None, tuple(errors)

    # Month: 0 or empty means whole year
    m_raw = (month_text or "").strip()
    if not m_raw or m_raw in ("0", "All (0)", MONTH_PLACEHOLDER) or m_raw.startswith("0 -"):
        month = 0
    else:
        parsed_m = parse_month(m_raw)
        if parsed_m is None and " - " in m_raw:
            parsed_m = parse_month(m_raw.split(" - ", 1)[0])
        if parsed_m is None:
            errors.append("Please select a valid month (0–12).")
            return None, tuple(errors)
        month = parsed_m

    # Day: optional, only allowed when month > 0
    d_raw = (day_text or "").strip()
    day: int | None = None
    if d_raw:
        if month == 0:
            errors.append("Cannot specify a day when no month is selected.")
            return None, tuple(errors)
        d_val = _ascii_int(d_raw)
        if d_val is None:
            errors.append("Please enter a valid day number.")
            return None, tuple(errors)
        limit = days_in_month(year, month)
        if not 1 <= d_val <= limit:
            if month == 2 and d_val == 29:
                errors.append(
                    f"February 29 is not valid for {year} because it is not a leap year. "
                    "Please enter 1–28 or choose a leap year."
                )
            else:
                errors.append(
                    f"The selected day does not exist in {MONTH_NAMES[month - 1]} {year}. "
                    f"Please enter a day between 1 and {limit}."
                )
            return None, tuple(errors)
        day = d_val

    # Start time & End time (optional, start_time < end_time)
    st_raw = (start_time_text or "").strip()
    et_raw = (end_time_text or "").strip()
    start_time: str | None = None
    end_time: str | None = None

    if st_raw or et_raw:
        if not (st_raw and et_raw):
            errors.append("When filtering by time of day, please enter both Start Time and End Time in HH:MM format (e.g. 12:00 to 18:00).")
            return None, tuple(errors)
        st_parsed = parse_time_hhmm(st_raw)
        et_parsed = parse_time_hhmm(et_raw)
        if st_parsed is None:
            errors.append("Invalid Start Time format. Please use HH:MM (00:00 - 23:59).")
            return None, tuple(errors)
        if et_parsed is None:
            errors.append("Invalid End Time format. Please use HH:MM (00:00 - 23:59).")
            return None, tuple(errors)
        st_mins = st_parsed[0] * 60 + st_parsed[1]
        et_mins = et_parsed[0] * 60 + et_parsed[1]
        if st_mins >= et_mins:
            errors.append("Start Time must be earlier than End Time (Start Time < End Time).")
            return None, tuple(errors)
        start_time = f"{st_parsed[0]:02d}:{st_parsed[1]:02d}"
        end_time = f"{et_parsed[0]:02d}:{et_parsed[1]:02d}"

    return {
        "folder_path": folder_path,
        "all_time": False,
        "year": year,
        "month": month,
        "day": day,
        "start_time": start_time,
        "end_time": end_time,
        "min_ms_played": min_ms_played,
        "top_n_repeat": top_n_repeat,
        "top_m_artists": top_m_artists,
    }, ()

