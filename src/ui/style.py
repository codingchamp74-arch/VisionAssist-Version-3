"""
src/ui/style.py — VisionAssist v3 calm workstation palette.

Layered slate-obsidian surfaces with hairline borders and purposeful accents:
  CYAN   primary interactive & workspace focus
  LIME   active / calibrated / live indicators
  AMBER  voice listening & safe preview warnings
  CORAL  stop / destructive / error indicators
  VIOLET facial-expression indicators
"""

from __future__ import annotations

FAMILY = "Segoe UI"
MONO = "Consolas"

BG = "#0b0e15"
SIDEBAR = "#0f1420"
CARD = "#141a27"
CARD_HI = "#1b2334"
FIELD = "#0d111a"
LINE = "#252f44"
LINE_SOFT = "#1d2536"

INK = "#edf2fa"
MID = "#9aa7bf"
DIM = "#697791"

CYAN = "#38bdf8"
CYAN_HOVER = "#7dd3fc"
BLUE = "#60a5fa"
LIME = "#4ade80"
LIME_HOVER = "#86efac"
AMBER = "#fbbf24"
AMBER_HOVER = "#fcd34d"
CORAL = "#fb7185"
CORAL_HOVER = "#fda4af"
VIOLET = "#a78bfa"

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
    """Blend ``color`` over ``base`` (0..1) → hex. Used for soft tinted badges."""
    a = _rgb(color)
    b = _rgb(base)
    t = max(0.0, min(1.0, amount))
    return "#{:02x}{:02x}{:02x}".format(*(round(x * t + y * (1 - t)) for x, y in zip(a, b)))


def _rgb(hex_color: str) -> tuple[int, int, int]:
    h = hex_color.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
