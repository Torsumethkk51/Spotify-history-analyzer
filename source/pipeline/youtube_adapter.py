# -*- coding: utf-8 -*-
"""
pipeline/youtube_adapter.py — YouTube & YouTube Music (Google Takeout) Adapter.

Reads Google Takeout `watch-history.json` (or `.zip` / folder containing it),
filters out non-music videos (vlogs, tutorials, gaming, podcasts, shorts),
extracts clean (song_name, artist_name), estimates listening duration from
consecutive timestamps, and outputs Seesong's standard cleaned-record schema.
"""
from __future__ import annotations

import json
import re
import urllib.parse
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from pipeline.cleaner import clean_track_name

TZ_THAI = timezone(timedelta(hours=7))

_NON_MUSIC_KW = (
    "podcast", "vlog", "tutorial", "how to", "gameplay", "walkthrough",
    "unboxing", "review", "reaction", "livestream", "live stream", "highlights",
    "highlight", "trailer", "teaser", "#shorts", "shorts", "episode", "ep.",
    "interview", "documentary", "lecture", "course", "coding", "programming",
    "ghost radio", "theghostradio", "เรื่องเล่า", "เล่าเรื่อง", "เรื่องผี",
    "สยองขวัญ", "พากย์ไทย", "ซับไทย", "ละคร", "full match", "ข่าว",
    "รีวิว", "พอดแคสต์", "สอน", "แคสเกม", "ไลฟ์สด", "ตอนที่",
    "genshin", "honkai", "star rail", "valorant", "rov", "minecraft", "roblox",
    ".mp4", "1080p", "1920x1080", "ลดสูงสุด", "เก็บโค้ด",
    "concert", "live tour", "full concert", "zutomayo factory", "road game",
    "medley", "เมดเล่ย์", "รวมเพลง", "nonstop", "megamix", "作業用", "bgm",
    "メドレー", "1 hour", "full album", "live at ", "budokan", "tokyo dome",
)

_MUSIC_KW = (
    "official mv", "official music video", "official video", "official audio",
    "music video", "lyric video", "lyrics", "audio", "acoustic", "live session",
    "feat.", "ft.", "ver.", "cover", "remix", "ost", "soundtrack",
    "【mv】", "[mv]", "(mv)", "「mv」", "「official", "【official", "เพลง", "เนื้อเพลง",
)

_MUSIC_CHANNEL_HINTS = (
    "music", "records", "record", "sound", "audio", "vevo", " - topic",
    "official", "entertainment", "studio",
)
_NON_MUSIC_CHANNEL_HINTS = (
    "ghost", "radio", "game", "gaming", "news", "vlog", "review", "sport", "ch7", "thairath",
)


_WATCH_FILENAMES = ("watch-history.json", "ประวัติการดู.json")
_SEARCH_FILENAMES = ("search-history.json", "ประวัติการค้นหา.json")
_ACTION_PREFIX_RE = re.compile(r"^(?:Watched|Listened to|ดู|ฟัง)\s+", flags=re.IGNORECASE)
_TAG_STRIP_RE = re.compile(
    r"\s*[\(\[【「](?:official\s*(?:mv|music\s*video|video|audio)|mv|lyrics?|lyric\s*video|audio)[\)\]】」]",
    flags=re.IGNORECASE,
)


def _is_watch_history_name(filename: str) -> bool:
    low = Path(filename).name.lower()
    return low in _WATCH_FILENAMES


def _load_takeout_json(path: Path) -> list[dict[str, Any]]:
    if path.is_file():
        if path.suffix.lower() == ".zip":
            with zipfile.ZipFile(path, "r") as zf:
                names = zf.namelist()
                cand = next((n for n in names if _is_watch_history_name(n)), None)
                if not cand:
                    # Fallback: largest .json in archive that isn't search history
                    json_cands = [
                        info for info in zf.infolist()
                        if info.filename.lower().endswith(".json")
                        and Path(info.filename).name.lower() not in _SEARCH_FILENAMES
                    ]
                    if json_cands:
                        cand = max(json_cands, key=lambda i: i.file_size).filename
                if not cand:
                    raise ValueError("No watch-history JSON (watch-history.json / ประวัติการดู.json) found inside the Google Takeout ZIP.")
                data = json.loads(zf.read(cand).decode("utf-8", errors="replace"))
                return data if isinstance(data, list) else []
        data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
        return data if isinstance(data, list) else []

    if path.is_dir():
        for fname in _WATCH_FILENAMES:
            direct = path / fname
            if direct.exists():
                data = json.loads(direct.read_text(encoding="utf-8", errors="replace"))
                return data if isinstance(data, list) else []
        for p in path.rglob("*.json"):
            if p.name.lower() in _WATCH_FILENAMES:
                data = json.loads(p.read_text(encoding="utf-8", errors="replace"))
                return data if isinstance(data, list) else []
    raise ValueError("Could not find 'watch-history.json' or 'ประวัติการดู.json' in the selected path.")


