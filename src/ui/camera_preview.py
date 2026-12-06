"""
src/ui/camera_preview.py — resilient aspect-fit camera view.

* The whole frame is always visible: scaled to fit, never cropped or stretched.
* On steady size, one Tk PhotoImage is reused via ``paste`` to avoid churn.
* When the viewport changes size (resize, maximize, unmaximize), a new
  PhotoImage is bound to the canvas item via ``itemconfigure`` BEFORE the old
  one is released, preventing black screens from garbage-collected Tk images.
* When minimized (``iconic``) or collapsed, the latest frame is kept without
  drawing; on ``<Map>`` / restore / ``invalidate()``, a fresh PhotoImage is
  rebound immediately so Windows DWM never leaves the canvas blank.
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
        super().__init__(master, width=width, height=height, bg="#080b12", bd=0, highlightthickness=0)
        self._placeholder = placeholder
        self._frame = None          # most recent BGR frame kept for instant resize/restore repaint
        self._photo: ImageTk.PhotoImage | None = None
        self._photo_size: tuple[int, int] | None = None
        self._item: int | None = None
        self._mode: str | None = None
        self._redraw_job: str | None = None
        self.rendered_size: tuple[int, int] | None = None
        self.bind("<Configure>", self._on_configure)
        self.bind("<Map>", self._on_map)
        self.bind("<Destroy>", self._on_destroy)
        self._draw_idle()

    def show_frame(self, bgr) -> None:
        self._frame = bgr
        if self._is_minimized():
            return
        self._draw_frame(bgr)

    def show_idle(self, text: str) -> None:
        if self._frame is None and self._mode == "idle" and self._placeholder == text:
            return
        self._frame = None
        self._placeholder = text
        if not self._is_minimized():
            self._draw_idle()

    def invalidate(self, *, redraw_now: bool = False) -> None:
        """Force a fresh PhotoImage rebind after minimize/restore, maximize, or tab switch."""
        self._photo_size = None
        if redraw_now:
            self._redraw()
        else:
            self._schedule_redraw(delay_ms=25)

    # ── window lifecycle helpers ───────────────────────────────────────
    def _is_minimized(self) -> bool:
        try:
            top = self.winfo_toplevel()
            return top.state() == "iconic"
        except tk.TclError:
            return True

    def _viewport(self) -> tuple[int, int] | None:
        try:
            w, h = self.winfo_width(), self.winfo_height()
        except tk.TclError:
            return None
        if w <= 1 or h <= 1:
            if self._is_minimized():
                return None
            return max(1, int(self["width"])), max(1, int(self["height"]))
        return w, h

    def _schedule_redraw(self, delay_ms: int = 25) -> None:
        try:
            if self._redraw_job is not None:
                self.after_cancel(self._redraw_job)
            self._redraw_job = self.after(delay_ms, self._redraw)
        except tk.TclError:
            self._redraw_job = None

    def _on_configure(self, event=None) -> None:
        if event is not None and (event.width <= 1 or event.height <= 1):
            return
        self._schedule_redraw(delay_ms=20)

    def _on_map(self, _event=None) -> None:
        # Windows/Tk canvas surfaces can become blank across minimize/maximize.
        self._photo_size = None
        self._schedule_redraw(delay_ms=30)

    def _on_destroy(self, event=None) -> None:
        if event is not None and event.widget is not self:
            return
        if self._redraw_job is not None:
            try:
                self.after_cancel(self._redraw_job)
            except tk.TclError:
                pass
            self._redraw_job = None

    def _redraw(self) -> None:
        self._redraw_job = None
        if self._is_minimized():
            return
        if self._frame is not None:
            self._draw_frame(self._frame, force_rebind=self._photo_size is None)
        else:
            self._draw_idle()

    # ── drawing ────────────────────────────────────────────────────────
    def _draw_frame(self, bgr, *, force_rebind: bool = False) -> None:
        viewport = self._viewport()
        if viewport is None:
            return
        view_w, view_h = viewport
        src_h, src_w = bgr.shape[:2]
        if src_w <= 0 or src_h <= 0:
            return
        size = fit_size((src_w, src_h), (view_w, view_h))
        if size != (src_w, src_h):
            interp = cv2.INTER_AREA if size[0] < src_w else cv2.INTER_LINEAR
            resized = cv2.resize(bgr, size, interpolation=interp)
        else:
            resized = bgr
        image = Image.fromarray(cv2.cvtColor(resized, cv2.COLOR_BGR2RGB))

        recreated = force_rebind or self._photo is None or self._photo_size != size
        new_photo: ImageTk.PhotoImage | None = None
        if not recreated:
            try:
                self._photo.paste(image)  # type: ignore[union-attr]
            except tk.TclError:
                recreated = True

        if recreated:
            new_photo = ImageTk.PhotoImage(image, master=self)

        target_photo = new_photo if new_photo is not None else self._photo
        if self._mode != "frame" or self._item is None:
            self.delete("all")
            self._item = self.create_image(view_w // 2, view_h // 2, image=target_photo, anchor="center")
            self._mode = "frame"
        else:
            if new_photo is not None:
                # Rebind BEFORE dropping the old self._photo so Tk never displays a freed image.
                self.itemconfigure(self._item, image=new_photo)
            self.coords(self._item, view_w // 2, view_h // 2)

        if new_photo is not None:
            self._photo = new_photo
            self._photo_size = size
        self.rendered_size = size

    def _draw_idle(self) -> None:
        self._photo = None
        self._photo_size = None
        self.rendered_size = None
        viewport = self._viewport()
        if viewport is None:
            return
        view_w, view_h = viewport
        self.delete("all")
        self.create_text(view_w // 2, view_h // 2, text=self._placeholder, fill=DIM,
                         font=font(11), justify="center", width=max(80, view_w - 48))
        self._item = None
        self._mode = "idle"
