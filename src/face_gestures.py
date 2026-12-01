"""
src/face_gestures.py — facial-expression gestures from MediaPipe blendshapes.

Pure logic (no camera, no MediaPipe import), so it is fully unit-testable.

    wink-left   your left eye closed, right eye open
    wink-right  your right eye closed, left eye open
    smile       both mouth corners pulled up
    mouth-open  jaw dropped
    brow-raise  both eyebrows lifted

Neutral-face calibration
------------------------
Everyone rests differently (a slight smile, relaxed brows, half-open eyes).
``compute_baseline`` measures that resting level once; ``corrected`` removes
it and rescales so a full expression still reads as 1.0. Thresholds then
keep their meaning for every user.

Mirroring: MediaPipe names the SUBJECT's eyes, and a mirrored image swaps
its Left/Right outputs. Read the unmirrored frame for expressions.
"""

from __future__ import annotations

from typing import Iterable, Mapping

FACE_GESTURES: tuple[str, ...] = ("wink-left", "wink-right", "smile", "mouth-open", "brow-raise")

FACE_LABELS: dict[str, str] = {
    "wink-left": "Left wink",
    "wink-right": "Right wink",
    "smile": "Smile",
    "mouth-open": "Open mouth",
    "brow-raise": "Raise brows",
}

FACE_CUES: dict[str, str] = {
    "wink-left": "Close your left eye briefly",
    "wink-right": "Close your right eye briefly",
    "smile": "Hold a clear smile",
    "mouth-open": "Open wide and hold",
    "brow-raise": "Lift both eyebrows",
}

# Blendshapes that drive the gestures (and therefore the calibration).
CALIBRATION_KEYS: tuple[str, ...] = (
    "eyeBlinkLeft", "eyeBlinkRight", "jawOpen",
    "mouthSmileLeft", "mouthSmileRight",
    "browInnerUp", "browOuterUpLeft", "browOuterUpRight",
)

# Resting levels above this are treated as an unreliable calibration.
MAX_BASELINE = 0.5

# Base thresholds at neutral sensitivity (0.5).
GESTURE_BASE: dict[str, float] = {
    "wink-left": 0.68,
    "wink-right": 0.68,
    "smile": 0.56,
    "mouth-open": 0.62,
    "brow-raise": 0.58,
}

OPEN_EYE_MAX = 0.30          # the opposite eye must be nearly open for a wink
OUTER_BROW_MIN_RATIO = 0.38  # inner brow alone is not a raise
WINK_HOLD_FACTOR = 0.4       # a blink is short, so winks need less hold time
WINK_MIN_HOLD_SEC = 0.12


# ── calibration ────────────────────────────────────────────────────────────

def compute_baseline(samples: Iterable[Mapping[str, float]]) -> dict[str, float]:
    """Mean resting value of each calibration blendshape. Empty input → {}."""
    rows = list(samples)
    if not rows:
        return {}
    count = len(rows)
    return {
        key: round(min(MAX_BASELINE, sum(float(row.get(key, 0.0)) for row in rows) / count), 4)
        for key in CALIBRATION_KEYS
    }


def clean_baseline(raw: object) -> dict[str, float]:
    """Validate a stored baseline: known keys only, clamped to [0, MAX_BASELINE]."""
    if not isinstance(raw, Mapping):
        return {}
    cleaned: dict[str, float] = {}
    for key in CALIBRATION_KEYS:
        if key in raw:
            try:
                cleaned[key] = round(min(MAX_BASELINE, max(0.0, float(raw[key]))), 4)
            except (TypeError, ValueError):
                continue
    return cleaned


def corrected(scores: Mapping[str, float], baseline: Mapping[str, float] | None) -> dict[str, float]:
    """Remove the resting level and rescale: 0 at rest, 1 at a full expression."""
    if not baseline:
        return {key: float(value) for key, value in scores.items()}
    out: dict[str, float] = {}
    for key, value in scores.items():
        rest = min(MAX_BASELINE, float(baseline.get(key, 0.0)))
        out[key] = max(0.0, (float(value) - rest) / (1.0 - rest))
    return out


