"""
src/ui/style.py — VisionAssist v3 night-console theme.

Near-black surfaces, cyan primary accent, lime/amber/violet highlights that
match the gesture colours. One place for fonts and colour blending.
"""

from __future__ import annotations

FAMILY = "Segoe UI"
MONO = "Consolas"

BG = "#090b10"
SIDEBAR = "#0d1017"
CARD = "#131821"
CARD_HI = "#1a2030"
FIELD = "#0b0e14"
LINE = "#232a3a"

INK = "#e8ecf4"
MID = "#98a1b6"
DIM = "#687089"

CYAN = "#6ee7f9"
BLUE = "#7aa2f7"
LIME = "#b6f09c"
AMBER = "#f6b73c"
CORAL = "#ff8a5b"
VIOLET = "#c58af9"

SOURCE_COLORS = {"HAND": LIME, "FACE": VIOLET, "VOICE": AMBER, "MANUAL": CYAN}
FACE_COLORS = {
    "wink-left": CYAN,
    "wink-right": BLUE,
    "smile": LIME,
    "mouth-open": CORAL,
    "brow-raise": AMBER,
}


def font(size: int = 11, bold: bool = False, mono: bool = False) -> tuple:
    family = MONO if mono else FAMILY
    return (family, size, "bold") if bold else (family, size)


def mix(color: str, base: str, amount: float) -> str:
    """Blend ``color`` over ``base`` (0..1) → hex. Used for tinted pills."""
    a = _rgb(color)
    b = _rgb(base)
    t = max(0.0, min(1.0, amount))
    return "#{:02x}{:02x}{:02x}".format(*(round(x * t + y * (1 - t)) for x, y in zip(a, b)))


def _rgb(hex_color: str) -> tuple[int, int, int]:
    h = hex_color.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
