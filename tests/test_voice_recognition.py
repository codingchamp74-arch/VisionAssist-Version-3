"""
Recognises real synthesised speech with the downloaded Vosk model, using the
same command grammar the microphone thread uses.

Skipped unless espeak-ng is installed and the voice model has been downloaded
(Voice page → Download voice model). No microphone is needed.
"""

from __future__ import annotations

import json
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


def _speech_16k(text: str, tmp_path) -> bytes:
    wav = tmp_path / "speech.wav"
    subprocess.run(["espeak-ng", "-v", "en-us", "-s", "150", "-w", str(wav), text], check=True)
    import wave

    with wave.open(str(wav)) as w:
        rate = w.getframerate()
        data = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float64)
    n = int(len(data) * config.VOICE_SAMPLE_RATE / rate)
    x = np.interp(np.linspace(0, len(data) - 1, n), np.arange(len(data)), data)
    silence = np.zeros(config.VOICE_SAMPLE_RATE // 2)
    return np.concatenate([x, silence]).astype(np.int16).tobytes()


def _recognise(audio: bytes, grammar: list[str]) -> str:
    from vosk import KaldiRecognizer

    rec = KaldiRecognizer(_model(), config.VOICE_SAMPLE_RATE, json.dumps(grammar))
    block = config.VOICE_SAMPLE_RATE // 4 * 2          # 0.25 s of int16 samples in bytes
    finals = []
    for i in range(0, len(audio), block):
        if rec.AcceptWaveform(audio[i:i + block]):
            finals.append(json.loads(rec.Result())["text"])
    finals.append(json.loads(rec.FinalResult())["text"])
    return " ".join(t for t in finals if t).strip()


@pytest.mark.parametrize("phrase", PHRASES)
def test_spoken_phrase_maps_to_its_command(phrase, tmp_path):
    commands = voice_commands.VoiceCommandSet(voice_commands.DEFAULT_COMMANDS)
    heard = _recognise(_speech_16k(phrase, tmp_path), commands.grammar_phrases())
    match = commands.match(heard)
    assert match is not None and match.kind == "command", f"heard {heard!r}"
