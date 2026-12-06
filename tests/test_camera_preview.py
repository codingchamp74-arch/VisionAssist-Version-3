"""Geometry and resize/restore regression tests for the desktop CameraPreview."""

from __future__ import annotations

import os
import sys

import numpy as np
import pytest

from src.ui.camera_preview import fit_size


@pytest.mark.parametrize("source,viewport,expected", [
    ((640, 480), (400, 300), (400, 300)),
    ((640, 480), (500, 240), (320, 240)),
    ((640, 480), (240, 500), (240, 180)),
    ((1280, 720), (400, 300), (400, 225)),
    ((480, 640), (400, 300), (225, 300)),
])
def test_complete_frame_fits_without_cropping(source, viewport, expected):
    assert fit_size(source, viewport) == expected


@pytest.mark.parametrize("source,viewport", [
    ((0, 480), (400, 300)), ((640, 480), (0, 300)),
])
def test_nonpositive_sizes_are_rejected(source, viewport):
    with pytest.raises(ValueError):
        fit_size(source, viewport)


@pytest.mark.skipif(
    sys.platform.startswith("linux") and not os.environ.get("DISPLAY"),
    reason="needs a display (run under xvfb-run on Linux)",
)
def test_resize_and_maximize_rebind_canvas_image_instead_of_going_black():
    import tkinter as tk
    from src.ui.camera_preview import CameraPreview

    root = tk.Tk()
    try:
        root.geometry("560x420")
        preview = CameraPreview(root, placeholder="off", width=480, height=360)
        preview.pack(fill="both", expand=True)
        root.update()

        frame = np.full((480, 640, 3), 180, dtype=np.uint8)
        preview.show_frame(frame)
        root.update()
        first_image = preview.itemcget(preview._item, "image")
        first_size = preview.rendered_size
        assert first_image == str(preview._photo)

        # Simulate maximizing to a much larger window size
        root.geometry("1200x860")
        root.update()
        preview.show_frame(frame)
        root.update()
        second_image = preview.itemcget(preview._item, "image")
        assert preview.rendered_size != first_size
        assert second_image == str(preview._photo)
        assert second_image != ""

        # Simulate restoring from minimize: invalidate must allocate & rebind cleanly
        preview.invalidate(redraw_now=True)
        root.update()
        third_image = preview.itemcget(preview._item, "image")
        assert third_image == str(preview._photo)
        assert third_image != second_image

        # Simulate shrinking back to normal size
        root.geometry("520x380")
        root.update()
        preview.show_frame(frame)
        root.update()
        assert preview.itemcget(preview._item, "image") == str(preview._photo)
    finally:
        root.destroy()


@pytest.mark.skipif(
    sys.platform.startswith("linux") and not os.environ.get("DISPLAY"),
    reason="needs a display (run under xvfb-run on Linux)",
)
def test_minimized_window_keeps_last_frame_and_repaints_on_restore(monkeypatch):
    import tkinter as tk
    from src.ui.camera_preview import CameraPreview

    root = tk.Tk()
    try:
        root.geometry("640x480")
        preview = CameraPreview(root, placeholder="off", width=480, height=360)
        preview.pack(fill="both", expand=True)
        root.update()

        first = np.full((480, 640, 3), 90, dtype=np.uint8)
        preview.show_frame(first)
        root.update()

        # While minimized, incoming frames are retained without tearing down the canvas
        monkeypatch.setattr(preview, "_is_minimized", lambda: True)
        second = np.full((480, 640, 3), 210, dtype=np.uint8)
        preview.show_frame(second)
        assert preview._frame is second

        # Restore repaints a fresh PhotoImage from the retained frame
        monkeypatch.setattr(preview, "_is_minimized", lambda: False)
        preview.invalidate(redraw_now=True)
        root.update()
        assert preview.itemcget(preview._item, "image") == str(preview._photo)
        assert preview.rendered_size is not None
    finally:
        root.destroy()
