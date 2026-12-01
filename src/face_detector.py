"""
src/face_detector.py — VisionAssist v3 MediaPipe FaceLandmarker wrapper.

VIDEO mode, one face: returns 478 normalised landmark points plus the 52
ARKit-style blendshape scores that src/face_gestures.py classifies.

Read the UNMIRRORED frame (see face_gestures docstring). Use mirror_points()
only to align the drawn overlay with a mirrored preview.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Any

import config
from src import model_store

# cv2 / mediapipe import lazily inside open()/process() so pure logic
# (mirror_points) and unit tests work without the vision stack installed.

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _resolve(path: str) -> str:
    return path if os.path.isabs(path) else os.path.join(_ROOT, path)


def mirror_points(points: list[tuple[float, float]], mirrored: bool) -> list[tuple[float, float]]:
    if not mirrored:
        return list(points)
    return [(1.0 - x, y) for x, y in points]


@dataclass
class FaceResult:
    points: list[tuple[float, float]] = field(default_factory=list)
    blendshapes: dict[str, float] = field(default_factory=dict)


def ensure_face_model(progress: model_store.ProgressFn | None = None) -> str:
    return model_store.ensure_file(
        _resolve(config.FACE_MODEL_PATH), config.FACE_MODEL_URL,
        min_bytes=1_000_000, progress=progress, label="Downloading face model")


class FaceDetector:
    def __init__(self, model_path: str | None = None, min_confidence: float = config.FACE_MIN_CONFIDENCE) -> None:
        self._model_path = model_path or _resolve(config.FACE_MODEL_PATH)
        self._min_conf = min_confidence
        self._landmarker: Any = None

    def open(self) -> None:
        from mediapipe.tasks import python as mp_python
        from mediapipe.tasks.python import vision as mp_vision

        if not os.path.exists(self._model_path):
            ensure_face_model()
        options = mp_vision.FaceLandmarkerOptions(
            base_options=mp_python.BaseOptions(model_asset_path=self._model_path),
            running_mode=mp_vision.RunningMode.VIDEO,
            num_faces=1,
            min_face_detection_confidence=self._min_conf,
            min_face_presence_confidence=self._min_conf,
            min_tracking_confidence=self._min_conf,
            output_face_blendshapes=True,
        )
        self._landmarker = mp_vision.FaceLandmarker.create_from_options(options)

    def close(self) -> None:
        if self._landmarker is not None:
            try:
                self._landmarker.close()
            except Exception:
                pass
            self._landmarker = None

    def process(self, bgr_frame, timestamp_ms: int) -> FaceResult | None:
        if self._landmarker is None:
            raise RuntimeError("FaceDetector.open() must be called first")
        import cv2
        import mediapipe as mp

        rgb = cv2.cvtColor(bgr_frame, cv2.COLOR_BGR2RGB)
        image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
        result = self._landmarker.detect_for_video(image, int(timestamp_ms))
        if not result.face_landmarks:
            return None
        points = [(lm.x, lm.y) for lm in result.face_landmarks[0]]
        blendshapes: dict[str, float] = {}
        if result.face_blendshapes:
            blendshapes = {c.category_name: float(c.score) for c in result.face_blendshapes[0]}
        return FaceResult(points=points, blendshapes=blendshapes)

    def __enter__(self) -> "FaceDetector":
        self.open()
        return self

    def __exit__(self, *_exc) -> None:
        self.close()
