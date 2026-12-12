"""Stage 3 - Results dashboard.

Shows only what the analysis returned. Missing data (None) is labelled
"Not available"; real zeros are shown as zeros. Switching All / Music only /
Podcast only just shows or hides section frames that were built once from the
already-loaded result - nothing is recomputed or recreated.
"""
from __future__ import annotations

import hashlib
import threading
import urllib.parse
import urllib.request
import webbrowser
from io import BytesIO
from pathlib import Path
from tkinter import filedialog, messagebox

import customtkinter as ctk
from PIL import Image, ImageDraw

from models.analysis_request import AnalysisMode, AnalysisRequest
from models.result_models import AnalysisResult, RankedItem, ViewMode, sections_for_mode
from services import export_service as ex
from services.formatting import NOT_AVAILABLE, format_duration, format_number
from services.media_service import SHARED_AUDIO, fetch_verified_media
from ui import charts, theme
from ui.components import ChartCard, Card, MessageCard, RankedList, StatCard, StatusLabel, make_label
from ui.explorer_tabs import StepViewsManager, make_song_action_buttons
from ui.icons import get_icon

STEP_NAMES = (
    "1. Your Story",
    "2. Discovery",
    "3. Playlist Builder",
)

TUTORIAL_GUIDES = (
    ("Your Story", "Read how your listening eras evolved over time and explore each chapter on the timeline."),
    ("Discovery", "Explore similar artists, recommended albums, and unplayed tracks matched to your taste."),
    ("Playlist Builder", "Select any mood, era, or Fourier sound profile from the dropdown to build and export your playlist."),
)

MODE_LABELS = {"All": ViewMode.ALL, "Music only": ViewMode.MUSIC}
NOTHING = "(nothing available)"

GENRE_UNAVAILABLE = ("Genre information is unavailable. Spotify's listening-history export does not "
                     "contain genres and the analysis did not provide any, so none are shown or guessed.")
RECS_UNAVAILABLE = ("No recommendations are available. They are only shown when the analysis component "
                    "provides them from an approved source.")

DRAFT_VIEW_OPTIONS = [
    "Top Songs",
    "Top Artists",
    "Top Genres",
    "Top Albums",
    "Device Summary",
    "Time Summary",
]

PAGE_SIZE_OPTIONS = ["5", "10", "15", "20", "50"]

TH_TO_EN_DAY = {
    "วันจันทร์": "Monday",
    "วันอังคาร": "Tuesday",
    "วันพุธ": "Wednesday",
    "วันพฤหัสบดี": "Thursday",
    "วันศุกร์": "Friday",
    "วันเสาร์": "Saturday",
    "วันอาทิตย์": "Sunday",
}

TH_TO_EN_PERIOD = {
    "เช้า (06:00-08:59)": "Morning (06:00-08:59)",
    "สาย (09:00-11:59)": "Late Morning (09:00-11:59)",
    "เที่ยง (12:00-12:59)": "Noon (12:00-12:59)",
    "บ่าย (13:00-15:59)": "Afternoon (13:00-15:59)",
    "เย็น (16:00-18:59)": "Evening (16:00-18:59)",
    "กลางคืน (19:00-23:59)": "Night (19:00-23:59)",
    "หลังเที่ยงคืน (00:00-05:59)": "After Midnight (00:00-05:59)",
}


def _en_day(val: str | None) -> str:
    if not val:
        return "-"
    s = str(val).strip()
    if s in TH_TO_EN_DAY:
        return TH_TO_EN_DAY[s]
    for th_k, en_v in TH_TO_EN_DAY.items():
        if th_k in s or th_k.replace("วัน", "") in s:
            return en_v
    return s


def _en_period(val: str | None) -> str:
    if not val:
        return "-"
    s = str(val).strip()
    if s in TH_TO_EN_PERIOD:
        return TH_TO_EN_PERIOD[s]
    prefix_map = [
        ("หลังเที่ยงคืน", "After Midnight (00:00-05:59)"),
        ("กลางคืน", "Night (19:00-23:59)"),
        ("สาย", "Late Morning (09:00-11:59)"),
        ("เที่ยง", "Noon (12:00-12:59)"),
        ("เช้า", "Morning (06:00-08:59)"),
        ("บ่าย", "Afternoon (13:00-15:59)"),
        ("เย็น", "Evening (16:00-18:59)"),
    ]
    for th_prefix, en_label in prefix_map:
        if s.startswith(th_prefix) or th_prefix in s:
            return en_label
    return s


def describe_range(request: AnalysisRequest | None, result: AnalysisResult) -> str:
    if request is not None and request.filter_settings:
        fs = request.filter_settings
        if fs.get("all_time"):
            return "Analyzed period: all available listening history"
        parts = []
        if fs.get("year"):
            parts.append(f"Year {fs['year']}")
        if fs.get("month"):
            parts.append(f"Month {fs['month']}")
        if fs.get("day"):
            parts.append(f"Day {fs['day']}")
        if fs.get("start_time") and fs.get("end_time"):
            parts.append(f"Time {fs['start_time']} - {fs['end_time']}")
        if parts:
            return "Analyzed period: " + ", ".join(parts)
    if request is not None and request.mode is AnalysisMode.DATE_RANGE and request.start_date and request.end_date:
        return f"Analyzed period: {request.start_date.isoformat()} to {request.end_date.isoformat()} (both days included)"
    if request is not None:
        return "Analyzed period: all available listening history"
    m = result.metadata
    if m.range_start and m.range_end:
        return f"Analyzed period: {m.range_start} to {m.range_end}"
    return "Analyzed period: not specified"


