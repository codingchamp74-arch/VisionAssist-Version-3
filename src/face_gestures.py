"""
src/face_gestures.py — facial-expression gestures from MediaPipe blendshapes.

Pure logic (no camera, no MediaPipe import), so it is fully unit-testable.

    wink-left   your left eye closed, right eye open
    wink-right  your right eye closed, left eye open
    smile       both mouth corners pulled up symmetrically
    mouth-open  jaw dropped clearly
    brow-raise  both eyebrows lifted together

Neutral-face calibration
------------------------
Everyone rests differently (a slight smile, relaxed brows, half-open eyes).
``compute_baseline`` measures that resting level once; ``corrected`` removes
it and rescales so a full expression still reads as 1.0. Thresholds then
keep their meaning for every user.

False-trigger protections
-------------------------
* ``BlendshapeSmoother`` damps 1-frame webcam noise before classification.
* Both-eyes blink guard suppresses ``wink-left`` / ``wink-right`` briefly
  after a normal blink so one eye reopening slightly faster never misfires.
* ``smile`` requires BOTH corners to lift, ignoring smirks or talking pulls.
* ``filter_calibration_samples`` drops accidental blinks during calibration.

Mirroring: MediaPipe names the SUBJECT's eyes, and a mirrored image swaps
its Left/Right outputs. Read the unmirrored frame for expressions.
"""

from __future__ import annotations

from typing import Iterable, Mapping

FACE_GESTURES: tuple[str, ...] = ("wink-left", "wink-right", "smile", "mouth-open", "brow-raise")

# Mouth expressions that naturally fire while speaking a voice command.
SPEECH_SENSITIVE_GESTURES: frozenset[str] = frozenset({"mouth-open", "smile"})

FACE_LABELS: dict[str, str] = {
    "wink-left": "Left wink",
    "wink-right": "Right wink",
    "smile": "Smile",
    "mouth-open": "Open mouth",
    "brow-raise": "Raise brows",
}

FACE_CUES: dict[str, str] = {
    "wink-left": "Close your left eye deliberately",
    "wink-right": "Close your right eye deliberately",
    "smile": "Hold a clear, even smile",
    "mouth-open": "Open wide and hold",
    "brow-raise": "Lift both eyebrows together",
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

OPEN_EYE_MAX = 0.25             # opposite eye must stay clearly open for a wink
WINK_MIN_DIFF = 0.42            # gap between closed and open eye (rejects looking down)
BOTH_BLINK_MIN = 0.38           # both eyes above this = normal blink or squint
OUTER_BROW_MIN_RATIO = 0.38     # inner brow alone is not a raise
SMILE_MIN_CORNER_RATIO = 0.65   # both corners must lift (rejects smirks / talking)
WINK_HOLD_FACTOR = 0.55         # deliberate wink is shorter than smile, longer than a blink
WINK_MIN_HOLD_SEC = 0.22        # involuntary blinks (~100–150 ms) cannot fire a wink


# ── calibration & smoothing ────────────────────────────────────────────────

def filter_calibration_samples(samples: Iterable[Mapping[str, float]]) -> list[Mapping[str, float]]:
    """Drop obvious mid-calibration blinks or yawns; falls back if all were dropped."""
    rows = list(samples)
    if not rows:
        return []
    steady = [
        row for row in rows
        if not (float(row.get("eyeBlinkLeft", 0.0)) > 0.65 and float(row.get("eyeBlinkRight", 0.0)) > 0.65)
        and float(row.get("jawOpen", 0.0)) < 0.65
    ]
    return steady if len(steady) >= max(3, len(rows) // 3) else rows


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


class BlendshapeSmoother:
    """Exponential moving average over the calibration blendshapes."""

    def __init__(self, alpha: float = 0.42) -> None:
        self._alpha = min(1.0, max(0.05, float(alpha)))
        self._state: dict[str, float] | None = None

    def reset(self) -> None:
        self._state = None

    def update(self, scores: Mapping[str, float]) -> dict[str, float]:
        if self._state is None:
            self._state = {key: float(scores.get(key, 0.0)) for key in CALIBRATION_KEYS}
        else:
            a = self._alpha
            inv = 1.0 - a
            for key in CALIBRATION_KEYS:
                self._state[key] = a * float(scores.get(key, 0.0)) + inv * self._state[key]
        return dict(self._state)


def is_both_eyes_blink(scores: Mapping[str, float], baseline: Mapping[str, float] | None = None) -> bool:
    """True when both eyes are closing/blinking together (suppress trailing-edge winks)."""
    s = corrected(scores, baseline) if baseline else scores
    return float(s.get("eyeBlinkLeft", 0.0)) > BOTH_BLINK_MIN and float(s.get("eyeBlinkRight", 0.0)) > BOTH_BLINK_MIN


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
    if left > threshold("wink-left", sensitivity) and right < OPEN_EYE_MAX and (left - right) >= WINK_MIN_DIFF:
        return "wink-left"
    if right > threshold("wink-right", sensitivity) and left < OPEN_EYE_MAX and (right - left) >= WINK_MIN_DIFF:
        return "wink-right"
    if reading("mouth-open", s) > threshold("mouth-open", sensitivity):
        return "mouth-open"
    outer = min(float(s.get("browOuterUpLeft", 0.0)), float(s.get("browOuterUpRight", 0.0)))
    brow_thr = threshold("brow-raise", sensitivity)
    if reading("brow-raise", s) > brow_thr and outer > brow_thr * OUTER_BROW_MIN_RATIO:
        return "brow-raise"
    smile_l = float(s.get("mouthSmileLeft", 0.0))
    smile_r = float(s.get("mouthSmileRight", 0.0))
    smile_thr = threshold("smile", sensitivity)
    if (smile_l + smile_r) / 2 > smile_thr and min(smile_l, smile_r) > smile_thr * SMILE_MIN_CORNER_RATIO:
        return "smile"
    return None


def hold_time(gesture: str, hold_sec: float) -> float:
    if gesture.startswith("wink"):
        return max(WINK_MIN_HOLD_SEC, hold_sec * WINK_HOLD_FACTOR)
    return hold_sec


class FaceHoldGate:
    """Turns a per-frame stream of expression labels into one event per completed hold."""

    def __init__(self, hold_sec: float = 0.55, cooldown_sec: float = 1.6,
                 blink_suppress_sec: float = 0.30) -> None:
        self.hold_sec = hold_sec
        self.cooldown_sec = cooldown_sec
        self.blink_suppress_sec = max(0.0, float(blink_suppress_sec))
        self._candidate: str | None = None
        self._since = 0.0
        self._fired = False
        self._last_fire = float("-inf")
        self._suppress_winks_until = float("-inf")

    @property
    def candidate(self) -> str | None:
        return self._candidate

    def note_both_eyes_blink(self, now: float) -> None:
        """Suppress wink triggers briefly after a normal two-eye blink."""
        self._suppress_winks_until = max(self._suppress_winks_until, now + self.blink_suppress_sec)
        if self._candidate and self._candidate.startswith("wink"):
            self.reset()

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
        if gesture is not None and gesture.startswith("wink") and now < self._suppress_winks_until:
            self.reset()
            return None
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
