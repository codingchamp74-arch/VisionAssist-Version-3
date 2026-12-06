"""Complete-phrase matching, unknown speech, collisions and registered app names."""

import pytest

from src import app_config
from src.voice_commands import VoiceCommandSet, app_commands, normalize

COMMANDS = [
    {"label": "Volume up", "phrases": ["up", "volume up"], "action": "media:volumeup"},
    {"label": "Play", "phrases": ["play", "play pause"], "action": "media:playpause"},
    {"label": "Mute", "phrases": ["mute"], "action": "media:volumemute"},
    {"label": "Chrome", "phrases": ["open chrome"], "action": "launch:Chrome"},
]


@pytest.mark.parametrize("text", [
    "up", "vision up", "setup", "update chrome", "open", "chrome", "shut up",
    "turn it upside down", "open chrome and volume up", "don't volume up",
    "do not open chrome", "do not mute", "never play", "cancel open chrome", "no mute",
    "open [unk]", "[unk] up", "[UNK] volume up", "volume up [unk]", "mute [unk]",
])
def test_fragments_unknowns_and_longer_sentences_do_not_run_shorter_commands(text):
    assert VoiceCommandSet(COMMANDS).match(text) is None


def test_full_open_chrome_matches_only_chrome():
    commands = VoiceCommandSet(COMMANDS)
    assert commands.match("open chrome").action == "launch:Chrome"
    assert commands.match("volume up").action == "media:volumeup"
    assert "up" not in commands.grammar_phrases()
    assert any('"up"' in message for message in commands.issues)


def test_conflicting_alias_is_ignored_instead_of_first_one_winning():
    commands = VoiceCommandSet(COMMANDS + [
        {"phrases": ["open chrome"], "action": "media:volumeup"}])
    assert commands.match("open chrome") is None
    assert "open chrome" not in commands.phrases()
    assert any("conflicting" in message for message in commands.issues)


def test_registered_apps_generate_complete_phrases_only():
    commands = VoiceCommandSet(app_commands([
        {"name": "Chrome", "enabled": True}, {"name": "Firefox", "enabled": False}]))
    assert commands.match("open chrome").action == "launch:Chrome"
    assert commands.match("launch chrome").action == "launch:Chrome"
    assert commands.match("chrome") is None
    assert commands.match("open firefox") is None


def test_wake_and_polite_forms_are_in_the_recognizer_grammar():
    commands = VoiceCommandSet(COMMANDS, wake_word=True)
    for phrase in ("vision open chrome", "hey vision assist open chrome", "vision please mute"):
        assert phrase in commands.grammar_phrases()
        assert commands.match(phrase).kind == "command"
    assert commands.match("open chrome").kind == "wake"
    assert "open chrome" in commands.grammar_phrases()  # don't force a fake wake prefix
    assert "do not open chrome" in commands.grammar_phrases()


def test_normalization_keeps_unknown_tokens_as_evidence():
    assert normalize("[UNK]  Volume   up!!") == "[unk] volume up"


def test_old_instant_preference_cannot_reenable_partial_execution():
    cfg = app_config.default_config()
    cfg["voice"]["instant"] = True
    assert "instant" not in app_config._validate(cfg)["voice"]
