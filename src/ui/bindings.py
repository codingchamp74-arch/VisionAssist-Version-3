"""
src/ui/bindings.py — Controls & Calibrate: tune stability and map every input.

Three focused tabs:
  Hands  — live preview, Strict/Balanced/Responsive presets, stillness filter, 10 gesture mappings
  Face   — live preview, guided neutral-face calibration, blink/speech guards, 5 live meters
  Voice  — offline model installer / ZIP import, wake word, safe phrase tester, command library
"""

from __future__ import annotations

from typing import Any

import customtkinter as ctk

from src import action_catalog, face_gestures, voice_commands
from src.app_config import HAND_ORDER, WORKFLOW_META
from src.theme import GESTURE_COLORS, GESTURE_LABELS
from src.ui.camera_preview import CameraPreview
from src.ui.style import (
    AMBER, AMBER_HOVER, CARD, CARD_HI, CORAL, CYAN, CYAN_HOVER, DIM,
    FACE_COLORS, FIELD, INK, LIME, LINE, MID, VIOLET, font, mix,
)
from src.ui.widgets import Card, Meter, ScrollList, header, label, pill, put

TABS = ("Hands", "Face", "Voice")

HAND_PRESETS: dict[str, dict[str, Any]] = {
    "Strict": {"sensitivity": 0.15, "hold_frames": 14, "cooldown_sec": 2.0, "require_still": True},
    "Balanced": {"sensitivity": 0.45, "hold_frames": 10, "cooldown_sec": 1.6, "require_still": True},
    "Responsive": {"sensitivity": 0.80, "hold_frames": 7, "cooldown_sec": 1.1, "require_still": False},
}

FACE_PRESETS: dict[str, dict[str, Any]] = {
    "Strict": {"sensitivity": 0.20, "hold_sec": 0.70, "cooldown_sec": 2.0},
    "Balanced": {"sensitivity": 0.40, "hold_sec": 0.55, "cooldown_sec": 1.6},
    "Responsive": {"sensitivity": 0.72, "hold_sec": 0.35, "cooldown_sec": 1.1},
}


def _menu(master, command, width: int = 230) -> ctk.CTkOptionMenu:
    return ctk.CTkOptionMenu(
        master, values=["— none —"], width=width, height=30, corner_radius=8,
        fg_color=FIELD, button_color=CARD, button_hover_color="#2a354d",
        dropdown_fg_color=CARD_HI, font=font(10), dropdown_font=font(10),
        command=command)


