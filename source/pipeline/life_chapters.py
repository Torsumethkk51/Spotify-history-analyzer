# -*- coding: utf-8 -*-
"""
pipeline/life_chapters.py — Core Algorithms for Personal Data Explorer (Privacy-First)

ประกอบด้วย 4 อัลกอริทึมหลักที่ทีมสามารถใช้อธิบายกรรมการได้ชัดเจน:
1. Sessionization (แบ่งเซสชันการฟังเพลงเมื่อมีช่องว่าง > 30 นาที)
2. Life Chapters Detection (ตัดบทชีวิตอัตโนมัติด้วย Jensen-Shannon Divergence Change-Point Detection)
3. Rediscovery & Burnout Engine (ค้นหาเพลงรักที่ถูกลืม และเพลงที่ฟังซ้ำหนักในช่วงสั้นๆ แล้วเลิกฟัง)
4. Privacy Mirror & Persona Analytics (วิเคราะห์ร่องรอยนาฬิกาชีวิต, ช่วงเวลาพักผ่อนโดยประมาณ, และ Shannon Entropy)
"""
from __future__ import annotations

import math
import urllib.parse
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from typing import Any


SESSION_GAP_SECONDS = 30 * 60  # 30 นาทีตามมาตรฐาน Music Information Retrieval (MIR)


def _parse_ts(ts_str: str) -> datetime | None:
    if not ts_str:
        return None
    try:
        return datetime.fromisoformat(str(ts_str).replace("Z", "+00:00"))
    except ValueError:
        return None


def _spotify_url(song: str, artist: str, uri: str = "") -> str:
    if uri and uri.startswith("spotify:track:"):
        track_id = uri.split(":")[-1].strip()
        if track_id:
            return f"https://open.spotify.com/track/{track_id}"
    q = urllib.parse.quote(f"{song} {artist}".strip())
    return f"https://open.spotify.com/search/{q}"


# ==============================================================================
# 1. SESSIONIZATION ALGORITHM
# ==============================================================================
def compute_sessions(records: list[dict[str, Any]], gap_seconds: int = SESSION_GAP_SECONDS) -> dict[str, Any]:
    """
    แบ่งประวัติการฟังออกเป็น Sessions โดยถ้าเวลาเริ่มเพลงถัดไปห่างจากเวลาจบเพลงก่อนหน้าเกิน 30 นาที
    จะนับเป็น Session ใหม่ทันที
    """
    parsed: list[tuple[datetime, int, dict[str, Any]]] = []
    for r in records:
        dt = _parse_ts(r.get("ts", ""))
        if dt is not None:
            parsed.append((dt, int(r.get("ms_played", 0) or 0), r))

    if not parsed:
        return {
            "total_sessions": 0,
            "avg_session_minutes": 0.0,
            "longest_session_minutes": 0.0,
            "avg_tracks_per_session": 0.0,
            "peak_session": None,
        }

    parsed.sort(key=lambda x: x[0])

    sessions: list[list[tuple[datetime, int, dict[str, Any]]]] = []
    current_session: list[tuple[datetime, int, dict[str, Any]]] = [parsed[0]]

    for i in range(1, len(parsed)):
        prev_dt, prev_ms, _ = parsed[i - 1]
        curr_dt, curr_ms, _ = parsed[i]
        prev_end = prev_dt + timedelta(milliseconds=max(0, prev_ms))
        gap = (curr_dt - prev_end).total_seconds()
        if gap > gap_seconds:
            sessions.append(current_session)
            current_session = [parsed[i]]
        else:
            current_session.append(parsed[i])
    sessions.append(current_session)

    session_durations_min: list[float] = []
    peak_info: dict[str, Any] | None = None
    max_ms = -1

    for sess in sessions:
        total_ms = sum(item[1] for item in sess)
        dur_min = total_ms / 60000.0
        session_durations_min.append(dur_min)
        if total_ms > max_ms:
            max_ms = total_ms
            artists = Counter(
                (item[2].get("master_metadata_album_artist_name") or "Unknown") for item in sess
            )
            top_art = artists.most_common(1)[0][0] if artists else "Unknown"
            peak_info = {
                "date": sess[0][0].strftime("%Y-%m-%d %H:%M"),
                "duration_minutes": round(dur_min, 1),
                "track_count": len(sess),
                "dominant_artist": top_art,
            }

    total_sess = len(sessions)
    avg_min = sum(session_durations_min) / total_sess if total_sess else 0.0
    longest_min = max(session_durations_min) if session_durations_min else 0.0
    avg_tracks = len(parsed) / total_sess if total_sess else 0.0

    return {
        "total_sessions": total_sess,
        "avg_session_minutes": round(avg_min, 1),
        "longest_session_minutes": round(longest_min, 1),
        "avg_tracks_per_session": round(avg_tracks, 1),
        "peak_session": peak_info,
    }


# ==============================================================================
# 2. JENSEN-SHANNON DIVERGENCE (JSD) & LIFE CHAPTERS DETECTION
# ==============================================================================
def jensen_shannon_divergence(dist_p: dict[str, float], dist_q: dict[str, float]) -> float:
    """
    คำนวณ Jensen-Shannon Divergence (JSD) ฐาน 2 ระหว่างการกระจายความน่าจะเป็นของศิลปิน 2 ช่วงเวลา
    ผลลัพธ์มีค่าระหว่าง [0.0, 1.0]:
      - 0.0 = พฤติกรรมการฟังศิลปินเหมือนเดิม 100%
      - 1.0 = เปลี่ยนกลุ่มศิลปินที่ฟังไปอย่างสิ้นเชิง (100% Taste Shift)
    """
    sum_p = sum(dist_p.values())
    sum_q = sum(dist_q.values())
    if sum_p <= 0 or sum_q <= 0:
        return 0.0

    keys = set(dist_p.keys()) | set(dist_q.keys())
    p = {k: dist_p.get(k, 0.0) / sum_p for k in keys}
    q = {k: dist_q.get(k, 0.0) / sum_q for k in keys}
    m = {k: 0.5 * (p[k] + q[k]) for k in keys}

    kl_pm = sum(p[k] * math.log2(p[k] / m[k]) for k in keys if p[k] > 0 and m[k] > 0)
    kl_qm = sum(q[k] * math.log2(q[k] / m[k]) for k in keys if q[k] > 0 and m[k] > 0)
    return max(0.0, min(1.0, 0.5 * (kl_pm + kl_qm)))


