"""
src/ui/home.py — the Home screen: camera, voice, last action and quick actions.

Everything a user needs day to day lives here. Widgets update only when their
value changes (see widgets.put), so a steady 30 Hz refresh costs very little.
"""

from __future__ import annotations

from typing import Any

import customtkinter as ctk

from src import action_catalog
from src.ui.camera_preview import CameraPreview
from src.ui.style import AMBER, CARD_HI, CORAL, CYAN, DIM, FIELD, INK, LIME, MID, VIOLET, font, mix
from src.ui.widgets import Card, Meter, Ring, header, label, pill, put

IDLE_PREVIEW = "Camera is off.\nPress Start camera or press S."


class HomePage(ctk.CTkFrame):
    def __init__(self, master, app: Any) -> None:
        super().__init__(master, fg_color="transparent")
        self.app = app
        self._profiles: tuple[str, ...] = ()
        self._quick_version = -1
        self._heard_id: int | None = None
        self._idle_text: str | None = None
        self._banner_on = False
        self.columnconfigure(0, weight=7, uniform="home")
        self.columnconfigure(1, weight=5, uniform="home")
        self.rowconfigure(0, weight=1)
        self._build_camera()
        self._build_side()

    # ── layout ─────────────────────────────────────────────────────────
    def _build_camera(self) -> None:
        card = Card(self)
        card.grid(row=0, column=0, sticky="nsew", padx=(0, 14))
        card.columnconfigure(0, weight=1)
        card.rowconfigure(1, weight=1)

        top = ctk.CTkFrame(card, fg_color="transparent")
        top.grid(row=0, column=0, sticky="ew", padx=18, pady=(14, 8))
        header(top, "Camera", "Live view").pack(side="left")
        self.vision_line = label(top, "", mono=True, size=9)
        self.vision_line.pack(side="right")

        self.preview = CameraPreview(card, placeholder=IDLE_PREVIEW)
        self.preview.grid(row=1, column=0, sticky="nsew", padx=14)

        bar = ctk.CTkFrame(card, fg_color="transparent")
        bar.grid(row=2, column=0, sticky="ew", padx=18, pady=14)
        self.camera_btn = ctk.CTkButton(
            bar, text="Start camera", width=150, height=38, corner_radius=12, font=font(12, bold=True),
            fg_color=CYAN, hover_color="#8cf0ff", text_color="#06121a", command=self.app.toggle_camera)
        self.camera_btn.pack(side="left")
        self.mode_seg = ctk.CTkSegmentedButton(
            bar, values=["CONTROL", "LAUNCH", "PAUSED"], command=self.app.set_mode, height=36,
            font=font(10, bold=True), selected_color=mix(LIME, CARD_HI, 0.42),
            selected_hover_color=mix(LIME, CARD_HI, 0.6), unselected_color=CARD_HI,
            unselected_hover_color="#242b3d")
        self.mode_seg.pack(side="left", fill="x", expand=True, padx=12)
        self.profile_menu = ctk.CTkOptionMenu(
            bar, values=["media"], width=150, height=36, corner_radius=10, fg_color=FIELD,
            button_color=CARD_HI, button_hover_color="#2a3246", dropdown_fg_color=CARD_HI,
            font=font(11), dropdown_font=font(11), command=self.app.set_profile)
        self.profile_menu.pack(side="right")

    def _build_side(self) -> None:
        side = ctk.CTkFrame(self, fg_color="transparent")
        side.grid(row=0, column=1, sticky="nsew")
        side.columnconfigure(0, weight=1)
        side.rowconfigure(2, weight=1)

        # Voice
        listen = Card(side)
        listen.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        inner = ctk.CTkFrame(listen, fg_color="transparent")
        inner.pack(fill="x", padx=18, pady=16)
        top = ctk.CTkFrame(inner, fg_color="transparent")
        top.pack(fill="x")
        header(top, "Voice", "Listen", color=AMBER).pack(side="left")
        self.listen_pill = pill(top, "OFF", DIM)
        self.listen_pill.pack(side="right")
        self.listen_btn = ctk.CTkButton(
            inner, text="Start listening", height=44, corner_radius=14, font=font(13, bold=True),
            fg_color=AMBER, hover_color="#ffc85c", text_color="#1a1206", command=self.app.toggle_listen)
        self.listen_btn.pack(fill="x", pady=(12, 10))
        self.meter = Meter(inner, height=10)
        self.meter.pack(fill="x")
        self.caption = label(inner, "Turn on listening, then say a command.", color=DIM, size=15,
                             bold=True, wrap=400)
        self.caption.pack(fill="x", pady=(12, 4))
        self.heard = label(inner, "", color=MID, size=10, wrap=400)
        self.heard.pack(anchor="w")

        # Last action
        last = Card(side)
        last.grid(row=1, column=0, sticky="ew", pady=(0, 12))
        inner2 = ctk.CTkFrame(last, fg_color="transparent")
        inner2.pack(fill="x", padx=18, pady=16)
        inner2.columnconfigure(0, weight=1)
        label(inner2, "LAST ACTION", color=DIM, size=9, mono=True).grid(row=0, column=0, sticky="w")
        self.last_name = label(inner2, "Nothing yet", color=INK, size=18, bold=True, wrap=290)
        self.last_name.grid(row=1, column=0, sticky="w", pady=(4, 0))
        self.last_meta = label(inner2, "Hold a gesture, make an expression or say a command.",
                               color=MID, size=10, wrap=290)
        self.last_meta.grid(row=2, column=0, sticky="w", pady=(2, 0))
        self.ring = Ring(inner2, size=84)
        self.ring.grid(row=0, column=1, rowspan=3, padx=(12, 0))

        # Quick actions
        quick = Card(side)
        quick.grid(row=2, column=0, sticky="nsew")
        body = ctk.CTkFrame(quick, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=18, pady=16)
        top3 = ctk.CTkFrame(body, fg_color="transparent")
        top3.pack(fill="x")
        header(top3, "Quick actions", "One click, no gesture", color=LIME).pack(side="left")
        label(top3, "edit in Settings", color=DIM, size=9).pack(side="right")
        grid = ctk.CTkFrame(body, fg_color="transparent")
        grid.pack(fill="both", expand=True, pady=(12, 0))
        self.quick_buttons: list[ctk.CTkButton] = []
        for index in range(9):
            row, col = divmod(index, 3)
            button = ctk.CTkButton(
                grid, text="", height=50, corner_radius=12, fg_color=CARD_HI, hover_color="#243047",
                text_color=INK, font=font(10, bold=True), command=lambda i=index: self.app.trigger_quick(i))
            button.grid(row=row, column=col, sticky="nsew", padx=4, pady=4)
            self.quick_buttons.append(button)
        for col in range(3):
            grid.columnconfigure(col, weight=1, uniform="quick")
        for row in range(3):
            grid.rowconfigure(row, weight=1, uniform="quick")
        self.banner = label(body, "Preview mode is on — actions are simulated, nothing is sent.",
                            color=AMBER, size=10, wrap=380)

    # ── refresh (called ~30 times a second, changes only) ─────────────
    def update(self, snap: dict[str, Any]) -> None:
        vision = snap["vision"]
        running = vision["running"]

        put(self.camera_btn, text="Stop camera" if running else "Start camera",
            fg_color=CORAL if running else CYAN, hover_color="#ffa27f" if running else "#8cf0ff")
        if self.mode_seg.get() != snap["mode"]:
            self.mode_seg.set(snap["mode"])
        profiles = tuple(snap["profiles"])
        if profiles != self._profiles:
            self._profiles = profiles
            self.profile_menu.configure(values=list(profiles))
        if self.profile_menu.get() != snap["profile"]:
            self.profile_menu.set(snap["profile"])

        if running:
            hand = vision["hand_gesture"].replace("_", " ").lower() if vision["hand_seen"] else "—"
            face = (vision["face_expression"] or "—") if vision["face_seen"] else "—"
            line = f"{vision['fps']:.0f} fps · {vision['infer_ms']:.0f} ms · hand {hand} · face {face}"
        else:
            line = vision["status"]
        put(self.vision_line, text=line, color=LIME if running else DIM)

        if snap["frame"] is not None:
            self.preview.show_frame(snap["frame"])
        elif not running:
            idle = IDLE_PREVIEW if vision["status"] == "Camera is off" else vision["status"]
            if idle != self._idle_text:
                self._idle_text = idle
                self.preview.show_idle(idle)
        if running:
            self._idle_text = None

        self._update_voice(snap)
        self._update_last(snap, vision)

        if snap["cfg_version"] != self._quick_version:
            self._sync_quick(snap)
        if snap["preview"] != self._banner_on:
            self._banner_on = snap["preview"]
            if self._banner_on:
                self.banner.pack(anchor="w", pady=(10, 0))
            else:
                self.banner.pack_forget()

    def _update_voice(self, snap: dict[str, Any]) -> None:
        listening = snap["listening"]
        put(self.listen_btn, text="Stop listening" if listening else "Start listening",
            fg_color=LIME if listening else AMBER, hover_color="#c9f5b0" if listening else "#ffc85c")
        put(self.listen_pill, text="  LIVE  " if listening else "  OFF  ", text_color=LIME if listening else DIM)
        self.meter.set(snap["level"], color=LIME if listening else DIM)

        if snap["caption"]:
            put(self.caption, text=f"“{snap['caption']}”", color=INK)
        elif listening:
            put(self.caption, text="Listening… say a command", color=LIME)
        else:
            put(self.caption, text="Turn on listening, then say a command.", color=DIM)

        heard = snap["heard"]
        if heard and heard["id"] != self._heard_id:
            self._heard_id = heard["id"]
            self._render_heard(heard)

    def _render_heard(self, heard: dict[str, Any]) -> None:
        if heard["outcome"] == "command":
            suffix = " · test" if heard.get("test") else (" · preview" if heard.get("preview") else "")
            text, colour = f"→ {heard['label']}{suffix}", AMBER if suffix else LIME
        elif heard["outcome"] == "wake":
            text, colour = "Say “Vision” first", VIOLET
        else:
            text, colour = "No matching command", CORAL
        put(self.heard, text=f"Heard “{heard['text']}” — {text}", color=colour)

    def _update_last(self, snap: dict[str, Any], vision: dict[str, Any]) -> None:
        put(self.last_name, text=snap["last_action"] or "Nothing yet")
        put(self.last_meta, text=snap["last_meta"] or "Hold a gesture, make an expression or say a command.")
        hand, face = vision["hand_progress"], vision["face_progress"]
        if face > hand:
            progress, colour = face, VIOLET
        else:
            progress, colour = hand, CYAN
        self.ring.set(progress, colour, f"{int(progress * 100)}%" if progress > 0 else "")

    def _sync_quick(self, snap: dict[str, Any]) -> None:
        cfg = snap["cfg"]
        actions = cfg.get("settings", {}).get("quick_actions", [])
        for index, button in enumerate(self.quick_buttons):
            action = actions[index] if index < len(actions) else ""
            if action:
                put(button, text=action_catalog.label_for(action, cfg), state="normal")
            else:
                put(button, text="Empty · set in Settings", state="disabled")
        self._quick_version = snap["cfg_version"]
