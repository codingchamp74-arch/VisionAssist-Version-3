"""
src/brain.py — the one dispatcher for hands, face, voice and buttons.

Modes: CONTROL (profile actions) · LAUNCH (open registered apps) · PAUSED (nothing).
Action strings: "media:<key>" (OS keys) · "launch:<app>" · "demo:<name>".

Preview mode (settings.preview_mode) runs the whole pipeline — gestures, holds,
voice matching, activity log — but never sends keys or launches anything, so a
new user can calibrate safely.

Thread-safety: the vision worker and the UI both call in; every public method
takes one re-entrant lock, so state changes are never interleaved.
"""

from __future__ import annotations

import threading
import time
from typing import Any

import config
from src import launcher, os_actions
from src.action_map import GESTURE_ACTIONS, ActionController
from src.face_gestures import FACE_GESTURES, SPEECH_SENSITIVE_GESTURES, FaceHoldGate


class AppMode:
    LAUNCH = "LAUNCH"
    CONTROL = "CONTROL"
    PAUSED = "PAUSED"


def _demo_action(name: str):
    return next((action for action in GESTURE_ACTIONS.values() if action.name == name), None)


class ProfileManager:
    """Kept under its historic name so existing imports keep working."""

    def __init__(self, cfg: dict[str, Any]) -> None:
        self._lock = threading.RLock()
        self._cfg = cfg
        self._mode = AppMode.CONTROL
        self._profile = cfg.get("active_profile", "demo")
        self._controller = self._make_hand_controller(cfg)
        self._launch_map = launcher.get_launch_map(cfg)
        self._face_gate = self._make_face_gate(cfg)
        self._face_progress = 0.0
        self._last_voice: tuple[str, float] = ("", float("-inf"))
        self._cache: dict[tuple, Any] = {}

    # ── read-only state ────────────────────────────────────────────────
    @property
    def mode(self) -> str:
        return self._mode

    @property
    def profile(self) -> str:
        return self._profile

    @property
    def cfg(self) -> dict[str, Any]:
        return self._cfg

    @property
    def controller(self) -> ActionController:
        return self._controller

    @property
    def preview(self) -> bool:
        return bool(self._cfg.get("settings", {}).get("preview_mode", False))

    @property
    def face_progress(self) -> float:
        return self._face_progress

    @property
    def face_candidate(self) -> str | None:
        return self._face_gate.candidate

    # ── modes & profiles ───────────────────────────────────────────────
    def set_mode(self, mode: str) -> None:
        if mode not in (AppMode.LAUNCH, AppMode.CONTROL, AppMode.PAUSED):
            raise ValueError(f"Unknown mode: {mode}")
        with self._lock:
            self._mode = mode
            self._reset_gates()
            self._cache.clear()

    def toggle_pause(self) -> str:
        with self._lock:
            self.set_mode(AppMode.CONTROL if self._mode == AppMode.PAUSED else AppMode.PAUSED)
            return self._mode

    def set_profile(self, name: str) -> bool:
        with self._lock:
            if name not in self._cfg.get("profiles", {}):
                return False
            self._profile = name
            self._controller = self._make_hand_controller(self._cfg)
            self._face_gate.reset()
            self._cache.clear()
            return True

    def available_profiles(self) -> list[str]:
        return list(self._cfg.get("profiles", {}).keys())

    def auto_select_profile(self, exe: str | None = None) -> str | None:
        """Switch to the profile mapped to the foreground app. Pass ``exe`` to avoid a second lookup."""
        with self._lock:
            if not self._cfg.get("settings", {}).get("auto_profile_enabled", True):
                return None
            if exe is None:
                exe = os_actions.get_active_exe()
            if not exe:
                return None
            target = self._cfg.get("auto_profile", {}).get(exe)
            if target and target != self._profile and self.set_profile(target):
                return target
            return None

    def reload_config(self, cfg: dict[str, Any]) -> None:
        with self._lock:
            self._cfg = cfg
            self._launch_map = launcher.get_launch_map(cfg)
            self._controller = self._make_hand_controller(cfg)
            self._face_gate = self._make_face_gate(cfg)
            profiles = cfg.get("profiles", {})
            if self._profile not in profiles:
                fallback = cfg.get("active_profile", "demo")
                self._profile = fallback if fallback in profiles else next(iter(profiles), "demo")
            self._cache.clear()

    def _reset_gates(self) -> None:
        self._controller.reset()
        self._face_gate.reset()
        self._face_progress = 0.0

    # ── hand gestures ──────────────────────────────────────────────────
    @staticmethod
    def _make_hand_controller(cfg: dict[str, Any]) -> ActionController:
        hands = cfg.get("hands", {}) if isinstance(cfg.get("hands"), dict) else {}
        return ActionController(
            hold_frames=int(hands.get("hold_frames", config.HOLD_FRAMES)),
            cooldown_sec=float(hands.get("cooldown_sec", config.COOLDOWN_SEC)),
            repeat_sec=config.REPEAT_SEC,
            global_cooldown_sec=config.HAND_GLOBAL_COOLDOWN_SEC,
        )

    def handle_gesture(self, gesture: str, app_state: dict[str, Any]) -> tuple[str | None, str | None]:
        with self._lock:
            if self._mode == AppMode.PAUSED:
                self._controller.process_raw(gesture)
                return None, None
            hands_cfg = self._cfg.get("hands")
            if isinstance(hands_cfg, dict):
                if not hands_cfg.get("enabled", True):
                    self._controller.reset()
                    return None, None
                enabled = hands_cfg.get("enabled_gestures")
                if enabled is not None and gesture not in ("", "UNKNOWN") and gesture not in enabled:
                    self._controller.reset()
                    return None, None
            if self._mode == AppMode.LAUNCH:
                return self._handle_launch(gesture, app_state)
            return self._handle_control(gesture, app_state)

    def _handle_launch(self, gesture: str, app_state: dict[str, Any]) -> tuple[str | None, str | None]:
        entry = self._launch_map.get(gesture)
        if entry is None:
            self._controller.process_raw(gesture)
            return None, None
        if not self._controller.process_raw(gesture):
            return None, None
        return self._run_launch(entry, app_state)

    def _handle_control(self, gesture: str, app_state: dict[str, Any]) -> tuple[str | None, str | None]:
        profile = self._cfg.get("profiles", {}).get(self._profile, {})
        action_str = profile.get("gesture_actions", {}).get(gesture)
        if not action_str:
            self._controller.process(gesture, app_state)
            return None, None
        kind, _, value = action_str.partition(":")
        if kind == "demo":
            fired = self._controller.process(gesture, app_state)
            return fired, (app_state.get("status_msg") if fired else None)
        repeating = kind == "media" and os_actions.is_repeating(value)
        if not self._controller.process_raw(gesture, repeating=repeating):
            return None, None
        return self.execute_action(action_str, app_state)

    # ── face expressions ───────────────────────────────────────────────
    @staticmethod
    def _make_face_gate(cfg: dict[str, Any]) -> FaceHoldGate:
        face = cfg.get("face", {})
        return FaceHoldGate(hold_sec=float(face.get("hold_sec", 0.55)),
                            cooldown_sec=float(face.get("cooldown_sec", 1.6)),
                            blink_suppress_sec=config.FACE_BLINK_SUPPRESS_SEC)

    def face_enabled_gestures(self) -> list[str]:
        enabled = set(self._cfg.get("face", {}).get("enabled_gestures", FACE_GESTURES))
        return [g for g in FACE_GESTURES if g in enabled]

    def handle_face_frame(self, gesture: str | None, app_state: dict[str, Any],
                          now: float | None = None, *, both_eyes_blink: bool = False,
                          speaking: bool = False) -> tuple[str | None, str | None]:
        """One expression label per camera frame → optional (label, feedback)."""
        now = time.monotonic() if now is None else now
        with self._lock:
            face = self._cfg.get("face", {})
            if not face.get("enabled", True) or self._mode != AppMode.CONTROL:
                self._face_gate.reset()
                self._face_progress = 0.0
                return None, None
            if both_eyes_blink:
                self._face_gate.note_both_eyes_blink(now)
            if speaking and face.get("suppress_while_speaking", True) and gesture in SPEECH_SENSITIVE_GESTURES:
                gesture = None
            action = self._face_action_for(gesture) if gesture in self.face_enabled_gestures() else None
            fired = self._face_gate.update(gesture if action else None, now)
            self._face_progress = self._face_gate.progress(now) if action else 0.0
            if not fired or action is None:
                return None, None
            return self.execute_action(action, app_state)

    def _face_action_for(self, gesture: str | None) -> str | None:
        if not gesture:
            return None
        return self._cfg.get("profiles", {}).get(self._profile, {}).get("face_actions", {}).get(gesture)

    def current_face_mapping(self) -> dict[str, str]:
        key = ("face", self._mode, self._profile)
        if key not in self._cache:
            bindings = self._cfg.get("profiles", {}).get(self._profile, {}).get("face_actions", {})
            self._cache[key] = {g: self.action_label(bindings[g]) for g in FACE_GESTURES if g in bindings}
        return self._cache[key]

    # ── voice, buttons and shared execution ────────────────────────────
    def handle_voice(self, action: str, app_state: dict[str, Any],
                     now: float | None = None) -> tuple[str | None, str | None]:
        now = time.monotonic() if now is None else now
        with self._lock:
            if self._mode == AppMode.PAUSED:
                return None, "Paused — voice command ignored"
            if self._mode == AppMode.LAUNCH and not action.startswith("launch:"):
                msg = "Launch mode only opens apps — switch to Control for this command"
                app_state["status_msg"] = msg
                return None, msg
            last_action, last_at = self._last_voice
            if action == last_action and now - last_at < config.VOICE_COOLDOWN_SEC:
                return None, None  # the same command heard again (partial + final, or repeat)
            self._last_voice = (action, now)
            return self.execute_action(action, app_state)

    def trigger(self, action: str, app_state: dict[str, Any]) -> tuple[str | None, str | None]:
        """Run an action from a button. Works in every mode: a click is an explicit request."""
        with self._lock:
            return self.execute_action(action, app_state)

    def execute_action(self, action: str, app_state: dict[str, Any]) -> tuple[str | None, str | None]:
        kind, _, value = action.partition(":")
        with self._lock:
            if kind == "media":
                return self._run_media(value, app_state)
            if kind == "launch":
                entry = next((a for a in self._cfg.get("registered_apps", []) if a["name"] == value), None)
                if entry is None:
                    msg = f"⚠ App '{value}' is not in your list"
                    app_state["status_msg"] = msg
                    return None, msg
                return self._run_launch(entry, app_state)
            if kind == "demo":
                demo = _demo_action(value)
                if demo is None:
                    msg = f"⚠ Unknown demo action '{value}'"
                    app_state["status_msg"] = msg
                    return None, msg
                demo.fn(app_state)
                return demo.name, app_state.get("status_msg", "")
            msg = f"⚠ Unsupported action '{action}'"
            app_state["status_msg"] = msg
            return None, msg

    def _run_media(self, key: str, app_state: dict[str, Any]) -> tuple[str | None, str | None]:
        label = os_actions.get_label(key)
        if self.preview:
            msg = f"👁 Preview · {label} (not sent)"
            app_state["status_msg"] = msg
            return label, msg
        ok, result = os_actions.execute(key)
        msg = f"🎵 {result}" if ok else f"⚠ {result}"
        app_state["status_msg"] = msg
        return (result if ok else None), msg

    def _run_launch(self, entry: dict[str, Any], app_state: dict[str, Any]) -> tuple[str | None, str | None]:
        name = entry["name"]
        if self.preview:
            msg = f"👁 Preview · open {name} (not launched)"
            app_state["status_msg"] = msg
            return name, msg
        ok, msg = launcher.launch(entry)
        app_state["status_msg"] = msg
        return (name if ok else None), msg

    def action_label(self, action: str) -> str:
        kind, _, value = action.partition(":")
        if kind == "media":
            return os_actions.get_label(value)
        if kind == "launch":
            return f"Open {value}"
        if kind == "demo":
            return f"Demo · {value}"
        return action

    def current_mapping_summary(self) -> dict[str, str]:
        """{hand gesture: label} for the current mode and profile (cached)."""
        key = ("hand", self._mode, self._profile)
        if key in self._cache:
            return self._cache[key]
        if self._mode == AppMode.LAUNCH:
            summary = {g: app["name"] for g, app in self._launch_map.items()}
        elif self._mode == AppMode.PAUSED:
            summary = {}
        else:
            summary = {}
            profile = self._cfg.get("profiles", {}).get(self._profile, {})
            for gesture, action_str in profile.get("gesture_actions", {}).items():
                kind, _, value = action_str.partition(":")
                if kind == "demo":
                    summary[gesture] = value
                elif kind == "launch":
                    summary[gesture] = f"Launch: {value}"
                else:
                    summary[gesture] = self.action_label(action_str)
        order = ["OPEN_PALM", "FIST", "THUMBS_UP", "THUMBS_DOWN", "POINTING",
                 "PEACE", "THREE_FINGERS", "FOUR_FINGERS", "HORNS", "CALL_ME"]
        summary = {g: summary[g] for g in order if g in summary}
        self._cache[key] = summary
        return summary
