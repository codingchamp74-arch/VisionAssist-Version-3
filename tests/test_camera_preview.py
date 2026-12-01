"""Geometry regression tests for the aspect-fit desktop camera preview."""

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