def is_music_entry(entry: dict[str, Any]) -> bool:
    """
    Rule-based classifier to separate Music / MV plays from general YouTube videos:
      1. Entries with header == 'YouTube Music' are always music.
      2. Channels ending with ' - Topic' or 'VEVO' are always official music tracks.
      3. Reject obvious non-music keywords (vlogs, podcasts, tutorials, gaming, shorts).
      4. Accept entries with explicit music keywords or 'Artist - Song' title pattern.
    """
    header = str(entry.get("header") or "").strip().lower()
    raw_title = str(entry.get("title") or "").strip()
    low_raw = raw_title.lower()
    if not raw_title or low_raw.startswith(("visited ", "searched for ", "เข้าชม ", "ค้นหา ")):
        return False

    # Filter out YouTube Ads ("details": [{"name": "From Google Ads" / "จาก Google Ads"}])
    for det in entry.get("details") or []:
        if isinstance(det, dict) and "google ads" in str(det.get("name") or "").lower():
            return False

    title = _ACTION_PREFIX_RE.sub("", raw_title).strip()
    t_low = title.lower()

    subtitles = entry.get("subtitles") or []
    channel = str(subtitles[0].get("name") or "").strip() if subtitles and isinstance(subtitles[0], dict) else ""
    ch_low = channel.lower()
    if not channel and "youtube music" not in header:
        return False

    if "youtube music" in header:
        return True

    if ch_low.endswith(" - topic") or ch_low.endswith("vevo"):
        return True

    if any(bad in t_low or bad in ch_low for bad in _NON_MUSIC_KW):
        return False

    if any(bad_ch in ch_low for bad_ch in _NON_MUSIC_CHANNEL_HINTS):
        return False

    if any(good in t_low for good in _MUSIC_KW):
        return True

    # Only accept 'Artist - Song' if channel also looks like a music/label channel
    if (" - " in title or " – " in title) and len(title) <= 115:
        if any(h in ch_low for h in _MUSIC_CHANNEL_HINTS) and "music" in ch_low or "records" in ch_low:
            return True

    return False


_JP_QUOTE_RE = re.compile(r"^(?P<art>.+?)\s*[「『｢](?P<song>[^」』｣]+)[」』｣]")
_LEADING_TAG_RE = re.compile(
    r"^(?:\s*(?:【[^】]+】|\[[^\]]+\]|「[^」]+」|(?:official\s*)?(?:mv|pv)\s*[:|\-–—]\s*|เพลง\s+))",
    flags=re.IGNORECASE,
)
_TIEIN_TAIL_RE = re.compile(r"\s*(?:／|/|（『|\(『|（[^）]*$|\([^)]*$|\|\s*official.*$).*$", flags=re.IGNORECASE)


def _clean_yt_channel(ch: str) -> str:
    ch = re.sub(r"\s*-\s*Topic$", "", ch, flags=re.IGNORECASE).strip()
    ch = re.sub(r"VEVO$", "", ch, flags=re.IGNORECASE).strip()
    if "ずっと真夜中でいいのに" in ch:
        return "ZUTOMAYO"
    return ch


