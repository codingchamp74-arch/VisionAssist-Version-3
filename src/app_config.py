"""
src/app_config.py — VisionAssist v3 configuration store.

Owns data/visionassist_config.json: defaults, merging, validation and saving.

Shape
-----
    registered_apps : [{name, type, path_or_url, launch_gesture, enabled}]
    profiles.<name> : {description, gesture_actions: {HAND: action},
                       face_actions: {expression: action}}
    active_profile  : the profile in use
    auto_profile    : {exe → profile}
    face            : {enabled, sensitivity, hold_sec, cooldown_sec,
                       enabled_gestures, baseline}
    voice           : {enabled, wake_word, commands: [{label, phrases, action}]}
    settings        : {preview_mode, quick_actions, auto_profile_enabled, …}

An action is "media:<key>" (see src/os_actions.py), "launch:<app name>" or
"demo:<name>". Every input (hand, face, voice, button) uses the same strings.
"""

from __future__ import annotations

import json
import os
import re
import time
from copy import deepcopy
from pathlib import Path
from typing import Any

from src import os_actions
from src.face_gestures import FACE_GESTURES, clean_baseline
from src.voice_commands import DEFAULT_COMMANDS

_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = _ROOT / "data"
CONFIG_FILE = DATA_DIR / "visionassist_config.json"

HAND_ORDER: tuple[str, ...] = (
    "OPEN_PALM", "FIST", "THUMBS_UP", "THUMBS_DOWN", "POINTING",
    "PEACE", "THREE_FINGERS", "FOUR_FINGERS", "HORNS", "CALL_ME",
)
VALID_GESTURES = set(HAND_ORDER)
ACTION_KINDS = ("media", "launch", "demo")
QUICK_SLOTS = 9

# Plain-English workflow titles & descriptions shown across the app.
WORKFLOW_META: dict[str, tuple[str, str]] = {
    "media": ("Media & Music", "Control playback, tracks, mute and volume in Spotify, YouTube or VLC."),
    "presentation": ("Presentations", "Advance slides, start/exit slideshows and blackout the screen from afar."),
    "window": ("Window Desk", "Snap windows side-by-side, maximize, switch apps and snip screenshots."),
    "launch": ("App Launcher", "Open your registered desktop apps and websites with one held gesture."),
    "demo": ("Practice Sandbox", "Test gestures on virtual demo slides without sending any OS keys."),
}

_URL_RE = re.compile(r"^https?://", re.IGNORECASE)
_WIN_PATH_RE = re.compile(r"^[A-Za-z]:[\\\\/]")

GESTURE_LABELS = {
    "OPEN_PALM": "Open Palm 🖐",
    "FIST": "Fist ✊",
    "THUMBS_UP": "Thumbs Up 👍",
    "POINTING": "Pointing ☝",
    "PEACE": "Peace ✌",
    "THREE_FINGERS": "Three Fingers 3️⃣",
    "FOUR_FINGERS": "Four Fingers 4️⃣",
    "THUMBS_DOWN": "Thumbs Down 👎",
    "HORNS": "Horns 🤘",
    "CALL_ME": "Call Me 🤙",
}

# What the Home screen's nine quick-action tiles fire by default.
QUICK_DEFAULT_ACTIONS: list[str] = [
    "media:prevtrack", "media:playpause", "media:nexttrack",
    "media:volumedown", "media:volumemute", "media:volumeup",
    "media:showdesktop", "media:screenshot", "media:switchwin",
]

_DEFAULT_FACE_ACTIONS: dict[str, dict[str, str]] = {
    "media": {
        "wink-left": "media:prevtrack",
        "wink-right": "media:nexttrack",
        "smile": "media:playpause",
        "mouth-open": "media:volumemute",
        "brow-raise": "media:volumeup",
    },
    "window": {
        "wink-left": "media:winsnapleft",
        "wink-right": "media:winsnapperight",
        "smile": "media:switchwin",
        "mouth-open": "media:showdesktop",
        "brow-raise": "media:winmax",
    },
    "presentation": {
        "wink-left": "media:left",
        "wink-right": "media:right",
        "smile": "media:f5",
        "mouth-open": "media:escape",
        "brow-raise": "media:b",
    },
    "demo": {},
    "launch": {},
}

