"""Reusable CustomTkinter widgets shared by the upload and results screens."""
from __future__ import annotations

import customtkinter as ctk

from models.analysis_request import CoverageInfo
from models.result_models import RankedItem
from services.date_validator import MONTH_NAMES, MONTH_PLACEHOLDER, DateParts, date_feedback
from services.formatting import NOT_AVAILABLE, format_duration, format_number
from ui import theme


def make_label(master, text, font=None, color=None, **kwargs) -> ctk.CTkLabel:
    kwargs.setdefault("anchor", "w")
    kwargs.setdefault("justify", "left")
    return ctk.CTkLabel(master, text=text, font=font or theme.FONT_BODY,
                        text_color=color or theme.TEXT, **kwargs)


class Card(ctk.CTkFrame):
    def __init__(self, master, **kwargs):
        kwargs.setdefault("fg_color", theme.SURFACE)
        kwargs.setdefault("corner_radius", theme.RADIUS)
        kwargs.setdefault("border_width", 1)
        kwargs.setdefault("border_color", theme.BORDER)
        super().__init__(master, **kwargs)


class ModernGuideDialog(ctk.CTkToplevel):
    """Minimalist dark modal dialog with clean numbered steps — human-crafted, zero emoji clutter."""

    def __init__(
        self,
        parent,
        title: str,
        subtitle: str,
        steps: list[tuple[str, str]],
        note: str = "",
        confirm_text: str = "OK",
        cancel_text: str | None = None,
        on_confirm=None,
    ) -> None:
        super().__init__(parent)
        self.title(title)
        self.configure(fg_color=theme.BG)
        self.resizable(False, False)
        self._on_confirm = on_confirm

        # Center over parent window
        self.update_idletasks()
        w, h = 470, 215 + len(steps) * 58 + (48 if note else 0)
        try:
            px = parent.winfo_rootx() + (parent.winfo_width() - w) // 2
            py = parent.winfo_rooty() + (parent.winfo_height() - h) // 2
            self.geometry(f"{w}x{h}+{max(40, px)}+{max(40, py)}")
        except Exception:
            self.geometry(f"{w}x{h}")

        shell = ctk.CTkFrame(
            self,
            fg_color=theme.SURFACE,
            corner_radius=18,
            border_width=1,
            border_color=theme.BORDER,
        )
        shell.pack(fill="both", expand=True, padx=14, pady=14)

        make_label(shell, title, (theme.FONT_DISPLAY, 19, "bold"), theme.TEXT).pack(
            anchor="w", padx=22, pady=(20, 4)
        )
        make_label(shell, subtitle, theme.FONT_BODY, theme.TEXT_MUTED, wraplength=400).pack(
            anchor="w", padx=22, pady=(0, 14)
        )

        # Clean horizontal hairline divider
        ctk.CTkFrame(shell, height=1, fg_color=theme.BORDER).pack(fill="x", padx=22, pady=(0, 14))

        for idx, (heading, detail) in enumerate(steps, start=1):
            row = ctk.CTkFrame(shell, fg_color="transparent")
            row.pack(fill="x", padx=22, pady=5)

            num_pill = ctk.CTkLabel(
                row,
                text=str(idx),
                width=26,
                height=26,
                corner_radius=13,
                fg_color=theme.SURFACE_ALT,
                text_color=theme.ACCENT,
                font=(theme.FONT_DISPLAY, 12, "bold"),
            )
            num_pill.pack(side="left", anchor="n", padx=(0, 12), pady=2)

            txt_col = ctk.CTkFrame(row, fg_color="transparent")
            txt_col.pack(side="left", fill="x", expand=True)
            make_label(txt_col, heading, (theme.FONT_FAMILY, 13, "bold"), theme.TEXT).pack(anchor="w")
            if detail:
                make_label(txt_col, detail, theme.FONT_SMALL, theme.TEXT_MUTED, wraplength=345).pack(
                    anchor="w", pady=(1, 0)
                )

        if note:
            note_box = ctk.CTkFrame(shell, fg_color=theme.SURFACE_ALT, corner_radius=10)
            note_box.pack(fill="x", padx=22, pady=(10, 4))
            make_label(note_box, note, theme.FONT_SMALL, theme.TEXT_MUTED, wraplength=375).pack(
                anchor="w", padx=12, pady=8
            )

        btn_row = ctk.CTkFrame(shell, fg_color="transparent")
        btn_row.pack(fill="x", padx=22, pady=(16, 18))

        ctk.CTkButton(
            btn_row,
            text=confirm_text,
            height=36,
            corner_radius=8,
            fg_color=theme.ACCENT,
            hover_color=theme.ACCENT_HOVER,
            text_color=theme.ACCENT_TEXT,
            font=(theme.FONT_DISPLAY, 13, "bold"),
            command=self._handle_confirm,
        ).pack(side="right", padx=(8, 0))

        if cancel_text:
            ctk.CTkButton(
                btn_row,
                text=cancel_text,
                height=36,
                width=96,
                corner_radius=8,
                fg_color=theme.SURFACE_ALT,
                hover_color=theme.BORDER,
                text_color=theme.TEXT,
                font=theme.FONT_BODY,
                command=self.destroy,
            ).pack(side="right")

        self.transient(parent)
        self.grab_set()
        self.focus_set()

    def _handle_confirm(self) -> None:
        cb = self._on_confirm
        self.destroy()
        if cb is not None:
            cb()


