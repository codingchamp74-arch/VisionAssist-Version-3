"""
src/vision_worker.py — camera, hand and face tracking on one background thread.

The UI never touches OpenCV or MediaPipe. The worker shares three things:

* ``snapshot()``    — a small telemetry dict (copied under a lock; cheap)
* ``frame_since()`` — the newest display frame; old frames are overwritten,
                      never queued, so the preview can't fall behind
* ``post(kind, x)`` — discrete events: "action", "error", "calibrated"

Calibration & stability:
* Hands pass through ``HandStabilityFilter`` (confidence, minimum size, edge
  margin, stillness while holding, 2-frame consensus).
* Face blendshapes are EMA-smoothed; normal two-eye blinks suppress trailing
  wink triggers; talking suppresses jaw/smile when voice is listening.
* While calibrating a neutral face, involuntary blinks are ignored and NO OS
  actions fire.
* If the webcam drops frames continuously (e.g. Windows driver hiccup after
  minimize/sleep), the worker attempts a clean reconnect automatically.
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
from src.gesture_classifier import HandStabilityFilter, classify
from src.hand_detector import HandDetector, draw_landmarks
from src.theme import GESTURE_COLORS, GESTURE_LABELS

Post = Callable[[str, Any], None]

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_HUD_BAND = 58
_CALIB_KEYS = face_gestures.CALIBRATION_KEYS
_AMBER_BGR = (36, 191, 251)
_CYAN_BGR = (248, 189, 56)
_GREY_BGR = (160, 150, 140)
_SOFT_WHITE_BGR = (242, 238, 232)


def ensure_hand_model(progress: model_store.ProgressFn | None = None) -> str:
    path = config.HAND_MODEL_PATH
    path = path if os.path.isabs(path) else os.path.join(_ROOT, path)
    return model_store.ensure_file(path, config.HAND_MODEL_URL, min_bytes=1_000_000,
                                   progress=progress, label="Downloading hand model")


def _bgr(hex_colour: str) -> tuple[int, int, int]:
    h = hex_colour.lstrip("#")
    return int(h[4:6], 16), int(h[2:4], 16), int(h[0:2], 16)


def _ascii_label(text: str) -> str:
    """OpenCV Hershey fonts render ASCII only; strip trailing emojis cleanly."""
    return "".join(ch for ch in text if 32 <= ord(ch) < 127).strip()


def _empty_telemetry() -> dict[str, Any]:
    return {
        "running": False, "status": "Camera is off", "mode": "",
        "fps": 0.0, "infer_ms": 0.0,
        "hand_seen": False, "hand_gesture": "", "hand_score": 0.0,
        "hand_hint": "", "hand_progress": 0.0,
        "face_seen": False, "face_scores": {}, "face_expression": None,
        "face_candidate": None, "face_hint": "", "face_progress": 0.0,
        "calib_left": 0.0, "calib_total": 0.0,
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
        is_speaking: Callable[[], bool] | None = None,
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
        self._is_speaking = is_speaking or (lambda: False)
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
        duration = max(0.1, float(seconds))
        self._calib = {"until": time.monotonic() + duration, "total": duration, "samples": []}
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
            self._calib = None
            self._set(running=False, status="Camera is off", fps=0.0, infer_ms=0.0,
                      hand_seen=False, hand_gesture="", hand_score=0.0, hand_hint="",
                      face_seen=False, face_hint="", hand_progress=0.0, face_progress=0.0,
                      calib_left=0.0, calib_total=0.0)

    def _loop(self, cam: Any, hands: _Lazy, faces: _Lazy) -> None:
        t0 = time.monotonic()
        last_ts = -1
        prev_thumb = False
        empty = 0
        last_tick = time.perf_counter()
        last_good_frame = time.monotonic()
        fps = 0.0
        hand_filter = HandStabilityFilter(consensus_frames=config.HAND_CONSENSUS_FRAMES)
        face_smoother = face_gestures.BlendshapeSmoother(alpha=config.FACE_EMA_ALPHA)

        while not self._stop.is_set():
            ok, raw = cam.read()
            now_mono = time.monotonic()
            if not ok or raw is None:
                if now_mono - last_good_frame >= config.CAMERA_RECONNECT_SEC:
                    self._set(status="Reconnecting camera…")
                    try:
                        cam.release()
                        cam.open()
                        last_good_frame = time.monotonic()
                        self._set(status="Live")
                    except Exception:  # noqa: BLE001 - keep retrying while user wants camera on
                        last_good_frame = time.monotonic()
                        time.sleep(0.25)
                else:
                    time.sleep(0.008)
                continue
            last_good_frame = now_mono

            tick = time.perf_counter()
            dt = tick - last_tick
            last_tick = tick
            if dt > 0:
                fps = (1.0 / dt) if fps == 0.0 else fps * 0.9 + (1.0 / dt) * 0.1

            cfg = self._get_cfg()
            hands_cfg = cfg.get("hands", {})
            hand_enabled = bool(hands_cfg.get("enabled", True))
            hand_sensitivity = float(hands_cfg.get("sensitivity", 0.45))
            hand_require_still = bool(hands_cfg.get("require_still", True))

            face_cfg = cfg.get("face", {})
            baseline = face_cfg.get("baseline") or {}
            face_sensitivity = float(face_cfg.get("sensitivity", 0.40))
            mode = self._brain.mode
            calib = self._calib
            speaking = bool(self._is_speaking())

            frame = cv2.flip(raw, 1) if config.MIRROR_CAMERA else raw.copy()
            ts = max(last_ts + 1, int((now_mono - t0) * 1000))
            last_ts = ts
            infer_ms = 0.0

            # ── hands: display frame (mirrored), CONTROL and LAUNCH only ──
            hand_label = ""
            hand_colour = _GREY_BGR
            hand_gesture = ""
            hand_score = 0.0
            hand_hint = ""
            hand_seen = False
            hand_progress = 0.0
            if mode != AppMode.PAUSED and hand_enabled and calib is None:
                detector = hands.get(self._fail)
                if detector is not None:
                    started = time.perf_counter()
                    results = detector.process(frame, ts)
                    infer_ms += (time.perf_counter() - started) * 1000.0
                    if results:
                        empty = 0
                        primary = max(results, key=lambda h: h.score)
                        hand_score = float(primary.score)
                        raw_result = classify(primary.landmarks, prev_thumb_out=prev_thumb)
                        accepted, hand_hint = hand_filter.evaluate(
                            primary.landmarks,
                            hand_score,
                            raw_result.gesture,
                            sensitivity=hand_sensitivity,
                            require_still=hand_require_still,
                        )
                        prev_thumb = raw_result.gesture == "OPEN_PALM"
                        hand_seen = True
                        hand_gesture = accepted if accepted != "UNKNOWN" else raw_result.gesture
                        hand_colour = _bgr(GESTURE_COLORS.get(accepted, "#64748b")) if accepted != "UNKNOWN" else _GREY_BGR
                        draw_landmarks(frame, primary.landmarks, color_dot=hand_colour, color_line=(235, 240, 248))
                        if accepted != "UNKNOWN":
                            hand_label = _ascii_label(GESTURE_LABELS.get(accepted, accepted))
                            fired, _ = self._brain.handle_gesture(accepted, self._state)
                            if fired:
                                self._post("action", ("HAND", fired, GESTURE_LABELS.get(accepted, accepted)))
                        else:
                            # Hold gate pauses/resets cleanly while hand is moving or uncertain.
                            self._brain.handle_gesture("UNKNOWN", self._state)
                    else:
                        empty += 1
                        prev_thumb = False
                        hand_filter.reset()
                        if empty > 4:
                            self._brain.controller.reset()
                    hand_progress = self._brain.controller.progress if results and not hand_hint else 0.0
            else:
                hand_filter.reset()

            # ── face: raw frame (unmirrored) ───────────────────────────
            expression = None
            face_seen = False
            face_scores: dict[str, float] = {}
            face_label = ""
            face_hint = ""
            both_blink = False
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
                        if calib is not None:
                            calib["samples"].append({key: float(raw_scores.get(key, 0.0)) for key in _CALIB_KEYS})
                        smoothed = face_smoother.update(raw_scores)
                        both_blink = (
                            face_gestures.is_both_eyes_blink(raw_scores, baseline)
                            or face_gestures.is_both_eyes_blink(smoothed, baseline)
                        )
                        expression = face_gestures.classify(smoothed, face_sensitivity, baseline)
                        fixed = face_gestures.corrected(smoothed, baseline)
                        face_scores = {key: fixed.get(key, 0.0) for key in _CALIB_KEYS}
                        if speaking and face_cfg.get("suppress_while_speaking", True) and expression in face_gestures.SPEECH_SENSITIVE_GESTURES:
                            face_hint = "Paused while speaking"
                            expression = None
                        elif both_blink:
                            face_hint = "Blink ignored"
                        face_label = face_gestures.FACE_LABELS.get(expression or "", "")
                        self._draw_face(frame, mirror_points(face.points, config.MIRROR_CAMERA))
                    else:
                        face_smoother.reset()
            else:
                face_smoother.reset()

            face_progress = 0.0
            if mode == AppMode.CONTROL and calib is None:
                fired, _ = self._brain.handle_face_frame(
                    expression, self._state, both_eyes_blink=both_blink, speaking=speaking)
                if fired and expression:
                    self._post("action", ("FACE", fired, face_gestures.FACE_LABELS.get(expression, "")))
                face_progress = self._brain.face_progress

            # ── calibration finishes on time, not on frame count ───────
            calib_left = 0.0
            calib_total = 0.0
            if calib is not None:
                calib_total = calib["total"]
                calib_left = max(0.0, calib["until"] - time.monotonic())
                if calib_left == 0.0 and self._calib is calib:
                    self._calib = None
                    self._finish_calibration(calib["samples"])

            self._draw_hud(
                frame,
                hand_label=hand_label,
                hand_hint=hand_hint,
                hand_colour=hand_colour,
                hand_progress=hand_progress,
                face_label=face_label,
                face_hint=face_hint,
                face_progress=face_progress,
                paused=mode == AppMode.PAUSED,
                calib_left=calib_left,
                calib_total=calib_total,
            )
            with self._lock:
                self._frame = frame
                self._seq += 1
                self._telemetry.update(
                    fps=round(fps, 1), infer_ms=round(infer_ms, 1), mode=mode,
                    hand_seen=hand_seen, hand_gesture=hand_gesture, hand_score=round(hand_score, 2),
                    hand_hint=hand_hint, hand_progress=hand_progress,
                    face_seen=face_seen, face_scores=face_scores, face_expression=expression,
                    face_candidate=self._brain.face_candidate, face_hint=face_hint,
                    face_progress=face_progress, calib_left=calib_left, calib_total=calib_total,
                )

    def _finish_calibration(self, samples: list[dict[str, float]]) -> None:
        if len(samples) >= config.FACE_CALIBRATION_MIN_FRAMES:
            clean = face_gestures.filter_calibration_samples(samples)
            self._post("calibrated", {"baseline": face_gestures.compute_baseline(clean)})
        else:
            self._post("calibrated", {"error": "No face was seen during calibration. "
                                               "Face the camera and try again."})

    @staticmethod
    def _draw_face(frame: np.ndarray, points: list[tuple[float, float]]) -> None:
        h, w = frame.shape[:2]
        for index in range(0, len(points), 6):
            x, y = points[index]
            cv2.circle(frame, (int(x * w), int(y * h)), 1, (240, 210, 120), -1, cv2.LINE_AA)

    @staticmethod
    def _draw_hud(
        frame: np.ndarray,
        *,
        hand_label: str,
        hand_hint: str,
        hand_colour: tuple[int, int, int],
        hand_progress: float,
        face_label: str,
        face_hint: str,
        face_progress: float,
        paused: bool,
        calib_left: float,
        calib_total: float,
    ) -> None:
        h, w = frame.shape[:2]
        scale = max(0.85, min(2.4, h / 480.0))
        band_h = max(_HUD_BAND, int(round(56 * scale)))
        if h <= band_h:
            return
        band = frame[h - band_h:, :]
        dark = np.full_like(band, (18, 15, 12))
        cv2.addWeighted(dark, 0.72, band, 0.28, 0, dst=band)

        if calib_left > 0 and calib_total > 0:
            text = f"Calibrating neutral face... hold still ({calib_left:.1f}s)"
            colour = _CYAN_BGR
            progress = 1.0 - (calib_left / calib_total)
            sub = "Actions are paused during calibration"
        elif paused:
            text, colour, progress, sub = "Paused", _AMBER_BGR, 0.0, "Camera is visible, detection is off"
        elif hand_label:
            text, colour, progress = hand_label, hand_colour, hand_progress
            sub = face_label or ("Hold steady..." if 0 < hand_progress < 1 else "")
        elif face_label:
            text, colour, progress = face_label, _AMBER_BGR, face_progress
            sub = "Hold expression..." if 0 < face_progress < 1 else ""
        elif hand_hint:
            text, colour, progress, sub = hand_hint, _SOFT_WHITE_BGR, 0.0, "Steady hand inside frame prevents misfires"
        elif face_hint:
            text, colour, progress, sub = face_hint, _GREY_BGR, 0.0, ""
        else:
            text, colour, progress, sub = "Ready", _GREY_BGR, 0.0, "Hold a gesture or expression to trigger"

        pad_x = int(round(16 * scale))
        bar_h = max(4, int(round(4 * scale)))
        cv2.putText(frame, text, (pad_x, h - int(round(27 * scale))),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.60 * scale, colour, max(1, int(round(1.8 * scale))), cv2.LINE_AA)
        if sub:
            cv2.putText(frame, sub, (pad_x, h - int(round(10 * scale))),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.42 * scale, _GREY_BGR, max(1, int(round(1.1 * scale))), cv2.LINE_AA)
        if progress > 0:
            cv2.rectangle(frame, (0, h - bar_h), (int(w * min(1.0, progress)), h), colour, -1)
