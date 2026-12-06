"""
src/voice_listener.py — offline speech recognition on a background thread.

* The Vosk model is loaded ONCE per process and cached; starting to listen
  again is instant, and ``preload_async`` warms it while the window opens.
* Microphone audio is fed in 100 ms blocks (see config.VOICE_BLOCK_MS) with
  low input latency, and each block updates ``listener.level`` so the UI can
  show a live meter without any extra queue traffic.
* Partial hypotheses update the caption only. Final segments are held briefly
  so a pause between words cannot immediately execute a short fragment.
* Unknown or low-confidence words reject the whole utterance. A grammar is
  recognition guidance, not a guarantee that unrelated speech is harmless.
"""

from __future__ import annotations

import json
import math
import os
import queue
import threading
from dataclasses import dataclass
from typing import Any, Callable

import numpy as np

import config
from src import model_store
from src.voice_commands import UNKNOWN_TOKEN, has_unknown, normalize

ResultFn = Callable[[str, bool], None]
StatusFn = Callable[[str], None]
RejectFn = Callable[[str, str], None]

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_MODELS: dict[str, Any] = {}
_MODEL_LOCK = threading.Lock()


# ── availability & model management ───────────────────────────────────────

def model_path() -> str:
    path = config.VOICE_MODEL_DIR
    return path if os.path.isabs(path) else os.path.join(_ROOT, path)


def model_installed() -> bool:
    return model_store.model_dir_ready(model_path())


def packages_ok() -> tuple[bool, str]:
    try:
        import vosk  # noqa: F401
    except Exception:
        return False, "Install the 'vosk' package to enable voice commands."
    try:
        import sounddevice  # noqa: F401
    except Exception:
        return False, "The microphone library (sounddevice) is not available."
    return True, ""


def availability() -> tuple[bool, str]:
    """(ready, message) — checks the model first, then the packages."""
    if not model_installed():
        return False, "Voice model missing. Download it, or import the Vosk ZIP."
    ok, message = packages_ok()
    return (True, "Voice commands ready.") if ok else (False, message)


def load_model(path: str | None = None) -> Any:
    """Return the cached Vosk model, loading it on first use."""
    path = path or model_path()
    with _MODEL_LOCK:
        model = _MODELS.get(path)
        if model is None:
            from vosk import Model, SetLogLevel

            SetLogLevel(-1)
            model = Model(path)
            _MODELS[path] = model
        return model


def preload_async() -> None:
    """Warm the model in the background so the first 'listen' starts instantly."""
    if not model_installed():
        return

    def warm() -> None:
        try:
            load_model()
        except Exception:
            pass  # reported properly when the user actually starts listening

    threading.Thread(target=warm, name="voice-preload", daemon=True).start()


def download_model(progress: model_store.ProgressFn | None = None,
                   archive_path: str | None = None) -> str:
    path = model_path()
    with _MODEL_LOCK:
        _MODELS.pop(path, None)  # a reinstall must not reuse a stale model
    return model_store.ensure_zip_dir(
        path, config.VOICE_MODEL_URL, config.VOICE_MODEL_MIN_BYTES,
        progress=progress, label="Downloading voice model",
        mirrors=config.VOICE_MODEL_MIRRORS, archive_path=archive_path,
        expected_sha256=config.VOICE_MODEL_SHA256 if archive_path is None else None)


def final_result_error(result: dict) -> str | None:
    """Fail closed if Vosk did not confidently recognize every word."""
    text = result.get("text", "")
    if not isinstance(text, str) or not text.strip():
        return "No complete phrase was recognized."
    if has_unknown(text):
        return "Some words were not understood. Please repeat the complete command."
    words = result.get("result")
    if not isinstance(words, list) or not words:
        return "Speech confidence is unavailable. Nothing was executed."
    tokens = []
    for word in words:
        if not isinstance(word, dict) or not isinstance(word.get("word"), str):
            return "Incomplete recognition result. Please repeat the command."
        confidence = word.get("conf")
        if (isinstance(confidence, bool) or not isinstance(confidence, (int, float))
                or not math.isfinite(confidence)
                or not config.VOICE_MIN_WORD_CONFIDENCE <= confidence <= 1.0):
            return "Speech was uncertain. Please repeat the whole command clearly."
        tokens.append(word["word"])
    if has_unknown(" ".join(tokens)) or normalize(" ".join(tokens)) != normalize(text):
        return "Incomplete recognition result. Please repeat the command."
    return None


def create_recognizer(model: Any, grammar: list[str]) -> Any:
    """Use only complete phrases whose words are in this model's vocabulary."""
    from vosk import KaldiRecognizer

    phrases = [phrase for phrase in grammar if phrase != UNKNOWN_TOKEN]
    if hasattr(model, "vosk_model_find_word"):
        vocabulary = {word: model.vosk_model_find_word(word) >= 0
                      for phrase in phrases for word in phrase.split()}
        phrases = [phrase for phrase in phrases if all(vocabulary[w] for w in phrase.split())]
    if not phrases:
        raise ValueError("No complete command phrases are supported by the installed voice model.")
    recognizer = KaldiRecognizer(model, config.VOICE_SAMPLE_RATE,
                                 json.dumps(list(dict.fromkeys(phrases)) + [UNKNOWN_TOKEN]))
    recognizer.SetWords(True)
    return recognizer


