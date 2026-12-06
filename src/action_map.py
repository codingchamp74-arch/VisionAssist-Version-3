"""
src/action_map.py — VisionAssist v3 hand-gesture hold/cooldown gate + demo actions.

Rules: no shell commands; demo actions only mutate the shared state dict; a
gesture must hold HOLD_FRAMES consecutive frames; cooldown follows each fire;
volume-style actions re-fire every REPEAT_SEC while held. Gestures with no
demo action never fire here (they are routed to OS actions by the brain).
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Callable

import config

HOLD_FRAMES = config.HOLD_FRAMES
COOLDOWN_SEC = config.COOLDOWN_SEC
REPEAT_SEC = config.REPEAT_SEC
MAX_UNKNOWN_SKIP = config.MAX_UNKNOWN_SKIP


@dataclass
class Action:
    name: str
    description: str
    fn: Callable[[dict], None]
    repeating: bool = False


def _next_slide(state: dict) -> None:
    state["slide"] = min(state.get("slide", 1) + 1, state.get("max_slides", config.MAX_SLIDES))
    state["status_msg"] = f"➡  Slide {state['slide']}"


def _prev_slide(state: dict) -> None:
    state["slide"] = max(state.get("slide", 1) - 1, 1)
    state["status_msg"] = f"⬅  Slide {state['slide']}"


def _toggle_mode(state: dict) -> None:
    state["demo_mode"] = not state.get("demo_mode", False)
    state["status_msg"] = "🔵 Presentation Mode" if state["demo_mode"] else "⚪ Normal Mode"


def _select_item(state: dict) -> None:
    state["selected"] = not state.get("selected", False)
    state["status_msg"] = "✅ Selected" if state["selected"] else "☐ Deselected"


def _pause_resume(state: dict) -> None:
    state["paused"] = not state.get("paused", False)
    state["status_msg"] = "⏸ Paused" if state["paused"] else "▶ Resumed"


GESTURE_ACTIONS: dict[str, Action] = {
    "OPEN_PALM": Action("Toggle Mode", "Switch Presentation / Normal mode", _toggle_mode),
    "FIST": Action("Pause / Resume", "Pause or resume the demo", _pause_resume),
    "THUMBS_UP": Action("Next Slide", "Advance one demo slide", _next_slide),
    "POINTING": Action("Prev Slide", "Go back one demo slide", _prev_slide),
    "PEACE": Action("Select / Deselect", "Toggle selection state", _select_item),
}


class ActionController:
    """Hold + cooldown gate. ``progress`` drives the UI ring/bar."""

    def __init__(self, hold_frames: int = HOLD_FRAMES, cooldown_sec: float = COOLDOWN_SEC,
                 repeat_sec: float = REPEAT_SEC, global_cooldown_sec: float = 0.0) -> None:
        self.hold_frames = hold_frames
        self.cooldown_sec = cooldown_sec
        self.repeat_sec = repeat_sec
        self.global_cooldown_sec = max(0.0, float(global_cooldown_sec))
        self._hold_count: dict[str, int] = {}
        self._last_fired: dict[str, float] = {}
        self._last_any_fired: float = float("-inf")
        self._prev_gesture: str = ""
        self._unknown_streak = 0
        self._fired_this_hold = False
        self._current = ""

    @property
    def current(self) -> str:
        return self._current

    @property
    def progress(self) -> float:
        if not self._current:
            return 0.0
        if self._fired_this_hold:
            return 1.0
        return min(1.0, self._hold_count.get(self._current, 0) / max(1, self.hold_frames))

    def reset(self) -> None:
        self._hold_count = {}
        self._prev_gesture = ""
        self._current = ""
        self._unknown_streak = 0
        self._fired_this_hold = False

    def process(self, gesture: str, state: dict) -> str | None:
        action = GESTURE_ACTIONS.get(gesture)
        fired = self._gate(gesture, repeating=bool(action and action.repeating))
        if not fired or action is None:  # unmapped gestures must never fire here
            return None
        action.fn(state)
        return action.name

    def process_raw(self, gesture: str, repeating: bool = False) -> bool:
        return self._gate(gesture, repeating=repeating)

    def _gate(self, gesture: str, repeating: bool = False) -> bool:
        now = time.monotonic()
        if gesture in ("", "UNKNOWN", None):
            self._unknown_streak += 1
            if self._unknown_streak > MAX_UNKNOWN_SKIP:
                self._hold_count = {}
                self._current = ""
                self._prev_gesture = gesture
            return False
        self._unknown_streak = 0
        if gesture != self._prev_gesture:
            self._hold_count = {}
            self._fired_this_hold = False
        self._prev_gesture = gesture
        self._current = gesture
        self._hold_count[gesture] = self._hold_count.get(gesture, 0) + 1
        if self._hold_count[gesture] < self.hold_frames:
            return False
        last = self._last_fired.get(gesture, 0.0)
        if repeating:
            if not self._fired_this_hold:
                if self.global_cooldown_sec > 0 and now - self._last_any_fired < self.global_cooldown_sec:
                    return False
                self._last_fired[gesture] = now
                self._last_any_fired = now
                self._fired_this_hold = True
                return True
            if (now - last) >= self.repeat_sec:
                self._last_fired[gesture] = now
                self._last_any_fired = now
                return True
            return False
        if self._fired_this_hold or now - last < self.cooldown_sec:
            return False
        if self.global_cooldown_sec > 0 and now - self._last_any_fired < self.global_cooldown_sec:
            return False
        self._last_fired[gesture] = now
        self._last_any_fired = now
        self._fired_this_hold = True
        return True
