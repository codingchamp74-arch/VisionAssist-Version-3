"""
src/ui/settings.py — Settings: organized into General, Apps & Sites, and Quick Pad.

Changes apply and save immediately — no manual Save button needed.
"""

from __future__ import annotations

import os
import subprocess
import sys
from tkinter import filedialog
from typing import Any

import customtkinter as ctk

from src import action_catalog
from src.app_config import GESTURE_LABELS, QUICK_SLOTS
from src.ui.style import (
    AMBER, CARD, CARD_HI, CORAL, CYAN, DIM, FIELD, INK, LIME, LIME_HOVER,
    LINE, MID, VIOLET, font, mix,
)
from src.ui.widgets import Card, ScrollList, header, label

TABS = ("General", "Apps & Sites", "Quick Pad")

SHORTCUTS = (
    ("1 – 4", "Switch screen (Workspace · Controls · Activity · Settings)"),
    ("S", "Start or stop the webcam"),
    ("V", "Start or stop offline voice listening"),
    ("P", "Pause / resume all hands-free triggers"),
    ("D", "Toggle Safe Preview mode (test without OS keys)"),
    ("N / B", "Next / previous workflow profile"),
    ("C / L", "Control mode / App Launcher mode"),
    ("Ctrl + ,", "Open Settings"),
    ("F1", "Quick guide"),
    ("Q", "Quit VisionAssist"),
)
APP_TYPES = {"App": "app", "Website": "website"}


