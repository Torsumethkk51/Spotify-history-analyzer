"""Matplotlib figure builders for the Results screen.

Each function returns a ``matplotlib.figure.Figure`` (not pyplot) so figures are
independent, never leak into a global registry, and work without a display.
Missing data (None) and empty data ([]) both render a readable placeholder:
the text tells the user WHICH of the two it is.
"""
from __future__ import annotations

import sys

import matplotlib
from matplotlib.figure import Figure

from models.result_models import RankedItem, TrendPoint
from services.formatting import ms_to_hours
from ui import theme

# Configure matplotlib font family to support Japanese (Kanji/Kana), English, and Thai characters.
# Note: Matplotlib renders a string using the FIRST found font in font.sans-serif (no per-glyph fallback
# Unless a font has the glyphs). Placing 'Yu Gothic' / 'MS Gothic' first ensures Japanese Kanji/Kana
# and English characters render cleanly on Windows without tofu boxes, with _pick_label_font()
# selecting 'Leelawadee UI' when a label contains Thai characters.
_FONT_CANDIDATES = (
    ["Yu Gothic", "MS Gothic", "Microsoft YaHei", "Leelawadee UI", "Tahoma", "Segoe UI", "DejaVu Sans"]
    if sys.platform == "win32"
    else ["Hiragino Sans", "Noto Sans CJK JP", "Thonburi", "Noto Sans Thai", "DejaVu Sans"]
)
matplotlib.rcParams["font.sans-serif"] = _FONT_CANDIDATES
matplotlib.rcParams["axes.unicode_minus"] = False


def _has_thai(text: str) -> bool:
    return any("\u0e00" <= ch <= "\u0e7f" for ch in (text or ""))


def _apply_cjk_thai_ticklabels(ax) -> None:
    """Set per-tick fontfamily so Thai labels use Leelawadee UI and Japanese/English labels use Yu Gothic."""
    if sys.platform != "win32":
        return
    for lbl in list(ax.get_xticklabels()) + list(ax.get_yticklabels()):
        txt = lbl.get_text()
        lbl.set_fontfamily("Leelawadee UI" if _has_thai(txt) else "Yu Gothic")

FIG_SIZE = (6.4, 3.8)
DPI = 100
MAX_LABEL = 30


def _new_figure(size=FIG_SIZE) -> Figure:
    fig = Figure(figsize=size, dpi=DPI, facecolor=theme.SURFACE, layout="tight")
    return fig


def _style_axes(ax) -> None:
    ax.set_facecolor(theme.SURFACE)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(theme.BORDER)
    ax.tick_params(colors=theme.TEXT_MUTED, labelsize=9)
    ax.xaxis.label.set_color(theme.TEXT_MUTED)
    ax.yaxis.label.set_color(theme.TEXT_MUTED)
    ax.title.set_color(theme.TEXT)


def placeholder_figure(title: str, message: str, size=FIG_SIZE) -> Figure:
    fig = _new_figure(size)
    ax = fig.add_subplot(111)
    ax.set_facecolor(theme.SURFACE)
    ax.set_axis_off()
    ax.set_title(title, color=theme.TEXT, fontsize=12, fontweight="bold")
    ax.text(0.5, 0.5, message, ha="center", va="center", color=theme.TEXT_MUTED,
            fontsize=10, wrap=True, transform=ax.transAxes)
    return fig


def _no_data(title: str, data, unavailable_msg: str, empty_msg: str, size=FIG_SIZE) -> Figure | None:
    if data is None:
        return placeholder_figure(title, unavailable_msg, size)
    if len(data) == 0:
        return placeholder_figure(title, empty_msg, size)
    return None


def _shorten(text: str, limit: int = MAX_LABEL) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _metric(items: list[RankedItem]) -> tuple[list[float], str]:
    """Prefer hours played; fall back to play count; else None."""
    if all(i.ms_played is not None for i in items):
        return [ms_to_hours(i.ms_played) for i in items], "Listening time (hours)"
    if all(i.play_count is not None for i in items):
        return [float(i.play_count) for i in items], "Plays (count)"
    return [], ""