class ResultsPage(ctk.CTkFrame):
    def __init__(self, master, result: AnalysisResult, request: AnalysisRequest | None, on_back):
        super().__init__(master, fg_color=theme.BG)
        self.result = result
        self.request = request
        self.on_back = on_back
        self.mode = ViewMode.ALL
        self._sections: dict[str, ctk.CTkFrame] = {}     # built lazily, then reused
        self._charts: dict[str, tuple[str, ChartCard]] = {}  # key -> (label, card)
        self._tables = ex.available_tables(result)
        self._table_options: dict[str, ex.Table] = {}
        self._chart_options: dict[str, ChartCard] = {}

        # Draft interactive state
        self._draft_view_key = DRAFT_VIEW_OPTIONS[0]
        self._page_size = 10
        self._page_offset = 0
        self._draft_content_frame: ctk.CTkFrame | None = None
        self.csv_menu = None
        self.png_menu = None
        self._current_step_idx = 0
        self._tutorial_visible = True
        self._show_numbers = True
        self._step_frames: dict[int, ctk.CTkFrame] = {}

        self._is_draft = isinstance(self.result.raw, dict) and "ui_views" in self.result.raw
        self._hours_anim_id: str | None = None
        self._step_manager = StepViewsManager(
            self,
            self.result.raw if self._is_draft else {},
            on_jump_step=self.go_to_step,
            show_numbers=self._show_numbers,
        )

        self._build()
        if not self._is_draft:
            self.set_view_mode(ViewMode.ALL)
        else:
            self._refresh_export_options()

    # ------------------------------------------------------------------ frame
    def _build(self) -> None:
        header = ctk.CTkFrame(self, fg_color="transparent")
        header.pack(fill="x", padx=theme.PAD, pady=(14, 6))
        from ui.icons import get_app_logo_ctk
        ctk.CTkLabel(
            header, text="", image=get_app_logo_ctk(size=32, bg=theme.ACCENT, fg=theme.ACCENT_TEXT)
        ).pack(side="left", padx=(0, 10))
        make_label(header, "Seesongs", theme.FONT_TITLE, theme.TEXT).pack(side="left")
        make_label(header, "  ·  " + describe_range(self.request, self.result), theme.FONT_SMALL, theme.TEXT_MUTED).pack(
            side="left", padx=8
        )
        ctk.CTkButton(header, text="Change Data", width=120, corner_radius=8, fg_color=theme.SURFACE_ALT,
                      hover_color=theme.BORDER, text_color=theme.TEXT, command=self._handle_back).pack(side="right", padx=(6, 0))
        self.theme_btn = ctk.CTkButton(
            header,
            text="Dark Mode" if theme.CURRENT_MODE == "light" else "Light Mode",
            width=100,
            corner_radius=8,
            fg_color=theme.SURFACE_ALT,
            hover_color=theme.BORDER,
            text_color=theme.TEXT,
            command=lambda: getattr(self.winfo_toplevel(), "toggle_theme", lambda: None)(),
        )
        self.theme_btn.pack(side="right", padx=4)
        if self._is_draft:
            self.tour_toggle_btn = ctk.CTkButton(
                header, text="Hide Guide", width=100, corner_radius=8, fg_color=theme.SURFACE_ALT,
                hover_color=theme.BORDER, text_color=theme.TEXT, command=self.toggle_tutorial
            )
            self.tour_toggle_btn.pack(side="right", padx=4)

        if self.result.metadata.is_mock:
            banner = ctk.CTkFrame(self, fg_color=theme.WARNING, corner_radius=8)
            banner.pack(fill="x", padx=theme.PAD, pady=4)
            make_label(banner, "MOCK DATA - these are sample values, NOT your real listening results.",
                       theme.FONT_SMALL, theme.ACCENT_TEXT, wraplength=900).pack(fill="x", padx=12, pady=6)

        if self._is_draft:
            # 1. Slim 1-Line Clean Guide Bar
            self.tutorial_banner = ctk.CTkFrame(
                self, fg_color=theme.SURFACE, corner_radius=10, border_width=1, border_color=theme.BORDER
            )
            self.tutorial_banner.pack(fill="x", padx=theme.PAD, pady=(2, 6))

            t_left = ctk.CTkFrame(self.tutorial_banner, fg_color="transparent")
            t_left.pack(side="left", fill="x", expand=True, padx=14, pady=6)
            self.tut_title_lbl = make_label(t_left, "", theme.FONT_HEADING, theme.ACCENT)
            self.tut_title_lbl.pack(side="left", padx=(0, 10))
            self.tut_body_lbl = make_label(t_left, "", theme.FONT_BODY, theme.TEXT_MUTED)
            self.tut_body_lbl.pack(side="left")

            t_right = ctk.CTkFrame(self.tutorial_banner, fg_color="transparent")
            t_right.pack(side="right", padx=10, pady=6)
            self.tut_prev_btn = ctk.CTkButton(
                t_right, text="Prev", width=76, height=28, corner_radius=6,
                fg_color=theme.SURFACE_ALT, hover_color=theme.BORDER, text_color=theme.TEXT, command=self.prev_step
            )
            self.tut_prev_btn.pack(side="left", padx=3)
            self.tut_next_btn = ctk.CTkButton(
                t_right, text="Next", width=86, height=28, corner_radius=6,
                fg_color=theme.ACCENT, hover_color=theme.ACCENT_HOVER,
                text_color=theme.ACCENT_TEXT, font=theme.FONT_BODY, command=self.next_step
            )
            self.tut_next_btn.pack(side="left", padx=3)

            # 2. Editorial Swiss-Grid Segmented Navigation Bar (Active = Crisp White, Text = Ink Black)
            self.step_nav = ctk.CTkSegmentedButton(
                self,
                values=list(STEP_NAMES),
                command=self._on_step_nav_clicked,
                height=38,
                font=theme.FONT_HEADING,
                fg_color=theme.SURFACE_ALT,
                selected_color=theme.BG,
                selected_hover_color="#FFFFFF",
                unselected_color=theme.SURFACE_ALT,
                unselected_hover_color=theme.BORDER,
                text_color=theme.TEXT,
            )
            self.step_nav.pack(fill="x", padx=theme.PAD, pady=(0, 6))
            self.step_nav.set(STEP_NAMES[0])

        selector = ctk.CTkFrame(self, fg_color="transparent")
        if not self._is_draft:
            selector.pack(fill="x", padx=theme.PAD, pady=8)
        make_label(selector, "Show:", theme.FONT_BODY, theme.TEXT_MUTED).pack(side="left", padx=(0, 10))
        self.mode_selector = ctk.CTkSegmentedButton(
            selector, values=list(MODE_LABELS), command=self._on_selector,
            selected_color=theme.ACCENT, selected_hover_color=theme.ACCENT_HOVER,
            unselected_color=theme.SURFACE_ALT, text_color=theme.TEXT)
        self.mode_selector.pack(side="left")
        self.mode_selector.set("All")

        if self._is_draft:
            self.step_host = ctk.CTkFrame(self, fg_color=theme.BG)
            self.step_host.pack(fill="both", expand=True, padx=theme.PAD - 6, pady=(2, 4))
            self._build_all_steps(self.step_host)
            self.go_to_step(0)
        else:
            self.scroll = ctk.CTkScrollableFrame(self, fg_color=theme.BG)
            self.scroll.pack(fill="both", expand=True, padx=theme.PAD - 6, pady=(2, 4))
            self._build_export_panel()

    # ------------------------------------------------------------------ Step-by-Step Navigation
    def toggle_numbers_mode(self) -> None:
        self._show_numbers = not self._show_numbers
        self._step_manager.show_numbers = self._show_numbers
        if self._show_numbers:
            self.numbers_toggle_btn.configure(
                text="Stats Mode", fg_color=theme.ACCENT, text_color=theme.ACCENT_TEXT
            )
        else:
            self.numbers_toggle_btn.configure(
                text="Story Mode", fg_color=theme.SURFACE_ALT, text_color=theme.TEXT
            )
        # Rebuild step frames cleanly to reflect human-friendly text vs numeric stats across every tab
        cur_idx = self._current_step_idx
        if self._step_manager.parallax_view is not None:
            self._step_manager.parallax_view.stop_audio()
            self._step_manager.parallax_view = None
        for f in self._step_frames.values():
            wrapper = getattr(f, "_parent_frame", f)
            try:
                wrapper.destroy()
            except Exception:
                f.destroy()
        self._step_frames.clear()
        self._build_all_steps(self.step_host)
        self.go_to_step(cur_idx)
        self.after(30, lambda: self._reset_step_scroll(self._step_frames[cur_idx]))

    def toggle_tutorial(self) -> None:
        self._tutorial_visible = not self._tutorial_visible
        if self._tutorial_visible:
            self.tutorial_banner.pack(fill="x", padx=theme.PAD, pady=(4, 6), before=self.step_nav)
            self.tour_toggle_btn.configure(text="Hide Guide")
        else:
            self.tutorial_banner.pack_forget()
            self.tour_toggle_btn.configure(text="Show Guide")

    def _on_step_nav_clicked(self, label: str) -> None:
        if label in STEP_NAMES:
            self.go_to_step(STEP_NAMES.index(label))

    def prev_step(self) -> None:
        if self._current_step_idx > 0:
            self.go_to_step(self._current_step_idx - 1)

    def next_step(self) -> None:
        if self._current_step_idx < len(STEP_NAMES) - 1:
            self.go_to_step(self._current_step_idx + 1)
        else:
            self.go_to_step(0)

    def go_to_step(self, step_idx: int) -> None:
        step_idx = max(0, min(len(STEP_NAMES) - 1, step_idx))
        self._current_step_idx = step_idx
        self.step_nav.set(STEP_NAMES[step_idx])

        # Update Tutorial Banner Text (no emojis)
        t_title, t_body = TUTORIAL_GUIDES[step_idx]
        self.tut_title_lbl.configure(text=t_title)
        self.tut_body_lbl.configure(text=t_body)
        self.tut_prev_btn.configure(state="normal" if step_idx > 0 else "disabled")
        self.tut_next_btn.configure(text="Next" if step_idx < len(STEP_NAMES) - 1 else "Restart")

        # Hide all step frames and show only the current step
        for f in self._step_frames.values():
            f.pack_forget()

        frame = self._step_frames[step_idx]
        frame.pack(fill="both", expand=True)
        if step_idx == 2 and hasattr(self._step_manager, "pl_rows_frame"):
            self._step_manager._refresh_playlist_rows()

        self.after_idle(lambda f=frame: self._reset_step_scroll(f))
        self._step_manager.trigger_step_animation(step_idx)

    def _handle_back(self) -> None:
        SHARED_AUDIO.fade_out(fade_ms=500)
        self.on_back()

    def _animate_overview_hours(self) -> None:
        if not hasattr(self, "total_hours_lbl"):
            return
        if not self._show_numbers:
            top_art = (self.result.raw.get("ui_views", {}).get("listener_type_summary") or {}).get("favorite_artist") or "your favorite artists"
            self.total_hours_lbl.configure(text=f"Your Soundtrack with {top_art}")
            return
        if self._hours_anim_id is not None:
            try:
                self.after_cancel(self._hours_anim_id)
            except Exception:
                pass
            self._hours_anim_id = None

        target = float(self.result.raw.get("total_listening_hours", 0.0))
        plays = int(self.result.raw.get("total_plays", 0))
        frames = 18

        def _tick(f_i: int) -> None:
            p = min(1.0, f_i / frames)
            ease = 1.0 - (1.0 - p) ** 3
            cur_h = target * ease
            cur_p = int(round(plays * ease))
            try:
                self.total_hours_lbl.configure(text=f"🎧 {cur_h:,.1f} Total Hours  ({cur_p:,} Plays)")
            except Exception:
                return
            if f_i < frames:
                self._hours_anim_id = self.after(18, lambda: _tick(f_i + 1))

        _tick(1)

    @staticmethod
    def _reset_step_scroll(step_scroll_frame) -> None:
        try:
            canvas = getattr(step_scroll_frame, "_parent_canvas", None)
            if canvas is not None:
                step_scroll_frame.update_idletasks()
                bbox = canvas.bbox("all")
                if bbox:
                    canvas.configure(scrollregion=bbox)
                canvas.yview_moveto(0.0)
        except Exception:
            pass

    def _build_all_steps(self, parent) -> None:
        for i in range(len(STEP_NAMES)):
            f = ctk.CTkScrollableFrame(parent, fg_color=theme.BG)
            self._step_frames[i] = f

        self._step_manager.build_step1_soundscape(self._step_frames[0])
        self._build_discovery_page(self._step_frames[1])
        self._step_manager.build_step6_mix_studio(self._step_frames[2])

    def _build_discovery_page(self, parent) -> None:
        raw = self.result.raw
        ui_views = raw.get("ui_views", {})
        dash = ctk.CTkFrame(parent, fg_color="transparent")
        dash.pack(fill="x", pady=(0, 8))
        dash.grid_columnconfigure((0, 1), weight=1)
        cross = raw.get("cross_discovery") or {}
        rediscovery = raw.get("rediscovery") or {}
        self._build_genre_discovery_section(dash, cross, row=0)
        self._build_underplayed_beat_section(dash, cross, row=1)
        self._build_forgotten_gems_section(dash, rediscovery, row=2)
        self._build_cross_discovery_section(dash, cross, row=3)
        self._build_similar_tracks_grid(dash, cross, row=4)
        self._build_recommended_songs_grid(dash, ui_views.get("recommended_songs_grid", {}), row=5)

    # ------------------------------------------------------------------ Step 1: Overview & Charts
    def _build_draft_dashboard(self, parent) -> None:
        raw = self.result.raw
        ui_views = raw.get("ui_views", {})
        habit = raw.get("listening_habit", {})
        profile = ui_views.get("listener_type_summary") or ui_views.get("listener_profile") or {}
        total_hours = raw.get("total_listening_hours", 0.0)

        dash = ctk.CTkFrame(parent, fg_color="transparent")
        dash.pack(fill="x", pady=(0, 8))
        dash.grid_columnconfigure((0, 1), weight=1)

        # 1. Clean Hero Metrics Bar (4 Spacious KPI Pills)
        summary_card = Card(dash)
        summary_card.grid(row=0, column=0, columnspan=2, sticky="ew", padx=6, pady=6)

        top_line = ctk.CTkFrame(summary_card, fg_color="transparent")
        top_line.pack(fill="x", padx=20, pady=(14, 8))
        self.total_hours_lbl = make_label(
            top_line, f"🎧 {total_hours:,.1f} Total Hours", theme.FONT_TITLE, theme.ACCENT
        )
        self.total_hours_lbl.pack(side="left")

        is_repeat = habit.get("is_repeat_listener", profile.get("is_repeat_listener", False))
        style_badge = "🔁 Repeat Listener" if is_repeat else "🧭 Explorer Listener"
        make_label(top_line, style_badge, theme.FONT_HEADING, theme.TEXT).pack(side="right")

        profile_grid = ctk.CTkFrame(summary_card, fg_color="transparent")
        profile_grid.pack(fill="x", padx=16, pady=(0, 14))
        profile_grid.grid_columnconfigure((0, 1, 2, 3), weight=1)
        fav_time_raw = profile.get("favorite_time_of_day")
        items = [
            ("TOP ARTIST", profile.get("favorite_artist") or "-"),
            ("#1 TRACK", next(iter(raw.get("top_song_list", {}).keys()), "-")),
            ("TOP GENRE", profile.get("favorite_genre") or "-"),
            ("PEAK HOUR", _en_period(fav_time_raw).split(" (")[0]),
        ]
        for idx, (lbl, val) in enumerate(items):
            box = ctk.CTkFrame(profile_grid, fg_color=theme.SURFACE_ALT, corner_radius=10)
            box.grid(row=0, column=idx, sticky="nsew", padx=5, pady=2)
            make_label(box, lbl, theme.FONT_SMALL, theme.ACCENT).pack(fill="x", padx=14, pady=(10, 2))
            s_val = str(val)
            if len(s_val) > 24:
                s_val = s_val[:23] + "…"
            make_label(box, s_val, theme.FONT_HEADING, theme.TEXT).pack(fill="x", padx=14, pady=(0, 10))

        # 2. Dropdown Selector for the 6 Views + Pagination Controls
        ctrl_card = Card(dash)
        ctrl_card.grid(row=1, column=0, columnspan=2, sticky="ew", padx=6, pady=4)
        ctrl_row = ctk.CTkFrame(ctrl_card, fg_color="transparent")
        ctrl_row.pack(fill="x", padx=16, pady=12)

        make_label(ctrl_row, "Select Category View:", theme.FONT_HEADING).pack(
            side="left", padx=(0, 10))
        self.draft_dropdown = ctk.CTkOptionMenu(
            ctrl_row, values=DRAFT_VIEW_OPTIONS, width=260,
            command=self._on_draft_view_change,
            fg_color=theme.ACCENT, button_color=theme.ACCENT_HOVER,
            text_color=theme.ACCENT_TEXT)
        self.draft_dropdown.set(self._draft_view_key)
        self.draft_dropdown.pack(side="left", padx=(0, 16))

        # Pagination / Page-size controls for bar charts
        self.page_ctrl_frame = ctk.CTkFrame(ctrl_row, fg_color="transparent")
        self.page_ctrl_frame.pack(side="right")
        make_label(self.page_ctrl_frame, "Items per chart:", theme.FONT_SMALL, theme.TEXT_MUTED).pack(
            side="left", padx=(0, 6))
        self.page_size_menu = ctk.CTkOptionMenu(
            self.page_ctrl_frame, values=PAGE_SIZE_OPTIONS, width=74,
            command=self._on_page_size_change,
            fg_color=theme.SURFACE_ALT, button_color=theme.BORDER)
        self.page_size_menu.set(str(self._page_size))
        self.page_size_menu.pack(side="left", padx=(0, 10))

        self.prev_page_btn = ctk.CTkButton(
            self.page_ctrl_frame, text="◀ Prev", width=78,
            fg_color=theme.SURFACE_ALT, hover_color=theme.BORDER,
            command=self._prev_draft_page)
        self.prev_page_btn.pack(side="left", padx=3)
        self.page_range_label = make_label(self.page_ctrl_frame, "Rank 1 - 10", theme.FONT_SMALL, theme.TEXT)
        self.page_range_label.pack(side="left", padx=8)
        self.next_page_btn = ctk.CTkButton(
            self.page_ctrl_frame, text="Next ▶", width=78,
            fg_color=theme.SURFACE_ALT, hover_color=theme.BORDER,
            command=self._next_draft_page)
        self.next_page_btn.pack(side="left", padx=3)

        # Dynamic View Container
        self._draft_content_frame = ctk.CTkFrame(dash, fg_color="transparent")
        self._draft_content_frame.grid(row=2, column=0, columnspan=2, sticky="ew")
        self._draft_content_frame.grid_columnconfigure((0, 1), weight=1)
        self._render_draft_view()

        # 3. Recommended New Artists & Albums (Cross-Artist Discovery synced with Mix Studio)
        self._build_cross_discovery_section(dash, raw.get("cross_discovery") or {}, row=3)

        # 4. Recommended Songs Grid grouped by Favorite Artists
        self._build_recommended_songs_grid(dash, ui_views.get("recommended_songs_grid", {}), row=4)

    def _on_draft_view_change(self, label: str) -> None:
        self._draft_view_key = label
        self._page_offset = 0
        self._render_draft_view()

    def _on_page_size_change(self, val: str) -> None:
        self._page_size = int(val) if val.isdigit() else 10
        self._page_offset = 0
        self._render_draft_view()

    def _dropdown_views(self) -> dict:
        ui_views = self.result.raw.get("ui_views", {})
        return ui_views.get("dropdown_views", ui_views)

    def _current_draft_rows(self) -> list[dict]:
        dv = self._dropdown_views()
        k = self._draft_view_key
        if "Top Songs" in k:
            return (dv.get("favorite_songs") or dv.get("top_songs_view") or {}).get("leaderboard", [])
        if "Top Artists" in k:
            return (dv.get("favorite_artists") or dv.get("top_artists_view") or {}).get("leaderboard", [])
        if "Top Genres" in k:
            return (dv.get("favorite_genres") or dv.get("top_genres_view") or {}).get("leaderboard", [])
        if "Top Albums" in k:
            return (dv.get("favorite_albums") or dv.get("top_albums_view") or {}).get("leaderboard", [])
        return []

    def _prev_draft_page(self) -> None:
        if self._page_offset >= self._page_size:
            self._page_offset -= self._page_size
        else:
            self._page_offset = 0
        self._render_draft_view()

    def _next_draft_page(self) -> None:
        rows = self._current_draft_rows()
        if self._page_offset + self._page_size < len(rows):
            self._page_offset += self._page_size
            self._render_draft_view()

    def _render_draft_view(self) -> None:
        if self._draft_content_frame is None:
            return
        for child in list(self._draft_content_frame.winfo_children() or []):
            child.destroy()

        dv = self._dropdown_views()
        k = self._draft_view_key

        is_ranked = any(tag in k for tag in ("Top Songs", "Top Artists", "Top Genres", "Top Albums"))
        if is_ranked:
            rows = self._current_draft_rows()
            total = len(rows)
            start = min(self._page_offset, max(0, total - 1)) if total else 0
            end = min(total, start + self._page_size)
            self.page_range_label.configure(
                text=f"Rank {start + 1} - {end} of {total}" if total else "No data"
            )
            self.prev_page_btn.configure(state="normal" if start > 0 else "disabled")
            self.next_page_btn.configure(state="normal" if end < total else "disabled")
            self.page_size_menu.configure(state="normal")
        else:
            self.page_range_label.configure(text="Pie Chart View (%)")
            self.prev_page_btn.configure(state="disabled")
            self.next_page_btn.configure(state="disabled")
            self.page_size_menu.configure(state="disabled")

        if "Top Songs" in k:
            rows = self._current_draft_rows()
            end_idx = min(len(rows), self._page_offset + self._page_size)
            fig = charts.draft_paginated_bar_chart(
                rows,
                f"Top Songs by Listening Hours (Rank {self._page_offset + 1} - {end_idx})" if rows else "Top Songs",
                label_fn=lambda r: f"{r.get('song_name')} - {r.get('artist_name')}",
                start=self._page_offset,
                count=self._page_size,
            )
            c_card = ChartCard(self._draft_content_frame, fig, height=380)
            c_card.grid(row=0, column=0, sticky="nsew", padx=6, pady=6)
            self._charts["music_draft_top_songs"] = ("Top Songs Chart", c_card)
            self._build_leaderboard_table(
                self._draft_content_frame,
                title="Top Songs Leaderboard (Sorted by Hours Played)",
                rows=rows[self._page_offset: self._page_offset + self._page_size],
                columns=[
                    ("rank", "#"),
                    ("song_name", "Song"),
                    ("artist_name", "Artist"),
                    ("album_name", "Album"),
                    ("hours_played", "Hours"),
                ],
                row=0, col=1,
            )

        elif "Top Artists" in k:
            rows = self._current_draft_rows()
            end_idx = min(len(rows), self._page_offset + self._page_size)
            fig = charts.draft_paginated_bar_chart(
                rows,
                f"Top Artists by Listening Hours (Rank {self._page_offset + 1} - {end_idx})" if rows else "Top Artists",
                label_fn=lambda r: r.get("artist_name", ""),
                start=self._page_offset,
                count=self._page_size,
            )
            c_card = ChartCard(self._draft_content_frame, fig, height=380)
            c_card.grid(row=0, column=0, sticky="nsew", padx=6, pady=6)
            self._charts["music_draft_top_artists"] = ("Top Artists Chart", c_card)
            self._build_leaderboard_table(
                self._draft_content_frame,
                title="Top Artists Leaderboard (Sorted by Hours Played)",
                rows=rows[self._page_offset: self._page_offset + self._page_size],
                columns=[
                    ("rank", "#"),
                    ("artist_name", "Artist"),
                    ("play_count", "Plays"),
                    ("hours_played", "Hours"),
                ],
                row=0, col=1,
            )

        elif "Top Genres" in k:
            gv = dv.get("favorite_genres") or dv.get("top_genres_view") or {}
            rows = self._current_draft_rows()
            most_genre = gv.get("most_listened_genre") or "-"
            banner = Card(self._draft_content_frame)
            banner.grid(row=0, column=0, columnspan=2, sticky="ew", padx=6, pady=(2, 6))
            make_label(banner, f"🎵 Most Listened Genre: {most_genre}",
                       theme.FONT_HEADING, theme.ACCENT).pack(fill="x", padx=16, pady=10)

            end_idx = min(len(rows), self._page_offset + self._page_size)
            fig = charts.draft_paginated_bar_chart(
                rows,
                f"Top Genres by Listening Hours (Rank {self._page_offset + 1} - {end_idx})" if rows else "Top Genres",
                label_fn=lambda r: r.get("genre_name") or r.get("genre") or "",
                start=self._page_offset,
                count=self._page_size,
            )
            c_card = ChartCard(self._draft_content_frame, fig, height=380)
            c_card.grid(row=1, column=0, sticky="nsew", padx=6, pady=6)
            self._charts["music_draft_top_genres"] = ("Top Genres Chart", c_card)
            normalized_rows = [
                {**r, "genre_display": r.get("genre_name") or r.get("genre") or "-"}
                for r in rows[self._page_offset: self._page_offset + self._page_size]
            ]
            self._build_leaderboard_table(
                self._draft_content_frame,
                title="Top Genres Leaderboard (Sorted by Hours Played)",
                rows=normalized_rows,
                columns=[
                    ("rank", "#"),
                    ("genre_display", "Genre"),
                    ("play_count", "Plays"),
                    ("hours_played", "Hours"),
                ],
                row=1, col=1,
            )

        elif "Top Albums" in k:
            rows = self._current_draft_rows()
            end_idx = min(len(rows), self._page_offset + self._page_size)
            fig = charts.draft_paginated_bar_chart(
                rows,
                f"Top Albums by Listening Hours (Rank {self._page_offset + 1} - {end_idx})" if rows else "Top Albums",
                label_fn=lambda r: r.get("album_name", ""),
                start=self._page_offset,
                count=self._page_size,
            )
            c_card = ChartCard(self._draft_content_frame, fig, height=380)
            c_card.grid(row=0, column=0, sticky="nsew", padx=6, pady=6)
            self._charts["music_draft_top_albums"] = ("Top Albums Chart", c_card)
            normalized_rows = [
                {
                    **r,
                    "top_song_display": r.get("most_played_song") or r.get("most_played_song_in_album") or "-",
                }
                for r in rows[self._page_offset: self._page_offset + self._page_size]
            ]
            self._build_leaderboard_table(
                self._draft_content_frame,
                title="Top Albums Leaderboard & Most Played Song in Album",
                rows=normalized_rows,
                columns=[
                    ("rank", "#"),
                    ("album_name", "Album"),
                    ("artist_name", "Artist"),
                    ("top_song_display", "Most Played Song in Album"),
                    ("hours_played", "Hours"),
                ],
                row=0, col=1,
            )

        elif "Device Summary" in k:
            ds = dv.get("device_summary") or dv.get("device_summary_view") or {}
            raw_pie = ds.get("pie_chart_data") or ds.get("pie_chart") or {}
            if isinstance(raw_pie, dict):
                slices = [
                    {
                        "platform": plat,
                        "play_count": info.get("play_count", 0),
                        "percentage": info.get("percentage", 0.0),
                    }
                    for plat, info in raw_pie.items()
                ]
            else:
                slices = list(raw_pie)

            fig = charts.draft_pie_chart(
                slices,
                "Listening Device Distribution (Device Summary %)",
                label_key="platform",
                pct_key="percentage",
            )
            c_card = ChartCard(self._draft_content_frame, fig, height=380)
            c_card.grid(row=0, column=0, sticky="nsew", padx=6, pady=6)
            self._charts["music_draft_devices"] = ("Device Summary Chart", c_card)
            self._build_leaderboard_table(
                self._draft_content_frame,
                title="Listening Breakdown by Device Platform",
                rows=slices,
                columns=[
                    ("platform", "Platform"),
                    ("play_count", "Plays"),
                    ("percentage", "Share (%)"),
                ],
                row=0, col=1,
            )

        elif "Time Summary" in k:
            tv = dv.get("time_summary") or dv.get("time_summary_view") or {}
            raw_tod = tv.get("time_of_day_pie") or tv.get("time_of_day_pie_chart") or {}
            raw_dow = tv.get("day_of_week_pie") or tv.get("day_of_week_pie_chart") or {}

            if isinstance(raw_tod, dict):
                tod_slices = [
                    {
                        "period": _en_period(k_th),
                        "hours_played": v.get("hours_played", 0.0),
                        "percentage": v.get("percentage_of_total_time", v.get("percentage", 0.0)),
                        "top_song": v.get("top_song") or "-",
                        "top_artist": v.get("top_artist") or "-",
                        "top_genre": v.get("top_genre") or "-",
                        "top_album": v.get("top_album") or "-",
                    }
                    for k_th, v in raw_tod.items()
                ]
            else:
                tod_slices = [
                    {**s, "period": _en_period(s.get("period")),
                     "percentage": s.get("percentage", s.get("percentage_of_total_time", 0.0))}
                    for s in raw_tod
                ]

            if isinstance(raw_dow, dict):
                dow_slices = [
                    {
                        "day": _en_day(k_th),
                        "hours_played": v.get("hours_played", 0.0),
                        "percentage": v.get("percentage_of_total_time", v.get("percentage", 0.0)),
                        "top_song": v.get("top_song") or "-",
                        "top_artist": v.get("top_artist") or "-",
                        "top_genre": v.get("top_genre") or "-",
                        "top_album": v.get("top_album") or "-",
                    }
                    for k_th, v in raw_dow.items()
                ]
            else:
                dow_slices = [
                    {**s, "day": _en_day(s.get("day")),
                     "percentage": s.get("percentage", s.get("percentage_of_total_time", 0.0))}
                    for s in raw_dow
                ]

            fig_tod = charts.draft_pie_chart(
                tod_slices,
                "Listening Share by Time of Day (%)",
                label_key="period",
                pct_key="percentage",
            )
            c_tod = ChartCard(self._draft_content_frame, fig_tod, height=360)
            c_tod.grid(row=0, column=0, sticky="nsew", padx=6, pady=6)
            self._charts["music_draft_time_of_day"] = ("Time of Day Chart", c_tod)
            self._build_leaderboard_table(
                self._draft_content_frame,
                title="7 Time-of-Day Periods (Top Song / Artist / Genre / Album)",
                rows=tod_slices,
                columns=[
                    ("period", "Time Period"),
                    ("percentage", "%"),
                    ("top_song", "Top Song"),
                    ("top_artist", "Top Artist"),
                    ("top_genre", "Top Genre"),
                    ("top_album", "Top Album"),
                ],
                row=0, col=1,
            )

            fig_dow = charts.draft_pie_chart(
                dow_slices,
                "Listening Share by Day of Week (%)",
                label_key="day",
                pct_key="percentage",
            )
            c_dow = ChartCard(self._draft_content_frame, fig_dow, height=360)
            c_dow.grid(row=1, column=0, sticky="nsew", padx=6, pady=6)
            self._charts["music_draft_day_of_week"] = ("Day of Week Chart", c_dow)
            self._build_leaderboard_table(
                self._draft_content_frame,
                title="7 Days of the Week (Top Song / Artist / Genre / Album)",
                rows=dow_slices,
                columns=[
                    ("day", "Day of Week"),
                    ("percentage", "%"),
                    ("top_song", "Top Song"),
                    ("top_artist", "Top Artist"),
                    ("top_genre", "Top Genre"),
                    ("top_album", "Top Album"),
                ],
                row=1, col=1,
            )
        if self.csv_menu is not None:
            self._refresh_export_options()

    def _build_leaderboard_table(self, parent, title: str, rows: list[dict],
                                 columns: list[tuple[str, str]], row: int, col: int) -> None:
        card = Card(parent)
        card.grid(row=row, column=col, sticky="nsew", padx=6, pady=6)
        make_label(card, title, theme.FONT_HEADING).pack(fill="x", padx=14, pady=(12, 6))
        if not rows:
            make_label(card, "No data available in this section.", theme.FONT_BODY, theme.TEXT_MUTED).pack(
                fill="x", padx=14, pady=12)
            return

        table_frame = ctk.CTkFrame(card, fg_color="transparent")
        table_frame.pack(fill="both", expand=True, padx=12, pady=(0, 12))
        for c_idx in range(len(columns)):
            table_frame.grid_columnconfigure(c_idx, weight=1 if c_idx > 0 else 0)

        # Header
        for c_idx, (_key, header_text) in enumerate(columns):
            make_label(table_frame, header_text, theme.FONT_SMALL, theme.ACCENT).grid(
                row=0, column=c_idx, sticky="w", padx=6, pady=(2, 6))

        for r_idx, item in enumerate(rows, start=1):
            for c_idx, (key, _hdr) in enumerate(columns):
                val = item.get(key, "-")
                if isinstance(val, float):
                    text = f"{val:,.2f}"
                elif val is None or val == "":
                    text = "-"
                else:
                    text = str(val)
                if len(text) > 28:
                    text = text[:27] + "…"
                make_label(
                    table_frame, text, theme.FONT_SMALL,
                    theme.TEXT if c_idx <= 1 else theme.TEXT_MUTED
                ).grid(row=r_idx, column=c_idx, sticky="w", padx=6, pady=2)

    def _get_cover_placeholder(self, size: int) -> ctk.CTkImage:
        cache = getattr(self, "_thumb_placeholders", None)
        if cache is None:
            cache = {}
            self._thumb_placeholders = cache
        if size not in cache:
            img = Image.new("RGB", (size, size), (230, 228, 221))
            draw = ImageDraw.Draw(img)
            draw.rectangle([0, 0, size, max(3, size // 10)], fill=(225, 29, 72))
            bar_w = max(2, size // 12)
            cx, cy = size // 2, int(size * 0.56)
            for idx_b, h_ratio in enumerate((-1, 0, 1)):
                bx = cx + h_ratio * (bar_w * 2)
                bh = int(size * (0.26 if h_ratio == 0 else 0.16))
                draw.rectangle([bx - bar_w // 2, cy - bh, bx + bar_w // 2, cy + bh], fill=(17, 17, 17))
            cache[size] = ctk.CTkImage(light_image=img, dark_image=img, size=(size, size))
        return cache[size]

    def _attach_cover_thumb(
        self,
        parent_row,
        song: str,
        artist: str,
        cover_url: str = "",
        size: int = 36,
    ) -> ctk.CTkLabel:
        lbl = ctk.CTkLabel(
            parent_row,
            text="",
            image=self._get_cover_placeholder(size),
            width=size,
            height=size,
        )
        lbl.pack(side="left", padx=(8, 4), pady=6)

        if not hasattr(self, "_cover_img_cache"):
            self._cover_img_cache: dict[str, ctk.CTkImage] = {}

        cache_key = f"{artist}|{song}|{cover_url}|{size}"
        if cache_key in self._cover_img_cache:
            lbl.configure(image=self._cover_img_cache[cache_key])
            return lbl

        def _load() -> None:
            try:
                pil_img: Image.Image | None = None
                url = (cover_url or "").strip()
                if url:
                    req = urllib.request.Request(url, headers={"User-Agent": "SongAnalyzer/1.0"})
                    with urllib.request.urlopen(req, timeout=5) as resp:
                        pil_img = Image.open(BytesIO(resp.read())).convert("RGB")
                else:
                    media = fetch_verified_media(song, artist, allow_network=True)
                    cpath = media.get("cover_path")
                    if cpath and Path(cpath).exists():
                        pil_img = Image.open(cpath).convert("RGB")
                if pil_img is None:
                    return
                w, h = pil_img.size
                side = min(w, h)
                left = (w - side) // 2
                top = (h - side) // 2
                pil_img = pil_img.crop((left, top, left + side, top + side)).resize(
                    (size, size), Image.Resampling.LANCZOS
                )
                ctk_img = ctk.CTkImage(light_image=pil_img, dark_image=pil_img, size=(size, size))
                self._cover_img_cache[cache_key] = ctk_img

                def _apply() -> None:
                    try:
                        if lbl.winfo_exists():
                            lbl.configure(image=ctk_img)
                    except Exception:
                        pass

                lbl.after(0, _apply)
            except Exception:
                pass

        threading.Thread(target=_load, daemon=True).start()
        return lbl

    def _build_genre_discovery_section(self, parent, cross: dict, row: int) -> None:
        rec_genres = cross.get("recommended_genres") or []
        if not rec_genres:
            return
        card = Card(parent)
        card.grid(row=row, column=0, columnspan=2, sticky="ew", padx=6, pady=8)

        hdr = ctk.CTkFrame(card, fg_color="transparent")
        hdr.pack(fill="x", padx=18, pady=(14, 8))
        make_label(hdr, "Genres You Might Like Next", theme.FONT_HEADING, theme.ACCENT).pack(side="left")

        grid = ctk.CTkFrame(card, fg_color="transparent")
        grid.pack(fill="x", padx=12, pady=(0, 14))
        grid.grid_columnconfigure((0, 1), weight=1)

        for idx, g in enumerate(rec_genres[:6]):
            g_card = ctk.CTkFrame(grid, fg_color=theme.SURFACE_ALT, corner_radius=10)
            g_card.grid(row=idx // 2, column=idx % 2, sticky="nsew", padx=6, pady=5)
            s_art = g.get("sample_artist", "")
            s_song = g.get("sample_song", "")
            make_song_action_buttons(g_card, s_song, s_art, "", g.get("spotify_url", "")).pack(
                side="right", padx=10, pady=10
            )
            txt_box = ctk.CTkFrame(g_card, fg_color="transparent")
            txt_box.pack(side="left", fill="x", expand=True, padx=12, pady=8)
            make_label(txt_box, g.get("genre_name", "-"), theme.FONT_BODY, theme.TEXT).pack(anchor="w")
            make_label(
                txt_box,
                f"{g.get('reason', '')} · e.g. {s_art} — {s_song}",
                theme.FONT_SMALL,
                theme.TEXT_MUTED,
                wraplength=260,
            ).pack(anchor="w")

    def _build_underplayed_beat_section(self, parent, cross: dict, row: int) -> None:
        matches = cross.get("underplayed_beat_matches") or []
        if not matches:
            return
        card = Card(parent)
        card.grid(row=row, column=0, columnspan=2, sticky="ew", padx=6, pady=8)

        hdr = ctk.CTkFrame(card, fg_color="transparent")
        hdr.pack(fill="x", padx=18, pady=(14, 4))
        make_label(hdr, "Hidden Artists Matched to Your Beat", theme.FONT_HEADING, theme.ACCENT).pack(side="left")
        make_label(
            card,
            "Artists you barely played (1–8 times), matched by Fourier waveform & BPM to your top favorites.",
            theme.FONT_SMALL,
            theme.TEXT_MUTED,
        ).pack(anchor="w", padx=18, pady=(0, 10))

        grid = ctk.CTkFrame(card, fg_color="transparent")
        grid.pack(fill="x", padx=12, pady=(0, 14))
        grid.grid_columnconfigure((0, 1), weight=1)

        for idx, item in enumerate(matches[:6]):
            r = ctk.CTkFrame(grid, fg_color=theme.SURFACE_ALT, corner_radius=10)
            r.grid(row=idx // 2, column=idx % 2, sticky="nsew", padx=6, pady=4)
            song_name = item.get("song_name", "-")
            artist_name = item.get("artist_name", "-")
            self._attach_cover_thumb(r, song_name, artist_name, item.get("cover_url", ""), size=36)
            make_song_action_buttons(
                r, song_name, artist_name, item.get("spotify_track_uri", ""), item.get("spotify_url", "")
            ).pack(side="right", padx=8, pady=6)
            txt_box = ctk.CTkFrame(r, fg_color="transparent")
            txt_box.pack(side="left", fill="x", expand=True, padx=6, pady=8)
            disp_title = f"{song_name} — {artist_name}"
            if len(disp_title) > 32:
                disp_title = disp_title[:31] + "…"
            make_label(txt_box, disp_title, theme.FONT_SMALL, theme.TEXT).pack(anchor="w")
            meta_txt = (
                f"Played {item.get('plays_in_history', 1)}x · {item.get('sound_match_pct', 85):.0f}% Beat Match · {item.get('bpm', 0)} BPM"
                if self._show_numbers
                else f"Barely played · {item.get('vibe_label', 'Matched Beat')}"
            )
            make_label(txt_box, meta_txt, theme.FONT_SMALL, theme.ACCENT).pack(anchor="w")

    def _build_forgotten_gems_section(self, parent, rediscovery: dict, row: int) -> None:
        gems = rediscovery.get("forgotten_gems") or []
        if not gems:
            return
        card = Card(parent)
        card.grid(row=row, column=0, columnspan=2, sticky="ew", padx=6, pady=8)

        hdr = ctk.CTkFrame(card, fg_color="transparent")
        hdr.pack(fill="x", padx=18, pady=(14, 8))
        make_label(hdr, "Dust Off Old Favorites (Forgotten Gems)", theme.FONT_HEADING, theme.ACCENT).pack(side="left")
        ctk.CTkButton(
            hdr,
            text="Open in Playlist Builder",
            height=30,
            corner_radius=6,
            fg_color=theme.ACCENT,
            hover_color=theme.ACCENT_HOVER,
            text_color=theme.ACCENT_TEXT,
            font=theme.FONT_SMALL,
            command=lambda: (
                self._step_manager._load_preset_code("gems", "Forgotten Gems"),
                self.go_to_step(2),
            ),
        ).pack(side="right")

        grid = ctk.CTkFrame(card, fg_color="transparent")
        grid.pack(fill="x", padx=12, pady=(0, 14))
        grid.grid_columnconfigure((0, 1), weight=1)

        for idx, g in enumerate(gems[:6]):
            r = ctk.CTkFrame(grid, fg_color=theme.SURFACE_ALT, corner_radius=10)
            r.grid(row=idx // 2, column=idx % 2, sticky="nsew", padx=6, pady=4)
            song_name = g.get("song_name", "-")
            artist_name = g.get("artist_name", "-")
            self._attach_cover_thumb(r, song_name, artist_name, "", size=36)
            make_song_action_buttons(
                r, song_name, artist_name, g.get("spotify_track_uri", ""), g.get("spotify_url", "")
            ).pack(side="right", padx=8, pady=6)
            txt_box = ctk.CTkFrame(r, fg_color="transparent")
            txt_box.pack(side="left", fill="x", expand=True, padx=6, pady=8)
            disp_title = f"{song_name} — {artist_name}"
            if len(disp_title) > 32:
                disp_title = disp_title[:31] + "…"
            make_label(txt_box, disp_title, theme.FONT_SMALL, theme.TEXT).pack(anchor="w")
            days_ago = g.get("days_since_last_play", 0)
            plays = g.get("play_count", 0)
            sub_txt = (
                f"{plays} plays · Last heard {days_ago} days ago"
                if self._show_numbers
                else f"Old favorite · {g.get('last_played_date', 'Revisit this track')}"
            )
            make_label(txt_box, sub_txt, theme.FONT_SMALL, theme.TEXT_MUTED).pack(anchor="w")

    def _build_cross_discovery_section(self, parent, cross: dict, row: int) -> None:
        rec_artists = cross.get("recommended_artists") or []
        rec_albums = cross.get("recommended_albums") or []
        if not rec_artists and not rec_albums:
            return

        card = Card(parent)
        card.grid(row=row, column=0, columnspan=2, sticky="ew", padx=6, pady=8)

        hdr = ctk.CTkFrame(card, fg_color="transparent")
        hdr.pack(fill="x", padx=18, pady=(14, 8))
        make_label(hdr, "New Artists & Albums Matched to Your Sound", theme.FONT_HEADING, theme.ACCENT).pack(side="left")
        ctk.CTkButton(
            hdr,
            text="Open in Playlist Builder",
            height=30,
            corner_radius=6,
            fg_color=theme.ACCENT,
            hover_color=theme.ACCENT_HOVER,
            text_color=theme.ACCENT_TEXT,
            font=theme.FONT_SMALL,
            command=lambda: (
                self._step_manager._load_preset_code("similar", "Similar New Artists"),
                self.go_to_step(2),
            ),
        ).pack(side="right")

        split = ctk.CTkFrame(card, fg_color="transparent")
        split.pack(fill="x", padx=12, pady=(0, 14))
        split.grid_columnconfigure((0, 1), weight=1)

        # Left: Recommended Other Artists
        a_box = ctk.CTkFrame(split, fg_color=theme.SURFACE_ALT, corner_radius=12)
        a_box.grid(row=0, column=0, sticky="nsew", padx=6, pady=4)
        make_label(a_box, "Artists You Might Love Next", theme.FONT_BODY, theme.TEXT).pack(anchor="w", padx=14, pady=(10, 6))
        for item in rec_artists[:8]:
            r = ctk.CTkFrame(a_box, fg_color=theme.SURFACE, corner_radius=8)
            r.pack(fill="x", padx=10, pady=4)
            top_pick = item.get("top_pick", "")
            self._attach_cover_thumb(r, top_pick, item["artist_name"], item.get("cover_url", ""), size=36)
            # Pack buttons on the right FIRST so long text NEVER pushes or hides them!
            make_song_action_buttons(r, top_pick, item["artist_name"], "", item.get("spotify_url", "")).pack(
                side="right", padx=6, pady=4
            )
            lbl_txt = f"{item['artist_name']} · {top_pick}"
            if len(lbl_txt) > 28:
                lbl_txt = lbl_txt[:27] + "…"
            make_label(r, lbl_txt, theme.FONT_SMALL, theme.TEXT).pack(
                side="left", fill="x", expand=True, padx=6, pady=8
            )

        # Right: Recommended Albums
        alb_box = ctk.CTkFrame(split, fg_color=theme.SURFACE_ALT, corner_radius=12)
        alb_box.grid(row=0, column=1, sticky="nsew", padx=6, pady=4)
        make_label(alb_box, "Recommended Albums to Explore", theme.FONT_BODY, theme.TEXT).pack(anchor="w", padx=14, pady=(10, 6))
        for alb in rec_albums[:8]:
            r = ctk.CTkFrame(alb_box, fg_color=theme.SURFACE, corner_radius=8)
            r.pack(fill="x", padx=10, pady=4)
            sample_song = alb.get("sample_song", alb["album_name"])
            self._attach_cover_thumb(r, sample_song, alb["artist_name"], alb.get("cover_url", ""), size=36)
            make_song_action_buttons(r, sample_song, alb["artist_name"], "", alb.get("spotify_url", "")).pack(
                side="right", padx=6, pady=4
            )
            lbl_txt = f"{alb['album_name']} — {alb['artist_name']}"
            if len(lbl_txt) > 28:
                lbl_txt = lbl_txt[:27] + "…"
            make_label(r, lbl_txt, theme.FONT_SMALL, theme.TEXT).pack(
                side="left", fill="x", expand=True, padx=6, pady=8
            )

    def _build_similar_tracks_grid(self, parent, cross: dict, row: int) -> None:
        rec_songs = cross.get("recommended_songs") or []
        if not rec_songs:
            return
        card = Card(parent)
        card.grid(row=row, column=0, columnspan=2, sticky="ew", padx=6, pady=8)

        hdr = ctk.CTkFrame(card, fg_color="transparent")
        hdr.pack(fill="x", padx=18, pady=(14, 10))
        make_label(hdr, f"New Tracks from Similar Artists ({min(12, len(rec_songs))})", theme.FONT_HEADING, theme.ACCENT).pack(side="left")

        grid = ctk.CTkFrame(card, fg_color="transparent")
        grid.pack(fill="x", padx=12, pady=(0, 14))
        grid.grid_columnconfigure((0, 1), weight=1)

        for idx, s in enumerate(rec_songs[:12]):
            s_row = ctk.CTkFrame(grid, fg_color=theme.SURFACE_ALT, corner_radius=8)
            s_row.grid(row=idx // 2, column=idx % 2, sticky="nsew", padx=6, pady=4)
            song_name = s.get("song_name", "-")
            artist = s.get("artist_name", "-")
            self._attach_cover_thumb(s_row, song_name, artist, s.get("cover_url", ""), size=36)
            query = f"{song_name} {artist}".strip()
            spotify_url = s.get("spotify_url") or f"https://open.spotify.com/search/{urllib.parse.quote(query)}"
            make_song_action_buttons(s_row, song_name, artist, "", spotify_url).pack(
                side="right", padx=8, pady=6
            )
            lbl_txt = f"{song_name} — {artist}"
            if len(lbl_txt) > 32:
                lbl_txt = lbl_txt[:31] + "…"
            make_label(s_row, lbl_txt, theme.FONT_SMALL, theme.TEXT).pack(
                side="left", fill="x", expand=True, padx=6, pady=8
            )

    def _build_recommended_songs_grid(self, parent, groups: dict | list, row: int) -> None:
        card = Card(parent)
        card.grid(row=row, column=0, columnspan=2, sticky="ew", padx=6, pady=8)
        hdr_r = ctk.CTkFrame(card, fg_color="transparent")
        hdr_r.pack(fill="x", padx=18, pady=(14, 10))
        make_label(
            hdr_r,
            "Unplayed Tracks by Your Favorite Artists",
            theme.FONT_HEADING,
        ).pack(side="left")
        ctk.CTkButton(
            hdr_r,
            text="Send to Playlist Builder",
            height=30,
            corner_radius=6,
            fg_color=theme.ACCENT,
            hover_color=theme.ACCENT_HOVER,
            text_color=theme.ACCENT_TEXT,
            font=theme.FONT_SMALL,
            command=lambda: (
                self._step_manager._load_preset_code("fresh", "Unplayed by Favorites"),
                self.go_to_step(2),
            ),
        ).pack(side="right")

        if isinstance(groups, dict):
            normalized_groups = [{"artist_name": k, "songs": v} for k, v in groups.items() if v]
        elif isinstance(groups, list):
            normalized_groups = [g for g in groups if g.get("songs")]
        else:
            normalized_groups = []

        if not normalized_groups:
            make_label(card, "No recommendations available for this period.", theme.FONT_BODY, theme.TEXT_MUTED).pack(
                fill="x", padx=18, pady=(0, 14))
            return

        grid = ctk.CTkFrame(card, fg_color="transparent")
        grid.pack(fill="x", padx=12, pady=(0, 14))
        cols = min(3, max(1, len(normalized_groups)))
        for c in range(cols):
            grid.grid_columnconfigure(c, weight=1)

        for idx, grp in enumerate(normalized_groups[:6]):
            artist = grp.get("artist_name", "-")
            songs = (grp.get("songs") or [])[:6]
            col_card = ctk.CTkFrame(grid, fg_color=theme.SURFACE_ALT, corner_radius=10)
            col_card.grid(row=idx // cols, column=idx % cols, sticky="nsew", padx=6, pady=6)
            art_hdr = ctk.CTkFrame(col_card, fg_color="transparent")
            art_hdr.pack(fill="x", padx=14, pady=(12, 6))
            ctk.CTkLabel(
                art_hdr, text="", image=get_icon("disc", theme.ACCENT, 15), width=16
            ).pack(side="left", padx=(0, 6))
            make_label(art_hdr, f"{artist}", theme.FONT_HEADING, theme.ACCENT).pack(side="left")
            for s_idx, s in enumerate(songs, start=1):
                s_row = ctk.CTkFrame(col_card, fg_color=theme.SURFACE, corner_radius=8)
                s_row.pack(fill="x", padx=10, pady=4)
                top_s = ctk.CTkFrame(s_row, fg_color="transparent")
                top_s.pack(fill="x", padx=4, pady=(4, 2))
                song_name = s.get("song_name", "-")
                disp_name = song_name if len(song_name) <= 22 else song_name[:21] + "…"
                self._attach_cover_thumb(top_s, song_name, artist, s.get("cover_url", ""), size=32)
                make_label(top_s, f"{s_idx}. {disp_name}", theme.FONT_BODY).pack(
                    side="left", fill="x", expand=True, padx=4
                )
                query = f"{song_name} {artist}".strip()
                spotify_url = s.get("spotify_url") or f"https://open.spotify.com/search/{urllib.parse.quote(query)}"
                make_song_action_buttons(
                    s_row,
                    song_name,
                    artist,
                    s.get("spotify_track_uri", ""),
                    spotify_url,
                ).pack(anchor="w", padx=10, pady=(0, 8))

    def _on_selector(self, label: str) -> None:
        self.set_view_mode(MODE_LABELS[label])

    # ------------------------------------------------------------------ view modes
    def set_view_mode(self, mode: ViewMode) -> None:
        self.mode = mode
        wanted = sections_for_mode(mode)
        for frame in self._sections.values():
            frame.pack_forget()
        for name in wanted:
            self._ensure_section(name).pack(fill="x", pady=(0, 8))
        label = next(k for k, v in MODE_LABELS.items() if v is mode)
        if self.mode_selector.get() != label:
            self.mode_selector.set(label)
        self._refresh_export_options()

    def visible_sections(self) -> tuple[str, ...]:
        return sections_for_mode(self.mode)

    def _ensure_section(self, name: str) -> ctk.CTkFrame:
        if name not in self._sections:
            builder = {"overview": self._build_overview, "music": self._build_music}[name]
            frame = ctk.CTkFrame(self.scroll, fg_color="transparent")
            frame.grid_columnconfigure((0, 1), weight=1, uniform="col")
            builder(frame)
            self._sections[name] = frame
        return self._sections[name]

    # ------------------------------------------------------------------ section helpers
    def _title(self, frame, text: str, row: int) -> int:
        make_label(frame, text, theme.FONT_HEADING).grid(row=row, column=0, columnspan=2, sticky="w", padx=6, pady=(8, 0))
        return row + 1

    @staticmethod
    def _place(card, row: int, col: int = 0, span: int = 1) -> None:
        card.grid(row=row, column=col, columnspan=span, sticky="nsew", padx=6, pady=6)

    def _chart(self, frame, key: str, label: str, figure, row: int, col: int, span: int = 1) -> None:
        card = ChartCard(frame, figure)
        self._place(card, row, col, span)
        self._charts[key] = (label, card)

    def _missing(self, frame, name: str) -> None:
        self._place(MessageCard(frame, name, f"{name} statistics are not available in these results."), 1, 0, 2)

    # ------------------------------------------------------------------ sections
    def _build_overview(self, frame) -> None:
        row = self._title(frame, "Overview", 0)
        o = self.result.overview
        if o is None:
            return self._missing(frame, "Overview")
        day = NOT_AVAILABLE
        if o.most_active_day is not None:
            day = o.most_active_day.date
            if o.most_active_day.ms_played is not None:
                day += f"  ({format_duration(o.most_active_day.ms_played)})"
        stats = [("Total listening time", format_duration(o.total_listening_ms)),
                 ("Total tracks played", format_number(o.total_tracks_played)),
                 ("Unique tracks", format_number(o.unique_tracks)),
                 ("Unique artists", format_number(o.unique_artists)),
                 ("Most active listening day", day)]
        for i, (title, value) in enumerate(stats):
            self._place(StatCard(frame, title, value), row + i // 2, i % 2)
        row += (len(stats) + 1) // 2
        self._chart(frame, "overview_trend", "Overview - Listening trend",
                    charts.trend_line_chart(o.trend, "Listening activity over time", "Listening trend"), row, 0)
        self._chart(frame, "overview_activity_by_hour", "Overview - Activity by time of day",
                    charts.hourly_bar_chart(o.activity_by_hour, "Listening activity by time of day"), row, 1)

    def _build_music(self, frame) -> None:
        row = self._title(frame, "Music", 0)
        m = self.result.music
        if m is None:
            return self._missing(frame, "Music")
        self._place(StatCard(frame, "Total music listening time", format_duration(m.total_listening_ms)), row, 0, 2)
        row += 1
        self._chart(frame, "music_top_songs", "Music - Top songs",
                    charts.ranked_bar_chart(m.top_songs, "Top 10 most listened songs", 10, "Song data"), row, 0)
        self._place(RankedList(frame, "Most listened songs", m.top_songs, "Song data is not available.",
                               "No songs for the selected period.", limit=10), row, 1)
        row += 1
        self._chart(frame, "music_top_artists", "Music - Top artists",
                    charts.ranked_bar_chart(m.top_artists, "Top 5 most listened artists", 5, "Artist data"), row, 0)
        self._place(RankedList(frame, "Favorite artists", m.top_artists, "Artist data is not available.",
                               "No artists for the selected period.", limit=5), row, 1)
        row += 1
        if m.genres is None:
            self._place(MessageCard(frame, "Genre distribution", GENRE_UNAVAILABLE), row, 0)
        else:
            self._chart(frame, "music_genres", "Music - Genre distribution",
                        charts.donut_chart(m.genres, "Genre distribution", "Genre data"), row, 0)
        self._place(RankedList(frame, "Most listened albums", m.top_albums, "Album data is not available.",
                               "No albums for the selected period.", limit=5), row, 1)
        row += 1
        self._chart(frame, "music_trend", "Music - Listening trend",
                    charts.trend_line_chart(m.trend, "Music listening trend", "Music trend"), row, 0)
        self._chart(frame, "music_activity_by_hour", "Music - Activity by time of day",
                    charts.hourly_bar_chart(m.activity_by_hour, "Music activity by time of day"), row, 1)
        row += 1
        self._recommendations(frame, "Artists you may enjoy", m.recommendations, row)

    def _recommendations(self, frame, title: str, items, row: int) -> None:
        if items is None:
            self._place(MessageCard(frame, title, RECS_UNAVAILABLE), row, 0, 2)
            return
        ranked = tuple(RankedItem(name=r.name, subtitle=r.reason or r.subtitle) for r in items)
        self._place(RankedList(frame, title, ranked, RECS_UNAVAILABLE, "No recommendations were returned."), row, 0, 2)

    # ------------------------------------------------------------------ export
    def _build_export_panel(self) -> None:
        panel = Card(self)
        panel.pack(fill="x", padx=theme.PAD, pady=(4, theme.PAD))
        make_label(panel, "Save / Export", theme.FONT_HEADING).grid(row=0, column=0, columnspan=3, sticky="w", padx=16, pady=(12, 6))

        make_label(panel, "Table (CSV)", theme.FONT_SMALL, theme.TEXT_MUTED).grid(row=1, column=0, sticky="w", padx=16)
        self.csv_menu = ctk.CTkOptionMenu(panel, values=[NOTHING], width=300, fg_color=theme.SURFACE_ALT,
                                          button_color=theme.BORDER)
        self.csv_menu.grid(row=1, column=1, padx=8, pady=4, sticky="w")
        self.csv_btn = ctk.CTkButton(panel, text="Export CSV...", width=140, command=self.export_csv,
                                     fg_color=theme.ACCENT, hover_color=theme.ACCENT_HOVER, text_color=theme.ACCENT_TEXT)
        self.csv_btn.grid(row=1, column=2, padx=(0, 16), pady=4)

        make_label(panel, "Chart (PNG)", theme.FONT_SMALL, theme.TEXT_MUTED).grid(row=2, column=0, sticky="w", padx=16)
        self.png_menu = ctk.CTkOptionMenu(panel, values=[NOTHING], width=300, fg_color=theme.SURFACE_ALT,
                                          button_color=theme.BORDER)
        self.png_menu.grid(row=2, column=1, padx=8, pady=4, sticky="w")
        self.png_btn = ctk.CTkButton(panel, text="Export PNG...", width=140, command=self.export_png,
                                     fg_color=theme.ACCENT, hover_color=theme.ACCENT_HOVER, text_color=theme.ACCENT_TEXT)
        self.png_btn.grid(row=2, column=2, padx=(0, 16), pady=4)

        make_label(panel, "All results (JSON)", theme.FONT_SMALL, theme.TEXT_MUTED).grid(row=3, column=0, sticky="w", padx=16)
        ctk.CTkButton(panel, text="Save results...", width=140, command=self.save_results,
                      fg_color=theme.SURFACE_ALT, hover_color=theme.BORDER).grid(row=3, column=2, padx=(0, 16), pady=4)

        make_label(panel, "PDF export is not available yet (it needs a PDF library that is not in the approved list).",
                   theme.FONT_SMALL, theme.TEXT_MUTED).grid(row=4, column=0, columnspan=3, sticky="w", padx=16, pady=(4, 0))
        self.export_status = StatusLabel(panel, wraplength=880)
        self.export_status.grid(row=5, column=0, columnspan=3, sticky="w", padx=16, pady=(2, 12))

    def _refresh_export_options(self) -> None:
        if self.csv_menu is None or self.png_menu is None:
            return
        prefixes = tuple(f"{s}_" for s in sections_for_mode(self.mode))
        self._table_options = {t.title: t for k, t in self._tables.items() if k.startswith(prefixes)}
        self._chart_options = {label: card for k, (label, card) in self._charts.items() if k.startswith(prefixes)}
        for menu, button, options in ((self.csv_menu, self.csv_btn, self._table_options),
                                      (self.png_menu, self.png_btn, self._chart_options)):
            names = list(options) or [NOTHING]
            menu.configure(values=names)
            menu.set(names[0])
            button.configure(state="normal" if options else "disabled")
        self.export_status.clear()

    def _ask_path(self, extension: str, kind: str, initial: str) -> str:
        return filedialog.asksaveasfilename(
            title=f"Save {kind}", defaultextension=extension, initialfile=initial,
            filetypes=[(kind, f"*{extension}")], confirmoverwrite=False)

    def _save_with_confirmation(self, writer, path: str) -> None:
        """writer(path, overwrite) -> Path. Never overwrites without an explicit yes."""
        try:
            try:
                saved = writer(path, False)
            except ex.ExportFileExists:
                if not messagebox.askyesno("Replace file?", f"'{Path(path).name}' already exists.\nReplace it?"):
                    self.export_status.show("info", "Not saved - the existing file was kept.")
                    return
                saved = writer(path, True)
        except ex.ExportError as exc:
            self.export_status.show("error", f"{exc}")
            return
        except Exception:
            self.export_status.show("error", "The file could not be saved. Please try a different location.")
            return
        self.export_status.show("success", f"Saved: {saved}")

    def export_csv(self) -> None:
        table = self._table_options.get(self.csv_menu.get())
        if table is None:
            self.export_status.show("info", "There is no table to export in this view.")
            return
        path = self._ask_path(".csv", "CSV file", table.title.lower().replace(" ", "_") + ".csv")
        if path:
            self._save_with_confirmation(lambda p, ow: ex.export_csv(table, p, ow), path)

    def export_png(self) -> None:
        card = self._chart_options.get(self.png_menu.get())
        if card is None:
            self.export_status.show("info", "There is no chart to export in this view.")
            return
        name = self.png_menu.get().lower().replace(" - ", "_").replace(" ", "_") + ".png"
        path = self._ask_path(".png", "PNG image", name)
        if path:
            self._save_with_confirmation(lambda p, ow: ex.export_figure_png(card.figure, p, ow), path)
            card.refresh()

    def save_results(self) -> None:
        path = self._ask_path(".json", "JSON file", "spotify_results.json")
        if path:
            self._save_with_confirmation(lambda p, ow: ex.save_results_json(self.result, p, ow), path)
