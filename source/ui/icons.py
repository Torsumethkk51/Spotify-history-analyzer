# -*- coding: utf-8 -*-
"""
ui/icons.py — Crisp 4x-supersampled geometric vector icons (no emojis or unicode glyphs).
"""
from __future__ import annotations

import customtkinter as ctk
from PIL import Image, ImageDraw

_ICON_CACHE: dict[tuple[str, str, int], ctk.CTkImage] = {}


def get_icon(name: str, color: str = "#111111", size: int = 15) -> ctk.CTkImage:
    """Render an antialiased minimalist geometric icon at 4x scale and cache as CTkImage."""
    key = (name, color, size)
    if key in _ICON_CACHE:
        return _ICON_CACHE[key]

    s = size * 4
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    if name == "play":
        d.polygon([(s * 0.28, s * 0.18), (s * 0.28, s * 0.82), (s * 0.82, s * 0.50)], fill=color)
    elif name == "stop":
        d.rounded_rectangle([s * 0.22, s * 0.22, s * 0.78, s * 0.78], radius=s * 0.1, fill=color)
    elif name == "wave":
        # Clean 3-bar audio waveform icon
        w_bar = s * 0.14
        for x0, y0, y1 in [
            (s * 0.16, s * 0.38, s * 0.78),
            (s * 0.43, s * 0.18, s * 0.82),
            (s * 0.70, s * 0.30, s * 0.78),
        ]:
            d.rounded_rectangle([x0, y0, x0 + w_bar, y1], radius=w_bar / 2, fill=color)
    elif name == "prev":
        d.line([(s * 0.65, s * 0.20), (s * 0.32, s * 0.50), (s * 0.65, s * 0.80)], fill=color, width=max(2, s // 9))
    elif name == "next":
        d.line([(s * 0.35, s * 0.20), (s * 0.68, s * 0.50), (s * 0.35, s * 0.80)], fill=color, width=max(2, s // 9))
    elif name == "list":
        for y in (0.28, 0.50, 0.72):
            d.rounded_rectangle([s * 0.16, s * y - s * 0.05, s * 0.84, s * y + s * 0.05], radius=s * 0.04, fill=color)
    elif name == "info":
        d.ellipse([s * 0.12, s * 0.12, s * 0.88, s * 0.88], outline=color, width=max(2, s // 10))
        d.rectangle([s * 0.45, s * 0.42, s * 0.55, s * 0.74], fill=color)
        d.ellipse([s * 0.44, s * 0.24, s * 0.56, s * 0.36], fill=color)
    elif name == "disc":
        d.ellipse([s * 0.12, s * 0.12, s * 0.88, s * 0.88], outline=color, width=max(2, s // 10))
        d.ellipse([s * 0.40, s * 0.40, s * 0.60, s * 0.60], fill=color)

    resized = img.resize((size, size), Image.Resampling.LANCZOS)
    ctk_img = ctk.CTkImage(light_image=resized, dark_image=resized, size=(size, size))
    _ICON_CACHE[key] = ctk_img
    return ctk_img


def render_music_note_logo_pil(
    size: int = 128, bg: str = "#22A86B", fg: str = "#FFFFFF"
) -> Image.Image:
    """Render a crisp 4x-supersampled vector music-note app logo."""
    s = size * 4
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    # Rounded badge background
    d.rounded_rectangle([0, 0, s - 1, s - 1], radius=int(s * 0.22), fill=bg)

    # Beamed double-eighth music note (vector geometry)
    stem_w = max(4, int(s * 0.08))
    # Left & right noteheads
    d.ellipse([s * 0.21, s * 0.60, s * 0.43, s * 0.78], fill=fg)
    d.ellipse([s * 0.55, s * 0.53, s * 0.77, s * 0.71], fill=fg)
    # Stems
    d.rectangle([s * 0.35, s * 0.27, s * 0.35 + stem_w, s * 0.69], fill=fg)
    d.rectangle([s * 0.69, s * 0.20, s * 0.69 + stem_w, s * 0.62], fill=fg)
    # Angled top beam
    d.polygon([
        (s * 0.35, s * 0.27),
        (s * 0.69 + stem_w, s * 0.20),
        (s * 0.69 + stem_w, s * 0.31),
        (s * 0.35, s * 0.38),
    ], fill=fg)

    return img.resize((size, size), Image.Resampling.LANCZOS)


def get_app_logo_ctk(size: int = 34, bg: str = "#22A86B", fg: str = "#FFFFFF") -> ctk.CTkImage:
    key = ("app_logo", f"{bg}:{fg}", size)
    if key in _ICON_CACHE:
        return _ICON_CACHE[key]
    pil_im = render_music_note_logo_pil(size=size, bg=bg, fg=fg)
    ctk_img = ctk.CTkImage(light_image=pil_im, dark_image=pil_im, size=(size, size))
    _ICON_CACHE[key] = ctk_img
    return ctk_img


def ensure_app_ico(ico_path) -> str:
    """Write multi-size Windows .ico from the vector music-note logo and return its path."""
    from pathlib import Path
    p = Path(ico_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    im = render_music_note_logo_pil(size=256)
    im.save(str(p), format="ICO", sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    return str(p)
