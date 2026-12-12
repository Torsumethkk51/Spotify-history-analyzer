# -*- coding: utf-8 -*-
"""
pipeline/analyzer.py — ส่วนวิเคราะห์ข้อมูลประวัติการฟังเพลง (Data Analyzer)
ประมวลผลข้อมูลที่ผ่านการทำความสะอาดจาก pipeline/cleaner.py ให้ตรงตามสเปกใน Draft ทุกประการ
"""

from datetime import datetime
import json
from pathlib import Path
import requests
import urllib.parse

from pipeline.cleaner import clean_track_name, normalize_platform

PLATFORMS_ORDER = (
    "android",
    "ios",
    "windows",
    "osx",
    "linux",
    "web_player",
    "not_applicable",
)

TIME_PERIODS_ORDER = (
    "เช้า (06:00 น. - 08:59 น.)",
    "สาย (09:00 น. - 11:59 น.)",
    "เที่ยง (12:00 น. - 12:59 น.)",
    "บ่าย (13:00 น. - 15:59 น.)",
    "เย็น (16:00 น. - 18:59 น.)",
    "กลางคืน (19:00 น. - 23:59 น.)",
    "หลังเที่ยงคืน (00:00 น. - 05:59 น.)",
)

PERIOD_EN_TO_TH = {
    "Morning": "เช้า (06:00 น. - 08:59 น.)",
    "Late Morning": "สาย (09:00 น. - 11:59 น.)",
    "Noon": "เที่ยง (12:00 น. - 12:59 น.)",
    "Afternoon": "บ่าย (13:00 น. - 15:59 น.)",
    "Evening": "เย็น (16:00 น. - 18:59 น.)",
    "Night": "กลางคืน (19:00 น. - 23:59 น.)",
    "After Midnight": "หลังเที่ยงคืน (00:00 น. - 05:59 น.)",
}

WEEKDAYS_ORDER = (
    "Monday",
    "Tuesday",
    "Wednesday",
    "Thursday",
    "Friday",
    "Saturday",
    "Sunday",
)

WEEKDAY_EN_TO_TH = {
    "Monday": "วันจันทร์",
    "Tuesday": "วันอังคาร",
    "Wednesday": "วันพุธ",
    "Thursday": "วันพฤหัสบดี",
    "Friday": "วันศุกร์",
    "Saturday": "วันเสาร์",
    "Sunday": "วันอาทิตย์",
}

REPEAT_THRESHOLD_PERCENT = 100.0
from services import app_paths

ITUNES_SEARCH_URL = "https://itunes.apple.com/search"
_LOCAL_CACHE_FILE = Path(__file__).resolve().parent.parent / ".local_itunes_cache.json"

_SEED_CACHE: dict | None = None
_ITUNES_OFFLINE = False
_NET_CALLS_THIS_RUN = 0
_MAX_NET_CALLS_PER_RUN = 10


def _get_cache() -> dict:
    global _SEED_CACHE
    if _SEED_CACHE is not None:
        return _SEED_CACHE
    _SEED_CACHE = {"genres": {}, "artist_genres": {}, "artist_recs": {}}
    if _LOCAL_CACHE_FILE.exists():
        try:
            _SEED_CACHE.update(json.loads(_LOCAL_CACHE_FILE.read_text(encoding="utf-8")))
        except Exception:
            pass
    return _SEED_CACHE


