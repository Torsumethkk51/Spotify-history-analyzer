# -*- coding: utf-8 -*-
"""
ui/parallax_timeline.py — "Soundscape" (Seesong's 60-FPS Parallax Musical Journey)
  - แก้ปัญหาตัวเลขปี (2024 / 2025) ทับกันด้านหลังด้วยระบบ Center-of-Year + Minimum Distance Cull (ห่างกันอย่างน้อย 280px)
  - ใช้ระบบ Strict Artist & Title Verification (services/media_service.py) ป้องกันการดึงปก/เพลงผิดศิลปิน (เช่น TWILIGHT!!! - King Gnu)
  - เล่นเพลงคลอแบบ Auto-Advance: เมื่อเพลงของ Node ปัจจุบันเล่นจบ จะเลื่อนไปเล่น Node ถัดไปอัตโนมัติ และวนกลับไป Node แรกเมื่อครบ
  - เมื่อสลับไปหน้าอื่น เพลงจะค่อยๆ Fade-out นุ่มๆ (650ms) ไม่ตัดจบแบบทื่อๆ
  - ปุ่มเปิดเพลงเชื่อมตรงเข้าแอป Spotify Desktop ทันที (ถ้ามีแอปในเครื่อง) พร้อมปุ่มฟังตัวอย่างจาก iTunes
"""
from __future__ import annotations

import queue
import threading
import time
import tkinter as tk
from pathlib import Path
from typing import Any, Callable

import customtkinter as ctk
from PIL import Image, ImageDraw, ImageTk

from services.media_service import SHARED_AUDIO, fetch_verified_media, open_in_spotify
from ui import theme
from ui.components import Card, make_label
from ui.icons import get_icon

FALLBACK_PALETTE = ("#F0EFEA", "#EAE8E1", "#ECEAE3", "#F2EFE9", "#E8E6DF", "#EFECE6")


def _clamp01(x: float) -> float:
    return 0.0 if x < 0.0 else (1.0 if x > 1.0 else x)


def _hex_to_rgb(h: str) -> tuple[int, int, int]:
    h = h.lstrip("#")
    if len(h) != 6:
        return (19, 26, 42)
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


def _rgb_to_hex(rgb: tuple[float, float, float]) -> str:
    return "#{:02X}{:02X}{:02X}".format(
        max(0, min(255, int(round(rgb[0])))),
        max(0, min(255, int(round(rgb[1])))),
        max(0, min(255, int(round(rgb[2])))),
    )


def _lerp_color(c1: str, c2: str, t: float) -> str:
    t = _clamp01(t)
    r1, g1, b1 = _hex_to_rgb(c1)
    r2, g2, b2 = _hex_to_rgb(c2)
    return _rgb_to_hex((r1 + (r2 - r1) * t, g1 + (g2 - g1) * t, b1 + (b2 - b1) * t))


