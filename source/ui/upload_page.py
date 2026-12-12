"""Stage 1 - Upload & date selection screen."""
from __future__ import annotations

import logging
import webbrowser
from pathlib import Path
from tkinter import filedialog, messagebox

import customtkinter as ctk

from models.analysis_request import AnalysisMode, AnalysisRequest
from services import user_settings
from services.analysis_adapter import AnalysisError, run_analysis
from services.date_validator import days_in_month, is_leap_year
from services.file_handler import FileValidationError, ScanResult, validate_and_scan, validate_and_scan_folder
from services.formatting import format_years
from services.request_builder import RequestError, build_draft_request, build_request
from ui import theme
from ui.background import BackgroundTask
from ui.components import Card, DateInput, StatusLabel, make_label

log = logging.getLogger(__name__)

SPOTIFY_PRIVACY_URL = "https://www.spotify.com/account/privacy"

HELP_STEPS = (
    "Open Spotify Account Privacy (button below). Log in if asked.",
    "Find the \"Download your data\" section.",
    "Tick \"Extended streaming history\" (this is the one with your full listening history).",
    "Press the request button and complete the confirmation Spotify emails you.",
    "Wait for Spotify to prepare the export. This is not instant - it can take several days or longer.",
    "When Spotify emails you the download link, download the ZIP archive.",
    "Come back here and upload that ZIP file or extracted folder.",
)

MONTH_OPTIONS = [
    "0 - All months (Whole year)",
    "1 - January",
    "2 - February",
    "3 - March",
    "4 - April",
    "5 - May",
    "6 - June",
    "7 - July",
    "8 - August",
    "9 - September",
    "10 - October",
    "11 - November",
    "12 - December",
]


class HelpWindow(ctk.CTkToplevel):
    """Non-modal guide, so the upload workflow is never blocked."""

    def __init__(self, master):
        super().__init__(master)
        self.title("How to download your Spotify data")
        self.geometry("560x560")
        self.configure(fg_color=theme.BG)
        body = ctk.CTkScrollableFrame(self, fg_color=theme.BG)
        body.pack(fill="both", expand=True, padx=12, pady=12)

        make_label(body, "How to download your Spotify data", theme.FONT_HEADING).pack(fill="x", pady=(0, 8))
        make_label(body, "You can request this from a computer or from a phone browser. "
                         "Afterwards, make sure the ZIP file or folder is on this computer.",
                   theme.FONT_SMALL, theme.TEXT_MUTED, wraplength=500).pack(fill="x", pady=(0, 10))
        for number, step in enumerate(HELP_STEPS, start=1):
            make_label(body, f"{number}.  {step}", theme.FONT_BODY, wraplength=500).pack(fill="x", pady=4)

        make_label(body, "Spotify prepares the export on its own schedule, so you may need to come back "
                         "later. Your data stays on this computer: this app does not send it anywhere.",
                   theme.FONT_SMALL, theme.TEXT_MUTED, wraplength=500).pack(fill="x", pady=(12, 8))

        row = ctk.CTkFrame(body, fg_color="transparent")
        row.pack(fill="x", pady=6)
        ctk.CTkButton(row, text="Open Spotify Account Privacy", fg_color=theme.ACCENT,
                      hover_color=theme.ACCENT_HOVER, text_color=theme.ACCENT_TEXT,
                      command=lambda: webbrowser.open(SPOTIFY_PRIVACY_URL)).pack(side="left")
        self._copy_btn = ctk.CTkButton(row, text="Copy link", fg_color=theme.SURFACE_ALT,
                                       hover_color=theme.BORDER, command=self._copy_link)
        self._copy_btn.pack(side="left", padx=8)
        make_label(body, SPOTIFY_PRIVACY_URL, theme.FONT_SMALL, theme.TEXT_MUTED).pack(fill="x")
        self.after(150, self._bring_to_front)

    def _copy_link(self) -> None:
        self.clipboard_clear()
        self.clipboard_append(SPOTIFY_PRIVACY_URL)
        self._copy_btn.configure(text="Copied")

    def _bring_to_front(self) -> None:
        self.lift()
        self.focus()