# ── thresholds & classification ────────────────────────────────────────────

def threshold_factor(sensitivity: float) -> float:
    s = min(1.0, max(0.0, float(sensitivity)))
    return 1.2 - s * 0.4


def threshold(gesture: str, sensitivity: float) -> float:
    return min(0.95, GESTURE_BASE[gesture] * threshold_factor(sensitivity))


def reading(gesture: str, scores: Mapping[str, float]) -> float:
    """The blendshape value that drives a gesture (averaged where two sides are used)."""
    if gesture == "wink-left":
        return float(scores.get("eyeBlinkLeft", 0.0))
    if gesture == "wink-right":
        return float(scores.get("eyeBlinkRight", 0.0))
    if gesture == "smile":
        return (float(scores.get("mouthSmileLeft", 0.0)) + float(scores.get("mouthSmileRight", 0.0))) / 2
    if gesture == "mouth-open":
        return float(scores.get("jawOpen", 0.0))
    if gesture == "brow-raise":
        return float(scores.get("browInnerUp", 0.0))
    raise KeyError(gesture)


def classify(scores: Mapping[str, float], sensitivity: float = 0.5,
             baseline: Mapping[str, float] | None = None) -> str | None:
    """Return the expression currently shown, or None."""
    s = corrected(scores, baseline) if baseline else scores
    left = float(s.get("eyeBlinkLeft", 0.0))
    right = float(s.get("eyeBlinkRight", 0.0))
    if left > threshold("wink-left", sensitivity) and right < OPEN_EYE_MAX:
        return "wink-left"
    if right > threshold("wink-right", sensitivity) and left < OPEN_EYE_MAX:
        return "wink-right"
    if reading("mouth-open", s) > threshold("mouth-open", sensitivity):
        return "mouth-open"
    outer = min(float(s.get("browOuterUpLeft", 0.0)), float(s.get("browOuterUpRight", 0.0)))
    if (reading("brow-raise", s) > threshold("brow-raise", sensitivity)
            and outer > threshold("brow-raise", sensitivity) * OUTER_BROW_MIN_RATIO):
        return "brow-raise"
    if reading("smile", s) > threshold("smile", sensitivity):
        return "smile"
    return None


def hold_time(gesture: str, hold_sec: float) -> float:
    if gesture.startswith("wink"):
        return max(WINK_MIN_HOLD_SEC, hold_sec * WINK_HOLD_FACTOR)
    return hold_sec


class FaceHoldGate:
    """Turns a per-frame stream of expression labels into one event per completed hold."""

    def __init__(self, hold_sec: float = 0.36, cooldown_sec: float = 1.3) -> None:
        self.hold_sec = hold_sec
        self.cooldown_sec = cooldown_sec
        self._candidate: str | None = None
        self._since = 0.0
        self._fired = False
        self._last_fire = float("-inf")

    @property
    def candidate(self) -> str | None:
        return self._candidate

    def progress(self, now: float) -> float:
        if self._candidate is None:
            return 0.0
        if self._fired:
            return 1.0
        return min(1.0, (now - self._since) / hold_time(self._candidate, self.hold_sec))

    def reset(self) -> None:
        self._candidate = None
        self._since = 0.0
        self._fired = False

    def update(self, gesture: str | None, now: float) -> str | None:
        if gesture is None:
            self.reset()
            return None
        if gesture != self._candidate:
            self._candidate = gesture
            self._since = now
            self._fired = False
        if self._fired:
            return None
        if now - self._since < hold_time(gesture, self.hold_sec):
            return None
        if now - self._last_fire < self.cooldown_sec:
            return None
        self._fired = True
        self._last_fire = now
        return gesture
