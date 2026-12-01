"""
src/voice_listener.py — offline speech recognition on a background thread.

* The Vosk model is loaded ONCE per process and cached; starting to listen
  again is instant, and ``preload_async`` warms it while the window opens.
* Microphone audio is fed in 100 ms blocks (see config.VOICE_BLOCK_MS) with
  low input latency, and each block updates ``listener.level`` so the UI can
  show a live meter without any extra queue traffic.
* Recognition is grammar-constrained (the command phrases plus [unk]), so
  random speech cannot trigger actions.
"""

from __future__ import annotations

import json
import os
import queue
import threading
from typing import Any, Callable

import numpy as np

import config
from src import model_store
from src.voice_commands import strip_unknown

ResultFn = Callable[[str, bool], None]
StatusFn = Callable[[str], None]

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


# ── listener thread ───────────────────────────────────────────────────────

class VoiceListener:
    def __init__(self, grammar: list[str], on_result: ResultFn, on_status: StatusFn | None = None) -> None:
        self._grammar = grammar
        self._on_result = on_result
        self._on_status = on_status or (lambda _message: None)
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._audio: queue.Queue[bytes] = queue.Queue(maxsize=32)
        self.level = 0.0   # 0..1 loudness of recent audio, for the UI meter

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        if self.running:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="voice-listener", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 2.0) -> None:
        self._stop.set()
        thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=timeout)
        self._thread = None
        self.level = 0.0

    def _run(self) -> None:
        try:
            import sounddevice as sd
            from vosk import KaldiRecognizer
        except Exception as exc:
            self._on_status(f"Voice unavailable: {exc}")
            return
        try:
            model = load_model()
            recognizer = KaldiRecognizer(model, config.VOICE_SAMPLE_RATE, json.dumps(self._grammar))
        except Exception as exc:
            self._on_status(f"Could not load voice model: {exc}")
            return

        block = config.VOICE_SAMPLE_RATE * config.VOICE_BLOCK_MS // 1000

        def callback(indata, _frames, _time, status) -> None:
            if status:
                return
            data = bytes(indata)
            samples = np.frombuffer(data, dtype=np.int16).astype(np.float32)
            if samples.size:
                rms = float(np.sqrt(np.mean(samples * samples)))
                self.level = max(min(1.0, rms / 6000.0), self.level * 0.8)
            try:
                self._audio.put_nowait(data)
            except queue.Full:
                pass  # recognition is behind; dropping a block is better than lag

        try:
            with sd.RawInputStream(samplerate=config.VOICE_SAMPLE_RATE, blocksize=block,
                                   dtype="int16", channels=1, latency="low", callback=callback):
                self._on_status("Listening")
                last_partial = ""
                while not self._stop.is_set():
                    try:
                        data = self._audio.get(timeout=0.2)
                    except queue.Empty:
                        continue
                    if recognizer.AcceptWaveform(data):
                        text = strip_unknown(json.loads(recognizer.Result()).get("text", ""))
                        last_partial = ""
                        if text:
                            self._on_result(text, True)
                    else:
                        partial = strip_unknown(json.loads(recognizer.PartialResult()).get("partial", ""))
                        if partial and partial != last_partial:
                            last_partial = partial
                            self._on_result(partial, False)
        except Exception as exc:
            self._on_status(f"Microphone error: {exc}")
        finally:
            self.level = 0.0
            self._on_status("Stopped")
