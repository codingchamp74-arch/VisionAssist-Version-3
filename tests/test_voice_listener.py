"""Audio-level safeguards and worker cancellation, using a deterministic fake decoder."""

import json
import sys
import threading
from collections import deque
from types import SimpleNamespace

import pytest

import config
from src import voice_listener as vl

BLOCK = b"\0\0" * (config.VOICE_SAMPLE_RATE * config.VOICE_BLOCK_MS // 1000)


def result(text, confidence=1.0):
    return {"text": text, "result": [{"word": word, "conf": confidence} for word in text.split()]}


class Recognizer:
    def __init__(self, steps):
        self.steps = deque(steps)
        self.current = (False, {"partial": ""})

    def AcceptWaveform(self, _audio):
        self.current = self.steps.popleft() if self.steps else (False, {"partial": ""})
        return self.current[0]

    def Result(self):
        return json.dumps(self.current[1])

    def PartialResult(self):
        return json.dumps(self.current[1])


def consume(decoder, blocks=40):
    return [update for _ in range(blocks) if (update := decoder.feed(BLOCK)) is not None]


def test_misleading_up_partial_cannot_be_a_final_command():
    decoder = vl.UtteranceDecoder(Recognizer([
        (False, {"partial": "up"}), (False, {"partial": "open"}),
        (False, {"partial": "open chrome"}), (True, result("open chrome")),
    ]))
    first = decoder.feed(BLOCK)
    assert first.text == "up" and not first.final
    updates = consume(decoder)
    finals = [update for update in updates if update.final]
    assert len(finals) == 1 and finals[0].text == "open chrome" and finals[0].error is None


def test_brief_pause_between_words_is_joined_before_dispatch():
    decoder = vl.UtteranceDecoder(Recognizer([
        (True, result("open")),
        (False, {"partial": ""}), (False, {"partial": ""}),
        (False, {"partial": "chrome"}), (True, result("chrome")),
    ]))
    finals = [update for update in consume(decoder) if update.final]
    assert len(finals) == 1 and finals[0].text == "open chrome"


def test_native_final_is_not_dispatched_immediately():
    decoder = vl.UtteranceDecoder(Recognizer([(True, result("volume up"))]))
    assert not decoder.feed(BLOCK).final
    assert not any(update.final for update in consume(decoder, blocks=2))
    assert [update.text for update in consume(decoder) if update.final] == ["volume up"]


@pytest.mark.parametrize("confidence", [0.1, 0.79, None, float("nan"), float("inf"), True])
def test_uncertain_word_rejects_whole_command(confidence):
    data = result("volume up")
    data["result"][0]["conf"] = confidence
    assert vl.final_result_error(data) is not None


def test_unknown_word_is_not_removed_to_create_an_action():
    decoder = vl.UtteranceDecoder(Recognizer([(True, result("[unk] up"))]))
    final = next(update for update in consume(decoder) if update.final)
    assert final.text == "[unk] up" and final.error is not None


def test_missing_word_metadata_is_rejected():
    assert vl.final_result_error({"text": "open chrome"})
    assert vl.final_result_error({"text": "open chrome", "result": [{"word": "chrome", "conf": 1.0}]})


def test_good_complete_phrase_passes():
    assert vl.final_result_error(result("open chrome", 0.95)) is None


def test_unknown_vocab_word_cannot_be_silently_dropped_from_grammar(monkeypatch):
    captured = []

    class Kaldi:
        def __init__(self, _model, _rate, grammar):
            captured.extend(json.loads(grammar))

        def SetWords(self, value):
            assert value is True

    monkeypatch.setitem(sys.modules, "vosk", SimpleNamespace(KaldiRecognizer=Kaldi))
    model = SimpleNamespace(vosk_model_find_word=lambda word: -1 if word == "xyzzy" else 1)
    vl.create_recognizer(model, ["open chrome", "open xyzzy", "[unk]"])
    assert captured == ["open chrome", "[unk]"]


def test_stop_during_model_load_does_not_open_mic_or_deliver_commands(monkeypatch):
    loading, release = threading.Event(), threading.Event()
    delivered = []

    def load():
        loading.set()
        assert release.wait(3)
        return object()

    monkeypatch.setattr(vl, "load_model", load)
    monkeypatch.setitem(sys.modules, "sounddevice", SimpleNamespace(
        RawInputStream=lambda **_kwargs: pytest.fail("Cancelled worker must not open microphone")))
    listener = vl.VoiceListener(["volume up"], lambda *args: delivered.append(args))
    listener.start()
    assert loading.wait(3)
    worker = listener._thread
    try:
        listener.stop(timeout=0)
        assert listener.start() is False  # old worker still alive, cancellation must not clear
    finally:
        release.set()
        worker.join(timeout=3)
    assert not listener.running and not delivered


def test_audio_overflow_never_executes_a_truncated_command(monkeypatch):
    delivered, statuses = [], []
    monkeypatch.setattr(vl, "load_model", lambda: object())
    monkeypatch.setattr(vl, "create_recognizer", lambda *_: Recognizer([(True, result("volume up"))]))

    class Stream:
        def __init__(self, **kwargs):
            self.callback = kwargs["callback"]

        def __enter__(self):
            for _ in range(40):  # exceed the bounded audio queue
                self.callback(BLOCK, 0, None, False)
            return self

        def __exit__(self, *_args):
            pass

    monkeypatch.setitem(sys.modules, "sounddevice", SimpleNamespace(RawInputStream=Stream))
    listener = vl.VoiceListener(["volume up"], lambda *args: delivered.append(args), statuses.append)
    listener.start()
    listener._thread.join(timeout=3)
    assert not listener.running
    assert not delivered
    assert any("interrupted" in status for status in statuses)


def test_listener_delivers_uncertain_final_to_rejection_callback_only(monkeypatch):
    delivered, rejected = [], []
    monkeypatch.setattr(vl, "load_model", lambda: object())
    monkeypatch.setattr(vl, "create_recognizer", lambda *_: Recognizer([
        (False, {"partial": "volume up"}), (True, result("volume up", 0.4)),
    ]))

    class Stream:
        def __init__(self, **kwargs):
            self.callback = kwargs["callback"]

        def __enter__(self):
            for _ in range(20):
                self.callback(BLOCK, 0, None, False)
            return self

        def __exit__(self, *_args):
            pass

    monkeypatch.setitem(sys.modules, "sounddevice", SimpleNamespace(RawInputStream=Stream))

    def reject(text, reason):
        rejected.append((text, reason))
        listener.stop()  # stopping from inside a worker callback must not self-join

    listener = vl.VoiceListener(["volume up"], lambda *args: delivered.append(args), on_rejected=reject)
    listener.start()
    listener._thread.join(timeout=3)
    assert rejected and rejected[0][0] == "volume up"
    assert not any(final for _text, final in delivered)
    assert not listener.running