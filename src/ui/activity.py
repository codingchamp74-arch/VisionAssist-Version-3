"""
src/ui/activity.py — Activity: chronological timeline of executed desktop actions.

The list rebuilds only when an entry arrives or the filter changes.
"""

from __future__ import annotations

from typing import Any

import customtkinter as ctk

from src.ui.style import CARD, CARD_HI, CORAL, CYAN, DIM, INK, MID, SOURCE_COLORS, font, mix
from src.ui.widgets import Card, ScrollList, header, label, pill, put

FILTERS = {"All": None, "Hands": "HAND", "Face": "FACE", "Voice": "VOICE", "Buttons": "MANUAL"}
SHOWN = 150


class ActivityPage(ctk.CTkFrame):
    def __init__(self, master, app: Any) -> None:
        super().__init__(master, fg_color="transparent")
        self.app = app
        self._version = -1
        self._filter = "All"
        self._counts_key: tuple | None = None
        self.rowconfigure(1, weight=1)
        self.columnconfigure(0, weight=1)

        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        self.filter = ctk.CTkSegmentedButton(
            bar, values=list(FILTERS), command=self._set_filter, height=34, font=font(10, bold=True),
            selected_color=mix(CYAN, CARD_HI, 0.38), selected_hover_color=mix(CYAN, CARD_HI, 0.55),
            unselected_color=CARD_HI, unselected_hover_color="#243047", text_color=INK)
        self.filter.set("All")
        self.filter.pack(side="left")
        ctk.CTkButton(bar, text="Clear", width=78, height=34, corner_radius=9, fg_color=CARD,
                      hover_color="#3a2228", text_color=CORAL, font=font(10, bold=True),
                      command=self.app.clear_activity).pack(side="right")
        ctk.CTkButton(bar, text="Export CSV", width=106, height=34, corner_radius=9, fg_color=CARD_HI,
                      hover_color="#26334c", font=font(10, bold=True),
                      command=self.app.export_activity).pack(side="right", padx=8)
        self.counts = label(bar, "", color=DIM, size=9, mono=True)
        self.counts.pack(side="right", padx=12)

        card = Card(self)
        card.grid(row=1, column=0, sticky="nsew")
        head = ctk.CTkFrame(card, fg_color="transparent")
        head.pack(fill="x", padx=18, pady=(14, 8))
        header(head, "Action log", "Recent OS commands",
               subtitle="Every triggered hand, face, voice, or Quick Pad action appears here newest first.").pack(
            side="left")
        self.list = ScrollList(card, height=500)
        self.list.pack(fill="both", expand=True, padx=12, pady=(0, 12))

    def _set_filter(self, name: str) -> None:
        self._filter = name
        self._version = -1

    def update(self, snap: dict[str, Any]) -> None:
        counts = snap["counts"]
        counts_key = tuple(sorted(counts.items()))
        if counts_key != self._counts_key:
            self._counts_key = counts_key
            total = sum(counts.values())
            put(self.counts, text=f"{total} total · hands {counts.get('HAND', 0)} · face {counts.get('FACE', 0)}"
                                  f" · voice {counts.get('VOICE', 0)}")
        if snap["activity_version"] == self._version:
            return
        self._version = snap["activity_version"]
        self._render(snap["activity"])

    def _render(self, events) -> None:
        wanted = FILTERS[self._filter]
        entries = [e for e in reversed(events) if wanted is None or e["source"] == wanted][:SHOWN]
        self.list.clear()
        if not entries:
            label(self.list, "No actions recorded yet for this filter. Hold a gesture or say a command to begin.",
                  color=MID, size=11, wrap=560).pack(padx=16, pady=24)
            return
        for entry in entries:
            def build(row, entry=entry) -> None:
                row.columnconfigure(2, weight=1)
                colour = SOURCE_COLORS.get(entry["source"], MID)
                pill(row, entry["source"], colour, bg=CARD_HI).grid(row=0, column=0, padx=(12, 10), pady=9)
                label(row, entry["label"], color=INK, size=11, bold=True).grid(row=0, column=1, sticky="w")
                label(row, entry.get("detail") or "", color=DIM, size=10).grid(row=0, column=2, sticky="w", padx=12)
                label(row, entry["time"], color=DIM, size=9, mono=True).grid(row=0, column=3, padx=(4, 14))

            self.list.add_row(build)