class SettingsPage(ctk.CTkFrame):
    def __init__(self, master, app: Any) -> None:
        super().__init__(master, fg_color="transparent")
        self.app = app
        self._version = -1
        self._tab = "General"
        self._switches: dict[str, ctk.CTkSwitch] = {}
        self._quick_menus: list[ctk.CTkOptionMenu] = []
        self._gesture_labels = {"— none —": ""}
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)

        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        self.tabs = ctk.CTkSegmentedButton(
            bar, values=list(TABS), command=self.show_tab, height=34, font=font(11, bold=True),
            selected_color=mix(CYAN, CARD_HI, 0.38), selected_hover_color=mix(CYAN, CARD_HI, 0.55),
            unselected_color=CARD_HI, unselected_hover_color="#243047", text_color=INK)
        self.tabs.pack(side="left")
        label(bar, "Changes save automatically", color=DIM, size=9).pack(side="right")

        self.body = ctk.CTkFrame(self, fg_color="transparent")
        self.body.grid(row=1, column=0, sticky="nsew")
        self.body.columnconfigure(0, weight=1)
        self.body.rowconfigure(0, weight=1)

        self._frames = {
            "General": self._build_general(),
            "Apps & Sites": self._build_apps(),
            "Quick Pad": self._build_quick(),
        }
        for frame in self._frames.values():
            frame.grid(row=0, column=0, sticky="nsew")
        self.show_tab("General")

    def show_tab(self, name: str) -> None:
        self._tab = name
        self._frames[name].tkraise()
        if self.tabs.get() != name:
            self.tabs.set(name)

    # ── General tab ────────────────────────────────────────────────────
    def _build_general(self) -> ctk.CTkFrame:
        frame = ctk.CTkFrame(self.body, fg_color="transparent")
        frame.columnconfigure(0, weight=6, uniform="gen")
        frame.columnconfigure(1, weight=5, uniform="gen")
        frame.rowconfigure(0, weight=1)

        left = ctk.CTkFrame(frame, fg_color="transparent")
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 12))

        beh = Card(left)
        beh.pack(fill="x", pady=(0, 12))
        inner = ctk.CTkFrame(beh, fg_color="transparent")
        inner.pack(fill="x", padx=18, pady=16)
        header(inner, "Behaviour", "Safety, workflows & window", color=VIOLET,
               subtitle="Control when VisionAssist sends real OS shortcuts.").pack(anchor="w", pady=(0, 12))
        self._switch(inner, "preview_mode",
                     "Safe Preview mode — simulate actions, send no OS keys", AMBER)
        self._switch(inner, "auto_profile_enabled",
                     "Auto-switch workflow when active app changes (Spotify, PowerPoint, etc.)", LIME)
        self._switch(inner, "camera_on_minimize",
                     "Keep camera active in mini overlay when minimized", LIME)
        self._switch(inner, "always_on_top",
                     "Keep main window above other windows", CYAN)

        data = Card(left)
        data.pack(fill="x")
        dinner = ctk.CTkFrame(data, fg_color="transparent")
        dinner.pack(fill="x", padx=18, pady=16)
        header(dinner, "Backup & reset", "Configuration file", color=CYAN,
               subtitle="All preferences live locally in data/visionassist_config.json.").pack(
            anchor="w", pady=(0, 12))
        grid = ctk.CTkFrame(dinner, fg_color="transparent")
        grid.pack(fill="x")
        grid.columnconfigure((0, 1), weight=1, uniform="data")
        buttons = [
            ("Open data folder", self.app.open_data_folder, CARD_HI, "#26334c"),
            ("Export settings…", self.app.export_settings, CARD_HI, "#26334c"),
            ("Import settings…", self.app.import_settings, CARD_HI, "#26334c"),
            ("Reset to defaults", self.app.reset_settings, "#3a2228", "#4d2b34"),
        ]
        for index, (text, command, colour, hover) in enumerate(buttons):
            ctk.CTkButton(grid, text=text, height=36, corner_radius=9, fg_color=colour,
                          hover_color=hover, font=font(10, bold=True), command=command).grid(
                row=index // 2, column=index % 2, sticky="ew", padx=4, pady=4)

        right = Card(frame)
        right.grid(row=0, column=1, sticky="nsew")
        rinner = ctk.CTkFrame(right, fg_color="transparent")
        rinner.pack(fill="both", expand=True, padx=18, pady=16)
        header(rinner, "Reference", "Keyboard shortcuts", color=CYAN,
               subtitle="Shortcuts never fire while typing in an input box.").pack(anchor="w", pady=(0, 12))
        for keys, what in SHORTCUTS:
            row = ctk.CTkFrame(rinner, fg_color=CARD_HI, corner_radius=8)
            row.pack(fill="x", pady=3)
            label(row, keys, color=CYAN, size=10, bold=True, mono=True, width=82).pack(
                side="left", padx=(12, 8), pady=7)
            label(row, what, color=MID, size=10).pack(side="left", pady=7)
        label(rinner, "Privacy: webcam frames, hand/face landmarks, and Vosk speech recognition run 100% locally. "
                      "No camera video or voice audio is uploaded.",
              color=DIM, size=9, wrap=410).pack(anchor="w", side="bottom", pady=(12, 0))
        return frame

    def _switch(self, parent, key: str, text: str, colour: str) -> None:
        switch = ctk.CTkSwitch(
            parent, text=text, font=font(11), progress_color=colour,
            command=lambda: self.app.set_setting(key, bool(self._switches[key].get())))
        switch.pack(anchor="w", pady=6)
        self._switches[key] = switch

    # ── Apps & Sites tab ───────────────────────────────────────────────
    def _build_apps(self) -> ctk.CTkFrame:
        frame = Card(self.body)
        frame.rowconfigure(1, weight=1)
        frame.columnconfigure(0, weight=1)

        head = ctk.CTkFrame(frame, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew", padx=18, pady=(16, 10))
        header(head, "Allow-listed launcher", "Registered apps & websites", color=VIOLET,
               subtitle="Opened by Apps (Launch) mode and automatic voice phrases — e.g. add “Chrome” to say “open chrome”.").pack(
            side="left")

        self.app_list = ScrollList(frame, height=280)
        self.app_list.grid(row=1, column=0, sticky="nsew", padx=14)

        form = ctk.CTkFrame(frame, fg_color=CARD_HI, corner_radius=12)
        form.grid(row=2, column=0, sticky="ew", padx=14, pady=14)
        form.columnconfigure(1, weight=1)
        label(form, "ADD AN APP OR WEBSITE", color=DIM, size=8, bold=True, mono=True).grid(
            row=0, column=0, columnspan=4, sticky="w", padx=14, pady=(10, 6))
        self.app_name = ctk.CTkEntry(form, placeholder_text="Display name (e.g. Chrome, Notes, Spotify)",
                                     height=34, corner_radius=8, fg_color=FIELD, border_color=LINE, font=font(11))
        self.app_name.grid(row=1, column=0, columnspan=2, sticky="ew", padx=(14, 6), pady=4)
        self.app_type = ctk.CTkOptionMenu(form, values=list(APP_TYPES), width=120, height=34, corner_radius=8,
                                          fg_color=FIELD, button_color=CARD, dropdown_fg_color=CARD_HI,
                                          font=font(10), dropdown_font=font(10))
        self.app_type.grid(row=1, column=2, padx=6, pady=4)
        self.app_gesture = ctk.CTkOptionMenu(form, values=["— none —"], width=180, height=34, corner_radius=8,
                                             fg_color=FIELD, button_color=CARD, dropdown_fg_color=CARD_HI,
                                             font=font(10), dropdown_font=font(10))
        self.app_gesture.grid(row=1, column=3, padx=(6, 14), pady=4)
        self.app_path = ctk.CTkEntry(form, placeholder_text="chrome.exe, C:\\Program Files\\…\\app.exe, or https://…",
                                     height=34, corner_radius=8, fg_color=FIELD, border_color=LINE, font=font(11))
        self.app_path.grid(row=2, column=0, columnspan=2, sticky="ew", padx=(14, 6), pady=(4, 12))
        ctk.CTkButton(form, text="Browse…", width=120, height=34, corner_radius=8, fg_color=CARD,
                      hover_color="#26334c", font=font(10, bold=True), command=self._browse).grid(
            row=2, column=2, padx=6, pady=(4, 12))
        ctk.CTkButton(form, text="Add entry", width=180, height=34, corner_radius=8, fg_color=LIME,
                      hover_color=LIME_HOVER, text_color="#071a0e", font=font(10, bold=True),
                      command=self._add_app).grid(row=2, column=3, padx=(6, 14), pady=(4, 12), sticky="e")
        return frame

    # ── Quick Pad tab ──────────────────────────────────────────────────
    def _build_quick(self) -> ctk.CTkFrame:
        card = Card(self.body)
        inner = ctk.CTkFrame(card, fg_color="transparent")
        inner.pack(fill="both", expand=True, padx=20, pady=18)
        header(inner, "Optional mouse controls", "Quick Pad tiles (Workspace → Quick Pad)", color=LIME,
               subtitle="Assign 9 one-click buttons for testing actions directly without gesturing.").pack(
            anchor="w", pady=(0, 16))
        grid = ctk.CTkFrame(inner, fg_color="transparent")
        grid.pack(fill="x")
        grid.columnconfigure((0, 1, 2), weight=1, uniform="quick")
        for index in range(QUICK_SLOTS):
            row, col = divmod(index, 3)
            tile = ctk.CTkFrame(grid, fg_color=CARD_HI, corner_radius=12)
            tile.grid(row=row, column=col, sticky="ew", padx=6, pady=6)
            label(tile, f"TILE {index + 1}", color=DIM, size=8, bold=True, mono=True).pack(
                anchor="w", padx=12, pady=(10, 4))
            menu = ctk.CTkOptionMenu(
                tile, values=["— none —"], height=34, corner_radius=8, fg_color=FIELD,
                button_color=CARD, button_hover_color="#2a354d", dropdown_fg_color=CARD_HI,
                font=font(10), dropdown_font=font(10),
                command=lambda text, i=index: self._set_quick(i, text))
            menu.pack(fill="x", padx=12, pady=(0, 12))
            self._quick_menus.append(menu)
        return card

    # ── callbacks ──────────────────────────────────────────────────────
    def _set_quick(self, index: int, text: str) -> None:
        self.app.set_quick_action(index, action_catalog.action_for(text, self.app.cfg))

    def _browse(self) -> None:
        path = filedialog.askopenfilename(parent=self, title="Choose an application",
                                          filetypes=[("Programs", "*.exe"), ("All files", "*.*")])
        if path:
            self.app_path.delete(0, "end")
            self.app_path.insert(0, path)
            self.app_type.set("App")
            if not self.app_name.get().strip():
                self.app_name.insert(0, os.path.splitext(os.path.basename(path))[0].title())

    def _add_app(self) -> None:
        name = self.app_name.get().strip()
        path = self.app_path.get().strip()
        kind = APP_TYPES.get(self.app_type.get(), "app")
        gesture = self._gesture_labels.get(self.app_gesture.get(), "") or None
        if self.app.add_app(name, kind, path, gesture):
            self.app_name.delete(0, "end")
            self.app_path.delete(0, "end")

    def _remove_app(self, name: str) -> None:
        self.app.remove_app(name)

    # ── sync from config ───────────────────────────────────────────────
    def update(self, snap: dict[str, Any]) -> None:
        if snap["cfg_version"] != self._version:
            self._version = snap["cfg_version"]
            self.sync(snap["cfg"])

    def sync(self, cfg: dict[str, Any]) -> None:
        settings = cfg.get("settings", {})
        for key, switch in self._switches.items():
            switch.select() if settings.get(key) else switch.deselect()

        labels = [label_ for label_, _ in action_catalog.choices(cfg, allow_none=True)]
        actions = settings.get("quick_actions", [])
        for index, menu in enumerate(self._quick_menus):
            menu.configure(values=labels)
            action = actions[index] if index < len(actions) else ""
            menu.set(action_catalog.label_for(action, cfg) if action else labels[0])

        self._gesture_labels = {"— none —": "", **{text: key for key, text in GESTURE_LABELS.items()}}
        self.app_gesture.configure(values=list(self._gesture_labels))

        self.app_list.clear()
        apps = cfg.get("registered_apps", [])
        if not apps:
            label(self.app_list, "No apps registered yet. Add one below (for example, Chrome or Spotify).",
                  color=MID, size=11, wrap=560).pack(padx=14, pady=14)
        for app in apps:
            def build(row, app=app) -> None:
                row.columnconfigure(1, weight=1)
                label(row, app["name"], color=INK, size=11, bold=True, width=130).grid(
                    row=0, column=0, padx=(14, 8), pady=10)
                voice_hint = f"voice: “open {app['name'].lower()}”"
                detail = f"{'website' if app['type'] == 'website' else 'app'} · {app['path_or_url']}  ({voice_hint})"
                label(row, detail, color=DIM, size=9).grid(row=0, column=1, sticky="w")
                gesture = app.get("launch_gesture")
                if gesture:
                    label(row, GESTURE_LABELS.get(gesture, gesture), color=VIOLET, size=9, bold=True).grid(
                        row=0, column=2, padx=10)
                ctk.CTkButton(row, text="✕", width=28, height=28, corner_radius=7, fg_color="transparent",
                              hover_color="#3a2228", text_color=CORAL,
                              command=lambda n=app["name"]: self._remove_app(n)).grid(row=0, column=3, padx=10)

            self.app_list.add_row(build)


def open_folder(path: str) -> None:
    """Open a folder in the platform file manager (used by the Backup card)."""
    if sys.platform.startswith("win"):
        os.startfile(path)  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.Popen(["open", path])
    else:
        subprocess.Popen(["xdg-open", path])
