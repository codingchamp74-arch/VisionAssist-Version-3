"""
VisionAssist v3 — hands, face and voice control for your real computer.

    python -m pip install -r requirements.txt
    python main.py            (or double-click RUN.bat)

Architecture
------------
  VisionWorker  (thread)  camera → hand + face tracking → brain → OS   src/vision_worker.py
  VoiceListener (thread)  microphone → offline Vosk → brain → OS       src/voice_listener.py
  Tk main thread          4 pages, refreshed ~30 times a second        src/ui/

Threads reach the UI through one event queue (``_post``) and the worker's
latest-frame slot; the UI never blocks on them. Every input — gesture,
expression, phrase or button — goes through ``brain.ProfileManager``.
"""

from __future__ import annotations

import collections
import csv
import itertools
import queue
import sys
import threading
import time
import traceback
import tkinter as tk
from tkinter import filedialog, messagebox
from typing import Any

import customtkinter as ctk

import config
from src import app_config, face_gestures, os_actions, voice_commands, voice_listener
from src.brain import AppMode, ProfileManager
from src.floating_panel import FloatingPanel
from src.theme import GESTURE_LABELS
from src.ui.activity import ActivityPage
from src.ui.bindings import BindingsPage
from src.ui.home import HomePage
from src.ui.settings import SettingsPage, open_folder
from src.ui.style import AMBER, BG, CARD_HI, CORAL, CYAN, DIM, INK, LIME, MID, SIDEBAR, font, mix
from src.ui.widgets import label, put
from src.vision_worker import VisionWorker

PAGES = (("home", "Home"), ("bindings", "Bindings"), ("activity", "Activity"), ("settings", "Settings"))
PAGE_BY_LABEL = {text: key for key, text in PAGES}
MODES = ("CONTROL", "LAUNCH", "PAUSED")
MODE_COLOURS = {"CONTROL": LIME, "LAUNCH": CYAN, "PAUSED": AMBER}
TONE_COLOURS = {"ok": LIME, "warn": AMBER, "error": CORAL}
_ids = itertools.count(1)


def _enable_dpi() -> None:
    if not sys.platform.startswith("win"):
        return
    try:
        from ctypes import windll
        windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            from ctypes import windll
            windll.user32.SetProcessDPIAware()
        except Exception:
            pass


