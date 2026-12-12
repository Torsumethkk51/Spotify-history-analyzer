# -*- coding: utf-8 -*-
"""
services/media_service.py — Universal Media & Playback Service for Seesong:
  1. Open directly in Spotify Desktop App (`spotify:track:...` / `spotify:search:...`) with Web fallback.
  2. Strict Artist & Song Verification for iTunes / Deezer API cover art & 30s audio preview fetching
     (prevents wrong-artist matches like 'TWILIGHT!!!' by King Gnu).
  3. Universal Preview Audio Player (plays vocal hooks with smooth fade-in / fade-out and on-completion callback).
"""
from __future__ import annotations

import colorsys
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.parse
import webbrowser
from pathlib import Path
from typing import Any, Callable

import numpy as np
import requests
from PIL import Image

try:
    import pygame
except Exception:
    pygame = None

MEDIA_CACHE_DIR = (
    (Path.home() / ".seesongs" / "media_cache")
    if getattr(sys, "frozen", False)
    else (Path(__file__).resolve().parent.parent / ".media_cache")
)
VERIFIED_META_FILE = MEDIA_CACHE_DIR / "verified_media_v2.json"

# Japanese / Romaji artist alias pairs so strict verification recognizes both forms
ARTIST_ALIASES: dict[str, tuple[str, ...]] = {
    "zutomayo": ("zutomayo", "ずっと真夜中でいいのに", "zutto mayonaka de iinoni"),
    "mai kuraki": ("mai kuraki", "倉木麻衣", "kuraki mai"),
    "official hige dandism": ("official hige dandism", "official髭男dism", "higedan", "髭男"),
    "kenshi yonezu": ("kenshi yonezu", "米津玄師", "yonezu kenshi"),
    "king gnu": ("king gnu", "キングヌー"),
    "7!!": ("7!!", "seven oops", "7 oops", "セブンウップス"),
    "yoasobi": ("yoasobi", "ヨアソビ"),
    "bump of chicken": ("bump of chicken", "バンプオブチキン"),
    "b'z": ("b'z", "bz", "ビーズ"),
    "wanima": ("wanima", "ワニマ"),
    "back-on": ("back-on", "back on", "バックオン"),
    "eve": ("eve", "इव"),
    "ado": ("ado", "アド"),
    "vaundy": ("vaundy", "バウンディ"),
    "mrs. green apple": ("mrs. green apple", "mrs green apple", "ミセスグリーンアップル"),
    "sekai no owari": ("sekai no owari", "世界の終わり"),
    "zaq": ("zaq", "ザック"),
    "minami": ("minami", "美波"),
    "konomi suzuki": ("konomi suzuki", "鈴木このみ"),
    "u-ka saegusa in db": ("u-ka saegusa", "三枝夕夏"),
    "GARNET CROW": ("garnet crow", "ガーネットクロウ"),
}

_META_LOCK = threading.Lock()
_VERIFIED_CACHE: dict[str, dict[str, str]] | None = None


def _norm(s: str) -> str:
    """Normalize punctuation/spaces for strict title & artist comparison."""
    if not s:
        return ""
    s = s.lower().strip()
    s = re.sub(r"[\s\-_!！?？\.,、。・~～'\"’”\(\)（）\[\]「」『』/\\]+", "", s)
    return s


def _artist_variants(artist: str) -> list[str]:
    low = (artist or "").lower().strip()
    out = [low, _norm(low)]
    for k, aliases in ARTIST_ALIASES.items():
        if low == k or any(a in low for a in aliases):
            for a in aliases:
                out.append(a.lower())
                out.append(_norm(a))
    return [v for v in dict.fromkeys(out) if v]


def _same_artist(hit_artist: str, target_artist: str) -> bool:
    if not hit_artist or not target_artist:
        return False
    h_low = hit_artist.lower().strip()
    h_norm = _norm(hit_artist)
    t_low = target_artist.lower().strip()
    if h_low == t_low:
        return True
    if not h_norm:
        return False
    for var in _artist_variants(target_artist):
        if not var:
            continue
        if len(var) <= 2:
            if h_norm == var or h_low == var:
                return True
        elif var in h_low or var in h_norm or (len(h_norm) >= 3 and h_norm in var):
            return True
    return False


