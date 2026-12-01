"""
src/voice_commands.py — VisionAssist v3 offline voice-command logic (pure).

Normalising, optional "Vision …" wake word, EXACT phrase matching and the
recogniser grammar. A transcript must equal a library phrase after
normalisation, so "next" can never fire "next slide" by accident.

Vosk emits "[unk]" for out-of-grammar words ("[unk] mute"); strip_unknown()
removes it before matching so short commands still land.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_WAKE_RE = re.compile(r"^(?:hey\s+)?vision(?:\s+assist)?\s+")
_POLITE_RE = re.compile(r"^please\s+")
UNKNOWN_TOKEN = "[unk]"

DEFAULT_COMMANDS: list[dict] = [
    {"label": "Play / pause", "phrases": ["play", "pause", "play pause", "toggle playback"], "action": "media:playpause"},
    {"label": "Next track", "phrases": ["next track", "next song", "skip"], "action": "media:nexttrack"},
    {"label": "Previous track", "phrases": ["previous track", "previous song"], "action": "media:prevtrack"},
    {"label": "Volume up", "phrases": ["volume up", "louder", "turn it up"], "action": "media:volumeup"},
    {"label": "Volume down", "phrases": ["volume down", "quieter", "turn it down"], "action": "media:volumedown"},
    {"label": "Mute", "phrases": ["mute", "mute audio", "silence"], "action": "media:volumemute"},
    {"label": "Show desktop", "phrases": ["show desktop"], "action": "media:showdesktop"},
    {"label": "Switch window", "phrases": ["switch window", "next window"], "action": "media:switchwin"},
    {"label": "Snap left", "phrases": ["snap left", "move left"], "action": "media:winsnapleft"},
    {"label": "Snap right", "phrases": ["snap right", "move right"], "action": "media:winsnapperight"},
    {"label": "Maximize", "phrases": ["maximize", "maximize window"], "action": "media:winmax"},
    {"label": "Minimize", "phrases": ["minimize", "minimize window"], "action": "media:winmin"},
    {"label": "Screenshot", "phrases": ["screenshot", "take screenshot", "capture screen"], "action": "media:screenshot"},
    {"label": "Undo", "phrases": ["undo", "undo that"], "action": "media:undo"},
    {"label": "Redo", "phrases": ["redo"], "action": "media:redo"},
    {"label": "Zoom in", "phrases": ["zoom in", "bigger"], "action": "media:zoomin"},
    {"label": "Zoom out", "phrases": ["zoom out", "smaller"], "action": "media:zoomout"},
    {"label": "Next slide", "phrases": ["next slide", "advance slide"], "action": "media:right"},
    {"label": "Previous slide", "phrases": ["previous slide", "back slide"], "action": "media:left"},
    {"label": "Start slideshow", "phrases": ["start presentation", "start slideshow"], "action": "media:f5"},
    {"label": "End slideshow", "phrases": ["end presentation", "exit presentation"], "action": "media:escape"},
    {"label": "Black screen", "phrases": ["black screen", "hide slides"], "action": "media:b"},
]


def strip_unknown(text: str) -> str:
    return " ".join((text or "").replace(UNKNOWN_TOKEN, " ").split())


def normalize(text: str) -> str:
    import unicodedata

    folded = unicodedata.normalize("NFD", strip_unknown(text))
    folded = "".join(ch for ch in folded if unicodedata.category(ch) != "Mn")
    folded = re.sub(r"[^a-z0-9\s]", " ", folded.lower())
    return re.sub(r"\s+", " ", folded).strip()


@dataclass(frozen=True)
class VoiceCommand:
    label: str
    phrases: tuple[str, ...]
    action: str


@dataclass(frozen=True)
class VoiceMatch:
    kind: str  # "command" | "wake"
    label: str = ""
    action: str | None = None
    phrase: str | None = None


class VoiceCommandSet:
    def __init__(self, entries: list[dict] | None = None, wake_word: bool = False) -> None:
        self.wake_word = wake_word
        self.commands: list[VoiceCommand] = []
        self._index: dict[str, VoiceCommand] = {}
        for entry in entries or []:
            if not isinstance(entry, dict):
                continue
            action = str(entry.get("action", "")).strip()
            raw = entry.get("phrases")
            if raw is None and entry.get("phrase"):
                raw = [entry["phrase"]]
            if not action or not isinstance(raw, list):
                continue
            phrases = tuple(dict.fromkeys(p for p in (normalize(str(x)) for x in raw) if p))
            if not phrases:
                continue
            label = str(entry.get("label") or phrases[0].title()).strip()
            command = VoiceCommand(label=label, phrases=phrases, action=action)
            self.commands.append(command)
            for phrase in phrases:
                self._index.setdefault(phrase, command)

    def phrases(self) -> list[str]:
        return [p for c in self.commands for p in c.phrases]

    def grammar_phrases(self) -> list[str]:
        base = self.phrases()
        if not self.wake_word:
            return base + [UNKNOWN_TOKEN]
        variants = [f"{prefix} {p}" for p in base for prefix in ("vision", "hey vision")]
        return base + variants + [UNKNOWN_TOKEN]

    def match_partial(self, text: str) -> VoiceMatch | None:
        """
        Match a PARTIAL (still-being-spoken) transcript for instant execution.

        Only fires when the phrase is unambiguous: if a longer phrase starts with
        the same words ("play" vs "play pause"), we wait for the final result.
        Wake-word mode never fires early, because the wake word must come first.
        """
        if self.wake_word:
            return None
        cleaned = _POLITE_RE.sub("", _WAKE_RE.sub("", normalize(text)))
        if not cleaned:
            return None
        command = self._index.get(cleaned)
        if command is None:
            return None
        if any(phrase.startswith(cleaned + " ") for phrase in self._index):
            return None
        return VoiceMatch(kind="command", label=command.label, action=command.action, phrase=cleaned)

    def match(self, text: str) -> VoiceMatch | None:
        cleaned = normalize(text)
        wake = _WAKE_RE.match(cleaned)
        if wake:
            cleaned = cleaned[wake.end():]
        elif self.wake_word:
            return VoiceMatch(kind="wake") if cleaned else None
        cleaned = _POLITE_RE.sub("", cleaned)
        if not cleaned:
            return None
        command = self._index.get(cleaned)
        if command is None:
            return None
        return VoiceMatch(kind="command", label=command.label, action=command.action, phrase=cleaned)
