"""
src/vision_worker.py — camera, hand and face tracking on one background thread.

The UI never touches OpenCV or MediaPipe. The worker shares three things:

* ``snapshot()``    — a small telemetry dict (copied under a lock; cheap)
* ``frame_since()`` — the newest display frame; old frames are overwritten,
                      never queued, so the preview can't fall behind
* ``post(kind, x)`` — discrete events: "action", "error", "calibrated"

Efficiency rules applied here:
* Detectors open lazily. Hands only run when not paused; the face model only
  loads when face gestures are enabled (or while calibrating) and the mode
  is CONTROL. A missing model is remembered, not retried every frame.
* Paused mode still shows the camera but runs no detection at all.
* The raw frame is used for faces and the mirrored one for hands, with no
  extra colour conversions beyond what the detectors need.
* The HUD darkens only its own strip of the frame (no full-frame copy).
"""

from __future__ import annotations

import os
import threading
import time
from typing import Any, Callable

import cv2
import numpy as np

import config
from src import face_gestures, model_store
from src.brain import AppMode, ProfileManager
from src.camera import Camera
from src.face_detector import FaceDetector, mirror_points
from src.gesture_classifier import classify
from src.hand_detector import HandDetector, draw_landmarks
from src.theme import GESTURE_COLORS, GESTURE_LABELS

Post = Callable[[str, Any], None]

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_HUD_BAND = 76
_CALIB_KEYS = face_gestures.CALIBRATION_KEYS
_AMBER = (246, 183, 60)
_GREY = (140, 140, 150)


def ensure_hand_model(progress: model_store.ProgressFn | None = None) -> str:
    path = config.HAND_MODEL_PATH
    path = path if os.path.isabs(path) else os.path.join(_ROOT, path)
    return model_store.ensure_file(path, config.HAND_MODEL_URL, min_bytes=1_000_000,
                                   progress=progress, label="Downloading hand model")


def _bgr(hex_colour: str) -> tuple[int, int, int]:
    h = hex_colour.lstrip("#")
    return int(h[4:6], 16), int(h[2:4], 16), int(h[0:2], 16)


def _empty_telemetry() -> dict[str, Any]:
    return {
        "running": False, "status": "Camera is off", "mode": "",
        "fps": 0.0, "infer_ms": 0.0,
        "hand_seen": False, "hand_gesture": "", "hand_progress": 0.0,
        "face_seen": False, "face_scores": {}, "face_expression": None,
        "face_candidate": None, "face_progress": 0.0, "calib_left": 0.0,
    }


class _Lazy:
    """Opens a detector on first use. A failure is remembered, not retried every frame."""

    def __init__(self, detector: Any, name: str, prepare: Callable[[], None] | None = None) -> None:
        self.detector = detector
        self.name = name
        self.prepare = prepare
        self.ready = False
        self.failed = False

    def get(self, report: Callable[[str], None]) -> Any | None:
        if self.ready:
            return self.detector
        if self.failed:
            return None
        try:
            if self.prepare is not None:
                self.prepare()
            self.detector.open()
            self.ready = True
            return self.detector
        except Exception as exc:  # noqa: BLE001 - a model problem must not stop the camera
            self.failed = True
            report(f"{self.name} unavailable: {exc}")
            return None

    def close(self) -> None:
        if self.ready:
            try:
                self.detector.close()
            except Exception:  # noqa: BLE001
                pass
        self.ready = False