class LoadingOverlay(ctk.CTkFrame):
    """Blocking editorial loading screen with live equalizer animation, progress bar, and Cancel button."""

    def __init__(
        self,
        master,
        title: str = "Processing...",
        subtitle: str = "Please wait",
        on_cancel=None,
    ) -> None:
        import math
        import time as _time
        import tkinter as tk

        super().__init__(master, fg_color=theme.BG, corner_radius=0)
        self._math = math
        self._started_at = _time.perf_counter()
        self._phase = 0.0
        self._current_f = 0.06
        self._target_f = 0.12
        self._anim_id: str | None = None
        self._on_cancel = on_cancel

        box = ctk.CTkFrame(
            self,
            fg_color=theme.SURFACE,
            corner_radius=12,
            border_width=1,
            border_color=theme.BORDER,
            width=460,
        )
        box.place(relx=0.5, rely=0.5, anchor="center")

        top_row = ctk.CTkFrame(box, fg_color="transparent")
        top_row.pack(fill="x", padx=28, pady=(22, 6))

        self._eq_canvas = tk.Canvas(
            top_row, width=64, height=28, highlightthickness=0, bg=theme.SURFACE
        )
        self._eq_canvas.pack(side="left", padx=(0, 12))

        self.title_lbl = make_label(top_row, title, (theme.FONT_DISPLAY, 18, "bold"), theme.TEXT)
        self.title_lbl.pack(side="left")

        self.sub_lbl = make_label(box, subtitle, theme.FONT_BODY, theme.TEXT_MUTED, wraplength=400)
        self.sub_lbl.pack(anchor="w", padx=28, pady=(0, 14))

        self.bar = ctk.CTkProgressBar(
            box,
            width=404,
            height=8,
            mode="determinate",
            progress_color=theme.ACCENT,
            fg_color=theme.SURFACE_ALT,
        )
        self.bar.set(self._current_f)
        self.bar.pack(padx=28, pady=(0, 8))

        foot_row = ctk.CTkFrame(box, fg_color="transparent")
        foot_row.pack(fill="x", padx=28, pady=(0, 18 if on_cancel is None else 10))
        self.elapsed_lbl = make_label(foot_row, "Working... 00:00", theme.FONT_SMALL, theme.TEXT_MUTED)
        self.elapsed_lbl.pack(side="left")
        self.pct_lbl = make_label(foot_row, "6%", (theme.FONT_MONO, 11, "bold"), theme.ACCENT)
        self.pct_lbl.pack(side="right")

        if on_cancel is not None:
            ctk.CTkButton(
                box,
                text="Cancel / Back",
                height=32,
                width=130,
                corner_radius=8,
                fg_color=theme.SURFACE_ALT,
                hover_color=theme.BORDER,
                text_color=theme.TEXT,
                font=theme.FONT_SMALL,
                command=on_cancel,
            ).pack(anchor="e", padx=28, pady=(0, 20))

        self._tick_anim()

    def _tick_anim(self) -> None:
        import time as _time
        if not self.winfo_exists():
            return
        self._phase += 0.22
        c = self._eq_canvas
        c.delete("all")
        for i in range(7):
            h_frac = 0.28 + 0.65 * (0.5 + 0.5 * self._math.sin(self._phase + i * 0.75))
            bh = max(4, int(24 * h_frac))
            x0 = 4 + i * 8
            y0 = (28 - bh) // 2
            c.create_rectangle(
                x0, y0, x0 + 5, y0 + bh,
                fill=theme.ACCENT if i % 2 == 0 else theme.TEXT_MUTED,
                outline="",
            )

        # Gently glide current_f toward target_f and creep slowly so bar never looks frozen
        soft_ceil = min(0.94, self._target_f + 0.14) if self._target_f < 0.95 else self._target_f
        if self._current_f < self._target_f:
            self._current_f = min(self._target_f, self._current_f + 0.025)
        elif self._current_f < soft_ceil:
            self._current_f = min(soft_ceil, self._current_f + 0.0018)

        self.bar.set(self._current_f)
        self.pct_lbl.configure(text=f"{int(round(self._current_f * 100))}%")
        elapsed_s = int(max(0.0, _time.perf_counter() - self._started_at))
        self.elapsed_lbl.configure(text=f"Working... {elapsed_s // 60:02d}:{elapsed_s % 60:02d}")
        self._anim_id = self.after(42, self._tick_anim)

    def set_progress(self, fraction: float, message: str | None = None) -> None:
        self._target_f = max(0.0, min(1.0, float(fraction)))
        if self._target_f >= 0.99:
            self._current_f = 1.0
            self.bar.set(1.0)
            self.pct_lbl.configure(text="100%")
        if message is not None:
            self.sub_lbl.configure(text=message)

    def destroy(self) -> None:
        if getattr(self, "_anim_id", None) is not None:
            try:
                self.after_cancel(self._anim_id)
            except Exception:
                pass
            self._anim_id = None
        super().destroy()


