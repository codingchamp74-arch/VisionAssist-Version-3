"""Preview mode, duplicate-voice protection, buttons in every mode, and settings safety."""

from __future__ import annotations

import json
import os

import pytest

from src import action_catalog, app_config, os_actions
from src.brain import AppMode, ProfileManager


@pytest.fixture
def cfg(tmp_path, monkeypatch):
    monkeypatch.setattr(app_config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(app_config, "CONFIG_FILE", tmp_path / "visionassist_config.json")
    return app_config.default_config()


@pytest.fixture
def calls(monkeypatch):
    seen: list[str] = []
    monkeypatch.setattr(os_actions, "execute", lambda key: (seen.append(key) or True, key))
    return seen


# ── preview mode ───────────────────────────────────────────────────────────

def test_preview_mode_simulates_a_button_without_touching_the_os(cfg, calls):
    cfg["settings"]["preview_mode"] = True
    label, message = ProfileManager(cfg).trigger("media:playpause", {})
    assert label and "Preview" in message
    assert calls == []


def test_preview_mode_simulates_voice_commands_too(cfg, calls):
    cfg["settings"]["preview_mode"] = True
    label, message = ProfileManager(cfg).handle_voice("media:volumeup", {}, now=0.0)
    assert label and "Preview" in message
    assert calls == []


def test_buttons_work_while_paused(cfg, calls):
    manager = ProfileManager(cfg)
    manager.set_mode(AppMode.PAUSED)
    label, _ = manager.trigger("media:volumeup", {})
    assert label and calls == ["volumeup"]


def test_paused_voice_commands_are_ignored(cfg, calls):
    manager = ProfileManager(cfg)
    manager.set_mode(AppMode.PAUSED)
    label, message = manager.handle_voice("media:volumeup", {}, now=0.0)
    assert label is None and "Paused" in message
    assert calls == []


# ── duplicate voice protection ─────────────────────────────────────────────

def test_the_same_voice_command_inside_the_cooldown_runs_once(cfg, calls):
    manager = ProfileManager(cfg)
    manager.handle_voice("media:volumeup", {}, now=10.0)
    assert manager.handle_voice("media:volumeup", {}, now=10.2) == (None, None)
    manager.handle_voice("media:volumeup", {}, now=11.5)
    assert calls == ["volumeup", "volumeup"]


def test_different_voice_commands_are_never_deduplicated(cfg, calls):
    manager = ProfileManager(cfg)
    manager.handle_voice("media:volumeup", {}, now=10.0)
    manager.handle_voice("media:volumedown", {}, now=10.1)
    assert calls == ["volumeup", "volumedown"]


# ── quick actions, catalog and config safety ───────────────────────────────

def test_quick_actions_are_cleaned_to_nine_valid_slots(cfg):
    cfg["settings"]["quick_actions"] = ["media:playpause", "media:nope", "launch:Notes", "random", 42]
    slots = app_config._validate(cfg)["settings"]["quick_actions"]
    assert len(slots) == app_config.QUICK_SLOTS == 9
    assert slots[:5] == ["media:playpause", "", "launch:Notes", "", ""]


def test_default_settings_include_safe_preview_mode_and_quick_tiles(cfg):
    assert cfg["settings"]["preview_mode"] is False
    assert len(cfg["settings"]["quick_actions"]) == 9


def test_catalog_offers_media_apps_and_demo_actions(cfg):
    labels = [label for label, _ in action_catalog.choices(cfg)]
    assert "Open Notepad" in labels
    assert "Demo · Toggle Mode" in labels


def test_missing_settings_are_filled_from_defaults(cfg, tmp_path):
    (tmp_path / "visionassist_config.json").write_text(
        json.dumps({"settings": {"always_on_top": True}, "voice": {"enabled": True}}))
    loaded = app_config.load()
    assert loaded["settings"]["always_on_top"] is True
    assert loaded["settings"]["preview_mode"] is False
    assert loaded["voice"]["enabled"] is True and loaded["voice"]["instant"] is True
    assert loaded["voice"]["commands"]          # default phrases survive a partial voice block


def test_saves_are_atomic_and_leave_no_temp_file(cfg, tmp_path):
    app_config.save(cfg)
    assert (tmp_path / "visionassist_config.json").exists()
    assert not any(name.endswith(".tmp") for name in os.listdir(tmp_path))


def test_corrupt_config_is_backed_up_instead_of_lost(cfg, tmp_path):
    (tmp_path / "visionassist_config.json").write_text("{not json")
    with pytest.raises(RuntimeError):
        app_config.load()
    backup = app_config.backup_corrupt()
    assert backup and os.path.exists(backup)
    assert not (tmp_path / "visionassist_config.json").exists()


def test_export_then_import_round_trips_and_rejects_other_files(cfg, tmp_path):
    cfg["settings"]["preview_mode"] = True
    exported = tmp_path / "export.json"
    app_config.export_settings(cfg, exported)
    assert app_config.import_settings(exported)["settings"]["preview_mode"] is True

    other = tmp_path / "other.json"
    other.write_text('{"hello": 1}')
    with pytest.raises(ValueError):
        app_config.import_settings(other)
    broken = tmp_path / "broken.json"
    broken.write_text("nope")
    with pytest.raises(ValueError):
        app_config.import_settings(broken)


def test_add_app_replaces_by_name_and_validates_addresses(cfg):
    app_config.add_app(cfg, "Docs", "website", "https://example.com", None)
    app_config.add_app(cfg, "Docs", "website", "https://example.org", None)
    docs = [a for a in cfg["registered_apps"] if a["name"] == "Docs"]
    assert len(docs) == 1 and docs[0]["path_or_url"] == "https://example.org"
    with pytest.raises(ValueError):
        app_config.add_app(cfg, "Bad", "website", "example.com", None)


def test_defaults_are_not_shared_between_loads():
    first = app_config.default_config()
    first["profiles"]["media"]["gesture_actions"].clear()
    assert app_config.default_config()["profiles"]["media"]["gesture_actions"]