_DEFAULT_CONFIG: dict[str, Any] = {
    "schema_version": 1,   # new keys are merged in from defaults, so no migration is needed
    "registered_apps": [
        {"name": "Notepad", "type": "app", "path_or_url": "notepad.exe",
         "launch_gesture": "THUMBS_UP", "enabled": True},
        {"name": "Google", "type": "website", "path_or_url": "https://www.google.com",
         "launch_gesture": "PEACE", "enabled": True},
    ],
    "profiles": {
        "demo": {
            "description": "Original demo actions (no real PC actions)",
            "gesture_actions": {
                "OPEN_PALM": "demo:Toggle Mode",
                "FIST": "demo:Pause / Resume",
                "THUMBS_UP": "demo:Next Slide",
                "POINTING": "demo:Prev Slide",
                "PEACE": "demo:Select / Deselect",
            },
        },
        "media": {
            "description": "System media keys — Spotify, VLC, browser, …",
            "gesture_actions": {
                "OPEN_PALM": "media:playpause",
                "FIST": "media:stop",
                "THUMBS_UP": "media:nexttrack",
                "POINTING": "media:prevtrack",
                "PEACE": "media:volumemute",
                "THREE_FINGERS": "media:volumeup",
                "FOUR_FINGERS": "media:volumedown",
            },
        },
        "presentation": {
            "description": "Slide presentation controls",
            "gesture_actions": {
                "OPEN_PALM": "media:f5",
                "FIST": "media:escape",
                "THUMBS_UP": "media:right",
                "POINTING": "media:left",
                "PEACE": "media:b",
                "THUMBS_DOWN": "media:w",
                "HORNS": "media:home",
            },
        },
        "window": {
            "description": "Window management — maximise, snap, switch, screenshot",
            "gesture_actions": {
                "OPEN_PALM": "media:winmax",
                "FIST": "media:winmin",
                "THUMBS_UP": "media:winsnapperight",
                "POINTING": "media:winsnapleft",
                "PEACE": "media:showdesktop",
                "HORNS": "media:screenshot",
                "CALL_ME": "media:switchwin",
                "THREE_FINGERS": "media:volumeup",
                "FOUR_FINGERS": "media:volumedown",
            },
        },
        "launch": {"description": "Launch mode — gestures open apps and websites", "gesture_actions": {}},
    },
    "active_profile": "media",
    "auto_profile": {
        "powerpnt.exe": "presentation", "soffice.bin": "presentation", "evince.exe": "presentation",
        "spotify.exe": "media", "vlc.exe": "media", "wmplayer.exe": "media",
        "firefox.exe": "media", "msedge.exe": "media", "chrome.exe": "media",
        "explorer.exe": "window", "code.exe": "window",
    },
    "hands": {
        "enabled": True,
        "sensitivity": 0.45,        # 0 = strict, 0.5 = balanced, 1 = responsive
        "hold_frames": 10,          # steady frames required before firing
        "cooldown_sec": 1.6,
        "require_still": True,      # ignore hands waving or reaching across frame
        "enabled_gestures": list(HAND_ORDER),
    },
    "face": {
        "enabled": True, "sensitivity": 0.40, "hold_sec": 0.55, "cooldown_sec": 1.6,
        "suppress_while_speaking": True,  # pause mouth/smile while talking to Voice
        "enabled_gestures": list(FACE_GESTURES),
        "baseline": {},          # filled by "Calibrate neutral face"
    },
    "voice": {
        "enabled": False,        # start listening automatically on launch
        "wake_word": False,
        "commands": [dict(c) for c in DEFAULT_COMMANDS],
    },
    "settings": {
        "preview_mode": False,   # simulate every action; nothing is sent to the OS
        "quick_actions": list(QUICK_DEFAULT_ACTIONS),
        "auto_profile_enabled": True,
        "camera_on_minimize": True,
        "always_on_top": False,
    },
}

for _name, _profile in _DEFAULT_CONFIG["profiles"].items():
    _profile.setdefault("face_actions", deepcopy(_DEFAULT_FACE_ACTIONS.get(_name, {})))


# ── loading, merging, saving ───────────────────────────────────────────────

def default_config() -> dict[str, Any]:
    return _validate(deepcopy(_DEFAULT_CONFIG))