def detect_life_chapters(records: list[dict[str, Any]], max_chapters: int = 6) -> dict[str, Any]:
    """
    ตัดแบ่งประวัติการฟังออกเป็น 'Life Chapters' (บทของชีวิต) อัตโนมัติโดยผู้ใช้ไม่ต้องกำหนดวันเอง
    ขั้นตอน:
      1. แบ่งข้อมูลตามหน้าต่างเวลา (รายเดือน หรือรายสัปดาห์/วัน หากข้อมูลสั้น)
      2. คำนวณเวกเตอร์สัดส่วนเวลาฟังของศิลปินในแต่ละหน้าต่าง P_t
      3. คำนวณค่า Jensen-Shannon Divergence: D_JS(P_{t-1} || P_t)
      4. ตรวจจับ Change-Point เมื่อค่า D_JS สูงกว่าค่าเฉลี่ย (Adaptive Threshold)
    """
    parsed: list[tuple[datetime, dict[str, Any]]] = []
    for r in records:
        dt = _parse_ts(r.get("ts", ""))
        if dt is not None:
            parsed.append((dt, r))

    if not parsed:
        return {"granularity": "month", "threshold": 0.0, "timeline_points": [], "chapters": []}

    parsed.sort(key=lambda x: x[0])
    span_days = max(1, (parsed[-1][0] - parsed[0][0]).days)

    # เลือกขนาดหน้าต่างเวลาอัตโนมัติตามความกว้างของข้อมูลที่กรองมา
    if span_days >= 120:
        granularity = "month"
        bucket_fn = lambda dt: dt.strftime("%Y-%m")
    elif span_days >= 21:
        granularity = "week"
        bucket_fn = lambda dt: f"{dt.isocalendar()[0]}-W{dt.isocalendar()[1]:02d}"
    else:
        granularity = "day"
        bucket_fn = lambda dt: dt.strftime("%Y-%m-%d")

    buckets: dict[str, list[tuple[datetime, dict[str, Any]]]] = defaultdict(list)
    for dt, r in parsed:
        buckets[bucket_fn(dt)].append((dt, r))

    bucket_keys = sorted(buckets.keys())
    if not bucket_keys:
        return {"granularity": granularity, "threshold": 0.0, "timeline_points": [], "chapters": []}

    # สร้างการกระจายศิลปินในแต่ละ bucket
    bucket_dists: list[dict[str, float]] = []
    for bkey in bucket_keys:
        dist: dict[str, float] = defaultdict(float)
        for _, r in buckets[bkey]:
            art = r.get("master_metadata_album_artist_name") or "Unknown"
            dist[art] += float(r.get("ms_played", 0) or 0)
        bucket_dists.append(dict(dist))

    # คำนวณ JSD ระหว่างหน้าต่างเวลาติดกัน
    jsd_scores: list[float] = [0.0]
    for i in range(1, len(bucket_keys)):
        score = jensen_shannon_divergence(bucket_dists[i - 1], bucket_dists[i])
        jsd_scores.append(round(score, 4))

    non_zero_jsd = jsd_scores[1:]
    if non_zero_jsd:
        mean_jsd = sum(non_zero_jsd) / len(non_zero_jsd)
        variance = sum((x - mean_jsd) ** 2 for x in non_zero_jsd) / len(non_zero_jsd)
        std_jsd = math.sqrt(variance)
        threshold = round(max(0.30, min(0.72, mean_jsd + 0.35 * std_jsd)), 3)
    else:
        threshold = 0.40

    # คัดเลือกจุดเปลี่ยนบท (Change-points) โดยเว้นระยะห่างขั้นต่ำไม่ให้ซอยถี่เกินไป
    min_gap = 2 if len(bucket_keys) >= 8 else 1
    candidates = [
        (jsd_scores[i], i)
        for i in range(1, len(bucket_keys))
        if jsd_scores[i] >= threshold
    ]
    candidates.sort(reverse=True)

    selected_indices: list[int] = []
    for score, idx in candidates:
        if len(selected_indices) >= max_chapters - 1:
            break
        if all(abs(idx - s) >= min_gap for s in selected_indices):
            selected_indices.append(idx)

    # หากข้อมูลมีหลายช่วงแต่ JSD ใกล้เคียงกัน ให้แบ่งช่วงที่มีค่า JSD สูงสุดอย่างน้อย 2-3 บท
    if not selected_indices and len(bucket_keys) >= 4:
        top_peaks = sorted([(jsd_scores[i], i) for i in range(1, len(bucket_keys))], reverse=True)
        for score, idx in top_peaks:
            if len(selected_indices) >= min(3, max_chapters - 1):
                break
            if all(abs(idx - s) >= min_gap for s in selected_indices):
                selected_indices.append(idx)

    boundaries = [0] + sorted(selected_indices) + [len(bucket_keys)]

    timeline_points = []
    for i, bkey in enumerate(bucket_keys):
        b_recs = buckets[bkey]
        total_ms = sum(float(r.get("ms_played", 0) or 0) for _, r in b_recs)
        top_art = max(bucket_dists[i].items(), key=lambda kv: kv[1])[0] if bucket_dists[i] else "-"

        # คำนวณเพลงเด่นประจำ Node (Top 3 Songs of this timeline node)
        node_songs: dict[tuple[str, str], dict[str, Any]] = {}
        for _, r in b_recs:
            sn = r.get("master_metadata_track_name") or "Unknown Track"
            an = r.get("master_metadata_album_artist_name") or "Unknown Artist"
            al = r.get("master_metadata_album_album_name") or "-"
            uri = r.get("spotify_track_uri") or ""
            ms = int(r.get("ms_played", 0) or 0)
            sk = (sn, an)
            if sk not in node_songs:
                node_songs[sk] = {
                    "song_name": sn,
                    "artist_name": an,
                    "album_name": al,
                    "spotify_track_uri": uri,
                    "ms": 0,
                    "plays": 0,
                }
            node_songs[sk]["ms"] += ms
            node_songs[sk]["plays"] += 1

        ranked_node_songs = sorted(node_songs.values(), key=lambda x: (-x["ms"], -x["plays"], x["song_name"]))
        best_s = ranked_node_songs[0] if ranked_node_songs else {
            "song_name": "-", "artist_name": top_art, "album_name": "-", "spotify_track_uri": "", "ms": 0, "plays": 0
        }
        top_3_list = [
            {
                "song_name": item["song_name"],
                "artist_name": item["artist_name"],
                "album_name": item["album_name"],
                "plays": item["plays"],
                "hours": round(item["ms"] / 3_600_000.0, 2),
                "spotify_url": _spotify_url(item["song_name"], item["artist_name"], item["spotify_track_uri"]),
            }
            for item in ranked_node_songs[:3]
        ]

        timeline_points.append({
            "node_index": i,
            "period": bkey,
            "year": bkey[:4],
            "hours": round(total_ms / 3_600_000.0, 2),
            "plays": len(b_recs),
            "jsd_shift": jsd_scores[i],
            "is_change_point": i in selected_indices,
            "top_artist": top_art,
            "top_song": best_s["song_name"],
            "top_song_artist": best_s["artist_name"],
            "top_album": best_s["album_name"],
            "top_song_plays": best_s["plays"],
            "top_song_hours": round(best_s["ms"] / 3_600_000.0, 2),
            "spotify_url": _spotify_url(best_s["song_name"], best_s["artist_name"], best_s["spotify_track_uri"]),
            "top_3_songs": top_3_list,
            "chapter_number": 1,
            "chapter_title": "",
        })

    chapters: list[dict[str, Any]] = []
    for c_idx in range(len(boundaries) - 1):
        start_i, end_i = boundaries[c_idx], boundaries[c_idx + 1]
        slice_keys = bucket_keys[start_i:end_i]
        chap_records: list[tuple[datetime, dict[str, Any]]] = []
        for k in slice_keys:
            chap_records.extend(buckets[k])

        if not chap_records:
            continue

        total_ms = sum(int(r.get("ms_played", 0) or 0) for _, r in chap_records)
        total_hours = round(total_ms / 3_600_000.0, 2)

        art_ms: dict[str, int] = defaultdict(int)
        song_stats: dict[tuple[str, str], dict[str, Any]] = {}

        for _, r in chap_records:
            s_name = r.get("master_metadata_track_name") or "Unknown Track"
            a_name = r.get("master_metadata_album_artist_name") or "Unknown Artist"
            alb_name = r.get("master_metadata_album_album_name") or "-"
            uri = r.get("spotify_track_uri") or ""
            ms = int(r.get("ms_played", 0) or 0)

            art_ms[a_name] += ms
            s_key = (s_name, a_name)
            if s_key not in song_stats:
                song_stats[s_key] = {
                    "song_name": s_name,
                    "artist_name": a_name,
                    "album_name": alb_name,
                    "spotify_track_uri": uri,
                    "spotify_url": _spotify_url(s_name, a_name, uri),
                    "ms_played": 0,
                    "play_count": 0,
                }
            song_stats[s_key]["ms_played"] += ms
            song_stats[s_key]["play_count"] += 1
            if uri and not song_stats[s_key]["spotify_track_uri"]:
                song_stats[s_key]["spotify_track_uri"] = uri

        sorted_artists = sorted(art_ms.items(), key=lambda kv: (-kv[1], kv[0]))
        top_artists = [
            {
                "artist_name": a,
                "hours": round(ms / 3_600_000.0, 2),
                "share_pct": round((ms / total_ms) * 100.0, 1) if total_ms else 0.0,
            }
            for a, ms in sorted_artists[:3]
        ]

        sorted_songs = sorted(
            song_stats.values(),
            key=lambda x: (-x["ms_played"], -x["play_count"], x["song_name"]),
        )
        for s in sorted_songs:
            s["hours_played"] = round(s["ms_played"] / 3_600_000.0, 2)

        anthem = sorted_songs[0] if sorted_songs else None
        lead_artist = top_artists[0]["artist_name"] if top_artists else "Mixed Artists"
        second_artist = top_artists[1]["artist_name"] if len(top_artists) > 1 else None

        if second_artist and top_artists[0]["share_pct"] < 45.0:
            era_title = f"Chapter {c_idx + 1}: The {lead_artist} & {second_artist} Era"
        else:
            era_title = f"Chapter {c_idx + 1}: The {lead_artist} Obsession Era"

        start_dt = chap_records[0][0].strftime("%Y-%m-%d")
        end_dt = chap_records[-1][0].strftime("%Y-%m-%d")
        entry_shift = jsd_scores[start_i] if start_i < len(jsd_scores) else 0.0

        for pt_i in range(start_i, end_i):
            if 0 <= pt_i < len(timeline_points):
                timeline_points[pt_i]["chapter_number"] = c_idx + 1
                timeline_points[pt_i]["chapter_title"] = era_title

        chapters.append({
            "chapter_number": c_idx + 1,
            "title": era_title,
            "period_label": f"{slice_keys[0]} → {slice_keys[-1]}",
            "start_date": start_dt,
            "end_date": end_dt,
            "total_hours": total_hours,
            "play_count": len(chap_records),
            "entry_jsd_shift": round(entry_shift, 3),
            "entry_shift_pct": round(entry_shift * 100.0, 1),
            "top_artists": top_artists,
            "anthem_song": anthem,
            "playlist_tracks": sorted_songs[:25],
        })

    return {
        "granularity": granularity,
        "threshold": threshold,
        "timeline_points": timeline_points,
        "chapters": chapters,
    }


