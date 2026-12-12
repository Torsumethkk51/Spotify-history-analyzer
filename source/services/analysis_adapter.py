"""Boundary between this app (Stages 1 & 3) and the analysis component (Stage 2).

The UI only calls run_analysis(). To plug in the real Stage 2 module, write a
small class with an ``analyze(request) -> dict`` method (see
docs/integration_contract.md) and call register_provider() once in main.py.
No Stage 2 function names are assumed anywhere in this project.
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Protocol

from models.analysis_request import AnalysisRequest
from models.result_models import AnalysisResult, ResultFormatError

log = logging.getLogger(__name__)


class AnalysisError(Exception):
    """Failure whose message can be shown to the user."""


class AnalysisProvider(Protocol):
    def analyze(self, request: AnalysisRequest) -> dict:
        """Return a dict that follows docs/integration_contract.md."""


_provider: AnalysisProvider | None = None


def register_provider(provider: AnalysisProvider | None) -> None:
    global _provider
    _provider = provider


def get_provider() -> AnalysisProvider:
    if _provider is None:
        raise AnalysisError(
            "The analysis component is not connected yet, so results cannot be produced. "
            "Please contact the developer responsible for the analysis stage."
        )
    return _provider


def run_analysis(request: AnalysisRequest, provider: AnalysisProvider | None = None) -> AnalysisResult:
    """Send the request to the provider and return validated results. Blocking."""
    if not isinstance(request, AnalysisRequest):
        raise AnalysisError("The analysis request is invalid. Please go back and submit again.")
    if not Path(request.zip_path).exists():
        raise AnalysisError("The uploaded file is no longer available. Please select it again.")

    prov = provider if provider is not None else get_provider()
    try:
        raw = prov.analyze(request)
    except AnalysisError:
        raise
    except Exception as exc:  # provider bugs must not crash the GUI
        log.error("Analysis provider failed: %s", type(exc).__name__)
        raise AnalysisError(
            "The analysis could not be completed. Please try again, or try a different date range."
        ) from exc

    if isinstance(raw, dict) and raw.get("status") == "error":
        raise AnalysisError(str(raw.get("error_message") or "The analysis reported an error."))
    try:
        result = AnalysisResult.from_dict(raw)
    except ResultFormatError as exc:
        raise AnalysisError(
            f"The analysis returned data in an unexpected format ({exc}). "
            "Please ask the analysis developer to check docs/integration_contract.md."
        ) from exc

    if result.is_empty:
        raise AnalysisError(
            "The analysis finished but returned no data for this selection. "
            "Try 'Start now' or a different date range."
        )
    return result


class RealSpotifyAnalysisProvider:
    """
    เชื่อมต่อ Pipeline จริง:
      Stage 1 (AnalysisRequest / Filter Settings)
      -> cleaner_part.prepare_cleaned_data()
      -> analyzer_part.analyze_cleaned_data()
      -> Stage 3 (AnalysisResult + Raw Draft Dict สำหรับ UI & Animation Cards)
    """

    def __init__(self, allow_network: bool = True) -> None:
        self.allow_network = allow_network

    def analyze(self, request: AnalysisRequest) -> dict:
        from datetime import datetime as _dt
        from pipeline.cleaner import prepare_cleaned_data
        from pipeline.analyzer import analyze_cleaned_data

        settings = dict(request.filter_settings or {})
        if not settings:
            if request.mode.value == "all":
                settings = {
                    "folder_path": str(request.zip_path),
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
            else:
                s_date = request.start_date
                e_date = request.end_date
                same_year = bool(s_date and e_date and s_date.year == e_date.year)
                same_month = bool(same_year and s_date.month == e_date.month)
                same_day = bool(same_month and s_date.day == e_date.day)
                settings = {
                    "folder_path": str(request.zip_path),
                    "all_time": False,
                    "year": s_date.year if s_date else None,
                    "month": s_date.month if same_month else 0,
                    "day": s_date.day if same_day else None,
                    "start_time": None,
                    "end_time": None,
                    "min_ms_played": 30000,
                    "top_n_repeat": 10,
                    "top_m_artists": 5,
                }

        cleaned = prepare_cleaned_data(settings, raw_dir=str(request.zip_path))
        records = cleaned.get("records", [])

        # กรณีตั้งเป็นช่วงวันที่ (Date Range) ที่ข้ามเดือน/ปีจากโหมดเดิม ให้กรองซ้ำตามวันเริ่มต้น-สิ้นสุดด้วย
        if (
            request.mode.value == "date_range"
            and request.start_date
            and request.end_date
            and not settings.get("month")
            and (
                request.start_date.month != 1
                or request.start_date.day != 1
                or request.end_date.month != 12
                or request.end_date.day != 31
            )
        ):
            s_iso = request.start_date.isoformat()
            e_iso = request.end_date.isoformat()
            records = [r for r in records if s_iso <= str(r.get("ts", ""))[:10] <= e_iso]
            cleaned = {
                "settings": settings,
                "total_cleaned_records": len(records),
                "records": records,
            }

        if not records:
            raise AnalysisError(
                "The analysis finished but returned no data for this selection. "
                "Please try 'All-Time' or a different date/time filter."
            )

        analyzed = analyze_cleaned_data(cleaned, allow_network=self.allow_network)

        HOUR_MS = 3_600_000
        total_ms = int(round(analyzed["total_listening_hours"] * HOUR_MS))

        top_songs = [
            {
                "name": s["song_name"],
                "subtitle": s["artist_name"],
                "play_count": s["play_count"],
                "ms_played": int(round(s["hours_played"] * HOUR_MS)),
            }
            for s in analyzed["ui_views"]["dropdown_views"]["favorite_songs"]["leaderboard"]
        ]
        top_artists = [
            {
                "name": a["artist_name"],
                "play_count": a["play_count"],
                "ms_played": int(round(a["hours_played"] * HOUR_MS)),
            }
            for a in analyzed["ui_views"]["dropdown_views"]["favorite_artists"]["leaderboard"]
        ]
        top_albums = [
            {
                "name": alb["album_name"],
                "subtitle": alb["artist_name"],
                "play_count": alb["play_count"],
                "ms_played": int(round(alb["hours_played"] * HOUR_MS)),
            }
            for alb in analyzed["ui_views"]["dropdown_views"]["favorite_albums"]["leaderboard"]
        ]
        genres = [
            {
                "name": g["genre_name"],
                "play_count": g["play_count"],
                "ms_played": int(round(g["hours_played"] * HOUR_MS)),
            }
            for g in analyzed["ui_views"]["dropdown_views"]["favorite_genres"]["leaderboard"]
        ]

        # คำนวณ Trend รายเดือน และ Activity รายชั่วโมง (24 ชั่วโมง) สำหรับ Overview
        month_ms: dict[str, int] = {}
        day_ms: dict[str, int] = {}
        hourly_ms = [0] * 24
        for r in records:
            ts = str(r.get("ts") or "")
            ms = int(r.get("ms_played") or 0)
            if len(ts) >= 10:
                ym = ts[:7]
                ymd = ts[:10]
                month_ms[ym] = month_ms.get(ym, 0) + ms
                day_ms[ymd] = day_ms.get(ymd, 0) + ms
            try:
                hr = _dt.fromisoformat(ts).hour
                hourly_ms[hr] += ms
            except Exception:
                pass

        trend = [{"period": k, "ms_played": v} for k, v in sorted(month_ms.items())]
        most_active_day = None
        if day_ms:
            best_d, best_ms = max(day_ms.items(), key=lambda x: x[1])
            most_active_day = {"date": best_d, "ms_played": best_ms}

        recs_flat = []
        for art_name, r_list in analyzed["recommended_songs"]["recommendations_by_artist"].items():
            for r_item in r_list:
                recs_flat.append({
                    "name": r_item["song_name"],
                    "subtitle": art_name,
                    "reason": f"{art_name} · {r_item.get('album_name', '')}",
                })

        out = dict(analyzed)
        out.update({
            "status": "ok",
            "metadata": {
                "is_mock": False,
                "source": "Spotify Extended Streaming History",
                "range_start": request.start_date.isoformat() if request.start_date else None,
                "range_end": request.end_date.isoformat() if request.end_date else None,
                "generated_at": _dt.now().isoformat(timespec="seconds"),
            },
            "overview": {
                "total_listening_ms": total_ms,
                "total_tracks_played": analyzed["total_plays"],
                "unique_tracks": len(top_songs),
                "unique_artists": len(top_artists),
                "most_active_day": most_active_day,
                "trend": trend,
                "activity_by_hour": hourly_ms,
            },
            "music": {
                "total_listening_ms": total_ms,
                "top_songs": top_songs,
                "top_artists": top_artists,
                "top_albums": top_albums,
                "genres": genres,
                "trend": trend,
                "activity_by_hour": hourly_ms,
                "recommendations": recs_flat,
            },
            "podcast": None,
        })
        return out