def load() -> dict[str, Any]:
    """Load the config, creating defaults on first run. Raises RuntimeError if unreadable."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    if not CONFIG_FILE.exists():
        cfg = default_config()
        _write(cfg)
        return cfg
    try:
        with open(CONFIG_FILE, encoding="utf-8") as fh:
            saved = json.load(fh)
    except (json.JSONDecodeError, OSError) as exc:
        raise RuntimeError(f"Cannot read config file {CONFIG_FILE}: {exc}") from exc
    if not isinstance(saved, dict):
        raise RuntimeError(f"Config file {CONFIG_FILE} must contain a JSON object.")
    return _validate(_merge(_DEFAULT_CONFIG, saved))


def backup_corrupt() -> str | None:
    """Move an unreadable config aside so the app can start with defaults."""
    if not CONFIG_FILE.exists():
        return None
    target = CONFIG_FILE.with_name(f"visionassist_config.corrupt-{time.strftime('%Y%m%d-%H%M%S')}.json")
    os.replace(CONFIG_FILE, target)
    return str(target)


def save(cfg: dict[str, Any]) -> None:
    _write(_validate(cfg))


def export_settings(cfg: dict[str, Any], path: str | os.PathLike) -> str:
    _write_json(Path(path), _validate(deepcopy(cfg)))
    return str(path)


def import_settings(path: str | os.PathLike) -> dict[str, Any]:
    """Read a settings file exported earlier. Raises ValueError if it is not one."""
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError("That file is not a valid VisionAssist settings file.") from exc
    if not isinstance(data, dict) or "profiles" not in data:
        raise ValueError("That file is not a VisionAssist settings file.")
    return _validate(_merge(_DEFAULT_CONFIG, data))


def _merge(defaults: dict[str, Any], saved: dict[str, Any]) -> dict[str, Any]:
    """Defaults first; saved values override. Nested settings dicts merge key by key."""
    out = deepcopy(defaults)
    for key, value in saved.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = {**out[key], **value}
        else:
            out[key] = value
    for name, profile in out.get("profiles", {}).items():
        if isinstance(profile, dict) and "face_actions" not in profile:
            profile["face_actions"] = deepcopy(_DEFAULT_FACE_ACTIONS.get(name, {}))
    return out


def _write(cfg: dict[str, Any]) -> None:
    _write_json(CONFIG_FILE, cfg)


def _write_json(path: Path, data: dict[str, Any]) -> None:
    """Atomic write: a crash mid-save can never leave a half-written config."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, ensure_ascii=False)
    os.replace(tmp, path)


# ── validation ─────────────────────────────────────────────────────────────

def _validate(cfg: dict[str, Any]) -> dict[str, Any]:
    cfg["registered_apps"] = _clean_apps(cfg.get("registered_apps", []))

    profiles = cfg.get("profiles")
    if not isinstance(profiles, dict):
        profiles = {}
    for prof in profiles.values():
        if not isinstance(prof, dict):
            continue
        raw = prof.get("gesture_actions", {})
        prof["gesture_actions"] = (
            {g: a for g, a in raw.items() if g in VALID_GESTURES and isinstance(a, str)}
            if isinstance(raw, dict) else {})
    cfg["profiles"] = profiles
    if cfg.get("active_profile") not in profiles:
        cfg["active_profile"] = next(iter(profiles), "demo")

    _sanitize_face_voice_settings(cfg)
    return cfg


def _clean_apps(apps: Any) -> list[dict[str, Any]]:
    seen: set[str] = set()
    out: list[dict[str, Any]] = []
    for app in apps if isinstance(apps, list) else []:
        if not isinstance(app, dict):
            continue
        name = str(app.get("name", "")).strip()
        if not name or name in seen:
            continue
        seen.add(name)
        kind = app.get("type", "app")
        lg = app.get("launch_gesture")
        out.append({
            "name": name,
            "type": kind if kind in ("app", "website") else "app",
            "path_or_url": str(app.get("path_or_url", "")).strip(),
            "launch_gesture": lg if lg in VALID_GESTURES else None,
            "enabled": bool(app.get("enabled", True)),
        })
    return out


def _clean_quick_actions(raw: Any) -> list[str]:
    slots: list[str] = []
    for value in raw if isinstance(raw, list) else []:
        text = str(value or "").strip()
        kind, _, key = text.partition(":")
        valid = (kind == "media" and key in os_actions.ALLOWED_ACTIONS) or (kind == "launch" and bool(key))
        slots.append(text if valid else "")
    return (slots + [""] * QUICK_SLOTS)[:QUICK_SLOTS]