class VisionWorker:
    def __init__(
        self,
        brain: ProfileManager,
        app_state: dict[str, Any],
        get_cfg: Callable[[], dict[str, Any]],
        post: Post,
        *,
        camera: Callable[[], Any] | None = None,
        hands: Callable[[], Any] | None = None,
        faces: Callable[[], Any] | None = None,
        hand_model: Callable[..., Any] | None = None,
    ) -> None:
        self._brain = brain
        self._state = app_state
        self._get_cfg = get_cfg
        self._post = post
        self._make_camera = camera or (lambda: Camera(config.CAMERA_INDEX, config.CAMERA_WIDTH, config.CAMERA_HEIGHT))
        self._make_hands = hands or (lambda: HandDetector(
            max_hands=config.MAX_HANDS,
            min_detection_confidence=config.MIN_DETECTION_CONFIDENCE,
            min_tracking_confidence=config.MIN_TRACKING_CONFIDENCE,
            min_presence_confidence=config.MIN_PRESENCE_CONFIDENCE))
        self._make_faces = faces or (lambda: FaceDetector())
        self._hand_model = hand_model or ensure_hand_model
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._frame: np.ndarray | None = None
        self._seq = 0
        self._calib: dict[str, Any] | None = None
        self._telemetry = _empty_telemetry()

    # ── public API (any thread) ────────────────────────────────────────
    @property
    def running(self) -> bool:
        thread = self._thread
        return thread is not None and thread.is_alive() and not self._stop.is_set()

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            if not self._stop.is_set():
                return
            self._thread.join(timeout=2.0)  # previous session still shutting down
        self._stop.clear()
        self._set(running=True, status="Starting camera…")
        self._thread = threading.Thread(target=self._run, name="vision", daemon=True)
        self._thread.start()

    def stop(self, wait: bool = True, timeout: float = 2.0) -> None:
        self._stop.set()
        thread = self._thread
        if wait and thread is not None and thread is not threading.current_thread():
            thread.join(timeout=timeout)

    def request_calibration(self, seconds: float) -> bool:
        """Sample the resting face for ``seconds``; the result arrives as a "calibrated" event."""
        if self._calib is not None or not self.running:
            return False
        self._calib = {"until": time.monotonic() + seconds, "samples": []}
        return True

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return dict(self._telemetry)

    def frame_since(self, seq: int) -> tuple[int, np.ndarray | None]:
        """(current sequence, frame) — the frame is None when nothing new has arrived."""
        with self._lock:
            if self._frame is None or self._seq == seq:
                return seq, None
            return self._seq, self._frame

    # ── internals ──────────────────────────────────────────────────────
    def _set(self, **values: Any) -> None:
        with self._lock:
            self._telemetry.update(values)

    def _fail(self, message: str) -> None:
        self._set(status=message)
        self._post("error", message)

    def _prepare_hands(self) -> None:
        def progress(fraction: float, text: str) -> None:
            self._set(status=f"{text} · {fraction * 100:.0f}%")

        self._hand_model(progress)
        self._set(status="Live")

    def _run(self) -> None:
        cam = self._make_camera()
        hands = _Lazy(self._make_hands(), "Hand tracking", prepare=self._prepare_hands)
        faces = _Lazy(self._make_faces(), "Face tracking")
        try:
            try:
                cam.open()
            except Exception as exc:  # noqa: BLE001 - no camera is a normal state, not a crash
                self._fail(str(exc))
                return
            self._set(status="Live")
            self._loop(cam, hands, faces)
        except Exception as exc:  # noqa: BLE001 - keep the app alive, report the cause
            self._fail(f"Vision stopped: {exc}")
        finally:
            cam.release()
            hands.close()
            faces.close()
            self._set(running=False, status="Camera is off", fps=0.0, infer_ms=0.0,
                      hand_seen=False, face_seen=False, hand_progress=0.0, face_progress=0.0)

    def _loop(self, cam: Any, hands: _Lazy, faces: _Lazy) -> None:
        t0 = time.monotonic()
        last_ts = -1
        prev_thumb = False
        empty = 0
        last_tick = time.perf_counter()
        fps = 0.0

        while not self._stop.is_set():
            ok, raw = cam.read()
            if not ok or raw is None:
                time.sleep(0.005)
                continue

            tick = time.perf_counter()
            dt = tick - last_tick
            last_tick = tick
            if dt > 0:
                fps = (1.0 / dt) if fps == 0.0 else fps * 0.9 + (1.0 / dt) * 0.1

            cfg = self._get_cfg()
            face_cfg = cfg.get("face", {})
            baseline = face_cfg.get("baseline") or {}
            sensitivity = float(face_cfg.get("sensitivity", 0.5))
            mode = self._brain.mode
            calib = self._calib

            frame = cv2.flip(raw, 1) if config.MIRROR_CAMERA else raw
            ts = max(last_ts + 1, int((time.monotonic() - t0) * 1000))
            last_ts = ts
            infer_ms = 0.0

            # ── hands: display frame (mirrored), CONTROL and LAUNCH only ──
            hand_label = ""
            hand_colour = _GREY
            hand_gesture = ""
            hand_seen = False
            hand_progress = 0.0
            if mode != AppMode.PAUSED:
                detector = hands.get(self._fail)
                if detector is not None:
                    started = time.perf_counter()
                    results = detector.process(frame, ts)
                    infer_ms += (time.perf_counter() - started) * 1000.0
                    if results:
                        empty = 0
                        primary = max(results, key=lambda h: h.score)
                        result = classify(primary.landmarks, prev_thumb_out=prev_thumb)
                        prev_thumb = result.gesture == "OPEN_PALM"
                        hand_gesture = result.gesture
                        hand_seen = True
                        hand_label = GESTURE_LABELS.get(hand_gesture, hand_gesture)
                        hand_colour = _bgr(GESTURE_COLORS.get(hand_gesture, "#6ee7f9"))
                        draw_landmarks(frame, primary.landmarks, color_dot=hand_colour, color_line=(240, 240, 245))
                        fired, _ = self._brain.handle_gesture(hand_gesture, self._state)
                        if fired:
                            self._post("action", ("HAND", fired, hand_label))
                    else:
                        empty += 1
                        prev_thumb = False
                        if empty > 6:
                            self._brain.controller.reset()
                    hand_progress = self._brain.controller.progress if results else 0.0

            # ── face: raw frame (unmirrored) ───────────────────────────
            expression = None
            face_seen = False
            face_scores: dict[str, float] = {}
            face_label = ""
            face_wanted = calib is not None or (mode == AppMode.CONTROL and face_cfg.get("enabled", True))
            if face_wanted:
                detector = faces.get(self._fail)
                if detector is not None:
                    started = time.perf_counter()
                    face = detector.process(raw, ts)
                    infer_ms += (time.perf_counter() - started) * 1000.0
                    if face is not None:
                        face_seen = True
                        raw_scores = face.blendshapes
                        expression = face_gestures.classify(raw_scores, sensitivity, baseline)
                        fixed = face_gestures.corrected(raw_scores, baseline)
                        face_scores = {key: fixed.get(key, 0.0) for key in _CALIB_KEYS}
                        face_label = face_gestures.FACE_LABELS.get(expression or "", "")
                        if calib is not None:
                            calib["samples"].append({key: raw_scores.get(key, 0.0) for key in _CALIB_KEYS})
                        self._draw_face(frame, mirror_points(face.points, config.MIRROR_CAMERA))

            face_progress = 0.0
            if mode == AppMode.CONTROL:
                fired, _ = self._brain.handle_face_frame(expression, self._state)
                if fired:
                    self._post("action", ("FACE", fired, face_gestures.FACE_LABELS.get(expression or "", "")))
                face_progress = self._brain.face_progress

            # ── calibration finishes on time, not on frame count ───────
            calib_left = 0.0
            if calib is not None:
                calib_left = max(0.0, calib["until"] - time.monotonic())
                if calib_left == 0.0 and self._calib is calib:
                    self._calib = None
                    self._finish_calibration(calib["samples"])

            self._draw_hud(frame, hand_label, hand_colour, hand_progress, face_label, face_progress,
                           paused=mode == AppMode.PAUSED)
            with self._lock:
                self._frame = frame
                self._seq += 1
                self._telemetry.update(
                    fps=round(fps, 1), infer_ms=round(infer_ms, 1), mode=mode,
                    hand_seen=hand_seen, hand_gesture=hand_gesture, hand_progress=hand_progress,
                    face_seen=face_seen, face_scores=face_scores, face_expression=expression,
                    face_candidate=self._brain.face_candidate, face_progress=face_progress,
                    calib_left=calib_left,
                )

    def _finish_calibration(self, samples: list[dict[str, float]]) -> None:
        if len(samples) >= config.FACE_CALIBRATION_MIN_FRAMES:
            self._post("calibrated", {"baseline": face_gestures.compute_baseline(samples)})
        else:
            self._post("calibrated", {"error": "No face was seen during calibration. "
                                               "Face the camera and try again."})

    @staticmethod
    def _draw_face(frame: np.ndarray, points: list[tuple[float, float]]) -> None:
        h, w = frame.shape[:2]
        for index in range(0, len(points), 5):
            x, y = points[index]
            cv2.circle(frame, (int(x * w), int(y * h)), 1, (255, 233, 110), -1, cv2.LINE_AA)

    @staticmethod
    def _draw_hud(frame: np.ndarray, hand_label: str, hand_colour: tuple[int, int, int],
                  hand_progress: float, face_label: str, face_progress: float, *, paused: bool) -> None:
        h, w = frame.shape[:2]
        band = frame[h - _HUD_BAND:, :]                     # a view: only this strip is darkened
        dark = np.full_like(band, (12, 14, 18))
        cv2.addWeighted(dark, 0.7, band, 0.3, 0, dst=band)
        if paused:
            text, colour = "PAUSED — nothing is being detected", _AMBER
        elif hand_label:
            text, colour = hand_label, hand_colour
        else:
            text, colour = "No hand", _GREY
        cv2.putText(frame, text, (16, h - 44), cv2.FONT_HERSHEY_SIMPLEX, 0.75, colour, 2, cv2.LINE_AA)
        if face_label:
            cv2.putText(frame, face_label, (16, h - 16), cv2.FONT_HERSHEY_SIMPLEX, 0.55, _AMBER, 1, cv2.LINE_AA)
        progress = max(hand_progress, face_progress)
        if progress > 0:
            cv2.rectangle(frame, (0, h - 5), (int(w * min(1.0, progress)), h), colour, -1)