class BindingsPage(ctk.CTkFrame):
    def __init__(self, master, app: Any) -> None:
        super().__init__(master, fg_color="transparent")
        self.app = app
        self._tab = "Hands"
        self._edit_profile = ""
        self._profile_names: tuple[str, ...] = ()
        self._profile_label_to_key: dict[str, str] = {}
        self._profile_key_to_label: dict[str, str] = {}
        self._version = -1
        self._choice_labels: list[str] = []
        self._voice_labels: list[str] = []
        self._hand_rows: dict[str, tuple[ctk.CTkFrame, ctk.CTkOptionMenu]] = {}
        self._hand_checks: dict[str, ctk.CTkCheckBox] = {}
        self._meters: dict[str, dict[str, Any]] = {}
        self._heard_id: int | None = None
        self._model_mode: str | None = None
        self.rowconfigure(1, weight=1)
        self.columnconfigure(0, weight=1)

        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        self.tabs = ctk.CTkSegmentedButton(
            bar, values=list(TABS), command=self.show_tab, height=34, font=font(11, bold=True),
            selected_color=mix(CYAN, CARD_HI, 0.38), selected_hover_color=mix(CYAN, CARD_HI, 0.55),
            unselected_color=CARD_HI, unselected_hover_color="#243047", text_color=INK)
        self.tabs.pack(side="left")

        self.profile_menu = ctk.CTkOptionMenu(
            bar, values=["Media & Music"], width=190, height=34, corner_radius=10, fg_color=FIELD,
            button_color=CARD_HI, button_hover_color="#2a354d", dropdown_fg_color=CARD_HI,
            font=font(10, bold=True), dropdown_font=font(10), command=self._set_edit_profile)
        self.profile_label = label(bar, "Workflow:", color=DIM, size=10)
        self._place_profile_picker(shown=True)

        self.body = ctk.CTkFrame(self, fg_color="transparent")
        self.body.grid(row=1, column=0, sticky="nsew")
        self.body.rowconfigure(0, weight=1)
        self.body.columnconfigure(0, weight=1)
        self._frames = {
            "Hands": self._build_hands(),
            "Face": self._build_face(),
            "Voice": self._build_voice(),
        }
        for frame in self._frames.values():
            frame.grid(row=0, column=0, sticky="nsew")
        self.show_tab("Hands")

    # ── preview accessor for main.py frame delivery & window restore ───
    def active_preview(self) -> CameraPreview | None:
        if self._tab == "Hands":
            return self.hand_preview
        if self._tab == "Face":
            return self.face_preview
        return None

    def invalidate_previews(self) -> None:
        self.hand_preview.invalidate()
        self.face_preview.invalidate()

    # ── navigation & sync ──────────────────────────────────────────────
    def show_tab(self, name: str) -> None:
        self._tab = name
        self._frames[name].tkraise()
        if self.tabs.get() != name:
            self.tabs.set(name)
        self._place_profile_picker(shown=name != "Voice")
        self._sync_all()
        preview = self.active_preview()
        if preview is not None:
            preview.invalidate()

    def _place_profile_picker(self, *, shown: bool) -> None:
        self.profile_menu.pack_forget()
        self.profile_label.pack_forget()
        if shown:
            self.profile_menu.pack(side="right")
            self.profile_label.pack(side="right", padx=(0, 8))

    def on_show(self) -> None:
        active = self.app.brain.profile
        if self._edit_profile not in self.app.brain.available_profiles() or active in self._profile_names:
            if not self._edit_profile:
                self._edit_profile = active
        self._sync_all()
        preview = self.active_preview()
        if preview is not None:
            preview.invalidate()

    def _set_edit_profile(self, display_label: str) -> None:
        self._edit_profile = self._profile_label_to_key.get(display_label, display_label)
        self._sync_all()

    def _sync_all(self) -> None:
        cfg = self.app.cfg
        names = tuple(p for p in cfg.get("profiles", {}) if p != "launch")
        if names != self._profile_names:
            self._profile_names = names
            self._profile_key_to_label = {p: WORKFLOW_META.get(p, (p.title(), ""))[0] for p in names}
            self._profile_label_to_key = {v: k for k, v in self._profile_key_to_label.items()}
            self.profile_menu.configure(values=[self._profile_key_to_label[p] for p in names])
        if self._edit_profile not in names:
            active = self.app.brain.profile
            self._edit_profile = active if active in names else (names[0] if names else "")
        target_label = self._profile_key_to_label.get(self._edit_profile, self._edit_profile)
        if target_label and self.profile_menu.get() != target_label:
            self.profile_menu.set(target_label)
        self._choice_labels = [label_ for label_, _ in action_catalog.choices(cfg, allow_none=True)]
        self._voice_labels = [label_ for label_, _ in action_catalog.choices(cfg)]
        self._sync_hands()
        self._sync_face()
        self._sync_voice()
        self._version = self.app.config_version

    # ── update (called ~30 Hz by main.py) ──────────────────────────────
    def update(self, snap: dict[str, Any]) -> None:
        if snap["cfg_version"] != self._version:
            self._sync_all()
        preview = self.active_preview()
        if preview is not None:
            if snap["frame"] is not None:
                preview.show_frame(snap["frame"])
            elif not snap["vision"]["running"]:
                preview.show_idle("Start camera (S)\nto calibrate live.")
        if self._tab == "Hands":
            self._update_hands(snap)
        elif self._tab == "Face":
            self._update_face(snap)
        else:
            self._update_voice(snap)

    # ── Hands tab ──────────────────────────────────────────────────────
    def _build_hands(self) -> ctk.CTkFrame:
        frame = ctk.CTkFrame(self.body, fg_color="transparent")
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(1, weight=1)

        top = ctk.CTkFrame(frame, fg_color="transparent")
        top.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        top.columnconfigure(1, weight=1)

        # Live mini camera preview for hand calibration
        cam_card = Card(top)
        cam_card.grid(row=0, column=0, sticky="nsew", padx=(0, 12))
        self.hand_preview = CameraPreview(cam_card, placeholder="Start camera (S)\nto calibrate live.",
                                          width=272, height=188)
        self.hand_preview.pack(fill="both", expand=True, padx=6, pady=6)

        # Hand stability & calibration card
        tune = Card(top)
        tune.grid(row=0, column=1, sticky="nsew")
        thead = ctk.CTkFrame(tune, fg_color="transparent")
        thead.pack(fill="x", padx=16, pady=(12, 6))
        header(thead, "Hand calibration", "Reduce accidental triggers", color=LIME).pack(side="left")
        presets = ctk.CTkFrame(thead, fg_color="transparent")
        presets.pack(side="right")
        label(presets, "Preset:", color=DIM, size=9).pack(side="left", padx=(0, 6))
        for name in ("Strict", "Balanced", "Responsive"):
            ctk.CTkButton(
                presets, text=name, width=78, height=26, corner_radius=8,
                fg_color=CARD_HI, hover_color="#26334c", text_color=INK, font=font(9, bold=True),
                command=lambda n=name: self._apply_hand_preset(n),
            ).pack(side="left", padx=2)

        sliders = ctk.CTkFrame(tune, fg_color="transparent")
        sliders.pack(fill="x", padx=12, pady=(4, 4))
        sliders.columnconfigure((0, 1, 2), weight=1, uniform="hsliders")
        self.h_sens_slider, self.h_sens_value = self._hand_slider(sliders, 0, "Strictness", 0, 100, "sensitivity", 100)
        self.h_hold_slider, self.h_hold_value = self._hand_slider(sliders, 1, "Hold length", 4, 24, "hold_frames", 1)
        self.h_cool_slider, self.h_cool_value = self._hand_slider(sliders, 2, "Cooldown", 500, 4000, "cooldown_sec", 1000)

        toggles = ctk.CTkFrame(tune, fg_color="transparent")
        toggles.pack(fill="x", padx=16, pady=(6, 12))
        self.h_enable_switch = ctk.CTkSwitch(
            toggles, text="Enable hand gestures", font=font(10), progress_color=LIME,
            command=lambda: self.app.set_hand_setting("enabled", bool(self.h_enable_switch.get()), save_now=True))
        self.h_enable_switch.pack(side="left")
        self.h_still_switch = ctk.CTkSwitch(
            toggles, text="Require steady hand (ignores waving)", font=font(10), progress_color=CYAN,
            command=lambda: self.app.set_hand_setting("require_still", bool(self.h_still_switch.get()), save_now=True))
        self.h_still_switch.pack(side="left", padx=(18, 0))
        self.h_live_pill = pill(toggles, "NO HAND", DIM)
        self.h_live_pill.pack(side="right")

        # Bottom gesture mapping table
        list_card = Card(frame)
        list_card.grid(row=1, column=0, sticky="nsew")
        list_card.columnconfigure(0, weight=1)
        list_card.rowconfigure(1, weight=1)
        lhead = ctk.CTkFrame(list_card, fg_color="transparent")
        lhead.grid(row=0, column=0, sticky="ew", padx=16, pady=(12, 4))
        label(lhead, "Check to enable a pose · rows highlight live on camera", color=MID, size=10).pack(side="left")
        self._hand_list = ScrollList(list_card, height=320)
        self._hand_list.grid(row=1, column=0, sticky="nsew", padx=10, pady=(0, 10))
        for gesture in HAND_ORDER:
            colour = GESTURE_COLORS.get(gesture, CYAN)

            def build(row, gesture=gesture, colour=colour) -> None:
                row.columnconfigure(2, weight=1)
                check = ctk.CTkCheckBox(
                    row, text="", width=22, checkbox_width=18, checkbox_height=18, corner_radius=5,
                    fg_color=colour, hover_color=colour, border_color=colour,
                    command=self._on_hand_toggle)
                check.grid(row=0, column=0, padx=(12, 4), pady=8)
                label(row, "●", color=colour, size=12).grid(row=0, column=1, padx=(2, 6))
                label(row, GESTURE_LABELS.get(gesture, gesture), color=INK, size=11, bold=True).grid(
                    row=0, column=2, sticky="w")
                menu = _menu(row, lambda text, g=gesture: self._set_hand(g, text), width=260)
                menu.grid(row=0, column=3, padx=(8, 12), pady=6)
                self._hand_checks[gesture] = check
                self._hand_rows[gesture] = (row, menu)

            self._hand_list.add_row(build)
        return frame

    def _hand_slider(self, parent, col: int, title: str, low: int, high: int, key: str, scale: int):
        cell = ctk.CTkFrame(parent, fg_color="transparent")
        cell.grid(row=0, column=col, sticky="ew", padx=6)
        head = ctk.CTkFrame(cell, fg_color="transparent")
        head.pack(fill="x")
        label(head, title, color=INK, size=10).pack(side="left")
        value = label(head, "", color=CYAN, size=9, mono=True)
        value.pack(side="right")
        slider = ctk.CTkSlider(
            cell, from_=low, to=high, height=14, button_color=CYAN, button_hover_color=CYAN_HOVER,
            progress_color=CYAN, command=lambda raw: self._on_hand_slider(key, raw, scale, value))
        slider.pack(fill="x", pady=(4, 0))
        slider.bind("<ButtonRelease-1>", lambda _e: self.app.flush_config())
        return slider, value

    def _on_hand_slider(self, key: str, raw: float, scale: int, value_label) -> None:
        val: Any = int(round(raw)) if scale == 1 else round(float(raw) / scale, 2)
        self.app.set_hand_setting(key, val)
        put(value_label, text=_hand_value_text(key, val))

    def _apply_hand_preset(self, name: str) -> None:
        for key, val in HAND_PRESETS[name].items():
            self.app.cfg.setdefault("hands", {})[key] = val
        self.app._commit()
        self.app.toast(f"Hand stability preset: {name}", "ok")

    def _on_hand_toggle(self) -> None:
        enabled = [g for g in HAND_ORDER if self._hand_checks[g].get()]
        self.app.set_hand_setting("enabled_gestures", enabled, save_now=True)

    def _sync_hands(self) -> None:
        cfg = self.app.cfg
        hands = cfg.get("hands", {})
        self.h_sens_slider.set(hands.get("sensitivity", 0.45) * 100)
        put(self.h_sens_value, text=_hand_value_text("sensitivity", hands.get("sensitivity", 0.45)))
        self.h_hold_slider.set(hands.get("hold_frames", 10))
        put(self.h_hold_value, text=_hand_value_text("hold_frames", hands.get("hold_frames", 10)))
        self.h_cool_slider.set(hands.get("cooldown_sec", 1.6) * 1000)
        put(self.h_cool_value, text=_hand_value_text("cooldown_sec", hands.get("cooldown_sec", 1.6)))
        self.h_enable_switch.select() if hands.get("enabled", True) else self.h_enable_switch.deselect()
        self.h_still_switch.select() if hands.get("require_still", True) else self.h_still_switch.deselect()

        enabled = set(hands.get("enabled_gestures", HAND_ORDER))
        bindings = cfg.get("profiles", {}).get(self._edit_profile, {}).get("gesture_actions", {})
        for gesture, (_row, menu) in self._hand_rows.items():
            check = self._hand_checks[gesture]
            check.select() if gesture in enabled else check.deselect()
            menu.configure(values=self._choice_labels)
            menu.set(action_catalog.label_for(bindings.get(gesture, ""), cfg))

    def _set_hand(self, gesture: str, text: str) -> None:
        self.app.set_hand_binding(self._edit_profile, gesture, action_catalog.action_for(text, self.app.cfg))

    def _update_hands(self, snap: dict[str, Any]) -> None:
        vision = snap["vision"]
        active = vision["hand_gesture"] if vision["hand_seen"] and not vision["hand_hint"] else ""
        if vision["hand_hint"]:
            put(self.h_live_pill, text=f"  {vision['hand_hint'].upper()}  ", color=AMBER,
                fg_color=mix(AMBER, CARD, 0.16))
        elif active and active != "UNKNOWN":
            pct = int(vision["hand_score"] * 100)
            name = active.replace("_", " ")
            put(self.h_live_pill, text=f"  {name} · {pct}%  ", color=LIME,
                fg_color=mix(LIME, CARD, 0.16))
        elif vision["hand_seen"]:
            put(self.h_live_pill, text="  AMBIGUOUS  ", color=MID, fg_color=mix(MID, CARD, 0.14))
        else:
            put(self.h_live_pill, text="  NO HAND  ", color=DIM, fg_color=mix(DIM, CARD, 0.14))

        for gesture, (row, _menu) in self._hand_rows.items():
            colour = GESTURE_COLORS.get(gesture, CYAN)
            put(row, fg_color=mix(colour, CARD_HI, 0.22) if gesture == active else CARD_HI)

    # ── Face tab ───────────────────────────────────────────────────────
    def _build_face(self) -> ctk.CTkFrame:
        frame = ctk.CTkFrame(self.body, fg_color="transparent")
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(1, weight=1)

        top = ctk.CTkFrame(frame, fg_color="transparent")
        top.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        top.columnconfigure(1, weight=1)

        # Live mini camera preview so users calibrate seeing their face
        cam_card = Card(top)
        cam_card.grid(row=0, column=0, sticky="nsew", padx=(0, 12))
        self.face_preview = CameraPreview(cam_card, placeholder="Start camera (S)\nto calibrate live.",
                                          width=272, height=196)
        self.face_preview.pack(fill="both", expand=True, padx=6, pady=6)

        tune = Card(top)
        tune.grid(row=0, column=1, sticky="nsew")
        thead = ctk.CTkFrame(tune, fg_color="transparent")
        thead.pack(fill="x", padx=16, pady=(12, 6))
        header(thead, "Face calibration", "Neutral baseline & blink protection", color=VIOLET).pack(side="left")
        presets = ctk.CTkFrame(thead, fg_color="transparent")
        presets.pack(side="right")
        label(presets, "Preset:", color=DIM, size=9).pack(side="left", padx=(0, 6))
        for name in ("Strict", "Balanced", "Responsive"):
            ctk.CTkButton(
                presets, text=name, width=78, height=26, corner_radius=8,
                fg_color=CARD_HI, hover_color="#26334c", text_color=INK, font=font(9, bold=True),
                command=lambda n=name: self._apply_face_preset(n),
            ).pack(side="left", padx=2)

        sliders = ctk.CTkFrame(tune, fg_color="transparent")
        sliders.pack(fill="x", padx=12, pady=(4, 4))
        sliders.columnconfigure((0, 1, 2), weight=1, uniform="sliders")
        self.sens_slider, self.sens_value = self._slider(sliders, 0, "Sensitivity", 0, 100, "sensitivity", 100)
        self.hold_slider, self.hold_value = self._slider(sliders, 1, "Hold time", 200, 1200, "hold_sec", 1000)
        self.cool_slider, self.cool_value = self._slider(sliders, 2, "Cooldown", 500, 4000, "cooldown_sec", 1000)

        actions = ctk.CTkFrame(tune, fg_color="transparent")
        actions.pack(fill="x", padx=16, pady=(6, 4))
        self.enable_switch = ctk.CTkSwitch(
            actions, text="Recognise expressions", font=font(10), progress_color=LIME,
            command=lambda: self.app.set_face_setting("enabled", bool(self.enable_switch.get()), save_now=True))
        self.enable_switch.pack(side="left")
        self.speak_guard_switch = ctk.CTkSwitch(
            actions, text="Pause mouth/smile while speaking", font=font(10), progress_color=AMBER,
            command=lambda: self.app.set_face_setting(
                "suppress_while_speaking", bool(self.speak_guard_switch.get()), save_now=True))
        self.speak_guard_switch.pack(side="left", padx=(16, 0))

        self.calib_btn = ctk.CTkButton(
            actions, text="Calibrate neutral face", height=32, corner_radius=9, fg_color=CYAN,
            hover_color=CYAN_HOVER, text_color="#06121a", font=font(10, bold=True),
            command=self.app.start_calibration)
        self.calib_btn.pack(side="right")
        ctk.CTkButton(actions, text="Reset", width=62, height=32, corner_radius=9, fg_color=CARD_HI,
                      hover_color="#26334c", font=font(10), command=self.app.reset_calibration).pack(
            side="right", padx=(0, 6))

        self.calib_text = label(tune, "", color=DIM, size=9, wrap=660)
        self.calib_text.pack(anchor="w", padx=16, pady=(2, 10))

        card = Card(frame)
        card.grid(row=1, column=0, sticky="nsew")
        head = ctk.CTkFrame(card, fg_color="transparent")
        head.pack(fill="x", padx=16, pady=(12, 6))
        header(head, "Live readings", "Check to enable · normal two-eye blinks are filtered", color=VIOLET).pack(side="left")
        label(head, "white tick = trigger point", color=DIM, size=9).pack(side="right")
        for gesture in face_gestures.FACE_GESTURES:
            self._meters[gesture] = self._expression_row(card, gesture)
        return frame

    def _slider(self, parent, column: int, title: str, low: int, high: int, key: str, scale: int):
        cell = ctk.CTkFrame(parent, fg_color="transparent")
        cell.grid(row=0, column=column, sticky="ew", padx=6)
        head = ctk.CTkFrame(cell, fg_color="transparent")
        head.pack(fill="x")
        label(head, title, color=INK, size=10).pack(side="left")
        value = label(head, "", color=CYAN, size=9, mono=True)
        value.pack(side="right")
        slider = ctk.CTkSlider(
            cell, from_=low, to=high, height=14, button_color=CYAN, button_hover_color=CYAN_HOVER,
            progress_color=CYAN, command=lambda raw: self._on_slider(key, raw, scale, value))
        slider.pack(fill="x", pady=(4, 0))
        slider.bind("<ButtonRelease-1>", lambda _e: self.app.flush_config())
        return slider, value

    def _on_slider(self, key: str, raw: float, scale: int, value_label) -> None:
        value = round(float(raw) / scale, 2)
        self.app.set_face_setting(key, value)
        put(value_label, text=_face_value_text(key, value))

    def _apply_face_preset(self, name: str) -> None:
        for key, val in FACE_PRESETS[name].items():
            self.app.cfg.setdefault("face", {})[key] = val
        self.app._commit()
        self.app.toast(f"Face calibration preset: {name}", "ok")

    def _expression_row(self, parent, gesture: str) -> dict[str, Any]:
        colour = FACE_COLORS[gesture]
        row = ctk.CTkFrame(parent, fg_color=CARD_HI, corner_radius=10)
        row.pack(fill="x", padx=12, pady=4)
        row.columnconfigure(1, minsize=185)
        row.columnconfigure(2, weight=1)
        check = ctk.CTkCheckBox(
            row, text="", width=22, checkbox_width=18, checkbox_height=18, corner_radius=5,
            fg_color=colour, hover_color=colour, border_color=colour,
            command=self._on_expression_toggle)
        check.grid(row=0, column=0, padx=(12, 6), pady=10)
        name_box = ctk.CTkFrame(row, fg_color="transparent")
        name_box.grid(row=0, column=1, sticky="w")
        label(name_box, face_gestures.FACE_LABELS[gesture], color=INK, size=11, bold=True, width=108).pack(anchor="w")
        label(name_box, face_gestures.FACE_CUES[gesture], color=DIM, size=8).pack(anchor="w")
        meter = Meter(row, height=10, bg=CARD_HI)
        meter.grid(row=0, column=2, sticky="ew", padx=12)
        value = label(row, "  0", color=DIM, size=10, mono=True, anchor="e", width=34)
        value.grid(row=0, column=3, padx=(0, 8))
        menu = _menu(row, lambda text, g=gesture: self._set_face(g, text), width=230)
        menu.grid(row=0, column=4, padx=(0, 12), pady=8)
        return {"row": row, "check": check, "meter": meter, "value": value, "menu": menu,
                "color": colour, "gesture": gesture}

    def _on_expression_toggle(self) -> None:
        enabled = [g for g in face_gestures.FACE_GESTURES if self._meters[g]["check"].get()]
        self.app.set_face_enabled(enabled)

    def _set_face(self, gesture: str, text: str) -> None:
        self.app.set_face_binding(self._edit_profile, gesture, action_catalog.action_for(text, self.app.cfg))

    def _sync_face(self) -> None:
        cfg = self.app.cfg
        face = cfg.get("face", {})
        self.sens_slider.set(face.get("sensitivity", 0.40) * 100)
        put(self.sens_value, text=_face_value_text("sensitivity", face.get("sensitivity", 0.40)))
        self.hold_slider.set(face.get("hold_sec", 0.55) * 1000)
        put(self.hold_value, text=_face_value_text("hold_sec", face.get("hold_sec", 0.55)))
        self.cool_slider.set(face.get("cooldown_sec", 1.6) * 1000)
        put(self.cool_value, text=_face_value_text("cooldown_sec", face.get("cooldown_sec", 1.6)))
        self.enable_switch.select() if face.get("enabled", True) else self.enable_switch.deselect()
        if face.get("suppress_while_speaking", True):
            self.speak_guard_switch.select()
        else:
            self.speak_guard_switch.deselect()
        enabled = set(face.get("enabled_gestures", face_gestures.FACE_GESTURES))
        for gesture, row in self._meters.items():
            row["check"].select() if gesture in enabled else row["check"].deselect()
        bindings = cfg.get("profiles", {}).get(self._edit_profile, {}).get("face_actions", {})
        for gesture, row in self._meters.items():
            row["menu"].configure(values=self._choice_labels)
            row["menu"].set(action_catalog.label_for(bindings.get(gesture, ""), cfg))
        if face.get("baseline"):
            put(self.calib_text,
                text="✓ Neutral face calibrated — resting smile, brows and eye levels are subtracted (blinks filtered). "
                     "Recalibrate if lighting or glasses change.",
                color=LIME)
        else:
            put(self.calib_text,
                text="Not calibrated yet. Relax your face in the preview and press Calibrate (2.5s; actions pause during scan).",
                color=DIM)

    def _update_face(self, snap: dict[str, Any]) -> None:
        vision = snap["vision"]
        sensitivity = self.app.cfg.get("face", {}).get("sensitivity", 0.40)
        scores = vision["face_scores"]
        candidate = vision["face_candidate"]
        for gesture, row in self._meters.items():
            value = face_gestures.reading(gesture, scores) if scores else 0.0
            active = gesture == candidate
            row["meter"].set(min(1.0, value), color=row["color"],
                             threshold=face_gestures.threshold(gesture, sensitivity))
            put(row["value"], text=f"{int(value * 100):>3}", text_color=INK if active else DIM)
            put(row["row"], fg_color="#24324c" if active else CARD_HI)
        left = vision["calib_left"]
        if left > 0:
            put(self.calib_btn, text=f"Hold still… {left:.1f}s", state="disabled")
        else:
            put(self.calib_btn, text="Calibrate neutral face", state="normal")

    # ── Voice tab ──────────────────────────────────────────────────────
    def _build_voice(self) -> ctk.CTkFrame:
        frame = ctk.CTkFrame(self.body, fg_color="transparent")
        frame.columnconfigure(0, weight=5, uniform="voice")
        frame.columnconfigure(1, weight=6, uniform="voice")
        frame.rowconfigure(0, weight=1)

        left = ctk.CTkFrame(frame, fg_color="transparent")
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 12))

        model = Card(left)
        model.pack(fill="x", pady=(0, 12))
        inner = ctk.CTkFrame(model, fg_color="transparent")
        inner.pack(fill="x", padx=16, pady=14)
        header(inner, "Speech model", "Offline English · about 40 MB").pack(anchor="w")
        self.model_text = label(inner, "", color=MID, size=10, wrap=390)
        self.model_text.pack(anchor="w", pady=(8, 8))
        self.model_bar = ctk.CTkProgressBar(inner, height=8, progress_color=CYAN, fg_color=FIELD)
        self.model_actions = ctk.CTkFrame(inner, fg_color="transparent")
        self.dl_btn = ctk.CTkButton(
            self.model_actions, text="Download model", height=34, corner_radius=9, fg_color=CYAN,
            hover_color=CYAN_HOVER, text_color="#06121a", font=font(10, bold=True),
            command=self.app.download_voice)
        self.dl_btn.pack(side="left", fill="x", expand=True, padx=(0, 6))
        self.import_btn = ctk.CTkButton(
            self.model_actions, text="Import ZIP…", height=34, corner_radius=9, fg_color=CARD_HI,
            hover_color="#26334c", font=font(10, bold=True), command=self.app.import_voice_zip)
        self.import_btn.pack(side="left", fill="x", expand=True)

        options = Card(left)
        options.pack(fill="x", pady=(0, 12))
        opts = ctk.CTkFrame(options, fg_color="transparent")
        opts.pack(fill="x", padx=16, pady=14)
        header(opts, "Listening", "Complete-phrase safety", color=AMBER).pack(anchor="w", pady=(0, 6))
        self.sw_auto = self._switch(opts, "Start listening automatically on launch", "enabled", LIME)
        self.sw_wake = self._switch(opts, "Require “Vision” first (wake word)", "wake_word", VIOLET)
        label(opts, "Say one complete command, then pause for ~1 second. "
              "Partial, uncertain, negated or short fragments (like “up”) are ignored.",
              color=DIM, size=9, wrap=390).pack(anchor="w", pady=(8, 4))
        self.voice_issues = label(opts, "", color=AMBER, size=9, wrap=390)
        self.voice_issues.pack(anchor="w")

        test = Card(left)
        test.pack(fill="x")
        tin = ctk.CTkFrame(test, fg_color="transparent")
        tin.pack(fill="x", padx=16, pady=14)
        header(tin, "Try a phrase", "Checks matching without sending OS keys", color=CYAN).pack(anchor="w", pady=(0, 8))
        row = ctk.CTkFrame(tin, fg_color="transparent")
        row.pack(fill="x")
        self.test_entry = ctk.CTkEntry(row, placeholder_text="e.g. volume up or open chrome", height=34,
                                       corner_radius=9, fg_color=FIELD, border_color=LINE, font=font(11))
        self.test_entry.pack(side="left", fill="x", expand=True)
        self.test_entry.bind("<Return>", lambda _e: self._run_test())
        ctk.CTkButton(row, text="Test", width=68, height=34, corner_radius=9, fg_color=CARD_HI,
                      hover_color="#26334c", font=font(10, bold=True), command=self._run_test).pack(
            side="left", padx=(8, 0))
        self.test_result = label(tin, "", color=MID, size=10, wrap=390)
        self.test_result.pack(anchor="w", pady=(8, 0))

        right = Card(frame)
        right.grid(row=0, column=1, sticky="nsew")
        head = ctk.CTkFrame(right, fg_color="transparent")
        head.pack(fill="x", padx=16, pady=(14, 6))
        header(head, "Command library", "Spoken phrases → OS actions", color=AMBER).pack(side="left")
        self.count_label = label(head, "", color=DIM, size=9, mono=True)
        self.count_label.pack(side="right")
        self.command_list = ScrollList(right, height=360)
        self.command_list.pack(fill="both", expand=True, padx=10)

        add = ctk.CTkFrame(right, fg_color=CARD_HI, corner_radius=12)
        add.pack(fill="x", padx=12, pady=12)
        label(add, "ADD A PHRASE", color=DIM, size=8, bold=True, mono=True).pack(anchor="w", padx=12, pady=(10, 4))
        self.new_phrase = ctk.CTkEntry(
            add, placeholder_text="comma-separated full phrases — e.g. open notes, launch notes",
            height=32, corner_radius=8, fg_color=FIELD, border_color=LINE, font=font(10))
        self.new_phrase.pack(fill="x", padx=12)
        bottom = ctk.CTkFrame(add, fg_color="transparent")
        bottom.pack(fill="x", padx=12, pady=(8, 10))
        self.new_action = ctk.CTkOptionMenu(bottom, values=["—"], width=250, height=30, corner_radius=8,
                                            fg_color=FIELD, button_color=CARD, dropdown_fg_color=CARD_HI,
                                            font=font(10), dropdown_font=font(10))
        self.new_action.pack(side="left")
        ctk.CTkButton(bottom, text="Add", width=84, height=30, corner_radius=8, fg_color=AMBER,
                      hover_color=AMBER_HOVER, text_color="#1a1206", font=font(10, bold=True),
                      command=self._add_phrase).pack(side="right")
        return frame

    def _switch(self, parent, text: str, key: str, colour: str) -> ctk.CTkSwitch:
        switch = ctk.CTkSwitch(
            parent, text=text, font=font(10), progress_color=colour,
            command=lambda: self.app.set_voice_setting(key, bool(self._switch_for(key).get())))
        switch.pack(anchor="w", pady=3)
        return switch

    def _switch_for(self, key: str) -> ctk.CTkSwitch:
        return {"enabled": self.sw_auto, "wake_word": self.sw_wake}[key]

    def _run_test(self) -> None:
        text = self.test_entry.get().strip()
        if text:
            self.app.test_phrase(text)
            self.test_entry.delete(0, "end")

    def _add_phrase(self) -> None:
        phrases = [p.strip() for p in self.new_phrase.get().split(",") if p.strip()]
        action = action_catalog.action_for(self.new_action.get(), self.app.cfg)
        if not phrases or not action:
            self.app.toast("Enter at least one phrase and choose an action.", "warn")
            return
        if self.app.add_voice_command(phrases, action):
            self.new_phrase.delete(0, "end")

    def _sync_voice(self) -> None:
        cfg = self.app.cfg
        voice = cfg.get("voice", {})
        self.sw_auto.select() if voice.get("enabled") else self.sw_auto.deselect()
        self.sw_wake.select() if voice.get("wake_word") else self.sw_wake.deselect()
        put(self.voice_issues, text="\n".join(self.app._voice_set.issues[:3]))
        self.new_action.configure(values=self._voice_labels or ["—"])
        if self.new_action.get() not in self._voice_labels and self._voice_labels:
            self.new_action.set(self._voice_labels[0])
        self._rebuild_commands(voice.get("commands", []))

    def _rebuild_commands(self, commands: list[dict[str, Any]]) -> None:
        automatic = voice_commands.app_commands(self.app.cfg.get("registered_apps", []))
        self.count_label.configure(text=f"{len(commands)} CUSTOM · {len(automatic)} APP")
        self.command_list.clear()
        if not commands and not automatic:
            label(self.command_list, "No phrases yet. Add one below.", color=MID, size=11, wrap=420).pack(
                padx=14, pady=14)
            return
        for index, entry in enumerate(commands):
            phrases = " · ".join(entry.get("phrases", []))

            def build(row, index=index, entry=entry, phrases=phrases) -> None:
                row.columnconfigure(0, weight=1)
                label(row, entry.get("label", "Command"), color=INK, size=10, bold=True).grid(
                    row=0, column=0, sticky="ew", padx=12, pady=(7, 0))
                label(row, phrases, color=MID, size=9, wrap=310).grid(
                    row=1, column=0, sticky="ew", padx=12, pady=(0, 7))
                label(row, action_catalog.label_for(entry.get("action", ""), self.app.cfg),
                      color=CYAN, size=9, bold=True).grid(row=0, column=1, rowspan=2, padx=6)
                ctk.CTkButton(row, text="✕", width=26, height=26, corner_radius=7, fg_color="transparent",
                              hover_color="#3a2228", text_color=CORAL, font=font(11),
                              command=lambda i=index: self.app.remove_voice_command(i)).grid(
                    row=0, column=2, rowspan=2, padx=(0, 8))

            self.command_list.add_row(build)

        if automatic:
            label(self.command_list, "AUTOMATIC FROM SETTINGS → APPS", color=DIM,
                  size=8, bold=True, mono=True).pack(anchor="w", padx=12, pady=(12, 4))
        for entry in automatic:
            label(self.command_list, "  /  ".join(entry["phrases"]), color=CYAN,
                  size=10, wrap=400).pack(anchor="w", padx=12, pady=3)

    def _update_voice(self, snap: dict[str, Any]) -> None:
        download = snap["download"]
        if download is not None:
            put(self.model_text, text=download["text"], color=MID)
            self.model_bar.set(download["fraction"])
            mode = "downloading"
        elif not snap["model_ready"]:
            error = snap["download_error"]
            put(self.model_text,
                text=error or "Not installed yet. Download it, or import the ZIP from the official Vosk site.",
                color=CORAL if error else MID)
            put(self.dl_btn, text="Retry download" if error else "Download model")
            mode = "missing"
        else:
            put(self.model_text, text="✓ Installed — runs 100% offline.", color=LIME)
            mode = "ready"
        if mode != self._model_mode:
            self._model_mode = mode
            self.model_bar.pack_forget()
            self.model_actions.pack_forget()
            if mode == "downloading":
                self.model_bar.pack(fill="x", pady=(0, 6))
            elif mode == "missing":
                self.model_actions.pack(fill="x")

        heard = snap["heard"]
        if heard and heard["id"] != self._heard_id:
            self._heard_id = heard["id"]
            self._render_test(heard)

    def _render_test(self, heard: dict[str, Any]) -> None:
        if heard["outcome"] == "command":
            text = (f"Would run '{heard['label']}'. Nothing was sent." if heard.get("test")
                    else f"Matched '{heard['label']}'. See Activity for the action result.")
            colour = LIME
        elif heard["outcome"] == "wake":
            text, colour = "Say “Vision” before the command.", VIOLET
        elif heard["outcome"] == "rejected":
            text, colour = heard.get("reason") or "Uncertain speech; nothing executed.", AMBER
        else:
            text, colour = "No command matches that phrase.", CORAL
        put(self.test_result, text=f"“{heard['text']}” — {text}", color=colour)


def _hand_value_text(key: str, value: float) -> str:
    if key == "sensitivity":
        mood = "Strict" if value < 0.33 else "Balanced" if value < 0.67 else "Responsive"
        return f"{mood} · {value:.2f}"
    if key == "hold_frames":
        return f"{int(round(value))} frames"
    return f"{value:.1f} s"


def _face_value_text(key: str, value: float) -> str:
    if key == "sensitivity":
        mood = "Strict" if value < 0.33 else "Balanced" if value < 0.67 else "Responsive"
        return f"{mood} · {value:.2f}"
    if key == "hold_sec":
        return f"{int(round(value * 1000))} ms"
    return f"{value:.1f} s"
