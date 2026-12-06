"""
src/ui/home.py — Workspace: your live hands-free control desk.

Two calm columns with an unmistakable purpose:
  Left   Live camera stage + 1-click Input Dock (Camera · Hands · Face · Voice)
  Right  Active workflow selector + live readout, and Active Cues / Quick Pad
"""

from __future__ import annotations

from typing import Any

import customtkinter as ctk

from src import action_catalog, face_gestures
from src.app_config import WORKFLOW_META
from src.theme import GESTURE_COLORS, GESTURE_LABELS
from src.ui.camera_preview import CameraPreview
from src.ui.style import (
    AMBER, AMBER_HOVER, CARD, CARD_HI, CORAL, CORAL_HOVER, CYAN, CYAN_HOVER,
    DIM, INK, LIME, LIME_HOVER, LINE, MID, VIOLET, font, mix,
)
from src.ui.widgets import Card, Meter, ScrollList, divider, label, pill, put

IDLE_PREVIEW = "Camera is off\n\nPress Start camera (or S) to begin\nhands-free desktop control."

WORKFLOW_CHOICES: tuple[tuple[str, str], ...] = (
    ("Media", "media"),
    ("Slides", "presentation"),
    ("Windows", "window"),
    ("Apps", "launch"),
    ("Sandbox", "demo"),
)
LABEL_FOR_PROFILE = {profile: title for title, profile in WORKFLOW_CHOICES}
PROFILE_FOR_LABEL = {title: profile for title, profile in WORKFLOW_CHOICES}

SAMPLE_VOICE_BY_WORKFLOW: dict[str, tuple[str, ...]] = {
    "media": ("“play”", "“pause”", "“next track”", "“volume up”", "“mute”"),
    "presentation": ("“start presentation”", "“next slide”", "“previous slide”", "“black screen”"),
    "window": ("“snap left”", "“snap right”", "“maximize”", "“switch window”", "“screenshot”"),
    "launch": ("“open notepad”", "“open google”"),
    "demo": ("“play”", "“volume up”", "“show desktop”"),
}


