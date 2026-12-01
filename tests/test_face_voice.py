"""
VisionAssist v3 — face expressions + voice commands + routing.

Pure-logic tests: no camera, microphone or display needed.
"""

from __future__ import annotations

from copy import deepcopy

import pytest

from src import app_config
from src.brain import AppMode, ProfileManager
from src.face_detector import mirror_points
from src.face_gestures import FACE_GESTURES, FaceHoldGate, classify, hold_time, threshold
from src.voice_commands import VoiceCommandSet, normalize, strip_unknown


def scores(**kwargs: float) -> dict[str, float]:
    return dict(kwargs)


# ── face classification ──────────────────────────────────────────────────

def test_left_wink_needs_right_eye_open():
    assert classify(scores(eyeBlinkLeft=0.9, eyeBlinkRight=0.05)) == "wink-left"


def test_both_eyes_closed_is_not_a_wink():
    assert classify(scores(eyeBlinkLeft=0.9, eyeBlinkRight=0.9)) is None


def test_right_wink_is_mirror_of_left():
    assert classify(scores(eyeBlinkLeft=0.02, eyeBlinkRight=0.88)) == "wink-right"


def test_smile_needs_both_corners():
    assert classify(scores(mouthSmileLeft=0.9, mouthSmileRight=0.1)) is None
    assert classify(scores(mouthSmileLeft=0.8, mouthSmileRight=0.75)) == "smile"


def test_mouth_open_and_brows():
    assert classify(scores(jawOpen=0.8)) == "mouth-open"
    raised = scores(browInnerUp=0.8, browOuterUpLeft=0.6, browOuterUpRight=0.6)
    assert classify(raised) == "brow-raise"
    assert classify(scores(browInnerUp=0.9)) is None  # inner brow alone is not enough


def test_neutral_face_is_none():
    assert classify(scores(jawOpen=0.05, mouthSmileLeft=0.1, mouthSmileRight=0.1)) is None


def test_sensitivity_changes_thresholds():
    reading = scores(mouthSmileLeft=0.6, mouthSmileRight=0.6)
    assert classify(reading, sensitivity=0.0) is None
    assert classify(reading, sensitivity=1.0) == "smile"
    assert threshold("smile", 1.0) < threshold("smile", 0.5) < threshold("smile", 0.0)


def test_winks_use_shorter_hold():
    assert hold_time("wink-left", 0.4) < hold_time("smile", 0.4)
    assert hold_time("wink-left", 0.01) >= 0.12


def test_all_gestures_have_sane_thresholds():
    for g in FACE_GESTURES:
        assert 0 < threshold(g, 0.5) < 1


# ── face hold gate ───────────────────────────────────────────────────────

def test_gate_fires_once_after_hold():
    gate = FaceHoldGate(hold_sec=0.36, cooldown_sec=1.3)
    assert gate.update("smile", 0.00) is None
    assert gate.update("smile", 0.20) is None
    assert gate.update("smile", 0.40) == "smile"
    assert gate.update("smile", 0.50) is None
    assert gate.progress(0.50) == 1.0


def test_gate_respects_cooldown_and_reset():
    gate = FaceHoldGate(hold_sec=0.1, cooldown_sec=1.0)
    assert gate.update("smile", 0.0) is None
    assert gate.update("smile", 0.2) == "smile"
    gate.update(None, 0.3)
    assert gate.update("smile", 0.4) is None
    assert gate.update("smile", 0.8) is None
    assert gate.update("smile", 1.5) == "smile"


def test_mirror_points_flips_x_only_when_mirrored():
    pts = [(0.2, 0.5), (0.9, 0.1)]
    assert mirror_points(pts, False) == pts
    flipped = [(round(x, 6), y) for x, y in mirror_points(pts, True)]
    assert flipped == [(0.8, 0.5), (0.1, 0.1)]


# ── voice matching ───────────────────────────────────────────────────────

ENTRIES = [
    {"label": "Volume up", "phrases": ["volume up", "louder"], "action": "media:volumeup"},
    {"label": "Next slide", "phrases": ["next slide"], "action": "media:right"},
    {"label": "Notepad", "phrases": ["open notepad"], "action": "launch:Notepad"},
    {"phrases": ["broken"], "action": ""},
    "not a dict",
]


def test_normalize_strips_case_punctuation_and_accents():
    assert normalize("  Volume  UP!! ") == "volume up"
    assert normalize("Café, please") == "cafe please"


def test_unknown_placeholder_is_removed_before_matching():
    assert strip_unknown("[unk] mute") == "mute"
    assert normalize("[unk]") == ""
    commands = VoiceCommandSet(ENTRIES)
    assert commands.match("[unk] volume up").action == "media:volumeup"
    assert commands.match("[unk]") is None


def test_exact_match_only():
    commands = VoiceCommandSet(ENTRIES)
    assert commands.match("Volume up").action == "media:volumeup"
    assert commands.match("louder").label == "Volume up"
    assert commands.match("volume") is None
    assert commands.match("next") is None


def test_polite_prefix_and_wake_words():
    commands = VoiceCommandSet(ENTRIES)
    assert commands.match("please volume up").action == "media:volumeup"
    assert commands.match("vision volume up").action == "media:volumeup"
    assert commands.match("hey vision assist open notepad").action == "launch:Notepad"


def test_wake_word_required_when_enabled():
    commands = VoiceCommandSet(ENTRIES, wake_word=True)
    assert commands.match("volume up").kind == "wake"
    assert commands.match("vision volume up").kind == "command"


