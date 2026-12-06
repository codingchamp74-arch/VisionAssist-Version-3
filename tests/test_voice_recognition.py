"""
Recognises synthesised speech through the production decoder and confidence
gate, including misleading fragments and multiword app commands.

Skipped unless espeak-ng is installed and the voice model has been downloaded
(Voice page → Download voice model). No microphone is needed.
"""

from __future__ import annotations

import shutil
import subprocess
from functools import lru_cache

import numpy as np
import pytest

import config
from src import voice_listener, voice_commands

pytestmark = pytest.mark.skipif(
    shutil.which("espeak-ng") is None or not voice_listener.model_store.model_dir_ready(voice_listener.model_path()),
    reason="needs espeak-ng and the downloaded voice model",
)

PHRASES = ["volume up", "next track", "play", "snap left", "next slide", "black screen", "take screenshot"]


@lru_cache(maxsize=1)
def _model():
    from vosk import Model, SetLogLevel

    SetLogLevel(-1)
    return Model(voice_listener.model_path())


def _speech_16k(text: str, tmp_path, speed: int = 150) -> bytes:
    wav = tmp_path / "speech.wav"
    subprocess.run(["espeak-ng", "-v", "en-us", "-s", str(speed), "-w", str(wav), text], check=True)
    import wave

    with wave.open(str(wav)) as w:
        rate = w.getframerate()
        data = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float64)
    n = int(len(data) * config.VOICE_SAMPLE_RATE / rate)
    x = np.interp(np.linspace(0, len(data) - 1, n), np.arange(len(data)), data)
    leading = np.zeros(config.VOICE_SAMPLE_RATE // 4)
    silence = np.zeros(config.VOICE_SAMPLE_RATE * 2)
    return np.concatenate([leading, x, silence]).astype(np.int16).tobytes()


def _recognise(audio: bytes, commands: voice_commands.VoiceCommandSet) -> list:
    decoder = voice_listener.UtteranceDecoder(
        voice_listener.create_recognizer(_model(), commands.grammar_phrases()))
    block = config.VOICE_SAMPLE_RATE * config.VOICE_BLOCK_MS // 1000 * 2
    finals = []
    for i in range(0, len(audio), block):
        update = decoder.feed(audio[i:i + block])
        if update is not None and update.final:
            finals.append(update)
    return finals


@pytest.mark.parametrize("phrase", PHRASES)
def test_spoken_phrase_maps_to_its_command(phrase, tmp_path):
    commands = voice_commands.VoiceCommandSet(voice_commands.DEFAULT_COMMANDS)
    finals = _recognise(_speech_16k(phrase, tmp_path), commands)
    matches = [commands.match(update.text) for update in finals if not update.error]
    matches = [match.action for match in matches if match and match.kind == "command"]
    assert matches == [commands.match(phrase).action], f"heard {finals!r}"


@pytest.mark.parametrize("speed", [115, 150, 185, 210])
def test_open_chrome_recognizes_the_whole_application_command(tmp_path, speed):
    entries = voice_commands.DEFAULT_COMMANDS + voice_commands.app_commands([{"name": "Chrome"}])
    # Reproduce the legacy conflicting short alias. It must never be executable.
    entries.append({"label": "Up", "phrases": ["up"], "action": "media:volumeup"})
    commands = voice_commands.VoiceCommandSet(entries)
    finals = _recognise(_speech_16k("open chrome", tmp_path, speed), commands)
    matches = [commands.match(update.text) for update in finals if not update.error]
    assert [match.action for match in matches if match] == ["launch:Chrome"], repr(finals)


@pytest.mark.parametrize("speech", [
    "update chrome", "turn it upside down", "please do not turn the volume up",
    "open chrome volume up", "volume up and volume down",
    "do not open chrome", "do not mute", "do not volume up", "do not play",
    "open firefox", "no mute", "please don't play",
])
def test_longer_speech_cannot_execute_a_recognized_fragment(speech, tmp_path):
    commands = voice_commands.VoiceCommandSet(
        voice_commands.DEFAULT_COMMANDS + voice_commands.app_commands([{"name": "Chrome"}]))
    finals = _recognise(_speech_16k(speech, tmp_path), commands)
    matches = [commands.match(update.text) for update in finals if not update.error]
    assert not any(match and match.kind == "command" for match in matches), repr(finals)