class UploadPage(ctk.CTkFrame):
    def __init__(self, master, on_results):
        """on_results(result, request) is called on the GUI thread when analysis succeeds."""
        super().__init__(master, fg_color=theme.BG)
        self.on_results = on_results
        self.scan: ScanResult | None = None
        self._file_error: str | None = None
        self._validating = False
        self._busy = False
        self._validation_task: BackgroundTask | None = None
        self._analysis_task: BackgroundTask | None = None
        self._help: HelpWindow | None = None
        self._auto_submit_after_scan = False
        self._build()
        self._on_mode_change()

    # ------------------------------------------------------------------ layout
    def _build(self) -> None:
        scroll = ctk.CTkScrollableFrame(self, fg_color=theme.BG)
        scroll.pack(fill="both", expand=True)
        body = ctk.CTkFrame(scroll, fg_color="transparent", width=720)
        body.pack(pady=24)
        body.grid_columnconfigure(0, weight=1)
        self.body = body

        hdr_top = ctk.CTkFrame(body, fg_color="transparent")
        hdr_top.grid(row=0, column=0, sticky="ew")
        from ui.icons import get_app_logo_ctk
        ctk.CTkLabel(
            hdr_top, text="", image=get_app_logo_ctk(size=36, bg=theme.ACCENT, fg=theme.ACCENT_TEXT)
        ).pack(side="left", padx=(0, 10))
        make_label(hdr_top, "Seesongs", theme.FONT_TITLE, theme.TEXT).pack(side="left")
        self.theme_btn = ctk.CTkButton(
            hdr_top,
            text="Dark Mode" if theme.CURRENT_MODE == "light" else "Light Mode",
            width=105,
            height=30,
            corner_radius=8,
            fg_color=theme.SURFACE_ALT,
            hover_color=theme.BORDER,
            text_color=theme.TEXT,
            font=theme.FONT_SMALL,
            command=lambda: getattr(self.winfo_toplevel(), "toggle_theme", lambda: None)(),
        )
        self.theme_btn.pack(side="right")
        make_label(
            body,
            "Personal Listening Narrative & Playlist Studio  ·  100% Local Processing",
            theme.FONT_BODY,
            theme.TEXT_MUTED,
        ).grid(row=1, column=0, sticky="w", pady=(2, 16))

        # --- Editorial 3-Step Swiss Grid Strip
        guide_card = ctk.CTkFrame(body, fg_color=theme.SURFACE, corner_radius=theme.RADIUS, border_width=1, border_color=theme.BORDER)
        guide_card.grid(row=2, column=0, sticky="ew", pady=(0, 14))
        guide_card.grid_columnconfigure((0, 1, 2), weight=1)

        steps_info = [
            ("01", "Select Source", "Spotify (.zip) or YouTube (watch-history.json)"),
            ("02", "Read Your Story", "Chapters, habits, and similar artists"),
            ("03", "Build Playlist", "Filter by vibe or export directly to Spotify"),
        ]
        for s_idx, (s_num, s_title, s_desc) in enumerate(steps_info):
            s_box = ctk.CTkFrame(guide_card, fg_color="transparent")
            s_box.grid(row=0, column=s_idx, sticky="nsew", padx=14, pady=12)
            make_label(s_box, s_num, (theme.FONT_MONO, 11, "bold"), theme.ACCENT).pack(anchor="w")
            make_label(s_box, s_title, theme.FONT_HEADING, theme.TEXT).pack(anchor="w", pady=(2, 2))
            make_label(s_box, s_desc, theme.FONT_SMALL, theme.TEXT_MUTED, wraplength=200).pack(anchor="w")

        # --- 1. Source & File Selection Card (Spotify & YouTube only, 1 unified Select button)
        up = Card(body)
        up.grid(row=3, column=0, sticky="ew", pady=6)
        self.upload_card = up
        hdr_row = ctk.CTkFrame(up, fg_color="transparent")
        hdr_row.pack(fill="x", padx=18, pady=(16, 6))
        make_label(hdr_row, "1. Data Source & Archive", theme.FONT_HEADING).pack(side="left")

        guide_btns = ctk.CTkFrame(hdr_row, fg_color="transparent")
        guide_btns.pack(side="right")
        self.help_btn = ctk.CTkButton(
            guide_btns, text="Spotify Guide", width=110, height=28, corner_radius=6,
            fg_color=theme.SURFACE_ALT, hover_color=theme.BORDER, text_color=theme.TEXT,
            font=theme.FONT_SMALL, command=self.show_help,
        )
        self.help_btn.pack(side="left")

        btn_row = ctk.CTkFrame(up, fg_color="transparent")
        btn_row.pack(fill="x", padx=18, pady=12)
        self.browse_btn = ctk.CTkButton(
            btn_row,
            text="Select Spotify ZIP...",
            width=210,
            height=38,
            corner_radius=8,
            font=(theme.FONT_DISPLAY, 13, "bold"),
            fg_color=theme.ACCENT,
            hover_color=theme.ACCENT_HOVER,
            text_color=theme.ACCENT_TEXT,
            command=self.browse_unified,
        )
        self.browse_btn.pack(side="left", padx=(0, 10))
        self.browse_folder_btn = self.browse_btn
        self.remove_btn = ctk.CTkButton(
            btn_row, text="Clear", width=80, height=38, corner_radius=8, font=theme.FONT_BODY,
            fg_color=theme.SURFACE_ALT, hover_color=theme.BORDER, text_color=theme.TEXT, command=self.remove_file
        )
        self.file_name = make_label(up, "No file selected yet", theme.FONT_BODY, theme.TEXT_MUTED, wraplength=640)
        self.file_name.pack(fill="x", padx=18)
        self.check_bar = ctk.CTkProgressBar(up, mode="determinate", progress_color=theme.ACCENT, fg_color=theme.SURFACE_ALT)
        self.file_status = StatusLabel(up)
        self.file_status.pack(fill="x", padx=18, pady=(2, 14))

        # --- 2. mode card
        mode = Card(body)
        mode.grid(row=4, column=0, sticky="ew", pady=6)
        make_label(mode, "Step 2 — Choose Time Scope", theme.FONT_HEADING).pack(
            fill="x", padx=16, pady=(14, 6))
        self.mode_var = ctk.StringVar(value=AnalysisMode.ALL.value)
        self.all_time_var = ctk.BooleanVar(value=True)
        self.all_time_checkbox = ctk.CTkCheckBox(
            mode, text="All-Time (Analyze entire history)",
            variable=self.all_time_var, command=self._on_checkbox_toggle,
            fg_color=theme.ACCENT, hover_color=theme.ACCENT_HOVER)
        self.all_time_checkbox.select()

        self.radio_all = ctk.CTkRadioButton(
            mode, text="All-Time History (Recommended)", variable=self.mode_var,
            value=AnalysisMode.ALL.value, command=self._on_mode_change, fg_color=theme.ACCENT)
        self.radio_all.pack(anchor="w", padx=16, pady=6)
        self.radio_range = ctk.CTkRadioButton(
            mode, text="Custom Year / Month / Time Filter", variable=self.mode_var,
            value=AnalysisMode.DATE_RANGE.value, command=self._on_mode_change, fg_color=theme.ACCENT)
        self.radio_range.pack(anchor="w", padx=16, pady=(4, 14))

        # --- 3. date & time filter card (visible when not All-Time)
        self.date_card = Card(body)
        self.date_card.grid(row=5, column=0, sticky="ew", pady=6)
        make_label(self.date_card, "3.  Filter by Year, Month, Day, and Time Range",
                   theme.FONT_HEADING).pack(fill="x", padx=16, pady=(14, 4))
        self.coverage_label = make_label(self.date_card, "", theme.FONT_SMALL, theme.TEXT_MUTED, wraplength=640)
        self.coverage_label.pack(fill="x", padx=16, pady=(0, 8))

        # Draft Filter Controls
        draft_form = ctk.CTkFrame(self.date_card, fg_color="transparent")
        draft_form.pack(fill="x", padx=16, pady=(0, 10))
        draft_form.grid_columnconfigure((0, 1, 2), weight=1)

        # Year (Mandatory when not all-time) — Quick Dropdown + Entry
        make_label(draft_form, "Year (Select or Type)", theme.FONT_BODY).grid(row=0, column=0, sticky="w", pady=(2, 2))
        year_box = ctk.CTkFrame(draft_form, fg_color="transparent")
        year_box.grid(row=1, column=0, sticky="w", padx=(0, 12))
        self.year_entry = ctk.CTkEntry(year_box, width=85, justify="center")
        self.year_entry.pack(side="left", padx=(0, 6))
        self.year_entry.bind("<KeyRelease>", lambda _e: self._on_draft_filter_change())
        self.year_picker = ctk.CTkOptionMenu(
            year_box,
            values=["Pick Year", "2026", "2025", "2024", "2023", "2021", "2019"],
            width=105,
            fg_color=theme.SURFACE_ALT,
            button_color=theme.BORDER,
            text_color=theme.TEXT,
            dropdown_fg_color=theme.SURFACE,
            dropdown_text_color=theme.TEXT,
            command=self._on_year_picked,
        )
        self.year_picker.set("Pick Year")
        self.year_picker.pack(side="left")

        # Month (Optional 0-12, disabled if no year)
        make_label(draft_form, "Month (Optional: 0 = Whole year)", theme.FONT_BODY).grid(
            row=0, column=1, sticky="w", pady=(2, 2))
        self.month_menu = ctk.CTkOptionMenu(
            draft_form, values=MONTH_OPTIONS, width=210,
            command=lambda _v: self._on_draft_filter_change(),
            fg_color=theme.SURFACE_ALT, button_color=theme.BORDER,
            text_color=theme.TEXT, dropdown_fg_color=theme.SURFACE, dropdown_text_color=theme.TEXT)
        self.month_menu.set(MONTH_OPTIONS[0])
        self.month_menu.grid(row=1, column=1, sticky="w", padx=(0, 12))

        # Day (Optional, disabled if month is 0)
        self.day_label = make_label(draft_form, "Day (Optional)", theme.FONT_BODY)
        self.day_label.grid(row=0, column=2, sticky="w", pady=(2, 2))
        self.day_entry = ctk.CTkEntry(draft_form, width=120, justify="center")
        self.day_entry.grid(row=1, column=2, sticky="w")
        self.day_entry.bind("<KeyRelease>", lambda _e: self._on_draft_filter_change())

        # Start Time - End Time (Optional HH:MM)
        time_frame = ctk.CTkFrame(self.date_card, fg_color="transparent")
        time_frame.pack(fill="x", padx=16, pady=(4, 8))
        make_label(time_frame, "Time of Day Range (Optional, HH:MM format e.g. 08:00 to 18:00, Start < End):",
                   theme.FONT_BODY).grid(row=0, column=0, columnspan=4, sticky="w", pady=(0, 4))
        make_label(time_frame, "Start Time:", theme.FONT_SMALL, theme.TEXT_MUTED).grid(
            row=1, column=0, sticky="w", padx=(0, 6))
        self.start_time_entry = ctk.CTkEntry(time_frame, width=110, justify="center")
        self.start_time_entry.grid(row=1, column=1, sticky="w", padx=(0, 18))
        self.start_time_entry.bind("<KeyRelease>", lambda _e: self._on_draft_filter_change())

        make_label(time_frame, "End Time:", theme.FONT_SMALL, theme.TEXT_MUTED).grid(
            row=1, column=2, sticky="w", padx=(0, 6))
        self.end_time_entry = ctk.CTkEntry(time_frame, width=110, justify="center")
        self.end_time_entry.grid(row=1, column=3, sticky="w")
        self.end_time_entry.bind("<KeyRelease>", lambda _e: self._on_draft_filter_change())

        # Quick 1-Click Time Presets (No manual typing needed)
        preset_row = ctk.CTkFrame(self.date_card, fg_color="transparent")
        preset_row.pack(fill="x", padx=16, pady=(2, 6))
        make_label(preset_row, "Quick Time Presets:", theme.FONT_SMALL, theme.TEXT_MUTED).pack(
            side="left", padx=(0, 8)
        )
        for lbl, st_t, en_t in (
            ("All Day", "", ""),
            ("Late Night (00:00–05:00)", "00:00", "05:00"),
            ("Morning (06:00–12:00)", "06:00", "12:00"),
            ("Daytime (12:00–18:00)", "12:00", "18:00"),
            ("Night (19:00–23:59)", "19:00", "23:59"),
        ):
            ctk.CTkButton(
                preset_row,
                text=lbl,
                height=26,
                width=90,
                fg_color=theme.SURFACE_ALT,
                hover_color=theme.BORDER,
                text_color=theme.TEXT,
                font=theme.FONT_SMALL,
                command=lambda s=st_t, e=en_t: self._apply_time_preset(s, e),
            ).pack(side="left", padx=3)

        self.filter_feedback = make_label(self.date_card, "", theme.FONT_SMALL, theme.TEXT_MUTED, wraplength=640)
        self.filter_feedback.pack(fill="x", padx=16, pady=(2, 8))

        # Keep legacy start_input / end_input for backward compatibility with existing tests
        self.legacy_range_frame = ctk.CTkFrame(self.date_card, fg_color="transparent")
        self.start_input = DateInput(self.legacy_range_frame, "Start Date")
        self.start_input.pack(fill="x", padx=16, pady=4)
        self.end_input = DateInput(self.legacy_range_frame, "End Date")
        self.end_input.pack(fill="x", padx=16, pady=(4, 10))

        self._refresh_coverage_note()
        self._update_cascading_states()

        # --- message, loading, submit
        self.message = StatusLabel(body, wraplength=680)
        self.message.grid(row=6, column=0, sticky="ew", pady=(8, 0))
        self.loading_bar = ctk.CTkProgressBar(body, mode="determinate", progress_color=theme.ACCENT, fg_color=theme.SURFACE_ALT)
        self.loading_overlay = None
        self.submit_btn = ctk.CTkButton(body, text="Analyze & Build Playlist", height=44, corner_radius=8, font=theme.FONT_HEADING,
                                        fg_color=theme.ACCENT, hover_color=theme.ACCENT_HOVER,
                                        text_color=theme.ACCENT_TEXT, command=self.submit)
        self.submit_btn.grid(row=8, column=0, sticky="ew", pady=(8, 0))

    # ------------------------------------------------------------------ help & guides
    def show_help(self) -> None:
        if self._help is not None and self._help.winfo_exists():
            self._help.destroy()
        from ui.components import ModernGuideDialog
        self._help = ModernGuideDialog(
            self.winfo_toplevel(),
            title="How to export Spotify history",
            subtitle="Seesongs reads Spotify's official Extended Streaming History archive locally.",
            steps=[
                ("Open Spotify Privacy Settings", "Go to spotify.com/account/privacy and sign in."),
                ("Request Extended Streaming History", "Scroll to Download your data, tick Extended streaming history, and confirm via email."),
                ("Select the .zip archive", "Once Spotify emails your archive, click 'Select Spotify ZIP...' here."),
            ],
            note="All processing stays on your computer. Nothing is uploaded.",
            confirm_text="Got it",
        )

    # ------------------------------------------------------------------ file picker
    def browse_unified(self) -> None:
        self.browse()

    # ------------------------------------------------------------------ file handling
    def browse(self) -> None:
        path = filedialog.askopenfilename(
            title="Select your Spotify ZIP file",
            filetypes=[("Spotify ZIP archive", "*.zip"), ("All files", "*.*")])
        if path:
            self.select_file(path)

    def browse_folder(self) -> None:
        last = user_settings.get_last_data_path()
        initial = str(last.parent) if last is not None else str(Path.home())
        path = filedialog.askdirectory(
            title="Select Spotify Extended Streaming History folder",
            initialdir=initial,
        )
        if path:
            self.select_file(path)

    def select_file(self, path: str) -> None:
        """Validate a chosen file or folder in the background. Replaces any previous selection."""
        if self._busy:
            return
        self._cancel_validation()
        self.scan = None
        self._file_error = None
        self._validating = True
        self._pending_path = path
        self.message.clear()
        self.file_name.configure(text=f"Selected: {Path(path).name}", text_color=theme.TEXT)
        self.file_status.show("info", "Checking the file...")
        self.check_bar.pack(fill="x", padx=16, pady=(4, 0), before=self.file_status)
        self.check_bar.start()
        self.browse_btn.configure(text="Replace file")
        self._show_remove(True)
        self._apply_coverage(None)

        def progress(index, total, name):
            self.file_status.show("info", f"Checking the file... ({index}/{total}) {name}")

        p = Path(path)
        scanner = validate_and_scan_folder if p.is_dir() else validate_and_scan
        self._validation_task = BackgroundTask(
            self, lambda report: scanner(path, progress=report),
            on_done=self._on_validated, on_error=self._on_validation_error, on_progress=progress).start()

    def remove_file(self) -> None:
        if self._busy:
            return
        self._cancel_validation()
        self.scan = None
        self._file_error = None
        self.file_name.configure(text="No file selected", text_color=theme.TEXT_MUTED)
        self.file_status.clear()
        self.message.clear()
        self.browse_btn.configure(text="Browse...")
        self._show_remove(False)
        self._apply_coverage(None)

    def _cancel_validation(self) -> None:
        if self._validation_task is not None:
            self._validation_task.cancel()
            self._validation_task = None
        self._validating = False
        self.check_bar.stop()
        self.check_bar.pack_forget()

    def _on_validated(self, scan: ScanResult) -> None:
        self._cancel_validation()
        self.scan = scan
        self.file_status.show("success", "Ready: " + scan.summary())
        self._apply_coverage(scan.coverage)
        if getattr(self, "_pending_path", None):
            user_settings.set_last_data_path(self._pending_path)
        if self._auto_submit_after_scan:
            self._auto_submit_after_scan = False
            self.after(120, self.submit)

    def _on_validation_error(self, exc: BaseException) -> None:
        self._cancel_validation()
        if isinstance(exc, FileValidationError):
            text = str(exc)
        else:
            log.error("Unexpected error while checking file: %s", type(exc).__name__)
            text = "The file could not be checked. Please try again or choose another file."
        self._file_error = text
        self.file_status.show("error", text)
        self._apply_coverage(None)

    def _show_remove(self, visible: bool) -> None:
        if visible:
            if not self.remove_btn.winfo_ismapped():
                self.remove_btn.pack(side="left", padx=8)
        else:
            self.remove_btn.pack_forget()

    # ------------------------------------------------------------------ modes and dates
    def _on_checkbox_toggle(self) -> None:
        if self.all_time_var.get():
            self.mode_var.set(AnalysisMode.ALL.value)
        else:
            self.mode_var.set(AnalysisMode.DATE_RANGE.value)
        self._on_mode_change()

    def _on_mode_change(self) -> None:
        is_range = self.mode_var.get() == AnalysisMode.DATE_RANGE.value
        self.all_time_var.set(not is_range)
        if is_range:
            self.all_time_checkbox.deselect()
            self.date_card.grid()
        else:
            self.all_time_checkbox.select()
            self.date_card.grid_remove()  # hidden dates are never submitted (see request_builder)
        self._update_cascading_states()
        self.message.clear()

    def _selected_month_num(self) -> int:
        raw = (self.month_menu.get() or "0").split("-")[0].strip()
        return int(raw) if raw.isdigit() else 0

    def _update_cascading_states(self) -> None:
        if self._busy:
            return
        is_all = self.mode_var.get() == AnalysisMode.ALL.value
        if is_all:
            for w in (self.year_entry, self.month_menu, self.day_entry, self.start_time_entry, self.end_time_entry):
                w.configure(state="disabled")
            self.filter_feedback.configure(
                text="All-Time mode active: Year, Month, Day, and Time filters are disabled.",
                text_color=theme.TEXT_MUTED,
            )
            return

        self.year_entry.configure(state="normal")
        self.start_time_entry.configure(state="normal")
        self.end_time_entry.configure(state="normal")

        y_txt = "".join(ch for ch in self.year_entry.get() if ch.isascii() and ch.isdigit())[:4]
        if y_txt != self.year_entry.get():
            self.year_entry.delete(0, "end")
            self.year_entry.insert(0, y_txt)

        valid_year = len(y_txt) == 4 and int(y_txt) > 0
        if not valid_year:
            self.month_menu.set(MONTH_OPTIONS[0])
            self.month_menu.configure(state="disabled")
            self.day_entry.delete(0, "end")
            self.day_entry.configure(state="disabled")
            self.day_label.configure(text="Day (Optional)")
            self.filter_feedback.configure(
                text="Please enter a 4-digit Year first to enable Month and Day selection.",
                text_color=theme.TEXT_MUTED,
            )
            return

        year_val = int(y_txt)
        if self.scan and self.scan.coverage.years and year_val not in self.scan.coverage.years:
            avail = ", ".join(str(y) for y in self.scan.coverage.years)
            self.filter_feedback.configure(
                text=f"Year {year_val} is not in your listening history (available: {avail}).",
                text_color=theme.ERROR,
            )
        else:
            self.filter_feedback.configure(text="", text_color=theme.TEXT_MUTED)

        self.month_menu.configure(state="normal")
        month_val = self._selected_month_num()
        if month_val == 0:
            self.day_entry.delete(0, "end")
            self.day_entry.configure(state="disabled")
            self.day_label.configure(text="Day (Optional)")
        else:
            max_d = days_in_month(year_val, month_val)
            self.day_entry.configure(state="normal")
            self.day_label.configure(text=f"Day (1–{max_d})")
            d_txt = "".join(ch for ch in self.day_entry.get() if ch.isascii() and ch.isdigit())[:2]
            if d_txt != self.day_entry.get():
                self.day_entry.delete(0, "end")
                self.day_entry.insert(0, d_txt)
            if d_txt:
                d_val = int(d_txt)
                if d_val < 1 or d_val > max_d:
                    if month_val == 2 and d_val == 29 and not is_leap_year(year_val):
                        self.filter_feedback.configure(
                            text=f"Year {year_val} is not a leap year; February has 28 days.",
                            text_color=theme.ERROR,
                        )
                    else:
                        self.filter_feedback.configure(
                            text=f"Day must be between 1 and {max_d}.",
                            text_color=theme.ERROR,
                        )

    def _on_year_picked(self, choice: str) -> None:
        if choice and choice.isdigit():
            self.year_entry.delete(0, "end")
            self.year_entry.insert(0, choice)
            self._on_draft_filter_change()

    def _apply_time_preset(self, start_t: str, end_t: str) -> None:
        if self.mode_var.get() == AnalysisMode.ALL.value:
            return
        self.start_time_entry.delete(0, "end")
        self.end_time_entry.delete(0, "end")
        if start_t:
            self.start_time_entry.insert(0, start_t)
        if end_t:
            self.end_time_entry.insert(0, end_t)
        self._on_draft_filter_change()

    def _on_draft_filter_change(self) -> None:
        self._update_cascading_states()

    def _apply_coverage(self, coverage) -> None:
        self.start_input.set_coverage(coverage)
        self.end_input.set_coverage(coverage)
        if coverage is not None and coverage.years:
            yr_vals = ["Pick Year"] + [str(y) for y in sorted(coverage.years, reverse=True)]
            self.year_picker.configure(values=yr_vals)
            self.year_picker.set(str(max(coverage.years)))
        self._refresh_coverage_note()
        self._update_cascading_states()

    def _refresh_coverage_note(self) -> None:
        scan = self.scan
        if scan is None:
            text = "Upload a file first - your available years are checked against it."
        else:
            c = scan.coverage
            text = (f"Your history covers {format_years(c.years)} "
                    f"({c.first_date.isoformat()} to {c.last_date.isoformat()}). "
                    "Days without listening are fine; years outside this list are not available.")
        self.coverage_label.configure(text=text)

    def _uses_legacy_date_inputs(self) -> bool:
        """True if legacy start_input/end_input were populated (e.g. by unit tests)."""
        s = self.start_input.parts()
        e = self.end_input.parts()
        return not (s.is_blank and e.is_blank)

    # ------------------------------------------------------------------ submit
    def submit(self) -> None:
        if self._busy:
            return  # duplicate click
        if self._validating:
            self.message.show("info", "Still checking your file. Please wait a moment, then press Submit again.")
            return
        if self.scan is None and self._file_error:
            self.message.show("error", self._file_error)
            return
        mode = AnalysisMode(self.mode_var.get())
        try:
            if mode is AnalysisMode.ALL:
                request = build_request(self.scan, mode, self.start_input.parts(), self.end_input.parts())
            elif self._uses_legacy_date_inputs() and not self.year_entry.get().strip():
                request = build_request(self.scan, mode, self.start_input.parts(), self.end_input.parts())
            else:
                month_num = self._selected_month_num()
                request = build_draft_request(
                    self.scan,
                    all_time=False,
                    year_text=self.year_entry.get(),
                    month_text=str(month_num) if month_num > 0 else "0",
                    day_text=self.day_entry.get(),
                    start_time_text=self.start_time_entry.get(),
                    end_time_text=self.end_time_entry.get(),
                )
        except RequestError as exc:
            self.message.show("error", str(exc))
            return

        self.message.clear()
        self._analysis_cancelled = False
        self._set_busy(True, "Analyzing History", "Reading and cleaning listening records...", 0.18)

        def _run_with_progress(report):
            self.after(0, lambda: self._update_loading_progress(0.35, "Cleaning tracks & converting timezone..."))
            res = run_analysis(request)
            self.after(0, lambda: self._update_loading_progress(0.95, "Finalizing narrative & playlist recommendations..."))
            return res

        self._analysis_task = BackgroundTask(
            self, _run_with_progress,
            on_done=lambda result: self._analysis_done(result, request),
            on_error=self._analysis_failed).start()

    def _analysis_done(self, result, request) -> None:
        if getattr(self, "_analysis_cancelled", False):
            return
        self._update_loading_progress(1.0, "Complete")
        self._set_busy(False)
        self.on_results(result, request)

    def cancel_analysis(self) -> None:
        self._analysis_cancelled = True
        if self._analysis_task is not None:
            self._analysis_task.cancel()
        self._set_busy(False)
        self.message.show("info", "Analysis cancelled. You can adjust options or pick another file.")

    def _analysis_failed(self, exc: BaseException) -> None:
        if getattr(self, "_analysis_cancelled", False):
            return
        self._set_busy(False)
        if isinstance(exc, AnalysisError):
            self.message.show("error", str(exc))
        else:
            log.error("Unexpected analysis error: %s", type(exc).__name__)
            self.message.show("error", "Something went wrong while analyzing. Please try again.")

    def _update_loading_progress(self, fraction: float, message: str) -> None:
        if getattr(self, "loading_overlay", None) is not None and self.loading_overlay.winfo_exists():
            self.loading_overlay.set_progress(fraction, message)
        try:
            self.loading_bar.set(fraction)
        except Exception:
            pass

    def _set_busy(
        self,
        busy: bool,
        title: str = "Analyzing History",
        subtitle: str = "Processing listening records...",
        initial_progress: float = 0.12,
    ) -> None:
        self._busy = busy
        state = "disabled" if busy else "normal"
        self.submit_btn.configure(state=state, text="Analyzing..." if busy else "Analyze & Build Playlist")
        for widget in (self.browse_btn, self.remove_btn,
                       self.radio_all, self.radio_range, self.all_time_checkbox):
            widget.configure(state=state)
        self.start_input.set_enabled(not busy)
        self.end_input.set_enabled(not busy)
        if not busy:
            self._update_cascading_states()
        if busy:
            from ui.components import LoadingOverlay
            if getattr(self, "loading_overlay", None) is not None:
                try:
                    self.loading_overlay.destroy()
                except Exception:
                    pass
            self.loading_overlay = LoadingOverlay(
                self,
                title=title,
                subtitle=subtitle,
                on_cancel=self.cancel_analysis,
            )
            self.loading_overlay.set_progress(initial_progress, subtitle)
            self.loading_overlay.place(relx=0.0, rely=0.0, relwidth=1.0, relheight=1.0)
            self.loading_overlay.lift()
        else:
            if getattr(self, "loading_overlay", None) is not None:
                try:
                    self.loading_overlay.destroy()
                except Exception:
                    pass
                self.loading_overlay = None
            self.loading_bar.grid_remove()

    def destroy(self) -> None:
        for task in (self._validation_task, self._analysis_task):
            if task is not None:
                task.cancel()
        super().destroy()
