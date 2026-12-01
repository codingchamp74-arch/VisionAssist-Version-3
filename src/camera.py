"""
src/camera.py — OpenCV webcam wrapper tuned for low latency.

* A one-frame capture buffer means the newest frame is always the one returned,
  so detections never lag behind what the user is doing.
* FPS is a bounded rolling window (deque), not a growing list.
"""

from __future__ import annotations

import sys
import time
from collections import deque

import cv2
import numpy as np

import config


class Camera:
    def __init__(self, index: int = config.CAMERA_INDEX,
                 width: int = config.CAMERA_WIDTH, height: int = config.CAMERA_HEIGHT) -> None:
        self.index = index
        self.width = width
        self.height = height
        self._cap: cv2.VideoCapture | None = None
        self._stamps: deque[float] = deque(maxlen=30)

    def open(self) -> None:
        candidates: list[int] = []
        if sys.platform.startswith("win"):
            candidates += [cv2.CAP_DSHOW, cv2.CAP_MSMF]
        candidates.append(cv2.CAP_ANY)

        for backend in candidates:
            cap = cv2.VideoCapture(self.index, backend)
            if cap.isOpened():
                cap.set(cv2.CAP_PROP_FRAME_WIDTH, self.width)
                cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self.height)
                cap.set(cv2.CAP_PROP_FPS, 30)
                cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)          # newest frame, no backlog
                for _ in range(config.CAMERA_WARMUP_FRAMES):
                    cap.read()
                self._cap = cap
                self._stamps.clear()
                return
            cap.release()

        raise RuntimeError(
            f"Cannot open webcam {self.index}. Close Zoom/Teams/Skype if they use it, "
            "allow camera access in Windows privacy settings, then press S to retry."
        )

    def release(self) -> None:
        if self._cap is not None:
            self._cap.release()
            self._cap = None

    def read(self) -> tuple[bool, np.ndarray | None]:
        if self._cap is None:
            return False, None
        ok, frame = self._cap.read()
        if ok and frame is not None:
            self._stamps.append(time.monotonic())
            return True, frame
        return False, None

    @property
    def fps(self) -> float:
        if len(self._stamps) < 2:
            return 0.0
        span = self._stamps[-1] - self._stamps[0]
        return (len(self._stamps) - 1) / span if span > 0 else 0.0

