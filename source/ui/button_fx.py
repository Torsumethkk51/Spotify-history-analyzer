# -*- coding: utf-8 -*-
"""
ui/button_fx.py — Colorful Click & Pulse Animations for Seesong CTkButtons.
"""
from __future__ import annotations

import customtkinter as ctk

VIBRANT_PALETTE = ("#1ED760", "#38BDF8", "#A855F7", "#FBBF24", "#34D399")


def attach_colorful_click_fx(
    btn: ctk.CTkButton,
    flash_colors: tuple[str, ...] = VIBRANT_PALETTE,
    step_ms: int = 42,
) -> ctk.CTkButton:
    """
    Attach a smooth multi-color glow pulse when the user clicks a CTkButton,
    then restore the button's original fg_color cleanly.
    """
    state = {"animating": False, "orig_fg": None}

    def _on_press(_event=None) -> None:
        if state["animating"]:
            return
        try:
            orig = btn.cget("fg_color")
        except Exception:
            return
        state["orig_fg"] = orig
        state["animating"] = True

        def _step(i: int) -> None:
            try:
                if not btn.winfo_exists():
                    state["animating"] = False
                    return
                if i < len(flash_colors):
                    btn.configure(fg_color=flash_colors[i])
                    btn.after(step_ms, lambda: _step(i + 1))
                else:
                    btn.configure(fg_color=state["orig_fg"])
                    state["animating"] = False
            except Exception:
                state["animating"] = False

        _step(0)

    try:
        btn.bind("<Button-1>", _on_press, add="+")
    except Exception:
        pass
    return btn