def _save_cache() -> None:
    if _SEED_CACHE is None:
        return
    try:
        _LOCAL_CACHE_FILE.write_text(json.dumps(_SEED_CACHE, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass


def _empty_platforms():
    return {p: 0 for p in PLATFORMS_ORDER}


def get_time_period_en(hour):
    if 6 <= hour < 9:
        return "Morning"
    elif 9 <= hour < 12:
        return "Late Morning"
    elif 12 <= hour < 13:
        return "Noon"
    elif 13 <= hour < 16:
        return "Afternoon"
    elif 16 <= hour < 19:
        return "Evening"
    elif 19 <= hour < 24:
        return "Night"
    else:
        return "After Midnight"


def fetch_genre(song, artist, allow_network=True):
    """ดึงแนวเพลงจาก Cache หรือ iTunes API (จำแนกตามเพลงและศิลปินเพื่อให้ประมวลผลเสร็จภายใน 1-2 วินาที)"""
    global _ITUNES_OFFLINE, _NET_CALLS_THIS_RUN
    cache = _get_cache()
    genres = cache.setdefault("genres", {})
    artist_genres = cache.setdefault("artist_genres", {})
    key = f"{song}|||{artist}"
    if key in genres:
        return genres[key]
    if artist in artist_genres:
        genres[key] = artist_genres[artist]
        return artist_genres[artist]

    if not allow_network or _ITUNES_OFFLINE or _NET_CALLS_THIS_RUN >= _MAX_NET_CALLS_PER_RUN:
        return "Pop"

    try:
        _NET_CALLS_THIS_RUN += 1
        r = requests.get(
            ITUNES_SEARCH_URL,
            params={"term": f"{song} {artist}".strip(), "entity": "song", "limit": 5, "country": "JP"},
            timeout=1.5,
        )
        if r.status_code in (403, 429):
            _ITUNES_OFFLINE = True
            return "Pop"
        if r.ok:
            results = r.json().get("results", [])
            for hit in results:
                g = hit.get("primaryGenreName")
                if g:
                    genres[key] = g
                    if artist:
                        artist_genres[artist] = g
                    _save_cache()
                    return g
    except Exception:
        _ITUNES_OFFLINE = True

    return "Pop"


def fetch_artist_recommendations(artist, heard_song_names, limit=8, allow_network=True):
    """ดึงเพลงแนะนำของศิลปินจาก Cache หรือ iTunes API โดยคัดเพลงที่เคยฟังออก"""
    global _ITUNES_OFFLINE
    cache = _get_cache()
    artist_recs = cache.setdefault("artist_recs", {})
    candidates = list(artist_recs.get(artist, []))
    if len(candidates) < limit and allow_network and not _ITUNES_OFFLINE:
        try:
            from services.media_service import _same_artist
            for country in ("JP", "US", "TH"):
                r = requests.get(
                    ITUNES_SEARCH_URL,
                    params={"term": artist, "entity": "song", "limit": 80, "country": country},
                    timeout=2.5,
                )
                if r.status_code in (403, 429):
                    _ITUNES_OFFLINE = True
                    break
                if r.ok:
                    for hit in r.json().get("results", []):
                        hit_art = (hit.get("artistName") or "").strip()
                        track = clean_track_name(hit.get("trackName") or "")
                        if not track:
                            continue
                        if artist.lower() not in hit_art.lower() and not _same_artist(hit_art, artist):
                            continue
                        spotify_url = f"https://open.spotify.com/search/{urllib.parse.quote(f'{track} {artist}')}"
                        candidates.append({
                            "song_name": track,
                            "artist_name": artist,
                            "album_name": hit.get("collectionName") or f"Best of {artist}",
                            "genre": hit.get("primaryGenreName") or "Pop",
                            "artwork_url": (hit.get("artworkUrl100") or "").replace("100x100", "600x600"),
                            "preview_url": hit.get("previewUrl") or "",
                            "spotify_url": spotify_url,
                            "itunes_url": hit.get("trackViewUrl") or "https://music.apple.com/",
                        })
                    if candidates:
                        artist_recs[artist] = candidates
                        _save_cache()
                        break
        except Exception:
            _ITUNES_OFFLINE = True

    heard_lower = {s.lower() for s in heard_song_names}

    def _filter_unplayed(cand_list):
        # Put tracks with working audio previews first, then fill up to limit
        with_prev = [c for c in cand_list if c.get("preview_url")]
        no_prev = [c for c in cand_list if not c.get("preview_url")]
        ordered = with_prev + no_prev
        out, seen = [], set()
        for c in ordered:
            sname = c.get("song_name") or ""
            norm_s = clean_track_name(sname).lower()
            if not sname or sname.lower() in heard_lower or norm_s in heard_lower or norm_s in seen or sname.lower() in seen:
                continue
            seen.add(sname.lower())
            seen.add(norm_s)
            out.append(c)
            if len(out) >= limit:
                break
        return out

    filtered = _filter_unplayed(candidates)
    if len(filtered) < limit and allow_network:
        # Supplement from Deezer catalog so every favorite artist gets plenty of real UNPLAYED tracks!
        try:
            dz = requests.get(
                "https://api.deezer.com/search",
                params={"q": f'artist:"{artist}"', "limit": 35},
                timeout=3.0,
            )
            if dz.ok:
                existing_low = {c.get("song_name", "").lower() for c in candidates}
                for hit in dz.json().get("data") or []:
                    h_art = ((hit.get("artist") or {}).get("name") or "").strip()
                    track = clean_track_name(hit.get("title_short") or hit.get("title") or "")
                    if not track or track.lower() in existing_low:
                        continue
                    if artist.lower().split()[0] not in h_art.lower() and not any(ord(ch) > 127 for ch in artist):
                        continue
                    existing_low.add(track.lower())
                    alb_obj = hit.get("album") or {}
                    candidates.append({
                        "song_name": track,
                        "artist_name": artist,
                        "album_name": alb_obj.get("title") or f"Best of {artist}",
                        "genre": "Music",
                        "artwork_url": alb_obj.get("cover_medium") or "",
                        "preview_url": hit.get("preview") or "",
                        "spotify_url": f"https://open.spotify.com/search/{urllib.parse.quote(f'{track} {artist}')}",
                        "itunes_url": "https://music.apple.com/",
                    })
                artist_recs[artist] = candidates
                _save_cache()
                filtered = _filter_unplayed(candidates)
        except Exception:
            pass

    if not filtered:
        return []
    try:
        from services.media_service import seed_verified_media
        for item in filtered:
            seed_verified_media(
                item.get("song_name", ""),
                item.get("artist_name", ""),
                item.get("artwork_url", ""),
                item.get("preview_url", ""),
            )
    except Exception:
        pass
    return filtered


def _describe_period_th(settings):
    s = settings or {}
    if s.get("all_time"):
        return "ตั้งแต่เริ่มใช้ (All-Time)"
    parts = []
    if s.get("year"):
        parts.append(f"ปี {s['year']}")
    if s.get("month"):
        parts.append(f"เดือน {s['month']}")
    if s.get("day"):
        parts.append(f"วันที่ {s['day']}")
    if s.get("start_time") and s.get("end_time"):
        parts.append(f"เวลา {s['start_time']} - {s['end_time']} น.")
    elif s.get("start_time"):
        parts.append(f"ตั้งแต่เวลา {s['start_time']} น.")
    elif s.get("end_time"):
        parts.append(f"ถึงเวลา {s['end_time']} น.")
    return " ".join(parts) or "ช่วงเวลาที่เลือก"


def analyze_cleaned_data(cleaned_data, allow_network=False):
    """
    ประมวลผลข้อมูลที่ทำความสะอาดแล้ว (Python Dictionary จาก cleaner_part)
    คืนค่า Python Dictionary ที่มีครบทุกฟิลด์ตามสเปกใน Draft, UI และ Animation Cards
    """
    settings = dict(cleaned_data.get("settings") or cleaned_data.get("filter_settings") or {})
    records = cleaned_data.get("records", [])

    top_n = settings.get("top_n_repeat", 10)
    top_m = settings.get("top_m_artists", 5)
    if not isinstance(top_n, int) or isinstance(top_n, bool) or top_n < 1:
        raise ValueError("top_n_repeat must be a positive integer")
    if not isinstance(top_m, int) or isinstance(top_m, bool) or top_m < 1:
        raise ValueError("top_m_artists must be a positive integer")

    total_plays = len(records)
    total_ms = sum((r.get("ms_played") or 0) for r in records)
    total_hours = round(total_ms / 3_600_000, 4)

    # 1) รวบรวมสถิติเพลง (รวมชื่อเพลงเดียวกันตามสเปก)
    song_stats = {}
    artist_stats = {}
    album_stats = {}
    platform_totals = _empty_platforms()

    for r in records:
        song = r.get("master_metadata_track_name") or "Unknown Track"
        artist = r.get("master_metadata_album_artist_name") or "Unknown Artist"
        album = r.get("master_metadata_album_album_name") or "Unknown Album"
        ms = r.get("ms_played") or 0
        plat = normalize_platform(r.get("platform"))
        uri = r.get("spotify_track_uri") or ""
        yt_vid = r.get("youtube_video_id") or ""

        platform_totals[plat] += 1

        if song not in song_stats:
            song_stats[song] = {
                "song": song,
                "artist": artist,
                "album": album,
                "play_count": 0,
                "total_ms": 0,
                "platforms": _empty_platforms(),
                "spotify_track_uri": uri,
                "youtube_video_id": yt_vid,
            }
        song_stats[song]["play_count"] += 1
        song_stats[song]["total_ms"] += ms
        song_stats[song]["platforms"][plat] += 1
        if not song_stats[song]["spotify_track_uri"] and uri:
            song_stats[song]["spotify_track_uri"] = uri
        if not song_stats[song]["youtube_video_id"] and yt_vid:
            song_stats[song]["youtube_video_id"] = yt_vid

        if artist not in artist_stats:
            artist_stats[artist] = {
                "artist": artist,
                "play_count": 0,
                "total_ms": 0,
                "platforms": _empty_platforms(),
            }
        artist_stats[artist]["play_count"] += 1
        artist_stats[artist]["total_ms"] += ms
        artist_stats[artist]["platforms"][plat] += 1

        if album not in album_stats:
            album_stats[album] = {
                "album": album,
                "artist": artist,
                "play_count": 0,
                "total_ms": 0,
                "platforms": _empty_platforms(),
                "song_Set": set(),
            }
        album_stats[album]["play_count"] += 1
        album_stats[album]["total_ms"] += ms
        album_stats[album]["platforms"][plat] += 1
        album_stats[album]["song_Set"].add(song)

    # จัดเรียงเพลงตามเวลาที่ฟังมากไปน้อย
    ranked_songs = sorted(
        song_stats.values(),
        key=lambda x: (x["total_ms"], x["play_count"]),
        reverse=True,
    )
    song_rank_map = {}
    for idx, item in enumerate(ranked_songs, start=1):
        item["rank"] = idx
        item["total_hours"] = round(item["total_ms"] / 3_600_000, 4)
        item["percentage"] = round(item["total_ms"] / total_ms * 100, 4) if total_ms > 0 else 0.0
        item["genre"] = fetch_genre(item["song"], item["artist"], allow_network=allow_network)
        song_rank_map[item["song"]] = idx

    # จัดเรียงศิลปินตามเวลาที่ฟังมากไปน้อย
    ranked_artists = sorted(
        artist_stats.values(),
        key=lambda x: (x["total_ms"], x["play_count"]),
        reverse=True,
    )
    for idx, item in enumerate(ranked_artists, start=1):
        item["rank"] = idx
        item["total_hours"] = round(item["total_ms"] / 3_600_000, 4)
        item["percentage"] = round(item["total_ms"] / total_ms * 100, 4) if total_ms > 0 else 0.0

    # รวบรวมและจัดเรียงแนวเพลงตามเวลาที่ฟังมากไปน้อย
    genre_stats = {}
    for s_item in ranked_songs:
        g = s_item["genre"] or "Unknown"
        if g not in genre_stats:
            genre_stats[g] = {
                "genre": g,
                "play_count": 0,
                "total_ms": 0,
                "platforms": _empty_platforms(),
            }
        genre_stats[g]["play_count"] += s_item["play_count"]
        genre_stats[g]["total_ms"] += s_item["total_ms"]
        for p_key, p_cnt in s_item["platforms"].items():
            genre_stats[g]["platforms"][p_key] += p_cnt

    ranked_genres = sorted(
        genre_stats.values(),
        key=lambda x: (x["total_ms"], x["play_count"]),
        reverse=True,
    )
    for idx, item in enumerate(ranked_genres, start=1):
        item["rank"] = idx
        item["total_hours"] = round(item["total_ms"] / 3_600_000, 4)
        item["percentage"] = round(item["total_ms"] / total_ms * 100, 4) if total_ms > 0 else 0.0

    # จัดเรียงอัลบั้มและหาเพลงในอัลบั้มจาก Top Song List ลำดับที่ดีที่สุด
    ranked_albums = sorted(
        album_stats.values(),
        key=lambda x: (x["total_ms"], x["play_count"]),
        reverse=True,
    )
    for idx, item in enumerate(ranked_albums, start=1):
        item["rank"] = idx
        item["total_hours"] = round(item["total_ms"] / 3_600_000, 4)
        item["percentage"] = round(item["total_ms"] / total_ms * 100, 4) if total_ms > 0 else 0.0
        ordered_songs = sorted(item.pop("song_Set"), key=lambda s: song_rank_map.get(s, 999999))
        item["songs_in_album"] = ordered_songs
        item["most_played_song_in_album"] = ordered_songs[0] if ordered_songs else None

    # 2) วิเคราะห์ Time-based Insight (7 ช่วงเวลา และ 7 วันในสัปดาห์)
    song_genre_lookup = {s["song"]: s["genre"] for s in ranked_songs}

    def _init_bucket(name_en, name_th):
        return {
            "name_en": name_en,
            "name_th": name_th,
            "play_count": 0,
            "total_ms": 0,
            "song_ms": {},
            "artist_ms": {},
            "genre_ms": {},
            "album_ms": {},
        }

    period_buckets = {en: _init_bucket(en, PERIOD_EN_TO_TH[en]) for en in PERIOD_EN_TO_TH}
    day_buckets = {en: _init_bucket(en, WEEKDAY_EN_TO_TH[en]) for en in WEEKDAYS_ORDER}

    for r in records:
        ts_str = r.get("ts")
        if not ts_str:
            continue
        played_at = datetime.fromisoformat(ts_str)
        p_en = get_time_period_en(played_at.hour)
        d_en = WEEKDAYS_ORDER[played_at.weekday()]
        ms = r.get("ms_played") or 0
        song = r.get("master_metadata_track_name") or "Unknown Track"
        artist = r.get("master_metadata_album_artist_name") or "Unknown Artist"
        album = r.get("master_metadata_album_album_name") or "Unknown Album"
        genre = song_genre_lookup.get(song, "Pop")

        for b in (period_buckets[p_en], day_buckets[d_en]):
            b["play_count"] += 1
            b["total_ms"] += ms
            b["song_ms"][song] = b["song_ms"].get(song, 0) + ms
            b["artist_ms"][artist] = b["artist_ms"].get(artist, 0) + ms
            b["genre_ms"][genre] = b["genre_ms"].get(genre, 0) + ms
            b["album_ms"][album] = b["album_ms"].get(album, 0) + ms

    def _finalize_buckets(buckets):
        out_list = []
        for b in buckets.values():
            ms = b["total_ms"]
            hrs = round(ms / 3_600_000, 4)
            pct = round(ms / total_ms * 100, 4) if total_ms > 0 else 0.0
            songs_ordered = [k for k, _ in sorted(b["song_ms"].items(), key=lambda x: x[1], reverse=True)]
            top_s = songs_ordered[0] if songs_ordered else None
            top_art = max(b["artist_ms"].items(), key=lambda x: x[1])[0] if b["artist_ms"] else None
            top_gen = max(b["genre_ms"].items(), key=lambda x: x[1])[0] if b["genre_ms"] else None
            top_alb = max(b["album_ms"].items(), key=lambda x: x[1])[0] if b["album_ms"] else None
            out_list.append({
                "name_en": b["name_en"],
                "name_th": b["name_th"],
                "play_count": b["play_count"],
                "total_ms": ms,
                "hours_played": hrs,
                "percentage_of_total_time": pct,
                "songs_played": songs_ordered,
                "top_song": top_s,
                "top_artist": top_art,
                "top_genre": top_gen,
                "top_album": top_alb,
            })
        out_list.sort(key=lambda x: (x["total_ms"], x["play_count"]), reverse=True)
        return out_list

    ranked_periods = _finalize_buckets(period_buckets)
    ranked_days = _finalize_buckets(day_buckets)

    # 3) วิเคราะห์พฤติกรรมการฟังเพลงซ้ำ vs หลากหลาย (Listening Habit)
    top_n_slice = ranked_songs[:top_n]
    rem_slice = ranked_songs[top_n:]
    if top_n_slice:
        top_avg = round(sum(s["play_count"] for s in top_n_slice) / len(top_n_slice), 2)
    else:
        top_avg = 0.0

    if rem_slice:
        rem_avg = round(sum(s["play_count"] for s in rem_slice) / len(rem_slice), 2)
        raw_top_avg = sum(s["play_count"] for s in top_n_slice) / len(top_n_slice)
        raw_rem_avg = sum(s["play_count"] for s in rem_slice) / len(rem_slice)
        pct_diff = round((raw_top_avg - raw_rem_avg) / raw_rem_avg * 100, 2) if raw_rem_avg > 0 else 100.0
        is_repeat = pct_diff >= REPEAT_THRESHOLD_PERCENT
    else:
        rem_avg = 0.0
        pct_diff = 100.0 if top_n_slice else 0.0
        is_repeat = bool(top_n_slice)

    top_n_songs_dict = {
        s["song"]: {
            "rank": s["rank"],
            "artist_name": s["artist"],
            "play_count": s["play_count"],
            "hours_played": s["total_hours"],
            "percentage_of_total_time": s["percentage"],
        }
        for s in top_n_slice
    }
    remaining_songs_dict = {
        s["song"]: {
            "rank": s["rank"],
            "artist_name": s["artist"],
            "play_count": s["play_count"],
            "hours_played": s["total_hours"],
            "percentage_of_total_time": s["percentage"],
        }
        for s in rem_slice
    }

    listening_habit = {
        "is_repeat_listener": is_repeat,
        "config_n": top_n,
        "avg_play_count_top_n": top_avg,
        "avg_play_count_remaining": rem_avg,
        "percentage_difference": pct_diff,
        "top_n_songs": top_n_songs_dict,
        "remaining_songs": remaining_songs_dict,
    }

    # 4) เพลงแนะนำจาก Top ศิลปินที่ฟังบ่อยที่สุดที่ยังไม่เคยฟัง (คัด 6 ศิลปินที่มีเพลงแนะนำจริง × 6 เพลง)
    heard_song_names = {s["song"] for s in ranked_songs}
    recs_by_artist = {}
    recommended_flat = []
    rec_artist_target = max(top_m, 6)
    for art_item in ranked_artists[:16]:
        if len(recs_by_artist) >= rec_artist_target:
            break
        art_name = art_item["artist"]
        recs = fetch_artist_recommendations(
            art_name,
            heard_song_names,
            limit=6,
            allow_network=allow_network,
        )
        if not recs:
            continue
        recs_by_artist[art_name] = recs
        for r_item in recs:
            recommended_flat.append({
                "song": r_item["song_name"],
                "artist": r_item["artist_name"],
                "album": r_item.get("album_name", ""),
                "genre": r_item.get("genre", ""),
                "artwork_url": r_item.get("artwork_url", ""),
                "preview_url": r_item.get("preview_url", ""),
                "itunes_url": r_item.get("itunes_url", ""),
            })

    # 5) สร้างโครงสร้าง Dictionary ตามสเปกของ Data Analyzer และ UI Views
    top_song_list_dict = {
        s["song"]: {
            "artist_name": s["artist"],
            "genre": s["genre"],
            "album_name": s["album"],
            "play_count": s["play_count"],
            "hours_played": s["total_hours"],
            "percentage_of_total_time": s["percentage"],
            "platforms": dict(s["platforms"]),
            "spotify_track_uri": s["spotify_track_uri"],
            "youtube_video_id": s.get("youtube_video_id", ""),
        }
        for s in ranked_songs
    }

    top_song_artist_list_dict = {
        a["artist"]: {
            "play_count": a["play_count"],
            "hours_played": a["total_hours"],
            "percentage_of_total_time": a["percentage"],
            "platforms": dict(a["platforms"]),
        }
        for a in ranked_artists
    }

    top_song_genre_list_dict = {
        g["genre"]: {
            "play_count": g["play_count"],
            "hours_played": g["total_hours"],
            "percentage_of_total_time": g["percentage"],
            "platforms": dict(g["platforms"]),
        }
        for g in ranked_genres
    }

    top_album_list_dict = {
        alb["album"]: {
            "artist_name": alb["artist"],
            "play_count": alb["play_count"],
            "hours_played": alb["total_hours"],
            "percentage_of_total_time": alb["percentage"],
            "songs_in_album": alb["songs_in_album"],
            "most_played_song_in_album": alb["most_played_song_in_album"],
            "platforms": dict(alb["platforms"]),
        }
        for alb in ranked_albums
    }

    time_of_day_dict = {
        p["name_th"]: {
            "play_count": p["play_count"],
            "hours_played": p["hours_played"],
            "percentage_of_total_time": p["percentage_of_total_time"],
            "songs_played": p["songs_played"],
            "top_song": p["top_song"],
            "top_artist": p["top_artist"],
            "top_genre": p["top_genre"],
            "top_album": p["top_album"],
        }
        for p in ranked_periods
    }

    day_of_week_dict = {
        d["name_th"]: {
            "play_count": d["play_count"],
            "hours_played": d["hours_played"],
            "percentage_of_total_time": d["percentage_of_total_time"],
            "songs_played": d["songs_played"],
            "top_song": d["top_song"],
            "top_artist": d["top_artist"],
            "top_genre": d["top_genre"],
            "top_album": d["top_album"],
        }
        for d in ranked_days
    }

    fav_artist = ranked_artists[0]["artist"] if ranked_artists else None
    fav_genre = ranked_genres[0]["genre"] if ranked_genres else None
    fav_album = ranked_albums[0]["album"] if ranked_albums else None
    fav_day = ranked_days[0]["name_th"] if ranked_days and ranked_days[0]["play_count"] > 0 else None
    fav_time = ranked_periods[0]["name_th"] if ranked_periods and ranked_periods[0]["play_count"] > 0 else None

    device_pie_data = {
        p: {
            "play_count": platform_totals[p],
            "percentage": round(platform_totals[p] / total_plays * 100, 2) if total_plays > 0 else 0.0,
        }
        for p in PLATFORMS_ORDER
    }

    ui_views = {
        "total_hours_display": total_hours,
        "listener_type_summary": {
            "listening_style": (
                "ฟังเพลงซ้ำๆ (Repeat Listener)" if is_repeat else "ฟังเพลงหลากหลาย (Diverse Listener)"
            ),
            "is_repeat_listener": is_repeat,
            "favorite_artist": fav_artist,
            "favorite_genre": fav_genre,
            "favorite_album": fav_album,
            "favorite_day_of_week": fav_day,
            "favorite_time_of_day": fav_time,
        },
        "dropdown_views": {
            "favorite_songs": {
                "chart_x_songs": [s["song"] for s in ranked_songs[:20]],
                "chart_y_hours": [s["total_hours"] for s in ranked_songs[:20]],
                "leaderboard": [
                    {
                        "rank": s["rank"],
                        "song_name": s["song"],
                        "artist_name": s["artist"],
                        "album_name": s["album"],
                        "genre": s["genre"],
                        "hours_played": s["total_hours"],
                        "play_count": s["play_count"],
                        "percentage_of_total_time": s["percentage"],
                    }
                    for s in ranked_songs
                ],
            },
            "favorite_artists": {
                "chart_x_artists": [a["artist"] for a in ranked_artists[:20]],
                "chart_y_hours": [a["total_hours"] for a in ranked_artists[:20]],
                "leaderboard": [
                    {
                        "rank": a["rank"],
                        "artist_name": a["artist"],
                        "hours_played": a["total_hours"],
                        "play_count": a["play_count"],
                        "percentage_of_total_time": a["percentage"],
                    }
                    for a in ranked_artists
                ],
            },
            "favorite_genres": {
                "most_listened_genre": fav_genre,
                "chart_x_genres": [g["genre"] for g in ranked_genres[:20]],
                "chart_y_hours": [g["total_hours"] for g in ranked_genres[:20]],
                "leaderboard": [
                    {
                        "rank": g["rank"],
                        "genre_name": g["genre"],
                        "hours_played": g["total_hours"],
                        "play_count": g["play_count"],
                        "percentage_of_total_time": g["percentage"],
                    }
                    for g in ranked_genres
                ],
            },
            "favorite_albums": {
                "chart_x_albums": [alb["album"] for alb in ranked_albums[:20]],
                "chart_y_hours": [alb["total_hours"] for alb in ranked_albums[:20]],
                "leaderboard": [
                    {
                        "rank": alb["rank"],
                        "album_name": alb["album"],
                        "artist_name": alb["artist"],
                        "most_played_song": alb["most_played_song_in_album"],
                        "hours_played": alb["total_hours"],
                        "play_count": alb["play_count"],
                        "percentage_of_total_time": alb["percentage"],
                    }
                    for alb in ranked_albums
                ],
            },
            "device_summary": {
                "pie_chart_data": device_pie_data,
            },
            "time_summary": {
                "time_of_day_pie": time_of_day_dict,
                "day_of_week_pie": day_of_week_dict,
            },
        },
        "recommended_songs_grid": recs_by_artist,
    }

    from pipeline.life_chapters import (
        compute_day_capsules,
        compute_markov_oracle,
        compute_privacy_mirror,
        compute_rediscovery,
        compute_sessions,
        compute_vibe_decoder,
        detect_life_chapters,
    )

    from pipeline.deep_analytics import (
        compute_all_deep_analytics,
        discover_similar_artists_and_albums,
        match_underplayed_artists_by_beat,
    )

    session_metrics = compute_sessions(records)
    life_chapters_data = detect_life_chapters(records)
    rediscovery_data = compute_rediscovery(records)
    privacy_mirror_data = compute_privacy_mirror(records)
    markov_oracle_data = compute_markov_oracle(records)
    day_capsules_data = compute_day_capsules(records)
    vibe_decoder_data = compute_vibe_decoder(records)
    deep_analytics_data = compute_all_deep_analytics(records, chapters_data=life_chapters_data)
    artist_seed_songs: dict[str, str] = {}
    for s_item in ranked_songs:
        a_key = s_item["artist"]
        if a_key not in artist_seed_songs:
            artist_seed_songs[a_key] = s_item["song"]

    cross_discovery_data = discover_similar_artists_and_albums(
        top_artists=[a["artist"] for a in ranked_artists[:12]],
        top_genres=[g["genre"] for g in ranked_genres[:6]],
        heard_artists={a["artist"] for a in ranked_artists},
        artist_seed_songs=artist_seed_songs,
        allow_network=allow_network,
        max_artists=8,
    )
    cross_discovery_data["underplayed_beat_matches"] = match_underplayed_artists_by_beat(
        ranked_artists,
        ranked_songs,
        allow_network=allow_network,
        max_results=6,
    )

    return {
        "total_listening_hours": total_hours,
        "total_plays": total_plays,
        "listening_habit": listening_habit,
        "recommended_songs": {
            "config_m": top_m,
            "recommendations_by_artist": recs_by_artist,
        },
        "top_song_list": top_song_list_dict,
        "top_song_artist_list": top_song_artist_list_dict,
        "top_song_genre_list": top_song_genre_list_dict,
        "top_album_list": top_album_list_dict,
        "time_based_insight": {
            "time_of_day": time_of_day_dict,
            "day_of_week": day_of_week_dict,
        },
        "filter_settings": settings,
        "ui_views": ui_views,
        "session_metrics": session_metrics,
        "life_chapters": life_chapters_data,
        "rediscovery": rediscovery_data,
        "privacy_mirror": privacy_mirror_data,
        "markov_oracle": markov_oracle_data,
        "day_capsules": day_capsules_data,
        "vibe_decoder": vibe_decoder_data,
        "deep_analytics": deep_analytics_data,
        "cross_discovery": cross_discovery_data,
    }


if __name__ == "__main__":
    here = Path(__file__).resolve().parent.parent
    sample_cleaned_path = (
        here / "mockdata" / "02_data_analyzing_mock" / "case_08_time_2025_10_10_afternoon" / "cleaned_data.json"
    )
    if sample_cleaned_path.exists():
        cleaned = json.loads(sample_cleaned_path.read_text(encoding="utf-8"))
        res = analyze_cleaned_data(cleaned, allow_network=False)
        out_path = here / "analysis_result_draft.json"
        out_path.write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"Analyzed {res['total_plays']} plays ({res['total_listening_hours']} hours) -> {out_path}")
