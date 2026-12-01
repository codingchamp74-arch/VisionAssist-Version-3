"""
src/ui/settings.py — Settings: behaviour, quick-action tiles, apps and data.

Every control applies immediately; nothing needs a "Save" button. Preview mode
is here too, because it is the safe way to try a new setup.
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
from src.ui.style import AMBER, CARD, CARD_HI, CORAL, CYAN, DIM, FIELD, INK, LIME, MID, VIOLET, font
from src.ui.widgets import Card, ScrollList, header, label

SHORTCUTS = (
    ("1 – 4", "Home · Bindings · Activity · Settings"),
    ("C · L · P", "Control · Launch · Pause"),
    ("N · B", "Next / previous profile"),
    ("S", "Start or stop the camera"),
    ("V", "Start or stop listening"),
    ("D", "Preview mode on / off"),
    ("Ctrl + ,", "Open Settings"),
    ("F1", "Guide"),
    ("Q", "Quit"),
)
APP_TYPES = {"App": "app", "Website": "website"}


class SettingsPage(ctk.CTkFrame):
    def __init__(self, master, app: Any) -> None:
        super().__init__(master, fg_color="transparent")
        self.app = app
        self._version = -1
        self._switches: dict[str, ctk.CTkSwitch] = {}
        self._quick_menus: list[ctk.CTkOptionMenu] = []
        self._gesture_labels = {"— none —": ""}
        self.columnconfigure(0, weight=5, uniform="settings")
        self.columnconfigure(1, weight=6, uniform="settings")
        self.rowconfigure(0, weight=1)

        left = ctk.CTkFrame(self, fg_color="transparent")
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 14))
        self._build_behaviour(left)
        self._build_data(left)
        self._build_shortcuts(left)

        right = ctk.CTkFrame(self, fg_color="transparent")
        right.grid(row=0, column=1, sticky="nsew")
        right.rowconfigure(1, weight=1)
        right.columnconfigure(0, weight=1)
        self._build_quick(right)
        self._build_apps(right)

    # ── left column ────────────────────────────────────────────────────
    def _build_behaviour(self, parent) -> None:
        card = Card(parent)
        card.pack(fill="x", pady=(0, 12))
        inner = ctk.CTkFrame(card, fg_color="transparent")
        inner.pack(fill="x", padx=18, pady=14)
        header(inner, "Behaviour", "Preview, profiles and window", color=VIOLET).pack(anchor="w", pady=(0, 8))
        self._switch(inner, "preview_mode", "Preview mode — simulate actions, send nothing (safe setup)", AMBER)
        self._switch(inner, "auto_profile_enabled", "Switch profile automatically per app", LIME)
        self._switch(inner, "camera_on_minimize", "Keep the camera running in the mini panel", LIME)
        self._switch(inner, "always_on_top", "Keep the window above other windows", CYAN)

    def _switch(self, parent, key: str, text: str, colour: str) -> None:
        switch = ctk.CTkSwitch(
            parent, text=text, font=font(11), progress_color=colour,
            command=lambda: self.app.set_setting(key, bool(self._switches[key].get())))
        switch.pack(anchor="w", pady=4)
        self._switches[key] = switch

    def _build_data(self, parent) -> None:
        card = Card(parent)
        card.pack(fill="x", pady=(0, 12))
        inner = ctk.CTkFrame(card, fg_color="transparent")
        inner.pack(fill="x", padx=18, pady=14)
        header(inner, "Data", "Backup, restore, reset").pack(anchor="w", pady=(0, 10))
        grid = ctk.CTkFrame(inner, fg_color="transparent")
        grid.pack(fill="x")
        grid.columnconfigure((0, 1), weight=1, uniform="data")
        buttons = [
            ("Open data folder", self.app.open_data_folder, CARD_HI),
            ("Export settings…", self.app.export_settings, CARD_HI),
            ("Import settings…", self.app.import_settings, CARD_HI),
            ("Reset to defaults", self.app.reset_settings, "#3a2228"),
        ]
        for index, (text, command, colour) in enumerate(buttons):
            ctk.CTkButton(grid, text=text, height=34, corner_radius=10, fg_color=colour,
                          hover_color="#243047", font=font(11), command=command).grid(
                row=index // 2, column=index % 2, sticky="ew", padx=4, pady=4)

    def _build_shortcuts(self, parent) -> None:
        card = Card(parent)
        card.pack(fill="both", expand=True)
        inner = ctk.CTkFrame(card, fg_color="transparent")
        inner.pack(fill="both", expand=True, padx=18, pady=14)
        header(inner, "Keyboard", "Shortcuts", color=CYAN).pack(anchor="w", pady=(0, 8))
        for keys, what in SHORTCUTS:
            row = ctk.CTkFrame(inner, fg_color="transparent")
            row.pack(fill="x", pady=1)
            label(row, keys, color=CYAN, size=10, bold=True, mono=True).pack(side="left", padx=(0, 12), ipadx=0)
            label(row, what, color=MID, size=10).pack(side="left")
        label(inner, "Shortcuts never fire while you type in a box.", color=DIM, size=9).pack(
            anchor="w", pady=(8, 0))

    # ── right column ───────────────────────────────────────────────────
    def _build_quick(self, parent) -> None:
        card = Card(parent)
        card.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        inner = ctk.CTkFrame(card, fg_color="transparent")
        inner.pack(fill="x", padx=18, pady=14)
        header(inner, "Home", "Quick action tiles", color=LIME).pack(anchor="w", pady=(0, 10))
        grid = ctk.CTkFrame(inner, fg_color="transparent")
        grid.pack(fill="x")
        grid.columnconfigure((0, 1, 2), weight=1, uniform="quick")
        for index in range(QUICK_SLOTS):
            row, col = divmod(index, 3)
            cell = ctk.CTkFrame(grid, fg_color="transparent")
            cell.grid(row=row, column=col, sticky="ew", padx=4, pady=3)
            label(cell, f"Tile {index + 1}", color=DIM, size=9, mono=True).pack(anchor="w")
            menu = ctk.CTkOptionMenu(
                cell, values=["— none —"], height=32, corner_radius=10, fg_color=FIELD,
                button_color=CARD_HI, button_hover_color="#2a3246", dropdown_fg_color=CARD_HI,
                font=font(10), dropdown_font=font(10),
                command=lambda text, i=index: self._set_quick(i, text))
            menu.pack(fill="x")
            self._quick_menus.append(menu)

    def _build_apps(self, parent) -> None:
        card = Card(parent)
        card.grid(row=1, column=0, sticky="nsew")
        card.rowconfigure(1, weight=1)
        card.columnconfigure(0, weight=1)
        head = ctk.CTkFrame(card, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew", padx=18, pady=(14, 8))
        header(head, "Apps & sites", "Opened by Launch mode and voice", color=VIOLET).pack(side="left")
        self.app_list = ScrollList(card, height=180)
        self.app_list.grid(row=1, column=0, sticky="nsew", padx=12)

        form = ctk.CTkFrame(card, fg_color=CARD_HI, corner_radius=14)
        form.grid(row=2, column=0, sticky="ew", padx=12, pady=12)
        form.columnconfigure(1, weight=1)
        label(form, "ADD AN APP OR WEBSITE", color=DIM, size=9, mono=True).grid(
            row=0, column=0, columnspan=4, sticky="w", padx=14, pady=(10, 6))
        self.app_name = ctk.CTkEntry(form, placeholder_text="Name, e.g. Notes", height=32, corner_radius=10,
                                     fg_color=FIELD, border_color=CARD, font=font(11))
        self.app_name.grid(row=1, column=0, columnspan=2, sticky="ew", padx=(14, 6), pady=4)
        self.app_type = ctk.CTkOptionMenu(form, values=list(APP_TYPES), width=110, height=32, corner_radius=10,
                                          fg_color=FIELD, button_color=CARD, dropdown_fg_color=CARD_HI,
                                          font=font(11), dropdown_font=font(11))
        self.app_type.grid(row=1, column=2, padx=6, pady=4)
        self.app_gesture = ctk.CTkOptionMenu(form, values=["— none —"], width=170, height=32, corner_radius=10,
                                             fg_color=FIELD, button_color=CARD, dropdown_fg_color=CARD_HI,
                                             font=font(11), dropdown_font=font(11))
        self.app_gesture.grid(row=1, column=3, padx=(6, 14), pady=4)
        self.app_path = ctk.CTkEntry(form, placeholder_text="notepad.exe, C:\\…\\app.exe or https://…",
                                     height=32, corner_radius=10, fg_color=FIELD, border_color=CARD, font=font(11))
        self.app_path.grid(row=2, column=0, columnspan=2, sticky="ew", padx=(14, 6), pady=4)
        ctk.CTkButton(form, text="Browse…", width=110, height=32, corner_radius=10, fg_color=CARD,
                      hover_color="#243047", font=font(11), command=self._browse).grid(
            row=2, column=2, padx=6, pady=4)
        ctk.CTkButton(form, text="Add", width=110, height=32, corner_radius=10, fg_color=LIME,
                      hover_color="#c9f5b0", text_color="#0d1a08", font=font(11, bold=True),
                      command=self._add_app).grid(row=2, column=3, padx=(6, 14), pady=4, sticky="e")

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
            label(self.app_list, "No apps yet. Add one below.", color=MID, size=11, wrap=520).pack(padx=12, pady=10)
        for app in apps:
            def build(row, app=app) -> None:
                row.columnconfigure(1, weight=1)
                label(row, app["name"], color=INK, size=11, bold=True).grid(row=0, column=0, padx=(12, 6), pady=8)
                detail = f"{'website' if app['type'] == 'website' else 'app'} · {app['path_or_url']}"
                label(row, detail, color=DIM, size=9).grid(row=0, column=1, sticky="w")
                gesture = app.get("launch_gesture")
                if gesture:
                    label(row, GESTURE_LABELS.get(gesture, gesture), color=VIOLET, size=9).grid(
                        row=0, column=2, padx=6)
                ctk.CTkButton(row, text="✕", width=28, height=28, corner_radius=8, fg_color="transparent",
                              hover_color="#3a2228", text_color=CORAL,
                              command=lambda n=app["name"]: self._remove_app(n)).grid(row=0, column=3, padx=8)
            self.app_list.add_row(build)


def open_folder(path: str) -> None:
    """Open a folder in the platform file manager (used by the Data card)."""
    if sys.platform.startswith("win"):
        os.startfile(path)  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.Popen(["open", path])
    else:
        subprocess.Popen(["xdg-open", path])
