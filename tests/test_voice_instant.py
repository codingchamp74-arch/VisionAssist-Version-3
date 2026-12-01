"""Fast voice mode: partial speech matches only when the phrase cannot be a longer command."""

from __future__ import annotations

from src.voice_commands import VoiceCommandSet

COMMANDS = [
    {"label": "Volume up", "phrases": ["volume up", "louder"], "action": "media:volumeup"},
    {"label": "Play", "phrases": ["play", "play pause"], "action": "media:playpause"},
    {"label": "Next", "phrases": ["next track"], "action": "media:nexttrack"},
    {"label": "Mute", "phrases": ["mute"], "action": "media:volumemute"},
]


def test_unambiguous_partial_phrase_matches_immediately():
    commands = VoiceCommandSet(COMMANDS)
    match = commands.match_partial("volume up")
    assert match is not None and match.action == "media:volumeup"


def test_partial_prefix_of_a_longer_phrase_waits_for_the_final_result():
    commands = VoiceCommandSet(COMMANDS)
    assert commands.match_partial("play") is None            # "play pause" may follow
    assert commands.match_partial("play pause").action == "media:playpause"
    assert commands.match("play").action == "media:playpause"  # the final result still works


def test_incomplete_partial_never_matches():
    commands = VoiceCommandSet(COMMANDS)
    assert commands.match_partial("volume") is None
    assert commands.match_partial("next") is None
    assert commands.match_partial("") is None


def test_polite_and_wake_prefixes_are_handled_for_partials():
    commands = VoiceCommandSet(COMMANDS)
    assert commands.match_partial("please mute").action == "media:volumemute"
    assert commands.match_partial("vision mute").action == "media:volumemute"


def test_wake_word_mode_never_fires_early():
    commands = VoiceCommandSet(COMMANDS, wake_word=True)
    assert commands.match_partial("mute") is None
    assert commands.match("vision mute").action == "media:volumemute"


def test_partial_and_final_agree_for_every_phrase():
    commands = VoiceCommandSet(COMMANDS)
    for phrase in commands.phrases():
        early = commands.match_partial(phrase)
        final = commands.match(phrase)
        if early is not None:
            assert final is not None and final.action == early.action
