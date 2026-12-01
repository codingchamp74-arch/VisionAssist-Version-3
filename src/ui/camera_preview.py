"""
src/ui/camera_preview.py — aspect-fit camera view.

* The whole frame is always visible: scaled to fit, never cropped or stretched.
* Scaling uses OpenCV (fast). One Tk image is reused between frames by
  pasting new pixels into it, so there is no new allocation per frame while
  the preview size is unchanged.
"""

from __future__ import annotations

import tkinter as tk

import cv2
from PIL import Image, ImageTk

from src.ui.style import DIM, font


def fit_size(source: tuple[int, int], viewport: tuple[int, int]) -> tuple[int, int]:
    """Largest size with the source's aspect ratio that fits the viewport (width, height)."""
    source_w, source_h = source
    view_w, view_h = viewport
    if min(source_w, source_h, view_w, view_h) <= 0:
        raise ValueError("Image and viewport dimensions must be positive")
    scale = min(view_w / source_w, view_h / source_h)
    return (min(view_w, max(1, round(source_w * scale))),
            min(view_h, max(1, round(source_h * scale))))


class CameraPreview(tk.Canvas):
    def __init__(self, master, *, placeholder: str, width: int = 480, height: int = 360) -> None:
        super().__init__(master, width=width, height=height, bg="#05060a", bd=0, highlightthickness=0)
        self._placeholder = placeholder
        self._frame = None          # most recent BGR frame (a reference, not a copy)
        self._photo: ImageTk.PhotoImage | None = None
        self._photo_size: tuple[int, int] | None = None
        self._item: int | None = None
        self._mode: str | None = None
        self._resize_job: str | None = None
        self.rendered_size: tuple[int, int] | None = None
        self.bind("<Configure>", self._on_resize)
        self._draw_idle()

    def show_frame(self, bgr) -> None:
        self._frame = bgr
        self._draw_frame(bgr)

    def show_idle(self, text: str) -> None:
        self._frame = None
        self._placeholder = text
        self._draw_idle()

    # ── drawing ────────────────────────────────────────────────────────
    def _viewport(self) -> tuple[int, int]:
        w, h = self.winfo_width(), self.winfo_height()
        if w <= 1 or h <= 1:
            return int(self["width"]), int(self["height"])
        return w, h

    def _on_resize(self, _event=None) -> None:
        # Coalesce a burst of resize events into one redraw.
        if self._resize_job is not None:
            self.after_cancel(self._resize_job)
        self._resize_job = self.after(40, self._redraw)

    def _redraw(self) -> None:
        self._resize_job = None
        if self._frame is not None:
            self._draw_frame(self._frame)
        else:
            self._draw_idle()

    def _draw_frame(self, bgr) -> None:
        view_w, view_h = self._viewport()
        src_h, src_w = bgr.shape[:2]
        size = fit_size((src_w, src_h), (view_w, view_h))
        if size != (src_w, src_h):
            interp = cv2.INTER_AREA if size[0] < src_w else cv2.INTER_LINEAR
            bgr = cv2.resize(bgr, size, interpolation=interp)
        image = Image.fromarray(cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB))

        if self._photo is None or self._photo_size != size:
            self._photo = ImageTk.PhotoImage(image, master=self)
            self._photo_size = size
        else:
            self._photo.paste(image)

        if self._mode != "frame":
            self.delete("all")
            self._item = self.create_image(view_w // 2, view_h // 2, image=self._photo, anchor="center")
            self._mode = "frame"
        else:
            self.coords(self._item, view_w // 2, view_h // 2)
        self.rendered_size = size

    def _draw_idle(self) -> None:
        self._photo = None
        self._photo_size = None
        self.rendered_size = None
        view_w, view_h = self._viewport()
        self.delete("all")
        self.create_text(view_w // 2, view_h // 2, text=self._placeholder, fill=DIM,
                         font=font(11), justify="center", width=max(80, view_w - 48))
        self._item = None
        self._mode = "idle"
