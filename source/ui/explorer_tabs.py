# -*- coding: utf-8 -*-
"""
ui/explorer_tabs.py — Seesong's 6 Visual, Animated, Non-Jargon Views:
  1. 🌌 Soundscape (60-FPS Parallax Musical Horizon + Life Eras Cards with Audio Previews)
  2. 📊 Pulse & Charts (Handled in ResultsPage with Preview + Spotify App buttons)
  3. 🕰️ Time Capsule (Lost Favorites, One-Month Obsessions & 24-Hour Day Time-Travel Diary)
  4. 🧬 Sonic Aura (60-FPS Animated Aura Rings + 5-Axis Radar + Rich Visual Trading Card PNG)
  5. 🔮 Vibe Decoder (60-FPS Animated 24h Mood Wave + 4 Emotional Zones + Comfort Loops & Song Pairs)
  6. 🎛️ Mix Studio (1-Click Mood/Era Playlists + Inline iTunes Preview + Copy to Spotify App)
"""
from __future__ import annotations

import csv
import json
import math
import os
import random
import re
import subprocess
import time
import tkinter as tk
import urllib.parse
from pathlib import Path
from tkinter import filedialog, messagebox
from typing import Any, Callable

import customtkinter as ctk
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from matplotlib.figure import Figure
from matplotlib.patches import FancyBboxPatch

from services.media_service import SHARED_AUDIO, open_in_spotify
from ui import theme
from ui.components import Card, LoadingOverlay, ModernGuideDialog, StatusLabel, make_label
from ui.icons import get_icon
from ui.parallax_timeline import ParallaxTimelineView

JOURNAL_FILE = Path.home() / ".spotify_history_analyzer" / "memory_journal.json"


def _strip_emojis(text: str) -> str:
    if not text:
        return ""
    return re.sub(r"[\U00010000-\U0010ffff\u2600-\u27bf\ufe0f]", "", str(text)).strip()


