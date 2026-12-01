"""
src/action_catalog.py — one list of everything an input can trigger.

Every dropdown in the app (hand gestures, face expressions, voice commands,
quick-action tiles) is built from ``choices``, so labels and values can never
drift apart. The list is cached per set of registered apps.
"""

from __future__ import annotations

from typing import Any

from src import action_map, os_actions

NONE_LABEL = "— none —"

_cache: dict[tuple, list[tuple[str, str]]] = {}


def _media_choices() -> list[tuple[str, str]]:
    pairs = [(label, f"media:{key}") for key, (label, _fn, _rep) in os_actions.ALLOWED_ACTIONS.items()]
    return sorted(pairs, key=lambda pair: pair[0].lower())


def _demo_choices() -> list[tuple[str, str]]:
    return [(f"Demo · {action.name}", f"demo:{action.name}") for action in action_map.GESTURE_ACTIONS.values()]


def choices(cfg: dict[str, Any], *, allow_none: bool = False) -> list[tuple[str, str]]:
    """[(label, action)] for every action a user can bind."""
    apps = tuple(app["name"] for app in cfg.get("registered_apps", [])
                 if app.get("enabled", True) and app.get("name"))
    key = (apps,)
    if key not in _cache:
        app_pairs = [(f"Open {name}", f"launch:{name}") for name in apps]
        _cache[key] = _media_choices() + app_pairs + _demo_choices()
    head = [(NONE_LABEL, "")] if allow_none else []
    return head + _cache[key]


def label_for(action: str, cfg: dict[str, Any]) -> str:
    if not action:
        return NONE_LABEL
    for label, value in choices(cfg):
        if value == action:
            return label
    return action


def action_for(label: str, cfg: dict[str, Any]) -> str:
    for text, value in choices(cfg, allow_none=True):
        if text == label:
            return value
    return ""
