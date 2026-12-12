# -*- coding: utf-8 -*-
"""
pipeline/deep_analytics.py — Seesong "Deep Lab" (4 Engineering-Grade Deep Analysis Features)

These 4 analyses go far beyond basic play-counting or LLM text summarization:
  [FEATURE 1] Audio Signal DSP × Listening Behavior
      - Real FFT / Spectral Centroid / RMS Energy / Onset-Autocorrelation BPM on actual audio waveforms.
  [FEATURE 2] Attention Span & Listening Fatigue Analysis
      - 30-minute Session Segmentation, Position-by-Position Fatigue Curve (Song #1 -> #15),
        and Restless Skip-Search Burst detection.
  [FEATURE 3] Taste Evolution & Bridge Artist Detection
      - Monthly Taste Diversity (Normalized Shannon Entropy) & Cross-Chapter Bridge Artists
        who carried the listener from one musical era to the next.
  [FEATURE 4] Routine Anomaly & Outlier Night Detector
      - Weekday vs Weekend Circadian Baseline + Z-Score Outlier Night detection.
"""
from __future__ import annotations

import math
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np

from pipeline.life_chapters import _parse_ts, _spotify_url


# ==============================================================================
# [FEATURE 1] REAL AUDIO SIGNAL DSP (FFT / RMS / SPECTRAL CENTROID / BPM)
# ==============================================================================
def analyze_audio_waveform_dsp(samples: np.ndarray, sr: int) -> dict[str, Any]:
    """
    Analyze a real decoded PCM audio waveform using NumPy DSP:
      - Estimated BPM via onset-envelope autocorrelation (65–185 BPM range)
      - RMS Energy (normalized 0–100)
      - Spectral Brightness via FFT Spectral Centroid (normalized 0–100)
      - 24-band EQ Spectrum snapshot for UI visualization
    """
    if samples is None or len(samples) < sr:
        return {
            "bpm": 0.0,
            "energy_pct": 0.0,
            "brightness_pct": 0.0,
            "vibe_label": "Unknown",
            "eq_bands": [10.0] * 20,
        }

    mono = samples.mean(axis=1).astype(np.float32) if samples.ndim > 1 else samples.astype(np.float32)
    # Normalize int16 scale -> [-1, 1]
    peak = float(np.max(np.abs(mono))) or 1.0
    if peak > 1.5:
        mono = mono / 32768.0
    mono = np.clip(mono, -1.0, 1.0)

    # 1. RMS Energy (0–100)
    rms = float(np.sqrt(np.mean(mono ** 2)))
    energy_pct = round(min(100.0, max(5.0, (rms / 0.28) * 100.0)), 1)

    # 2. Spectral Centroid (Brightness) & 20-band EQ via windowed rFFT
    n_fft = 4096
    hop_fft = 2048
    n_frames = max(1, min(40, (len(mono) - n_fft) // hop_fft))
    freqs = np.fft.rfftfreq(n_fft, d=1.0 / float(sr))
    window = np.hanning(n_fft).astype(np.float32)

    centroids: list[float] = []
    mag_accum = np.zeros(len(freqs), dtype=np.float64)
    for fi in range(n_frames):
        seg = mono[fi * hop_fft : fi * hop_fft + n_fft]
        if len(seg) < n_fft:
            break
        mag = np.abs(np.fft.rfft(seg * window))
        mag_accum += mag
        s_mag = float(np.sum(mag))
        if s_mag > 1e-6:
            centroids.append(float(np.sum(freqs * mag) / s_mag))

    avg_centroid_hz = float(np.mean(centroids)) if centroids else 1800.0
    # Typical music spectral centroid ranges ~800 Hz (warm/chill) to ~4200 Hz (bright/energetic)
    brightness_pct = round(min(100.0, max(5.0, ((avg_centroid_hz - 700.0) / 3400.0) * 100.0)), 1)

    # Log-spaced 20-band EQ snapshot
    avg_mag = mag_accum / max(1, n_frames)
    edges = np.geomspace(60.0, min(14000.0, sr / 2.0 - 1.0), 21)
    eq_raw = []
    for b_i in range(20):
        mask = (freqs >= edges[b_i]) & (freqs < edges[b_i + 1])
        eq_raw.append(float(np.mean(avg_mag[mask])) if np.any(mask) else 0.0)
    max_eq = max(eq_raw) if any(eq_raw) else 1.0
    eq_bands = [round(min(100.0, max(8.0, (v / max_eq) * 100.0)), 1) for v in eq_raw]

    # 3. Estimated BPM & Onset Density (Beat Punch) via Onset-Strength Envelope
    hop_env = max(1, int(sr * 0.02))  # 50 Hz envelope frame rate
    n_env = len(mono) // hop_env
    onset_density_pct = 50.0
    if n_env > 120:
        frames_sq = mono[: n_env * hop_env].reshape(n_env, hop_env) ** 2
        env = np.sqrt(np.mean(frames_sq, axis=1))
        onset = np.maximum(0.0, np.diff(env))
        # Onset punch density: how frequently strong percussive beats hit
        thresh = float(np.mean(onset) + 0.8 * np.std(onset))
        peaks_per_sec = float(np.sum(onset > thresh)) / max(1.0, len(onset) / 50.0)
        onset_density_pct = round(min(100.0, max(5.0, (peaks_per_sec / 6.5) * 100.0)), 1)

        onset_zm = onset - float(np.mean(onset))
        ac = np.correlate(onset_zm, onset_zm, mode="full")[len(onset_zm) - 1 :]
        env_sr = float(sr) / float(hop_env)
        min_lag = max(1, int(env_sr * 60.0 / 185.0))
        max_lag = min(len(ac) - 1, int(env_sr * 60.0 / 68.0))
        if max_lag > min_lag:
            best_lag = min_lag + int(np.argmax(ac[min_lag:max_lag]))
            bpm = round(60.0 * env_sr / float(best_lag), 1)
        else:
            bpm = 118.0
    else:
        bpm = 115.0

    # 4. Unified Fourier Intensity Index (0–100) so Chill / Groove / Active NEVER mix up!
    # Combines physical RMS energy (40%) + FFT spectral brightness (30%) + percussive onset punch (30%)
    fourier_intensity = round(
        0.40 * energy_pct + 0.30 * brightness_pct + 0.30 * onset_density_pct, 1
    )

    if fourier_intensity < 54.0:
        vibe_band = "slow"
        vibe_label = "Chill & Mellow"
    elif fourier_intensity < 72.0:
        vibe_band = "groove"
        vibe_label = "Smooth Groove"
    else:
        vibe_band = "high"
        vibe_label = "Active & Energetic"

    return {
        "bpm": bpm,
        "energy_pct": energy_pct,
        "brightness_pct": brightness_pct,
        "onset_density_pct": onset_density_pct,
        "fourier_intensity": fourier_intensity,
        "vibe_band": vibe_band,
        "centroid_hz": round(avg_centroid_hz, 0),
        "vibe_label": vibe_label,
        "eq_bands": eq_bands,
    }


def fourier_cosine_similarity(spec_a: list[float], spec_b: list[float]) -> float:
    """Compute cosine similarity (0–100%) between two 20-band Fourier spectral profiles."""
    if not spec_a or not spec_b or len(spec_a) != len(spec_b):
        return 75.0
    a = np.array(spec_a, dtype=np.float32)
    b = np.array(spec_b, dtype=np.float32)
    denom = float(np.linalg.norm(a) * np.linalg.norm(b))
    if denom < 1e-6:
        return 75.0
    cos = float(np.dot(a, b) / denom)
    return round(max(0.0, min(100.0, cos * 100.0)), 1)


def analyze_audio_file_dsp(audio_path: str) -> dict[str, Any] | None:
    """Decode an audio file via pygame/ffmpeg (reusing media_service) and compute DSP features."""
    try:
        import pygame
        from services.media_service import _ensure_wav

        if not pygame.mixer.get_init():
            pygame.mixer.init(frequency=44100, size=-16, channels=2)
        sr = pygame.mixer.get_init()[0]
        for cand in (audio_path, _ensure_wav(audio_path)):
            if not cand or not Path(cand).exists():
                continue
            try:
                snd = pygame.mixer.Sound(cand)
                arr = pygame.sndarray.array(snd)
                return analyze_audio_waveform_dsp(arr, sr)
            except Exception:
                continue
    except Exception:
        pass
    return None


# ==============================================================================
# [FEATURE 2] ATTENTION SPAN & LISTENING FATIGUE ANALYSIS
# ==============================================================================
def compute_attention_fatigue(records: list[dict[str, Any]], gap_minutes: int = 30) -> dict[str, Any]:
    """
    Segments listening history into continuous sessions (gap >= 30 mins = new session),
    then measures:
      1. Position-by-Position Fatigue Curve (Track #1 .. #12 inside a session):
         avg listening duration (minutes) and full-listen rate (>= 2.5 mins).
      2. Restless Skip-Search Bursts: moments where listener rapidly cycled through
         short/aborted plays (< 90s) consecutively looking for the right song.
      3. Sweet-Spot Focus Window & Fatigue Drop-off Point.
    """
    parsed: list[tuple[datetime, dict[str, Any]]] = []
    for r in records:
        dt = _parse_ts(r.get("ts", ""))
        if dt is not None:
            parsed.append((dt, r))

    if not parsed:
        return {
            "total_sessions": 0,
            "avg_session_tracks": 0.0,
            "avg_session_mins": 0.0,
            "fatigue_curve": [],
            "early_avg_mins": 0.0,
            "late_avg_mins": 0.0,
            "fatigue_delta_pct": 0.0,
            "fatigue_verdict": "Not enough data",
            "restless_bursts_count": 0,
            "top_restless_days": [],
        }

    parsed.sort(key=lambda x: x[0])

    sessions: list[list[tuple[datetime, dict[str, Any]]]] = []
    cur: list[tuple[datetime, dict[str, Any]]] = [parsed[0]]
    gap_sec = gap_minutes * 60

    for dt, r in parsed[1:]:
        prev_dt, prev_r = cur[-1]
        prev_dur_s = (int(prev_r.get("ms_played", 0) or 0)) / 1000.0
        idle_s = (dt - prev_dt).total_seconds() - prev_dur_s
        if idle_s > gap_sec:
            sessions.append(cur)
            cur = [(dt, r)]
        else:
            cur.append((dt, r))
    if cur:
        sessions.append(cur)

    # Track #1 .. #12 metrics across sessions with >= 3 tracks
    pos_ms: dict[int, list[float]] = defaultdict(list)
    pos_full: dict[int, list[int]] = defaultdict(list)
    restless_day_counts: Counter = Counter()
    total_bursts = 0

    for sess in sessions:
        # Detect Restless Skip-Search Bursts (3+ consecutive short plays < 95s)
        short_run = 0
        for dt, r in sess:
            ms = int(r.get("ms_played", 0) or 0)
            if ms < 95_000:
                short_run += 1
            else:
                if short_run >= 3:
                    total_bursts += 1
                    restless_day_counts[dt.strftime("%Y-%m-%d")] += 1
                short_run = 0
        if short_run >= 3:
            total_bursts += 1
            restless_day_counts[sess[-1][0].strftime("%Y-%m-%d")] += 1

        if len(sess) < 3:
            continue
        for idx, (_dt, r) in enumerate(sess[:12], start=1):
            ms = int(r.get("ms_played", 0) or 0)
            pos_ms[idx].append(ms / 60_000.0)
            pos_full[idx].append(1 if ms >= 150_000 else 0)

    fatigue_curve = []
    for pos in range(1, 13):
        vals = pos_ms.get(pos) or []
        if not vals:
            continue
        fulls = pos_full.get(pos) or []
        fatigue_curve.append({
            "position": pos,
            "avg_mins": round(sum(vals) / len(vals), 2),
            "full_listen_pct": round((sum(fulls) / max(1, len(fulls))) * 100.0, 1),
            "sample_count": len(vals),
        })

    early_vals = [pt["full_listen_pct"] for pt in fatigue_curve[:3]]
    late_vals = [pt["full_listen_pct"] for pt in fatigue_curve[6:12]]
    early_pct = round(sum(early_vals) / len(early_vals), 1) if early_vals else 0.0
    late_pct = round(sum(late_vals) / len(late_vals), 1) if late_vals else early_pct
    delta_pct = round(late_pct - early_pct, 1)

    if delta_pct >= 3.0:
        verdict = "Deep Immersion Builder — You settle into flow and finish MORE songs as a session goes on!"
    elif delta_pct <= -4.0:
        verdict = "Fast-Fatigue Listener — Your attention drops after ~6 tracks and you start skipping earlier."
    else:
        verdict = "Steady Focus Listener — Your completion rate stays remarkably consistent throughout sessions."

    avg_tracks = round(sum(len(s) for s in sessions) / max(1, len(sessions)), 1)
    avg_mins = round(
        sum(sum(int(r.get("ms_played", 0) or 0) for _, r in s) for s in sessions)
        / max(1, len(sessions))
        / 60_000.0,
        1,
    )

    return {
        "total_sessions": len(sessions),
        "avg_session_tracks": avg_tracks,
        "avg_session_mins": avg_mins,
        "fatigue_curve": fatigue_curve,
        "early_full_pct": early_pct,
        "late_full_pct": late_pct,
        "fatigue_delta_pct": delta_pct,
        "fatigue_verdict": verdict,
        "restless_bursts_count": total_bursts,
        "top_restless_days": [
            {"date": d, "bursts": c} for d, c in restless_day_counts.most_common(4)
        ],
    }


# ==============================================================================
# [FEATURE 3] TASTE EVOLUTION ENTROPY & BRIDGE ARTIST DETECTION
# ==============================================================================
def compute_taste_evolution(
    records: list[dict[str, Any]],
    chapters_data: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """
    1. Monthly Taste Entropy (0–100%):
       Normalized Shannon Entropy of artist listening time per month.
       Low % = Obsessed with 1–2 artists; High % = Wide musical exploration.
    2. Bridge Artists:
       Artists who stayed in your rotation across the boundary of two consecutive Life Chapters
       (present in the tail of Chapter k AND the head of Chapter k+1), acting as the musical
       bridge between two eras of your life.
    """
    monthly_artists: dict[str, Counter] = defaultdict(Counter)
    for r in records:
        dt = _parse_ts(r.get("ts", ""))
        if dt is None:
            continue
        ym = dt.strftime("%Y-%m")
        art = r.get("master_metadata_album_artist_name") or "Unknown"
        ms = int(r.get("ms_played", 0) or 0)
        monthly_artists[ym][art] += ms

    monthly_entropy = []
    for ym in sorted(monthly_artists.keys()):
        counts = monthly_artists[ym]
        total = sum(counts.values())
        n_art = len(counts)
        if total <= 0 or n_art <= 1:
            norm_h = 0.0
        else:
            h = -sum((v / total) * math.log2(v / total) for v in counts.values() if v > 0)
            norm_h = round(min(100.0, (h / math.log2(n_art)) * 100.0), 1)
        top_a = counts.most_common(1)[0][0] if counts else "-"
        monthly_entropy.append({
            "period": ym,
            "entropy_pct": norm_h,
            "unique_artists": n_art,
            "top_artist": top_a,
        })

    most_diverse = max(monthly_entropy, key=lambda x: x["entropy_pct"]) if monthly_entropy else None
    most_obsessed = min(monthly_entropy, key=lambda x: x["entropy_pct"]) if monthly_entropy else None

    # Bridge Artists across Life Chapters
    chapters = (chapters_data or {}).get("chapters") or []
    bridge_artists = []
    if len(chapters) >= 2:
        for idx in range(len(chapters) - 1):
            c1 = chapters[idx]
            c2 = chapters[idx + 1]
            c1_tracks = c1.get("playlist_tracks") or []
            c2_tracks = c2.get("playlist_tracks") or []
            a1 = Counter()
            for t in c1_tracks:
                a1[t.get("artist_name", "")] += int(t.get("play_count", 0) or 0)
            a2 = Counter()
            for t in c2_tracks:
                a2[t.get("artist_name", "")] += int(t.get("play_count", 0) or 0)
            shared = set(a1.keys()) & set(a2.keys())
            shared.discard("")
            if shared:
                best_bridge = max(shared, key=lambda a: min(a1[a], a2[a]) * 2 + a1[a] + a2[a])
                bridge_artists.append({
                    "from_era": f"Era {c1['chapter_number']}",
                    "to_era": f"Era {c2['chapter_number']}",
                    "from_title": c1.get("title", ""),
                    "to_title": c2.get("title", ""),
                    "bridge_artist": best_bridge,
                    "plays_before": a1[best_bridge],
                    "plays_after": a2[best_bridge],
                })

    return {
        "monthly_entropy": monthly_entropy,
        "most_diverse_month": most_diverse,
        "most_obsessed_month": most_obsessed,
        "bridge_artists": bridge_artists,
    }


# ==============================================================================
# [FEATURE 4] ROUTINE ANOMALY & OUTLIER NIGHT DETECTOR (Z-SCORE)
# ==============================================================================
def compute_routine_anomalies(records: list[dict[str, Any]], top_k: int = 5) -> dict[str, Any]:
    """
    Computes your personal Circadian Baseline (Weekday vs Weekend hourly profile),
    then uses Z-Score statistical anomaly detection to flag 'Outlier Nights' —
    dates when your late-night (00:00–04:59) or total listening deviated drastically
    from your own normal life rhythm.
    """
    weekday_h = [0.0] * 24
    weekend_h = [0.0] * 24
    weekday_days: set[str] = set()
    weekend_days: set[str] = set()

    daily_total_mins: dict[str, float] = defaultdict(float)
    daily_night_mins: dict[str, float] = defaultdict(float)
    daily_songs: dict[str, Counter] = defaultdict(Counter)
    daily_song_meta: dict[tuple[str, str], tuple[str, str]] = {}

    for r in records:
        dt = _parse_ts(r.get("ts", ""))
        if dt is None:
            continue
        mins = (int(r.get("ms_played", 0) or 0)) / 60_000.0
        ymd = dt.strftime("%Y-%m-%d")
        h = dt.hour

        if dt.weekday() < 5:
            weekday_h[h] += mins
            weekday_days.add(ymd)
        else:
            weekend_h[h] += mins
            weekend_days.add(ymd)

        daily_total_mins[ymd] += mins
        if h in {0, 1, 2, 3, 4}:
            daily_night_mins[ymd] += mins
        s_name = r.get("master_metadata_track_name") or "Unknown"
        a_name = r.get("master_metadata_album_artist_name") or "Unknown"
        uri = r.get("spotify_track_uri") or ""
        daily_songs[ymd][(s_name, a_name)] += 1
        if uri and (s_name, a_name) not in daily_song_meta:
            daily_song_meta[(s_name, a_name)] = (uri, _spotify_url(s_name, a_name, uri))

    n_wd = max(1, len(weekday_days))
    n_we = max(1, len(weekend_days))
    weekday_avg_h = [round(v / n_wd, 2) for v in weekday_h]
    weekend_avg_h = [round(v / n_we, 2) for v in weekend_h]

    # Z-Score on Late-Night Minutes (00:00–04:59) across all active days
    all_days = list(daily_total_mins.keys())
    night_vals = [daily_night_mins.get(d, 0.0) for d in all_days]
    mean_n = sum(night_vals) / max(1, len(night_vals))
    var_n = sum((v - mean_n) ** 2 for v in night_vals) / max(1, len(night_vals))
    std_n = math.sqrt(var_n) if var_n > 0 else 1.0

    # Fallback to Total Daily Minutes Z-Score if user almost never listens after midnight
    total_vals = [daily_total_mins.get(d, 0.0) for d in all_days]
    mean_t = sum(total_vals) / max(1, len(total_vals))
    var_t = sum((v - mean_t) ** 2 for v in total_vals) / max(1, len(total_vals))
    std_t = math.sqrt(var_t) if var_t > 0 else 1.0

    anomalies = []
    for d in all_days:
        nm = daily_night_mins.get(d, 0.0)
        tm = daily_total_mins.get(d, 0.0)
        z_night = (nm - mean_n) / std_n if nm >= 20.0 else 0.0
        z_total = (tm - mean_t) / std_t
        if z_night >= 1.8:
            kind = "🌙 Late-Night Outlier"
            z_score = round(z_night, 2)
            metric_lbl = f"{nm:.0f} mins after midnight (Normal avg: {mean_n:.0f}m)"
        elif z_total >= 2.0:
            kind = "🔥 Marathon Spike Day"
            z_score = round(z_total, 2)
            metric_lbl = f"{tm / 60.0:.1f} hrs total (Normal avg: {mean_t / 60.0:.1f}h)"
        else:
            continue

        top_pair, top_plays = daily_songs[d].most_common(1)[0]
        uri, sp_url = daily_song_meta.get(top_pair, ("", _spotify_url(top_pair[0], top_pair[1])))
        anomalies.append({
            "date": d,
            "kind": kind,
            "z_score": z_score,
            "night_mins": round(nm, 1),
            "total_hours": round(tm / 60.0, 2),
            "metric_label": metric_lbl,
            "top_song": top_pair[0],
            "top_artist": top_pair[1],
            "top_plays": top_plays,
            "spotify_track_uri": uri,
            "spotify_url": sp_url,
        })

    anomalies.sort(key=lambda x: (-x["z_score"], -x["night_mins"]))

    return {
        "weekday_avg_hourly_mins": weekday_avg_h,
        "weekend_avg_hourly_mins": weekend_avg_h,
        "normal_night_avg_mins": round(mean_n, 1),
        "normal_daily_avg_hours": round(mean_t / 60.0, 2),
        "outlier_nights": anomalies[:top_k],
    }


def compute_all_deep_analytics(
    records: list[dict[str, Any]],
    chapters_data: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Bundle all Deep Lab offline statistical engines (Features 2, 3, 4; Feature 1 DSP runs live on audio)."""
    return {
        "attention_fatigue": compute_attention_fatigue(records),
        "taste_evolution": compute_taste_evolution(records, chapters_data=chapters_data),
        "routine_anomalies": compute_routine_anomalies(records),
    }


TEMPO_BANDS = {
    "slow": ("Chill & Mellow", 0.0, 54.0),
    "groove": ("Smooth Groove", 54.0, 72.0),
    "high": ("Active & Energetic", 72.0, 101.0),
}

# Curated cross-artist discovery pools grouped by sonic lineage (used to find OTHER artists you haven't heard!)
_SIMILAR_ARTIST_CLUSTERS: dict[str, list[str]] = {
    "jpop": [
        "Vaundy", "Fujii Kaze", "Official HIGE DANdism", "Mrs. GREEN APPLE",
        "Yorushika", "Aimer", "Kenshi Yonezu", "Eve", "Ado", "King Gnu",
        "YOASOBI", "ZUTOMAYO", "imase", "Tatsuya Kitani", "Creepy Nuts",
        "RADWIMPS", "BUMP OF CHICKEN", "milet", "yama", "KANA-BOON",
    ],
    "thai": [
        "Bowkylion", "Jeff Satur", "Three Man Down", "Tilly Birds",
        "NONT TANONT", "Ink Waruntorn", "Dept", "Polycat", "Anatomy Rabbit",
        "VIOLETTE WAUTIER", "Whal & Dolph", "Lipta", "Safeplanet", "LANDOKMAI",
    ],
    "western": [
        "Tame Impala", "LANY", "HONNE", "The 1975", "Coldplay", "Lauv",
        "keshi", "Joji", "Daniel Caesar", "Cigarettes After Sex", "Bruno Major",
        "Imagine Dragons", "OneRepublic", "Arctic Monkeys", "Glass Animals",
    ],
}


def _detect_listener_cluster(top_artists: list[str], top_genres: list[str]) -> str:
    joined = " ".join(top_artists[:10] + top_genres[:5]).lower()
    if any(k in joined for k in ("j-pop", "anime", "j-rock", "zutomayo", "yoasobi", "king gnu", "bump", "kuraki", "back-on", "wanima", "yonezu", "radwimps")):
        return "jpop"
    if any(k in joined for k in ("thai", "t-pop", "bodyslam", "potato", "three man", "tilly", "atom", "bedroom")):
        return "thai"
    # Check Japanese/Thai Unicode scripts in artist names
    for a in top_artists[:10]:
        if any("\u3040" <= ch <= "\u9fff" for ch in a):
            return "jpop"
        if any("\u0e00" <= ch <= "\u0e7f" for ch in a):
            return "thai"
    return "western"


def discover_similar_artists_and_albums(
    top_artists: list[str],
    top_genres: list[str],
    heard_artists: set[str] | None = None,
    artist_seed_songs: dict[str, str] | None = None,
    allow_network: bool = True,
    max_artists: int = 12,
) -> dict[str, Any]:
    """
    Real Collaborative-Filtering Related Artists & Albums Discovery via Deezer Public Graph API:
      1. Resolves each favorite artist's exact Deezer ID using their #1 song from the user's history
         (prevents homonym collisions like J-Pop 'Eve' vs US Rapper 'Eve'!).
      2. Queries Deezer's /artist/{id}/related graph and ranks candidate artists by co-occurrence
         across the user's favorite artists (excluding artists already in the user's history).
      3. Fetches real Top Tracks & Top Albums for each recommended artist via /artist/{id}/top.
    """
    import requests
    import urllib.parse

    top_lower = {a.lower().strip() for a in top_artists[:15]}
    heard_lower = {a.lower().strip() for a in (heard_artists or set())}
    seed_songs = artist_seed_songs or {}

    rec_artists: list[dict[str, Any]] = []
    rec_albums: list[dict[str, Any]] = []
    rec_songs: list[dict[str, Any]] = []
    seen_albums: set[str] = set()

    if allow_network and top_artists:
        candidate_scores: Counter = Counter()
        candidate_meta: dict[str, dict[str, Any]] = {}
        candidate_sources: dict[str, list[str]] = defaultdict(list)

        for seed_art in top_artists[:8]:
            try:
                aid = None
                seed_track = seed_songs.get(seed_art, "")
                # 1a. Resolve exact artist ID via user's actual #1 track by this artist (avoids wrong artist!)
                if seed_track:
                    tr_q = requests.get(
                        "https://api.deezer.com/search",
                        params={"q": f"{seed_track} {seed_art}", "limit": 3},
                        timeout=3.0,
                    )
                    if tr_q.ok:
                        for hit in tr_q.json().get("data") or []:
                            art_obj = hit.get("artist") or {}
                            if art_obj.get("id"):
                                aid = art_obj["id"]
                                break
                # 1b. Fallback to artist search only if track lookup failed
                if not aid:
                    sr = requests.get(
                        "https://api.deezer.com/search/artist",
                        params={"q": seed_art, "limit": 1},
                        timeout=3.0,
                    )
                    if sr.ok and (sr.json().get("data") or []):
                        aid = sr.json()["data"][0].get("id")
                if not aid:
                    continue

                rr = requests.get(
                    f"https://api.deezer.com/artist/{aid}/related",
                    params={"limit": 12},
                    timeout=3.0,
                )
                if not rr.ok:
                    continue
                for rank_i, rel in enumerate(rr.json().get("data") or []):
                    r_name = (rel.get("name") or "").strip()
                    r_id = rel.get("id")
                    if not r_name or not r_id:
                        continue
                    r_low = r_name.lower()
                    if r_low in top_lower or r_low in heard_lower:
                        continue
                    candidate_scores[r_name] += max(1, 12 - rank_i)
                    candidate_meta[r_name] = {"id": r_id, "name": r_name}
                    if seed_art not in candidate_sources[r_name]:
                        candidate_sources[r_name].append(seed_art)
            except Exception:
                continue

        # 2. Pick DIVERSE Related Artists (round-robin across seed artists, max 2 per primary seed)
        picked_names: list[str] = []
        seed_usage: Counter = Counter()
        for r_name, _score in candidate_scores.most_common(max_artists * 4):
            primary_seed = (candidate_sources[r_name] or ["_"])[0]
            if seed_usage[primary_seed] >= 2 and len(candidate_scores) > max_artists:
                continue
            seed_usage[primary_seed] += 1
            picked_names.append(r_name)
            if len(picked_names) >= max_artists:
                break
        if len(picked_names) < max_artists:
            for r_name, _score in candidate_scores.most_common(max_artists * 3):
                if r_name not in picked_names:
                    picked_names.append(r_name)
                if len(picked_names) >= max_artists:
                    break

        # 3. Fetch real Top Tracks & Real Albums (prioritizing tracks with working audio previews)
        from services.media_service import seed_verified_media
        for r_name in picked_names:
            r_id = candidate_meta[r_name]["id"]
            linked_from = " & ".join(candidate_sources[r_name][:2])
            art_songs: list[dict[str, Any]] = []
            try:
                tr_resp = requests.get(
                    f"https://api.deezer.com/artist/{r_id}/top",
                    params={"limit": 12},
                    timeout=3.0,
                )
                if tr_resp.ok:
                    raw_hits = tr_resp.json().get("data") or []
                    # Prioritize hits that have a non-empty audio preview URL
                    raw_hits.sort(key=lambda h: (0 if h.get("preview") else 1))
                    for hit in raw_hits:
                        h_track = (hit.get("title_short") or hit.get("title") or "").strip()
                        h_album = ((hit.get("album") or {}).get("title") or "").strip()
                        prev_url = hit.get("preview") or ""
                        if not h_track or not prev_url:
                            continue
                        if any(s["song_name"].lower() == h_track.lower() for s in art_songs):
                            continue
                        sp_url = f"https://open.spotify.com/search/{urllib.parse.quote(f'{h_track} {r_name}')}"
                        cov_url = (hit.get("album") or {}).get("cover_medium") or ""
                        seed_verified_media(h_track, r_name, cov_url, prev_url)
                        entry = {
                            "song_name": h_track,
                            "artist_name": r_name,
                            "album_name": h_album or f"{r_name}",
                            "genre": top_genres[0] if top_genres else "Related",
                            "cover_url": cov_url,
                            "preview_url": prev_url,
                            "spotify_url": sp_url,
                            "source_tag": f"Because you like {linked_from}",
                        }
                        art_songs.append(entry)
                        rec_songs.append(entry)
                        if h_album and h_album.lower() not in seen_albums:
                            seen_albums.add(h_album.lower())
                            rec_albums.append({
                                "album_name": h_album,
                                "artist_name": r_name,
                                "sample_song": h_track,
                                "cover_url": cov_url,
                                "genre": entry["genre"],
                                "spotify_url": sp_url,
                            })
                        if len(art_songs) >= 3:
                            break
            except Exception:
                pass

            if art_songs:
                rec_artists.append({
                    "artist_name": r_name,
                    "reason": f"Similar to {linked_from}",
                    "top_pick": art_songs[0]["song_name"],
                    "cover_url": art_songs[0].get("cover_url", ""),
                    "sample_songs": art_songs,
                    "spotify_url": f"https://open.spotify.com/search/{urllib.parse.quote(r_name)}",
                })

    cluster = _detect_listener_cluster(top_artists, top_genres)
    genre_recs_map = {
        "jpop": [
            ("City Pop", "80s Japanese funk & warm synth grooves", "Miki Matsubara", "Stay With Me"),
            ("Math Rock", "Intricate guitar riffs & dynamic tempo shifts", "toe", "goodbye"),
            ("Shibuya-kei", "Playful jazz-pop & electronic sampling", "Lamp", "For Lovers"),
            ("Electro-Pop / Future Bass", "Bright melodic drops & crisp vocal chops", "Perfume", "FLASH"),
            ("Indie Shoegaze", "Dreamy layered guitars & emotional vocals", "Hitsujibungaku", "more than words"),
            ("Acoustic Folk-Pop", "Intimate storytelling & stripped-back warmth", "Aimyon", "Marigold"),
        ],
        "thai": [
            ("Thai Indie Pop", "Dreamy melodies & relatable late-night storytelling", "SAFEPLANET", "Kham Top"),
            ("Neo-Soul & Lo-Fi R&B", "Smooth basslines & laid-back vocal phrasing", "Bowkylion", "Downturn"),
            ("Bedroom Pop", "Soft synth textures & relaxed tempo", "Dept", "17"),
            ("T-Pop Dance", "High-energy hooks & modern production", "4EVE", "Booty Bomb"),
            ("Synth-Pop", "Nostalgic 80s synths with modern Thai vocals", "Polycat", "Alright"),
            ("Alternative Rock", "Driving guitars & anthemic choruses", "Tilly Birds", "Same Page?"),
        ],
        "western": [
            ("Dream Pop", "Lush atmospheric guitars & ethereal vocals", "Beach House", "Space Song"),
            ("Synthwave / Nu-Disco", "Retro analog synths & steady danceable groove", "The Midnight", "Sunset"),
            ("Alt-R&B / Neo-Soul", "Warm chords, deep pocket & expressive vocals", "Frank Ocean", "Pink + White"),
            ("Indie Electronic", "Textured beats & melodic synth hooks", "ODESZA", "A Moment Apart"),
            ("Post-Punk Revival", "Tight basslines & energetic guitar rhythms", "Interpol", "Obstacle 1"),
            ("Acoustic Indie Folk", "Warm harmonies & organic instrumentation", "Phoebe Bridgers", "Motion Sickness"),
        ],
    }
    heard_g_low = {g.lower() for g in (top_genres or [])[:3]}
    rec_genres: list[dict[str, str]] = []
    for g_name, g_reason, s_art, s_song in genre_recs_map.get(cluster, genre_recs_map["western"]):
        if g_name.lower() in heard_g_low:
            continue
        rec_genres.append({
            "genre_name": g_name,
            "reason": g_reason,
            "sample_artist": s_art,
            "sample_song": s_song,
            "spotify_url": f"https://open.spotify.com/search/{urllib.parse.quote(f'{s_song} {s_art}')}",
        })
        if len(rec_genres) >= 6:
            break

    return {
        "cluster": cluster,
        "recommended_genres": rec_genres,
        "recommended_artists": rec_artists,
        "recommended_albums": rec_albums[:8],
        "recommended_songs": rec_songs,
    }


def match_tracks_by_tempo(
    band_key: str,
    top_songs_dict: dict[str, Any],
    recs_by_artist: dict[str, list[dict[str, Any]]] | None = None,
    cross_discovery: dict[str, Any] | None = None,
    max_candidates: int = 40,
    max_results: int = 15,
    progress_cb: Any = None,
) -> list[dict[str, Any]]:
    """
    Fourier Spectral Vibe Matchmaker:
      1. Computes the listener's average 20-band Fourier spectral signature from top favorites.
      2. Scans Played Favorites + Unplayed Fav-Artist tracks + OTHER Similar Artists (and fetches
         extra unplayed catalog tracks if the user requests up to 100 tracks).
      3. Strictly separates Chill (intensity < 54), Smooth Groove (54–72), and Active (>= 72)
         using real rFFT energy + brightness + percussive onset punch in parallel, ranked by
         Fourier Cosine Similarity!
    """
    from concurrent.futures import ThreadPoolExecutor, as_completed
    from services.media_service import fetch_verified_media

    _, lo_int, hi_int = TEMPO_BANDS.get(band_key, TEMPO_BANDS["groove"])
    candidates: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()

    # 1. Build listener's reference Fourier signature from top 3 songs
    ref_specs: list[list[float]] = []
    for s_name, info in list((top_songs_dict or {}).items())[:3]:
        art = info.get("artist_name", "-")
        m = fetch_verified_media(s_name, art, allow_network=True)
        dsp = analyze_audio_file_dsp(m.get("preview_path", "")) if m.get("preview_path") else None
        if dsp and dsp.get("eq_bands"):
            ref_specs.append(dsp["eq_bands"])
    ref_profile = (
        [float(np.mean([sp[i] for sp in ref_specs])) for i in range(len(ref_specs[0]))]
        if ref_specs
        else []
    )

    # 2. Gather diverse candidates: Other Similar Artists FIRST + Fav-Artist New + Played Favorites
    for item in (cross_discovery or {}).get("recommended_songs") or []:
        sn, art = item.get("song_name", ""), item.get("artist_name", "")
        key = (sn.lower(), art.lower())
        if not sn or key in seen:
            continue
        seen.add(key)
        candidates.append({
            "song_name": sn,
            "artist_name": art,
            "album_name": item.get("album_name", "-"),
            "play_count": 0,
            "hours_played": 0.0,
            "spotify_track_uri": "",
            "spotify_url": item.get("spotify_url", ""),
            "source_tag": "New Similar Artist",
        })

    for art, r_list in (recs_by_artist or {}).items():
        for item in (r_list or [])[:10]:
            sn = item.get("song_name", "")
            if not sn or "Special Track #" in sn:
                continue
            key = (sn.lower(), art.lower())
            if key in seen:
                continue
            seen.add(key)
            candidates.append({
                "song_name": sn,
                "artist_name": art,
                "play_count": 0,
                "hours_played": 0.0,
                "spotify_track_uri": item.get("spotify_track_uri", ""),
                "spotify_url": item.get("spotify_url", ""),
                "source_tag": "New from Fav Artist",
            })

    top_cap = max(60, max_results * 2)
    for s_name, info in list((top_songs_dict or {}).items())[:top_cap]:
        art = info.get("artist_name", "-")
        key = (s_name.lower(), art.lower())
        if key in seen:
            continue
        seen.add(key)
        candidates.append({
            "song_name": s_name,
            "artist_name": art,
            "play_count": info.get("play_count", 0),
            "hours_played": info.get("hours_played", 0.0),
            "spotify_track_uri": info.get("spotify_track_uri", ""),
            "spotify_url": "",
            "source_tag": "Played Favorite",
        })

    # If user requested a large playlist (e.g. 100) or wants new artists, expand NEW artists FIRST!
    target_pool = max(max_candidates, int(max_results * 2.5))
    if len(candidates) < target_pool:
        try:
            from pipeline.analyzer import fetch_artist_recommendations
            heard_names = {s.lower() for s in (top_songs_dict or {}).keys()}
            heard_artists_set = {
                (info.get("artist_name") or "").strip()
                for info in (top_songs_dict or {}).values()
                if info.get("artist_name") and info.get("artist_name") != "-"
            }

            # 1) Expand brand-new similar artists first (including 1-hop deeper discovery if needed)
            new_artists: list[str] = [
                item.get("artist_name", "")
                for item in (cross_discovery or {}).get("recommended_artists") or []
                if item.get("artist_name")
            ]
            if len(new_artists) < 16 and new_artists:
                try:
                    deeper = discover_similar_artists_and_albums(
                        top_artists=new_artists[:8],
                        top_genres=[],
                        heard_artists=heard_artists_set | set(new_artists),
                        allow_network=True,
                        max_artists=12,
                    )
                    for item in deeper.get("recommended_artists") or []:
                        na = item.get("artist_name", "")
                        if na and na not in new_artists:
                            new_artists.append(na)
                except Exception:
                    pass

            for na in new_artists:
                if len(candidates) >= target_pool:
                    break
                extra_new = fetch_artist_recommendations(na, set(), limit=15, allow_network=True)
                for item in extra_new:
                    sn = item.get("song_name", "")
                    key = (sn.lower(), na.lower())
                    if not sn or key in seen:
                        continue
                    seen.add(key)
                    candidates.append({
                        "song_name": sn,
                        "artist_name": na,
                        "play_count": 0,
                        "hours_played": 0.0,
                        "spotify_track_uri": item.get("spotify_track_uri", ""),
                        "spotify_url": item.get("spotify_url", ""),
                        "source_tag": "New Similar Artist",
                    })

            # 2) Then top up from favorite artists (unplayed tracks) if pool still needs more
            if len(candidates) < target_pool:
                seed_artists: list[str] = []
                for info in (top_songs_dict or {}).values():
                    a = info.get("artist_name", "")
                    if a and a != "-" and a not in seed_artists:
                        seed_artists.append(a)
                for a in (recs_by_artist or {}).keys():
                    if a and a != "-" and a not in seed_artists:
                        seed_artists.append(a)
                for a in seed_artists[:15]:
                    if len(candidates) >= target_pool:
                        break
                    extra = fetch_artist_recommendations(a, heard_names, limit=12, allow_network=True)
                    for item in extra:
                        sn = item.get("song_name", "")
                        key = (sn.lower(), a.lower())
                        if not sn or key in seen:
                            continue
                        seen.add(key)
                        candidates.append({
                            "song_name": sn,
                            "artist_name": a,
                            "play_count": 0,
                            "hours_played": 0.0,
                            "spotify_track_uri": item.get("spotify_track_uri", ""),
                            "spotify_url": item.get("spotify_url", ""),
                            "source_tag": "New from Fav Artist",
                        })
        except Exception:
            pass

    # Interleave candidates round-robin by artist so new & favorite artists mix evenly
    by_art: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for c in candidates:
        by_art[c.get("artist_name", "-")].append(c)
    interleaved: list[dict[str, Any]] = []
    art_queues = list(by_art.values())
    idx_q = 0
    while art_queues:
        next_queues = []
        for q in art_queues:
            if idx_q < len(q):
                interleaved.append(q[idx_q])
            if idx_q + 1 < len(q):
                next_queues.append(q)
        art_queues = next_queues
        idx_q += 1

    eval_list = interleaved[: max(max_candidates, target_pool)]
    total_eval = max(1, len(eval_list))
    exact_matches: list[dict[str, Any]] = []
    near_matches: list[tuple[float, dict[str, Any]]] = []
    target_mid = 38.0 if band_key == "slow" else (63.0 if band_key == "groove" else 84.0)

    def _eval_one(cand: dict[str, Any]) -> dict[str, Any] | None:
        media = fetch_verified_media(cand["song_name"], cand["artist_name"], allow_network=True)
        p_path = media.get("preview_path") or ""
        if not p_path:
            return None
        dsp = analyze_audio_file_dsp(p_path)
        if not dsp:
            return None
        sim_pct = fourier_cosine_similarity(ref_profile, dsp.get("eq_bands") or []) if ref_profile else 85.0
        return {**cand, **dsp, "sound_match_pct": sim_pct}

    done_count = 0
    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = [pool.submit(_eval_one, c) for c in eval_list]
        for fut in as_completed(futures):
            done_count += 1
            if progress_cb is not None and (done_count % 4 == 0 or done_count == total_eval):
                try:
                    frac = 0.25 + 0.70 * (done_count / total_eval)
                    progress_cb(frac, f"Analyzing audio waveforms ({done_count}/{total_eval})...")
                except Exception:
                    pass
            try:
                enriched = fut.result()
            except Exception:
                enriched = None
            if not enriched:
                continue
            intensity = float(enriched.get("fourier_intensity") or 60.0)
            if lo_int <= intensity < hi_int:
                exact_matches.append(enriched)
            else:
                near_matches.append((abs(intensity - target_mid), enriched))

    # Rank exact Fourier band matches by Spectral Similarity!
    exact_matches.sort(key=lambda x: -float(x.get("sound_match_pct", 0.0)))
    out = exact_matches[:max_results]
    if len(out) < max_results and near_matches:
        near_matches.sort(key=lambda x: (x[0], -float(x[1].get("sound_match_pct", 0.0))))
        for _, item in near_matches[: max_results - len(out)]:
            out.append(item)

    return out


def match_underplayed_artists_by_beat(
    ranked_artists: list[dict[str, Any]],
    ranked_songs: list[dict[str, Any]],
    allow_network: bool = True,
    max_results: int = 6,
) -> list[dict[str, Any]]:
    """
    Find overlooked/underplayed artists in the user's own history (1-8 plays, outside Top 15)
    whose audio waveform (Fourier spectral profile & BPM) matches the user's signature vibe.
    """
    if not allow_network or len(ranked_artists) <= 15 or not ranked_songs:
        return []

    from concurrent.futures import ThreadPoolExecutor, as_completed
    import urllib.parse
    from services.media_service import fetch_verified_media

    # 1. Build reference Fourier profile from user's top 3 songs
    ref_specs: list[list[float]] = []
    for s_item in ranked_songs[:3]:
        m = fetch_verified_media(s_item.get("song", ""), s_item.get("artist", ""), allow_network=True)
        dsp = analyze_audio_file_dsp(m.get("preview_path", "")) if m.get("preview_path") else None
        if dsp and dsp.get("eq_bands"):
            ref_specs.append(dsp["eq_bands"])
    if not ref_specs:
        return []
    ref_profile = [float(np.mean([sp[i] for sp in ref_specs])) for i in range(len(ref_specs[0]))]

    # 2. Pick underplayed artists (1..8 plays, outside Top 15) and pair with a track
    artist_song_map: dict[str, dict[str, Any]] = {}
    for s_item in ranked_songs:
        art = s_item.get("artist", "")
        if art and art not in artist_song_map:
            artist_song_map[art] = s_item

    underplayed_cands: list[dict[str, Any]] = []
    for a_item in ranked_artists[15:]:
        art = a_item.get("artist", "")
        plays = int(a_item.get("play_count", 0))
        if not art or art == "Unknown Artist" or plays < 1 or plays > 8:
            continue
        s_ref = artist_song_map.get(art)
        if not s_ref:
            continue
        s_title = s_ref.get("song", "")
        underplayed_cands.append({
            "artist_name": art,
            "song_name": s_title,
            "plays_in_history": plays,
            "spotify_track_uri": s_ref.get("spotify_track_uri", ""),
            "spotify_url": "https://open.spotify.com/search/" + urllib.parse.quote(f"{s_title} {art}"),
        })
        if len(underplayed_cands) >= 18:
            break

    if not underplayed_cands:
        return []

    def _eval_underplayed(cand: dict[str, Any]) -> dict[str, Any] | None:
        m = fetch_verified_media(cand["song_name"], cand["artist_name"], allow_network=True)
        p_path = m.get("preview_path") or ""
        if not p_path:
            return None
        dsp = analyze_audio_file_dsp(p_path)
        if not dsp:
            return None
        sim_pct = fourier_cosine_similarity(ref_profile, dsp.get("eq_bands") or [])
        return {
            **cand,
            "sound_match_pct": round(sim_pct, 1),
            "bpm": dsp.get("bpm", 0),
            "vibe_label": dsp.get("vibe_label", "Matched Beat"),
            "cover_url": "",
        }

    matches: list[dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=6) as pool:
        futures = [pool.submit(_eval_underplayed, c) for c in underplayed_cands]
        for fut in as_completed(futures):
            try:
                res = fut.result()
                if res:
                    matches.append(res)
            except Exception:
                pass

    matches.sort(key=lambda x: -float(x.get("sound_match_pct", 0.0)))
    return matches[:max_results]