class StatusLabel(ctk.CTkLabel):
    """One-line (wrapping) message that is colored by kind: error / success / warning / info."""

    COLORS = {"error": theme.ERROR, "success": theme.SUCCESS,
              "warning": theme.WARNING, "info": theme.TEXT_MUTED}

    def __init__(self, master, wraplength: int = 600, **kwargs):
        super().__init__(master, text="", font=theme.FONT_SMALL, anchor="w", justify="left",
                         wraplength=wraplength, text_color=theme.TEXT_MUTED, **kwargs)

    def show(self, kind: str, text: str) -> None:
        self.configure(text=text, text_color=self.COLORS[kind])

    def clear(self) -> None:
        self.configure(text="")


class StatCard(Card):
    def __init__(self, master, title: str, value: str):
        super().__init__(master)
        available = value != NOT_AVAILABLE
        make_label(self, title, theme.FONT_SMALL, theme.TEXT_MUTED).pack(fill="x", padx=16, pady=(12, 0))
        make_label(self, value, theme.FONT_STAT if available else theme.FONT_BODY,
                   theme.TEXT if available else theme.TEXT_MUTED).pack(fill="x", padx=16, pady=(0, 12))


class MessageCard(Card):
    """Empty / unavailable state with an explanation."""

    def __init__(self, master, title: str, message: str):
        super().__init__(master)
        make_label(self, title, theme.FONT_HEADING).pack(fill="x", padx=16, pady=(12, 4))
        make_label(self, message, theme.FONT_BODY, theme.TEXT_MUTED, wraplength=420).pack(
            fill="x", padx=16, pady=(0, 14))


def _shorten(text: str, limit: int = 44) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _value_text(item: RankedItem) -> str:
    parts = []
    if item.ms_played is not None:
        parts.append(format_duration(item.ms_played))
    if item.play_count is not None:
        parts.append(f"{format_number(item.play_count)} plays")
    return " · ".join(parts)


class RankedList(Card):
    """Numbered list. items=None means 'unavailable'; items=() means 'no entries'."""

    def __init__(self, master, title: str, items, unavailable_text: str, empty_text: str,
                 limit: int | None = None):
        super().__init__(master)
        make_label(self, title, theme.FONT_HEADING).pack(fill="x", padx=16, pady=(12, 6))
        if items is None or len(items) == 0:
            make_label(self, unavailable_text if items is None else empty_text,
                       theme.FONT_BODY, theme.TEXT_MUTED, wraplength=420).pack(fill="x", padx=16, pady=(0, 14))
            return
        for rank, item in enumerate(list(items)[:limit], start=1):
            row = ctk.CTkFrame(self, fg_color="transparent")
            row.pack(fill="x", padx=16, pady=2)
            row.grid_columnconfigure(1, weight=1)
            make_label(row, f"{rank}.", theme.FONT_BODY, theme.TEXT_MUTED, width=28).grid(row=0, column=0, rowspan=2, sticky="nw")
            make_label(row, _shorten(item.name), theme.FONT_BODY).grid(row=0, column=1, sticky="w")
            if item.subtitle:
                make_label(row, _shorten(item.subtitle), theme.FONT_SMALL, theme.TEXT_MUTED).grid(row=1, column=1, sticky="w")
            value = _value_text(item)
            if value:
                make_label(row, value, theme.FONT_SMALL, theme.TEXT_MUTED, anchor="e").grid(
                    row=0, column=2, rowspan=2, sticky="e", padx=(8, 0))
        ctk.CTkFrame(self, fg_color="transparent", height=8).pack()