class HomePage(ctk.CTkFrame):
    def __init__(self, master, app: Any) -> None:
        super().__init__(master, fg_color="transparent")
        self.app = app
        self._quick_version = -1
        self._cues_key: tuple | None = None
        self._heard_id: int | None = None
        self._idle_text: str | None = None
        self._banner_on = False
        self._calib_hint_on = False
        self._cue_rows: dict[str, ctk.CTkFrame] = {}
        self._ref_tab = "Active Cues"

        self.columnconfigure(0, weight=11, uniform="workspace")
        self.columnconfigure(1, weight=7, uniform="workspace")
        self.rowconfigure(1, weight=1)

        # Safe Preview banner (shown across top when Preview mode is enabled)
        self.banner = ctk.CTkFrame(self, fg_color=mix(AMBER, CARD, 0.14), border_color=mix(AMBER, LINE, 0.5),
                                   border_width=1, corner_radius=10, height=38)
        label(self.banner, "Safe Preview is ON — gestures and voice are tested safely, no OS keys are sent.",
              color=AMBER, size=10, bold=True).pack(side="left", padx=14, pady=7)
        ctk.CTkButton(
            self.banner, text="Go Live", width=78, height=24, corner_radius=8,
            fg_color=AMBER, hover_color=AMBER_HOVER, text_color="#1c1404", font=font(10, bold=True),
            command=lambda: self.app.set_setting("preview_mode", False),
        ).pack(side="right", padx=10, pady=5)

        self._build_stage()
        self._build_desk()

    # ── left: live camera stage ────────────────────────────────────────
    def _build_stage(self) -> None:
        card = Card(self)
        card.grid(row=1, column=0, sticky="nsew", padx=(0, 14))
        card.columnconfigure(0, weight=1)
        card.rowconfigure(1, weight=1)

        top = ctk.CTkFrame(card, fg_color="transparent")
        top.grid(row=0, column=0, sticky="ew", padx=16, pady=(12, 8))
        label(top, "Live Camera", color=INK, size=13, bold=True).pack(side="left")
        self.vision_pill = pill(top, "OFF", DIM)
        self.vision_pill.pack(side="left", padx=(10, 0))
        self.vision_meta = label(top, "", color=DIM, size=9, mono=True)
        self.vision_meta.pack(side="right")

        frame_wrap = ctk.CTkFrame(card, fg_color="#080b12", corner_radius=12, border_width=1, border_color=LINE)
        frame_wrap.grid(row=1, column=0, sticky="nsew", padx=14)
        frame_wrap.columnconfigure(0, weight=1)
        frame_wrap.rowconfigure(0, weight=1)
        self.preview = CameraPreview(frame_wrap, placeholder=IDLE_PREVIEW)
        self.preview.grid(row=0, column=0, sticky="nsew", padx=2, pady=2)

        # Clean single-row Input Dock
        dock = ctk.CTkFrame(card, fg_color="transparent")
        dock.grid(row=2, column=0, sticky="ew", padx=14, pady=12)

        self.camera_btn = ctk.CTkButton(
            dock, text="Start camera", width=132, height=36, corner_radius=10,
            font=font(11, bold=True), fg_color=CYAN, hover_color=CYAN_HOVER,
            text_color="#06121a", command=self.app.toggle_camera)
        self.camera_btn.pack(side="left")

        self.hands_toggle_btn = ctk.CTkButton(
            dock, text="Hands · On", width=98, height=36, corner_radius=10,
            font=font(10, bold=True), fg_color=CARD_HI, hover_color="#243047",
            text_color=LIME, command=self._toggle_hands)
        self.hands_toggle_btn.pack(side="left", padx=(8, 0))

        self.face_toggle_btn = ctk.CTkButton(
            dock, text="Face · On", width=92, height=36, corner_radius=10,
            font=font(10, bold=True), fg_color=CARD_HI, hover_color="#243047",
            text_color=VIOLET, command=self._toggle_face)
        self.face_toggle_btn.pack(side="left", padx=(6, 0))

        self.listen_btn = ctk.CTkButton(
            dock, text="Voice · Off", width=116, height=36, corner_radius=10,
            font=font(10, bold=True), fg_color=CARD_HI, hover_color="#243047",
            text_color=AMBER, command=self.app.toggle_listen)
        self.listen_btn.pack(side="left", padx=(6, 0))

        ctk.CTkButton(
            dock, text="Calibrate →", width=96, height=36, corner_radius=10,
            font=font(10, bold=True), fg_color="transparent", border_width=1, border_color=LINE,
            hover_color=CARD_HI, text_color=MID,
            command=lambda: self.app.open_calibration("Face"),
        ).pack(side="right")

    # ── right: workflow selector + active cues / quick pad ─────────────
    def _build_desk(self) -> None:
        side = ctk.CTkFrame(self, fg_color="transparent")
        side.grid(row=1, column=1, sticky="nsew")
        side.columnconfigure(0, weight=1)
        side.rowconfigure(1, weight=1)

        # Card 1: Active workflow + live status
        wf = Card(side)
        wf.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        inner = ctk.CTkFrame(wf, fg_color="transparent")
        inner.pack(fill="x", padx=16, pady=14)

        head = ctk.CTkFrame(inner, fg_color="transparent")
        head.pack(fill="x")
        label(head, "WORKFLOW", color=CYAN, size=8, bold=True, mono=True).pack(side="left")
        self.wf_mode_pill = pill(head, "ACTIVE", LIME)
        self.wf_mode_pill.pack(side="right")

        self.workflow_seg = ctk.CTkSegmentedButton(
            inner, values=[title for title, _profile in WORKFLOW_CHOICES],
            command=self._on_workflow, height=32, font=font(10, bold=True),
            selected_color=mix(CYAN, CARD_HI, 0.36), selected_hover_color=mix(CYAN, CARD_HI, 0.52),
            unselected_color=CARD_HI, unselected_hover_color="#253048",
            text_color=INK)
        self.workflow_seg.pack(fill="x", pady=(8, 6))

        self.wf_desc = label(inner, "", color=MID, size=10, wrap=370)
        self.wf_desc.pack(anchor="w")

        # Gentle calibration nudge when neutral face isn't calibrated yet
        self.calib_hint = ctk.CTkFrame(inner, fg_color=mix(VIOLET, CARD_HI, 0.14), corner_radius=8)
        label(self.calib_hint, "Neutral face not calibrated yet.", color=VIOLET, size=9, bold=True).pack(
            side="left", padx=10, pady=5)
        ctk.CTkButton(
            self.calib_hint, text="Calibrate", width=68, height=22, corner_radius=6,
            fg_color=mix(VIOLET, CARD, 0.3), hover_color=mix(VIOLET, CARD, 0.5),
            text_color=INK, font=font(9, bold=True),
            command=lambda: self.app.open_calibration("Face"),
        ).pack(side="right", padx=6, pady=3)

        divider(inner, pady=(10, 10))

        # Live hold progress + last triggered action
        status_top = ctk.CTkFrame(inner, fg_color="transparent")
        status_top.pack(fill="x")
        label(status_top, "LAST ACTION", color=DIM, size=8, bold=True, mono=True).pack(side="left")
        self.hold_pct = label(status_top, "", color=CYAN, size=8, mono=True)
        self.hold_pct.pack(side="right")

        self.last_name = label(inner, "Waiting for a gesture or command", color=INK, size=14, bold=True, wrap=360)
        self.last_name.pack(anchor="w", pady=(3, 1))
        self.last_meta = label(inner, "Hold any cue below until the bar fills.", color=DIM, size=9, wrap=360)
        self.last_meta.pack(anchor="w")
        self.hold_meter = Meter(inner, height=6, bg=CARD)
        self.hold_meter.pack(fill="x", pady=(8, 0))

        divider(inner, pady=(10, 8))

        # Compact inline voice readout
        vhead = ctk.CTkFrame(inner, fg_color="transparent")
        vhead.pack(fill="x")
        label(vhead, "VOICE", color=AMBER, size=8, bold=True, mono=True).pack(side="left")
        self.listen_pill = pill(vhead, "OFF", DIM)
        self.listen_pill.pack(side="right")

        self.meter = Meter(inner, height=6, bg=CARD)
        self.meter.pack(fill="x", pady=(6, 4))
        self.caption = label(inner, "Press Voice (or V) and speak a complete phrase.", color=DIM, size=10, wrap=360)
        self.caption.pack(anchor="w")
        self.heard = label(inner, "", color=MID, size=9, wrap=360)
        self.heard.pack(anchor="w", pady=(1, 0))

        # Card 2: Active Cues (default) | Quick Pad (manual 1-click tiles)
        ref = Card(side)
        ref.grid(row=1, column=0, sticky="nsew")
        ref.columnconfigure(0, weight=1)
        ref.rowconfigure(1, weight=1)

        rhead = ctk.CTkFrame(ref, fg_color="transparent")
        rhead.grid(row=0, column=0, sticky="ew", padx=16, pady=(12, 8))
        self.ref_seg = ctk.CTkSegmentedButton(
            rhead, values=["Active Cues", "Quick Pad"], command=self.show_ref_tab,
            height=30, font=font(10, bold=True),
            selected_color=CARD_HI, selected_hover_color="#253048",
            unselected_color=CARD, unselected_hover_color=CARD_HI,
            text_color=INK)
        self.ref_seg.set("Active Cues")
        self.ref_seg.pack(side="left")
        ctk.CTkButton(
            rhead, text="Edit →", width=56, height=28, corner_radius=8,
            fg_color="transparent", hover_color=CARD_HI, text_color=DIM, font=font(9, bold=True),
            command=self._on_edit_ref,
        ).pack(side="right")

        self.ref_stack = ctk.CTkFrame(ref, fg_color="transparent")
        self.ref_stack.grid(row=1, column=0, sticky="nsew", padx=10, pady=(0, 10))
        self.ref_stack.columnconfigure(0, weight=1)
        self.ref_stack.rowconfigure(0, weight=1)

        self.cues_list = ScrollList(self.ref_stack, height=220, fg=CARD)
        self.cues_list.grid(row=0, column=0, sticky="nsew")

        self.quick_frame = ctk.CTkFrame(self.ref_stack, fg_color="transparent")
        self.quick_buttons: list[ctk.CTkButton] = []
        for index in range(9):
            row, col = divmod(index, 3)
            button = ctk.CTkButton(
                self.quick_frame, text="", height=46, corner_radius=10,
                fg_color=CARD_HI, hover_color="#26324a", text_color=INK,
                font=font(10, bold=True), command=lambda i=index: self.app.trigger_quick(i))
            button.grid(row=row, column=col, sticky="nsew", padx=4, pady=4)
            self.quick_buttons.append(button)
        for col in range(3):
            self.quick_frame.columnconfigure(col, weight=1, uniform="quick")
        for row in range(3):
            self.quick_frame.rowconfigure(row, weight=1, uniform="quick")

        self.show_ref_tab("Active Cues")

    # ── interactions ───────────────────────────────────────────────────
    def show_ref_tab(self, name: str) -> None:
        self._ref_tab = name
        if self.ref_seg.get() != name:
            self.ref_seg.set(name)
        if name == "Quick Pad":
            self.cues_list.grid_remove()
            self.quick_frame.grid(row=0, column=0, sticky="nsew", padx=4, pady=4)
        else:
            self.quick_frame.grid_remove()
            self.cues_list.grid(row=0, column=0, sticky="nsew")

    def _on_edit_ref(self) -> None:
        if self._ref_tab == "Quick Pad":
            self.app.show_page("settings")
            self.app._pages["settings"].show_tab("Quick Pad")
        else:
            self.app.show_page("bindings")

    def _on_workflow(self, title: str) -> None:
        target = PROFILE_FOR_LABEL.get(title)
        if not target:
            return
        if target == "launch":
            self.app.set_mode("LAUNCH")
        else:
            if self.app.brain.mode == "LAUNCH":
                self.app.set_mode("CONTROL")
            self.app.set_profile(target)

    def _toggle_hands(self) -> None:
        current = bool(self.app.cfg.get("hands", {}).get("enabled", True))
        self.app.set_hand_setting("enabled", not current, save_now=True)

    def _toggle_face(self) -> None:
        current = bool(self.app.cfg.get("face", {}).get("enabled", True))
        self.app.set_face_setting("enabled", not current, save_now=True)

    # ── refresh (called ~30 Hz, change-only via put()) ─────────────────
    def update(self, snap: dict[str, Any]) -> None:
        vision = snap["vision"]
        cfg = snap["cfg"]
        running = vision["running"]
        mode = snap["mode"]
        profile = snap["profile"]
        hands_on = bool(cfg.get("hands", {}).get("enabled", True))
        face_on = bool(cfg.get("face", {}).get("enabled", True))
        listening = snap["listening"]

        # Safe Preview banner
        if snap["preview"] != self._banner_on:
            self._banner_on = snap["preview"]
            if self._banner_on:
                self.banner.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 10))
            else:
                self.banner.grid_forget()

        # Camera stage header & dock
        put(self.camera_btn,
            text="Stop camera" if running else "Start camera",
            fg_color=CORAL if running else CYAN,
            hover_color=CORAL_HOVER if running else CYAN_HOVER,
            text_color="#1a060b" if running else "#06121a")
        put(self.hands_toggle_btn,
            text="Hands · On" if hands_on else "Hands · Off",
            color=LIME if hands_on else DIM,
            fg_color=mix(LIME, CARD_HI, 0.14) if hands_on else CARD_HI)
        put(self.face_toggle_btn,
            text="Face · On" if face_on else "Face · Off",
            color=VIOLET if face_on else DIM,
            fg_color=mix(VIOLET, CARD_HI, 0.14) if face_on else CARD_HI)
        put(self.listen_btn,
            text="Voice · Live" if listening else "Voice · Off",
            color="#1c1404" if listening else AMBER,
            fg_color=AMBER if listening else CARD_HI,
            hover_color=AMBER_HOVER if listening else "#243047")

        if vision["calib_left"] > 0:
            put(self.vision_pill, text="  CALIBRATING  ", color=CYAN, fg_color=mix(CYAN, CARD, 0.18))
            put(self.vision_meta, text=f"{vision['calib_left']:.1f}s remaining")
        elif running and mode == "PAUSED":
            put(self.vision_pill, text="  PAUSED  ", color=AMBER, fg_color=mix(AMBER, CARD, 0.18))
            put(self.vision_meta, text="Detection paused")
        elif running:
            put(self.vision_pill, text="  LIVE  ", color=LIME, fg_color=mix(LIME, CARD, 0.18))
            fps_text = f"{vision['fps']:.0f} fps" if vision["fps"] > 0 else "starting"
            put(self.vision_meta, text=fps_text)
        else:
            put(self.vision_pill, text="  OFF  ", color=DIM, fg_color=mix(DIM, CARD, 0.16))
            put(self.vision_meta, text="" if vision["status"] == "Camera is off" else vision["status"][:48])

        if snap["frame"] is not None:
            self.preview.show_frame(snap["frame"])
        elif not running:
            idle = IDLE_PREVIEW if vision["status"] == "Camera is off" else vision["status"]
            if idle != self._idle_text:
                self._idle_text = idle
                self.preview.show_idle(idle)
        if running:
            self._idle_text = None

        # Active workflow card
        active_wf = "launch" if mode == "LAUNCH" else profile
        wf_label = LABEL_FOR_PROFILE.get(active_wf, "Media")
        if self.workflow_seg.get() != wf_label:
            self.workflow_seg.set(wf_label)
        _title, desc = WORKFLOW_META.get(active_wf, (active_wf.title(), "Hands-free control active."))
        put(self.wf_desc, text=desc)

        if mode == "PAUSED":
            put(self.wf_mode_pill, text="  PAUSED  ", color=AMBER, fg_color=mix(AMBER, CARD, 0.16))
        elif mode == "LAUNCH":
            put(self.wf_mode_pill, text="  LAUNCH  ", color=CYAN, fg_color=mix(CYAN, CARD, 0.16))
        else:
            put(self.wf_mode_pill, text="  ACTIVE  ", color=LIME, fg_color=mix(LIME, CARD, 0.16))

        need_calib = face_on and not bool(cfg.get("face", {}).get("baseline"))
        if need_calib != self._calib_hint_on:
            self._calib_hint_on = need_calib
            if need_calib:
                self.calib_hint.pack(fill="x", pady=(8, 0), after=self.wf_desc)
            else:
                self.calib_hint.pack_forget()

        # Hold progress & last action
        hand_p, face_p = vision["hand_progress"], vision["face_progress"]
        if face_p > hand_p:
            progress, colour = face_p, VIOLET
            hold_txt = f"Holding expression · {int(face_p * 100)}%"
        elif hand_p > 0:
            progress, colour = hand_p, CYAN
            hold_txt = f"Holding gesture · {int(hand_p * 100)}%"
        elif vision["hand_hint"]:
            progress, colour, hold_txt = 0.0, DIM, vision["hand_hint"]
        else:
            progress, colour, hold_txt = 0.0, CYAN, ""
        self.hold_meter.set(progress, color=colour)
        put(self.hold_pct, text=hold_txt, color=colour if progress > 0 else DIM)
        put(self.last_name, text=snap["last_action"] or "Waiting for a gesture or command")
        put(self.last_meta, text=snap["last_meta"] or "Hold any cue below until the bar fills.")

        # Compact inline voice readout
        put(self.listen_pill,
            text="  LISTENING  " if listening else "  OFF  ",
            color=LIME if listening else DIM,
            fg_color=mix(LIME if listening else DIM, CARD, 0.16))
        self.meter.set(snap["level"], color=LIME if listening else DIM)
        if snap["caption"]:
            put(self.caption, text=f"“{snap['caption']}”", color=INK)
        elif listening:
            put(self.caption, text="Listening — say one complete phrase, then pause.", color=LIME)
        else:
            put(self.caption, text="Press Voice (or V) and speak a complete phrase.", color=DIM)

        heard = snap["heard"]
        if heard and heard["id"] != self._heard_id:
            self._heard_id = heard["id"]
            self._render_heard(heard)

        # Quick pad & cues rebuild only when config/mode/profile changes
        if snap["cfg_version"] != self._quick_version:
            self._sync_quick(snap)
        cues_key = (mode, profile, snap["cfg_version"], hands_on, face_on)
        if cues_key != self._cues_key:
            self._cues_key = cues_key
            self._rebuild_cues(mode, profile, cfg, hands_on=hands_on, face_on=face_on)

        # Subtle highlight on whichever cue is currently held
        active_key = ""
        if vision["hand_seen"] and vision["hand_gesture"] and not vision["hand_hint"]:
            active_key = f"H:{vision['hand_gesture']}"
        elif vision["face_candidate"]:
            active_key = f"F:{vision['face_candidate']}"
        for key, row in self._cue_rows.items():
            put(row, fg_color="#23314a" if key == active_key else CARD_HI)

    def _render_heard(self, heard: dict[str, Any]) -> None:
        if heard["outcome"] == "command":
            suffix = " · test" if heard.get("test") else (" · preview" if heard.get("preview") else "")
            text, colour = f"→ {heard['label']}{suffix}", AMBER if suffix else LIME
        elif heard["outcome"] == "wake":
            text, colour = "Say “Vision” first", VIOLET
        elif heard["outcome"] == "rejected":
            text, colour = heard.get("reason") or "Uncertain speech; nothing executed.", AMBER
        else:
            text, colour = "No matching command", CORAL
        put(self.heard, text=f"Heard “{heard['text']}” — {text}", color=colour)

    def _sync_quick(self, snap: dict[str, Any]) -> None:
        cfg = snap["cfg"]
        actions = cfg.get("settings", {}).get("quick_actions", [])
        for index, button in enumerate(self.quick_buttons):
            action = actions[index] if index < len(actions) else ""
            if action:
                put(button, text=action_catalog.label_for(action, cfg), state="normal")
            else:
                put(button, text="Empty", state="disabled")
        self._quick_version = snap["cfg_version"]

    def _rebuild_cues(self, mode: str, profile: str, cfg: dict[str, Any], *,
                      hands_on: bool, face_on: bool) -> None:
        self.cues_list.clear()
        self._cue_rows.clear()

        if mode == "PAUSED":
            label(self.cues_list, "All gestures and voice commands are paused.\nClick Resume in the sidebar or press P.",
                  color=MID, size=10, wrap=320).pack(padx=12, pady=18)
            return

        # Hand cues
        hand_map = self.app.brain.current_mapping_summary()
        enabled_hands = set(cfg.get("hands", {}).get("enabled_gestures", ()))
        if hands_on and hand_map:
            section = "APP LAUNCH GESTURES" if mode == "LAUNCH" else "HAND GESTURES"
            label(self.cues_list, section, color=LIME, size=8, bold=True, mono=True).pack(
                anchor="w", padx=8, pady=(4, 2))
            for gesture, action_text in hand_map.items():
                if enabled_hands and gesture not in enabled_hands:
                    continue

                def build_h(row, g=gesture, act=action_text) -> None:
                    row.columnconfigure(1, weight=1)
                    label(row, "●", color=GESTURE_COLORS.get(g, CYAN), size=10).grid(
                        row=0, column=0, padx=(10, 6), pady=6)
                    label(row, GESTURE_LABELS.get(g, g), color=INK, size=10, bold=True).grid(
                        row=0, column=1, sticky="w")
                    label(row, act, color=MID, size=9).grid(row=0, column=2, padx=(6, 10))

                self._cue_rows[f"H:{gesture}"] = self.cues_list.add_row(build_h)

        # Face cues (Control mode only)
        if mode == "CONTROL" and face_on:
            face_map = self.app.brain.current_face_mapping()
            enabled_face = set(cfg.get("face", {}).get("enabled_gestures", face_gestures.FACE_GESTURES))
            visible_face = [(g, a) for g, a in face_map.items() if g in enabled_face]
            if visible_face:
                label(self.cues_list, "FACE EXPRESSIONS", color=VIOLET, size=8, bold=True, mono=True).pack(
                    anchor="w", padx=8, pady=(10, 2))
                for gesture, action_text in visible_face:
                    def build_f(row, g=gesture, act=action_text) -> None:
                        row.columnconfigure(0, weight=1)
                        label(row, face_gestures.FACE_LABELS[g], color=INK, size=10, bold=True).grid(
                            row=0, column=0, sticky="w", padx=(10, 6), pady=6)
                        label(row, act, color=MID, size=9).grid(row=0, column=1, padx=(6, 10))

                    self._cue_rows[f"F:{gesture}"] = self.cues_list.add_row(build_f)

        # Voice hints
        wf = "launch" if mode == "LAUNCH" else profile
        if wf == "launch":
            apps = [a["name"].lower() for a in cfg.get("registered_apps", []) if a.get("enabled", True)]
            phrases = tuple(f"“open {name}”" for name in apps[:5]) or ("Add an app in Settings → Apps",)
        else:
            phrases = SAMPLE_VOICE_BY_WORKFLOW.get(wf, SAMPLE_VOICE_BY_WORKFLOW["media"])
        label(self.cues_list, "VOICE EXAMPLES", color=AMBER, size=8, bold=True, mono=True).pack(
            anchor="w", padx=8, pady=(10, 2))
        label(self.cues_list, "  ·  ".join(phrases), color=MID, size=9, wrap=330).pack(
            anchor="w", padx=10, pady=(2, 8))