@dataclass(frozen=True)
class SpeechUpdate:
    text: str
    final: bool
    error: str | None = None


class UtteranceDecoder:
    """Collect native Vosk segments until a complete speech turn settles.

    Some Vosk releases cannot configure endpoint delays. Holding final segments
    in audio time also works on those versions and joins words across a brief
    pause. Shutdown never flushes an unfinished buffer into a desktop action.
    """

    def __init__(self, recognizer: Any) -> None:
        self.recognizer = recognizer
        self._seconds = 0.0
        self._started: float | None = None
        self._ended: float | None = None
        self._parts: list[dict] = []
        self._caption = ""

    def feed(self, audio: bytes) -> SpeechUpdate | None:
        self._seconds += len(audio) / (config.VOICE_SAMPLE_RATE * 2)
        partial = ""
        if self.recognizer.AcceptWaveform(audio):
            result = json.loads(self.recognizer.Result())
            if result.get("text", "").strip():
                self._parts.append(result)
                self._ended = self._seconds
        else:
            partial = json.loads(self.recognizer.PartialResult()).get("partial", "").strip()

        text = " ".join([part["text"].strip() for part in self._parts] + ([partial] if partial else []))
        if text and self._started is None:
            self._started = self._seconds
        if self._started is not None and self._seconds - self._started > config.VOICE_MAX_UTTERANCE_SEC:
            raise RuntimeError("Speech turn was too long. Nothing executed; restart listening and say one command.")

        if self._parts and not partial and self._ended is not None:
            if self._seconds - self._ended >= config.VOICE_FINAL_SETTLE_SEC:
                # Validate each segment too: missing word metadata in one must
                # not be concealed by good metadata from another segment.
                error = next((reason for part in self._parts
                              if (reason := final_result_error(part)) is not None), None)
                self._parts.clear()
                self._started = self._ended = None
                self._caption = ""
                return SpeechUpdate(text, final=True, error=error)

        if text != self._caption:
            self._caption = text
            return SpeechUpdate(text, final=False)
        return None


# ── listener thread ───────────────────────────────────────────────────────

class VoiceListener:
    def __init__(self, grammar: list[str], on_result: ResultFn, on_status: StatusFn | None = None,
                 on_rejected: RejectFn | None = None) -> None:
        self._grammar = grammar
        self._on_result = on_result
        self._on_status = on_status or (lambda _message: None)
        self._on_rejected = on_rejected or (lambda _text, reason: self._on_status(reason))
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._lost_audio = threading.Event()
        self._audio: queue.Queue[bytes] = queue.Queue(maxsize=32)
        self.level = 0.0   # 0..1 loudness of recent audio, for the UI meter

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> bool:
        if self.running:
            return not self._stop.is_set()
        # Never clear the cancellation flag of a worker that is still alive.
        self._stop = threading.Event()
        self._lost_audio = threading.Event()
        self._audio = queue.Queue(maxsize=32)
        self._thread = threading.Thread(target=self._run, name="voice-listener", daemon=True)
        self._thread.start()
        return True

    def stop(self, timeout: float = 2.0) -> None:
        self._stop.set()
        thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=timeout)
        if thread is None or not thread.is_alive():
            self._thread = None
        self.level = 0.0

    def _run(self) -> None:
        try:
            import sounddevice as sd
        except Exception as exc:
            self._on_status(f"Voice unavailable: {exc}")
            return
        try:
            model = load_model()
            if self._stop.is_set():
                return
            decoder = UtteranceDecoder(create_recognizer(model, self._grammar))
        except Exception as exc:
            self._on_status(f"Could not load voice model: {exc}")
            return

        block = config.VOICE_SAMPLE_RATE * config.VOICE_BLOCK_MS // 1000

        def callback(indata, _frames, _time, status) -> None:
            if self._stop.is_set():
                return
            if status:
                self._lost_audio.set()
                return
            data = bytes(indata)
            samples = np.frombuffer(data, dtype=np.int16).astype(np.float32)
            if samples.size:
                rms = float(np.sqrt(np.mean(samples * samples)))
                self.level = max(min(1.0, rms / 6000.0), self.level * 0.8)
            try:
                self._audio.put_nowait(data)
            except queue.Full:
                # Losing "don't" or "open" can change the intent completely.
                self._lost_audio.set()

        try:
            if self._stop.is_set():
                return
            with sd.RawInputStream(samplerate=config.VOICE_SAMPLE_RATE, blocksize=block,
                                   dtype="int16", channels=1, latency="low", callback=callback):
                if self._stop.is_set():
                    return
                self._on_status("Listening")
                while not self._stop.is_set():
                    if self._lost_audio.is_set():
                        raise RuntimeError("Audio was interrupted. Nothing executed; restart listening.")
                    try:
                        data = self._audio.get(timeout=0.2)
                    except queue.Empty:
                        continue
                    update = decoder.feed(data)
                    if self._stop.is_set() or self._lost_audio.is_set():
                        continue
                    if update is not None:
                        if update.error:
                            self._on_rejected(update.text, update.error)
                        else:
                            self._on_result(update.text, update.final)
        except Exception as exc:
            self._on_status(f"Microphone error: {exc}")
        finally:
            self.level = 0.0
            self._on_status("Stopped")