def _extract_song_and_artist(entry: dict[str, Any]) -> tuple[str, str]:
    raw_title = str(entry.get("title") or "").strip()
    title = _ACTION_PREFIX_RE.sub("", raw_title).strip()

    subtitles = entry.get("subtitles") or []
    channel = str(subtitles[0].get("name") or "").strip() if subtitles and isinstance(subtitles[0], dict) else ""
    channel_clean = _clean_yt_channel(channel)

    header = str(entry.get("header") or "").lower()
    if "youtube music" in header or channel.lower().endswith(" - topic"):
        t_topic = _TIEIN_TAIL_RE.sub("", title).strip()
        t_topic = _TAG_STRIP_RE.sub("", t_topic).strip()
        song = clean_track_name(t_topic)
        artist = channel_clean or "Unknown Artist"
        return song or title, artist

    # Strip leading 【Official MV】 / [MV] and trailing / from ... or ／TVアニメ...
    stripped = _LEADING_TAG_RE.sub("", title).strip()
    stripped = _TIEIN_TAIL_RE.sub("", stripped).strip()
    stripped = _TAG_STRIP_RE.sub("", stripped).strip()

    # Check Japanese MV pattern: Artist「Song」
    m_jp = _JP_QUOTE_RE.match(stripped)
    if m_jp:
        art = _TAG_STRIP_RE.sub("", m_jp.group("art")).strip() or channel_clean or "Unknown Artist"
        sng = clean_track_name(m_jp.group("song").strip())
        if sng:
            return sng, art

    # Try 'Artist - Song' or 'Song – Artist' split
    sep = " - " if " - " in stripped else (" – " if " – " in stripped else (" — " if " — " in stripped else None))
    if sep:
        left, right = stripped.split(sep, 1)
        left_c = clean_track_name(_TAG_STRIP_RE.sub("", left).strip())
        right_c = clean_track_name(_TAG_STRIP_RE.sub("", right).strip())
        # If separator was en-dash (common in JP 'Song – Artist') and left looks like song or right matches channel
        if sep in (" – ", " — ") or (channel_clean and channel_clean.lower() in right_c.lower()):
            song = left_c or left.strip()
            artist = right_c or right.strip() or channel_clean or "Unknown Artist"
        else:
            artist = left_c or left.strip() or channel_clean or "Unknown Artist"
            song = right_c or right.strip()
        return song, artist

    # Fallback: remove outer Japanese quotes if whole title was 「Song」
    stripped = re.sub(r"^[「『｢](.+)[」』｣]$", r"\1", stripped).strip()
    return clean_track_name(stripped or title), (channel_clean or "Unknown Artist")


def load_youtube_music_history(path: str | Path) -> dict[str, Any]:
    """
    Load, filter, and convert YouTube / YouTube Music Takeout data into Seesong's
    standard cleaned_data dictionary so all analytics & UI tabs work seamlessly.
    """
    raw_entries = _load_takeout_json(Path(path))
    parsed_items: list[tuple[datetime, dict[str, Any]]] = []

    for entry in raw_entries:
        if not isinstance(entry, dict) or not is_music_entry(entry):
            continue
        ts_raw = str(entry.get("time") or "").strip()
        if not ts_raw:
            continue
        try:
            dt = datetime.fromisoformat(ts_raw.replace("Z", "+00:00")).astimezone(TZ_THAI)
        except Exception:
            continue
        song, artist = _extract_song_and_artist(entry)
        if not song or song == "-":
            continue
        vid = ""
        t_url = str(entry.get("titleUrl") or "").strip()
        if "v=" in t_url:
            try:
                vid = (urllib.parse.parse_qs(urllib.parse.urlparse(t_url).query).get("v") or [""])[0]
            except Exception:
                vid = ""
        parsed_items.append((dt, {
            "dt": dt,
            "song": song,
            "artist": artist,
            "album": "YouTube Music" if "youtube music" in str(entry.get("header") or "").lower() else "YouTube MV / Audio",
            "platform": "web_player",
            "youtube_video_id": vid,
        }))

    parsed_items.sort(key=lambda x: x[0])

    records: list[dict[str, Any]] = []
    for idx, (dt, item) in enumerate(parsed_items):
        # Estimate listening duration from gap to next play (clamped 45s..240s, default 205s)
        est_ms = 205_000
        if idx + 1 < len(parsed_items):
            next_dt = parsed_items[idx + 1][0]
            delta_ms = int((next_dt - dt).total_seconds() * 1000)
            if 35_000 <= delta_ms <= 300_000:
                est_ms = min(240_000, delta_ms)
        records.append({
            "ts": dt.isoformat(sep=" "),
            "ms_played": est_ms,
            "master_metadata_track_name": item["song"],
            "master_metadata_album_artist_name": item["artist"],
            "master_metadata_album_album_name": item["album"],
            "platform": item["platform"],
            "spotify_track_uri": "",
            "youtube_video_id": item.get("youtube_video_id", ""),
        })

    return {
        "settings": {
            "source": "youtube",
            "all_time": True,
            "min_ms_played": 30000,
            "top_n_repeat": 10,
            "top_m_artists": 5,
        },
        "total_raw_entries": len(raw_entries),
        "total_cleaned_records": len(records),
        "records": records,
    }
