"""
src/gesture_classifier.py
-------------------------
Classifies hand gestures from MediaPipe hand landmarks.

Supported gestures
------------------
Original set:
    OPEN_PALM   – all four fingers extended + thumb free
    FIST        – all fingers clearly curled
    THUMBS_UP   – thumb up, other four fingers clearly curled
    POINTING    – index finger extended, rest clearly curled
    PEACE       – index + middle extended, ring + pinky clearly curled
    UNKNOWN     – anything ambiguous or unrecognised

Advanced set (new in this build):
    THREE_FINGERS – index + middle + ring up, pinky folded
    FOUR_FINGERS  – four fingers up, thumb tucked in
    THUMBS_DOWN   – fist with the thumb clearly pointing down
    HORNS         – index + pinky up, middle + ring folded ("rock")
    CALL_ME       – thumb + pinky up, index/middle/ring folded ("shaka")

Design: purely functional, no side-effects, easy to unit-test.

False-positive reduction strategy
----------------------------------
* Finger extension uses a *distance ratio* rather than a raw y-delta:
  a finger is extended when its tip is further from the wrist than its PIP
  joint.  This is rotation-invariant, so the hand does not have to be held
  perfectly upright for detection to work.
* Every finger uses a margin (1.06x) so a finger hovering near the joint is
  treated as folded rather than extended.
* FIST additionally requires all four fingertips to sit below their MCP
  knuckles, so a half-curled hand is not misread as a fist.
* THUMBS_UP / THUMBS_DOWN require the thumb to be both straight AND clearly
  above / below the index knuckle, which keeps a relaxed thumb from firing
  either one.
* OPEN_PALM vs FOUR_FINGERS is the hardest split, so the thumb-spread ratio
  (thumb tip distance from palm centre, normalised by palm length) carries a
  hysteresis band via `prev_thumb_out`.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Sequence

# ── Landmark indices (MediaPipe convention) ─────────────────────────────────
WRIST = 0
THUMB_CMC, THUMB_MCP, THUMB_IP, THUMB_TIP = 1, 2, 3, 4
INDEX_MCP,  INDEX_PIP,  INDEX_DIP,  INDEX_TIP  = 5,  6,  7,  8
MIDDLE_MCP, MIDDLE_PIP, MIDDLE_DIP, MIDDLE_TIP = 9,  10, 11, 12
RING_MCP,   RING_PIP,   RING_DIP,   RING_TIP   = 13, 14, 15, 16
PINKY_MCP,  PINKY_PIP,  PINKY_DIP,  PINKY_TIP  = 17, 18, 19, 20

# ── Tuning constants ─────────────────────────────────────────────────────────
# A finger is extended when tip-to-wrist distance exceeds PIP-to-wrist by this.
EXTEND_RATIO: float = 1.06

# FIST requires tips below MCP knuckles by this margin (normalised units).
CURL_MCP_MARGIN: float = 0.02

# Thumb must point this far up (negative) or down (positive), measured from
# the thumb MCP to the thumb tip in palm lengths, for THUMBS_UP/THUMBS_DOWN.
THUMB_DIR_MARGIN: float = 0.30

# The thumb must stick out at least this far (MCP → tip, in palm lengths) to
# count as deliberately extended for a thumbs pose.
THUMB_LENGTH_MIN: float = 0.38

# Thumb tip distance from palm centre, as a fraction of palm length, above
# which the thumb counts as "spread".  Separates OPEN_PALM from FOUR_FINGERS.
THUMB_SPREAD_THRESHOLD: float = 0.50

# Hysteresis half-band applied to THUMB_SPREAD_THRESHOLD.
THUMB_SPREAD_HYSTERESIS: float = 0.05



@dataclass(frozen=True)
class GestureResult:
    gesture: str
    fingers_up: list[bool]      # [thumb, index, middle, ring, pinky]
    thumb_score: float = 0.0    # thumb spread ratio (diagnostic)
    thumb_rise: float = 0.0     # thumb height above index knuckle (diagnostic)
    extended: int = 0           # how many of the four fingers are up


# ── Low-level geometry helpers ───────────────────────────────────────────────

def _pt(lm: Any, i: int) -> tuple[float, float, float]:
    p = lm[i]
    return (float(p.x), float(p.y), float(getattr(p, "z", 0.0) or 0.0))


def _dist(a: tuple[float, float, float], b: tuple[float, float, float]) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1], (a[2] - b[2]) * 0.9)


def _finger_extended(lm: Any, tip: int, pip: int) -> bool:
    """Rotation-invariant extension test: tip further from wrist than PIP."""
    wrist = _pt(lm, WRIST)
    return _dist(wrist, _pt(lm, tip)) > _dist(wrist, _pt(lm, pip)) * EXTEND_RATIO


def _finger_curled_past_mcp(lm: Any, tip: int, mcp: int) -> bool:
    """True when the fingertip is clearly below its MCP knuckle."""
    return _pt(lm, tip)[1] > (_pt(lm, mcp)[1] + CURL_MCP_MARGIN)


# ── Thumb helpers ────────────────────────────────────────────────────────────

def _palm_scale(lm: Any) -> float:
    """Wrist → middle-MCP distance. Normalises all other measurements."""
    return _dist(_pt(lm, WRIST), _pt(lm, MIDDLE_MCP)) or 1e-6


def _palm_centre(lm: Any) -> tuple[float, float, float]:
    a, b = _pt(lm, INDEX_MCP), _pt(lm, PINKY_MCP)
    return ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2, (a[2] + b[2]) / 2)


def _thumb_spread(lm: Any) -> float:
    """Thumb tip distance from palm centre, in palm-length units."""
    return _dist(_pt(lm, THUMB_TIP), _palm_centre(lm)) / _palm_scale(lm)


def _thumb_length(lm: Any) -> float:
    """Thumb MCP → thumb tip distance, in palm-length units."""
    return _dist(_pt(lm, THUMB_MCP), _pt(lm, THUMB_TIP)) / _palm_scale(lm)


def _thumb_dir_y(lm: Any) -> float:
    """
    Signed vertical direction of the thumb (MCP → tip), in palm lengths.
    Negative → pointing up (THUMBS_UP).  Positive → pointing down (THUMBS_DOWN).
    """
    return (_pt(lm, THUMB_TIP)[1] - _pt(lm, THUMB_MCP)[1]) / _palm_scale(lm)


def _thumb_rise(lm: Any) -> float:
    """
    Signed height of the thumb tip above the index knuckle, in palm lengths.
    Positive → thumb above.  Negative → below.
    """
    return (_pt(lm, INDEX_MCP)[1] - _pt(lm, THUMB_TIP)[1]) / _palm_scale(lm)


# ── MCP-curl checks for the four non-thumb fingers ───────────────────────────
_FINGER_TIP_MCP = [
    (INDEX_TIP,  INDEX_MCP),
    (MIDDLE_TIP, MIDDLE_MCP),
    (RING_TIP,   RING_MCP),
    (PINKY_TIP,  PINKY_MCP),
]


def _four_fingers_clearly_curled(lm: Any) -> bool:
    """All four non-thumb fingertips clearly below their MCP knuckles."""
    return all(_finger_curled_past_mcp(lm, t, m) for t, m in _FINGER_TIP_MCP)


def count_fingers(
    lm: Any,
    thumb_out: bool = False,
    thumb_raised: bool = False,
) -> list[bool]:
    """
    Returns [thumb, index, middle, ring, pinky] where True means extended.
    The thumb flag comes from the caller (spread / raised / shaka pose).
    """
    return [
        bool(thumb_out or thumb_raised),
        _finger_extended(lm, INDEX_TIP,  INDEX_PIP),
        _finger_extended(lm, MIDDLE_TIP, MIDDLE_PIP),
        _finger_extended(lm, RING_TIP,   RING_PIP),
        _finger_extended(lm, PINKY_TIP,  PINKY_PIP),
    ]


# ── Main classifier ──────────────────────────────────────────────────────────

def classify(
    landmarks: Sequence[Any],
    handedness: str = "right",
    prev_thumb_out: bool = False,
) -> GestureResult:
    """
    Classify a hand pose from MediaPipe landmarks.

    Parameters
    ----------
    landmarks    : list of NormalizedLandmark (has .x, .y attributes)
    handedness   : 'right' or 'left' (kept for API compatibility)
    prev_thumb_out : previous-frame palm flag, used as hysteresis so
                   OPEN_PALM and FOUR_FINGERS do not flicker on the threshold

    Returns
    -------
    GestureResult with .gesture, .fingers_up, .thumb_score, .thumb_rise,
    .extended
    """
    lm = landmarks

    index  = _finger_extended(lm, INDEX_TIP,  INDEX_PIP)
    middle = _finger_extended(lm, MIDDLE_TIP, MIDDLE_PIP)
    ring   = _finger_extended(lm, RING_TIP,   RING_PIP)
    pinky  = _finger_extended(lm, PINKY_TIP,  PINKY_PIP)
    extended = int(index) + int(middle) + int(ring) + int(pinky)

    # ── thumb state ────────────────────────────────────────────────────────
    thumb_score  = _thumb_spread(lm)
    band         = (
        THUMB_SPREAD_THRESHOLD - THUMB_SPREAD_HYSTERESIS
        if prev_thumb_out
        else THUMB_SPREAD_THRESHOLD + THUMB_SPREAD_HYSTERESIS
    )
    thumb_spread = thumb_score > band
    thumb_rise   = _thumb_rise(lm)

    # Thumbs up / down is decided by the direction the thumb *points*, and
    # requires it to be genuinely extended.  Distance-from-wrist is useless
    # here because a down-pointing thumb travels back toward the wrist.
    thumb_long   = _thumb_length(lm) > THUMB_LENGTH_MIN
    thumb_dir    = _thumb_dir_y(lm)
    thumb_raised = thumb_long and thumb_dir < -THUMB_DIR_MARGIN
    thumb_lowered= thumb_long and thumb_dir >  THUMB_DIR_MARGIN
    thumb_free   = thumb_spread or thumb_raised

    fingers = [
        bool(thumb_free),
        index, middle, ring, pinky,
    ]

    # ── Rule-based classification (strictest rules first) ──────────────────
    if extended == 0:
        if thumb_raised:
            gesture = "THUMBS_UP"
        elif thumb_lowered:
            gesture = "THUMBS_DOWN"
        elif _four_fingers_clearly_curled(lm):
            gesture = "FIST"
        else:
            gesture = "UNKNOWN"

    elif extended == 4:
        gesture = "OPEN_PALM" if thumb_free else "FOUR_FINGERS"

    elif extended == 3:
        if index and middle and ring and not pinky:
            gesture = "THREE_FINGERS"
        elif index and middle and pinky and not ring:
            gesture = "UNKNOWN"          # close to palm / ambiguous
        else:
            gesture = "UNKNOWN"

    elif extended == 2:
        if index and middle and not ring and not pinky:
            gesture = "PEACE"
        elif index and pinky and not middle and not ring:
            gesture = "HORNS"
        else:
            gesture = "UNKNOWN"

    elif extended == 1:
        if index:
            gesture = "POINTING"
        elif pinky and thumb_free:
            gesture = "CALL_ME"
        else:
            gesture = "UNKNOWN"

    else:
        gesture = "UNKNOWN"

    return GestureResult(
        gesture=gesture,
        fingers_up=fingers,
        thumb_score=thumb_score,
        thumb_rise=thumb_rise,
        extended=extended,
    )


# ── Runtime calibration & anti-false-trigger filter ──────────────────────────

@dataclass(frozen=True)
class HandThresholds:
    min_confidence: float
    min_palm_scale: float
    max_motion: float       # palm-lengths of centre movement allowed per frame
    edge_margin: float


def hand_thresholds(sensitivity: float = 0.45) -> HandThresholds:
    """
    Map 0..1 sensitivity into runtime hand-quality thresholds.

    0.0 → strict (rejects noisy, small or jittery detections)
    0.5 → balanced
    1.0 → responsive (accepts smaller / faster hands)
    """
    s = min(1.0, max(0.0, float(sensitivity)))
    return HandThresholds(
        min_confidence=round(0.84 - s * 0.24, 3),
        min_palm_scale=round(0.11 - s * 0.06, 3),
        max_motion=round(0.14 + s * 0.22, 3),
        edge_margin=0.05,
    )


class HandStabilityFilter:
    """
    Rejects accidental hand gestures caused by shadows, distant hands,
    hands entering the frame edge, waving across the desk, or 1-frame blips.

    Returns ``(accepted_gesture, hint_message)`` for each frame with a hand.
    When rejected, ``accepted_gesture`` is ``"UNKNOWN"`` and ``hint_message``
    explains what the user can adjust (shown in the calibration view & HUD).
    """

    def __init__(self, consensus_frames: int = 2) -> None:
        self._consensus_frames = max(1, int(consensus_frames))
        self._prev_center: tuple[float, float] | None = None
        self._pending: str = ""
        self._streak: int = 0

    def reset(self) -> None:
        self._prev_center = None
        self._pending = ""
        self._streak = 0

    def evaluate(
        self,
        landmarks: Sequence[Any],
        score: float,
        raw_gesture: str,
        *,
        sensitivity: float = 0.45,
        require_still: bool = True,
    ) -> tuple[str, str]:
        limits = hand_thresholds(sensitivity)
        cx, cy, _ = _palm_centre(landmarks)
        scale = _palm_scale(landmarks)

        prev = self._prev_center
        self._prev_center = (cx, cy)

        if score < limits.min_confidence:
            self._pending = ""
            self._streak = 0
            return "UNKNOWN", "Low confidence"

        if scale < limits.min_palm_scale:
            self._pending = ""
            self._streak = 0
            return "UNKNOWN", "Move hand closer"

        m = limits.edge_margin
        if cx < m or cx > (1.0 - m) or cy < m or cy > (1.0 - m):
            self._pending = ""
            self._streak = 0
            return "UNKNOWN", "Center hand in view"

        if require_still and prev is not None:
            motion = math.hypot(cx - prev[0], cy - prev[1]) / max(scale, 1e-6)
            if motion > limits.max_motion:
                self._pending = ""
                self._streak = 0
                return "UNKNOWN", "Hold hand still"

        if raw_gesture in ("", "UNKNOWN"):
            self._pending = ""
            self._streak = 0
            return "UNKNOWN", ""

        if raw_gesture == self._pending:
            self._streak += 1
        else:
            self._pending = raw_gesture
            self._streak = 1

        if self._streak < self._consensus_frames:
            return "UNKNOWN", ""

        return raw_gesture, ""