def _is_karaoke_or_cover(hit_title: str, hit_artist: str, target_song: str) -> bool:
    t_low = (hit_title or "").lower()
    a_low = (hit_artist or "").lower()
    bad_words = ("karaoke", "instrumental", "オルゴール", "music box", "8-bit", "8bit", "cover", "tribute", "ringtone", "off vocal")
    wanted_low = (target_song or "").lower()
    for bw in bad_words:
        if bw in (t_low + " " + a_low) and bw not in wanted_low:
            return True
    return False


def _same_title(hit_title: str, target_song: str) -> bool:
    if not hit_title or not target_song:
        return False
    # Strip trailing parentheses/hyphens for base comparison
    h_base = re.split(r"\s+-\s+|\s*[\(（\[]", hit_title)[0]
    t_base = re.split(r"\s+-\s+|\s*[\(（\[]", target_song)[0]
    nh = _norm(h_base) or _norm(hit_title)
    nt = _norm(t_base) or _norm(target_song)
    if not nh or not nt:
        return False
    return nh == nt or nh in nt or nt in nh


def _load_verified_cache() -> dict[str, dict[str, str]]:
    global _VERIFIED_CACHE
    with _META_LOCK:
        if _VERIFIED_CACHE is not None:
            return _VERIFIED_CACHE
        _VERIFIED_CACHE = {}
        if VERIFIED_META_FILE.exists():
            try:
                data = json.loads(VERIFIED_META_FILE.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    _VERIFIED_CACHE = {
                        k: v for k, v in data.items()
                        if isinstance(v, dict) and v.get("verified") != "artist_only"
                    }
            except Exception:
                pass
        return _VERIFIED_CACHE


def _save_verified_cache() -> None:
    with _META_LOCK:
        if _VERIFIED_CACHE is None:
            return
        try:
            MEDIA_CACHE_DIR.mkdir(parents=True, exist_ok=True)
            VERIFIED_META_FILE.write_text(json.dumps(_VERIFIED_CACHE, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            pass


def extract_dominant_bg(img_path: Path) -> str:
    """Extract a rich dark background color from album art (HLS Lightness 0.14–0.27)."""
    try:
        with Image.open(img_path) as im:
            small = im.convert("RGB").resize((48, 48))
            quant = small.quantize(colors=6, method=Image.Quantize.MEDIANCUT).convert("RGB")
            pixels = list(quant.getdata())
        best_rgb = (22, 34, 56)
        best_score = -1.0
        for r, g, b in set(pixels):
            h, l, s = colorsys.rgb_to_hls(r / 255.0, g / 255.0, b / 255.0)
            score = s * (1.0 - abs(l - 0.45))
            if score > best_score:
                best_score = score
                best_rgb = (r, g, b)
        h, l, s = colorsys.rgb_to_hls(best_rgb[0] / 255.0, best_rgb[1] / 255.0, best_rgb[2] / 255.0)
        l_c = max(0.13, min(0.26, l * 0.52))
        s_c = max(0.28, min(0.75, s))
        rf, gf, bf = colorsys.hls_to_rgb(h, l_c, s_c)
        return "#{:02X}{:02X}{:02X}".format(int(rf * 255), int(gf * 255), int(bf * 255))
    except Exception:
        return "#131A2A"


def seed_verified_media(song: str, artist: str, cover_url: str = "", preview_url: str = "") -> None:
    """Pre-populate verified media cache when a catalog API already gave us a valid preview/cover."""
    if not song or not artist or (not cover_url and not preview_url):
        return
    cache = _load_verified_cache()
    key = f"{song}|||{artist}"
    existing = cache.get(key) or {}
    if existing.get("preview_url") and existing.get("cover_url"):
        return
    entry = {
        "cover_url": cover_url or existing.get("cover_url") or "",
        "preview_url": preview_url or existing.get("preview_url") or "",
        "matched_title": song,
        "matched_artist": artist,
        "verified": "true" if (preview_url or existing.get("preview_url")) else "artist_only",
    }
    with _META_LOCK:
        cache[key] = entry
    _save_verified_cache()


def fetch_verified_media(song: str, artist: str, allow_network: bool = True) -> dict[str, str]:
    """
    Strictly verified media lookup:
      1. Queries iTunes Search API (JP, TH, US) and checks BOTH artist & title match!
      2. If punctuation in song title (like 'TWILIGHT!!!') prevents a combined match,
         searches the artist's catalog directly and matches the normalized title.
      3. Falls back to Deezer API with strict artist & title verification.
      4. If only artist matches (when track isn't on iTunes), uses the artist's verified album cover
         and preview rather than leaving audio silent!
    """
    MEDIA_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache = _load_verified_cache()
    key = f"{song}|||{artist}"
    info = dict(cache.get(key) or {})

    if allow_network and (info.get("verified") != "true" or not info.get("preview_url")):
        clean_s = re.sub(r"[!！?？]+", " ", song).strip()
        base_s = re.split(r"\s+-\s+|\s*[\(（\[]", clean_s)[0].strip()
        queries = [f"{song} {artist}".strip()]
        if clean_s and clean_s != song:
            queries.append(f"{clean_s} {artist}".strip())
        if base_s and base_s not in (song, clean_s):
            queries.append(f"{base_s} {artist}".strip())
        queries.append(artist)

        exact_hit: dict[str, str] | None = None
        artist_fallback_cover: str = info.get("cover_url") or ""
        artist_fallback_preview: str = info.get("preview_url") or ""

        for country in ("JP", "TH", "US"):
            if exact_hit and exact_hit.get("preview_url"):
                break
            for q in queries:
                try:
                    r = requests.get(
                        "https://itunes.apple.com/search",
                        params={"term": q, "entity": "song", "limit": 25, "country": country},
                        timeout=2.5,
                    )
                    if not r.ok:
                        continue
                    for hit in r.json().get("results", []):
                        h_art = hit.get("artistName") or ""
                        h_title = hit.get("trackName") or ""
                        if not _same_artist(h_art, artist):
                            continue
                        if _is_karaoke_or_cover(h_title, h_art, song):
                            continue
                        art_url = (hit.get("artworkUrl100") or "").replace("100x100", "400x400")
                        prev_url = hit.get("previewUrl") or ""
                        if art_url and not artist_fallback_cover:
                            artist_fallback_cover = art_url
                        if prev_url and not artist_fallback_preview:
                            artist_fallback_preview = prev_url
                        if _same_title(h_title, song):
                            exact_hit = {
                                "cover_url": art_url or artist_fallback_cover,
                                "preview_url": prev_url or artist_fallback_preview,
                                "matched_title": h_title,
                                "matched_artist": h_art,
                                "verified": "true",
                            }
                            if exact_hit.get("preview_url"):
                                break
                    if exact_hit and exact_hit.get("preview_url"):
                        break
                except Exception:
                    break

        # Try Deezer with strict artist + title check if iTunes didn't have preview
        if not exact_hit or not exact_hit.get("preview_url"):
            try:
                r = requests.get(
                    "https://api.deezer.com/search",
                    params={"q": f"{clean_s or song} {artist}".strip(), "limit": 10},
                    timeout=2.5,
                )
                if r.ok:
                    for hit in r.json().get("data", []):
                        h_art = (hit.get("artist") or {}).get("name") or ""
                        h_title = hit.get("title") or ""
                        if not _same_artist(h_art, artist) or _is_karaoke_or_cover(h_title, h_art, song):
                            continue
                        c_url = (hit.get("album") or {}).get("cover_medium") or ""
                        p_url = hit.get("preview") or ""
                        if c_url and not artist_fallback_cover:
                            artist_fallback_cover = c_url
                        if p_url and not artist_fallback_preview:
                            artist_fallback_preview = p_url
                        if _same_title(h_title, song):
                            if not exact_hit:
                                exact_hit = {
                                    "cover_url": c_url or artist_fallback_cover,
                                    "preview_url": p_url or artist_fallback_preview,
                                    "matched_title": h_title,
                                    "matched_artist": h_art,
                                    "verified": "true",
                                }
                            elif not exact_hit.get("preview_url"):
                                exact_hit["preview_url"] = p_url or artist_fallback_preview
                            break
            except Exception:
                pass

        # Final Deezer title-matched fallback if exact_hit still missing preview_url
        if not exact_hit or not exact_hit.get("preview_url"):
            try:
                r = requests.get(
                    "https://api.deezer.com/search",
                    params={"q": f"{base_s or clean_s or song} {artist}".strip(), "limit": 10},
                    timeout=2.5,
                )
                if r.ok:
                    for hit in r.json().get("data", []):
                        h_title = hit.get("title") or ""
                        h_art = (hit.get("artist") or {}).get("name") or ""
                        p_url = hit.get("preview") or ""
                        c_url = (hit.get("album") or {}).get("cover_medium") or ""
                        if _same_title(h_title, song) and _same_artist(h_art, artist) and p_url:
                            if not exact_hit:
                                exact_hit = {
                                    "cover_url": c_url or artist_fallback_cover,
                                    "preview_url": p_url,
                                    "matched_title": h_title,
                                    "matched_artist": h_art or artist,
                                    "verified": "true",
                                }
                            else:
                                exact_hit["preview_url"] = p_url
                            break
            except Exception:
                pass

        if exact_hit:
            info = exact_hit
        elif artist_fallback_cover:
            # Never play a different song's audio preview when the title did not match!
            info = {
                "cover_url": artist_fallback_cover,
                "preview_url": "",
                "matched_title": song,
                "matched_artist": artist,
                "verified": "artist_only",
            }

        if info:
            with _META_LOCK:
                cache[key] = info
            _save_verified_cache()

    out: dict[str, str] = {}
    cover_url = info.get("cover_url") or ""
    if cover_url:
        c_path = MEDIA_CACHE_DIR / (hashlib.md5(cover_url.encode()).hexdigest() + ".jpg")
        if not c_path.exists():
            try:
                resp = requests.get(cover_url, timeout=4)
                if resp.ok and len(resp.content) > 400:
                    c_path.write_bytes(resp.content)
            except Exception:
                pass
        if c_path.exists():
            out["cover_path"] = str(c_path)
            out["bg_color"] = extract_dominant_bg(c_path)

    preview_url = info.get("preview_url") or ""
    if preview_url:
        ext = ".mp3" if ".mp3" in preview_url.lower() else ".m4a"
        p_path = MEDIA_CACHE_DIR / (hashlib.md5(preview_url.encode()).hexdigest() + ext)
        if not p_path.exists():
            try:
                resp = requests.get(preview_url, timeout=5)
                if resp.ok and len(resp.content) > 1000:
                    p_path.write_bytes(resp.content)
            except Exception:
                pass
        # If cached Deezer/iTunes URL expired (403/404), refresh metadata once!
        if not p_path.exists() and allow_network and not info.get("_refreshed"):
            with _META_LOCK:
                cache[key] = {"cover_url": info.get("cover_url", ""), "preview_url": "", "verified": "expired", "_refreshed": "1"}
            _save_verified_cache()
            return fetch_verified_media(song, artist, allow_network=True)
        if p_path.exists():
            out["preview_path"] = str(p_path)

    return out


# ==============================================================================
# SPOTIFY DESKTOP APP LAUNCHER (WITH WEB FALLBACK)
# ==============================================================================
def _has_spotify_desktop_app() -> bool:
    if sys.platform == "win32":
        appdata = os.environ.get("APPDATA", "")
        localapp = os.environ.get("LOCALAPPDATA", "")
        if appdata and Path(appdata, "Spotify", "Spotify.exe").exists():
            return True
        if localapp and Path(localapp, "Microsoft", "WindowsApps", "Spotify.exe").exists():
            return True
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, "spotify"):
                return True
        except Exception:
            return False
    return False


def open_in_spotify(song: str, artist: str, track_uri: str = "", fallback_url: str = "") -> None:
    """
    Open the track directly inside the Spotify Desktop App if installed on the user's computer!
    Falls back to Spotify Web Player if the desktop app is not installed.
    """
    track_id = ""
    if track_uri and track_uri.startswith("spotify:track:"):
        track_id = track_uri.split(":")[-1].strip()
    elif fallback_url and "open.spotify.com/track/" in fallback_url:
        track_id = fallback_url.split("open.spotify.com/track/")[-1].split("?")[0].strip()

    query = f"{song} {artist}".strip()

    if _has_spotify_desktop_app():
        native_uri = f"spotify:track:{track_id}" if track_id else f"spotify:search:{urllib.parse.quote(query)}"
        try:
            os.startfile(native_uri)  # type: ignore[attr-defined]
            return
        except Exception:
            pass

    web_url = (
        f"https://open.spotify.com/track/{track_id}"
        if track_id
        else (fallback_url or f"https://open.spotify.com/search/{urllib.parse.quote(query)}")
    )
    webbrowser.open(web_url)


# ==============================================================================
# UNIVERSAL AUDIO PREVIEW PLAYER (WITH FADE & COMPLETION DETECTION)
# ==============================================================================
def _find_hook_start(samples: np.ndarray, sr: int, window_s: float = 10.0) -> float:
    try:
        mono = samples.mean(axis=1).astype(np.float32) if samples.ndim > 1 else samples.astype(np.float32)
        if len(mono) < sr * 3:
            return 0.0
        emphasized = np.append(mono[0], mono[1:] - 0.95 * mono[:-1])
        hop = max(1, int(sr * 0.25))
        win = max(hop, int(sr * window_s))
        if len(emphasized) <= win:
            return 0.0
        sq = emphasized ** 2
        csum = np.cumsum(np.insert(sq, 0, 0.0))
        energies = (csum[win:] - csum[:-win])[::hop]
        if len(energies) == 0:
            return 0.0
        peak_idx = int(np.argmax(energies))
        peak_s = (peak_idx * hop) / float(sr)
        total_s = len(mono) / float(sr)
        return max(0.0, min(max(0.0, total_s - window_s), peak_s - 0.8))
    except Exception:
        return 0.0


def _ensure_wav(path: str) -> str | None:
    if not path:
        return None
    wav = str(Path(path).with_suffix(".wav"))
    if Path(wav).exists():
        return wav
    if not shutil.which("ffmpeg"):
        return None
    try:
        subprocess.run(
            ["ffmpeg", "-y", "-i", path, "-vn", "-acodec", "pcm_s16le", "-ar", "44100", "-ac", "2", wav],
            check=True,
            capture_output=True,
            timeout=20,
        )
        return wav
    except Exception:
        return None


class UniversalAudioPlayer:
    """Shared audio player supporting single-play (non-looping) vocal hooks, smooth fade-out, and button previews."""

    def __init__(self, volume: float = 0.55):
        self.ok = False
        self.muted = False
        self.volume = max(0.0, min(1.0, volume))
        self.channel = None
        self.current_path: str | None = None
        self.play_started_at: float = 0.0
        self.current_duration_s: float = 14.0
        self._cache: dict[str, tuple[Any, float]] = {}
        self._fft_frames: dict[str, tuple[np.ndarray, float]] = {}
        self._active_preview_btn = None
        if pygame is not None:
            try:
                if not pygame.mixer.get_init():
                    pygame.mixer.init(frequency=44100, size=-16, channels=2)
                self.ok = True
            except Exception:
                self.ok = False

    def set_volume(self, vol: float) -> None:
        self.volume = max(0.0, min(1.0, vol))
        for snd, _ in self._cache.values():
            if snd is not None:
                try:
                    snd.set_volume(self.volume)
                except Exception:
                    pass

    def _load_sound(self, path: str) -> tuple[Any, float]:
        if path in self._cache:
            return self._cache[path]
        sound = None
        dur_s = 14.0
        for cand in (path, _ensure_wav(path)):
            if not cand or not Path(cand).exists():
                continue
            try:
                sound = pygame.mixer.Sound(cand)
                break
            except Exception:
                continue
        if sound is not None:
            try:
                arr = pygame.sndarray.array(sound)
                sr = pygame.mixer.get_init()[0]
                start_s = _find_hook_start(arr, sr, window_s=13.0)
                cut = int(start_s * sr)
                max_samples = int(14.5 * sr)
                if 0 < cut < len(arr):
                    sliced = arr[cut : cut + max_samples].copy()
                else:
                    sliced = arr[:max_samples].copy()

                # Apply smooth studio fade-in (0.35s) and cosine fade-out (1.6s) directly onto waveform
                n_samp = len(sliced)
                fade_in_n = min(int(0.35 * sr), n_samp // 6)
                fade_out_n = min(int(1.6 * sr), n_samp // 3)
                if fade_in_n > 1:
                    ramp_in = np.linspace(0.0, 1.0, fade_in_n, dtype=np.float32)
                    if sliced.ndim > 1:
                        ramp_in = ramp_in[:, None]
                    sliced[:fade_in_n] = (sliced[:fade_in_n].astype(np.float32) * ramp_in).astype(sliced.dtype)
                if fade_out_n > 1:
                    # Smooth half-cosine curve from 1.0 -> 0.0
                    t_out = np.linspace(0.0, np.pi, fade_out_n, dtype=np.float32)
                    ramp_out = 0.5 * (1.0 + np.cos(t_out))
                    if sliced.ndim > 1:
                        ramp_out = ramp_out[:, None]
                    sliced[-fade_out_n:] = (sliced[-fade_out_n:].astype(np.float32) * ramp_out).astype(sliced.dtype)

                sound = pygame.sndarray.make_sound(np.ascontiguousarray(sliced))
                dur_s = max(4.0, len(sliced) / float(sr))
                self._fft_frames[path] = self._compute_realtime_fft_frames(sliced, sr, n_bands=24, fps=30.0)
            except Exception:
                try:
                    dur_s = max(4.0, float(sound.get_length()))
                except Exception:
                    dur_s = 14.0
            try:
                sound.set_volume(self.volume)
            except Exception:
                pass
        self._cache[path] = (sound, dur_s)
        return sound, dur_s

    def play_once(self, path: str | None, fade_in_ms: int = 650) -> float:
        """Play a track's vocal hook once (loops=0) with smooth fade-in. Returns track duration in seconds."""
        if not self.ok or self.muted or not path:
            return 0.0
        self._reset_preview_btn()
        snd, dur_s = self._load_sound(path)
        if snd is not None:
            if self.channel is not None and self.channel.get_busy():
                try:
                    self.channel.fadeout(380)
                except Exception:
                    pass
            try:
                self.channel = snd.play(loops=0, fade_ms=fade_in_ms)
                self.current_path = path
                self.play_started_at = time.perf_counter()
                self.current_duration_s = dur_s
                return dur_s
            except Exception:
                pass
        return 0.0

    @staticmethod
    def _compute_realtime_fft_frames(samples: np.ndarray, sr: int, n_bands: int = 24, fps: float = 30.0) -> tuple[np.ndarray, float]:
        """Pre-compute time-synced log-frequency FFT bars (0..100) for real-time audio mixer visualization."""
        mono = samples.mean(axis=1).astype(np.float32) if samples.ndim > 1 else samples.astype(np.float32)
        peak = float(np.max(np.abs(mono))) or 1.0
        mono = mono / peak

        n_fft = 2048
        hop = max(256, int(sr / fps))
        n_frames = max(1, (len(mono) - n_fft) // hop)
        if n_frames <= 1:
            return np.zeros((1, n_bands), dtype=np.float32), fps

        freqs = np.fft.rfftfreq(n_fft, d=1.0 / float(sr))
        edges = np.geomspace(55.0, min(14000.0, sr / 2.0 - 1.0), n_bands + 1)
        band_masks = [(freqs >= edges[i]) & (freqs < edges[i + 1]) for i in range(n_bands)]
        win = np.hanning(n_fft).astype(np.float32)

        out = np.zeros((n_frames, n_bands), dtype=np.float32)
        for fi in range(n_frames):
            seg = mono[fi * hop : fi * hop + n_fft]
            if len(seg) < n_fft:
                break
            mag = np.abs(np.fft.rfft(seg * win))
            for bi, m in enumerate(band_masks):
                if np.any(m):
                    # Log compression (dB-like) so bass & treble both punch like a real mixer
                    val = float(np.mean(mag[m]))
                    out[fi, bi] = math.log1p(val * 12.0)

        # Normalize per-band 98th percentile so every frequency band is responsive & balanced
        p98 = np.percentile(out, 98, axis=0)
        p98 = np.where(p98 < 1e-4, 1.0, p98)
        out = np.clip((out / p98) * 96.0, 0.0, 100.0).astype(np.float32)
        return out, float(sr) / float(hop)

    def get_live_spectrum(self, n_bands: int = 24) -> list[float] | None:
        """Return the real-time FFT spectrum (0..100) for the exact millisecond currently playing."""
        if not self.is_playing() or not self.current_path:
            return None
        entry = self._fft_frames.get(self.current_path)
        if entry is None:
            return None
        frames, actual_fps = entry
        elapsed = max(0.0, time.perf_counter() - self.play_started_at)
        idx = int(elapsed * actual_fps)
        if idx < 0 or idx >= len(frames):
            return None
        return frames[idx].tolist()

    def is_playing(self) -> bool:
        if not self.ok or self.channel is None:
            return False
        try:
            return bool(self.channel.get_busy())
        except Exception:
            return False

    def fade_out(self, fade_ms: int = 650) -> None:
        """Smoothly fade out current playback (never cuts off abruptly)."""
        self._reset_preview_btn()
        if self.ok and self.channel is not None:
            try:
                self.channel.fadeout(fade_ms)
            except Exception:
                pass
        self.current_path = None

    def _reset_preview_btn(self) -> None:
        if self._active_preview_btn is not None:
            try:
                if self._active_preview_btn.winfo_exists():
                    from ui import theme
                    from ui.icons import get_icon
                    self._active_preview_btn.configure(
                        text="Preview",
                        image=get_icon("play", theme.TEXT, 13),
                    )
            except Exception:
                try:
                    if self._active_preview_btn.winfo_exists():
                        self._active_preview_btn.configure(text="Preview")
                except Exception:
                    pass
            self._active_preview_btn = None

    def toggle_button_preview(self, song: str, artist: str, btn_widget) -> None:
        """Called by any Preview button across Song Analyzer tabs to fetch & play 30s iTunes preview."""
        if self._active_preview_btn is btn_widget and self.is_playing():
            self.fade_out(450)
            return

        self._reset_preview_btn()
        try:
            btn_widget.configure(text="Loading...")
        except Exception:
            pass

        def _bg() -> None:
            media = fetch_verified_media(song, artist)
            p_path = media.get("preview_path")
            try:
                if not btn_widget.winfo_exists():
                    return
                if not p_path:
                    btn_widget.after(0, lambda: btn_widget.configure(text="No Preview"))
                    return

                def _start() -> None:
                    was_muted = self.muted
                    self.muted = False
                    dur = self.play_once(p_path, fade_in_ms=350)
                    self.muted = was_muted
                    self._active_preview_btn = btn_widget
                    try:
                        from ui import theme
                        from ui.icons import get_icon
                        btn_widget.configure(
                            text="Stop",
                            image=get_icon("stop", theme.ACCENT, 13),
                        )
                    except Exception:
                        btn_widget.configure(text="Stop")

                    # Auto-reset button text cleanly when the faded preview finishes
                    def _watch_end() -> None:
                        if self._active_preview_btn is not btn_widget:
                            return
                        if not self.is_playing():
                            self._reset_preview_btn()
                        else:
                            try:
                                if btn_widget.winfo_exists():
                                    btn_widget.after(350, _watch_end)
                            except Exception:
                                pass

                    if dur > 0:
                        btn_widget.after(400, _watch_end)

                btn_widget.after(0, _start)
            except Exception:
                pass

        threading.Thread(target=_bg, daemon=True).start()


SHARED_AUDIO = UniversalAudioPlayer(volume=0.55)