class ParallaxTimelineView(ctk.CTkFrame):
    """
    Seesong 'Soundscape' — 60-FPS Parallax Musical Horizon
    """

    CANVAS_W = 1040
    CANVAS_H = 445
    NODE_SPACING = 215.0

    def __init__(self, master, raw_data: dict[str, Any], on_create_playlist: Callable[[str, list[dict]], None] | None = None):
        super().__init__(master, fg_color="transparent")
        self.raw_data = raw_data or {}
        self.on_create_playlist = on_create_playlist

        chapters_data = self.raw_data.get("life_chapters") or {}
        self.nodes: list[dict[str, Any]] = [
            dict(pt) for pt in (chapters_data.get("timeline_points") or [])
        ]
        self.chapters: list[dict[str, Any]] = list(chapters_data.get("chapters") or [])

        for idx, n in enumerate(self.nodes):
            n.setdefault("bg_color", FALLBACK_PALETTE[idx % len(FALLBACK_PALETTE)])

        # เริ่มต้นที่ Node แรกหรือ Node ล่าสุด และให้ไหลไปข้างหน้าเมื่อเพลงจบ
        self.active_idx = max(0, len(self.nodes) - 1)
        self.target_x = float(self.active_idx) * self.NODE_SPACING
        self.camera_x = self.target_x
        self._drag_start_px = 0
        self._drag_start_cam = 0.0
        self._is_dragging = False
        self._is_tab_active = True
        self._auto_advance_enabled = True
        self._last_audio_idx = -1
        self._node_settled_at = time.perf_counter()
        self._node_track_duration = 14.0
        self._fade_triggered_for_node = False

        self.shown_bg = self.nodes[self.active_idx]["bg_color"] if self.nodes else "#131A2A"
        self.audio = SHARED_AUDIO
        self._media_queue: queue.Queue = queue.Queue()
        self._photo_cache: dict[tuple[str, int], ImageTk.PhotoImage] = {}
        self._placeholder_cache: dict[tuple[str, int], ImageTk.PhotoImage] = {}
        self._after_id: str | None = None

        self._build_ui()
        self._start_media_worker()
        self._media_dirty = False
        self._tick()

    # ------------------------------------------------------------------ Tab Lifecycle (Smooth Audio Fade!)
    def on_tab_Activated(self) -> None:
        """เมื่อผู้ใช้เปิดกลับมาที่หน้า Soundscape ให้เล่นเพลงของ Node ปัจจุบันแบบ Fade-in นุ่มๆ"""
        self._is_tab_active = True
        self._last_audio_idx = -1
        self._node_settled_at = time.perf_counter()

    def on_tab_Deactivated(self) -> None:
        """เมื่อผู้ใช้เปลี่ยนไปหน้าอื่น ให้ค่อยๆ Fade-out เพลงจาก Soundscape นุ่มๆ (650ms) ไม่ตัดทื่อๆ"""
        self._is_tab_active = False
        self.audio.fade_out(fade_ms=650)

    # ------------------------------------------------------------------ UI Layout
    def _build_ui(self) -> None:
        outer = Card(self)
        outer.pack(fill="both", expand=True, padx=4, pady=2)

        ctrl = ctk.CTkFrame(outer, fg_color="transparent")
        ctrl.pack(fill="x", padx=16, pady=(10, 6))

        make_label(
            ctrl,
            "Soundscape — Glide Through the Songs That Stayed With You",
            theme.FONT_HEADING,
            theme.ACCENT,
        ).pack(side="left")

        self.vol_lbl = make_label(ctrl, "55%", theme.FONT_SMALL, theme.TEXT_MUTED)
        self.vol_lbl.pack(side="right", padx=(4, 0))

        self.vol_slider = ctk.CTkSlider(
            ctrl,
            from_=0,
            to=100,
            width=100,
            number_of_steps=100,
            progress_color=theme.ACCENT,
            button_color=theme.ACCENT,
            command=self._on_volume_change,
        )
        self.vol_slider.set(55)
        self.vol_slider.pack(side="right", padx=4)

        self.mute_btn = ctk.CTkButton(
            ctrl,
            text="Sound ON",
            width=92,
            height=28,
            corner_radius=6,
            fg_color=theme.SURFACE_ALT,
            hover_color=theme.BORDER,
            text_color=theme.TEXT,
            command=self.toggle_mute,
        )
        self.mute_btn.pack(side="right", padx=4)

        self.auto_btn = ctk.CTkButton(
            ctrl,
            text="Auto-Next: ON",
            width=118,
            height=28,
            corner_radius=6,
            fg_color=theme.ACCENT,
            hover_color=theme.ACCENT_HOVER,
            text_color=theme.ACCENT_TEXT,
            command=self.toggle_auto_advance,
        )
        self.auto_btn.pack(side="right", padx=4)

        ctk.CTkButton(
            ctrl,
            text="",
            image=get_icon("next", theme.TEXT, 14),
            width=34,
            height=28,
            corner_radius=6,
            fg_color=theme.SURFACE_ALT,
            hover_color=theme.BORDER,
            text_color=theme.TEXT,
            command=lambda: self.step_node(+1, wrap=True),
        ).pack(side="right", padx=2)
        ctk.CTkButton(
            ctrl,
            text="",
            image=get_icon("prev", theme.TEXT, 14),
            width=34,
            height=28,
            corner_radius=6,
            fg_color=theme.SURFACE_ALT,
            hover_color=theme.BORDER,
            text_color=theme.TEXT,
            command=lambda: self.step_node(-1, wrap=True),
        ).pack(side="right", padx=2)

        # Parallax Canvas
        self.canvas = tk.Canvas(
            outer,
            width=self.CANVAS_W,
            height=self.CANVAS_H,
            highlightthickness=0,
            bg=self.shown_bg,
            cursor="hand2",
        )
        self.canvas.pack(fill="both", expand=True, padx=12, pady=4)

        self.canvas.bind("<ButtonPress-1>", self._on_mouse_down)
        self.canvas.bind("<B1-Motion>", self._on_mouse_drag)
        self.canvas.bind("<ButtonRelease-1>", self._on_mouse_up)
        self.canvas.bind("<MouseWheel>", self._on_mouse_wheel)

        # Bottom Scrubber + Active Spotlight Detail Bar
        bottom = ctk.CTkFrame(outer, fg_color=theme.SURFACE_ALT, corner_radius=10)
        bottom.pack(fill="x", padx=12, pady=(4, 10))

        s_row = ctk.CTkFrame(bottom, fg_color="transparent")
        s_row.pack(fill="x", padx=14, pady=(8, 4))
        make_label(s_row, "Time Scrubber:", theme.FONT_SMALL, theme.ACCENT).pack(side="left", padx=(0, 8))

        if len(self.nodes) > 1:
            self.scrubber = ctk.CTkSlider(
                s_row,
                from_=0,
                to=len(self.nodes) - 1,
                number_of_steps=max(1, len(self.nodes) - 1),
                progress_color=theme.ACCENT,
                button_color=theme.ACCENT,
                command=self._on_scrubber_drag,
            )
            self.scrubber.set(self.active_idx)
            self.scrubber.pack(side="left", fill="x", expand=True, padx=6)

        detail_row = ctk.CTkFrame(bottom, fg_color="transparent")
        detail_row.pack(fill="x", padx=14, pady=(2, 10))

        self.spotlight_lbl = make_label(detail_row, "", theme.FONT_BODY, theme.TEXT)
        self.spotlight_lbl.pack(side="left")

        ctk.CTkButton(
            detail_row,
            text="Open in Spotify",
            height=30,
            width=140,
            corner_radius=6,
            fg_color=theme.ACCENT,
            hover_color=theme.ACCENT_HOVER,
            text_color=theme.ACCENT_TEXT,
            command=self._open_active_on_spotify,
        ).pack(side="right", padx=4)

        ctk.CTkButton(
            detail_row,
            text="Replay Hook",
            height=30,
            width=110,
            corner_radius=6,
            fg_color=theme.SURFACE,
            hover_color=theme.BORDER,
            text_color=theme.TEXT,
            command=self._replay_current_hook,
        ).pack(side="right", padx=4)

        if self.on_create_playlist is not None:
            ctk.CTkButton(
                detail_row,
                text="Send Era to Builder",
                height=30,
                width=155,
                corner_radius=6,
                fg_color=theme.SURFACE,
                hover_color=theme.BORDER,
                text_color=theme.TEXT,
                command=self._send_active_era_to_playlist,
            ).pack(side="right", padx=4)

        self._update_spotlight_footer()

    # ------------------------------------------------------------------ Background Media Worker (Strictly Verified)
    def _start_media_worker(self) -> None:
        if not self.nodes:
            return

        def _worker() -> None:
            order = list(range(len(self.nodes)))
            order.sort(key=lambda idx: abs(idx - self.active_idx))

            memo: dict[tuple[str, str], dict[str, str]] = {}
            for idx in order:
                n = self.nodes[idx]
                song = n.get("top_song") or ""
                artist = n.get("top_song_artist") or n.get("top_artist") or ""
                if not song or song == "-":
                    continue
                k = (song, artist)
                if k not in memo:
                    memo[k] = fetch_verified_media(song, artist)
                if memo[k]:
                    self._media_queue.put((idx, memo[k]))

        threading.Thread(target=_worker, daemon=True).start()

    def _drain_media_queue(self) -> None:
        updated_active = False
        while True:
            try:
                idx, media = self._media_queue.get_nowait()
            except queue.Empty:
                break
            if 0 <= idx < len(self.nodes):
                self.nodes[idx].update(media)
                self._media_dirty = True
                if idx == self.active_idx:
                    updated_active = True

        if updated_active and self._is_tab_active:
            cur = self.nodes[self.active_idx]
            if cur.get("preview_path") and not self.audio.muted:
                dur = self.audio.play_once(cur.get("preview_path"))
                self._node_track_duration = dur if dur > 0 else 14.0
                self._node_settled_at = time.perf_counter()
                self._fade_triggered_for_node = False
                self._last_audio_idx = self.active_idx

    # ------------------------------------------------------------------ Cover Photo & Placeholder Generator
    def _get_cover_photo(self, node: dict[str, Any], size: int) -> ImageTk.PhotoImage:
        # Quantize to 3 fixed buckets (80, 120, 164) & cache all 3 on first load -> zero disk/resize lag while scrolling!
        q_size = 80 if size < 100 else (120 if size < 142 else 164)
        c_path = node.get("cover_path")
        if c_path and Path(c_path).exists():
            key = (c_path, q_size)
            if key not in self._photo_cache:
                try:
                    with Image.open(c_path) as im:
                        base_rgb = im.convert("RGB")
                        for b_sz in (80, 120, 164):
                            b_key = (c_path, b_sz)
                            if b_key not in self._photo_cache:
                                resized = base_rgb.resize((b_sz, b_sz), Image.Resampling.BILINEAR)
                                self._photo_cache[b_key] = ImageTk.PhotoImage(resized)
                except Exception:
                    pass
            if key in self._photo_cache:
                return self._photo_cache[key]

        p_key = ("editorial_cover", q_size)
        if p_key not in self._placeholder_cache:
            # Swiss Editorial placeholder matching design.md (#FAF9F6 / #E6E4DD / #111111 / #E11D48)
            im = Image.new("RGB", (q_size, q_size), (230, 228, 221))
            draw = ImageDraw.Draw(im)
            draw.rectangle((0, 0, q_size - 1, q_size - 1), outline="#D4D4D8", width=2)
            # Crisp crimson top accent strip
            strip_h = max(4, q_size // 14)
            draw.rectangle((0, 0, q_size, strip_h), fill=theme.ACCENT)
            # Geometric 3-bar audio motif in center
            cx, cy = q_size // 2, q_size // 2 + strip_h // 2
            bw = max(3, q_size // 12)
            gap = max(3, q_size // 10)
            for idx_b, h_frac in enumerate((0.28, 0.44, 0.34)):
                bx = cx + (idx_b - 1) * (bw + gap) - bw // 2
                bh = int(q_size * h_frac)
                draw.rectangle((bx, cy - bh // 2, bx + bw, cy + bh // 2), fill=theme.TEXT)
            self._placeholder_cache[p_key] = ImageTk.PhotoImage(im)
        return self._placeholder_cache[p_key]

    # ------------------------------------------------------------------ 60 FPS Parallax Render & Auto-Advance Loop
    def _tick(self) -> None:
        if not self.winfo_exists():
            return

        self._drain_media_queue()
        now = time.perf_counter()

        # If user is on another tab (Discovery / Playlist Builder), do NOT redraw canvas 60x/sec!
        if not self._is_tab_active:
            if self._after_id is not None:
                try:
                    self.after_cancel(self._after_id)
                except Exception:
                    pass
            self._after_id = self.after(250, self._tick)
            return

        is_animating = self._is_dragging or self._media_dirty
        if self.nodes:
            max_x = max(0.0, float(len(self.nodes) - 1) * self.NODE_SPACING)
            self.target_x = max(0.0, min(max_x, self.target_x))

            diff = self.target_x - self.camera_x
            if abs(diff) > 0.35:
                self.camera_x += diff * 0.16
                is_animating = True
            else:
                self.camera_x = self.target_x

            new_idx = max(0, min(len(self.nodes) - 1, int(round(self.camera_x / self.NODE_SPACING))))
            if new_idx != self.active_idx:
                self.active_idx = new_idx
                self._node_settled_at = now
                self._fade_triggered_for_node = False
                if hasattr(self, "scrubber") and not self._is_dragging and abs(diff) < 80.0:
                    self.scrubber.set(self.active_idx)
                if abs(diff) < 120.0:
                    self._update_spotlight_footer()

            cur_node = self.nodes[self.active_idx]
            is_settled = abs(self.camera_x - self.active_idx * self.NODE_SPACING) < 35.0

            # Start playing current node's song once camera settles on it
            if self._is_tab_active and is_settled and self._last_audio_idx != self.active_idx:
                self._node_settled_at = now
                self._fade_triggered_for_node = False
                if cur_node.get("preview_path") and not self.audio.muted:
                    dur = self.audio.play_once(cur_node.get("preview_path"))
                    self._node_track_duration = dur if dur > 0 else 14.0
                else:
                    self._node_track_duration = 8.0
                self._last_audio_idx = self.active_idx

            # Auto-Advance to the next node when the song finishes (and wrap back to node 0 at the end!)
            if self._is_tab_active and self._auto_advance_enabled and not self._is_dragging and is_settled:
                elapsed_on_node = now - self._node_settled_at
                # Trigger smooth 650ms fade-out right before advancing
                if (
                    not self._fade_triggered_for_node
                    and self._node_track_duration - elapsed_on_node <= 0.70
                ):
                    self.audio.fade_out(fade_ms=650)
                    self._fade_triggered_for_node = True

                # Advance when duration completes or when mixer finishes after at least 3.5s
                audio_finished = (
                    cur_node.get("preview_path")
                    and not self.audio.muted
                    and elapsed_on_node > 3.5
                    and not self.audio.is_playing()
                )
                if elapsed_on_node >= self._node_track_duration or audio_finished:
                    self._node_settled_at = now
                    self._fade_triggered_for_node = False
                    self.step_node(+1, wrap=True)

            target_bg = cur_node.get("bg_color", "#131A2A")
            self.shown_bg = _lerp_color(self.shown_bg, target_bg, 0.08)

        self._render_parallax_scene(now)
        self._media_dirty = False
        if self._after_id is not None:
            try:
                self.after_cancel(self._after_id)
            except Exception:
                pass
        # 60 FPS only while dragging/gliding; 8 FPS when idle to eliminate CPU/UI lag
        delay_ms = 16 if is_animating else 125
        self._after_id = self.after(delay_ms, self._tick)

    def _render_parallax_scene(self, now: float) -> None:
        c = self.canvas
        c.delete("all")
        w = max(self.CANVAS_W, c.winfo_width())
        h = max(self.CANVAS_H, c.winfo_height())
        cx = w / 2.0
        rail_y = h * 0.54

        if c.cget("bg") != theme.SURFACE:
            c.configure(bg=theme.SURFACE)
        if not self.nodes:
            c.create_text(cx, h / 2, text="No timeline nodes available.", fill=theme.TEXT_MUTED, font=("Segoe UI Variable Display", 16, "bold"))
            return

        # ======================================================================
        # PARALLAX LAYER 1 (0.18x speed): Subtle Swiss Grid Lines & Year Watermarks
        # ======================================================================
        p1_offset = -self.camera_x * 0.18
        for grid_i in range(14):
            gx = ((grid_i * 120 + p1_offset) % (w + 160)) - 80
            c.create_line(gx, 0, gx, h, fill=theme.SURFACE_ALT, width=1)

        # Calculate the center world_x for each distinct year
        year_positions: dict[str, list[float]] = {}
        for i, n in enumerate(self.nodes):
            yr = n.get("year", "")
            if yr:
                year_positions.setdefault(yr, []).append(i * self.NODE_SPACING)

        year_centers = [
            (yr, sum(xs) / len(xs))
            for yr, xs in sorted(year_positions.items(), key=lambda kv: kv[0])
        ]

        # Enforce minimum 300px screen spacing between year watermarks so they NEVER overlap!
        active_year = self.nodes[self.active_idx].get("year", "")
        placed_screen_xs: list[float] = []

        # Prioritize drawing the active node's year first so it is always visible
        ordered_years = sorted(
            year_centers,
            key=lambda item: (0 if item[0] == active_year else 1, abs(item[1] - self.camera_x)),
        )
        to_draw_years: list[tuple[str, float, bool]] = []
        for yr, world_x in ordered_years:
            sx = cx + (world_x - self.camera_x) * 0.36
            if -240 <= sx <= w + 240:
                if all(abs(sx - prev_sx) >= 310.0 for prev_sx in placed_screen_xs):
                    placed_screen_xs.append(sx)
                    to_draw_years.append((yr, sx, yr == active_year))

        canvas_bg = theme.SURFACE
        self.canvas.configure(bg=canvas_bg)

        for yr, sx, is_act in to_draw_years:
            wm_col = theme.ACCENT if is_act else theme.BORDER
            c.create_text(sx, 78, text=yr, fill=wm_col, font=("Segoe UI Variable Display", 64, "bold"))

        # ======================================================================
        # PARALLAX LAYER 2 (0.48x speed): Minimalist Waveform Silhouette
        # ======================================================================
        max_hrs = max((n["hours"] for n in self.nodes), default=1.0) or 1.0
        poly_pts = [0.0, float(h)]
        for i, n in enumerate(self.nodes):
            wx = i * self.NODE_SPACING
            sx = cx + (wx - self.camera_x) * 0.48
            peak_h = (n["hours"] / max_hrs) * 115.0
            wy = h - 28.0 - peak_h
            poly_pts.extend([sx, wy])
        poly_pts.extend([float(w), float(h)])
        if len(poly_pts) >= 6:
            c.create_polygon(*poly_pts, fill=theme.SURFACE_ALT, outline=theme.BORDER, width=1.5)

        # ======================================================================
        # PARALLAX LAYER 3 (1.00x speed): Timeline Rail & Cover Nodes
        # ======================================================================
        rail_color = theme.BORDER
        c.create_line(0, rail_y, w, rail_y, fill=rail_color, width=2)
        c.create_line(cx - 195, rail_y, cx + 195, rail_y, fill=theme.ACCENT, width=3)

        visible: list[tuple[float, int, float]] = []
        for i in range(len(self.nodes)):
            wx = i * self.NODE_SPACING
            sx = cx + (wx - self.camera_x)
            if -220 <= sx <= w + 220:
                visible.append((abs(sx - cx), i, sx))

        visible.sort(reverse=True)

        for dist, i, sx in visible:
            node = self.nodes[i]
            focus = _clamp01(1.0 - dist / (self.NODE_SPACING * 1.35))
            ease_f = focus * focus * (3.0 - 2.0 * focus)

            cover_sz = int(round(76 + 88 * ease_f))
            cy = rail_y - 22 - 36 * ease_f

            stem_col = theme.ACCENT if focus > 0.6 else rail_color
            c.create_line(sx, cy + cover_sz / 2, sx, rail_y, fill=stem_col, width=2)

            dot_r = 5 + 5 * ease_f
            dot_col = theme.ACCENT if (node.get("is_change_point") or focus > 0.5) else theme.TEXT_MUTED
            c.create_oval(sx - dot_r, rail_y - dot_r, sx + dot_r, rail_y + dot_r, fill=dot_col, outline=theme.BG, width=1.5)

            if node.get("is_change_point"):
                c.create_text(
                    sx,
                    cy - cover_sz / 2 - 16,
                    text="CHAPTER SHIFT",
                    fill=theme.ACCENT,
                    font=("Segoe UI Variable Display", 8, "bold"),
                )

            pad = 3 + int(2 * ease_f)
            frame_col = theme.ACCENT if focus > 0.65 else theme.BORDER
            c.create_rectangle(
                sx - cover_sz / 2 - pad,
                cy - cover_sz / 2 - pad,
                sx + cover_sz / 2 + pad,
                cy + cover_sz / 2 + pad,
                fill=frame_col,
                outline="",
            )

            photo = self._get_cover_photo(node, cover_sz)
            c.create_image(sx, cy, image=photo)

            if i == self.active_idx and focus > 0.7:
                prog_frac = _clamp01((now - self._node_settled_at) / max(1.0, self._node_track_duration))
                bx0 = sx - cover_sz / 2
                bx1 = sx + cover_sz / 2
                by0 = cy + cover_sz / 2 + 2
                c.create_rectangle(bx0, by0, bx1, by0 + 4, fill=theme.BORDER, outline="")
                c.create_rectangle(bx0, by0, bx0 + (bx1 - bx0) * prog_frac, by0 + 4, fill=theme.ACCENT, outline="")

            lbl_y = rail_y + 22
            p_font = ("Segoe UI Variable Display", int(10 + 4 * ease_f), "bold")
            p_col = theme.TEXT if focus > 0.5 else theme.TEXT_MUTED
            c.create_text(sx, lbl_y, text=node["period"], fill=p_col, font=p_font)

            song_title = node.get("top_song", "-")
            if len(song_title) > 22 and focus < 0.7:
                song_title = song_title[:20] + "…"
            c.create_text(
                sx,
                lbl_y + 24,
                text=song_title,
                fill=theme.TEXT if focus > 0.4 else theme.TEXT_MUTED,
                font=("Segoe UI Variable Text", int(9 + 4 * ease_f), "bold"),
            )
            c.create_text(
                sx,
                lbl_y + 46,
                text=node.get("top_song_artist", "-"),
                fill=theme.ACCENT if focus > 0.5 else theme.TEXT_MUTED,
                font=("Segoe UI Variable Text", int(8 + 2 * ease_f)),
            )

        # ======================================================================
        # TOP SPOTLIGHT HUD BANNER
        # ======================================================================
        cur = self.nodes[self.active_idx]
        ch_title = cur.get("chapter_title") or f"Era {cur.get('year', '')}"
        c.create_text(
            24,
            24,
            anchor="nw",
            text=ch_title,
            fill=theme.TEXT,
            font=("Segoe UI Variable Display", 14, "bold"),
        )
        mode_tag = "Auto-Next" if self._auto_advance_enabled else "Manual"
        audio_badge = "Muted" if self.audio.muted else (
            f"Playing Hook ({mode_tag})" if cur.get("preview_path") else f"Loading ({mode_tag})"
        )
        c.create_text(
            w - 24,
            26,
            anchor="ne",
            text=audio_badge,
            fill=theme.ACCENT if cur.get("preview_path") and not self.audio.muted else theme.TEXT_MUTED,
            font=("Segoe UI Variable Text", 10, "bold"),
        )

    # ------------------------------------------------------------------ Interactions
    def _on_mouse_down(self, event) -> None:
        self._is_dragging = True
        self._drag_start_px = event.x
        self._drag_start_cam = self.target_x

    def _on_mouse_drag(self, event) -> None:
        if not self._is_dragging:
            return
        dx = event.x - self._drag_start_px
        max_x = max(0.0, float(len(self.nodes) - 1) * self.NODE_SPACING)
        self.target_x = max(0.0, min(max_x, self._drag_start_cam - dx * 1.15))

    def _on_mouse_up(self, event) -> None:
        if not self._is_dragging:
            return
        self._is_dragging = False
        self._node_settled_at = time.perf_counter()
        if abs(event.x - self._drag_start_px) < 6 and self.nodes:
            w = max(self.CANVAS_W, self.canvas.winfo_width())
            cx = w / 2.0
            clicked_world_x = self.camera_x + (event.x - cx)
            clicked_idx = max(0, min(len(self.nodes) - 1, int(round(clicked_world_x / self.NODE_SPACING))))
            self.target_x = clicked_idx * self.NODE_SPACING
        else:
            nearest = max(0, min(len(self.nodes) - 1, int(round(self.target_x / self.NODE_SPACING))))
            self.target_x = nearest * self.NODE_SPACING

    def _on_mouse_wheel(self, event) -> None:
        step = -1 if event.delta > 0 else 1
        self.step_node(step, wrap=False)

    def _on_scrubber_drag(self, value: float) -> None:
        self._node_settled_at = time.perf_counter()
        self.target_x = float(value) * self.NODE_SPACING

    def step_node(self, delta: int, wrap: bool = True) -> None:
        if not self.nodes:
            return
        n_total = len(self.nodes)
        cur_target_idx = int(round(self.target_x / self.NODE_SPACING))
        if wrap:
            next_idx = (cur_target_idx + delta) % n_total
        else:
            next_idx = max(0, min(n_total - 1, cur_target_idx + delta))
        self._node_settled_at = time.perf_counter()
        self._fade_triggered_for_node = False
        self.target_x = next_idx * self.NODE_SPACING

    def toggle_auto_advance(self) -> None:
        self._auto_advance_enabled = not self._auto_advance_enabled
        self._node_settled_at = time.perf_counter()
        if self._auto_advance_enabled:
            self.auto_btn.configure(text="Auto-Next: ON", fg_color=theme.ACCENT, text_color=theme.ACCENT_TEXT)
        else:
            self.auto_btn.configure(text="Auto-Next: OFF", fg_color=theme.SURFACE_ALT, text_color=theme.TEXT)

    def toggle_mute(self) -> None:
        self.audio.muted = not self.audio.muted
        if self.audio.muted:
            self.mute_btn.configure(text="Muted", fg_color=theme.SURFACE_ALT, text_color=theme.TEXT)
            self.audio.fade_out(400)
        else:
            self.mute_btn.configure(text="Sound ON", fg_color=theme.SURFACE_ALT, text_color=theme.TEXT)
            self._last_audio_idx = -1
            self._node_settled_at = time.perf_counter()

    def _replay_current_hook(self) -> None:
        if not self.nodes:
            return
        if self.audio.muted:
            self.toggle_mute()
        cur = self.nodes[self.active_idx]
        if cur.get("preview_path"):
            dur = self.audio.play_once(cur.get("preview_path"))
            self._node_track_duration = dur if dur > 0 else 14.0
            self._node_settled_at = time.perf_counter()
            self._fade_triggered_for_node = False

    def _on_volume_change(self, val: float) -> None:
        v = float(val) / 100.0
        self.audio.set_volume(v)
        self.vol_lbl.configure(text=f"{int(round(val))}%")
        if self.audio.muted and v > 0:
            self.toggle_mute()

    def _update_spotlight_footer(self) -> None:
        if not self.nodes:
            return
        cur = self.nodes[self.active_idx]
        top3 = (cur.get("top_3_songs") or [])[:2]
        parts = []
        for idx, s in enumerate(top3, start=1):
            sn = s.get("song_name", "-")
            if len(sn) > 22:
                sn = sn[:21] + "…"
            parts.append(f"#{idx} {sn} ({s.get('plays', 0)}x)")
        top_str = "   ·   ".join(parts)
        self.spotlight_lbl.configure(
            text=f"{cur['period']}   ·   {top_str}"
        )

    def _open_active_on_spotify(self) -> None:
        if not self.nodes:
            return
        cur = self.nodes[self.active_idx]
        open_in_spotify(
            cur.get("top_song", ""),
            cur.get("top_song_artist", ""),
            fallback_url=cur.get("spotify_url", ""),
        )

    def _send_active_era_to_playlist(self) -> None:
        if not self.nodes or self.on_create_playlist is None:
            return
        cur = self.nodes[self.active_idx]
        ch_num = cur.get("chapter_number", 1)
        matched = next((c for c in self.chapters if c.get("chapter_number") == ch_num), None)
        if matched:
            self.on_create_playlist(matched["title"], matched.get("playlist_tracks") or [])

    def stop_audio(self) -> None:
        self._is_tab_active = False
        self.audio.fade_out(600)

    def destroy(self) -> None:
        if self._after_id is not None:
            try:
                self.after_cancel(self._after_id)
            except Exception:
                pass
            self._after_id = None
        self.audio.fade_out(400)
        super().destroy()
