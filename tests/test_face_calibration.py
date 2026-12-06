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


def test_asymmetric_smirk_and_looking_down_squint_do_not_misfire():
    # Average is 0.565 > 0.56, but right corner barely moved (talking / smirk).
    assert fg.classify({"mouthSmileLeft": 0.85, "mouthSmileRight": 0.28}) is None
    # Both eyes partially down while reading bottom of screen.
    assert fg.classify({"eyeBlinkLeft": 0.72, "eyeBlinkRight": 0.36}) is None


def test_both_eyes_blink_suppresses_trailing_edge_wink():
    gate = fg.FaceHoldGate(hold_sec=0.35, cooldown_sec=1.0, blink_suppress_sec=0.30)
    gate.note_both_eyes_blink(1.00)
    assert gate.update("wink-left", 1.08) is None
    assert gate.update("wink-left", 1.25) is None
    # After suppression window ends, a deliberate held wink works normally.
    assert gate.update("wink-left", 1.35) is None
    assert gate.update("wink-left", 1.65) == "wink-left"


def test_calibration_filter_drops_mid_scan_blinks_and_yawns():
    samples = [
        {"eyeBlinkLeft": 0.08, "eyeBlinkRight": 0.08, "jawOpen": 0.02},
        {"eyeBlinkLeft": 0.10, "eyeBlinkRight": 0.10, "jawOpen": 0.02},
        {"eyeBlinkLeft": 0.09, "eyeBlinkRight": 0.09, "jawOpen": 0.03},
        {"eyeBlinkLeft": 0.92, "eyeBlinkRight": 0.90, "jawOpen": 0.02},  # accidental blink
        {"eyeBlinkLeft": 0.08, "eyeBlinkRight": 0.08, "jawOpen": 0.85},  # accidental yawn
    ]
    cleaned = fg.filter_calibration_samples(samples)
    assert len(cleaned) == 3
    baseline = fg.compute_baseline(cleaned)
    assert baseline["eyeBlinkLeft"] < 0.12
    assert baseline["jawOpen"] < 0.05


def test_blendshape_smoother_damps_single_frame_noise_spike():
    smoother = fg.BlendshapeSmoother(alpha=0.40)
    first = smoother.update({"jawOpen": 0.05})
    assert first["jawOpen"] == pytest.approx(0.05)
    spiked = smoother.update({"jawOpen": 0.90})
    assert spiked["jawOpen"] < 0.45   # single glitch frame stays below mouth-open threshold


def test_speaking_suppresses_mouth_and_smile_without_blocking_brows(monkeypatch):
    from src import app_config, os_actions
    from src.brain import ProfileManager

    calls: list[str] = []
    monkeypatch.setattr(os_actions, "execute", lambda key: (calls.append(key) or True, key))
    cfg = app_config.default_config()
    cfg["face"]["hold_sec"] = 0.25
    pm = ProfileManager(cfg)
    pm.set_profile("media")
    for t in (0.0, 0.15, 0.35):
        pm.handle_face_frame("mouth-open", {}, now=t, speaking=True)
        pm.handle_face_frame("smile", {}, now=t + 0.01, speaking=True)
    assert calls == []
    # Eyebrow raise still works even while speaking.
    for t in (1.0, 1.15, 1.35):
        pm.handle_face_frame("brow-raise", {}, now=t, speaking=True)
    assert calls == ["volumeup"]