# ==============================================================================
# 3. REDISCOVERY ENGINE (FORGOTTEN GEMS & BURNOUT TRACKS)
# ==============================================================================
def compute_rediscovery(records: list[dict[str, Any]], top_k: int = 20) -> dict[str, Any]:
    """
    ค้นหา:
      1. Forgotten Gems (Time Capsule): เพลงที่เคยฟังหนักมากในอดีต แต่ห่างหายไปนาน
         Score = Peak_Month_Plays * ln(1 + Days_Dormant) * (1 + Total_Hours)
      2. Burnout Tracks: เพลงที่ถูกฟังซ้ำรัวๆ กระจุกตัวในเดือนเดียว (>= 65% ของการฟังทั้งหมด) แล้วเลิกฟังไป
    """
    parsed: list[tuple[datetime, dict[str, Any]]] = []
    for r in records:
        dt = _parse_ts(r.get("ts", ""))
        if dt is not None:
            parsed.append((dt, r))

    if not parsed:
        return {"forgotten_gems": [], "burnout_tracks": []}

    parsed.sort(key=lambda x: x[0])
    max_dt = parsed[-1][0]
    min_dt = parsed[0][0]
    total_span_days = max(1, (max_dt - min_dt).days)
    dormant_cutoff_days = max(14, int(total_span_days * 0.18))

    tracks: dict[tuple[str, str], dict[str, Any]] = {}
    for dt, r in parsed:
        s_name = r.get("master_metadata_track_name") or "Unknown Track"
        a_name = r.get("master_metadata_album_artist_name") or "Unknown Artist"
        alb_name = r.get("master_metadata_album_album_name") or "-"
        uri = r.get("spotify_track_uri") or ""
        ms = int(r.get("ms_played", 0) or 0)
        ym = dt.strftime("%Y-%m")

        key = (s_name, a_name)
        if key not in tracks:
            tracks[key] = {
                "song_name": s_name,
                "artist_name": a_name,
                "album_name": alb_name,
                "spotify_track_uri": uri,
                "first_dt": dt,
                "last_dt": dt,
                "total_ms": 0,
                "play_count": 0,
                "monthly_plays": Counter(),
            }
        info = tracks[key]
        if dt < info["first_dt"]:
            info["first_dt"] = dt
        if dt > info["last_dt"]:
            info["last_dt"] = dt
        info["total_ms"] += ms
        info["play_count"] += 1
        info["monthly_plays"][ym] += 1
        if uri and not info["spotify_track_uri"]:
            info["spotify_track_uri"] = uri

    forgotten_list: list[dict[str, Any]] = []
    burnout_list: list[dict[str, Any]] = []

    for (s_name, a_name), info in tracks.items():
        plays = info["play_count"]
        if plays < 3:
            continue

        days_dormant = max(0, (max_dt - info["last_dt"]).days)
        peak_month, peak_plays = info["monthly_plays"].most_common(1)[0]
        hours = round(info["total_ms"] / 3_600_000.0, 2)
        concentration = peak_plays / plays
        uri = info["spotify_track_uri"]
        sp_url = _spotify_url(s_name, a_name, uri)

        if days_dormant >= dormant_cutoff_days:
            gem_score = round(peak_plays * math.log1p(days_dormant) * (1.0 + 0.25 * hours), 2)
            forgotten_list.append({
                "song_name": s_name,
                "artist_name": a_name,
                "album_name": info["album_name"],
                "spotify_track_uri": uri,
                "spotify_url": sp_url,
                "play_count": plays,
                "hours_played": hours,
                "peak_month": peak_month,
                "peak_month_plays": peak_plays,
                "last_played_date": info["last_dt"].strftime("%Y-%m-%d"),
                "days_dormant": days_dormant,
                "gem_score": gem_score,
            })

        if plays >= 5 and concentration >= 0.60 and days_dormant >= max(7, dormant_cutoff_days // 2):
            burnout_score = round(peak_plays * concentration * math.log1p(days_dormant), 2)
            burnout_list.append({
                "song_name": s_name,
                "artist_name": a_name,
                "album_name": info["album_name"],
                "spotify_track_uri": uri,
                "spotify_url": sp_url,
                "play_count": plays,
                "hours_played": hours,
                "peak_month": peak_month,
                "peak_month_plays": peak_plays,
                "concentration_pct": round(concentration * 100.0, 1),
                "last_played_date": info["last_dt"].strftime("%Y-%m-%d"),
                "days_dormant": days_dormant,
                "burnout_score": burnout_score,
            })

    forgotten_list.sort(key=lambda x: (-x["gem_score"], -x["play_count"]))
    burnout_list.sort(key=lambda x: (-x["burnout_score"], -x["play_count"]))

    return {
        "forgotten_gems": forgotten_list[:top_k],
        "burnout_tracks": burnout_list[:top_k],
    }


# ==============================================================================
# 4. PRIVACY MIRROR & PERSONA CARD (PDPA / GDPR DATA AWARENESS)
# ==============================================================================
def compute_privacy_mirror(records: list[dict[str, Any]]) -> dict[str, Any]:
    """
    วิเคราะห์ว่า 'Timestamp และ Metadata การฟังเพลงเพียงอย่างเดียว เปิดเผยร่องรอยจังหวะชีวิตอะไรบ้าง'
    (โดยไม่ใช่การวินิจฉัยทางการแพทย์ แต่เป็นการสร้างความตระหนักรู้เรื่องสิทธิ์ข้อมูลส่วนบุคคล PDPA/GDPR)
    """
    parsed: list[tuple[datetime, dict[str, Any]]] = []
    for r in records:
        dt = _parse_ts(r.get("ts", ""))
        if dt is not None:
            parsed.append((dt, r))

    if not parsed:
        return {
            "chronotype_title": "Balanced Listener",
            "chronotype_desc": "Not enough timestamp data.",
            "estimated_quiet_window": "00:00 – 07:00",
            "late_night_pct": 0.0,
            "late_night_hours": 0.0,
            "explorer_score_pct": 50.0,
            "explorer_label": "Balanced Explorer",
            "weekend_shift_pct": 0.0,
            "primary_device": "Unknown",
            "hourly_distribution": [0.0] * 24,
            "inferences": [],
        }

    hourly_ms = [0.0] * 24
    weekday_ms = [0.0] * 24
    weekend_ms = [0.0] * 24
    artist_ms: dict[str, float] = defaultdict(float)
    platform_counts: Counter = Counter()
    daily_late_night: dict[str, float] = defaultdict(float)

    total_ms = 0.0
    late_night_ms = 0.0  # 00:00 - 04:59

    for dt, r in parsed:
        ms = float(r.get("ms_played", 0) or 0)
        h = dt.hour
        total_ms += ms
        hourly_ms[h] += ms
        if dt.weekday() >= 5:
            weekend_ms[h] += ms
        else:
            weekday_ms[h] += ms

        if 0 <= h < 5:
            late_night_ms += ms
            daily_late_night[dt.strftime("%Y-%m-%d")] += ms

        art = r.get("master_metadata_album_artist_name") or "Unknown"
        artist_ms[art] += ms
        plat = (r.get("platform") or "other").lower()
        platform_counts[plat] += 1

    # 1. หาช่วงเวลาเงียบที่สุด 7 ชั่วโมงติดต่อกัน (Estimated Quiet / Sleep Window)
    best_start_hour = 0
    min_window_ms = float("inf")
    for start_h in range(24):
        window_sum = sum(hourly_ms[(start_h + offset) % 24] for offset in range(7))
        if window_sum < min_window_ms:
            min_window_ms = window_sum
            best_start_hour = start_h
    end_hour = (best_start_hour + 7) % 24
    quiet_window = f"{best_start_hour:02d}:00 – {end_hour:02d}:00"

    # 2. คำนวณสัดส่วนการฟังช่วงดึก (00:00 - 04:59) และระบุ Chronotype
    late_night_pct = round((late_night_ms / total_ms) * 100.0, 1) if total_ms > 0 else 0.0
    late_night_hours = round(late_night_ms / 3_600_000.0, 1)

    night_share = sum(hourly_ms[h] for h in [22, 23, 0, 1, 2, 3, 4]) / total_ms if total_ms else 0.0
    morning_share = sum(hourly_ms[h] for h in range(5, 12)) / total_ms if total_ms else 0.0
    day_share = sum(hourly_ms[h] for h in range(12, 18)) / total_ms if total_ms else 0.0

    if night_share >= 0.32 or late_night_pct >= 12.0:
        chronotype_title = "🦉 Night-Owl Audio Pacer"
        chronotype_clean = "Night-Owl Audio Pacer"
        chronotype_desc = f"{round(night_share * 100, 1)}% of your listening happens between 22:00 and 05:00."
    elif morning_share >= 0.28:
        chronotype_title = "🌅 Early-Bird Rhythm Starter"
        chronotype_clean = "Early-Bird Rhythm Starter"
        chronotype_desc = f"{round(morning_share * 100, 1)}% of your listening powers your mornings (05:00–12:00)."
    elif day_share >= 0.38:
        chronotype_title = "☀️ Daytime Focus Listener"
        chronotype_clean = "Daytime Focus Listener"
        chronotype_desc = f"{round(day_share * 100, 1)}% of your listening is concentrated during daytime work/study hours."
    else:
        chronotype_title = "🌆 Evening Unwind Listener"
        chronotype_clean = "Evening Unwind Listener"
        chronotype_desc = "Your peak listening rhythm centers around evening relaxation hours (18:00–22:00)."

    # 3. คำนวณ Shannon Entropy ของศิลปิน (Explorer vs. Loyalist)
    n_artists = len(artist_ms)
    if n_artists > 1 and total_ms > 0:
        entropy = -sum(
            (ms / total_ms) * math.log2(ms / total_ms)
            for ms in artist_ms.values()
            if ms > 0
        )
        max_entropy = math.log2(n_artists)
        norm_entropy = (entropy / max_entropy) if max_entropy > 0 else 0.5
    else:
        norm_entropy = 0.5

    explorer_score_pct = round(norm_entropy * 100.0, 1)
    if explorer_score_pct >= 72.0:
        explorer_label = "🧭 Wide Sonic Explorer (High Diversity)"
        explorer_clean = "Wide Sonic Explorer (High Diversity)"
    elif explorer_score_pct <= 55.0:
        explorer_label = "🔁 Deep Artist Loyalist (Comfort-Loop Driven)"
        explorer_clean = "Deep Artist Loyalist (Comfort-Loop Driven)"
    else:
        explorer_label = "⚖️ Balanced Explorer & Loyalist"
        explorer_clean = "Balanced Explorer & Loyalist"

    # 4. ความต่างของจังหวะชีวิตวันธรรมดา vs วันหยุด (Weekday vs Weekend JSD)
    wk_dist = {str(h): weekday_ms[h] for h in range(24)}
    we_dist = {str(h): weekend_ms[h] for h in range(24)}
    weekend_shift_pct = round(jensen_shannon_divergence(wk_dist, we_dist) * 100.0, 1)

    primary_device = platform_counts.most_common(1)[0][0].upper() if platform_counts else "UNKNOWN"
    peak_hour = max(range(24), key=lambda h: hourly_ms[h])
    hourly_pct = [round((ms / total_ms) * 100.0, 2) if total_ms else 0.0 for ms in hourly_ms]

    # 5. คำนวณ 5 แกนสำหรับกราฟเรดาร์ (5-Axis Sonic DNA Radar 0..100)
    top_10_art_ms = sum(v for _, v in sorted(artist_ms.items(), key=lambda kv: -kv[1])[:10])
    loyalty_axis = round(min(100.0, max(15.0, (top_10_art_ms / total_ms) * 125.0)) if total_ms else 50.0, 1)
    diversity_axis = explorer_score_pct
    night_owl_axis = round(min(100.0, max(10.0, night_share * 220.0)), 1)
    routine_stability_axis = round(max(15.0, min(100.0, 100.0 - weekend_shift_pct * 1.4)), 1)
    avg_track_min = (total_ms / len(parsed)) / 60000.0 if parsed else 3.0
    endurance_axis = round(min(100.0, max(20.0, (avg_track_min / 4.2) * 85.0)), 1)

    radar_axes = {
        "Loyalty": loyalty_axis,
        "Diversity": diversity_axis,
        "Night Owl": night_owl_axis,
        "Routine Stability": routine_stability_axis,
        "Focus Endurance": endurance_axis,
    }

    peak_late_day = max(daily_late_night.items(), key=lambda kv: kv[1])[0] if daily_late_night else None

    inferences = [
        f"Estimated Daily Quiet Window: Lowest activity consistently falls between {quiet_window} (inferred sleep/offline period).",
        f"Peak Activity Timestamp: Your most active listening hour is {peak_hour:02d}:00–{(peak_hour + 1) % 24:02d}:00.",
        f"Late-Night Footprint: {late_night_hours} hours ({late_night_pct}%) were streamed between 00:00 and 05:00"
        + (f" (heaviest late-night session on {peak_late_day})." if peak_late_day else "."),
        f"Weekday vs. Weekend Routine Shift: {weekend_shift_pct}% schedule divergence between workdays and weekends.",
        f"Device & Behavioral Fingerprint: Primary platform is {primary_device} across {n_artists:,} distinct artists (Shannon diversity {explorer_score_pct}%).",
    ]

    return {
        "chronotype_title": chronotype_title,
        "chronotype_clean": chronotype_clean,
        "chronotype_desc": chronotype_desc,
        "estimated_quiet_window": quiet_window,
        "peak_hour_label": f"{peak_hour:02d}:00 – {(peak_hour + 1) % 24:02d}:00",
        "late_night_pct": late_night_pct,
        "late_night_hours": late_night_hours,
        "explorer_score_pct": explorer_score_pct,
        "explorer_label": explorer_label,
        "explorer_clean": explorer_clean,
        "weekend_shift_pct": weekend_shift_pct,
        "primary_device": primary_device,
        "distinct_artists": n_artists,
        "hourly_distribution": hourly_pct,
        "radar_axes": radar_axes,
        "inferences": inferences,
    }


# ==============================================================================
# 5. FIRST-ORDER MARKOV CHAIN NEXT-TRACK ORACLE (AI HABIT PREDICTOR)
# ==============================================================================
def compute_markov_oracle(records: list[dict[str, Any]], top_anchors: int = 30) -> dict[str, Any]:
    """
    สร้าง First-Order Markov Chain Transition Matrix P(S_{t+1} | S_t) ภายใน Session การฟังเพลงเดียวกัน
    เพื่อดูว่า 'เมื่อเพลง A จบลง สมองและนิสัยของคุณมักจะเปิดเพลงอะไรต่อโดยไม่รู้ตัว'
    """
    parsed: list[tuple[datetime, int, str, str]] = []
    for r in records:
        dt = _parse_ts(r.get("ts", ""))
        s_name = r.get("master_metadata_track_name")
        a_name = r.get("master_metadata_album_artist_name") or "Unknown"
        if dt is not None and s_name:
            parsed.append((dt, int(r.get("ms_played", 0) or 0), str(s_name), str(a_name)))

    if len(parsed) < 5:
        return {"anchors": [], "total_transitions": 0, "avg_top1_confidence_pct": 0.0}

    parsed.sort(key=lambda x: x[0])

    # นับ Transition ระหว่างเพลงที่เล่นต่อกันภายในช่องว่าง <= 30 นาที
    transitions: dict[tuple[str, str], Counter] = defaultdict(Counter)
    self_loops: Counter = Counter()
    total_trans = 0

    for i in range(len(parsed) - 1):
        dt1, ms1, s1, a1 = parsed[i]
        dt2, ms2, s2, a2 = parsed[i + 1]
        gap = (dt2 - (dt1 + timedelta(milliseconds=max(0, ms1)))).total_seconds()
        if gap > SESSION_GAP_SECONDS:
            continue
        k1 = (s1, a1)
        k2 = (s2, a2)
        if k1 == k2:
            self_loops[k1] += 1
        else:
            transitions[k1][k2] += 1
            total_trans += 1

    anchor_items: list[dict[str, Any]] = []
    for (s1, a1), next_counter in transitions.items():
        distinct_out_total = sum(next_counter.values())
        if distinct_out_total < 4:
            continue
        top_next = next_counter.most_common(4)
        best_next_key, best_cnt = top_next[0]
        conf_pct = round((best_cnt / distinct_out_total) * 100.0, 1)
        loop_cnt = self_loops.get((s1, a1), 0)

        predictions = [
            {
                "song_name": nk[0],
                "artist_name": nk[1],
                "count": cnt,
                "probability_pct": round((cnt / distinct_out_total) * 100.0, 1),
                "spotify_url": _spotify_url(nk[0], nk[1]),
            }
            for nk, cnt in top_next
        ]
        # จัดเรียงโดยให้น้ำหนักทั้งความมั่นใจ (Probability) และจำนวนครั้งที่เกิดจริง
        habit_strength = round(best_cnt * (1.0 + conf_pct / 50.0), 2)
        anchor_items.append({
            "song_name": s1,
            "artist_name": a1,
            "total_outgoing": distinct_out_total,
            "repeat_loop_count": loop_cnt,
            "top_next_song": best_next_key[0],
            "top_next_artist": best_next_key[1],
            "top_probability_pct": conf_pct,
            "habit_strength": habit_strength,
            "predictions": predictions,
        })

    anchor_items.sort(key=lambda x: (-x["habit_strength"], -x["total_outgoing"]))
    selected = anchor_items[:top_anchors]
    avg_conf = (
        round(sum(x["top_probability_pct"] for x in selected) / len(selected), 1)
        if selected
        else 0.0
    )

    return {
        "anchors": selected,
        "total_transitions": total_trans,
        "avg_top1_confidence_pct": avg_conf,
    }


# ==============================================================================
# 6. TIME-TRAVEL DAY REPLAY & MEMORY CAPSULES
# ==============================================================================
def compute_day_capsules(records: list[dict[str, Any]], max_days: int = 35) -> list[dict[str, Any]]:
    """
    สกัด 'วันที่น่าจดจำที่สุดในประวัติชีวิตการฟังเพลง' พร้อมไทม์ไลน์ 24 ชั่วโมงของวันนั้นจริงๆ
    เพื่อให้ผู้ใช้กดย้อนเวลากลับไปดูว่าวันนั้นตื่นมาฟังเพลงอะไรตอนกี่โมง และบันทึกความทรงจำส่วนตัวได้
    """
    by_day: dict[str, list[tuple[datetime, dict[str, Any]]]] = defaultdict(list)
    for r in records:
        dt = _parse_ts(r.get("ts", ""))
        if dt is not None:
            by_day[dt.strftime("%Y-%m-%d")].append((dt, r))

    if not by_day:
        return []

    day_summaries: list[dict[str, Any]] = []
    for day_str, items in by_day.items():
        items.sort(key=lambda x: x[0])
        total_ms = sum(int(r.get("ms_played", 0) or 0) for _, r in items)
        hours = round(total_ms / 3_600_000.0, 2)
        if hours < 0.3:
            continue

        hourly_mins = [0.0] * 24
        art_counter: Counter = Counter()
        song_counter: Counter = Counter()

        for dt, r in items:
            ms = int(r.get("ms_played", 0) or 0)
            hourly_mins[dt.hour] = round(hourly_mins[dt.hour] + ms / 60000.0, 1)
            s_name = r.get("master_metadata_track_name") or "Unknown"
            a_name = r.get("master_metadata_album_artist_name") or "Unknown"
            art_counter[a_name] += ms
            song_counter[(s_name, a_name)] += 1

        top_art = art_counter.most_common(1)[0][0] if art_counter else "-"
        (top_s, top_s_art), top_s_plays = song_counter.most_common(1)[0] if song_counter else (("-", "-"), 0)

        # สกัดไทม์ไลน์เพลงเด่นในวันนั้น (สูงสุด 15 ช่วงเวลา)
        step = max(1, len(items) // 14)
        events = []
        for dt, r in items[::step][:14]:
            s_name = r.get("master_metadata_track_name") or "Unknown"
            a_name = r.get("master_metadata_album_artist_name") or "Unknown"
            events.append({
                "time": dt.strftime("%H:%M"),
                "song_name": s_name,
                "artist_name": a_name,
                "minutes": round(int(r.get("ms_played", 0) or 0) / 60000.0, 1),
                "spotify_url": _spotify_url(s_name, a_name, r.get("spotify_track_uri") or ""),
            })

        weekday_name = items[0][0].strftime("%A")
        day_summaries.append({
            "date": day_str,
            "weekday": weekday_name,
            "total_hours": hours,
            "play_count": len(items),
            "first_play_time": items[0][0].strftime("%H:%M"),
            "last_play_time": items[-1][0].strftime("%H:%M"),
            "dominant_artist": top_art,
            "top_song": top_s,
            "top_song_artist": top_s_art,
            "top_song_plays": top_s_plays,
            "hourly_minutes": hourly_mins,
            "events": events,
        })

    # คัดทั้งวันที่ฟังเยอะที่สุด + กระจายหลายๆ ปีเพื่อให้ย้อนเวลาได้ครบทุกช่วงชีวิต
    day_summaries.sort(key=lambda x: (-x["total_hours"], -x["play_count"]))
    top_heavy = day_summaries[: max_days]
    top_heavy.sort(key=lambda x: x["date"], reverse=True)
    return top_heavy


# ==============================================================================
# 7. VIBE DECODER (WHAT YOUR MUSIC SAYS ABOUT YOUR MOODS & EMOTIONAL ZONES)
# ==============================================================================
def compute_vibe_decoder(records: list[dict[str, Any]]) -> dict[str, Any]:
    """
    วิเคราะห์ว่า 'ในแต่ละช่วงเวลาของวัน เพลงที่คุณเปิดสะท้อนอารมณ์และความต้องการอะไรของตัวคุณ':
      1. 🌧️ Late-Night Comfort & Melancholy (22:00 – 04:59): เพลงฮีลใจ/อารมณ์ลึกซึ้งยามดึก
      2. ⚡ Morning & Commute Energy Boost (06:00 – 11:59): เพลงปลุกพลัง/จังหวะสนุกช่วงเช้า
      3. 🧠 Deep Focus & Afternoon Flow (12:00 – 17:59): เพลงฟังต่อเนื่องยาวๆ ช่วงเรียน/ทำงาน
      4. 🌆 Evening Unwind & Feel-Good (18:00 – 21:59): เพลงผ่อนคลายหลังเลิกเรียน/เลิกงาน
      5. 🔁 Emotional Comfort Loops: วันที่คุณเปิดเพลงเดิมซ้ำๆ ติดต่อกันหนักที่สุดเพื่อพึ่งพิงทางใจ
    """
    parsed: list[tuple[datetime, dict[str, Any]]] = []
    for r in records:
        dt = _parse_ts(r.get("ts", ""))
        if dt is not None:
            parsed.append((dt, r))

    if not parsed:
        return {"zones": [], "comfort_loops": [], "hourly_energy_curve": [0.0] * 24, "hourly_emotion_curve": [0.0] * 24}

    zone_defs = [
        ("night_emotion", "🌙 Late-Night Emotion & Comfort", "22:00 – 04:59",
         "When the world is quiet — songs you lean on for deep emotion, nostalgia, or late-night healing",
         "#A855F7", {22, 23, 0, 1, 2, 3, 4}),
        ("morning_energy", "⚡ Morning Energy & Momentum", "05:00 – 11:59",
         "Your morning spark — upbeat tracks that wake up your brain and power your commute",
         "#FBBF24", {5, 6, 7, 8, 9, 10, 11}),
        ("day_focus", "🧠 Afternoon Deep Focus & Flow", "12:00 – 17:59",
         "Your concentration soundtrack — songs that keep you in the zone during study or work",
         "#38BDF8", {12, 13, 14, 15, 16, 17}),
        ("evening_unwind", "🌆 Evening Unwind & Release", "18:00 – 21:59",
         "Your decompression ritual — tracks that shift your mood from daily stress to relaxation",
         "#F472B6", {18, 19, 20, 21}),
    ]

    zone_buckets: dict[str, dict[tuple[str, str], dict[str, Any]]] = {z[0]: {} for z in zone_defs}
    zone_total_ms: dict[str, int] = {z[0]: 0 for z in zone_defs}

    # นับการเปิดเพลงเดิมซ้ำในวันเดียวกัน (Emotional Comfort Loop)
    daily_song_counts: dict[tuple[str, str, str], int] = Counter()
    song_uris: dict[tuple[str, str], str] = {}
    hourly_ms = [0.0] * 24

    for dt, r in parsed:
        h = dt.hour
        ms = int(r.get("ms_played", 0) or 0)
        s_name = r.get("master_metadata_track_name") or "Unknown"
        a_name = r.get("master_metadata_album_artist_name") or "Unknown"
        uri = r.get("spotify_track_uri") or ""
        hourly_ms[h] += ms

        if uri and (s_name, a_name) not in song_uris:
            song_uris[(s_name, a_name)] = uri

        day_str = dt.strftime("%Y-%m-%d")
        daily_song_counts[(day_str, s_name, a_name)] += 1

        for z_key, _, _, _, _, hours_set in zone_defs:
            if h in hours_set:
                zone_total_ms[z_key] += ms
                b = zone_buckets[z_key]
                sk = (s_name, a_name)
                if sk not in b:
                    b[sk] = {"song_name": s_name, "artist_name": a_name, "spotify_track_uri": uri, "ms": 0, "plays": 0}
                elif uri and not b[sk]["spotify_track_uri"]:
                    b[sk]["spotify_track_uri"] = uri
                b[sk]["ms"] += ms
                b[sk]["plays"] += 1
                break

    total_all_ms = max(1, sum(zone_total_ms.values()))
    zones_out = []
    for z_key, z_title, z_hours_lbl, z_desc, z_color, _ in zone_defs:
        z_ms = zone_total_ms[z_key]
        ranked = sorted(zone_buckets[z_key].values(), key=lambda x: (-x["ms"], -x["plays"]))
        top_tracks = [
            {
                "song_name": item["song_name"],
                "artist_name": item["artist_name"],
                "plays": item["plays"],
                "hours": round(item["ms"] / 3_600_000.0, 2),
                "spotify_track_uri": item["spotify_track_uri"],
                "spotify_url": _spotify_url(item["song_name"], item["artist_name"], item["spotify_track_uri"]),
            }
            for item in ranked[:5]
        ]
        zones_out.append({
            "zone_id": z_key,
            "title": z_title,
            "time_window": z_hours_lbl,
            "description": z_desc,
            "color": z_color,
            "hours": round(z_ms / 3_600_000.0, 1),
            "share_pct": round((z_ms / total_all_ms) * 100.0, 1),
            "signature_song": top_tracks[0] if top_tracks else None,
            "top_tracks": top_tracks,
        })

    # สกัด Top 6 วันที่มีการฟังเพลงเดิมซ้ำหนักที่สุด (Single-Day Comfort Loop)
    comfort_loops = []
    seen_loop_songs = set()
    for (day_str, s_name, a_name), cnt in sorted(daily_song_counts.items(), key=lambda kv: -kv[1]):
        if cnt < 4:
            break
        if (s_name, a_name) in seen_loop_songs:
            continue
        seen_loop_songs.add((s_name, a_name))
        uri = song_uris.get((s_name, a_name), "")
        comfort_loops.append({
            "date": day_str,
            "song_name": s_name,
            "artist_name": a_name,
            "repeats_in_one_day": cnt,
            "spotify_track_uri": uri,
            "spotify_url": _spotify_url(s_name, a_name, uri),
        })
        if len(comfort_loops) >= 6:
            break

    max_h = max(hourly_ms) if any(hourly_ms) else 1.0
    hourly_norm = [round((v / max_h) * 100.0, 1) for v in hourly_ms]

    return {
        "zones": zones_out,
        "comfort_loops": comfort_loops,
        "hourly_intensity": hourly_norm,
    }

