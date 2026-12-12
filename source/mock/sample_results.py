"""MOCK analysis provider - for UI development and tests ONLY.

Every name carries a "[MOCK]" prefix and metadata.is_mock is True, so the Results
screen shows a visible banner. Nothing here reads the uploaded archive and nothing
here is real analysis: do not use it in production. To switch to the real Stage 2
module see docs/integration_contract.md ("Replacing the mock provider").
"""
from __future__ import annotations

from models.analysis_request import AnalysisRequest

HOUR = 3_600_000


def _items(prefix: str, n: int, subtitle: str | None = None, base_hours: float = 40.0) -> list[dict]:
    out = []
    for i in range(1, n + 1):
        hours = base_hours / i
        item = {"name": f"[MOCK] {prefix} {i}", "play_count": int(300 / i),
                "ms_played": int(hours * HOUR)}
        if subtitle:
            item["subtitle"] = f"[MOCK] {subtitle} {((i - 1) % 3) + 1}"
        out.append(item)
    return out


def _trend(months: int = 12) -> list[dict]:
    return [{"period": f"2024-{m:02d}", "ms_played": int((20 + (m * 7) % 23) * HOUR)}
            for m in range(1, months + 1)]


def _hourly() -> list[int]:
    shape = [1, 1, 0, 0, 0, 1, 2, 4, 5, 4, 3, 3, 4, 4, 3, 3, 4, 6, 8, 9, 9, 7, 4, 2]
    return [int(v * HOUR / 2) for v in shape]


def sample_result(variant: str = "full") -> dict:
    """variant: full | no_genres | no_recommendations | music_only | podcast_only | empty_lists | partial"""
    result = {
        "status": "ok",
        "metadata": {"is_mock": True, "source": "MOCK PROVIDER - not real data"},
        "overview": {
            "total_listening_ms": 420 * HOUR,
            "total_tracks_played": 5120,
            "unique_tracks": 1830,
            "unique_artists": 410,
            "most_active_day": {"date": "2024-06-15", "ms_played": 9 * HOUR},
            "trend": _trend(),
            "activity_by_hour": _hourly(),
        },
        "music": {
            "total_listening_ms": 380 * HOUR,
            "top_songs": _items("Song", 10, "Artist"),
            "top_artists": _items("Artist", 5, None, 90),
            "top_albums": _items("Album", 5, "Artist", 60),
            "genres": [{"name": f"[MOCK] Genre {i}", "ms_played": int(v * HOUR)}
                       for i, v in enumerate([120, 90, 70, 50, 30, 20], start=1)],
            "trend": _trend(),
            "activity_by_hour": _hourly(),
            "recommendations": [{"name": f"[MOCK] Suggested Artist {i}", "reason": "mock sample only"}
                                for i in range(1, 4)],
        },
        "podcast": {
            "total_listening_ms": 40 * HOUR,
            "episodes_played": 64,
            "top_shows": _items("Show", 5, None, 15),
            "top_episodes": _items("Episode", 5, "Show", 3),
            "categories": [{"name": "[MOCK] Category A", "ms_played": 20 * HOUR},
                           {"name": "[MOCK] Category B", "ms_played": 12 * HOUR}],
            "trend": _trend(),
            "recommendations": [{"name": "[MOCK] Suggested Show 1"}],
        },
    }
    if variant == "no_genres":
        result["music"]["genres"] = None
    elif variant == "no_recommendations":
        result["music"]["recommendations"] = None
        result["podcast"]["recommendations"] = None
    elif variant == "music_only":
        result["podcast"] = None
    elif variant == "podcast_only":
        result["music"] = None
    elif variant == "empty_lists":
        for section in ("music", "podcast"):
            for key, value in list(result[section].items()):
                if isinstance(value, list):
                    result[section][key] = []
        result["overview"]["trend"] = []
        result["overview"]["activity_by_hour"] = None
    elif variant == "partial":
        result["status"] = "partial"
        result["overview"] = {"total_listening_ms": 0}
        result["music"] = {"top_songs": _items("Song", 3, "Artist")}
        result["podcast"] = {}
    elif variant != "full":
        raise ValueError(f"unknown variant: {variant}")
    return result


class MockAnalysisProvider:
    """Stand-in for Stage 2. Returns canned, clearly labelled data."""

    def __init__(self, variant: str = "full", fail: bool = False, delay: float = 1.0) -> None:
        self.variant = variant
        self.fail = fail
        self.delay = delay

    def analyze(self, request: AnalysisRequest) -> dict:
        import time
        time.sleep(self.delay)  # lets the loading state be seen
        if self.fail:
            raise RuntimeError("mock failure")
        result = sample_result(self.variant)
        result["metadata"]["range_start"] = request.start_date.isoformat() if request.start_date else None
        result["metadata"]["range_end"] = request.end_date.isoformat() if request.end_date else None
        return result
