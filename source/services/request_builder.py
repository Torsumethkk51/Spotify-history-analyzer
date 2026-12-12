"""Turns the Stage 1 form state into a validated AnalysisRequest."""
from __future__ import annotations

from datetime import date

from models.analysis_request import AnalysisMode, AnalysisRequest
from services.date_validator import DateParts, days_in_month, validate_draft_filter, validate_range
from services.file_handler import ScanResult


class RequestError(ValueError):
    """Message is user-facing."""


def build_request(
    scan: ScanResult | None,
    mode: AnalysisMode,
    start: DateParts | None = None,
    end: DateParts | None = None,
    today: date | None = None,
) -> AnalysisRequest:
    if scan is None:
        raise RequestError("Please upload a Spotify ZIP file or select a history folder before continuing.")

    if mode is AnalysisMode.ALL:
        settings = {
            "folder_path": str(scan.zip_path),
            "all_time": True,
            "year": None,
            "month": 0,
            "day": None,
            "start_time": None,
            "end_time": None,
            "min_ms_played": 30000,
            "top_n_repeat": 10,
            "top_m_artists": 5,
        }
        return AnalysisRequest(scan.zip_path, AnalysisMode.ALL,
                               coverage=scan.coverage, history_files=scan.history_files,
                               filter_settings=settings)

    result = validate_range(start or DateParts(), end or DateParts(), scan.coverage, today)
    if not result.ok:
        raise RequestError("\n".join(result.errors))
    s_date, e_date = result.start, result.end
    same_year = s_date.year == e_date.year
    same_month = same_year and s_date.month == e_date.month
    same_day = same_month and s_date.day == e_date.day
    settings = {
        "folder_path": str(scan.zip_path),
        "all_time": False,
        "year": s_date.year,
        "month": s_date.month if same_month else 0,
        "day": s_date.day if same_day else None,
        "start_time": None,
        "end_time": None,
        "min_ms_played": 30000,
        "top_n_repeat": 10,
        "top_m_artists": 5,
    }
    return AnalysisRequest(scan.zip_path, AnalysisMode.DATE_RANGE, result.start, result.end,
                           coverage=scan.coverage, history_files=scan.history_files,
                           filter_settings=settings)


def build_draft_request(
    scan: ScanResult | None,
    all_time: bool,
    year_text: str = "",
    month_text: str = "0",
    day_text: str = "",
    start_time_text: str = "",
    end_time_text: str = "",
    min_ms_played: int = 30000,
    top_n_repeat: int = 10,
    top_m_artists: int = 5,
) -> AnalysisRequest:
    """Build an AnalysisRequest from the CPE102 Draft filter form controls."""
    if scan is None:
        raise RequestError("Please upload a Spotify ZIP file or select a history folder before continuing.")

    settings, errors = validate_draft_filter(
        all_time=all_time,
        year_text=year_text,
        month_text=month_text,
        day_text=day_text,
        start_time_text=start_time_text,
        end_time_text=end_time_text,
        coverage=scan.coverage,
        min_ms_played=min_ms_played,
        top_n_repeat=top_n_repeat,
        top_m_artists=top_m_artists,
        folder_path=str(scan.zip_path),
    )
    if errors or settings is None:
        raise RequestError("\n".join(errors))

    if settings["all_time"]:
        return AnalysisRequest(
            scan.zip_path,
            AnalysisMode.ALL,
            coverage=scan.coverage,
            history_files=scan.history_files,
            filter_settings=settings,
        )

    y = int(settings["year"])
    m = int(settings["month"] or 0)
    d = settings["day"]
    if m == 0:
        s_date = date(y, 1, 1)
        e_date = date(y, 12, 31)
    elif d is None:
        s_date = date(y, m, 1)
        e_date = date(y, m, days_in_month(y, m))
    else:
        s_date = date(y, m, int(d))
        e_date = date(y, m, int(d))

    return AnalysisRequest(
        scan.zip_path,
        AnalysisMode.DATE_RANGE,
        start_date=s_date,
        end_date=e_date,
        coverage=scan.coverage,
        history_files=scan.history_files,
        filter_settings=settings,
    )