def _sanitize_face_voice_settings(cfg: dict[str, Any]) -> None:
    for prof in cfg.get("profiles", {}).values():
        if not isinstance(prof, dict):
            continue
        raw = prof.get("face_actions", {})
        prof["face_actions"] = {
            g: a for g, a in (raw.items() if isinstance(raw, dict) else [])
            if g in FACE_GESTURES and isinstance(a, str) and ":" in a
        }

    hands = cfg.get("hands") if isinstance(cfg.get("hands"), dict) else {}
    raw_hand_gestures = hands.get("enabled_gestures", list(HAND_ORDER))
    if not isinstance(raw_hand_gestures, list):
        raw_hand_gestures = list(HAND_ORDER)
    cfg["hands"] = {
        "enabled": bool(hands.get("enabled", True)),
        "sensitivity": min(1.0, max(0.0, float(hands.get("sensitivity", 0.45)))),
        "hold_frames": min(30, max(3, int(round(float(hands.get("hold_frames", 10)))))),
        "cooldown_sec": min(5.0, max(0.4, float(hands.get("cooldown_sec", 1.6)))),
        "require_still": bool(hands.get("require_still", True)),
        "enabled_gestures": [g for g in HAND_ORDER if g in raw_hand_gestures],
    }

    face = cfg.get("face") if isinstance(cfg.get("face"), dict) else {}
    cfg["face"] = {
        "enabled": bool(face.get("enabled", True)),
        "sensitivity": min(1.0, max(0.0, float(face.get("sensitivity", 0.40)))),
        "hold_sec": min(1.5, max(0.15, float(face.get("hold_sec", 0.55)))),
        "cooldown_sec": min(5.0, max(0.4, float(face.get("cooldown_sec", 1.6)))),
        "suppress_while_speaking": bool(face.get("suppress_while_speaking", True)),
        "enabled_gestures": [g for g in face.get("enabled_gestures", list(FACE_GESTURES)) if g in FACE_GESTURES],
        "baseline": clean_baseline(face.get("baseline", {})),
    }

    voice = cfg.get("voice") if isinstance(cfg.get("voice"), dict) else {}
    commands = []
    for entry in voice.get("commands", []) if isinstance(voice.get("commands", []), list) else []:
        if not isinstance(entry, dict):
            continue
        phrases = entry.get("phrases")
        action = str(entry.get("action", "")).strip()
        if isinstance(phrases, list) and action.partition(":")[0] in ACTION_KINDS:
            clean = [str(p) for p in phrases if str(p).strip()]
            if clean:
                commands.append({
                    "label": str(entry.get("label", "")).strip() or clean[0].title(),
                    "phrases": clean, "action": action,
                })
    cfg["voice"] = {
        "enabled": bool(voice.get("enabled", False)),
        "wake_word": bool(voice.get("wake_word", False)),
        "commands": commands,
    }

    settings = cfg.get("settings") if isinstance(cfg.get("settings"), dict) else {}
    cfg["settings"] = {
        **_DEFAULT_CONFIG["settings"],
        **{k: v for k, v in settings.items() if k in _DEFAULT_CONFIG["settings"]},
        "preview_mode": bool(settings.get("preview_mode", False)),
        "auto_profile_enabled": bool(settings.get("auto_profile_enabled", True)),
        "quick_actions": _clean_quick_actions(settings.get("quick_actions", QUICK_DEFAULT_ACTIONS)),
    }


# ── accessors & app management ─────────────────────────────────────────────

def get_app(cfg: dict[str, Any], name: str) -> dict[str, Any] | None:
    for app in cfg.get("registered_apps", []):
        if app.get("name") == name:
            return app
    return None


def add_app(cfg: dict[str, Any], name: str, kind: str, path_or_url: str,
            launch_gesture: str | None = None) -> dict[str, Any]:
    """Add or replace an app by name. Raises ValueError with a user-facing message."""
    err = validate_app_entry(kind, path_or_url)
    if err:
        raise ValueError(err)
    clean_name = name.strip()
    if not clean_name:
        raise ValueError("Give the app a name.")
    cfg["registered_apps"] = [a for a in cfg.get("registered_apps", []) if a.get("name") != clean_name]
    cfg["registered_apps"].append({
        "name": clean_name, "type": kind, "path_or_url": path_or_url.strip(),
        "launch_gesture": launch_gesture if launch_gesture in VALID_GESTURES else None,
        "enabled": True,
    })
    return cfg


def remove_app(cfg: dict[str, Any], name: str) -> dict[str, Any]:
    cfg["registered_apps"] = [a for a in cfg.get("registered_apps", []) if a.get("name") != name]
    return cfg


def validate_app_entry(kind: str, path_or_url: str) -> str | None:
    pou = (path_or_url or "").strip()
    if kind == "website":
        return None if _URL_RE.match(pou) else "Website address must start with http:// or https://"
    if not pou:
        return "Application path must not be empty."
    if _WIN_PATH_RE.match(pou) or os.path.isabs(pou):
        if not os.path.exists(pou):
            return f"Application not found: {pou}"
    return None
