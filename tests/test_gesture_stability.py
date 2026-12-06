"""Hand stability filter, cross-gesture cooldown, and calibration action lockout."""

from __future__ import annotations

import queue
import time

import numpy as np

from src import app_config, os_actions
from src.action_map import ActionController
from src.brain import ProfileManager
from src.face_detector import FaceResult
from src.gesture_classifier import HandStabilityFilter
from src.vision_worker import VisionWorker
from tests.helpers import LM, palm


def _shifted(landmarks, dx: float = 0.0, dy: float = 0.0, scale: float = 1.0):
    cx, cy = 0.5, 0.5
    return [LM(cx + (p.x - cx) * scale + dx, cy + (p.y - cy) * scale + dy, p.z) for p in landmarks]


def test_low_confidence_hand_is_rejected():
    flt = HandStabilityFilter(consensus_frames=1)
    gesture, hint = flt.evaluate(palm(), score=0.50, raw_gesture="OPEN_PALM", sensitivity=0.45)
    assert gesture == "UNKNOWN" and "confidence" in hint.lower()


def test_tiny_distant_hand_is_rejected():
    flt = HandStabilityFilter(consensus_frames=1)
    tiny = _shifted(palm(), scale=0.18)
    gesture, hint = flt.evaluate(tiny, score=0.95, raw_gesture="OPEN_PALM", sensitivity=0.45)
    assert gesture == "UNKNOWN" and "closer" in hint.lower()


def test_edge_cropped_hand_is_rejected():
    flt = HandStabilityFilter(consensus_frames=1)
    edge = _shifted(palm(), dx=-0.49)
    gesture, hint = flt.evaluate(edge, score=0.95, raw_gesture="OPEN_PALM", sensitivity=0.45)
    assert gesture == "UNKNOWN" and "center" in hint.lower()


def test_waving_hand_is_rejected_until_held_still():
    flt = HandStabilityFilter(consensus_frames=2)
    a = palm()
    b = _shifted(palm(), dx=0.18)
    assert flt.evaluate(a, score=0.95, raw_gesture="OPEN_PALM", require_still=True)[0] == "UNKNOWN"
    gesture, hint = flt.evaluate(b, score=0.95, raw_gesture="OPEN_PALM", require_still=True)
    assert gesture == "UNKNOWN" and "still" in hint.lower()
    # Now hold position b steady for 2 frames → accepted.
    assert flt.evaluate(b, score=0.95, raw_gesture="OPEN_PALM", require_still=True)[0] == "UNKNOWN"
    gesture, hint = flt.evaluate(b, score=0.95, raw_gesture="OPEN_PALM", require_still=True)
    assert gesture == "OPEN_PALM" and hint == ""


def test_cross_gesture_cooldown_blocks_relaxation_misfire():
    ctrl = ActionController(hold_frames=2, cooldown_sec=5.0, global_cooldown_sec=10.0)
    assert not ctrl.process_raw("OPEN_PALM")
    assert ctrl.process_raw("OPEN_PALM")
    # Immediately transitioning into FOUR_FINGERS while relaxing must be suppressed.
    assert not ctrl.process_raw("FOUR_FINGERS")
    assert not ctrl.process_raw("FOUR_FINGERS")


def test_disabled_hand_gesture_does_not_fire(monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr(os_actions, "execute", lambda key: (calls.append(key) or True, key))
    cfg = app_config.default_config()
    cfg["hands"]["enabled_gestures"] = ["OPEN_PALM"]
    pm = ProfileManager(cfg)
    pm.set_profile("media")
    for _ in range(15):
        pm.handle_gesture("THUMBS_UP", {})
    assert calls == []
    for _ in range(12):
        pm.handle_gesture("OPEN_PALM", {})
    assert calls == ["playpause"]


def test_calibration_pauses_os_action_firing(monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr(os_actions, "execute", lambda key: (calls.append(key) or True, key))
    cfg = app_config.default_config()
    cfg["face"]["hold_sec"] = 0.15

    class Cam:
        def open(self): pass
        def read(self):
            time.sleep(0.005)
            return True, np.zeros((480, 640, 3), dtype=np.uint8)
        def release(self): pass

    class SmilingFace:
        def open(self): pass
        def close(self): pass
        def process(self, _frame, _ts):
            return FaceResult(points=[], blendshapes={"mouthSmileLeft": 0.9, "mouthSmileRight": 0.9})

    class NoHands:
        def open(self): pass
        def close(self): pass
        def process(self, _frame, _ts): return []

    events: queue.Queue = queue.Queue()
    worker = VisionWorker(
        ProfileManager(cfg), {}, lambda: cfg, lambda k, p: events.put((k, p)),
        camera=Cam, hands=NoHands, faces=SmilingFace, hand_model=lambda _p=None: None,
    )
    worker.start()
    try:
        assert worker.request_calibration(0.35)
        time.sleep(0.28)
        assert calls == []  # Smile must NOT trigger Play/Pause while scanning baseline!
    finally:
        worker.stop()
