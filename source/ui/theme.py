"""Song Analyzer Theme — Soft Sage/Mint Green Editorial Light & Dark System."""

LIGHT_PALETTE = {
    "BG": "#F4F9F5",
    "SURFACE": "#E9F3EC",
    "SURFACE_ALT": "#DCECE1",
    "BORDER": "#C2DBC9",
    "TEXT": "#102116",
    "TEXT_MUTED": "#476250",
    "ACCENT": "#22A86B",
    "ACCENT_HOVER": "#1A8C58",
    "ACCENT_SECONDARY": "#102116",
    "ACCENT_TEXT": "#FFFFFF",
    "ERROR": "#DC2626",
    "WARNING": "#D97706",
    "SUCCESS": "#15803D",
}

DARK_PALETTE = {
    "BG": "#0E1511",
    "SURFACE": "#15201A",
    "SURFACE_ALT": "#1E2D24",
    "BORDER": "#2C4034",
    "TEXT": "#ECF6EF",
    "TEXT_MUTED": "#9AB5A4",
    "ACCENT": "#6EE7B7",
    "ACCENT_HOVER": "#34D399",
    "ACCENT_SECONDARY": "#ECF6EF",
    "ACCENT_TEXT": "#06291A",
    "ERROR": "#F87171",
    "WARNING": "#FBBF24",
    "SUCCESS": "#34D399",
}

CURRENT_MODE = "light"

BG = LIGHT_PALETTE["BG"]
SURFACE = LIGHT_PALETTE["SURFACE"]
SURFACE_ALT = LIGHT_PALETTE["SURFACE_ALT"]
BORDER = LIGHT_PALETTE["BORDER"]
TEXT = LIGHT_PALETTE["TEXT"]
TEXT_MUTED = LIGHT_PALETTE["TEXT_MUTED"]
ACCENT = LIGHT_PALETTE["ACCENT"]
ACCENT_HOVER = LIGHT_PALETTE["ACCENT_HOVER"]
ACCENT_SECONDARY = LIGHT_PALETTE["ACCENT_SECONDARY"]
ACCENT_TEXT = LIGHT_PALETTE["ACCENT_TEXT"]
ERROR = LIGHT_PALETTE["ERROR"]
WARNING = LIGHT_PALETTE["WARNING"]
SUCCESS = LIGHT_PALETTE["SUCCESS"]


def set_theme_mode(mode: str) -> str:
    global CURRENT_MODE, BG, SURFACE, SURFACE_ALT, BORDER, TEXT, TEXT_MUTED
    global ACCENT, ACCENT_HOVER, ACCENT_SECONDARY, ACCENT_TEXT, ERROR, WARNING, SUCCESS
    import customtkinter as ctk
    m = "dark" if str(mode).lower() == "dark" else "light"
    CURRENT_MODE = m
    pal = DARK_PALETTE if m == "dark" else LIGHT_PALETTE
    BG = pal["BG"]
    SURFACE = pal["SURFACE"]
    SURFACE_ALT = pal["SURFACE_ALT"]
    BORDER = pal["BORDER"]
    TEXT = pal["TEXT"]
    TEXT_MUTED = pal["TEXT_MUTED"]
    ACCENT = pal["ACCENT"]
    ACCENT_HOVER = pal["ACCENT_HOVER"]
    ACCENT_SECONDARY = pal["ACCENT_SECONDARY"]
    ACCENT_TEXT = pal["ACCENT_TEXT"]
    ERROR = pal["ERROR"]
    WARNING = pal["WARNING"]
    SUCCESS = pal["SUCCESS"]
    try:
        ctk.set_appearance_mode(m)
    except Exception:
        pass
    return m


def toggle_theme_mode() -> str:
    return set_theme_mode("dark" if CURRENT_MODE == "light" else "light")

# Categorical colors for charts (single crimson focal + clean neutral slate)
CATEGORICAL = ["#22A86B", "#102116", "#476250", "#6EE7B7", "#9AB5A4", "#C2DBC9"]

FONT_DISPLAY = "Segoe UI Variable Display"
FONT_FAMILY = "Segoe UI Variable Text"
FONT_MONO = "Consolas"
FONT_TITLE = (FONT_DISPLAY, 28, "bold")
FONT_HEADING = (FONT_DISPLAY, 17, "bold")
FONT_BODY = (FONT_FAMILY, 13)
FONT_SMALL = (FONT_FAMILY, 11)
FONT_STAT = (FONT_DISPLAY, 24, "bold")

PAD = 20
RADIUS = 10
WINDOW_SIZE = "1160x790"
MIN_SIZE = (1020, 700)
