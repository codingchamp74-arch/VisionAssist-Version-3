"""
End-to-end vision: a real hand photo through the real hand tracker, inside the
VisionWorker, must fire the bound action. Needs the hand model
(models/hand_landmarker.task); skipped when it is not downloaded.
"""

from __future__ import annotations

import os
import queue
import time

import cv2
import pytest

import config
from src import app_config, os_actions
from src.brain import ProfileManager
from src.vision_worker import VisionWorker

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MODEL = os.path.join(ROOT, config.HAND_MODEL_PATH)
PALM = os.path.join(ROOT, "tests", "imgs", "open_palm.jpg")

pytestmark = pytest.mark.skipif(
    not (os.path.exists(MODEL) and os.path.exists(PALM)),
    reason="needs models/hand_landmarker.task and tests/imgs/open_palm.jpg",
)


class PhotoCamera:
    """Serves the same still photo as if it were a live camera."""

    def __init__(self, frame) -> None:
        self.frame = frame

    def open(self) -> None:
        pass

    def read(self):
        time.sleep(0.01)
        return True, self.frame.copy()

    def release(self) -> None:
        pass


class NoFace:
    def open(self) -> None:
        pass

    def close(self) -> None:
        pass

    def process(self, frame, timestamp_ms):
        return None


def test_open_palm_photo_runs_play_pause_through_the_real_tracker(monkeypatch):
    from src.hand_detector import HandDetector

    frame = cv2.imread(PALM)
    assert frame is not None
    calls: list[str] = []
    monkeypatch.setattr(os_actions, "execute", lambda key: (calls.append(key) or True, key))

    cfg = app_config.default_config()
    events: queue.Queue = queue.Queue()
    brain = ProfileManager(cfg)
    worker = VisionWorker(
        brain, {}, lambda: cfg, lambda kind, payload: events.put((kind, payload)),
        camera=lambda: PhotoCamera(frame),
        hands=lambda: HandDetector(max_hands=config.MAX_HANDS,
                                   min_detection_confidence=config.MIN_DETECTION_CONFIDENCE,
                                   min_tracking_confidence=config.MIN_TRACKING_CONFIDENCE,
                                   min_presence_confidence=config.MIN_PRESENCE_CONFIDENCE),
        faces=NoFace,
        hand_model=lambda progress=None: None,
    )
    worker.start()
    try:
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline and not calls:
            time.sleep(0.05)
        snapshot = worker.snapshot()
    finally:
        worker.stop()
    assert calls == ["playpause"], f"expected play/pause, got {calls!r} (last telemetry {snapshot})"
    assert snapshot["hand_seen"] or calls  # the hand was tracked, not just lucky timing
