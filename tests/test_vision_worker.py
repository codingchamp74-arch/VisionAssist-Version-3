"""
The vision worker with fake camera and detectors: no hardware, no MediaPipe.

Covers the behaviour users depend on: a held expression runs its bound action,
paused mode runs no detection, calibration returns a baseline, and camera
failures are reported instead of crashing the app.
"""

from __future__ import annotations

import queue
import time

import numpy as np
import pytest

from src import app_config, os_actions
from src.brain import ProfileManager
from src.face_detector import FaceResult
from src.vision_worker import VisionWorker


class FakeCamera:
    def __init__(self, fail: str | None = None) -> None:
        self.fail = fail
        self.released = False

    def open(self) -> None:
        if self.fail:
            raise RuntimeError(self.fail)

    def read(self):
        time.sleep(0.002)
        return True, np.zeros((480, 640, 3), dtype=np.uint8)

    def release(self) -> None:
        self.released = True


class FakeHands:
    def __init__(self) -> None:
        self.calls = 0
        self.opened = False

    def open(self) -> None:
        self.opened = True

    def close(self) -> None:
        pass

    def process(self, frame, timestamp_ms):
        self.calls += 1
        return []


class FakeFaces:
    def __init__(self, scores: dict[str, float] | None = None, present: bool = True) -> None:
        self.scores = dict(scores or {})
        self.present = present
        self.calls = 0
        self.opened = False

    def open(self) -> None:
        self.opened = True

    def close(self) -> None:
        pass

    def process(self, frame, timestamp_ms):
        self.calls += 1
        if not self.present:
            return None
        return FaceResult(points=[], blendshapes=dict(self.scores))


def build(*, cfg=None, camera=None, hands=None, faces=None):
    cfg = cfg if cfg is not None else app_config.default_config()
    events: queue.Queue = queue.Queue()
    brain = ProfileManager(cfg)
    worker = VisionWorker(
        brain, {}, lambda: cfg, lambda kind, payload: events.put((kind, payload)),
        camera=lambda: camera or FakeCamera(),
        hands=lambda: hands or FakeHands(),
        faces=lambda: faces or FakeFaces(),
        hand_model=lambda progress=None: None,
    )
    return worker, brain, events


def wait_for(predicate, timeout: float = 5.0) -> bool:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if predicate():
            return True
        time.sleep(0.01)
    return False


def next_event(events: queue.Queue, kind: str, timeout: float = 5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        try:
            name, payload = events.get(timeout=0.05)
        except queue.Empty:
            continue
        if name == kind:
            return payload
    return None


SMILE = {"mouthSmileLeft": 0.9, "mouthSmileRight": 0.9}


def test_a_held_smile_runs_its_bound_action_and_reports_it(monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr(os_actions, "execute", lambda key: (calls.append(key) or True, key))
    worker, _brain, events = build(faces=FakeFaces(SMILE))
    worker.start()
    try:
        assert wait_for(lambda: calls), "the held smile never fired"
    finally:
        worker.stop()
    assert calls == ["playpause"]          # media profile: smile → play / pause
    payload = next_event(events, "action", timeout=1.0)
    assert payload is not None and payload[0] == "FACE"


def test_paused_mode_runs_no_detection_but_keeps_the_camera_live():
    hands, faces = FakeHands(), FakeFaces(SMILE)
    worker, brain, _events = build(hands=hands, faces=faces)
    brain.set_mode("PAUSED")
    worker.start()
    try:
        assert wait_for(lambda: worker.snapshot()["fps"] > 0), "camera frames never arrived"
        time.sleep(0.15)
    finally:
        worker.stop()
    assert hands.calls == 0 and faces.calls == 0
    assert not hands.opened and not faces.opened


def test_calibration_measures_the_resting_face():
    worker, _brain, events = build(faces=FakeFaces({"mouthSmileLeft": 0.42, "mouthSmileRight": 0.42}))
    worker.start()
    try:
        assert wait_for(lambda: worker.snapshot()["fps"] > 0)
        assert worker.request_calibration(0.3)
        payload = next_event(events, "calibrated")
    finally:
        worker.stop()
    assert payload is not None and "baseline" in payload
    assert payload["baseline"]["mouthSmileLeft"] == pytest.approx(0.42, abs=0.01)


def test_calibration_without_a_face_reports_a_helpful_error():
    worker, _brain, events = build(faces=FakeFaces(present=False))
    worker.start()
    try:
        assert wait_for(lambda: worker.snapshot()["fps"] > 0)
        worker.request_calibration(0.2)
        payload = next_event(events, "calibrated")
    finally:
        worker.stop()
    assert payload is not None and "No face" in payload["error"]


def test_a_missing_camera_is_reported_not_raised():
    worker, _brain, events = build(camera=FakeCamera(fail="No webcam found"))
    worker.start()
    message = next_event(events, "error")
    assert message is not None and "No webcam" in message
    assert wait_for(lambda: not worker.running)


def test_calibration_cannot_start_while_the_camera_is_off():
    worker, _brain, _events = build()
    assert worker.request_calibration(1.0) is False


def test_latest_frame_is_published_with_a_sequence_number():
    worker, _brain, _events = build()
    worker.start()
    try:
        assert wait_for(lambda: worker.frame_since(-1)[1] is not None)
        seq, frame = worker.frame_since(-1)
        assert seq >= 1 and frame.shape == (480, 640, 3)
    finally:
        worker.stop()
