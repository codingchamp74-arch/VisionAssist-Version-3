"""
src/voice_commands.py — VisionAssist v3 offline voice-command logic (pure).

Normalising, optional "Vision …" wake word, EXACT phrase matching and the
recogniser grammar. A transcript must equal a library phrase after
normalisation, so "next" can never fire "next slide" by accident.

Unknown words remain in the transcript. Removing "[unk]" could turn
"[unk] up [unk]" into the unrelated command "up".
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_WAKE_RE = re.compile(r"^(?:hey\s+)?vision(?:\s+assist)?\s+")
_POLITE_RE = re.compile(r"^please\s+")
UNKNOWN_TOKEN = "[unk]"
_UNKNOWN_RE = re.compile(r"\[\s*unk\s*\]", re.IGNORECASE)
_NEGATION_RE = re.compile(r"\b(?:no|not|never|cancel|don t)\b")
# These fragments are too easy to confuse with parts of longer phrases.
UNSAFE_FRAGMENTS = frozenset({"up", "down", "left", "right", "open", "close", "on", "off", "next", "previous"})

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


def has_unknown(text: str) -> bool:
    return bool(_UNKNOWN_RE.search(text or ""))


def normalize(text: str) -> str:
    import unicodedata

    folded = unicodedata.normalize("NFD", text or "")
    folded = "".join(ch for ch in folded if unicodedata.category(ch) != "Mn")
    folded = _UNKNOWN_RE.sub(f" {UNKNOWN_TOKEN} ", folded.lower())
    folded = re.sub(r"[^a-z0-9\[\]\s]", " ", folded)
    return re.sub(r"\s+", " ", folded).strip()


def app_commands(apps: list[dict]) -> list[dict]:
    """Only registered, enabled applications receive spoken launch phrases."""
    return [
        {"label": f"Open {app['name']}",
         "phrases": [f"open {normalize(app['name'])}", f"launch {normalize(app['name'])}"],
         "action": f"launch:{app['name']}"}
        for app in apps
        if isinstance(app, dict) and app.get("enabled", True)
        and isinstance(app.get("name"), str) and normalize(app["name"])
    ]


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
        self.issues: list[str] = []
        self._ambiguous: set[str] = set()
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
            unsafe = [p for p in phrases if p in UNSAFE_FRAGMENTS or has_unknown(p)]
            for phrase in unsafe:
                self.issues.append(f'Ignored unsafe phrase "{phrase}". Use a full phrase, such as "volume up".')
            phrases = tuple(p for p in phrases if p not in unsafe)
            if not phrases:
                continue
            label = str(entry.get("label") or phrases[0].title()).strip()
            command = VoiceCommand(label=label, phrases=phrases, action=action)
            self.commands.append(command)
            for phrase in phrases:
                if phrase in self._ambiguous:
                    continue
                previous = self._index.get(phrase)
                if previous is not None and previous.action != action:
                    self._index.pop(phrase)
                    self._ambiguous.add(phrase)
                    self.issues.append(f'Ignored conflicting phrase "{phrase}"; it maps to more than one action.')
                else:
                    self._index[phrase] = command

    @property
    def signature(self) -> tuple:
        return self.wake_word, tuple(sorted((phrase, command.action) for phrase, command in self._index.items()))

    def phrases(self) -> list[str]:
        return list(self._index)

    def grammar_phrases(self) -> list[str]:
        # Keep unprefixed phrases even in wake mode: decoding "mute" as "vision
        # mute" just because the grammar omits it would defeat the wake check.
        prefixes = ("", "please ", "vision ", "vision assist ", "hey vision ",
                    "hey vision assist ", "vision please ", "vision assist please ",
                    "hey vision please ", "hey vision assist please ")
        variants = [prefix + phrase for phrase in self.phrases() for prefix in prefixes]
        # Negative speech must be representable even though it is NOT executable.
        # A command-only grammar can otherwise drop "do not" with high confidence.
        guards = [prefix + phrase for phrase in variants
                  for prefix in ("do not ", "don't ", "never ", "cancel ", "no ",
                                 "please do not ", "please don't ")]
        return list(dict.fromkeys(variants + guards)) + [UNKNOWN_TOKEN]

    def match(self, text: str) -> VoiceMatch | None:
        if has_unknown(text):
            return None
        cleaned = normalize(text)
        if _NEGATION_RE.search(cleaned):
            return None
        wake = _WAKE_RE.match(cleaned)
        if wake:
            cleaned = cleaned[wake.end():]
        elif self.wake_word:
            return VoiceMatch(kind="wake") if cleaned else None
        cleaned = _POLITE_RE.sub("", cleaned)
        if not cleaned or cleaned in UNSAFE_FRAGMENTS:
            return None
        command = self._index.get(cleaned)
        if command is None:
            return None
        return VoiceMatch(kind="command", label=command.label, action=command.action, phrase=cleaned)
