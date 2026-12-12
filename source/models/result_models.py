"""Typed view of what Stage 2 returns, plus tolerant parsing.

Rules:
* ``None`` means "not provided / unavailable".  ``0`` or ``[]`` means "provided, and empty".
* Unknown extra fields are ignored so Stage 2 can add fields later.
* Nothing here computes statistics; it only validates and holds what was returned.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class ResultFormatError(ValueError):
    """The analysis output does not follow docs/integration_contract.md."""


class ViewMode(str, Enum):
    ALL = "all"
    MUSIC = "music"


_SECTIONS_BY_MODE = {
    ViewMode.ALL: ("overview", "music"),
    ViewMode.MUSIC: ("music",),
}


def sections_for_mode(mode: ViewMode) -> tuple[str, ...]:
    """Which dashboard sections are visible in a viewing mode (in display order)."""
    return _SECTIONS_BY_MODE[mode]


@dataclass(frozen=True)
class RankedItem:
    name: str
    subtitle: str | None = None        # artist for songs/albums, show for episodes
    play_count: float | None = None
    ms_played: float | None = None


@dataclass(frozen=True)
class TrendPoint:
    period: str                        # e.g. "2024-03"
    ms_played: float


@dataclass(frozen=True)
class ActiveDay:
    date: str
    ms_played: float | None = None


@dataclass(frozen=True)
class Recommendation:
    name: str
    subtitle: str | None = None
    reason: str | None = None


@dataclass(frozen=True)
class OverviewStats:
    total_listening_ms: float | None = None
    total_tracks_played: float | None = None
    unique_tracks: float | None = None
    unique_artists: float | None = None
    most_active_day: ActiveDay | None = None
    trend: tuple[TrendPoint, ...] | None = None
    activity_by_hour: tuple[float, ...] | None = None   # 24 values, ms played


@dataclass(frozen=True)
class MusicStats:
    total_listening_ms: float | None = None
    top_songs: tuple[RankedItem, ...] | None = None
    top_artists: tuple[RankedItem, ...] | None = None
    top_albums: tuple[RankedItem, ...] | None = None
    genres: tuple[RankedItem, ...] | None = None
    trend: tuple[TrendPoint, ...] | None = None
    activity_by_hour: tuple[float, ...] | None = None
    recommendations: tuple[Recommendation, ...] | None = None


@dataclass(frozen=True)
class PodcastStats:
    total_listening_ms: float | None = None
    episodes_played: float | None = None
    top_shows: tuple[RankedItem, ...] | None = None
    top_episodes: tuple[RankedItem, ...] | None = None
    categories: tuple[RankedItem, ...] | None = None
    trend: tuple[TrendPoint, ...] | None = None
    recommendations: tuple[Recommendation, ...] | None = None


@dataclass(frozen=True)
class ResultMetadata:
    is_mock: bool = False
    source: str | None = None
    range_start: str | None = None
    range_end: str | None = None
    generated_at: str | None = None


@dataclass(frozen=True)
class AnalysisResult:
    status: str
    metadata: ResultMetadata
    overview: OverviewStats | None = None
    music: MusicStats | None = None
    podcast: PodcastStats | None = None
    raw: dict = field(default_factory=dict, repr=False)  # kept for "Save results"

    @property
    def is_empty(self) -> bool:
        return self.overview is None and self.music is None and self.podcast is None

    @classmethod
    def from_dict(cls, raw: Any) -> "AnalysisResult":
        if not isinstance(raw, dict):
            raise ResultFormatError("the analysis result is not a dictionary")
        status = raw.get("status")
        if status not in ("ok", "partial"):
            raise ResultFormatError("'status' must be 'ok' or 'partial'")

        meta_raw = _section(raw, "metadata") or {}
        metadata = ResultMetadata(
            is_mock=bool(meta_raw.get("is_mock", False)),
            source=_opt_str(meta_raw.get("source"), "metadata.source"),
            range_start=_opt_str(meta_raw.get("range_start"), "metadata.range_start"),
            range_end=_opt_str(meta_raw.get("range_end"), "metadata.range_end"),
            generated_at=_opt_str(meta_raw.get("generated_at"), "metadata.generated_at"),
        )

        overview = None
        if (o := _section(raw, "overview")) is not None:
            overview = OverviewStats(
                total_listening_ms=_opt_num(o.get("total_listening_ms"), "overview.total_listening_ms"),
                total_tracks_played=_opt_num(o.get("total_tracks_played"), "overview.total_tracks_played"),
                unique_tracks=_opt_num(o.get("unique_tracks"), "overview.unique_tracks"),
                unique_artists=_opt_num(o.get("unique_artists"), "overview.unique_artists"),
                most_active_day=_active_day(o.get("most_active_day"), "overview.most_active_day"),
                trend=_trend(o.get("trend"), "overview.trend"),
                activity_by_hour=_hourly(o.get("activity_by_hour"), "overview.activity_by_hour"),
            )

        music = None
        if (m := _section(raw, "music")) is not None:
            music = MusicStats(
                total_listening_ms=_opt_num(m.get("total_listening_ms"), "music.total_listening_ms"),
                top_songs=_items(m.get("top_songs"), "music.top_songs"),
                top_artists=_items(m.get("top_artists"), "music.top_artists"),
                top_albums=_items(m.get("top_albums"), "music.top_albums"),
                genres=_items(m.get("genres"), "music.genres"),
                trend=_trend(m.get("trend"), "music.trend"),
                activity_by_hour=_hourly(m.get("activity_by_hour"), "music.activity_by_hour"),
                recommendations=_recs(m.get("recommendations"), "music.recommendations"),
            )

        podcast = None
        if (p := _section(raw, "podcast")) is not None:
            podcast = PodcastStats(
                total_listening_ms=_opt_num(p.get("total_listening_ms"), "podcast.total_listening_ms"),
                episodes_played=_opt_num(p.get("episodes_played"), "podcast.episodes_played"),
                top_shows=_items(p.get("top_shows"), "podcast.top_shows"),
                top_episodes=_items(p.get("top_episodes"), "podcast.top_episodes"),
                categories=_items(p.get("categories"), "podcast.categories"),
                trend=_trend(p.get("trend"), "podcast.trend"),
                recommendations=_recs(p.get("recommendations"), "podcast.recommendations"),
            )

        return cls(status=status, metadata=metadata, overview=overview,
                   music=music, podcast=podcast, raw=raw)


# ---------------------------------------------------------------- parsing helpers
def _section(raw: dict, key: str) -> dict | None:
    value = raw.get(key)
    if value is None:
        return None
    if not isinstance(value, dict):
        raise ResultFormatError(f"'{key}' must be an object or null")
    return value


def _opt_num(value: Any, path: str) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ResultFormatError(f"'{path}' must be a number or null")
    return value


def _opt_str(value: Any, path: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ResultFormatError(f"'{path}' must be text or null")
    return value


def _list(value: Any, path: str) -> list | None:
    if value is None:
        return None
    if not isinstance(value, list):
        raise ResultFormatError(f"'{path}' must be a list or null")
    return value


def _name(raw: Any, path: str) -> str:
    if not isinstance(raw, dict) or not isinstance(raw.get("name"), str) or not raw["name"].strip():
        raise ResultFormatError(f"'{path}' needs a text 'name'")
    return raw["name"]


def _items(value: Any, path: str) -> tuple[RankedItem, ...] | None:
    entries = _list(value, path)
    if entries is None:
        return None
    out = []
    for i, e in enumerate(entries):
        p = f"{path}[{i}]"
        out.append(RankedItem(
            name=_name(e, p),
            subtitle=_opt_str(e.get("subtitle"), p + ".subtitle"),
            play_count=_opt_num(e.get("play_count"), p + ".play_count"),
            ms_played=_opt_num(e.get("ms_played"), p + ".ms_played"),
        ))
    return tuple(out)


def _recs(value: Any, path: str) -> tuple[Recommendation, ...] | None:
    entries = _list(value, path)
    if entries is None:
        return None
    return tuple(
        Recommendation(
            name=_name(e, f"{path}[{i}]"),
            subtitle=_opt_str(e.get("subtitle"), f"{path}[{i}].subtitle"),
            reason=_opt_str(e.get("reason"), f"{path}[{i}].reason"),
        )
        for i, e in enumerate(entries)
    )


def _trend(value: Any, path: str) -> tuple[TrendPoint, ...] | None:
    entries = _list(value, path)
    if entries is None:
        return None
    out = []
    for i, e in enumerate(entries):
        p = f"{path}[{i}]"
        if not isinstance(e, dict) or not isinstance(e.get("period"), str):
            raise ResultFormatError(f"'{p}' needs a text 'period'")
        ms = _opt_num(e.get("ms_played"), p + ".ms_played")
        if ms is None:
            raise ResultFormatError(f"'{p}.ms_played' is required")
        out.append(TrendPoint(e["period"], ms))
    return tuple(out)


def _hourly(value: Any, path: str) -> tuple[float, ...] | None:
    entries = _list(value, path)
    if entries is None:
        return None
    if len(entries) not in (0, 24):  # [] = provided but empty; otherwise one value per hour
        raise ResultFormatError(f"'{path}' must be empty or contain exactly 24 values (hours 0-23)")
    return tuple(_opt_num(v, path) or 0 for v in entries)


def _active_day(value: Any, path: str) -> ActiveDay | None:
    if value is None:
        return None
    if not isinstance(value, dict) or not isinstance(value.get("date"), str):
        raise ResultFormatError(f"'{path}' needs a text 'date'")
    return ActiveDay(value["date"], _opt_num(value.get("ms_played"), path + ".ms_played"))
