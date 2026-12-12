"""Spotify Listening History Analyzer - Stage 1 (upload), Stage 2 (cleaner + analyzer) and
Stage 3 (results).

Run:  python ui_part.py  or  python main.py
"""
from __future__ import annotations

import logging
import warnings
from pathlib import Path

import customtkinter as ctk

warnings.filterwarnings("ignore", message="Tight layout not applied.*")

from services.analysis_adapter import RealSpotifyAnalysisProvider, register_provider
from services.env_check import check_environment
from ui import theme
from ui.results_page import ResultsPage
from ui.upload_page import UploadPage

# ----------------------------------------------------------------------------
# STAGE 2 CONNECTION POINT
# Connected to RealSpotifyAnalysisProvider (pipeline/cleaner.py + pipeline/analyzer.py).
USE_MOCK_PROVIDER = False
if USE_MOCK_PROVIDER:
    from mock.sample_results import MockAnalysisProvider
    register_provider(MockAnalysisProvider())
else:
    register_provider(RealSpotifyAnalysisProvider())
# ----------------------------------------------------------------------------

REQUIREMENTS = Path(__file__).resolve().parent.parent / "requirements.txt"


class App(ctk.CTk):
    def __init__(self, env_issues: list[str] | None = None) -> None:
        super().__init__()
        self.title("Seesongs — Listening Narrative & Playlist Studio")
        self.geometry(theme.WINDOW_SIZE)
        self.minsize(*theme.MIN_SIZE)
        self.configure(fg_color=theme.BG)

        # Apply custom vector music-note window & taskbar icon
        try:
            import sys
            from PIL import ImageTk
            from ui.icons import ensure_app_ico, render_music_note_logo_pil
            cache_dir = (
                (Path.home() / ".seesongs" / "media_cache")
                if getattr(sys, "frozen", False)
                else (Path(__file__).resolve().parent.parent / ".media_cache")
            )
            ico_file = ensure_app_ico(cache_dir / "seesongs_logo.ico")
            self.iconbitmap(ico_file)
            self._win_icon_photo = ImageTk.PhotoImage(render_music_note_logo_pil(size=64))
            self.iconphoto(True, self._win_icon_photo)
        except Exception:
            pass

        if env_issues:
            ctk.CTkLabel(self, text="Environment differs from the team standard: " + " ".join(env_issues),
                         text_color=theme.WARNING, font=theme.FONT_SMALL, wraplength=1000,
                         justify="left").pack(fill="x", padx=theme.PAD, pady=(6, 0))

        self.container = ctk.CTkFrame(self, fg_color=theme.BG)
        self.container.pack(fill="both", expand=True)
        self.results_page: ResultsPage | None = None
        # The upload page is created once and kept, so the user's file and dates survive "New analysis".
        self.upload_page = UploadPage(self.container, on_results=self.show_results)
        self.show_upload()

    def show_upload(self) -> None:
        if self.results_page is not None:
            self.results_page.pack_forget()
            self.results_page.destroy()
            self.results_page = None
        self.upload_page.pack(fill="both", expand=True)

    def show_results(self, result, request) -> None:
        self.upload_page.pack_forget()
        self.results_page = ResultsPage(self.container, result, request, on_back=self.show_upload)
        self.results_page.pack(fill="both", expand=True)

    def toggle_theme(self) -> None:
        # 1. Preserve state & cleanly destroy old widgets BEFORE changing CTk appearance mode
        pending_scan = getattr(self.upload_page, "scan", None)
        pending_zp = getattr(pending_scan, "zip_path", None) if pending_scan is not None else None
        pending_path = str(pending_zp) if pending_zp is not None else None
        was_results = self.results_page is not None
        res = self.results_page.result if was_results else None
        req = self.results_page.request if was_results else None
        cur_step = self.results_page._current_step_idx if was_results else 0
        show_nums = self.results_page._show_numbers if was_results else False

        if self.results_page is not None:
            sm = getattr(self.results_page, "_step_manager", None)
            if sm is not None:
                if getattr(sm, "_canvas_anim_id", None) is not None:
                    try:
                        self.results_page.after_cancel(sm._canvas_anim_id)
                    except Exception:
                        pass
                    sm._canvas_anim_id = None
                if sm.parallax_view is not None:
                    sm.parallax_view.stop_audio()
                    sm.parallax_view = None
            if getattr(self.results_page, "_hours_anim_id", None) is not None:
                try:
                    self.results_page.after_cancel(self.results_page._hours_anim_id)
                except Exception:
                    pass
                self.results_page._hours_anim_id = None
            self.results_page.pack_forget()
            self.results_page.destroy()
            self.results_page = None

        self.upload_page.pack_forget()
        self.upload_page.destroy()

        # 2. Switch theme & update root container
        theme.toggle_theme_mode()
        self.configure(fg_color=theme.BG)
        self.container.configure(fg_color=theme.BG)

        # 3. Rebuild pages cleanly with preserved state
        self.upload_page = UploadPage(self.container, on_results=self.show_results)
        if pending_scan is not None and pending_path:
            self.upload_page.scan = pending_scan
            self.upload_page.file_name.configure(text=pending_path, text_color=theme.TEXT)

        if was_results and res is not None and req is not None:
            self.results_page = ResultsPage(self.container, res, req, on_back=self.show_upload)
            if self.results_page._is_draft:
                self.results_page.go_to_step(cur_step)
            self.results_page.pack(fill="both", expand=True)
        else:
            self.upload_page.pack(fill="both", expand=True)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    issues = check_environment(REQUIREMENTS)
    for issue in issues:
        logging.getLogger("env").warning(issue)
    ctk.set_appearance_mode("light")
    ctk.set_default_color_theme("blue")
    App(issues).mainloop()


if __name__ == "__main__":
    main()