def test_grammar_contains_phrases_and_unknown_token():
    commands = VoiceCommandSet(ENTRIES)
    grammar = commands.grammar_phrases()
    assert "volume up" in grammar and "[unk]" in grammar
    assert "broken" not in grammar
    with_wake = VoiceCommandSet(ENTRIES, wake_word=True).grammar_phrases()
    assert "vision volume up" in with_wake


# ── routing ──────────────────────────────────────────────────────────────

@pytest.fixture
def pm(monkeypatch):
    cfg = deepcopy(app_config._DEFAULT_CONFIG)
    cfg["face"]["hold_sec"] = 0.3
    cfg["face"]["cooldown_sec"] = 1.0
    manager = ProfileManager(cfg)
    manager.set_profile("media")
    calls: list[str] = []
    monkeypatch.setattr("src.os_actions.execute", lambda key: (calls.append(key) or True, key))
    manager.calls = calls  # type: ignore[attr-defined]
    return manager


def test_face_gesture_runs_profile_binding(pm):
    state: dict = {}
    fired = None
    for t in (0.0, 0.1, 0.2, 0.35):
        label, _ = pm.handle_face_frame("wink-right", state, now=t)
        fired = fired or label
    assert fired == "nexttrack"
    assert pm.calls == ["nexttrack"]


def test_face_gesture_ignored_when_disabled_or_paused(pm):
    pm.reload_config({**pm.cfg, "face": {**pm.cfg["face"], "enabled": False}})
    for t in (0.0, 0.5):
        pm.handle_face_frame("smile", {}, now=t)
    assert pm.calls == []

    pm.reload_config(deepcopy(app_config._DEFAULT_CONFIG))
    pm.set_mode(AppMode.PAUSED)
    for t in (0.0, 0.5):
        pm.handle_face_frame("smile", {}, now=t)
    assert pm.calls == []


def test_voice_action_uses_shared_executor(pm):
    label, _ = pm.handle_voice("media:volumeup", {})
    assert pm.calls == ["volumeup"]
    assert label == "volumeup"


def test_voice_ignored_while_paused(pm):
    pm.set_mode(AppMode.PAUSED)
    label, _ = pm.handle_voice("media:volumeup", {})
    assert label is None and pm.calls == []


def test_voice_in_launch_mode_only_opens_apps(pm, monkeypatch):
    opened: list[str] = []
    monkeypatch.setattr("src.launcher.launch", lambda entry: (opened.append(entry["name"]) or True, "ok"))
    pm.set_mode(AppMode.LAUNCH)
    label, msg = pm.handle_voice("media:volumeup", {})
    assert label is None and pm.calls == [] and "Launch mode" in msg
    label, _ = pm.handle_voice("launch:Notepad", {})
    assert opened == ["Notepad"] and label == "Notepad"


def test_face_mapping_summary_is_ordered(pm):
    mapping = pm.current_face_mapping()
    assert list(mapping) == [g for g in FACE_GESTURES if g in mapping]
    assert "wink-left" in mapping


def test_unmapped_hand_gesture_never_fires():
    from src.action_map import ActionController

    controller = ActionController(hold_frames=2, cooldown_sec=0.0)
    state: dict = {}
    for _ in range(6):
        assert controller.process("HORNS", state) is None
    assert state == {}


# ── config + catalog consistency ─────────────────────────────────────────

def test_validate_clamps_face_and_drops_bad_voice_entries():
    cfg = deepcopy(app_config._DEFAULT_CONFIG)
    cfg["face"] = {"sensitivity": 9, "hold_sec": 0, "enabled_gestures": ["smile", "nope"]}
    cfg["voice"] = {
        "enabled": True,
        "commands": [
            {"phrases": ["ok"], "action": "bogus"},
            {"phrases": ["ok"], "action": "media:playpause"},
        ],
    }
    out = app_config._validate(cfg)
    assert out["face"]["sensitivity"] == 1.0
    assert out["face"]["hold_sec"] == 0.15
    assert out["face"]["enabled_gestures"] == ["smile"]
    assert [c["action"] for c in out["voice"]["commands"]] == ["media:playpause"]


def test_default_voice_actions_exist_in_os_layer():
    from src import os_actions
    from src.voice_commands import DEFAULT_COMMANDS

    for entry in DEFAULT_COMMANDS:
        kind, _, key = entry["action"].partition(":")
        assert kind == "media", entry
        assert key in os_actions.ALLOWED_ACTIONS, entry["action"]


def test_default_face_bindings_exist_in_os_layer():
    from src import os_actions

    for profile, bindings in app_config._DEFAULT_FACE_ACTIONS.items():
        for gesture, action in bindings.items():
            assert gesture in FACE_GESTURES
            kind, _, key = action.partition(":")
            assert kind == "media" and key in os_actions.ALLOWED_ACTIONS, (profile, gesture, action)


def test_action_catalog_round_trips_and_lists_apps():
    from src import action_catalog

    cfg = deepcopy(app_config._DEFAULT_CONFIG)
    pairs = action_catalog.choices(cfg)
    labels = [label for label, _ in pairs]
    assert len(labels) == len(set(labels))
    assert "Open Notepad" in labels
    for label, action in pairs:
        assert action_catalog.label_for(action, cfg) == label
        assert action_catalog.action_for(label, cfg) == action
    assert action_catalog.label_for("", cfg) == action_catalog.NONE_LABEL
