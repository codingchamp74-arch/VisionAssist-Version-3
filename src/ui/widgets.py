"""
src/ui/widgets.py — reusable building blocks for the VisionAssist desktop UI.

``put`` updates only CustomTkinter options whose values actually changed so the
30 Hz refresh loop stays near zero cost in steady state.
"""

from __future__ import annotations

import tkinter as tk
from typing import Any, Callable

import customtkinter as ctk

from src.ui.style import CARD, CARD_HI, CYAN, DIM, INK, LINE, MID, font, mix

_UNSET = object()


def put(widget: Any, **options: Any) -> None:
    """
    Configure only the options whose value changed since the last call.

    ``color`` is accepted as shorthand for ``text_color``.
    """
    if "color" in options:
        options["text_color"] = options.pop("color")
    cache = widget.__dict__.setdefault("_put_cache", {})
    changed = {key: value for key, value in options.items() if cache.get(key, _UNSET) != value}
    if changed:
        cache.update(changed)
        widget.configure(**changed)


class Card(ctk.CTkFrame):
    def __init__(self, master, *, fg: str = CARD, radius: int = 14, border: str = LINE, **kwargs) -> None:
        super().__init__(master, fg_color=fg, border_color=border, corner_radius=radius, border_width=1, **kwargs)


def label(master, text: str = "", *, color: str = MID, size: int = 10, mono: bool = False,
          bold: bool = False, wrap: int = 0, anchor: str = "w", justify: str = "left",
          **kwargs) -> ctk.CTkLabel:
    if wrap:
        kwargs["wraplength"] = wrap
    return ctk.CTkLabel(master, text=text, text_color=color, font=font(size, bold=bold, mono=mono),
                        anchor=anchor, justify=justify, **kwargs)


def header(master, eyebrow: str, title: str, color: str = CYAN, subtitle: str = "") -> ctk.CTkFrame:
    frame = ctk.CTkFrame(master, fg_color="transparent")
    if eyebrow:
        label(frame, eyebrow.upper(), color=color, size=8, bold=True, mono=True).pack(anchor="w")
    label(frame, title, color=INK, size=14, bold=True).pack(anchor="w", pady=(1, 0))
    if subtitle:
        label(frame, subtitle, color=DIM, size=10).pack(anchor="w", pady=(1, 0))
    return frame


def pill(master, text: str, color: str, bg: str = CARD) -> ctk.CTkLabel:
    return ctk.CTkLabel(master, text=f"  {text}  ", text_color=color, fg_color=mix(color, bg, 0.16),
                        corner_radius=8, height=22, font=font(9, bold=True, mono=True))


def divider(master, *, pady: int | tuple[int, int] = 8) -> ctk.CTkFrame:
    line = ctk.CTkFrame(master, fg_color=LINE, height=1, corner_radius=0)
    line.pack(fill="x", pady=pady)
    return line


def _rounded(canvas: tk.Canvas, x1: float, y1: float, x2: float, y2: float, r: float, **kwargs) -> None:
    r = max(1, min(r, (x2 - x1) / 2, (y2 - y1) / 2))
    points = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2,
              x2 - r, y2, x1 + r, y2, x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]
    canvas.create_polygon(points, smooth=True, **kwargs)


class Meter(tk.Canvas):
    """Horizontal level bar with an optional white trigger tick."""

    def __init__(self, master, *, height: int = 8, bg: str = CARD) -> None:
        super().__init__(master, height=height, bg=bg, highlightthickness=0, bd=0)
        self._state: tuple[float, str, float | None] = (0.0, CYAN, None)
        self._key: tuple | None = None
        self.bind("<Configure>", lambda _e: self._draw())

    def set(self, value: float, *, color: str = CYAN, threshold: float | None = None) -> None:
        value = max(0.0, min(1.0, float(value)))
        key = (round(value, 3), color, None if threshold is None else round(threshold, 3))
        if key == self._key:
            return
        self._key = key
        self._state = (value, color, threshold)
        self._draw()

    def _draw(self) -> None:
        value, color, threshold = self._state
        self.delete("all")
        w = max(1, self.winfo_width())
        h = max(1, self.winfo_height())
        radius = h / 2
        _rounded(self, 0, 0, w, h, radius, fill=LINE)
        if value > 0:
            _rounded(self, 0, 0, max(h, w * value), h, radius, fill=color)
        if threshold is not None:
            x = int(w * max(0.0, min(1.0, threshold)))
            self.create_line(x, 0, x, h, fill=INK, width=2)


class ScrollList(ctk.CTkScrollableFrame):
    def __init__(self, master, *, height: int = 200, fg: str = CARD, **kwargs) -> None:
        kwargs.setdefault("corner_radius", 12)
        super().__init__(master, height=height, fg_color=fg, **kwargs)

    def clear(self) -> None:
        for child in self.winfo_children():
            child.destroy()

    def add_row(self, build: Callable[[ctk.CTkFrame], None], *, color: str = CARD_HI) -> ctk.CTkFrame:
        row = ctk.CTkFrame(self, fg_color=color, corner_radius=10)
        row.pack(fill="x", padx=2, pady=3)
        build(row)
        return row