def ranked_bar_chart(items, title: str, limit: int, what: str = "data") -> Figure:
    fig = _no_data(title, items, f"{what} is not available in the analysis results.",
                   f"No {what.lower()} for the selected period.")
    if fig is not None:
        return fig
    shown = list(items)[:limit]
    values, xlabel = _metric(shown)
    if not values:
        return placeholder_figure(title, "The results contain no play counts or listening time\nfor this ranking.")

    fig = _new_figure()
    ax = fig.add_subplot(111)
    _style_axes(ax)
    labels = [_shorten(i.name + (f" – {i.subtitle}" if i.subtitle else "")) for i in shown]
    y = range(len(shown))
    bars = ax.barh(list(y), values, color=theme.ACCENT, height=0.65)
    ax.set_yticks(list(y))
    ax.set_yticklabels(labels, fontsize=9, color=theme.TEXT)
    _apply_cjk_thai_ticklabels(ax)
    ax.invert_yaxis()  # rank 1 on top
    ax.set_xlabel(xlabel)
    ax.set_title(title, fontsize=12, fontweight="bold")
    top = max(values) or 1
    for bar, v in zip(bars, values):
        ax.text(bar.get_width() + top * 0.01, bar.get_y() + bar.get_height() / 2,
                f"{v:,.1f}" if "hours" in xlabel else f"{v:,.0f}",
                va="center", color=theme.TEXT_MUTED, fontsize=8)
    ax.set_xlim(0, top * 1.15)
    return fig


def draft_paginated_bar_chart(
    rows: list[dict],
    title: str,
    label_fn,
    value_key: str = "hours_played",
    xlabel: str = "Listening Time (Hours)",
    start: int = 0,
    count: int = 10,
) -> Figure:
    """Horizontal bar chart supporting pagination (slice start:start+count) for Draft views."""
    if not rows:
        return placeholder_figure(title, "No data available for the selected period.")
    sliced = rows[start: start + count]
    if not sliced:
        return placeholder_figure(title, "No items on this page.")

    h = max(3.6, min(9.5, 1.4 + 0.32 * len(sliced)))
    fig = _new_figure(size=(6.6, h))
    ax = fig.add_subplot(111)
    _style_axes(ax)
    labels = [f"#{r.get('rank', start + idx + 1)}  {_shorten(str(label_fn(r)), 32)}" for idx, r in enumerate(sliced)]
    values = [float(r.get(value_key, 0.0)) for r in sliced]
    y = list(range(len(sliced)))
    bars = ax.barh(y, values, color=theme.ACCENT, height=0.65)
    ax.set_yticks(y)
    ax.set_yticklabels(labels, fontsize=9, color=theme.TEXT)
    _apply_cjk_thai_ticklabels(ax)
    ax.invert_yaxis()
    ax.set_xlabel(xlabel)
    ax.set_title(title, fontsize=11, fontweight="bold")
    top = max(values) if values and max(values) > 0 else 1.0
    for bar, v in zip(bars, values):
        ax.text(bar.get_width() + top * 0.015, bar.get_y() + bar.get_height() / 2,
                f"{v:,.2f} hrs", va="center", color=theme.TEXT_MUTED, fontsize=8)
    ax.set_xlim(0, top * 1.22)
    return fig


def draft_pie_chart(
    slices: list[dict],
    title: str,
    label_key: str = "label",
    pct_key: str = "percentage",
) -> Figure:
    """Pie / Donut chart for Device Summary and Time Summary (in %)."""
    active = [s for s in (slices or []) if float(s.get(pct_key, 0.0)) > 0]
    if not active:
        return placeholder_figure(title, "No distribution data for the selected period.")

    names = [str(s.get(label_key, "")) for s in active]
    vals = [float(s.get(pct_key, 0.0)) for s in active]

    fig = _new_figure(size=(6.6, 3.9))
    ax = fig.add_subplot(111)
    ax.set_facecolor(theme.SURFACE)
    colors = [theme.CATEGORICAL[i % len(theme.CATEGORICAL)] for i in range(len(vals))]
    wedges, _t, _autotexts = ax.pie(
        vals,
        colors=colors,
        startangle=90,
        counterclock=False,
        autopct=lambda p: f"{p:.1f}%" if p >= 3.0 else "",
        pctdistance=0.78,
        wedgeprops={"width": 0.42, "edgecolor": theme.SURFACE, "linewidth": 2},
        textprops={"color": theme.ACCENT_TEXT, "fontsize": 8, "fontweight": "bold"},
    )
    ax.set_title(title, color=theme.TEXT, fontsize=11, fontweight="bold")
    legend_labels = [f"{_shorten(n, 24)} ({v:.2f}%)" for n, v in zip(names, vals)]
    ax.legend(wedges, legend_labels, loc="center left", bbox_to_anchor=(0.98, 0.5),
              frameon=False, labelcolor=theme.TEXT, fontsize=8.5)
    return fig


