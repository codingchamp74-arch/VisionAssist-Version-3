"""Neutral-face calibration: baseline maths, validation and its effect on classification."""

from __future__ import annotations

import pytest

from src import face_gestures as fg


def test_baseline_is_the_mean_resting_level_of_each_key():
    samples = [{"mouthSmileLeft": 0.2}, {"mouthSmileLeft": 0.4}]
    baseline = fg.compute_baseline(samples)
    assert baseline["mouthSmileLeft"] == pytest.approx(0.3)
    assert baseline["jawOpen"] == 0.0            # missing keys count as zero
    assert set(baseline) == set(fg.CALIBRATION_KEYS)


def test_no_samples_means_no_baseline():
    assert fg.compute_baseline([]) == {}


def test_a_baseline_is_capped_so_a_held_expression_cannot_erase_itself():
    baseline = fg.compute_baseline([{"mouthSmileLeft": 0.95}])
    assert baseline["mouthSmileLeft"] == fg.MAX_BASELINE


def test_clean_baseline_keeps_known_keys_and_clamps():
    cleaned = fg.clean_baseline({"jawOpen": 9, "eyeBlinkLeft": -1, "unknown": 0.3, "smile": "x"})
    assert cleaned == {"jawOpen": fg.MAX_BASELINE, "eyeBlinkLeft": 0.0}
    assert fg.clean_baseline("not a dict") == {}


def test_correction_is_zero_at_rest_and_one_at_full_expression():
    baseline = {"mouthSmileLeft": 0.4}
    assert fg.corrected({"mouthSmileLeft": 0.4}, baseline)["mouthSmileLeft"] == pytest.approx(0.0)
    assert fg.corrected({"mouthSmileLeft": 1.0}, baseline)["mouthSmileLeft"] == pytest.approx(1.0)
    assert fg.corrected({"mouthSmileLeft": 0.1}, baseline)["mouthSmileLeft"] == 0.0  # never negative


def test_without_a_baseline_scores_pass_through_unchanged():
    assert fg.corrected({"jawOpen": 0.3}, None) == {"jawOpen": 0.3}


def test_resting_smile_is_ignored_after_calibration():
    resting = {"mouthSmileLeft": 0.58, "mouthSmileRight": 0.58}
    assert fg.classify(resting) == "smile"                        # false trigger without calibration
    baseline = fg.compute_baseline([resting])
    assert fg.classify(resting, baseline=baseline) is None        # fixed with calibration
    real = {"mouthSmileLeft": 0.95, "mouthSmileRight": 0.95}
    assert fg.classify(real, baseline=baseline) == "smile"        # a real smile still works


def test_winks_still_work_with_a_resting_blink_level():
    baseline = {"eyeBlinkLeft": 0.2, "eyeBlinkRight": 0.2}
    wink = {"eyeBlinkLeft": 0.9, "eyeBlinkRight": 0.05}
    assert fg.classify(wink, baseline=baseline) == "wink-left"