class VisionAssistApp(ctk.CTk):
    def __init__(self, *, autostart: bool = True) -> None:
        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("blue")
        super().__init__(fg_color=BG)
        self.title(config.WINDOW_TITLE)
        self.geometry(config.WINDOW_SIZE)
        self.minsize(1100, 700)
        _enable_dpi()
        self._autostart = autostart
        self._startup_warnings: list[str] = []

        self.cfg = self._load_config()
        self.brain = ProfileManager(self.cfg)
        self.app_state: dict[str, Any] = {
            "slide": 1, "max_slides": config.MAX_SLIDES, "demo_mode": False,
            "selected": False, "paused": False, "status_msg": "Ready",
        }
        self._events: queue.Queue = queue.Queue()
        self.worker = VisionWorker(self.brain, self.app_state, lambda: self.cfg, self._post)

        self._listener: voice_listener.VoiceListener | None = None
        self._voice_set = voice_commands.VoiceCommandSet()
        self._build_voice_set()
        self._instant_action: str | None = None
        self._caption = ""
        self._last_heard: dict[str, Any] | None = None
        self._model_ready = voice_listener.model_installed()
        self._download: dict[str, Any] | None = None
        self._download_error: str | None = None
        self._listen_after_download = False

        self._last_action = ""
        self._last_meta = ""
        self._activity: collections.deque = collections.deque(maxlen=config.ACTIVITY_LIMIT)
        self._activity_version = 0
        self._counts: collections.Counter = collections.Counter()

        self._cfg_version = 0
        self._calibrating = False
        self._frame_seq = -1
        self._fg_exe: str | None = None
        self._last_poll = 0.0
        self._status_until = 0.0
        self._status_text = ""
        self._status_tone = "ok"
        self._save_job: str | None = None
        self._tick_job: str | None = None
        self._closed = False
        self._current = "home"

        self._build_chrome()
        self._pages: dict[str, Any] = {
            "home": HomePage(self._content, self),
            "bindings": BindingsPage(self._content, self),
            "activity": ActivityPage(self._content, self),
            "settings": SettingsPage(self._content, self),
        }
        for page in self._pages.values():
            page.grid(row=0, column=0, sticky="nsew")

        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.bind("<Unmap>", self._on_unmap)
        self.bind("<Map>", self._on_map)
        self.bind("<Control-comma>", lambda _e: self.show_page("settings"))
        self.bind("<F1>", lambda _e: self.show_guide())
        self.bind_all("<Key>", self._on_key)
        self._panel = FloatingPanel(
            on_open_main=self._open_main,
            on_toggle_pause=self._toggle_pause,
            on_toggle_camera=self.toggle_camera,
            get_state=self._panel_state,
        )
        self.show_page("home")
        self._tick_job = self.after(config.UI_REFRESH_MS, self._tick)
        self.after(150, self._boot)

    # ═══════════════════════════════════════════════════════════════════
    # Setup
    # ═══════════════════════════════════════════════════════════════════
    def _load_config(self) -> dict[str, Any]:
        try:
            return app_config.load()
        except RuntimeError as exc:
            backup = app_config.backup_corrupt()
            cfg = app_config.default_config()
            app_config.save(cfg)
            self._startup_warnings.append(
                f"Settings could not be read ({exc}). Defaults were restored"
                + (f"; the old file was kept as {backup}." if backup else "."))
            return cfg

    def _build_chrome(self) -> None:
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)

        top = ctk.CTkFrame(self, fg_color=SIDEBAR, corner_radius=0, height=64)
        top.grid(row=0, column=0, sticky="ew")
        top.grid_propagate(False)
        brand = ctk.CTkFrame(top, fg_color="transparent")
        brand.pack(side="left", padx=18)
        mark = tk.Canvas(brand, width=30, height=30, bg=SIDEBAR, highlightthickness=0)
        mark.pack(side="left")
        mark.create_oval(3, 3, 27, 27, outline=CYAN, width=2)
        mark.create_oval(11, 11, 19, 19, fill=CYAN, outline="")
        label(brand, "VISION ASSIST", color=INK, size=13, bold=True).pack(side="left", padx=10)

        self.nav = ctk.CTkSegmentedButton(
            top, values=[text for _key, text in PAGES], command=self._on_nav, height=36,
            font=font(11, bold=True), selected_color=mix(CYAN, CARD_HI, 0.42),
            selected_hover_color=mix(CYAN, CARD_HI, 0.6), unselected_color=CARD_HI,
            unselected_hover_color="#242b3d")
        self.nav.pack(side="left", padx=24)

        chips = ctk.CTkFrame(top, fg_color="transparent")
        chips.pack(side="right", padx=18)
        self.chip_app = self._chip(chips, "—", MID)
        self.chip_mode = self._chip(chips, "CONTROL", LIME)
        self.chip_profile = self._chip(chips, "media", CYAN)
        self.chip_preview = self._chip(chips, "", AMBER)

        self._content = ctk.CTkFrame(self, fg_color="transparent")
        self._content.grid(row=1, column=0, sticky="nsew", padx=22, pady=(16, 8))
        self._content.grid_rowconfigure(0, weight=1)
        self._content.grid_columnconfigure(0, weight=1)

        bottom = ctk.CTkFrame(self, fg_color=SIDEBAR, corner_radius=0, height=34)
        bottom.grid(row=2, column=0, sticky="ew")
        bottom.grid_propagate(False)
        self.status = label(bottom, "", color=MID, size=10, mono=True)
        self.status.pack(side="left", padx=20)
        label(bottom, "1–4 pages · S camera · V listen · D preview · Q quit", color=DIM, size=9,
              mono=True).pack(side="right", padx=20)

    def _chip(self, parent, text: str, colour: str) -> ctk.CTkLabel:
        chip = ctk.CTkLabel(parent, text=f"  {text}  " if text else "", text_color=colour, fg_color=CARD_HI,
                            corner_radius=10, height=26, font=font(10, bold=True, mono=True))
        chip.pack(side="left", padx=4)
        return chip

    def _boot(self) -> None:
        if self._closed:
            return
        self.attributes("-topmost", bool(self.cfg["settings"].get("always_on_top", False)))
        if self._autostart:
            self.worker.start()
        voice_listener.preload_async()
        for message in self._startup_warnings:
            self.toast(message, "warn")
        if self.cfg["voice"].get("enabled") and self._model_ready:
            self.toggle_listen()

    @property
    def config_version(self) -> int:
        return self._cfg_version

    # ═══════════════════════════════════════════════════════════════════
    # Navigation & keys
    # ═══════════════════════════════════════════════════════════════════
    def show_page(self, key: str) -> None:
        self._current = key
        page = self._pages[key]
        page.tkraise()
        if hasattr(page, "on_show"):
            page.on_show()
        text = dict(PAGES)[key]
        if self.nav.get() != text:
            self.nav.set(text)

    def _on_nav(self, text: str) -> None:
        self.show_page(PAGE_BY_LABEL[text])

    def _typing(self) -> bool:
        try:
            widget = self.focus_get()
        except (KeyError, tk.TclError):
            return False
        return widget is not None and widget.winfo_class() in ("Entry", "Text", "TEntry")

    def _on_key(self, event: tk.Event) -> None:
        try:
            if event.widget.winfo_toplevel() is not self:
                return  # dialogs and the mini panel handle their own keys
        except (AttributeError, tk.TclError):
            return
        if self._typing() or event.state & 0x4:  # never while typing, never with Ctrl
            return
        key = (event.keysym or "").lower()
        if key in ("1", "2", "3", "4"):
            self.show_page(PAGES[int(key) - 1][0])
        elif key == "c":
            self.set_mode("CONTROL")
        elif key == "l":
            self.set_mode("LAUNCH")
        elif key == "p":
            self._toggle_pause()
        elif key == "n":
            self._cycle_profile(1)
        elif key == "b":
            self._cycle_profile(-1)
        elif key == "s":
            self.toggle_camera()
        elif key == "v":
            self.toggle_listen()
        elif key == "d":
            self.set_setting("preview_mode", not self.cfg["settings"].get("preview_mode", False))
        elif key == "q":
            self._on_close()

    # ═══════════════════════════════════════════════════════════════════
    # Thread events and the refresh loop
    # ═══════════════════════════════════════════════════════════════════
    def _post(self, kind: str, payload: Any) -> None:
        self._events.put((kind, payload))

    def _drain(self) -> None:
        for _ in range(256):
            try:
                kind, payload = self._events.get_nowait()
            except queue.Empty:
                return
            try:
                if kind == "action":
                    self._record(*payload)
                elif kind == "error":
                    self.toast(str(payload), "error")
                elif kind == "calibrated":
                    self._on_calibrated(payload)
                elif kind == "voice_text":
                    self._on_voice_text(*payload)
                elif kind == "voice_status":
                    self._on_voice_status(payload)
                elif kind == "download":
                    if self._download is not None:
                        self._download = {"fraction": payload[0], "text": payload[1]}
                elif kind == "download_done":
                    self._on_download_done(payload)
            except Exception:
                traceback.print_exc()

    def _tick(self) -> None:
        if self._closed:
            return
        try:
            self._drain()
            self._maybe_poll_foreground(time.monotonic())
            snap = self._snapshot()
            if self._current == "home":
                seq, frame = self.worker.frame_since(self._frame_seq)
                if frame is not None:
                    self._frame_seq = seq
                    snap["frame"] = frame
            self._chrome(snap)
            self._pages[self._current].update(snap)
        except Exception:
            traceback.print_exc()
        finally:
            if not self._closed:
                self._tick_job = self.after(config.UI_REFRESH_MS, self._tick)

    def _snapshot(self) -> dict[str, Any]:
        listening = self._listener is not None and self._listener.running
        return {
            "vision": self.worker.snapshot(),
            "frame": None,
            "mode": self.brain.mode,
            "profile": self.brain.profile,
            "profiles": self.brain.available_profiles(),
            "preview": self.brain.preview,
            "listening": listening,
            "level": self._listener.level if listening else 0.0,
            "caption": self._caption,
            "heard": self._last_heard,
            "last_action": self._last_action,
            "last_meta": self._last_meta,
            "activity": self._activity,
            "activity_version": self._activity_version,
            "counts": dict(self._counts),
            "download": self._download,
            "download_error": self._download_error,
            "model_ready": self._model_ready,
            "cfg": self.cfg,
            "cfg_version": self._cfg_version,
        }

    def _chrome(self, snap: dict[str, Any]) -> None:
        mode = snap["mode"]
        put(self.chip_mode, text=f"  {mode}  ", text_color=MODE_COLOURS.get(mode, MID))
        put(self.chip_profile, text=f"  {snap['profile']}  ")
        put(self.chip_app, text=f"  {(self._fg_exe or '—')[:22]}  ")
        on = snap["preview"]
        put(self.chip_preview, text="  PREVIEW  " if on else "", fg_color=mix(AMBER, CARD_HI, 0.3) if on else SIDEBAR)
        if self._status_text and time.monotonic() < self._status_until:
            text, colour = self._status_text, TONE_COLOURS.get(self._status_tone, MID)
        else:
            text = f"Ready · {mode.title()} mode · {snap['profile']} profile"
            colour = DIM
        put(self.status, text=text, text_color=colour)

    def _maybe_poll_foreground(self, now: float) -> None:
        if now - self._last_poll < config.AUTO_PROFILE_POLL_SEC:
            return
        self._last_poll = now
        if not self.cfg["settings"].get("auto_profile_enabled", True):
            self._fg_exe = None
            return
        exe = os_actions.get_active_exe()
        self._fg_exe = exe
        if exe and self.brain.mode == AppMode.CONTROL:
            switched = self.brain.auto_select_profile(exe)
            if switched:
                self.toast(f"Profile → {switched} (for {exe})", "ok")

    def toast(self, message: str, tone: str = "ok") -> None:
        self._status_text = message
        self._status_tone = tone
        self._status_until = time.monotonic() + 5.0

    # ═══════════════════════════════════════════════════════════════════
    # Activity
    # ═══════════════════════════════════════════════════════════════════
    def _record(self, source: str, label_text: str, detail: str) -> None:
        preview = self.brain.preview
        text = f"{label_text} · preview" if preview else label_text
        self._activity.append({"source": source, "label": text, "detail": detail,
                               "time": time.strftime("%H:%M:%S")})
        self._counts[source] += 1
        self._activity_version += 1
        self._last_action = text
        self._last_meta = f"{source.title()} · {detail}" if detail else source.title()

    def clear_activity(self) -> None:
        self._activity.clear()
        self._counts.clear()
        self._activity_version += 1
        self.toast("Activity cleared", "ok")

    def export_activity(self) -> None:
        path = filedialog.asksaveasfilename(
            parent=self, defaultextension=".csv", initialfile="visionassist-activity.csv",
            filetypes=[("CSV file", "*.csv")])
        if not path:
            return
        with open(path, "w", newline="", encoding="utf-8") as fh:
            writer = csv.writer(fh)
            writer.writerow(["time", "source", "action", "detail"])
            for entry in self._activity:
                writer.writerow([entry["time"], entry["source"], entry["label"], entry["detail"]])
        self.toast(f"Exported {len(self._activity)} entries", "ok")

    # ═══════════════════════════════════════════════════════════════════
    # Camera, modes and profiles
    # ═══════════════════════════════════════════════════════════════════
    def toggle_camera(self) -> None:
        if self.worker.running:
            self.worker.stop(wait=False)
            self.toast("Camera stopped", "ok")
        else:
            self.worker.start()
            self.toast("Camera starting…", "ok")

    def set_mode(self, mode: str) -> None:
        if mode in MODES:
            self.brain.set_mode(mode)
            self.toast(f"{mode.title()} mode", "warn" if mode == "PAUSED" else "ok")

    def _toggle_pause(self) -> None:
        mode = self.brain.toggle_pause()
        self.toast("Paused — gestures and voice are ignored" if mode == AppMode.PAUSED else "Resumed",
                   "warn" if mode == AppMode.PAUSED else "ok")

    def set_profile(self, name: str) -> None:
        if self.brain.set_profile(name):
            self.toast(f"Profile: {name}", "ok")

    def _cycle_profile(self, step: int) -> None:
        names = self.brain.available_profiles()
        if names:
            index = names.index(self.brain.profile) if self.brain.profile in names else 0
            self.set_profile(names[(index + step) % len(names)])

    def trigger(self, action: str, source: str = "MANUAL", detail: str = "Button") -> None:
        label_text, message = self.brain.trigger(action, self.app_state)
        if label_text:
            self._record(source, label_text, detail)
        self.toast(message or "That action could not run.", "ok" if label_text else "warn")

    def trigger_quick(self, index: int) -> None:
        actions = self.cfg["settings"].get("quick_actions", [])
        action = actions[index] if index < len(actions) else ""
        if not action:
            self.toast("That tile is empty — choose an action in Settings.", "warn")
            return
        self.trigger(action, "MANUAL", "Quick action")

    # ═══════════════════════════════════════════════════════════════════
    # Voice
    # ═══════════════════════════════════════════════════════════════════
    def _build_voice_set(self) -> None:
        voice = self.cfg.get("voice", {})
        self._voice_set = voice_commands.VoiceCommandSet(
            voice.get("commands", []), wake_word=bool(voice.get("wake_word", False)))

    def toggle_listen(self) -> None:
        if self._listener is not None and self._listener.running:
            self._stop_listening()
            return
        self._model_ready = voice_listener.model_installed()
        if not self._model_ready:
            self._listen_after_download = True
            self.show_page("bindings")
            self._pages["bindings"].show_tab("Voice")
            self.download_voice()
            return
        ready, message = voice_listener.availability()
        if not ready:
            self.toast(message, "warn")
            return
        self._start_listening()

    def _start_listening(self) -> None:
        self._build_voice_set()
        self._instant_action = None
        self._listener = voice_listener.VoiceListener(
            self._voice_set.grammar_phrases(),
            on_result=lambda text, final: self._post("voice_text", (text, final)),
            on_status=lambda message: self._post("voice_status", message))
        self._listener.start()
        self.toast("Listening — say a command", "ok")

    def _stop_listening(self) -> None:
        if self._listener is not None:
            self._listener.stop(timeout=1.0)
        self._listener = None
        self._caption = ""
        self._instant_action = None
        self.toast("Listening stopped", "ok")

    def _on_voice_status(self, message: str) -> None:
        if message not in ("Listening", "Stopped"):
            self.toast(message, "error")

    def _on_voice_text(self, text: str, final: bool) -> None:
        self._caption = text
        voice = self.cfg.get("voice", {})
        if not final:
            # Fast mode: act on partial speech when the phrase can't be a longer command.
            if voice.get("instant", True) and not voice.get("wake_word"):
                match = self._voice_set.match_partial(text)
                if match is not None and match.action != self._instant_action:
                    self._instant_action = match.action
                    self._last_heard = self._heard(text, "command", match.label)
                    self._fire_voice(match, text)
            return
        handled = self._instant_action
        self._instant_action = None
        match = self._voice_set.match(text)
        if match is None:
            self._last_heard = self._heard(text, "none")
        elif match.kind == "wake":
            self._last_heard = self._heard(text, "wake")
        else:
            self._last_heard = self._heard(text, "command", match.label)
            if match.action != handled:
                self._fire_voice(match, text)

    def _fire_voice(self, match: voice_commands.VoiceMatch, heard: str) -> None:
        label_text, message = self.brain.handle_voice(match.action, self.app_state)
        if label_text:
            self._record("VOICE", label_text, f"“{heard}”")
        if message:
            self.toast(message, "ok" if label_text else "warn")

    def _heard(self, text: str, outcome: str, label_text: str = "", *, test: bool = False) -> dict[str, Any]:
        return {"id": next(_ids), "text": text, "outcome": outcome, "label": label_text,
                "preview": self.brain.preview, "test": test}

    def test_phrase(self, text: str) -> None:
        """Show what a phrase would do. Runs nothing."""
        match = self._voice_set.match(text)
        if match is None:
            self._last_heard = self._heard(text, "none", test=True)
        elif match.kind == "wake":
            self._last_heard = self._heard(text, "wake", test=True)
        else:
            self._last_heard = self._heard(text, "command", match.label, test=True)

    def download_voice(self, archive_path: str | None = None) -> None:
        if self._download is not None:
            return
        self._download_error = None
        self._download = {"fraction": 0.0,
                          "text": "Importing ZIP…" if archive_path else "Connecting to the voice model server…"}

        def progress(fraction: float, text: str) -> None:
            self._post("download", (fraction, text))

        def work() -> None:
            try:
                voice_listener.download_model(progress=progress, archive_path=archive_path)
                self._post("download_done", None)
            except Exception as exc:  # noqa: BLE001 - shown to the user, never raised here
                self._post("download_done", str(exc))

        threading.Thread(target=work, name="voice-download", daemon=True).start()

    def import_voice_zip(self) -> None:
        path = filedialog.askopenfilename(parent=self, title="Choose the Vosk English model ZIP",
                                          filetypes=[("Vosk model ZIP", "*.zip"), ("All files", "*.*")])
        if path:
            self.download_voice(archive_path=path)

    def _on_download_done(self, error: str | None) -> None:
        self._download = None
        self._model_ready = voice_listener.model_installed()
        if error:
            self._download_error = error
            self._listen_after_download = False
            self.toast("Voice model download failed — retry, or import the ZIP.", "error")
            return
        self._download_error = None
        self.toast("Voice model installed", "ok")
        if self._listen_after_download:
            self._listen_after_download = False
            self.toggle_listen()

    def set_voice_setting(self, key: str, value: Any) -> None:
        self.cfg.setdefault("voice", {})[key] = value
        self._commit()

    def add_voice_command(self, phrases: list[str], action: str) -> None:
        self.cfg.setdefault("voice", {}).setdefault("commands", []).append(
            {"label": phrases[0].title(), "phrases": phrases, "action": action})
        self._commit()
        self.toast(f"Added “{phrases[0]}”", "ok")

    def remove_voice_command(self, index: int) -> None:
        commands = self.cfg.get("voice", {}).get("commands", [])
        if 0 <= index < len(commands):
            removed = commands.pop(index)
            self._commit()
            self.toast(f"Removed “{removed.get('label', 'phrase')}”", "ok")

    # ═══════════════════════════════════════════════════════════════════
    # Face calibration and bindings
    # ═══════════════════════════════════════════════════════════════════
    def start_calibration(self) -> None:
        if not self.worker.running:
            self.toast("Start the camera first (press S).", "warn")
            return
        if self._calibrating:
            return
        if self.worker.request_calibration(config.FACE_CALIBRATION_SEC):
            self._calibrating = True
            self.toast("Calibrating — keep a relaxed, neutral face for a moment.", "ok")

    def reset_calibration(self) -> None:
        self.cfg.setdefault("face", {})["baseline"] = {}
        self._commit()
        self.toast("Calibration cleared", "ok")

    def _on_calibrated(self, payload: dict[str, Any]) -> None:
        self._calibrating = False
        if payload.get("error"):
            self.toast(payload["error"], "error")
            return
        self.cfg.setdefault("face", {})["baseline"] = face_gestures.clean_baseline(payload.get("baseline"))
        self._commit()
        self.toast("Neutral face saved — resting smiles and brows are now ignored.", "ok")

    def set_face_setting(self, key: str, value: Any, save_now: bool = False) -> None:
        self.cfg.setdefault("face", {})[key] = value
        self._commit(soon=not save_now)

    def set_face_enabled(self, gestures: list[str]) -> None:
        self.cfg.setdefault("face", {})["enabled_gestures"] = list(gestures)
        self._commit()

    def set_face_binding(self, profile: str, gesture: str, action: str) -> None:
        bindings = self.cfg.setdefault("profiles", {}).setdefault(profile, {}).setdefault("face_actions", {})
        if action:
            bindings[gesture] = action
        else:
            bindings.pop(gesture, None)
        self._commit()
        self.toast(f"{face_gestures.FACE_LABELS[gesture]} → saved for {profile}", "ok")

    def set_hand_binding(self, profile: str, gesture: str, action: str) -> None:
        bindings = self.cfg.setdefault("profiles", {}).setdefault(profile, {}).setdefault("gesture_actions", {})
        if action:
            bindings[gesture] = action
        else:
            bindings.pop(gesture, None)
        self._commit()
        self.toast(f"{GESTURE_LABELS.get(gesture, gesture)} → saved for {profile}", "ok")

    # ═══════════════════════════════════════════════════════════════════
    # Settings, quick actions and apps
    # ═══════════════════════════════════════════════════════════════════
    def set_setting(self, key: str, value: Any) -> None:
        self.cfg.setdefault("settings", {})[key] = value
        self._commit()
        if key == "preview_mode":
            self.toast("Preview mode on — actions are simulated, nothing is sent."
                       if value else "Preview mode off — actions are sent to your computer.",
                       "warn" if value else "ok")
        elif key == "always_on_top":
            self.attributes("-topmost", bool(value))

    def set_quick_action(self, index: int, action: str) -> None:
        slots = list(self.cfg.setdefault("settings", {}).get("quick_actions", []))
        slots = (slots + [""] * app_config.QUICK_SLOTS)[:app_config.QUICK_SLOTS]
        slots[index] = action
        self.cfg["settings"]["quick_actions"] = slots
        self._commit(soon=True)

    def add_app(self, name: str, kind: str, path: str, gesture: str | None) -> bool:
        try:
            app_config.add_app(self.cfg, name, kind, path, gesture)
        except ValueError as exc:
            self.toast(str(exc), "error")
            return False
        self._commit()
        self.toast(f"Added “{name.strip()}”", "ok")
        return True

    def remove_app(self, name: str) -> None:
        app_config.remove_app(self.cfg, name)
        self._commit()
        self.toast(f"Removed “{name}”", "ok")

    def open_data_folder(self) -> None:
        try:
            open_folder(str(app_config.DATA_DIR))
        except Exception as exc:  # noqa: BLE001
            self.toast(f"Could not open the folder: {exc}", "warn")

    def export_settings(self) -> None:
        path = filedialog.asksaveasfilename(parent=self, defaultextension=".json",
                                            initialfile="visionassist-settings.json",
                                            filetypes=[("Settings file", "*.json")])
        if path:
            app_config.export_settings(self.cfg, path)
            self.toast("Settings exported", "ok")

    def import_settings(self) -> None:
        path = filedialog.askopenfilename(parent=self, filetypes=[("Settings file", "*.json")])
        if not path:
            return
        try:
            data = app_config.import_settings(path)
        except ValueError as exc:
            self.toast(str(exc), "error")
            return
        self.cfg.clear()
        self.cfg.update(data)
        self._commit()
        self.toast("Settings imported", "ok")

    def reset_settings(self) -> None:
        if not messagebox.askyesno("Reset to defaults",
                                   "Reset profiles, bindings, phrases and calibration to the defaults?",
                                   parent=self):
            return
        self.cfg.clear()
        self.cfg.update(app_config.default_config())
        self._commit()
        self.toast("Settings reset to defaults", "ok")

    def _commit(self, soon: bool = False) -> None:
        """Apply a change now; write it to disk now, or shortly after a burst of slider moves."""
        self.brain.reload_config(self.cfg)
        self._build_voice_set()
        self._cfg_version += 1
        if soon:
            if self._save_job is not None:
                self.after_cancel(self._save_job)
            self._save_job = self.after(350, self.flush_config)
        else:
            self.flush_config()

    def flush_config(self) -> None:
        if self._save_job is not None:
            self.after_cancel(self._save_job)
            self._save_job = None
        try:
            app_config.save(self.cfg)
        except OSError as exc:
            self.toast(f"Could not save settings: {exc}", "error")

    # ═══════════════════════════════════════════════════════════════════
    # Help, mini panel and shutdown
    # ═══════════════════════════════════════════════════════════════════
    def show_guide(self) -> None:
        face_lines = "\n".join(
            f"  {face_gestures.FACE_LABELS[g]:<13} {face_gestures.FACE_CUES[g]}"
            for g in face_gestures.FACE_GESTURES)
        messagebox.showinfo(
            "Guide",
            "Hands — hold a pose until its ring fills: open palm, fist, thumbs up / down, "
            "pointing, peace, three / four fingers, horns, call me.\n\n"
            "Face — hold an expression briefly:\n" + face_lines + "\n"
            "Calibrate neutral face once (Bindings → Face) to ignore a resting smile or brows.\n\n"
            "Voice — turn on listening (V), then say a phrase from the library. Fast mode acts "
            "while you speak. Preview mode (D) simulates everything so you can test safely.",
            parent=self)

    def _panel_state(self) -> dict[str, Any]:
        vision = self.worker.snapshot()
        return {
            "mode": self.brain.mode,
            "profile": self.brain.profile,
            "last_gesture_label": GESTURE_LABELS.get(vision["hand_gesture"], "—") if vision["hand_gesture"] else "—",
            "last_action": self._last_action or "—",
            "camera_on": self.worker.running,
            "fps": f"{vision['fps']:.0f}" if vision["fps"] else None,
            "hold_progress": max(vision["hand_progress"], vision["face_progress"]),
        }

    def _on_unmap(self, _event) -> None:
        if self.state() == "iconic" and self.cfg["settings"].get("camera_on_minimize", True):
            self._panel.show()

    def _on_map(self, _event) -> None:
        self._panel.hide()

    def _open_main(self) -> None:
        self._panel.hide()
        self.deiconify()
        self.lift()

    def _on_close(self) -> None:
        if self._closed:
            return
        self._closed = True
        if self._tick_job is not None:
            self.after_cancel(self._tick_job)
        if self._save_job is not None:
            self.flush_config()
        self.worker.stop(wait=True, timeout=1.5)
        if self._listener is not None:
            self._listener.stop(timeout=1.0)
        try:
            self._panel.destroy()
        except Exception:
            pass
        self.destroy()


def _fail(title: str, message: str) -> None:
    root = tk.Tk()
    root.withdraw()
    messagebox.showerror(title, message)
    root.destroy()
    sys.exit(1)


def main() -> None:
    if sys.version_info < (3, 9):
        _fail("Python too old", f"VisionAssist needs Python 3.9 or newer.\nYou have {sys.version.split()[0]}.")
    try:
        app = VisionAssistApp()
    except Exception:
        _fail("Startup failed", traceback.format_exc())
        return
    try:
        app.mainloop()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