def donut_chart(items, title: str, what: str = "Data", max_slices: int = 7) -> Figure:
    fig = _no_data(title, items, f"{what} is not available in the analysis results.",
                   f"No {what.lower()} for the selected period.")
    if fig is not None:
        return fig
    shown = list(items)
    values, _ = _metric(shown)
    if not values or sum(values) <= 0:
        return placeholder_figure(title, f"{what} has no values to chart.")

    pairs = sorted(zip([i.name for i in shown], values), key=lambda p: p[1], reverse=True)
    if len(pairs) > max_slices:
        rest = sum(v for _, v in pairs[max_slices - 1:])
        pairs = pairs[: max_slices - 1] + [("Other", rest)]
    names, vals = zip(*pairs)

    fig = _new_figure()
    ax = fig.add_subplot(111)
    ax.set_facecolor(theme.SURFACE)
    colors = [theme.CATEGORICAL[i % len(theme.CATEGORICAL)] for i in range(len(vals))]
    wedges, _t, autotexts = ax.pie(
        vals, colors=colors, startangle=90, counterclock=False, autopct="%1.0f%%", pctdistance=0.8,
        wedgeprops={"width": 0.4, "edgecolor": theme.SURFACE, "linewidth": 2},
        textprops={"color": theme.ACCENT_TEXT, "fontsize": 8},
    )
    ax.set_title(title, color=theme.TEXT, fontsize=12, fontweight="bold")
    ax.legend(wedges, [_shorten(n, 22) for n in names], loc="center left", bbox_to_anchor=(1.0, 0.5),
              frameon=False, labelcolor=theme.TEXT, fontsize=9)
    return fig


def trend_line_chart(points, title: str, what: str = "Listening trend") -> Figure:
    fig = _no_data(title, points, f"{what} is not available in the analysis results.",
                   f"No {what.lower()} for the selected period.")
    if fig is not None:
        return fig
    pts: list[TrendPoint] = list(points)
    fig = _new_figure()
    ax = fig.add_subplot(111)
    _style_axes(ax)
    xs = list(range(len(pts)))
    ys = [ms_to_hours(p.ms_played) for p in pts]
    ax.plot(xs, ys, color=theme.ACCENT, linewidth=2, marker="o", markersize=4)
    ax.fill_between(xs, ys, color=theme.ACCENT, alpha=0.12)
    step = max(1, len(pts) // 8)
    ax.set_xticks(xs[::step])
    ax.set_xticklabels([pts[i].period for i in xs[::step]], rotation=30, ha="right")
    ax.set_xlabel("Period")
    ax.set_ylabel("Listening time (hours)")
    ax.set_ylim(bottom=0)
    ax.set_title(title, fontsize=12, fontweight="bold")
    return fig


def hourly_bar_chart(values, title: str = "Activity by time of day") -> Figure:
    fig = _no_data(title, values, "Time-of-day data is not available in the analysis results.",
                   "No time-of-day data for the selected period.")
    if fig is not None:
        return fig
    fig = _new_figure()
    ax = fig.add_subplot(111)
    _style_axes(ax)
    hours = list(range(len(values)))
    ax.bar(hours, [ms_to_hours(v) for v in values], color=theme.ACCENT, width=0.75)
    ax.set_xticks(range(0, 24, 3))
    ax.set_xticklabels([f"{h:02d}:00" for h in range(0, 24, 3)])
    ax.set_xlabel("Hour of day (UTC unless the analysis states otherwise)")
    ax.set_ylabel("Listening time (hours)")
    ax.set_title(title, fontsize=12, fontweight="bold")
    return fig