class ChartCard(Card):
    """Embeds a matplotlib Figure. The figure is kept so it can be exported as PNG."""

    def __init__(self, master, figure, height: int = 320):
        super().__init__(master)
        from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg  # needs tkinter; import lazily

        self.figure = figure
        self.canvas = FigureCanvasTkAgg(figure, master=self)
        widget = self.canvas.get_tk_widget()
        # Small requested width: the grid decides the real width and the figure follows it.
        widget.configure(width=100, height=height, highlightthickness=0, bg=theme.SURFACE)
        widget.pack(fill="both", expand=True, padx=8, pady=8)
        self.canvas.draw_idle()

    def refresh(self) -> None:
        self.canvas.draw_idle()


def _digits_only(entry, max_len: int) -> None:
    text = entry.get()
    clean = "".join(ch for ch in text if ch.isascii() and ch.isdigit())[:max_len]
    if clean != text:
        entry.delete(0, "end")
        entry.insert(0, clean)


class DateInput(ctk.CTkFrame):
    """Year (numeric) -> Month (dropdown) -> Day (numeric) with live validation feedback."""

    def __init__(self, master, title: str, on_change=None):
        super().__init__(master, fg_color="transparent")
        self.title = title
        self._on_change = on_change
        self._coverage: CoverageInfo | None = None

        make_label(self, title, theme.FONT_BODY).grid(row=0, column=0, columnspan=3, sticky="w", pady=(0, 2))
        for col, caption in enumerate(("Year", "Month", "Day")):
            make_label(self, caption, theme.FONT_SMALL, theme.TEXT_MUTED).grid(row=1, column=col, sticky="w", padx=(0, 10))

        self.year = ctk.CTkEntry(self, width=90, justify="center")
        self.year.grid(row=2, column=0, padx=(0, 10), sticky="w")
        self.month = ctk.CTkOptionMenu(self, values=[MONTH_PLACEHOLDER, *MONTH_NAMES], width=150,
                                       command=lambda _v: self._changed(),
                                       fg_color=theme.SURFACE_ALT, button_color=theme.BORDER,
                                       text_color=theme.TEXT, dropdown_fg_color=theme.SURFACE, dropdown_text_color=theme.TEXT)
        self.month.set(MONTH_PLACEHOLDER)
        self.month.grid(row=2, column=1, padx=(0, 10), sticky="w")
        self.day = ctk.CTkEntry(self, width=70, justify="center")
        self.day.grid(row=2, column=2, sticky="w")

        self.year.bind("<KeyRelease>", lambda _e: self._typed(self.year, 4))
        self.day.bind("<KeyRelease>", lambda _e: self._typed(self.day, 2))

        self.feedback = make_label(self, "", theme.FONT_SMALL, theme.TEXT_MUTED, wraplength=420)
        self.feedback.grid(row=3, column=0, columnspan=3, sticky="w", pady=(4, 0))

    # --- public API
    def parts(self) -> DateParts:
        return DateParts(self.year.get(), self.month.get(), self.day.get())

    def set_coverage(self, coverage: CoverageInfo | None) -> None:
        self._coverage = coverage
        self.refresh_feedback()

    def clear(self) -> None:
        self.year.delete(0, "end")
        self.day.delete(0, "end")
        self.month.set(MONTH_PLACEHOLDER)
        self.refresh_feedback()

    def set_enabled(self, enabled: bool) -> None:
        state = "normal" if enabled else "disabled"
        for widget in (self.year, self.month, self.day):
            widget.configure(state=state)

    def refresh_feedback(self) -> None:
        result = date_feedback(self.title, self.parts(), self._coverage)
        if result is None:
            self.feedback.configure(text="")
        else:
            kind, text = result
            self.feedback.configure(text=text, text_color=theme.ERROR if kind == "error" else theme.TEXT_MUTED)

    # --- internals
    def _typed(self, entry, max_len: int) -> None:
        _digits_only(entry, max_len)
        self._changed()

    def _changed(self) -> None:
        self.refresh_feedback()
        if self._on_change:
            self._on_change()
