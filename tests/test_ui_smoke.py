"""
Desktop GUI tests: build the real window and drive it like a user would.

Needs a display. On Linux run:  xvfb-run -a python -m pytest tests/test_ui_smoke.py
"""

from __future__ import annotations

import csv
import json
import os
import sys

import numpy as np
import pytest

pytestmark = pytest.mark.skipif(
    sys.platform.startswith("linux") and not os.environ.get("DISPLAY"),
    reason="needs a display (run under xvfb-run on Linux)",
)


def _no_os_action(key: str):
    raise AssertionError(f"an OS action was sent: {key}")


@pytest.fixture
def app(monkeypatch, tmp_path):
    from src import app_config, os_actions, voice_listener

    monkeypatch.setattr(app_config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(app_config, "CONFIG_FILE", tmp_path / "visionassist_config.json")
    monkeypatch.setattr(os_actions, "execute", lambda key: _no_os_action(key))
    monkeypatch.setattr(voice_listener, "preload_async", lambda: None)
    import main

    instance = main.VisionAssistApp(autostart=False)
    instance.update()
    yield instance
    instance._on_close()


def test_every_page_and_tab_renders_and_refreshes(app):
    for key in ("home", "bindings", "activity", "settings"):
        app.show_page(key)
        app._tick()
        app.update()
    app._pages["home"].show_ref_tab("Quick Pad")
    app._pages["home"].show_ref_tab("Active Cues")
    bindings = app._pages["bindings"]
    for tab in ("Hands", "Face", "Voice"):
        bindings.show_tab(tab)
        app._tick()
    assert len(bindings._hand_rows) == 10
    assert bindings.hand_preview is not None and bindings.face_preview is not None
    settings = app._pages["settings"]
    for tab in ("General", "Apps & Sites", "Quick Pad"):
        settings.show_tab(tab)
        app.update()


def test_minimize_and_restore_recover_camera_preview_without_blackout(app, monkeypatch):
    app.show_page("home")
    app.update()
    preview = app._pages["home"].preview
    frame = np.full((480, 640, 3), 160, dtype=np.uint8)
    preview.show_frame(frame)
    app.update()
    before_img = preview.itemcget(preview._item, "image")
    assert before_img == str(preview._photo)

    # Simulate minimizing when camera_on_minimize=True (floating panel shown)
    monkeypatch.setattr(app, "state", lambda: "iconic")
    app._on_unmap()
    assert app._is_minimized is True

    # Simulate restoring to normal window
    monkeypatch.setattr(app, "state", lambda: "normal")
    app._on_map()
    app.update()
    assert app._is_minimized is False
    after_img = preview.itemcget(preview._item, "image")
    assert after_img == str(preview._photo)
    assert after_img != ""


def test_minimize_pauses_and_restores_camera_when_background_camera_is_off(app, monkeypatch):
    actions = []
    app.set_setting("camera_on_minimize", False)
    monkeypatch.setattr(type(app.worker), "running", property(lambda _self: True))
    monkeypatch.setattr(app.worker, "stop", lambda **_k: actions.append("stop"))
    monkeypatch.setattr(app.worker, "start", lambda: actions.append("start"))
    monkeypatch.setattr(app, "state", lambda: "iconic")
    app._on_unmap()
    assert actions == ["stop"]
    monkeypatch.setattr(app, "state", lambda: "normal")
    app._on_map()
    assert actions == ["stop", "start"]


def test_home_shows_nine_quick_tiles_and_a_camera_button(app):
    app.show_page("home")
    app._tick()
    app.update()
    home = app._pages["home"]
    assert len(home.quick_buttons) == 9
    assert home.camera_btn.cget("text") == "Start camera"
    assert home.quick_buttons[1].cget("text") == "Play / Pause"


def test_camera_view_shows_the_whole_frame_at_any_size(app):
    from src.ui.camera_preview import fit_size

    app.show_page("home")
    app.update()
    preview = app._pages["home"].preview
    preview.show_frame(np.zeros((480, 640, 3), dtype=np.uint8))
    app.update()
    viewport = (preview.winfo_width(), preview.winfo_height())
    assert viewport[0] >= 200 and viewport[1] >= 150
    assert preview.rendered_size == fit_size((640, 480), viewport)


def test_preview_mode_shows_a_banner_and_sends_nothing(app):
    app.set_setting("preview_mode", True)
    app.show_page("home")
    app._tick()
    app.update()
    assert app._pages["home"].banner.winfo_ismapped()
    app.trigger_quick(1)
    assert "preview" in app._last_action
    assert app._activity[-1]["label"].endswith("preview")


def test_partial_speech_is_caption_only_even_with_old_fast_mode_setting(app, monkeypatch):
    from src import os_actions

    calls: list[str] = []
    monkeypatch.setattr(os_actions, "execute", lambda key: (calls.append(key) or True, key))
    app.cfg["voice"]["instant"] = True
    app._on_voice_text("volume up", False)
    assert calls == []
    app._on_voice_text("volume up", True)
    assert calls == ["volumeup"]


def test_open_chrome_does_not_execute_a_misheard_up_fragment(app, monkeypatch):
    from src import launcher, os_actions

    calls = []
    monkeypatch.setattr(os_actions, "execute", lambda key: (calls.append(key) or True, key))
    monkeypatch.setattr(launcher, "launch", lambda entry: (calls.append(entry["name"]) or True, "Opened Chrome"))
    app.cfg["voice"]["commands"].append({"label": "Up", "phrases": ["up"], "action": "media:volumeup"})
    app.add_app("Chrome", "app", "chrome.exe", None)
    for partial in ("up", "open", "open chrome"):
        app._on_voice_text(partial, False)
        assert calls == []
    app._on_voice_text("open chrome", True)
    assert calls == ["Chrome"]
    app._on_voice_text("[unk] up", True)
    app._on_voice_text("up", True)
    assert calls == ["Chrome"]


def test_voice_config_changes_refresh_recognizer_and_discard_old_audio(app, monkeypatch):
    import main
    from src import launcher

    listeners = []

    class Listener:
        def __init__(self, grammar, on_result, on_status=None, on_rejected=None):
            self.grammar = grammar
            self.on_result = on_result
            self.on_rejected = on_rejected
            self.running = False
            self.level = 0.0
            listeners.append(self)

        def start(self):
            self.running = True

        def stop(self, **_kwargs):
            self.running = False

    monkeypatch.setattr(main.voice_listener, "VoiceListener", Listener)
    opened = []
    monkeypatch.setattr(launcher, "launch", lambda entry: (opened.append(entry["name"]) or True, "Opened"))
    app._start_listening()
    old = listeners[-1]
    app.add_app("Chrome", "app", "chrome.exe", None)
    current = listeners[-1]
    assert current is not old and not old.running
    assert "open chrome" in current.grammar
    old.on_result("open chrome", True)
    app._drain()
    assert opened == []
    current.on_result("open chrome", True)
    app._drain()
    assert opened == ["Chrome"]

    app._stop_listening()
    current.on_result("open chrome", True)
    app._drain()
    assert opened == ["Chrome"]


def test_low_confidence_result_is_visible_but_never_executed(app):
    app._on_voice_rejected("open chrome", "Speech was uncertain. Nothing executed.")
    assert app._last_heard["outcome"] == "rejected"
    assert not app._activity


def test_cannot_add_a_bare_direction_as_a_voice_command(app):
    before = len(app.cfg["voice"]["commands"])
    assert app.add_voice_command(["up"], "media:volumeup") is False
    assert len(app.cfg["voice"]["commands"]) == before


def test_the_phrase_tester_shows_a_match_but_runs_nothing(app, monkeypatch):
    from src import os_actions

    calls: list[str] = []
    monkeypatch.setattr(os_actions, "execute", lambda key: (calls.append(key) or True, key))
    app.test_phrase("mute")
    assert calls == []
    assert app._last_heard["outcome"] == "command" and app._last_heard["test"] is True


def test_add_app_validates_before_saving(app):
    assert app.add_app("", "app", "notepad.exe", None) is False
    assert app.add_app("Notes", "website", "example.com", None) is False
    assert app.add_app("Docs", "website", "https://example.com", None) is True
    assert app.cfg["registered_apps"][-1]["name"] == "Docs"


def test_model_download_failure_stays_visible_with_retry_and_import(app, monkeypatch):
    from src import voice_listener

    monkeypatch.setattr(voice_listener, "model_installed", lambda: False)
    app._model_ready = False
    app._download_error = "Connection timed out"
    app.show_page("bindings")
    bindings = app._pages["bindings"]
    bindings.show_tab("Voice")
    app._tick()
    app.update()
    assert "Connection timed out" in bindings.model_text.cget("text")
    assert bindings.import_btn.winfo_ismapped()


def test_listening_without_a_model_starts_the_download_first(app, monkeypatch):
    from src import voice_listener

    monkeypatch.setattr(voice_listener, "model_installed", lambda: False)
    requests: list = []
    monkeypatch.setattr(app, "download_voice", lambda archive_path=None: requests.append(archive_path))
    app.toggle_listen()
    assert requests == [None]
    assert app._listen_after_download is True


def test_activity_filters_and_exports_to_csv(app, monkeypatch, tmp_path):
    import main

    app._record("HAND", "Play / Pause", "Open palm")
    app._record("VOICE", "Mute", "“mute”")
    app.show_page("activity")
    page = app._pages["activity"]
    page._set_filter("Voice")
    app.update()
    target = tmp_path / "log.csv"
    monkeypatch.setattr(main.filedialog, "asksaveasfilename", lambda **_kwargs: str(target))
    app.export_activity()
    rows = list(csv.reader(target.open(encoding="utf-8")))
    assert rows[0] == ["time", "source", "action", "detail"]
    assert len(rows) == 3


def test_quick_tile_changes_are_saved_to_disk(app):
    from src import app_config

    app.set_quick_action(0, "media:stop")
    app.flush_config()
    saved = json.loads(app_config.CONFIG_FILE.read_text(encoding="utf-8"))
    assert saved["settings"]["quick_actions"][0] == "media:stop"


def test_reset_to_defaults_restores_the_factory_profiles(app, monkeypatch):
    import main

    app.cfg["settings"]["preview_mode"] = True
    monkeypatch.setattr(main.messagebox, "askyesno", lambda *_a, **_k: True)
    app.reset_settings()
    assert app.cfg["settings"]["preview_mode"] is False