def _load_journal() -> dict[str, str]:
    try:
        if JOURNAL_FILE.exists():
            data = json.loads(JOURNAL_FILE.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
    except Exception:
        pass
    return {}


def _save_journal(notes: dict[str, str]) -> None:
    try:
        JOURNAL_FILE.parent.mkdir(parents=True, exist_ok=True)
        JOURNAL_FILE.write_text(json.dumps(notes, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass


def _set_windows_clipboard(widget: tk.Misc, text: str) -> None:
    """Reliably write text to the Windows system clipboard so Ctrl+V works everywhere immediately."""
    try:
        top = widget.winfo_toplevel()
        top.clipboard_clear()
        top.clipboard_append(text)
        top.update()
    except Exception:
        pass
    if os.name == "nt":
        try:
            subprocess.run(
                ["clip"],
                input=text.encode("utf-16le"),
                check=False,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000),
            )
        except Exception:
            pass


def _enable_entry_shortcuts(entry: ctk.CTkEntry) -> None:
    """Allow Ctrl+V / Ctrl+C / Ctrl+X / Ctrl+A inside CTkEntry even when Windows keyboard layout is Thai."""
    inner = getattr(entry, "_entry", entry)

    def _on_ctrl_key(event):
        code = getattr(event, "keycode", 0)
        if code == 86:  # V (Paste)
            try:
                clip = inner.clipboard_get()
                try:
                    inner.delete("sel.first", "sel.last")
                except Exception:
                    pass
                inner.insert("insert", clip)
                return "break"
            except Exception:
                pass
        elif code == 67:  # C (Copy)
            try:
                sel = inner.selection_get()
                _set_windows_clipboard(inner, sel)
                return "break"
            except Exception:
                pass
        elif code == 88:  # X (Cut)
            try:
                sel = inner.selection_get()
                _set_windows_clipboard(inner, sel)
                inner.delete("sel.first", "sel.last")
                return "break"
            except Exception:
                pass
        elif code == 65:  # A (Select All)
            try:
                inner.select_range(0, "end")
                inner.icursor("end")
                return "break"
            except Exception:
                pass
        return None

    try:
        inner.bind("<Control-KeyPress>", _on_ctrl_key, add="+")
    except Exception:
        pass


def make_song_action_buttons(
    parent,
    song: str,
    artist: str,
    track_uri: str = "",
    spotify_url: str = "",
    fallback_url: str = "",
) -> ctk.CTkFrame:
    """Create a paired '[ ▶ Preview ]' (iTunes 30s audio) + '[ 🎧 Spotify ]' (Desktop App / Web) button box."""
    box = ctk.CTkFrame(parent, fg_color="transparent")
    url = spotify_url or fallback_url
    sp_btn = ctk.CTkButton(
        box,
        text="Spotify",
        image=get_icon("wave", theme.ACCENT_TEXT, 13),
        compound="left",
        width=82,
        height=28,
        corner_radius=6,
        fg_color=theme.ACCENT,
        hover_color=theme.ACCENT_HOVER,
        text_color=theme.ACCENT_TEXT,
        font=theme.FONT_SMALL,
        command=lambda s=song, a=artist, u=track_uri, f=url: open_in_spotify(s, a, u, f),
    )
    sp_btn.pack(side="right", padx=(4, 0))

    prev_btn = ctk.CTkButton(
        box,
        text="Preview",
        image=get_icon("play", theme.TEXT, 13),
        compound="left",
        width=78,
        height=28,
        corner_radius=6,
        fg_color=theme.SURFACE_ALT,
        hover_color=theme.BORDER,
        text_color=theme.TEXT,
        font=theme.FONT_SMALL,
    )
    prev_btn.configure(command=lambda s=song, a=artist, b=prev_btn: SHARED_AUDIO.toggle_button_preview(s, a, b))
    prev_btn.pack(side="right", padx=2)
    return box


class StepViewsManager:
    """Builds Seesong's visual, animated frames for Steps 1, 3, 4, 5, 6."""

    def __init__(
        self,
        host_widget: ctk.CTkFrame,
        raw_data: dict[str, Any],
        on_jump_step: Callable[[int], None],
        show_numbers: bool = False,
    ):
        self.host = host_widget
        self.raw_data = raw_data or {}
        self.on_jump_step = on_jump_step
        self.show_numbers = show_numbers
        self.sessions = self.raw_data.get("session_metrics") or {}
        self.chapters_data = self.raw_data.get("life_chapters") or {}
        self.rediscovery = self.raw_data.get("rediscovery") or {}
        self.privacy = self.raw_data.get("privacy_mirror") or {}
        self.markov = self.raw_data.get("markov_oracle") or {}
        self.day_capsules = self.raw_data.get("day_capsules") or []
        self.vibe = self.raw_data.get("vibe_decoder") or {}
        self.deep = self.raw_data.get("deep_analytics") or {}
        self.cross_discovery = self.raw_data.get("cross_discovery") or {}
        self.top_songs_dict = self.raw_data.get("top_song_list") or {}

        self.current_playlist: list[dict[str, Any]] = []
        self.active_playlist_title = "All-Time Favorites"
        self._anim_after_id: str | None = None
        self._canvas_anim_id: str | None = None
        self._active_step_idx: int = 0
        self._radar_bars: list[tuple[ctk.CTkProgressBar, float]] = []
        self._gem_bars: list[tuple[ctk.CTkProgressBar, float]] = []
        self._vibe_bars: list[tuple[ctk.CTkProgressBar, float]] = []
        self._journal = _load_journal()
        self.parallax_view: ParallaxTimelineView | None = None
        self._vibe_canvas: tk.Canvas | None = None
        self._aura_canvas: tk.Canvas | None = None
        self._fireplace_canvas: tk.Canvas | None = None
        self._fireplace_embers: list[dict[str, float]] = [
            {"x": random.uniform(-45, 45), "y": random.uniform(0, 75), "vy": random.uniform(0.6, 1.5), "r": random.uniform(1.5, 3.2)}
            for _ in range(18)
        ]
        self._fireplace_now_playing: str = "Cozy Fireplace Lounge — Pick a Tempo or Press Play"
        self._dsp_eq_canvas: tk.Canvas | None = None
        self._dsp_eq_bands: list[float] = [28.0 + 18.0 * math.sin(i * 0.5) for i in range(20)]
        self._dsp_active_label: str = "Click '🔬 Scan Top 8 Songs (Real Audio DSP)' to analyze real FFT, BPM & Energy"
        self._dsp_scanning: bool = False
        self._vibe_phase: float = 0.0
        self._selected_vibe_hour: int = 23

    # ------------------------------------------------------------------ Smooth 60 FPS Animation Engine
    def trigger_step_animation(self, step_idx: int) -> None:
        self._active_step_idx = step_idx

        # 1. Smoothly fade out Soundscape music when leaving Step 0, or stop Mix Radio when leaving Step 3!
        if step_idx != 3 and getattr(self, "_mix_radio_playing", False):
            self._stop_mix_radio()

        if self.parallax_view is not None:
            if step_idx == 0:
                self.parallax_view.on_tab_Activated()
            else:
                self.parallax_view.on_tab_Deactivated()

        # 2. Cancel previous gauge/canvas animations
        for aid in (self._anim_after_id, self._canvas_anim_id):
            if aid is not None:
                try:
                    self.host.after_cancel(aid)
                except Exception:
                    pass
        self._anim_after_id = None
        self._canvas_anim_id = None

        # 3. Animate progress gauges with Cubic Ease-Out
        targets: list[tuple[ctk.CTkProgressBar, float]] = []
        if step_idx == 2:
            targets = self._radar_bars

        if targets:
            total_frames = 20

            def _frame(f_idx: int) -> None:
                p = min(1.0, f_idx / total_frames)
                ease = 1.0 - (1.0 - p) ** 3
                for bar, target_val in targets:
                    try:
                        bar.set(max(0.03, target_val * ease))
                    except Exception:
                        pass
                if f_idx < total_frames:
                    self._anim_after_id = self.host.after(18, lambda: _frame(f_idx + 1))

            _frame(1)

        # 4. Run 60-FPS visual canvas animation on Aura (2) or Fireplace Lounge Mix Studio (3)
        if step_idx in (2, 3):
            self._tick_visual_canvas()

    def _tick_visual_canvas(self) -> None:
        if not self.host.winfo_exists():
            return
        self._vibe_phase += 0.075
        if self._active_step_idx == 2 and self._aura_canvas is not None:
            self._draw_aura_canvas()
        elif self._active_step_idx == 3 and self._fireplace_canvas is not None:
            self._draw_fireplace_canvas()
        else:
            return
        self._canvas_anim_id = self.host.after(28, self._tick_visual_canvas)

    # ==========================================================================
    # STEP 1 (INDEX 0): YOUR STORY (NARRATIVE STORYTELLING + PARALLAX TIMELINE)
    # ==========================================================================
    def build_step1_soundscape(self, parent: ctk.CTkFrame) -> None:
        chapters = self.chapters_data.get("chapters") or []
        ui_views = self.raw_data.get("ui_views") or {}
        profile = ui_views.get("listener_type_summary") or ui_views.get("listener_profile") or {}
        top_song = next(iter(self.top_songs_dict.keys()), "your favorite track")
        top_artist = profile.get("favorite_artist") or "your top artist"
        peak_period = profile.get("favorite_time_of_day") or "the evening"
        first_art = (chapters[0].get("top_artists") or [{}])[0].get("artist_name", top_artist) if chapters else top_artist
        last_art = (chapters[-1].get("top_artists") or [{}])[0].get("artist_name", top_artist) if chapters else top_artist

        # 1. Editorial Narrative Card (Storytelling instead of dry stats)
        story_card = Card(parent)
        story_card.pack(fill="x", padx=6, pady=(0, 10))
        make_label(story_card, "THE NARRATIVE", (theme.FONT_MONO, 10, "bold"), theme.ACCENT).pack(
            anchor="w", padx=20, pady=(14, 2)
        )
        if len(chapters) >= 2 and first_art != last_art:
            headline = f"From {first_art} to {last_art}: How Your Taste Evolved"
            body_txt = (
                f"Your listening story spans {len(chapters)} distinct chapters. "
                f"It opened with a strong connection to {first_art}, then shifted naturally toward {last_art}. "
                f"Most of your music moments happen during {peak_period.lower()}, with \"{top_song}\" standing out as your defining anthem."
            )
        else:
            headline = f"Defined by {top_artist} and Late-Night Soundtracks"
            body_txt = (
                f"Across your history, {top_artist} remained at the center of your rotation. "
                f"Your listening peaks around {peak_period.lower()}, anchored by \"{top_song}\" as your signature track."
            )
        make_label(story_card, headline, (theme.FONT_DISPLAY, 20, "bold"), theme.TEXT, wraplength=960).pack(
            anchor="w", padx=20, pady=(0, 6)
        )
        make_label(story_card, body_txt, theme.FONT_BODY, theme.TEXT_MUTED, wraplength=960).pack(
            anchor="w", padx=20, pady=(0, 12 if self.show_numbers else 16)
        )
        if self.show_numbers:
            total_hrs = float(self.raw_data.get("total_listening_hours", 0.0))
            total_plays = int(self.raw_data.get("total_plays", 0))
            stats_strip = ctk.CTkFrame(story_card, fg_color=theme.SURFACE_ALT, corner_radius=8)
            stats_strip.pack(fill="x", padx=20, pady=(0, 14))
            for idx_s, (k_lbl, v_lbl) in enumerate([
                ("TOTAL HOURS", f"{total_hrs:,.1f} hrs"),
                ("TOTAL PLAYS", f"{total_plays:,}"),
                ("CHAPTERS", f"{len(chapters)}"),
                ("TOP ARTIST", str(top_artist)),
            ]):
                cell = ctk.CTkFrame(stats_strip, fg_color="transparent")
                cell.pack(side="left", expand=True, fill="x", padx=12, pady=8)
                make_label(cell, k_lbl, (theme.FONT_MONO, 10, "bold"), theme.ACCENT).pack(anchor="w")
                make_label(cell, v_lbl, theme.FONT_HEADING, theme.TEXT).pack(anchor="w")

        def _on_era_to_playlist(title: str, tracks: list[dict]) -> None:
            self.active_playlist_title = title
            self.current_playlist = list(tracks)
            self.on_jump_step(2)  # Jump to Step 3 (index 2): Playlist Builder

        self.parallax_view = ParallaxTimelineView(
            parent,
            self.raw_data,
            on_create_playlist=_on_era_to_playlist,
        )
        self.parallax_view.pack(fill="x", padx=4, pady=(0, 10))

        # Section Header for Life Eras Cards below Soundscape
        sec_hdr = ctk.CTkFrame(parent, fg_color="transparent")
        sec_hdr.pack(fill="x", padx=10, pady=(4, 4))
        make_label(
            sec_hdr,
            "Chapters in Detail",
            theme.FONT_HEADING,
            theme.TEXT,
        ).pack(side="left")

        grid = ctk.CTkFrame(parent, fg_color="transparent")
        grid.pack(fill="x", padx=2, pady=2)
        grid.grid_columnconfigure((0, 1), weight=1)

        for idx, ch in enumerate(chapters):
            c_card = Card(grid)
            c_card.grid(row=idx // 2, column=idx % 2, sticky="nsew", padx=6, pady=6)

            hdr = ctk.CTkFrame(c_card, fg_color="transparent")
            hdr.pack(fill="x", padx=16, pady=(14, 4))
            make_label(hdr, f"{ch['title']}", theme.FONT_HEADING, theme.ACCENT, wraplength=320).pack(side="left")
            period_txt = f"{ch['period_label']}  ·  {ch['total_hours']} hrs" if self.show_numbers else ch["period_label"]
            make_label(
                hdr,
                period_txt,
                theme.FONT_SMALL,
                theme.TEXT_MUTED,
            ).pack(side="right")

            arts = " · ".join(a["artist_name"] for a in ch.get("top_artists", [])[:2])
            make_label(
                c_card,
                f"Top Artists: {arts}" if arts else "Listening Phase",
                theme.FONT_SMALL,
                theme.TEXT_MUTED,
            ).pack(fill="x", padx=16, pady=(0, 10))

            anthem = ch.get("anthem_song")
            if anthem:
                ant_row = ctk.CTkFrame(c_card, fg_color=theme.SURFACE_ALT, corner_radius=8)
                ant_row.pack(fill="x", padx=16, pady=(0, 14))
                s_title = anthem["song_name"]
                if len(s_title) > 22:
                    s_title = s_title[:21] + "…"
                make_label(
                    ant_row,
                    f"Anthem: {s_title}" + (f" ({anthem['play_count']}x)" if self.show_numbers else ""),
                    theme.FONT_SMALL,
                    theme.TEXT,
                ).pack(side="left", padx=10, pady=6)
                btns = make_song_action_buttons(
                    ant_row,
                    anthem["song_name"],
                    anthem["artist_name"],
                    anthem.get("spotify_track_uri", ""),
                    anthem.get("spotify_url", ""),
                )
                btns.pack(side="right", padx=8, pady=4)

        # 3. Playful Listening Habits & Insights Card (from privacy_mirror & listening_habit)
        pm = self.privacy or {}
        habit = self.raw_data.get("listening_habit") or {}
        genres_map = self.raw_data.get("top_song_genre_list") or {}
        top_genre = next((g for g in genres_map.keys() if g and g != "Unknown"), "Diverse Mix")
        is_rep = bool(habit.get("is_repeat_listener", False))
        chronotype = pm.get("chronotype_clean") or pm.get("chronotype_label") or "Daytime Focus Listener"
        peak_hr = pm.get("peak_hour_label") or "17:00 – 18:00"
        quiet_win = pm.get("estimated_quiet_window") or "00:00 – 07:00"
        late_pct = pm.get("late_night_pct", 0)
        device = pm.get("primary_device") or "MOBILE"

        habit_card = Card(parent)
        habit_card.pack(fill="x", padx=6, pady=(8, 10))
        make_label(habit_card, "FUN HABIT INSIGHTS", (theme.FONT_MONO, 10, "bold"), theme.ACCENT).pack(
            anchor="w", padx=20, pady=(14, 2)
        )
        make_label(
            habit_card,
            f"You're a {chronotype}",
            theme.FONT_HEADING,
            theme.TEXT,
        ).pack(anchor="w", padx=20, pady=(0, 8))

        h_grid = ctk.CTkFrame(habit_card, fg_color="transparent")
        h_grid.pack(fill="x", padx=14, pady=(0, 14))
        h_grid.grid_columnconfigure((0, 1, 2, 3), weight=1)
        habit_cards = [
            ("PEAK RHYTHM", peak_hr if self.show_numbers else "Most Active Hour", f"Late-night: {late_pct}%" if self.show_numbers else "When music peaks"),
            ("QUIET WINDOW", quiet_win, "Likely sleep / offline hours"),
            ("STYLE", "Repeat Loyalist" if is_rep else "Variety Explorer", f"Diff: {habit.get('percentage_difference', 0):.0f}%" if self.show_numbers else ("Loves replaying favorites" if is_rep else "Always hunting new tracks")),
            ("SIGNATURE", top_genre, f"Primary: {device}"),
        ]
        for c_i, (k_t, v_t, sub_t) in enumerate(habit_cards):
            box = ctk.CTkFrame(h_grid, fg_color=theme.SURFACE_ALT, corner_radius=8)
            box.grid(row=0, column=c_i, sticky="nsew", padx=5, pady=2)
            make_label(box, k_t, (theme.FONT_MONO, 10, "bold"), theme.ACCENT).pack(anchor="w", padx=12, pady=(10, 2))
            make_label(box, str(v_t), theme.FONT_BODY, theme.TEXT).pack(anchor="w", padx=12)
            make_label(box, str(sub_t), theme.FONT_SMALL, theme.TEXT_MUTED, wraplength=200).pack(anchor="w", padx=12, pady=(2, 10))

    # ==========================================================================
    # STEP 3 (INDEX 2): TIME CAPSULE (LOST FAVORITES + OBSESSIONS + DAY REPLAY)
    # ==========================================================================
    def build_step3_time_capsule(self, parent: ctk.CTkFrame) -> None:
        self._gem_bars.clear()
        gems = self.rediscovery.get("forgotten_gems") or []
        burnouts = self.rediscovery.get("burnout_tracks") or []

        cols = ctk.CTkFrame(parent, fg_color="transparent")
        cols.pack(fill="x", pady=(0, 8))
        cols.grid_columnconfigure((0, 1), weight=1)

        # Left Card: Lost Favorites (Forgotten Gems)
        left = Card(cols)
        left.grid(row=0, column=0, sticky="nsew", padx=6, pady=4)
        l_hdr = ctk.CTkFrame(left, fg_color="transparent")
        l_hdr.pack(fill="x", padx=16, pady=(14, 8))
        make_label(l_hdr, "💎 Lost Favorites", theme.FONT_HEADING, theme.ACCENT).pack(
            side="left"
        )
        if gems:
            ctk.CTkButton(
                l_hdr,
                text="🎛️ Open in Mix Studio",
                height=28,
                width=155,
                fg_color=theme.ACCENT,
                hover_color=theme.ACCENT_HOVER,
                text_color=theme.ACCENT_TEXT,
                command=self._open_gems_in_playlist_maker,
            ).pack(side="right")

        max_gem = max((g["gem_score"] for g in gems[:4]), default=1.0) or 1.0
        for idx, g in enumerate(gems[:4], start=1):
            row = ctk.CTkFrame(left, fg_color=theme.SURFACE_ALT, corner_radius=10)
            row.pack(fill="x", padx=14, pady=4)

            top_r = ctk.CTkFrame(row, fg_color="transparent")
            top_r.pack(fill="x", padx=12, pady=(8, 2))
            s_disp = g["song_name"] if len(g["song_name"]) <= 22 else g["song_name"][:21] + "…"
            make_label(top_r, f"#{idx}  {s_disp} — {g['artist_name']}", theme.FONT_BODY).pack(
                side="left"
            )
            make_song_action_buttons(
                top_r, g["song_name"], g["artist_name"], g.get("spotify_track_uri", ""), g.get("spotify_url", "")
            ).pack(side="right")

            ratio = min(1.0, max(0.15, g["gem_score"] / max_gem))
            lbl_r = ctk.CTkFrame(row, fg_color="transparent")
            lbl_r.pack(fill="x", padx=12)
            make_label(
                lbl_r,
                f"Peak: {g['peak_month']} ({g['play_count']}x) · Dormant {g['days_dormant']}d",
                theme.FONT_SMALL,
                theme.TEXT_MUTED,
            ).pack(side="left")
            make_label(lbl_r, f"Nostalgia: {int(round(ratio * 100))}%", theme.FONT_SMALL, theme.ACCENT).pack(
                side="right"
            )

            pbar = ctk.CTkProgressBar(row, height=6, progress_color=theme.ACCENT, fg_color=theme.SURFACE)
            pbar.pack(fill="x", padx=12, pady=(3, 8))
            pbar.set(ratio)
            self._gem_bars.append((pbar, ratio))

        # Right Card: One-Month Obsessions (Burnout Tracks)
        right = Card(cols)
        right.grid(row=0, column=1, sticky="nsew", padx=6, pady=4)
        make_label(right, "🔥 One-Month Obsessions", theme.FONT_HEADING, "#FBBF24").pack(
            anchor="w", padx=16, pady=(14, 8)
        )

        for idx, b in enumerate(burnouts[:4], start=1):
            row = ctk.CTkFrame(right, fg_color=theme.SURFACE_ALT, corner_radius=10)
            row.pack(fill="x", padx=14, pady=4)

            top_r = ctk.CTkFrame(row, fg_color="transparent")
            top_r.pack(fill="x", padx=12, pady=(8, 2))
            s_disp = b["song_name"] if len(b["song_name"]) <= 22 else b["song_name"][:21] + "…"
            make_label(top_r, f"#{idx}  {s_disp} — {b['artist_name']}", theme.FONT_BODY).pack(
                side="left"
            )
            make_song_action_buttons(
                top_r, b["song_name"], b["artist_name"], b.get("spotify_track_uri", ""), b.get("spotify_url", "")
            ).pack(side="right")

            lbl_r = ctk.CTkFrame(row, fg_color="transparent")
            lbl_r.pack(fill="x", padx=12)
            make_label(
                lbl_r,
                f"Month: {b['peak_month']} ({b['play_count']}x total)",
                theme.FONT_SMALL,
                theme.TEXT_MUTED,
            ).pack(side="left")
            make_label(
                lbl_r,
                f"1-Month Share: {b['concentration_pct']}%",
                theme.FONT_SMALL,
                "#FBBF24",
            ).pack(side="right")

            pbar = ctk.CTkProgressBar(row, height=6, progress_color="#FBBF24", fg_color=theme.SURFACE)
            pbar.pack(fill="x", padx=10, pady=(3, 8))
            ratio = min(1.0, max(0.15, b["concentration_pct"] / 100.0))
            pbar.set(ratio)
            self._gem_bars.append((pbar, ratio))

        # Bottom Section: 24-Hour Day Time-Travel & Personal Memory Diary
        self._build_day_capsule_section(parent)

    def _build_day_capsule_section(self, parent: ctk.CTkFrame) -> None:
        days = self.day_capsules
        if not days:
            return
        top_card = Card(parent)
        top_card.pack(fill="x", padx=6, pady=(6, 6))

        bar = ctk.CTkFrame(top_card, fg_color="transparent")
        bar.pack(fill="x", padx=16, pady=10)
        make_label(bar, "🕰️ Day Time-Travel:", theme.FONT_HEADING, theme.ACCENT).pack(
            side="left", padx=(0, 10)
        )

        day_labels = [f"{d['date']} ({d['weekday'][:3]}) — {d['total_hours']} hrs · {d['dominant_artist']}" for d in days]
        self.day_menu = ctk.CTkOptionMenu(
            bar,
            values=day_labels,
            width=330,
            fg_color=theme.SURFACE_ALT,
            button_color=theme.BORDER,
            command=lambda choice: self._render_day_capsule(day_labels.index(choice) if choice in day_labels else 0),
        )
        self.day_menu.set(day_labels[0])
        self.day_menu.pack(side="left", padx=6)

        ctk.CTkButton(
            bar,
            text="🎲 Random Day",
            height=30,
            width=135,
            fg_color=theme.ACCENT,
            hover_color=theme.ACCENT_HOVER,
            text_color=theme.ACCENT_TEXT,
            command=lambda: self._pick_random_day(day_labels),
        ).pack(side="right")

        self.day_body_frame = ctk.CTkFrame(top_card, fg_color="transparent")
        self.day_body_frame.pack(fill="x", padx=12, pady=(0, 12))
        self._render_day_capsule(0)

    def _pick_random_day(self, day_labels: list[str]) -> None:
        if not day_labels:
            return
        idx = random.randrange(len(day_labels))
        self.day_menu.set(day_labels[idx])
        self._render_day_capsule(idx)

    def _render_day_capsule(self, idx: int) -> None:
        for child in self.day_body_frame.winfo_children():
            child.destroy()

        d = self.day_capsules[idx]
        date_key = d["date"]

        split = ctk.CTkFrame(self.day_body_frame, fg_color="transparent")
        split.pack(fill="x")
        split.grid_columnconfigure(0, weight=3)
        split.grid_columnconfigure(1, weight=2)

        left_c = ctk.CTkFrame(split, fg_color=theme.SURFACE_ALT, corner_radius=10)
        left_c.grid(row=0, column=0, sticky="nsew", padx=4, pady=2)
        make_label(
            left_c,
            f"📅 {d['date']} ({d['weekday']})   ·   Active {d['first_play_time']} → {d['last_play_time']}   ·   {d['total_hours']} hrs",
            theme.FONT_BODY,
            theme.ACCENT,
        ).pack(anchor="w", padx=12, pady=(8, 2))

        fig = Figure(figsize=(5.2, 1.65), dpi=100, facecolor=theme.SURFACE_ALT)
        ax = fig.add_subplot(111)
        ax.set_facecolor(theme.SURFACE_ALT)
        h_mins = d.get("hourly_minutes") or [0.0] * 24
        cols = ["#FBBF24" if 0 <= h < 5 else "#1DB954" for h in range(24)]
        ax.bar(range(24), h_mins, color=cols, alpha=0.88)
        ax.set_xticks(range(0, 24, 3))
        ax.set_xticklabels([f"{h:02d}:00" for h in range(0, 24, 3)], fontsize=7.5, color=theme.TEXT_MUTED)
        ax.set_ylabel("Mins", fontsize=8, color=theme.TEXT_MUTED)
        ax.tick_params(axis="y", labelcolor=theme.TEXT_MUTED, labelsize=7.5)
        for sp in ax.spines.values():
            sp.set_color(theme.BORDER)
        fig.tight_layout()

        cw = FigureCanvasTkAgg(fig, master=left_c)
        cw.draw()
        cw.get_tk_widget().pack(fill="x", padx=8, pady=2)

        note_row = ctk.CTkFrame(left_c, fg_color="transparent")
        note_row.pack(fill="x", padx=10, pady=(4, 8))
        self.diary_entry = ctk.CTkEntry(
            note_row,
            placeholder_text=f"✍️ Write a personal memory note for {date_key} (e.g. Exam night, trip with friends...)",
        )
        self.diary_entry.pack(side="left", fill="x", expand=True, padx=(0, 8))
        _enable_entry_shortcuts(self.diary_entry)
        existing_note = self._journal.get(date_key, "")
        if existing_note:
            self.diary_entry.insert(0, existing_note)

        self.diary_save_btn = ctk.CTkButton(
            note_row,
            text="💾 Save Note",
            width=105,
            fg_color=theme.ACCENT,
            hover_color=theme.ACCENT_HOVER,
            text_color=theme.ACCENT_TEXT,
            command=lambda k=date_key: self._save_day_note(k),
        )
        self.diary_save_btn.pack(side="right")

        right_c = ctk.CTkFrame(split, fg_color=theme.SURFACE_ALT, corner_radius=10)
        right_c.grid(row=0, column=1, sticky="nsew", padx=4, pady=2)
        make_label(right_c, f"🎧 Soundtrack on {date_key}", theme.FONT_BODY, theme.ACCENT).pack(
            anchor="w", padx=12, pady=(8, 4)
        )
        for ev in d.get("events", [])[:4]:
            erow = ctk.CTkFrame(right_c, fg_color=theme.SURFACE, corner_radius=6)
            erow.pack(fill="x", padx=10, pady=3)
            s_disp = ev["song_name"] if len(ev["song_name"]) <= 18 else ev["song_name"][:17] + "…"
            make_label(erow, f"{ev['time']}  {s_disp}", theme.FONT_SMALL, theme.TEXT).pack(
                side="left", padx=8, pady=5
            )
            make_song_action_buttons(erow, ev["song_name"], ev["artist_name"], fallback_url=ev.get("spotify_url", "")).pack(
                side="right", padx=4, pady=2
            )

    def _save_day_note(self, date_key: str) -> None:
        txt = self.diary_entry.get().strip()
        if txt:
            self._journal[date_key] = txt
        else:
            self._journal.pop(date_key, None)
        _save_journal(self._journal)
        self.diary_save_btn.configure(text="✓ Saved!")
        self.host.after(1500, lambda: self.diary_save_btn.configure(text="💾 Save Note"))

    def _open_gems_in_playlist_maker(self) -> None:
        self.active_playlist_title = "Lost Favorites (Time Capsule)"
        self.current_playlist = list(self.rediscovery.get("forgotten_gems") or [])
        self.on_jump_step(5)

    # ==========================================================================
    # STEP 4 (INDEX 3): SONIC AURA (60-FPS ANIMATED AURA CANVAS + RADAR + PNG)
    # ==========================================================================
    def build_step4_sonic_aura(self, parent: ctk.CTkFrame) -> None:
        self._radar_bars.clear()
        p = self.privacy
        radar = p.get("radar_axes") or {
            "Loyalty": 70.0,
            "Diversity": 59.0,
            "Night Owl": 35.0,
            "Routine Stability": 75.0,
            "Focus Endurance": 80.0,
        }

        # Top 60-FPS Animated Aura Banner Canvas
        aura_card = Card(parent)
        aura_card.pack(fill="x", padx=6, pady=(0, 8))
        self._aura_canvas = tk.Canvas(
            aura_card, width=980, height=120, highlightthickness=0, bg=theme.SURFACE
        )
        self._aura_canvas.pack(fill="x", padx=10, pady=8)
        self._draw_aura_canvas()

        # Center Visual Split: 5-Axis Radar Chart + Clearly Explained DNA Bars
        lower = ctk.CTkFrame(parent, fg_color="transparent")
        lower.pack(fill="both", expand=True, pady=2)
        lower.grid_columnconfigure(0, weight=3)
        lower.grid_columnconfigure(1, weight=2)

        chart_card = Card(lower)
        chart_card.grid(row=0, column=0, sticky="nsew", padx=5, pady=4)

        fig = Figure(figsize=(6.4, 3.1), dpi=100, facecolor=theme.SURFACE)
        ax_radar = fig.add_subplot(121, polar=True)
        ax_radar.set_facecolor("#101211")
        categories = list(radar.keys())
        values = [float(radar[k]) for k in categories]
        N = len(categories)
        angles = [n / float(N) * 2 * math.pi for n in range(N)]
        values_closed = values + values[:1]
        angles_closed = angles + angles[:1]

        ax_radar.set_theta_offset(math.pi / 2)
        ax_radar.set_theta_direction(-1)
        ax_radar.set_xticks(angles)
        ax_radar.set_xticklabels(categories, color="#F5F7F6", fontsize=8, fontweight="bold")
        ax_radar.set_ylim(0, 100)
        ax_radar.set_yticks([25, 50, 75, 100])
        ax_radar.set_yticklabels(["25", "50", "75", ""], color="#6B7280", fontsize=6.5)
        ax_radar.grid(color="#2D3530", linewidth=0.8)
        ax_radar.spines["polar"].set_color("#1DB954")
        ax_radar.plot(angles_closed, values_closed, color="#1DB954", linewidth=2.2, marker="o", markersize=4)
        ax_radar.fill(angles_closed, values_closed, color="#1DB954", alpha=0.28)
        ax_radar.set_title("5-Axis Sonic Aura Radar", color="#1DB954", fontsize=9.5, fontweight="bold", pad=12)

        ax_bar = fig.add_subplot(122)
        ax_bar.set_facecolor(theme.SURFACE)
        hourly = p.get("hourly_distribution") or [0.0] * 24
        cols = ["#FBBF24" if 0 <= h < 5 else "#1DB954" for h in range(24)]
        ax_bar.bar(range(24), hourly, color=cols, alpha=0.88)
        ax_bar.set_xticks(range(0, 24, 4))
        ax_bar.set_xticklabels([f"{h:02d}h" for h in range(0, 24, 4)], fontsize=8, color=theme.TEXT_MUTED)
        ax_bar.set_ylabel("% of Plays", fontsize=8, color=theme.TEXT_MUTED)
        ax_bar.tick_params(axis="y", labelcolor=theme.TEXT_MUTED, labelsize=8)
        ax_bar.set_title("24-Hour Rhythm (Gold = After Midnight)", color="#34D399", fontsize=9.0, fontweight="bold", pad=10)
        for spine in ax_bar.spines.values():
            spine.set_color(theme.BORDER)
        fig.tight_layout()

        c_widget = FigureCanvasTkAgg(fig, master=chart_card)
        c_widget.draw()
        c_widget.get_tk_widget().pack(fill="both", expand=True, padx=10, pady=10)

        right_card = Card(lower)
        right_card.grid(row=0, column=1, sticky="nsew", padx=5, pady=4)
        make_label(right_card, "🧬 Sonic DNA Breakdown", theme.FONT_HEADING, theme.ACCENT).pack(
            anchor="w", padx=16, pady=(12, 6)
        )

        bar_meanings = {
            "Loyalty": ("Artist Loyalty (Top 10 Share)", "#1DB954"),
            "Diversity": ("Musical Variety (Artist Spread)", "#34D399"),
            "Night Owl": ("Late-Night Energy (22:00–05:00)", "#FBBF24"),
            "Routine Stability": ("Daily Rhythm Consistency", "#10B981"),
            "Focus Endurance": ("Full-Song Completion", "#6EE7B7"),
        }
        for k, val in radar.items():
            desc_lbl, bcol = bar_meanings.get(k, (k, "#1DB954"))
            r_box = ctk.CTkFrame(right_card, fg_color="transparent")
            r_box.pack(fill="x", padx=16, pady=4)
            lbl_row = ctk.CTkFrame(r_box, fg_color="transparent")
            lbl_row.pack(fill="x")
            make_label(lbl_row, desc_lbl, theme.FONT_SMALL, theme.TEXT).pack(side="left")
            human_lvl = "Very Strong" if val >= 75 else ("Balanced" if val >= 45 else "Gentle")
            make_label(lbl_row, f"{val:.0f}%" if self.show_numbers else human_lvl, theme.FONT_SMALL, bcol).pack(side="right")
            pbar = ctk.CTkProgressBar(r_box, height=7, progress_color=bcol, fg_color=theme.SURFACE_ALT)
            pbar.pack(fill="x", pady=(2, 0))
            pbar.set(val / 100.0)
            self._radar_bars.append((pbar, val / 100.0))

        exp_row = ctk.CTkFrame(right_card, fg_color="transparent")
        exp_row.pack(fill="x", padx=16, pady=(14, 12))
        attach_colorful_click_fx(ctk.CTkButton(
            exp_row,
            text="🪪 Clean Soundtrack Passport (.PNG)",
            height=38,
            fg_color=theme.ACCENT,
            hover_color=theme.ACCENT_HOVER,
            text_color=theme.ACCENT_TEXT,
            font=theme.FONT_HEADING,
            command=self._export_clean_passport_png,
        )).pack(fill="x", pady=(0, 6))

        attach_colorful_click_fx(ctk.CTkButton(
            exp_row,
            text="📊 Full Analytics Card (.PNG)",
            height=30,
            fg_color=theme.SURFACE_ALT,
            hover_color=theme.BORDER,
            text_color=theme.TEXT_MUTED,
            font=theme.FONT_SMALL,
            command=self._export_persona_png,
        )).pack(fill="x")

    def _export_clean_passport_png(self) -> None:
        """Minimalist, zero-clutter shareable Soundtrack Passport card (no dense numbers or complex charts)."""
        path = filedialog.asksaveasfilename(
            title="Save Clean Soundtrack Passport (.png)",
            defaultextension=".png",
            initialfile="seesong_soundtrack_passport.png",
            filetypes=[("PNG Image", "*.png")],
        )
        if not path:
            return
        try:
            from PIL import Image as PILImage
            from services.media_service import fetch_verified_media

            p = self.privacy
            clean_chrono = _strip_emojis(p.get("chronotype_clean") or p.get("chronotype_title") or "Daytime Focus Listener")
            clean_explorer = _strip_emojis(p.get("explorer_clean") or p.get("explorer_label") or "Balanced Explorer")
            top_artists = list((self.raw_data.get("top_song_artist_list") or {}).keys())[:3]
            top_song = next(iter((self.raw_data.get("top_song_list") or {}).keys()), "My Signature Song")
            top_song_art = ((self.raw_data.get("top_song_list") or {}).get(top_song) or {}).get("artist_name", "")

            zones = self.vibe.get("zones") or []
            night_sig = next((z.get("signature_song") for z in zones if z.get("zone_id") == "night_emotion"), None)
            night_line = f"{night_sig['song_name']} — {night_sig['artist_name']}" if night_sig else f"{top_song} — {top_song_art}"

            media = fetch_verified_media(top_song, top_song_art, allow_network=True)
            cover_path = media.get("cover_path") or ""

            fig = Figure(figsize=(5.4, 8.2), dpi=160, facecolor="#0E110F")
            ax = fig.add_axes([0, 0, 1, 1])
            ax.set_facecolor("#0E110F")
            ax.set_xlim(0, 100)
            ax.set_ylim(0, 150)
            ax.set_axis_off()

            card = FancyBboxPatch(
                (5, 5), 90, 140,
                boxstyle="round,pad=0.6,rounding_size=5.0",
                facecolor="#161A17", edgecolor="#1DB954", linewidth=2.2,
            )
            ax.add_patch(card)

            ax.text(50, 138, "S E E S O N G   ·   P A S S P O R T", fontsize=10, fontweight="bold",
                    color="#1DB954", ha="center", va="center")

            # Album Art Centerpiece
            if cover_path and Path(cover_path).exists():
                im = PILImage.open(cover_path).convert("RGB").resize((360, 360))
                ax.imshow(im, extent=(21, 79, 76, 132), aspect="auto", zorder=3)
                art_frame = FancyBboxPatch(
                    (20.5, 75.5), 59, 57,
                    boxstyle="round,pad=0.3,rounding_size=2.0",
                    facecolor="none", edgecolor="#1DB954", linewidth=2.0, zorder=4,
                )
                ax.add_patch(art_frame)
            else:
                ph = FancyBboxPatch(
                    (21, 76), 58, 56,
                    boxstyle="round,pad=0.3,rounding_size=3.0",
                    facecolor="#212623", edgecolor="#1DB954", linewidth=1.8,
                )
                ax.add_patch(ph)
                ax.text(50, 104, "SEESONG", fontsize=18, fontweight="bold", color="#1DB954", ha="center", va="center")

            # Minimalist Identity Headline (No clutter!)
            ax.text(50, 67, clean_chrono.upper(), fontsize=14.5, fontweight="bold", color="#F5F7F6", ha="center")
            ax.text(50, 61, f"\"{clean_explorer} · Peak vibe at {p.get('peak_hour_label', '17:00')}\"",
                    fontsize=9.2, color="#9CA8A1", ha="center", style="italic")

            # Signature Soundtrack
            pill1 = FancyBboxPatch((12, 43), 76, 12.5, boxstyle="round,pad=0.3,rounding_size=2.2",
                                   facecolor="#1E2420", edgecolor="#2D3530", linewidth=1.0)
            ax.add_patch(pill1)
            ax.text(16, 51.5, "SIGNATURE TRACK", fontsize=7.5, fontweight="bold", color="#1DB954")
            ax.text(16, 46.2, f"{top_song[:32]}  —  {top_song_art[:22]}", fontsize=9.8, fontweight="bold", color="#F5F7F6")

            pill2 = FancyBboxPatch((12, 27.5), 76, 12.5, boxstyle="round,pad=0.3,rounding_size=2.2",
                                   facecolor="#1E2420", edgecolor="#2D3530", linewidth=1.0)
            ax.add_patch(pill2)
            ax.text(16, 36.0, "2 AM SOUL ANTHEM", fontsize=7.5, fontweight="bold", color="#FBBF24")
            ax.text(16, 30.8, night_line[:44], fontsize=9.5, fontweight="bold", color="#F5F7F6")

            ax.text(50, 19.5, "CORE ARTISTS", fontsize=7.8, fontweight="bold", color="#9CA8A1", ha="center")
            ax.text(50, 14.5, "   ·   ".join(top_artists) if top_artists else "-",
                    fontsize=10.5, fontweight="bold", color="#34D399", ha="center")
            ax.text(50, 8.5, "See Your Life Through Songs", fontsize=8, color="#6B7280", ha="center")

            fig.savefig(path, dpi=160, bbox_inches="tight", facecolor="#0E110F")
            messagebox.showinfo("Saved", f"Clean Soundtrack Passport saved to:\n{path}")
        except Exception as exc:
            messagebox.showerror("Export Error", f"Could not save Passport card:\n{exc}")

    def _draw_aura_canvas(self) -> None:
        c = self._aura_canvas
        if c is None or not c.winfo_exists():
            return
        c.delete("all")
        w = max(920, c.winfo_width())
        h = 110
        p = self.privacy

        cx, cy = 72, h / 2
        ring_cols = ("#1DB954", "#34D399", "#10B981", "#FBBF24")
        for idx, col in enumerate(ring_cols):
            r = 20 + idx * 8 + math.sin(self._vibe_phase + idx * 0.9) * 3.5
            c.create_oval(cx - r, cy - r, cx + r, cy + r, outline=col, width=2)
        c.create_text(cx, cy, text="🧬", fill="#FFFFFF", font=("Segoe UI", 20))

        c.create_text(
            142, 22, anchor="nw",
            text=p.get("chronotype_title", "Daytime Focus Listener"),
            fill="#1DB954", font=("Segoe UI", 17, "bold")
        )
        c.create_text(
            142, 56, anchor="nw",
            text=f"😴 Quiet Hours: {p.get('estimated_quiet_window', '00:00 – 07:00')}     ·     "
                 f"⚡ Peak Hour: {p.get('peak_hour_label', '17:00 – 18:00')}     ·     "
                 f"🌙 Late-Night: {p.get('late_night_pct', 0)}%     ·     "
                 f"📱 {p.get('primary_device', 'ANDROID')}",
            fill="#F5F7F6", font=("Segoe UI", 11)
        )

    def _export_persona_png(self) -> None:
        path = filedialog.asksaveasfilename(
            title="Save Seesong Sonic Aura Card (.png)",
            defaultextension=".png",
            initialfile="seesong_sonic_aura_card.png",
            filetypes=[("PNG Image", "*.png")],
        )
        if not path:
            return
        try:
            p = self.privacy
            radar = p.get("radar_axes") or {
                "Loyalty": 70.0,
                "Diversity": 59.0,
                "Night Owl": 35.0,
                "Routine Stability": 75.0,
                "Focus Endurance": 80.0,
            }
            total_hrs = self.raw_data.get("total_listening_hours", 0.0)
            total_plays = self.raw_data.get("total_plays", 0)
            top_artists = list((self.raw_data.get("top_song_artist_list") or {}).keys())[:3]

            fig = Figure(figsize=(11.0, 6.2), dpi=160, facecolor="#101211")
            gs = fig.add_gridspec(2, 2, width_ratios=[1.25, 1.0], height_ratios=[1.1, 0.9], hspace=0.32, wspace=0.22)

            ax_info = fig.add_subplot(gs[:, 0])
            ax_info.set_facecolor("#181B19")
            ax_info.set_xlim(0, 100)
            ax_info.set_ylim(0, 100)
            ax_info.set_axis_off()

            card_border = FancyBboxPatch(
                (1.5, 1.5), 97, 97,
                boxstyle="round,pad=0.5,rounding_size=3.0",
                facecolor="#181B19", edgecolor="#1DB954", linewidth=2.2,
            )
            ax_info.add_patch(card_border)

            hdr_pill = FancyBboxPatch(
                (6, 87), 88, 7.5,
                boxstyle="round,pad=0.3,rounding_size=2.0",
                facecolor="#212623", edgecolor="#1DB954", linewidth=1.4,
            )
            ax_info.add_patch(hdr_pill)
            ax_info.text(50, 90.8, "SEESONG  ·  SONIC AURA & LIFE RHYTHM CARD", fontsize=12, fontweight="bold",
                         color="#1DB954", ha="center", va="center")

            clean_chrono = _strip_emojis(p.get("chronotype_clean") or p.get("chronotype_title") or "Daytime Focus Listener")
            clean_explorer = _strip_emojis(p.get("explorer_clean") or p.get("explorer_label") or "Balanced Explorer")

            ax_info.text(7, 79.5, clean_chrono.upper(), fontsize=16, fontweight="bold", color="#F5F7F6")
            ax_info.text(7, 74.0, f"Style: {clean_explorer}   |   {total_hrs:,.1f} Hrs ({total_plays:,} Plays)",
                         fontsize=9.5, color="#9CA8A1")

            stat_boxes = [
                (7, 59, "QUIET / SLEEP WINDOW", str(p.get("estimated_quiet_window", "00:00 - 07:00")), "#1DB954"),
                (53, 59, "PEAK ACTIVE HOUR", str(p.get("peak_hour_label", "17:00 - 18:00")), "#34D399"),
                (7, 46, "AFTER-MIDNIGHT (00-05h)", f"{p.get('late_night_hours', 0)} hrs ({p.get('late_night_pct', 0)}%)", "#FBBF24"),
                (53, 46, "PRIMARY DEVICE", f"{p.get('primary_device', 'ANDROID')} ({p.get('distinct_artists', 0)} Artists)", "#10B981"),
            ]
            for bx, by, blbl, bval, bcol in stat_boxes:
                bpatch = FancyBboxPatch(
                    (bx, by), 40, 10.5,
                    boxstyle="round,pad=0.2,rounding_size=1.5",
                    facecolor="#212623", edgecolor=bcol, linewidth=1.2,
                )
                ax_info.add_patch(bpatch)
                ax_info.text(bx + 3, by + 7.2, blbl, fontsize=7.5, fontweight="bold", color="#9CA8A1")
                ax_info.text(bx + 3, by + 2.5, _strip_emojis(bval), fontsize=10.5, fontweight="bold", color=bcol)

            bar_cols = ["#1DB954", "#34D399", "#FBBF24", "#10B981", "#6EE7B7"]
            for idx, (k, val) in enumerate(radar.items()):
                by = 38.0 - idx * 6.2
                ax_info.text(7, by, k, fontsize=8.8, fontweight="bold", color="#E5E7EB", va="center")
                bg_bar = FancyBboxPatch((36, by - 1.4), 46, 2.8, boxstyle="round,pad=0.1,rounding_size=1.0",
                                        facecolor="#2D3530", edgecolor="none")
                ax_info.add_patch(bg_bar)
                fill_w = max(2.0, 46.0 * (float(val) / 100.0))
                fg_bar = FancyBboxPatch((36, by - 1.4), fill_w, 2.8, boxstyle="round,pad=0.1,rounding_size=1.0",
                                        facecolor=bar_cols[idx % len(bar_cols)], edgecolor="none")
                ax_info.add_patch(fg_bar)
                ax_info.text(85, by, f"{val:.0f}%", fontsize=8.8, fontweight="bold",
                             color=bar_cols[idx % len(bar_cols)], va="center")

            top_art_str = ", ".join(top_artists) if top_artists else "-"
            ax_info.text(7, 7.5, f"Signature Artists: {top_art_str}", fontsize=8.5, fontweight="bold", color="#1DB954")
            ax_info.text(7, 3.8, "Seesong  ·  See Your Life Through Songs (100% Local-First)",
                         fontsize=7.5, color="#6B7280")

            ax_rad = fig.add_subplot(gs[0, 1], polar=True)
            ax_rad.set_facecolor("#181B19")
            cats = list(radar.keys())
            vals = [float(radar[k]) for k in cats]
            N = len(cats)
            angs = [n / float(N) * 2 * math.pi for n in range(N)]
            vals_c = vals + vals[:1]
            angs_c = angs + angs[:1]
            ax_rad.set_theta_offset(math.pi / 2)
            ax_rad.set_theta_direction(-1)
            ax_rad.set_xticks(angs)
            ax_rad.set_xticklabels(cats, color="#E5E7EB", fontsize=8, fontweight="bold")
            ax_rad.set_ylim(0, 100)
            ax_rad.set_yticks([25, 50, 75, 100])
            ax_rad.set_yticklabels(["", "50", "", ""], color="#6B7280", fontsize=7)
            ax_rad.grid(color="#2D3530", linewidth=0.8)
            ax_rad.spines["polar"].set_color("#1DB954")
            ax_rad.plot(angs_c, vals_c, color="#1DB954", linewidth=2.2, marker="o", markersize=4)
            ax_rad.fill(angs_c, vals_c, color="#1DB954", alpha=0.32)
            ax_rad.set_title("5-AXIS SONIC AURA RADAR", color="#1DB954", fontsize=10, fontweight="bold", pad=12)

            ax_hr = fig.add_subplot(gs[1, 1])
            ax_hr.set_facecolor("#181B19")
            hourly = p.get("hourly_distribution") or [0.0] * 24
            h_cols = ["#FBBF24" if 0 <= h < 5 else "#1DB954" for h in range(24)]
            ax_hr.bar(range(24), hourly, color=h_cols, alpha=0.9)
            ax_hr.set_xticks(range(0, 24, 3))
            ax_hr.set_xticklabels([f"{h:02d}:00" for h in range(0, 24, 3)], fontsize=7.5, color="#9CA8A1")
            ax_hr.set_ylabel("% Plays", fontsize=8, color="#9CA8A1")
            ax_hr.tick_params(axis="y", labelcolor="#9CA8A1", labelsize=7.5)
            ax_hr.set_title("24-HOUR RHYTHM (GOLD = 00:00-05:00)", color="#34D399",
                            fontsize=9.5, fontweight="bold", pad=8)
            for sp in ax_hr.spines.values():
                sp.set_color("#2D3530")

            fig.savefig(path, dpi=160, bbox_inches="tight", facecolor="#101211")
            messagebox.showinfo("Saved", f"Seesong Sonic Aura Card saved to:\n{path}")
        except Exception as exc:
            messagebox.showerror("Export Error", f"Could not save PNG card:\n{exc}")

    # ==========================================================================
    # STEP 5 (INDEX 4): VIBE DECODER (CLEAN VISUAL MOOD TIMELINE)
    # ==========================================================================
    def build_step5_vibe_decoder(self, parent: ctk.CTkFrame) -> None:
        self._vibe_bars.clear()
        zones = self.vibe.get("zones") or []
        loops = self.vibe.get("comfort_loops") or []
        anchors = self.markov.get("anchors") or []

        # 1. Top 60-FPS Animated 24-Hour Emotional Mood Wave Canvas
        wave_card = Card(parent)
        wave_card.pack(fill="x", padx=6, pady=(0, 8))

        hdr = ctk.CTkFrame(wave_card, fg_color="transparent")
        hdr.pack(fill="x", padx=16, pady=(10, 2))
        make_label(
            hdr,
            "🔮 24-Hour Mood Wave",
            theme.FONT_HEADING,
            theme.ACCENT,
        ).pack(side="left")
        make_label(
            hdr,
            "Click any hour on the wave to inspect your mood zone",
            theme.FONT_SMALL,
            theme.TEXT_MUTED,
        ).pack(side="right")

        self._vibe_canvas = tk.Canvas(
            wave_card, width=980, height=138, highlightthickness=0, bg=theme.SURFACE, cursor="hand2"
        )
        self._vibe_canvas.pack(fill="x", padx=12, pady=(2, 10))
        self._vibe_canvas.bind("<Button-1>", self._on_vibe_canvas_click)
        self._draw_vibe_wave_canvas()

        # 2. Four Clean Mood Zone Cards (2x2 Grid — No Wall of Text!)
        z_grid = ctk.CTkFrame(parent, fg_color="transparent")
        z_grid.pack(fill="x", padx=2, pady=4)
        z_grid.grid_columnconfigure((0, 1), weight=1)

        clean_zone_colors = ["#34D399", "#FBBF24", "#1DB954", "#10B981"]
        for idx, z in enumerate(zones):
            zcol = clean_zone_colors[idx % len(clean_zone_colors)]
            zcard = ctk.CTkFrame(
                z_grid, fg_color=theme.SURFACE, corner_radius=12, border_width=1, border_color=theme.BORDER
            )
            zcard.grid(row=idx // 2, column=idx % 2, sticky="nsew", padx=6, pady=5)

            top_r = ctk.CTkFrame(zcard, fg_color="transparent")
            top_r.pack(fill="x", padx=16, pady=(12, 4))
            make_label(top_r, z["title"], theme.FONT_HEADING, zcol).pack(side="left")
            make_label(top_r, f"🕒 {z['time_window']}", theme.FONT_SMALL, theme.TEXT_MUTED).pack(side="right")

            lbl_r = ctk.CTkFrame(zcard, fg_color="transparent")
            lbl_r.pack(fill="x", padx=16)
            zone_story = "Your strongest time of day" if z["share_pct"] >= 30 else ("Regular listening mood" if z["share_pct"] >= 18 else "Occasional quiet moments")
            make_label(lbl_r, "Share of Your 24h Listening:" if self.show_numbers else zone_story, theme.FONT_SMALL, theme.TEXT_MUTED).pack(side="left")
            make_label(lbl_r, f"{z['share_pct']}% ({z['hours']} hrs)" if self.show_numbers else "", theme.FONT_SMALL, zcol).pack(side="right")

            pbar = ctk.CTkProgressBar(zcard, height=7, progress_color=zcol, fg_color=theme.SURFACE_ALT)
            pbar.pack(fill="x", padx=16, pady=(3, 8))
            ratio = min(1.0, max(0.05, z["share_pct"] / 100.0))
            pbar.set(ratio)
            self._vibe_bars.append((pbar, ratio))

            sig = z.get("signature_song")
            if sig:
                s_row = ctk.CTkFrame(zcard, fg_color=theme.SURFACE_ALT, corner_radius=8)
                s_row.pack(fill="x", padx=16, pady=(0, 12))
                s_disp = sig["song_name"] if len(sig["song_name"]) <= 22 else sig["song_name"][:21] + "…"
                make_label(
                    s_row,
                    f"🎵 {s_disp} — {sig['artist_name']} ({sig['plays']}x)",
                    theme.FONT_SMALL,
                    theme.TEXT,
                ).pack(side="left", padx=10, pady=6)
                make_song_action_buttons(
                    s_row,
                    sig["song_name"],
                    sig["artist_name"],
                    sig.get("spotify_track_uri", ""),
                    sig.get("spotify_url", ""),
                ).pack(side="right", padx=6, pady=4)

        # 3. Bottom Split: Single-Day Repeat Loops + Instinctive Song Pairs (Clean 1-Line Rows)
        bottom_split = ctk.CTkFrame(parent, fg_color="transparent")
        bottom_split.pack(fill="x", padx=2, pady=4)
        bottom_split.grid_columnconfigure((0, 1), weight=1)

        loop_card = Card(bottom_split)
        loop_card.grid(row=0, column=0, sticky="nsew", padx=6, pady=4)
        make_label(
            loop_card,
            "🔁 Single-Day Comfort Loops",
            theme.FONT_HEADING,
            "#FBBF24",
        ).pack(anchor="w", padx=16, pady=(12, 6))

        for lp in loops[:4]:
            lrow = ctk.CTkFrame(loop_card, fg_color=theme.SURFACE_ALT, corner_radius=8)
            lrow.pack(fill="x", padx=14, pady=4)
            s_disp = lp["song_name"] if len(lp["song_name"]) <= 18 else lp["song_name"][:17] + "…"
            make_label(
                lrow,
                f"📅 {lp['date']} ({lp['repeats_in_one_day']}x)  ·  🎵 {s_disp}",
                theme.FONT_SMALL,
                theme.TEXT,
            ).pack(side="left", padx=10, pady=8)
            make_song_action_buttons(
                lrow, lp["song_name"], lp["artist_name"], lp.get("spotify_track_uri", ""), lp.get("spotify_url", "")
            ).pack(side="right", padx=6, pady=4)

        pair_card = Card(bottom_split)
        pair_card.grid(row=0, column=1, sticky="nsew", padx=6, pady=4)
        make_label(
            pair_card,
            "🔗 Instinctive Song Chains",
            theme.FONT_HEADING,
            theme.ACCENT,
        ).pack(anchor="w", padx=16, pady=(12, 6))

        for a in anchors[:4]:
            prow = ctk.CTkFrame(pair_card, fg_color=theme.SURFACE_ALT, corner_radius=8)
            prow.pack(fill="x", padx=14, pady=4)
            s1 = a["song_name"] if len(a["song_name"]) <= 13 else a["song_name"][:12] + "…"
            s2 = a["top_next_song"] if len(a["top_next_song"]) <= 13 else a["top_next_song"][:12] + "…"
            make_label(
                prow,
                f"🎵 {s1}  ➔  {s2}  ({a['top_probability_pct']:.0f}%)",
                theme.FONT_SMALL,
                theme.TEXT,
            ).pack(side="left", padx=10, pady=8)
            make_song_action_buttons(prow, a["top_next_song"], a["top_next_artist"]).pack(
                side="right", padx=6, pady=4
            )

    def _on_vibe_canvas_click(self, event) -> None:
        c = self._vibe_canvas
        if c is None:
            return
        w = max(920, c.winfo_width())
        margin_x = 45
        usable_w = w - 2 * margin_x
        rel = (event.x - margin_x) / max(1.0, usable_w)
        self._selected_vibe_hour = max(0, min(23, int(round(rel * 23))))
        self._draw_vibe_wave_canvas()

    def _draw_vibe_wave_canvas(self) -> None:
        c = self._vibe_canvas
        if c is None or not c.winfo_exists():
            return
        c.delete("all")
        w = max(920, c.winfo_width())
        h = 138
        margin_x = 45
        usable_w = w - 2 * margin_x
        hourly = self.vibe.get("hourly_intensity") or [30.0] * 24

        zone_colors = [
            (0, 4.5, "#151E19", "🌙 Late-Night"),
            (4.5, 11.5, "#1E2216", "⚡ Morning Energy"),
            (11.5, 17.5, "#13241B", "🧠 Deep Focus"),
            (17.5, 21.5, "#1A211D", "🌆 Evening Unwind"),
            (21.5, 23.0, "#151E19", "🌙 Night"),
        ]
        for h_start, h_end, bg_c, z_lbl in zone_colors:
            x0 = margin_x + (h_start / 23.0) * usable_w
            x1 = margin_x + (h_end / 23.0) * usable_w
            c.create_rectangle(x0, 12, x1, h - 26, fill=bg_c, outline="")
            if h_end - h_start >= 4.0:
                c.create_text((x0 + x1) / 2, 24, text=z_lbl, fill="#9CA8A1", font=("Segoe UI", 9, "bold"))

        pts = [margin_x, h - 26]
        line_pts = []
        for hr in range(24):
            x = margin_x + (hr / 23.0) * usable_w
            base_val = hourly[hr] if hr < len(hourly) else 20.0
            pulse = math.sin(self._vibe_phase + hr * 0.45) * 4.5
            y = (h - 30) - ((base_val + pulse) / 110.0) * (h - 60)
            y = max(34, min(h - 28, y))
            pts.extend([x, y])
            line_pts.extend([x, y])
        pts.extend([margin_x + usable_w, h - 26])

        c.create_polygon(*pts, fill="#153824", outline="", smooth=True)
        c.create_line(*line_pts, fill="#1DB954", width=3, smooth=True)

        for hr in range(0, 24, 2):
            x = margin_x + (hr / 23.0) * usable_w
            c.create_text(x, h - 12, text=f"{hr:02d}:00", fill="#9CA8A1", font=("Segoe UI", 8))

        sel_h = self._selected_vibe_hour
        sel_x = margin_x + (sel_h / 23.0) * usable_w
        c.create_line(sel_x, 14, sel_x, h - 26, fill="#FBBF24", width=2, dash=(4, 2))
        c.create_oval(sel_x - 6, 38, sel_x + 6, 50, fill="#FBBF24", outline="white", width=1.5)

        if sel_h in {22, 23, 0, 1, 2, 3, 4}:
            mood_msg = f"⌚ {sel_h:02d}:00 — Late-Night Emotion & Comfort"
        elif 5 <= sel_h < 12:
            mood_msg = f"⌚ {sel_h:02d}:00 — Morning Energy & Momentum"
        elif 12 <= sel_h < 18:
            mood_msg = f"⌚ {sel_h:02d}:00 — Afternoon Deep Focus & Flow"
        else:
            mood_msg = f"⌚ {sel_h:02d}:00 — Evening Unwind & Chill"
        c.create_text(margin_x + 10, h - 40, anchor="w", text=mood_msg, fill="#FBBF24", font=("Segoe UI", 10, "bold"))

    # ==========================================================================
    # STEP 3 (INDEX 2): PLAYLIST BUILDER (DROPDOWN + LOADING OVERLAY + EXPORT)
    # ==========================================================================
    def build_step6_mix_studio(self, parent: ctk.CTkFrame) -> None:
        chapters = self.chapters_data.get("chapters") or []

        top_card = Card(parent)
        top_card.pack(fill="x", padx=6, pady=(0, 10))

        r1 = ctk.CTkFrame(top_card, fg_color="transparent")
        r1.pack(fill="x", padx=18, pady=(14, 8))
        make_label(r1, "Playlist Builder", theme.FONT_HEADING, theme.TEXT).pack(side="left", padx=(0, 14))

        # Single Clean Dropdown replacing dozens of cluttered preset buttons
        self._preset_map: dict[str, str] = {
            "Similar New Artists": "similar",
            "Unplayed by Favorites": "fresh",
            "All-Time Favorites": "top",
            "Forgotten Favorites": "gems",
            "Late-Night Emotion": "zone_night_emotion",
            "Morning Energy": "zone_morning_energy",
            "Deep Focus": "zone_day_focus",
            "Chill & Mellow (Fourier Match)": "fourier_slow",
            "Smooth Groove (Fourier Match)": "fourier_groove",
            "Active & Energetic (Fourier Match)": "fourier_high",
        }
        for ch in chapters[:4]:
            self._preset_map[f"Chapter {ch['chapter_number']}: {ch['title'][:24]}"] = f"ch_{ch['chapter_number']}"

        make_label(r1, "Preset:", theme.FONT_SMALL, theme.TEXT_MUTED).pack(side="left", padx=(0, 6))
        self.pl_preset_menu = ctk.CTkOptionMenu(
            r1,
            values=list(self._preset_map.keys()),
            width=265,
            height=34,
            fg_color=theme.SURFACE_ALT,
            button_color=theme.BORDER,
            button_hover_color=theme.ACCENT,
            text_color=theme.TEXT,
            dropdown_fg_color=theme.SURFACE,
            dropdown_text_color=theme.TEXT,
            command=self._on_preset_dropdown_changed,
        )
        self.pl_preset_menu.set("All-Time Favorites")
        self.pl_preset_menu.pack(side="left", padx=(0, 12))

        make_label(r1, "Tracks:", theme.FONT_SMALL, theme.TEXT_MUTED).pack(side="left", padx=(2, 4))
        self.pl_count_entry = ctk.CTkEntry(r1, width=54, justify="center", fg_color=theme.BG, border_color=theme.BORDER)
        self.pl_count_entry.insert(0, "15")
        self.pl_count_entry.pack(side="left", padx=(0, 8))
        _enable_entry_shortcuts(self.pl_count_entry)
        self.pl_count_entry.bind("<KeyRelease>", lambda _e: self._on_playlist_count_changed())
        self.pl_count_entry.bind("<Return>", lambda _e: self._on_playlist_count_commit())

        r2 = ctk.CTkFrame(top_card, fg_color="transparent")
        r2.pack(fill="x", padx=18, pady=(4, 14))

        self.pl_search_entry = ctk.CTkEntry(r2, width=190, placeholder_text="Filter artist or song...", fg_color=theme.BG, border_color=theme.BORDER)
        self.pl_search_entry.pack(side="left", padx=(0, 10))
        _enable_entry_shortcuts(self.pl_search_entry)
        self.pl_search_entry.bind("<KeyRelease>", lambda _e: self._refresh_playlist_rows())

        self._active_preset_code = "top"
        self._full_source_playlist: list[dict[str, Any]] = []
        self._mix_radio_playing = False
        self._mix_radio_idx = 0
        self._mix_radio_after_id: str | None = None
        self._pl_loading_overlay: LoadingOverlay | None = None

        self.mix_radio_btn = ctk.CTkButton(
            r2,
            text="Play Mix",
            image=get_icon("play", theme.TEXT, 13),
            compound="left",
            height=34,
            width=112,
            corner_radius=8,
            fg_color=theme.SURFACE_ALT,
            hover_color=theme.BORDER,
            text_color=theme.TEXT,
            font=theme.FONT_BODY,
            command=self._toggle_mix_radio,
        )
        self.mix_radio_btn.pack(side="left", padx=4)

        self.mix_next_btn = ctk.CTkButton(
            r2,
            text="Next Track",
            image=get_icon("next", theme.TEXT, 13),
            compound="left",
            height=34,
            width=105,
            corner_radius=8,
            fg_color=theme.SURFACE_ALT,
            hover_color=theme.BORDER,
            text_color=theme.TEXT,
            command=self._next_mix_radio_track,
        )
        self.mix_next_btn.pack(side="left", padx=4)

        ctk.CTkButton(
            r2,
            text="Copy & Open Spotify",
            height=34,
            corner_radius=8,
            fg_color=theme.ACCENT,
            hover_color=theme.ACCENT_HOVER,
            text_color=theme.ACCENT_TEXT,
            font=(theme.FONT_DISPLAY, 13, "bold"),
            command=lambda: self._copy_spotify_uris(launch_spotify=True),
        ).pack(side="right", padx=4)

        ctk.CTkButton(
            r2,
            text="Copy Links",
            height=34,
            width=95,
            corner_radius=8,
            fg_color=theme.SURFACE_ALT,
            hover_color=theme.BORDER,
            text_color=theme.TEXT,
            command=lambda: self._copy_spotify_uris(launch_spotify=False),
        ).pack(side="right", padx=4)

        ctk.CTkButton(
            r2,
            text=".M3U",
            height=34,
            width=64,
            corner_radius=8,
            fg_color=theme.SURFACE_ALT,
            hover_color=theme.BORDER,
            text_color=theme.TEXT,
            command=self._export_m3u,
        ).pack(side="right", padx=3)

        ctk.CTkButton(
            r2,
            text=".CSV",
            height=34,
            width=64,
            corner_radius=8,
            fg_color=theme.SURFACE_ALT,
            hover_color=theme.BORDER,
            text_color=theme.TEXT,
            command=self._export_csv,
        ).pack(side="right", padx=3)

        self.pl_status = StatusLabel(parent)
        self.pl_status.pack(fill="x", padx=12, pady=(0, 4))

        self.pl_list_card = Card(parent)
        self.pl_list_card.pack(fill="both", expand=True, padx=6, pady=2)
        self.pl_rows_frame = ctk.CTkFrame(self.pl_list_card, fg_color="transparent")
        self.pl_rows_frame.pack(fill="both", expand=True, padx=12, pady=10)

        if not self.current_playlist:
            self._load_preset_code("top", "All-Time Favorites")
        else:
            self._refresh_playlist_rows()

    def _on_preset_dropdown_changed(self, choice: str) -> None:
        code = self._preset_map.get(choice, "top")
        if code.startswith("fourier_"):
            band = code.replace("fourier_", "")
            self._run_tempo_matchmaker(band, choice)
        else:
            self._load_preset_code(code, choice)

    def _draw_fireplace_canvas(self) -> None:
        """60-FPS Cozy Fireplace Lounge room with reactive flames, glowing hearth, and rising embers."""
        c = self._fireplace_canvas
        if c is None or not c.winfo_exists():
            return
        c.delete("all")
        w = max(920, c.winfo_width())
        h = 168
        is_playing = SHARED_AUDIO.is_playing()
        energy = 1.35 if is_playing else 0.85

        c.create_rectangle(0, 0, w, h - 22, fill="#191412", outline="")
        c.create_rectangle(0, h - 22, w, h, fill="#241913", outline="")

        wx0, wy0, wx1, wy1 = 36, 18, 178, 114
        c.create_rectangle(wx0 - 4, wy0 - 4, wx1 + 4, wy1 + 4, fill="#2E2019", outline="#4A3528", width=2)
        c.create_rectangle(wx0, wy0, wx1, wy1, fill="#0D1626", outline="")
        c.create_oval(wx0 + 20, wy0 + 14, wx0 + 44, wy0 + 38, fill="#FDE68A", outline="")
        c.create_oval(wx0 + 27, wy0 + 12, wx0 + 48, wy0 + 34, fill="#0D1626", outline="")
        for sx, sy, ph in [(95, 36, 0.2), (128, 28, 1.4), (150, 52, 2.7), (80, 74, 3.8), (140, 82, 0.9)]:
            tw = 1.6 + 1.1 * math.sin(self._vibe_phase * 1.3 + ph)
            c.create_oval(sx - tw, sy - tw, sx + tw, sy + tw, fill="#F8FAFC", outline="")
        c.create_line((wx0 + wx1) / 2, wy0, (wx0 + wx1) / 2, wy1, fill="#2E2019", width=3)
        c.create_line(wx0, (wy0 + wy1) / 2, wx1, (wy0 + wy1) / 2, fill="#2E2019", width=3)

        fx = w * 0.50
        fy = h - 24
        glow_pulse = math.sin(self._vibe_phase * (2.6 if is_playing else 1.2)) * 10 * energy
        for rad, gcol in [(165 + glow_pulse, "#241913"), (115 + glow_pulse * 0.7, "#331E14"), (74 + glow_pulse * 0.4, "#4A2512")]:
            c.create_oval(fx - rad, fy - rad * 0.68, fx + rad, fy + rad * 0.45, fill=gcol, outline="")

        mx0, mx1 = fx - 92, fx + 92
        c.create_rectangle(mx0, 32, mx1, fy, fill="#2D201A", outline="#4A3528", width=2)
        c.create_rectangle(mx0 - 12, 22, mx1 + 12, 34, fill="#473024", outline="#5E4030", width=1.5)
        c.create_rectangle(fx - 64, 58, fx + 64, fy, fill="#110C0A", outline="#3D2B22", width=2)

        c.create_line(fx - 42, fy - 6, fx + 34, fy - 18, fill="#5C3A21", width=9)
        c.create_line(fx - 34, fy - 18, fx + 42, fy - 6, fill="#4A2E1A", width=9)

        for f_idx, (dx, base_h, base_w, col) in enumerate([
            (-20, 42, 22, "#EA580C"),
            (18, 40, 22, "#EA580C"),
            (0, 56, 30, "#F97316"),
            (-8, 38, 18, "#FBBF24"),
            (9, 36, 16, "#FBBF24"),
            (0, 26, 12, "#FEF08A"),
        ]):
            sway = math.sin(self._vibe_phase * (3.0 if is_playing else 1.6) + f_idx * 1.1) * 7.0 * energy
            fh = base_h * energy + math.cos(self._vibe_phase * 2.4 + f_idx) * 6.0
            pts = [
                fx + dx - base_w, fy - 10,
                fx + dx - base_w * 0.55 + sway * 0.4, fy - 10 - fh * 0.62,
                fx + dx + sway, fy - 10 - fh,
                fx + dx + base_w * 0.55 + sway * 0.4, fy - 10 - fh * 0.62,
                fx + dx + base_w, fy - 10,
            ]
            c.create_polygon(*pts, fill=col, outline="", smooth=True)

        for em in self._fireplace_embers:
            em["y"] += em["vy"] * energy
            em["x"] += math.sin(self._vibe_phase + em["y"] * 0.08) * 0.6
            if em["y"] > 82:
                em["y"] = random.uniform(4, 18)
                em["x"] = random.uniform(-42, 42)
            ex = fx + em["x"]
            ey = fy - 16 - em["y"]
            er = em["r"]
            ecol = "#FEF08A" if em["y"] < 35 else "#FB923C"
            c.create_oval(ex - er, ey - er, ex + er, ey + er, fill=ecol, outline="")

        hud_x = w - 26
        c.create_text(
            hud_x, 30, anchor="ne",
            text="🔥 COZY FIREPLACE LOUNGE",
            fill="#FBBF24", font=("Segoe UI", 12, "bold"),
        )
        c.create_text(
            hud_x, 56, anchor="ne",
            text=self._fireplace_now_playing[:44],
            fill="#F5F7F6", font=("Segoe UI", 11, "bold"),
        )
        status_txt = "🎵 Flames dancing to live audio" if is_playing else "✨ Pick a Tempo or press Play Mix"
        c.create_text(
            hud_x, 82, anchor="ne",
            text=status_txt,
            fill="#1DB954" if is_playing else "#9CA8A1",
            font=("Segoe UI", 10),
        )

    def _run_tempo_matchmaker(self, band_key: str, band_label: str) -> None:
        """Scan Played Favorites + Unplayed + Similar Artists using Fourier DSP with a blocking LoadingOverlay."""
        import threading
        from pipeline.deep_analytics import match_tracks_by_tempo

        self.active_playlist_title = band_label
        top_win = self.host.winfo_toplevel()
        if getattr(self, "_pl_loading_overlay", None) is not None:
            try:
                self._pl_loading_overlay.destroy()
            except Exception:
                pass
        cancelled = {"flag": False}

        def _cancel_fourier() -> None:
            cancelled["flag"] = True
            if getattr(self, "_pl_loading_overlay", None) is not None:
                try:
                    self._pl_loading_overlay.destroy()
                except Exception:
                    pass
                self._pl_loading_overlay = None
            self.pl_status.show("info", "Waveform analysis cancelled.")

        self._pl_loading_overlay = LoadingOverlay(
            top_win,
            title=f"Building {band_label}",
            subtitle="Running Fourier waveform analysis on candidate tracks...",
            on_cancel=_cancel_fourier,
        )
        self._pl_loading_overlay.set_progress(0.20, "Computing reference Fourier profile...")
        self._pl_loading_overlay.place(relx=0.0, rely=0.0, relwidth=1.0, relheight=1.0)
        self._pl_loading_overlay.lift()

        recs_grid = (self.raw_data.get("ui_views") or {}).get("recommended_songs_grid") or {}

        limit = self._get_playlist_limit()

        def _worker() -> None:
            def _progress(frac: float, msg: str) -> None:
                try:
                    self.host.after(0, lambda f=frac, m=msg: self._pl_loading_overlay and self._pl_loading_overlay.set_progress(f, m))
                except Exception:
                    pass

            matched = match_tracks_by_tempo(
                band_key,
                self.top_songs_dict,
                recs_by_artist=recs_grid if isinstance(recs_grid, dict) else {},
                cross_discovery=self.cross_discovery,
                max_candidates=max(40, limit * 2),
                max_results=limit,
                progress_cb=_progress,
            )

            def _apply() -> None:
                if cancelled["flag"]:
                    return
                if getattr(self, "_pl_loading_overlay", None) is not None:
                    try:
                        self._pl_loading_overlay.set_progress(1.0, "Ready")
                        self._pl_loading_overlay.destroy()
                    except Exception:
                        pass
                    self._pl_loading_overlay = None
                if not matched:
                    self.pl_status.show("error", "Could not match tracks via audio DSP right now (check internet connection).")
                    return
                self._full_source_playlist = list(matched)
                self.current_playlist = matched[: self._get_playlist_limit()]
                self._refresh_playlist_rows()
                self.pl_status.show(
                    "success",
                    f"Matched {len(matched)} tracks for {band_label}.",
                )

            try:
                self.host.after(0, _apply)
            except Exception:
                pass

        threading.Thread(target=_worker, daemon=True).start()

    def _get_playlist_limit(self) -> int:
        try:
            raw = self.pl_count_entry.get().strip() if hasattr(self, "pl_count_entry") else "15"
            val = int(raw)
            return max(1, min(100, val))
        except Exception:
            return 15

    def _on_playlist_count_changed(self) -> None:
        limit = self._get_playlist_limit()
        if getattr(self, "_full_source_playlist", None):
            self.current_playlist = self._full_source_playlist[:limit]
            self._refresh_playlist_rows()
            if limit > len(self._full_source_playlist) and hasattr(self, "pl_status"):
                self.pl_status.show(
                    "info",
                    f"Showing {len(self.current_playlist)} cached tracks — press Enter to load up to {limit} tracks.",
                )

    def _on_playlist_count_commit(self) -> None:
        limit = self._get_playlist_limit()
        if limit > len(getattr(self, "_full_source_playlist", []) or []) and hasattr(self, "pl_preset_menu"):
            self._on_preset_dropdown_changed(self.pl_preset_menu.get())

    def _load_preset_code(self, code: str, title: str) -> None:
        self._active_preset_code = code
        self.active_playlist_title = title
        chapters = self.chapters_data.get("chapters") or []
        zones = self.vibe.get("zones") or []

        tracks: list[dict[str, Any]] = []
        if code == "similar":
            for s in (self.cross_discovery.get("recommended_songs") or []):
                tracks.append({
                    "song_name": s.get("song_name", "-"),
                    "artist_name": s.get("artist_name", "-"),
                    "album_name": s.get("album_name", "-"),
                    "play_count": 0,
                    "hours_played": 0.0,
                    "spotify_track_uri": "",
                    "spotify_url": s.get("spotify_url", ""),
                    "source_tag": "New Similar Artist",
                })
        elif code == "fresh":
            recs_grid = (self.raw_data.get("ui_views") or {}).get("recommended_songs_grid") or {}
            if isinstance(recs_grid, dict):
                # Interleave artists round-robin so the Fresh Mix has great variety!
                art_lists = [
                    (art, [s for s in (s_list or []) if "Special Track #" not in (s.get("song_name") or "")])
                    for art, s_list in recs_grid.items()
                ]
                max_len = max((len(lst) for _, lst in art_lists), default=0)
                for i in range(max_len):
                    for art, lst in art_lists:
                        if i < len(lst):
                            s = lst[i]
                            tracks.append({
                                "song_name": s.get("song_name", "-"),
                                "artist_name": art,
                                "album_name": s.get("album_name", "-"),
                                "play_count": 0,
                                "hours_played": 0.0,
                                "spotify_track_uri": s.get("spotify_track_uri", ""),
                                "spotify_url": s.get("spotify_url", ""),
                                "source_tag": "New Discovery",
                            })
        elif code == "gems":
            tracks = list(self.rediscovery.get("forgotten_gems") or [])
        elif code.startswith("zone_"):
            zid = code.replace("zone_", "")
            z = next((item for item in zones if item.get("zone_id") == zid), None)
            if z:
                tracks = [
                    {
                        "song_name": t["song_name"],
                        "artist_name": t["artist_name"],
                        "play_count": t.get("plays", 0),
                        "hours_played": t.get("hours", 0.0),
                        "spotify_track_uri": t.get("spotify_track_uri", ""),
                        "spotify_url": t.get("spotify_url", ""),
                    }
                    for t in (z.get("top_tracks") or [])
                ]
        elif code.startswith("ch_"):
            cnum = int(code.replace("ch_", ""))
            ch = next((c for c in chapters if c["chapter_number"] == cnum), None)
            if ch:
                tracks = list(ch.get("playlist_tracks") or [])
        else:
            for s_name, info in self.top_songs_dict.items():
                art = info.get("artist_name", "-")
                uri = info.get("spotify_track_uri") or ""
                tracks.append({
                    "song_name": s_name,
                    "artist_name": art,
                    "album_name": info.get("album_name", "-"),
                    "play_count": info.get("play_count", 0),
                    "hours_played": info.get("hours_played", 0.0),
                    "spotify_track_uri": uri,
                    "spotify_url": f"https://open.spotify.com/search/{urllib.parse.quote(f'{s_name} {art}')}",
                })

        limit = self._get_playlist_limit()
        if code in ("similar", "fresh") and len(tracks) < limit:
            self._expand_suggest_playlist_async(code, title, tracks, limit)
            return

        if len(tracks) < limit:
            seed_arts: list[str] = []
            if code.startswith("ch_"):
                cnum = int(code.replace("ch_", ""))
                ch = next((c for c in chapters if c["chapter_number"] == cnum), None)
                if ch:
                    seed_arts = [a.get("artist_name", "") for a in (ch.get("top_artists") or []) if a.get("artist_name")]
            elif code.startswith("zone_"):
                seed_arts = [t.get("artist_name", "") for t in tracks if t.get("artist_name")]
            elif code == "gems":
                seed_arts = [t.get("artist_name", "") for t in tracks if t.get("artist_name")]
            tracks = self._pad_tracks_to_limit(
                tracks,
                limit,
                seed_artists=seed_arts,
                tag="Era Match" if code.startswith("ch_") else ("Mood Match" if code.startswith("zone_") else "Rediscovery Mix"),
            )

        self._full_source_playlist = tracks[:100]
        self.current_playlist = self._full_source_playlist[:limit]
        self._refresh_playlist_rows()

    def _pad_tracks_to_limit(
        self,
        tracks: list[dict[str, Any]],
        limit: int,
        seed_artists: list[str] | None = None,
        tag: str = "Related Pick",
    ) -> list[dict[str, Any]]:
        out = list(tracks)
        seen = {(t.get("song_name", "").lower(), t.get("artist_name", "").lower()) for t in out}
        seed_set = {a.lower() for a in (seed_artists or []) if a}

        def _append_from_top(match_seed_only: bool) -> None:
            for s_name, info in self.top_songs_dict.items():
                if len(out) >= limit:
                    break
                art = info.get("artist_name", "-")
                if match_seed_only and art.lower() not in seed_set:
                    continue
                key = (s_name.lower(), art.lower())
                if key in seen:
                    continue
                seen.add(key)
                out.append({
                    "song_name": s_name,
                    "artist_name": art,
                    "album_name": info.get("album_name", "-"),
                    "play_count": info.get("play_count", 0),
                    "hours_played": info.get("hours_played", 0.0),
                    "spotify_track_uri": info.get("spotify_track_uri") or "",
                    "spotify_url": f"https://open.spotify.com/search/{urllib.parse.quote(f'{s_name} {art}')}",
                    "source_tag": tag,
                })

        if seed_set:
            _append_from_top(match_seed_only=True)

        # Also mix in unplayed discovery tracks before filling remaining slots from full history
        for s in (self.cross_discovery.get("recommended_songs") or []):
            if len(out) >= limit:
                break
            sn, art = s.get("song_name", "-"), s.get("artist_name", "-")
            key = (sn.lower(), art.lower())
            if key in seen:
                continue
            seen.add(key)
            out.append({
                "song_name": sn,
                "artist_name": art,
                "album_name": s.get("album_name", "-"),
                "play_count": 0,
                "hours_played": 0.0,
                "spotify_track_uri": "",
                "spotify_url": s.get("spotify_url", ""),
                "source_tag": "New Similar Artist",
            })

        _append_from_top(match_seed_only=False)
        return out[:limit]

    def _expand_suggest_playlist_async(
        self, code: str, title: str, seed_tracks: list[dict[str, Any]], limit: int
    ) -> None:
        import threading
        from pipeline.analyzer import fetch_artist_recommendations
        from pipeline.deep_analytics import discover_similar_artists_and_albums

        top_win = self.host.winfo_toplevel()
        if getattr(self, "_pl_loading_overlay", None) is not None:
            try:
                self._pl_loading_overlay.destroy()
            except Exception:
                pass
        cancelled = {"flag": False}

        def _cancel_expand() -> None:
            cancelled["flag"] = True
            if getattr(self, "_pl_loading_overlay", None) is not None:
                try:
                    self._pl_loading_overlay.destroy()
                except Exception:
                    pass
                self._pl_loading_overlay = None
            self.pl_status.show("info", "Playlist expansion cancelled.")

        self._pl_loading_overlay = LoadingOverlay(
            top_win,
            title=f"Expanding {title}",
            subtitle=f"Fetching fresh tracks from new & matching artists (target {limit})...",
            on_cancel=_cancel_expand,
        )
        self._pl_loading_overlay.set_progress(0.25, "Discovering additional tracks...")
        self._pl_loading_overlay.place(relx=0.0, rely=0.0, relwidth=1.0, relheight=1.0)
        self._pl_loading_overlay.lift()

        def _worker() -> None:
            out = list(seed_tracks)
            seen = {(t.get("song_name", "").lower(), t.get("artist_name", "").lower()) for t in out}
            heard_songs = {s.lower() for s in self.top_songs_dict.keys()}
            heard_artists = {
                (info.get("artist_name") or "").strip()
                for info in self.top_songs_dict.values()
                if info.get("artist_name")
            }

            if code == "similar":
                new_arts = [
                    a.get("artist_name", "")
                    for a in (self.cross_discovery.get("recommended_artists") or [])
                    if a.get("artist_name")
                ]
                if len(new_arts) < 16 and new_arts:
                    try:
                        deeper = discover_similar_artists_and_albums(
                            top_artists=new_arts[:8],
                            top_genres=[],
                            heard_artists=heard_artists | set(new_arts),
                            allow_network=True,
                            max_artists=12,
                        )
                        for a in deeper.get("recommended_artists") or []:
                            na = a.get("artist_name", "")
                            if na and na not in new_arts:
                                new_arts.append(na)
                    except Exception:
                        pass

                art_batches: list[list[dict[str, Any]]] = []
                for idx_a, na in enumerate(new_arts):
                    if len(out) >= limit:
                        break
                    recs = fetch_artist_recommendations(na, set(), limit=12, allow_network=True)
                    batch = []
                    for r in recs:
                        sn = r.get("song_name", "")
                        if not sn or (sn.lower(), na.lower()) in seen:
                            continue
                        seen.add((sn.lower(), na.lower()))
                        batch.append({
                            "song_name": sn,
                            "artist_name": na,
                            "album_name": r.get("album_name", "-"),
                            "play_count": 0,
                            "hours_played": 0.0,
                            "spotify_track_uri": r.get("spotify_track_uri", ""),
                            "spotify_url": r.get("spotify_url", ""),
                            "source_tag": "New Similar Artist",
                        })
                    if batch:
                        art_batches.append(batch)
                    try:
                        frac = 0.25 + 0.65 * ((idx_a + 1) / max(1, len(new_arts)))
                        self.host.after(0, lambda f=frac: self._pl_loading_overlay and self._pl_loading_overlay.set_progress(f, f"Fetching new artist tracks ({len(out) + sum(len(b) for b in art_batches)})..."))
                    except Exception:
                        pass

                max_b = max((len(b) for b in art_batches), default=0)
                for i in range(max_b):
                    for b in art_batches:
                        if i < len(b) and len(out) < limit:
                            out.append(b[i])
            else:
                fav_arts = list((self.raw_data.get("top_song_artist_list") or {}).keys())[:20]
                art_batches = []
                for idx_a, fa in enumerate(fav_arts):
                    if sum(len(b) for b in art_batches) + len(out) >= limit:
                        break
                    recs = fetch_artist_recommendations(fa, heard_songs, limit=12, allow_network=True)
                    batch = []
                    for r in recs:
                        sn = r.get("song_name", "")
                        if not sn or (sn.lower(), fa.lower()) in seen:
                            continue
                        seen.add((sn.lower(), fa.lower()))
                        batch.append({
                            "song_name": sn,
                            "artist_name": fa,
                            "album_name": r.get("album_name", "-"),
                            "play_count": 0,
                            "hours_played": 0.0,
                            "spotify_track_uri": r.get("spotify_track_uri", ""),
                            "spotify_url": r.get("spotify_url", ""),
                            "source_tag": "New Discovery",
                        })
                    if batch:
                        art_batches.append(batch)
                max_b = max((len(b) for b in art_batches), default=0)
                for i in range(max_b):
                    for b in art_batches:
                        if i < len(b) and len(out) < limit:
                            out.append(b[i])

            if len(out) < limit:
                out = self._pad_tracks_to_limit(out, limit, tag="Taste Match")

            def _done() -> None:
                if cancelled["flag"]:
                    return
                if getattr(self, "_pl_loading_overlay", None) is not None:
                    try:
                        self._pl_loading_overlay.set_progress(1.0, "Ready")
                        self._pl_loading_overlay.destroy()
                    except Exception:
                        pass
                    self._pl_loading_overlay = None
                self._full_source_playlist = out[:100]
                self.current_playlist = self._full_source_playlist[:limit]
                self._refresh_playlist_rows()

            try:
                self.host.after(0, _done)
            except Exception:
                pass

        threading.Thread(target=_worker, daemon=True).start()

    def _refresh_playlist_rows(self) -> None:
        for child in self.pl_rows_frame.winfo_children():
            child.destroy()

        kw = self.pl_search_entry.get().strip().lower() if hasattr(self, "pl_search_entry") else ""
        limit = self._get_playlist_limit()
        shown = [
            t for t in self.current_playlist
            if not kw or kw in t.get("song_name", "").lower() or kw in t.get("artist_name", "").lower()
        ][:limit]

        if getattr(self, "_pl_page", None) is None:
            self._pl_page = 0
        page_size = 25
        total_shown = len(shown)
        total_pages = max(1, (total_shown + page_size - 1) // page_size)
        self._pl_page = max(0, min(total_pages - 1, self._pl_page))
        start_i = self._pl_page * page_size
        page_items = shown[start_i : start_i + page_size]

        self.pl_status.show(
            "info",
            f"Active Mix: {self.active_playlist_title} ({total_shown} tracks) — "
            "Click Preview to sample via iTunes or Spotify to open directly in your Spotify App.",
        )

        if total_pages > 1:
            pg_bar = ctk.CTkFrame(self.pl_rows_frame, fg_color="transparent")
            pg_bar.pack(fill="x", pady=(0, 6))
            make_label(
                pg_bar,
                f"Showing {start_i + 1}–{min(start_i + page_size, total_shown)} of {total_shown} tracks",
                theme.FONT_SMALL,
                theme.TEXT_MUTED,
            ).pack(side="left", padx=6)
            ctk.CTkButton(
                pg_bar,
                text="Next",
                width=68,
                height=26,
                corner_radius=6,
                fg_color=theme.SURFACE_ALT,
                hover_color=theme.BORDER,
                text_color=theme.TEXT,
                font=theme.FONT_SMALL,
                state="normal" if self._pl_page < total_pages - 1 else "disabled",
                command=lambda: (setattr(self, "_pl_page", self._pl_page + 1), self._refresh_playlist_rows()),
            ).pack(side="right", padx=(4, 0))
            make_label(pg_bar, f"Page {self._pl_page + 1}/{total_pages}", theme.FONT_SMALL, theme.TEXT).pack(
                side="right", padx=8
            )
            ctk.CTkButton(
                pg_bar,
                text="Prev",
                width=68,
                height=26,
                corner_radius=6,
                fg_color=theme.SURFACE_ALT,
                hover_color=theme.BORDER,
                text_color=theme.TEXT,
                font=theme.FONT_SMALL,
                state="normal" if self._pl_page > 0 else "disabled",
                command=lambda: (setattr(self, "_pl_page", self._pl_page - 1), self._refresh_playlist_rows()),
            ).pack(side="right", padx=4)

        for idx, t in enumerate(page_items, start=start_i + 1):
            row = ctk.CTkFrame(self.pl_rows_frame, fg_color=theme.SURFACE_ALT, corner_radius=8)
            row.pack(fill="x", pady=3)
            s_name = t.get("song_name", "-")
            a_name = t.get("artist_name", "-")
            make_label(row, f"{idx:02d}.   {s_name}  —  {a_name}", theme.FONT_BODY).pack(
                side="left", padx=12, pady=8
            )
            make_song_action_buttons(
                row, s_name, a_name, t.get("spotify_track_uri", ""), t.get("spotify_url", "")
            ).pack(side="right", padx=10, pady=4)
            if t.get("fourier_intensity") is not None:
                if self.show_numbers:
                    meta_txt = f"{t.get('vibe_label', '')} · {t.get('sound_match_pct', 85):.0f}% Match · {t.get('bpm', 0)} BPM · {t.get('source_tag', '')}"
                else:
                    meta_txt = f"{t.get('vibe_label', 'Matched')}  ·  {t.get('source_tag', 'Matched')}"
            elif t.get("source_tag"):
                meta_txt = t["source_tag"]
            else:
                meta_txt = (
                    f"{t.get('play_count', 0)} plays · {t.get('hours_played', 0)} hrs"
                    if self.show_numbers
                    else "From your listening story"
                )
            make_label(
                row,
                meta_txt,
                theme.FONT_SMALL,
                theme.ACCENT if "Discovery" in t.get("source_tag", "") else theme.TEXT_MUTED,
            ).pack(side="right", padx=12)

    def _resolve_track_uri(self, t: dict[str, Any]) -> str:
        """Find a valid spotify:track:<id> URI from the item or top_songs_dict fallback."""
        uri = str(t.get("spotify_track_uri") or "").strip()
        if uri.startswith("spotify:track:"):
            return uri
        url = str(t.get("spotify_url") or "").strip()
        if "open.spotify.com/track/" in url:
            tid = url.split("open.spotify.com/track/")[-1].split("?")[0].strip("/")
            if tid:
                return f"spotify:track:{tid}"
        s_name = t.get("song_name", "")
        if s_name and s_name in self.top_songs_dict:
            fallback_uri = str(self.top_songs_dict[s_name].get("spotify_track_uri") or "").strip()
            if fallback_uri.startswith("spotify:track:"):
                return fallback_uri
        return ""

    def _toggle_mix_radio(self) -> None:
        if getattr(self, "_mix_radio_playing", False):
            self._stop_mix_radio()
        else:
            if not self.current_playlist:
                return
            self._mix_radio_playing = True
            self._mix_radio_idx = 0
            self.mix_radio_btn.configure(
                text="Stop Mix",
                image=get_icon("stop", theme.ACCENT_TEXT, 13),
                fg_color=theme.ACCENT,
                text_color=theme.ACCENT_TEXT,
            )
            self._play_current_mix_radio_track()

    def _stop_mix_radio(self) -> None:
        self._mix_radio_playing = False
        if getattr(self, "_mix_radio_after_id", None) is not None:
            try:
                self.host.after_cancel(self._mix_radio_after_id)
            except Exception:
                pass
            self._mix_radio_after_id = None
        if hasattr(self, "mix_radio_btn"):
            self.mix_radio_btn.configure(
                text="Play Mix",
                image=get_icon("play", theme.TEXT, 13),
                fg_color=theme.SURFACE_ALT,
                text_color=theme.TEXT,
            )
        SHARED_AUDIO.fade_out(fade_ms=500)

    def _next_mix_radio_track(self) -> None:
        if not self.current_playlist:
            return
        if not getattr(self, "_mix_radio_playing", False):
            self._mix_radio_playing = True
            self._mix_radio_idx = 0
            self.mix_radio_btn.configure(
                text="Stop Mix",
                image=get_icon("stop", theme.ACCENT_TEXT, 13),
                fg_color=theme.ACCENT,
                text_color=theme.ACCENT_TEXT,
            )
        else:
            self._mix_radio_idx = (self._mix_radio_idx + 1) % len(self.current_playlist)
        self._play_current_mix_radio_track()

    def _play_current_mix_radio_track(self) -> None:
        if not getattr(self, "_mix_radio_playing", False) or not self.current_playlist:
            return
        import threading
        from services.media_service import fetch_verified_media

        if getattr(self, "_mix_radio_after_id", None) is not None:
            try:
                self.host.after_cancel(self._mix_radio_after_id)
            except Exception:
                pass
            self._mix_radio_after_id = None

        idx = self._mix_radio_idx % len(self.current_playlist)
        track = self.current_playlist[idx]
        s_name = track.get("song_name", "")
        a_name = track.get("artist_name", "")
        self.pl_status.show(
            "info",
            f"📻 Mix Radio Loading [{idx + 1}/{len(self.current_playlist)}]: 🎵 {s_name} — {a_name}...",
        )

        def _worker(expected_idx: int, song: str, artist: str) -> None:
            media = fetch_verified_media(song, artist, allow_network=True)
            p_path = media.get("preview_path") or ""

            def _on_main() -> None:
                if not getattr(self, "_mix_radio_playing", False):
                    return
                if (self._mix_radio_idx % max(1, len(self.current_playlist))) != expected_idx:
                    return
                if p_path:
                    SHARED_AUDIO.muted = False
                    if SHARED_AUDIO.volume < 0.2:
                        SHARED_AUDIO.set_volume(0.55)
                    dur = SHARED_AUDIO.play_once(p_path, fade_in_ms=450)
                    if dur > 0:
                        self._fireplace_now_playing = f"♪ {song} — {artist}"
                        self.pl_status.show(
                            "success",
                            f"🔥 Lounge Playing [{expected_idx + 1}/{len(self.current_playlist)}]: 🎵 {song} — {artist} ({dur:.0f}s vocal hook)",
                        )
                        self._mix_radio_after_id = self.host.after(600, self._poll_mix_radio)
                        return
                # If preview unavailable for this track, advance to next track
                self.pl_status.show(
                    "info",
                    f"⏭ Skipping {song} (no preview on iTunes/Deezer) — loading next track...",
                )
                self._mix_radio_after_id = self.host.after(800, self._next_mix_radio_track)

            try:
                self.host.after(0, _on_main)
            except Exception:
                pass

        threading.Thread(target=_worker, args=(idx, s_name, a_name), daemon=True).start()

    def _poll_mix_radio(self) -> None:
        if not getattr(self, "_mix_radio_playing", False):
            return
        if SHARED_AUDIO.is_playing():
            self._mix_radio_after_id = self.host.after(600, self._poll_mix_radio)
        else:
            self._mix_radio_idx = (self._mix_radio_idx + 1) % max(1, len(self.current_playlist))
            self._play_current_mix_radio_track()

    def _copy_spotify_uris(self, launch_spotify: bool = False) -> None:
        if not self.current_playlist:
            return
        track_links = []
        for t in self.current_playlist:
            uri = self._resolve_track_uri(t)
            if uri.startswith("spotify:track:"):
                tid = uri.split(":")[-1].strip()
                if tid:
                    track_links.append(f"https://open.spotify.com/track/{tid}")

        if not track_links:
            # Fallback if dataset has no Spotify track IDs
            track_links = [
                f"{t.get('song_name', '')} - {t.get('artist_name', '')}"
                for t in self.current_playlist
            ]

        clip_text = "\r\n".join(track_links)
        _set_windows_clipboard(self.pl_rows_frame, clip_text)

        self.pl_status.show(
            "success",
            f"Copied {len(track_links)} track links to clipboard.",
        )

        if launch_spotify:
            def _open_spotify_after_confirm() -> None:
                try:
                    if os.name == "nt":
                        os.startfile("spotify:collection:playlists")
                except Exception:
                    pass

            ModernGuideDialog(
                self.host.winfo_toplevel(),
                title="Ready to paste in Spotify",
                subtitle=f"{len(track_links)} tracks have been copied to your clipboard.",
                steps=[
                    ("Open or create a playlist", "Pick any playlist you own inside the Spotify Desktop app."),
                    ("Click inside the track list", "Click once in the empty area of the playlist so Spotify focuses it."),
                    ("Press Ctrl + V", "Switch your keyboard to English (EN) before pasting."),
                ],
                note="Tip: If Windows keyboard is set to Thai (TH), Spotify reads Ctrl+V as the letter 'อ' instead of Paste.",
                confirm_text="Open Spotify",
                cancel_text="Close",
                on_confirm=_open_spotify_after_confirm,
            )

    def _export_m3u(self) -> None:
        if not self.current_playlist:
            return
        path = filedialog.asksaveasfilename(
            title="Save .M3U Playlist",
            defaultextension=".m3u",
            initialfile="seesong_mix.m3u",
            filetypes=[("M3U Playlist", "*.m3u")],
        )
        if not path:
            return
        lines = ["#EXTM3U"]
        for t in self.current_playlist:
            s_name, a_name = t.get("song_name", ""), t.get("artist_name", "")
            lines.append(f"#EXTINF:-1,{a_name} - {s_name}")
            lines.append(t.get("spotify_track_uri") or t.get("spotify_url") or f"{a_name} - {s_name}")
        Path(path).write_text("\n".join(lines), encoding="utf-8")
        self.pl_status.show("success", f"✅ Saved M3U playlist to {path}")

    def _export_csv(self) -> None:
        if not self.current_playlist:
            return
        path = filedialog.asksaveasfilename(
            title="Save .CSV Playlist",
            defaultextension=".csv",
            initialfile="seesong_mix.csv",
            filetypes=[("CSV File", "*.csv")],
        )
        if not path:
            return
        with open(path, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow(["Rank", "Song", "Artist", "Plays", "Hours", "Spotify_URI"])
            for i, t in enumerate(self.current_playlist, start=1):
                w.writerow([i, t.get("song_name", ""), t.get("artist_name", ""), t.get("play_count", 0), t.get("hours_played", 0.0), t.get("spotify_track_uri", "")])
        self.pl_status.show("success", f"✅ Saved CSV playlist to {path}")

    # ==========================================================================
    # STEP 7 (INDEX 6): NEURAL ECHO — PRODUCTION ENGLISH SIGNAL & BEHAVIOR SUITE
    # ==========================================================================
    def build_step7_deep_lab(self, parent: ctk.CTkFrame) -> None:
        deep = self.deep or {}
        fatigue = deep.get("attention_fatigue") or {}
        taste = deep.get("taste_evolution") or {}
        anomalies = deep.get("routine_anomalies") or {}

        def _make_section_hdr(container, title_text: str, subtitle_text: str, accent: str = theme.ACCENT):
            hdr = ctk.CTkFrame(container, fg_color="transparent")
            hdr.pack(fill="x", padx=16, pady=(14, 2))
            make_label(hdr, title_text, theme.FONT_HEADING, accent).pack(side="left")
            make_label(
                container,
                subtitle_text,
                theme.FONT_SMALL,
                theme.TEXT_MUTED,
                wraplength=920,
            ).pack(anchor="w", padx=16, pady=(2, 8))
            return hdr

        # ------------------------------------------------------------------
        # 1. AUDIO WAVEFORM DSP (FFT · BPM · ENERGY · BRIGHTNESS)
        # ------------------------------------------------------------------
        f1_card = Card(parent)
        f1_card.pack(fill="x", padx=6, pady=(0, 10))
        f1_hdr = _make_section_hdr(
            f1_card,
            "🎛️ Audio Waveform Telemetry (FFT · BPM · Energy · Brightness)",
            "Real-time NumPy FFT and onset autocorrelation extracted directly from your audio waveforms.",
            accent="#1DB954",
        )

        self.dsp_scan_btn = attach_colorful_click_fx(ctk.CTkButton(
            f1_hdr,
            text="🔬 Scan Top 8 Tracks (Live DSP)",
            height=32,
            width=215,
            fg_color=theme.ACCENT,
            hover_color=theme.ACCENT_HOVER,
            text_color=theme.ACCENT_TEXT,
            font=theme.FONT_BODY,
            command=self._start_real_dsp_scan,
        ))
        self.dsp_scan_btn.pack(side="right")

        self._dsp_eq_canvas = tk.Canvas(
            f1_card, width=980, height=144, highlightthickness=0, bg="#0A0D0B"
        )
        self._dsp_eq_canvas.pack(fill="x", padx=16, pady=(0, 8))
        self._draw_dsp_eq_canvas()

        self.dsp_results_frame = ctk.CTkFrame(f1_card, fg_color="transparent")
        self.dsp_results_frame.pack(fill="x", padx=14, pady=(0, 12))
        make_label(
            self.dsp_results_frame,
            "Click '🔬 Scan Top 8 Tracks (Live DSP)' to inspect real BPM, RMS Energy, and Spectral Brightness.",
            theme.FONT_SMALL,
            theme.TEXT_MUTED,
        ).pack(anchor="w", padx=4, pady=4)

        # ------------------------------------------------------------------
        # 2. MIDDLE SPLIT: ATTENTION FATIGUE & TASTE BRIDGES
        # ------------------------------------------------------------------
        mid = ctk.CTkFrame(parent, fg_color="transparent")
        mid.pack(fill="x", pady=(0, 10))
        mid.grid_columnconfigure((0, 1), weight=1)

        f2_card = Card(mid)
        f2_card.grid(row=0, column=0, sticky="nsew", padx=6, pady=2)
        _make_section_hdr(
            f2_card,
            "🧠 Attention Span & Listening Fatigue",
            "Session-by-session completion curve (Track #1 → #12) and restless skip-search bursts.",
            accent="#34D399",
        )

        kpi2 = ctk.CTkFrame(f2_card, fg_color="transparent")
        kpi2.pack(fill="x", padx=14, pady=(0, 6))
        kpi2.grid_columnconfigure((0, 1, 2), weight=1)
        for c_i, (k_lbl, k_val, k_col) in enumerate([
            ("SESSIONS", f"{fatigue.get('total_sessions', 0):,}", theme.ACCENT),
            ("AVG SESSION", f"{fatigue.get('avg_session_mins', 0)} min", "#34D399"),
            ("SKIP BURSTS", f"{fatigue.get('restless_bursts_count', 0):,}", "#FBBF24"),
        ]):
            kb = ctk.CTkFrame(kpi2, fg_color=theme.SURFACE_ALT, corner_radius=8)
            kb.grid(row=0, column=c_i, sticky="nsew", padx=4)
            make_label(kb, k_lbl, theme.FONT_SMALL, theme.TEXT_MUTED).pack(anchor="w", padx=10, pady=(6, 0))
            make_label(kb, k_val, theme.FONT_HEADING, k_col).pack(anchor="w", padx=10, pady=(0, 6))

        f_curve = fatigue.get("fatigue_curve") or []
        if f_curve:
            fig2 = Figure(figsize=(4.6, 2.0), dpi=100, facecolor=theme.SURFACE)
            ax2 = fig2.add_subplot(111)
            ax2.set_facecolor("#101211")
            xs = [pt["position"] for pt in f_curve]
            ys = [pt["full_listen_pct"] for pt in f_curve]
            ax2.plot(xs, ys, color="#1DB954", linewidth=2.2, marker="o", markersize=4.5)
            ax2.fill_between(xs, ys, 0, color="#1DB954", alpha=0.18)
            ax2.set_ylim(0, 105)
            ax2.set_xticks(xs)
            ax2.set_xticklabels([f"#{x}" for x in xs], fontsize=7.5, color=theme.TEXT_MUTED)
            ax2.set_ylabel("Full-Listen %", fontsize=8, color=theme.TEXT_MUTED)
            ax2.set_title("Completion Rate by Track Position", color="#34D399", fontsize=9, fontweight="bold")
            ax2.tick_params(axis="y", labelcolor=theme.TEXT_MUTED, labelsize=7.5)
            for sp in ax2.spines.values():
                sp.set_color(theme.BORDER)
            fig2.tight_layout()
            cw2 = FigureCanvasTkAgg(fig2, master=f2_card)
            cw2.draw()
            cw2.get_tk_widget().pack(fill="x", padx=12, pady=4)

        make_label(
            f2_card,
            f"💡 {fatigue.get('fatigue_verdict', '')}",
            theme.FONT_SMALL,
            theme.TEXT,
            wraplength=440,
        ).pack(anchor="w", padx=16, pady=(4, 12))

        f3_card = Card(mid)
        f3_card.grid(row=0, column=1, sticky="nsew", padx=6, pady=2)
        _make_section_hdr(
            f3_card,
            "🕸️ Taste Diversity & Era Bridge Artists",
            "Monthly taste exploration score and bridge artists who carried you from one era to the next.",
            accent="#10B981",
        )

        m_ent = taste.get("monthly_entropy") or []
        if m_ent:
            fig3 = Figure(figsize=(4.6, 2.0), dpi=100, facecolor=theme.SURFACE)
            ax3 = fig3.add_subplot(111)
            ax3.set_facecolor("#101211")
            xs3 = list(range(len(m_ent)))
            ys3 = [pt["entropy_pct"] for pt in m_ent]
            ax3.plot(xs3, ys3, color="#34D399", linewidth=2.0)
            ax3.fill_between(xs3, ys3, 0, color="#34D399", alpha=0.18)
            ax3.set_ylim(0, 105)
            step_x = max(1, len(m_ent) // 5)
            ax3.set_xticks(xs3[::step_x])
            ax3.set_xticklabels([m_ent[i]["period"] for i in xs3[::step_x]], fontsize=7.5, color=theme.TEXT_MUTED)
            ax3.set_ylabel("Diversity %", fontsize=8, color=theme.TEXT_MUTED)
            ax3.set_title("Monthly Taste Diversity", color="#34D399", fontsize=9, fontweight="bold")
            ax3.tick_params(axis="y", labelcolor=theme.TEXT_MUTED, labelsize=7.5)
            for sp in ax3.spines.values():
                sp.set_color(theme.BORDER)
            fig3.tight_layout()
            cw3 = FigureCanvasTkAgg(fig3, master=f3_card)
            cw3.draw()
            cw3.get_tk_widget().pack(fill="x", padx=12, pady=4)

        bridges = taste.get("bridge_artists") or []
        if bridges:
            make_label(f3_card, "🌉 Bridge Artists Across Eras:", theme.FONT_SMALL, theme.ACCENT).pack(
                anchor="w", padx=16, pady=(4, 2)
            )
            for br in bridges[:3]:
                brow = ctk.CTkFrame(f3_card, fg_color=theme.SURFACE_ALT, corner_radius=8)
                brow.pack(fill="x", padx=14, pady=3)
                make_label(
                    brow,
                    f"{br['from_era']} ➔ {br['to_era']}   ·   🎤 {br['bridge_artist']}  ({br['plays_before']}x → {br['plays_after']}x)",
                    theme.FONT_SMALL,
                    theme.TEXT,
                ).pack(anchor="w", padx=10, pady=6)
        else:
            md = taste.get("most_diverse_month")
            mo = taste.get("most_obsessed_month")
            if md and mo:
                make_label(
                    f3_card,
                    f"✨ Most Diverse: {md['period']} ({md['entropy_pct']}%)   ·   🎯 Most Focused: {mo['period']} ({mo['top_artist']})",
                    theme.FONT_SMALL,
                    theme.TEXT,
                ).pack(anchor="w", padx=16, pady=(6, 12))

        # ------------------------------------------------------------------
        # 3. CIRCADIAN BASELINE & OUTLIER NIGHTS
        # ------------------------------------------------------------------
        f4_card = Card(parent)
        f4_card.pack(fill="x", padx=6, pady=(0, 10))
        _make_section_hdr(
            f4_card,
            "📈 Circadian Rhythm Baseline & Outlier Nights",
            "Weekday vs. weekend rhythm profile with Z-Score detection of your most unusual late-night sessions.",
            accent="#FBBF24",
        )

        f4_split = ctk.CTkFrame(f4_card, fg_color="transparent")
        f4_split.pack(fill="x", padx=12, pady=(0, 12))
        f4_split.grid_columnconfigure(0, weight=3)
        f4_split.grid_columnconfigure(1, weight=2)

        # Left: Weekday vs Weekend 24h Curve
        wd_h = anomalies.get("weekday_avg_hourly_mins") or [0.0] * 24
        we_h = anomalies.get("weekend_avg_hourly_mins") or [0.0] * 24
        fig4 = Figure(figsize=(5.2, 2.2), dpi=100, facecolor=theme.SURFACE)
        ax4 = fig4.add_subplot(111)
        ax4.set_facecolor("#101211")
        hrs = list(range(24))
        ax4.plot(hrs, wd_h, color="#1DB954", linewidth=2.2, label="Weekday Avg")
        ax4.plot(hrs, we_h, color="#FBBF24", linewidth=2.2, linestyle="--", label="Weekend Avg")
        ax4.fill_between(hrs, wd_h, alpha=0.14, color="#1DB954")
        ax4.set_xticks(range(0, 24, 3))
        ax4.set_xticklabels([f"{h:02d}:00" for h in range(0, 24, 3)], fontsize=7.5, color=theme.TEXT_MUTED)
        ax4.set_ylabel("Avg Mins / Day", fontsize=8, color=theme.TEXT_MUTED)
        ax4.tick_params(axis="y", labelcolor=theme.TEXT_MUTED, labelsize=7.5)
        ax4.legend(facecolor="#181B19", edgecolor=theme.BORDER, labelcolor=theme.TEXT, fontsize=8)
        for sp in ax4.spines.values():
            sp.set_color(theme.BORDER)
        fig4.tight_layout()
        cw4 = FigureCanvasTkAgg(fig4, master=f4_split)
        cw4.draw()
        cw4.get_tk_widget().grid(row=0, column=0, sticky="nsew", padx=4)

        # Right: Top Outlier Nights List
        out_box = ctk.CTkFrame(f4_split, fg_color=theme.SURFACE_ALT, corner_radius=10)
        out_box.grid(row=0, column=1, sticky="nsew", padx=6)
        make_label(out_box, "🚨 Detected Outlier Nights / Spike Days", theme.FONT_BODY, "#FBBF24").pack(
            anchor="w", padx=12, pady=(10, 4)
        )
        outliers = anomalies.get("outlier_nights") or []
        if not outliers:
            make_label(out_box, "Your listening routine has zero extreme anomalies!", theme.FONT_SMALL, theme.TEXT_MUTED).pack(
                anchor="w", padx=12, pady=8
            )
        for ol in outliers[:4]:
            orow = ctk.CTkFrame(out_box, fg_color=theme.SURFACE, corner_radius=8)
            orow.pack(fill="x", padx=10, pady=3)
            s_disp = ol["top_song"] if len(ol["top_song"]) <= 18 else ol["top_song"][:17] + "…"
            make_label(
                orow,
                f"{ol['date']}  (Z=+{ol['z_score']}σ)  ·  {ol['metric_label']}\n🎵 {s_disp} ({ol['top_plays']}x)",
                theme.FONT_SMALL,
                theme.TEXT,
            ).pack(side="left", padx=10, pady=6)
            make_song_action_buttons(
                orow, ol["top_song"], ol["top_artist"], ol.get("spotify_track_uri", ""), ol.get("spotify_url", "")
            ).pack(side="right", padx=6, pady=4)

    def _draw_dsp_eq_canvas(self) -> None:
        """Pro Audio Mixer 24-Band Segmented LED Spectrum Analyzer synced to real-time FFT audio."""
        c = self._dsp_eq_canvas
        if c is None or not c.winfo_exists():
            return
        c.delete("all")
        w = max(920, c.winfo_width())
        h = 144
        n_bands = 24
        margin_x = 34
        top_pad = 28
        bot_pad = 20
        usable_w = w - 2 * margin_x
        usable_h = h - top_pad - bot_pad

        # Initialize smoothed mixer levels & gravity peak-hold caps
        if not hasattr(self, "_mixer_levels") or len(self._mixer_levels) != n_bands:
            self._mixer_levels = [6.0] * n_bands
            self._mixer_peaks = [6.0] * n_bands
            self._mixer_peak_hold = [0] * n_bands

        live_spec = SHARED_AUDIO.get_live_spectrum(n_bands=n_bands)
        is_live = live_spec is not None

        if is_live:
            targets = live_spec
        else:
            # Subtle warm idle floor when paused (no fake wild sine wave!)
            targets = [5.0 + 3.0 * (0.5 + 0.5 * math.sin(self._vibe_phase * 0.45 + i * 0.35)) for i in range(n_bands)]

        # Smooth Attack (fast punch on beats) / Decay (smooth fall) + Gravity Peak-Hold
        for i in range(n_bands):
            tgt = float(targets[i])
            cur = self._mixer_levels[i]
            if tgt >= cur:
                cur = cur + (tgt - cur) * 0.68  # snappy beat attack
            else:
                cur = cur + (tgt - cur) * 0.24  # smooth mixer decay
            self._mixer_levels[i] = max(0.0, min(100.0, cur))

            if cur >= self._mixer_peaks[i]:
                self._mixer_peaks[i] = cur
                self._mixer_peak_hold[i] = 10  # hold peak cap briefly
            else:
                if self._mixer_peak_hold[i] > 0:
                    self._mixer_peak_hold[i] -= 1
                else:
                    self._mixer_peaks[i] = max(cur, self._mixer_peaks[i] - 2.4)

        # Background dB gridlines
        for frac, db_lbl in [(0.0, "0dB"), (0.33, "-6dB"), (0.66, "-18dB"), (1.0, "-∞")]:
            gy = top_pad + frac * usable_h
            c.create_line(margin_x, gy, w - margin_x, gy, fill="#19201C", width=1)
            c.create_text(margin_x - 6, gy, anchor="e", text=db_lbl, fill="#4E5B54", font=(theme.FONT_FAMILY, 8))

        # Draw 24 Segmented LED Columns + Peak-Hold Caps
        n_segs = 14
        seg_gap = 2.0
        seg_h = max(2.0, (usable_h - (n_segs - 1) * seg_gap) / n_segs)
        slot_w = usable_w / n_bands
        bar_w = max(8.0, slot_w - 7.0)

        for i in range(n_bands):
            x0 = margin_x + i * slot_w + 3.5
            x1 = x0 + bar_w
            lit_segs = int(round((self._mixer_levels[i] / 100.0) * n_segs))

            for s_i in range(n_segs):
                sy1 = (h - bot_pad) - s_i * (seg_h + seg_gap)
                sy0 = sy1 - seg_h
                if s_i < lit_segs:
                    if s_i >= 12:
                        scol = "#FB7185"  # Clipping peak red/coral
                    elif s_i >= 9:
                        scol = "#FBBF24"  # Hot amber/gold
                    elif s_i >= 5:
                        scol = "#34D399"  # Mid mint
                    else:
                        scol = "#1DB954"  # Deep emerald bass/body
                else:
                    scol = "#131916"  # Unlit LED cell
                c.create_rectangle(x0, sy0, x1, sy1, fill=scol, outline="")

            # Floating Peak-Hold Cap
            if is_live and self._mixer_peaks[i] > 6.0:
                p_y = (h - bot_pad) - (self._mixer_peaks[i] / 100.0) * usable_h
                c.create_rectangle(x0, p_y - 2.5, x1, p_y, fill="#F4F6F5", outline="")

        # Frequency Axis Labels (like a real studio mixer)
        for band_idx, f_lbl in [(0, "60Hz"), (5, "180Hz"), (10, "500Hz"), (14, "1.5kHz"), (19, "5kHz"), (23, "12kHz")]:
            fx = margin_x + band_idx * slot_w + bar_w / 2 + 3.5
            c.create_text(fx, h - 9, text=f_lbl, fill="#637069", font=(theme.FONT_FAMILY, 8))

        # Top Mixer HUD
        status_pill = "LIVE AUDIO SYNC" if is_live else "STANDBY · PRESS ▶ PREVIEW ON ANY TRACK"
        c.create_text(
            margin_x,
            10,
            anchor="nw",
            text=f"MIXER SPECTRUM (24-BAND FFT)  ·  {self._dsp_active_label}",
            fill="#1DB954" if is_live else "#8F9B94",
            font=(theme.FONT_DISPLAY, 10, "bold"),
        )
        c.create_text(
            w - margin_x,
            10,
            anchor="ne",
            text=status_pill,
            fill="#1ED760" if is_live else "#637069",
            font=(theme.FONT_DISPLAY, 9, "bold"),
        )

    def _start_real_dsp_scan(self) -> None:
        if getattr(self, "_dsp_scanning", False):
            return
        import threading
        from pipeline.deep_analytics import analyze_audio_file_dsp
        from services.media_service import fetch_verified_media

        top_items = list(self.top_songs_dict.items())[:8]
        if not top_items:
            return
        self._dsp_scanning = True
        self.dsp_scan_btn.configure(text="⏳ Scanning FFT & BPM...", state="disabled")
        for child in self.dsp_results_frame.winfo_children():
            child.destroy()

        def _worker() -> None:
            scanned: list[dict[str, Any]] = []
            for idx, (s_name, info) in enumerate(top_items, start=1):
                art = info.get("artist_name", "-")
                uri = info.get("spotify_track_uri", "")
                self._dsp_active_label = f"Analyzing [{idx}/{len(top_items)}]: {s_name} — {art}..."
                media = fetch_verified_media(s_name, art, allow_network=True)
                p_path = media.get("preview_path") or ""
                dsp = analyze_audio_file_dsp(p_path) if p_path else None
                if dsp:
                    self._dsp_eq_bands = list(dsp.get("eq_bands") or self._dsp_eq_bands)
                    scanned.append({
                        "song_name": s_name,
                        "artist_name": art,
                        "spotify_track_uri": uri,
                        **dsp,
                    })

            def _render_results() -> None:
                self._dsp_scanning = False
                try:
                    self.dsp_scan_btn.configure(text="🔄 Re-Scan Real Audio DSP", state="normal")
                except Exception:
                    pass
                for ch in self.dsp_results_frame.winfo_children():
                    ch.destroy()
                if not scanned:
                    make_label(
                        self.dsp_results_frame,
                        "No preview audio could be decoded (check internet or ffmpeg).",
                        theme.FONT_SMALL,
                        theme.WARNING,
                    ).pack(anchor="w", padx=6, pady=4)
                    return

                avg_bpm = round(sum(x["bpm"] for x in scanned) / len(scanned), 1)
                avg_en = round(sum(x["energy_pct"] for x in scanned) / len(scanned), 1)
                avg_br = round(sum(x["brightness_pct"] for x in scanned) / len(scanned), 1)
                self._dsp_active_label = (
                    f"Scanned {len(scanned)} Real Waveforms  ·  Avg Tempo: {avg_bpm} BPM  ·  "
                    f"Avg Energy: {avg_en}%  ·  Avg Brightness: {avg_br}%"
                )

                grid = ctk.CTkFrame(self.dsp_results_frame, fg_color="transparent")
                grid.pack(fill="x")
                grid.grid_columnconfigure((0, 1), weight=1)
                for i, item in enumerate(scanned):
                    row = ctk.CTkFrame(grid, fg_color=theme.SURFACE_ALT, corner_radius=8)
                    row.grid(row=i // 2, column=i % 2, sticky="nsew", padx=4, pady=3)
                    s_disp = item["song_name"] if len(item["song_name"]) <= 20 else item["song_name"][:19] + "…"
                    make_label(
                        row,
                        f"🎵 {s_disp} — {item['artist_name']}\n"
                        f"{item['vibe_label']}  ·  {item['bpm']} BPM  ·  Energy {item['energy_pct']}%  ·  Bright {item['brightness_pct']}%",
                        theme.FONT_SMALL,
                        theme.TEXT,
                    ).pack(side="left", padx=10, pady=6)
                    make_song_action_buttons(
                        row, item["song_name"], item["artist_name"], item.get("spotify_track_uri", "")
                    ).pack(side="right", padx=6, pady=4)

            try:
                self.host.after(0, _render_results)
            except Exception:
                pass

        threading.Thread(target=_worker, daemon=True).start()
