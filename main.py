"""
VisionAssist v3 — Hands-Free Desktop Control (hands, face & offline voice).

    python -m pip install -r requirements.txt
    python main.py            (or double-click RUN.bat)

Architecture
------------
  VisionWorker  (thread)  camera → calibrated hand + face tracking → brain → OS
  VoiceListener (thread)  microphone → offline Vosk (complete phrases) → brain → OS
  Tk main thread          4 calm pages refreshed ~30 Hz (change-only updates)

All inputs — gestures, facial expressions, spoken commands, and Quick Pad
buttons — route through ``brain.ProfileManager`` to real OS targets. Nothing
leaves your computer.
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
from src.ui.style import (
    AMBER, AMBER_HOVER, BG, CARD, CARD_HI, CORAL, CYAN, DIM, INK, LIME,
    LINE, MID, SIDEBAR, font, mix,
)
from src.ui.widgets import label, pill, put
from src.vision_worker import VisionWorker

PAGES: tuple[tuple[str, str, str, str], ...] = (
    ("home", "Workspace", "Live camera & cues", "◉"),
    ("bindings", "Controls", "Calibrate & map", "⊹"),
    ("activity", "Activity", "Action history", "≡"),
    ("settings", "Settings", "Apps & preferences", "⚙"),
)
PAGE_HEADERS: dict[str, tuple[str, str]] = {
    "home": ("Hands-Free Workspace", "Control media, presentations, windows & apps without touching keyboard or mouse."),
    "bindings": ("Controls & Calibration", "Tune gesture steadiness, calibrate your neutral face, and customize voice phrases."),
    "activity": ("Action Activity", "Audit every OS command triggered by hands, face, voice, or Quick Pad."),
    "settings": ("Settings & Apps", "Manage Safe Preview mode, registered apps, Quick Pad tiles, and backups."),
}
MODES = ("CONTROL", "LAUNCH", "PAUSED")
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
        self.minsize(1080, 680)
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
        self._last_speech_at = float("-inf")
        self.worker = VisionWorker(
            self.brain, self.app_state, lambda: self.cfg, self._post,
            is_speaking=self._is_user_speaking,
        )

        self._listener: voice_listener.VoiceListener | None = None
        self._voice_session = 0
        self._listening_requested = False
        self._voice_signature: tuple | None = None
        self._voice_set = voice_commands.VoiceCommandSet()
        self._build_voice_set()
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
        self._repaint_job: str | None = None
        self._closed = False
        self._current = "home"
        self._is_minimized = False
        self._resume_camera_on_restore = False
        self._last_win_state = "normal"

        self._nav_items: dict[str, dict[str, Any]] = {}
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
        self.bind("<Configure>", self._on_window_configure)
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
    # Setup & Chrome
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
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)

        # Left sidebar: clear identity, purpose, 4 destinations, master pause/preview
        side = ctk.CTkFrame(self, fg_color=SIDEBAR, corner_radius=0, width=216,
                            border_width=0)
        side.grid(row=0, column=0, sticky="nsew")
        side.grid_propagate(False)

        # Hairline vertical separator on right edge of sidebar
        tk.Frame(side, bg=LINE, width=1).pack(side="right", fill="y")

        col = ctk.CTkFrame(side, fg_color="transparent")
        col.pack(fill="both", expand=True, padx=14, pady=18)

        # Brand + firm work purpose
        brand = ctk.CTkFrame(col, fg_color="transparent")
        brand.pack(fill="x", padx=4, pady=(2, 20))
        mark = tk.Canvas(brand, width=32, height=32, bg=SIDEBAR, highlightthickness=0)
        mark.pack(side="left")
        mark.create_oval(3, 3, 29, 29, outline=CYAN, width=2)
        mark.create_oval(11, 11, 21, 21, fill=CYAN, outline="")
        btext = ctk.CTkFrame(brand, fg_color="transparent")
        btext.pack(side="left", padx=(10, 0))
        label(btext, "VisionAssist", color=INK, size=14, bold=True).pack(anchor="w")
        label(btext, "Hands-Free OS Control", color=DIM, size=9).pack(anchor="w")

        label(col, "NAVIGATION", color=DIM, size=8, bold=True, mono=True).pack(anchor="w", padx=6, pady=(0, 6))

        for index, (key, title, subtitle, icon) in enumerate(PAGES, start=1):
            row = ctk.CTkFrame(col, fg_color="transparent", corner_radius=10, cursor="hand2")
            row.pack(fill="x", pady=2)
            indicator = ctk.CTkFrame(row, fg_color="transparent", width=3, height=28, corner_radius=2)
            indicator.pack(side="left", padx=(4, 8), pady=8)
            ico = label(row, icon, color=MID, size=13, bold=True, width=18, anchor="center")
            ico.pack(side="left")
            txt = ctk.CTkFrame(row, fg_color="transparent")
            txt.pack(side="left", fill="x", expand=True, padx=(6, 2), pady=7)
            t_lbl = label(txt, title, color=INK, size=11, bold=True)
            t_lbl.pack(anchor="w")
            s_lbl = label(txt, subtitle, color=DIM, size=8)
            s_lbl.pack(anchor="w")
            num = label(row, str(index), color=DIM, size=8, mono=True, width=14, anchor="center")
            num.pack(side="right", padx=(0, 8))

            for widget in (row, indicator, ico, txt, t_lbl, s_lbl, num):
                widget.bind("<Button-1>", lambda _e, k=key: self.show_page(k))
            self._nav_items[key] = {"row": row, "bar": indicator, "ico": ico, "title": t_lbl, "sub": s_lbl}

        # Bottom master controls card
        bottom_card = ctk.CTkFrame(col, fg_color=CARD, border_color=LINE, border_width=1, corner_radius=12)
        bottom_card.pack(side="bottom", fill="x", pady=(12, 0))
        binn = ctk.CTkFrame(bottom_card, fg_color="transparent")
        binn.pack(fill="x", padx=12, pady=12)

        srow = ctk.CTkFrame(binn, fg_color="transparent")
        srow.pack(fill="x", pady=(0, 8))
        label(srow, "STATUS", color=DIM, size=8, bold=True, mono=True).pack(side="left")
        self.side_status_pill = pill(srow, "ACTIVE", LIME)
        self.side_status_pill.pack(side="right")

        self.pause_btn = ctk.CTkButton(
            binn, text="Pause all (P)", height=32, corner_radius=8,
            fg_color=CARD_HI, hover_color="#26334c", text_color=INK,
            font=font(10, bold=True), command=self._toggle_pause)
        self.pause_btn.pack(fill="x", pady=(0, 6))

        self.preview_btn = ctk.CTkButton(
            binn, text="Safe Preview: Off", height=30, corner_radius=8,
            fg_color="transparent", border_width=1, border_color=LINE,
            hover_color=CARD_HI, text_color=MID, font=font(9, bold=True),
            command=lambda: self.set_setting("preview_mode", not self.cfg["settings"].get("preview_mode", False)))
        self.preview_btn.pack(fill="x")

        foot = ctk.CTkFrame(col, fg_color="transparent")
        foot.pack(side="bottom", fill="x", padx=6, pady=(10, 2))
        label(foot, "Offline · Local", color=DIM, size=8, mono=True).pack(side="left")
        guide_lbl = label(foot, "Guide (F1)", color=CYAN, size=8, mono=True, cursor="hand2")
        guide_lbl.pack(side="right")
        guide_lbl.bind("<Button-1>", lambda _e: self.show_guide())

        # Right main column: clean contextual header + content + subtle status footer
        main_col = ctk.CTkFrame(self, fg_color="transparent")
        main_col.grid(row=0, column=1, sticky="nsew")
        main_col.grid_columnconfigure(0, weight=1)
        main_col.grid_rowconfigure(1, weight=1)

        head = ctk.CTkFrame(main_col, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew", padx=22, pady=(16, 10))
        titles = ctk.CTkFrame(head, fg_color="transparent")
        titles.pack(side="left")
        self.page_title = label(titles, "", color=INK, size=18, bold=True)
        self.page_title.pack(anchor="w")
        self.page_subtitle = label(titles, "", color=DIM, size=10)
        self.page_subtitle.pack(anchor="w", pady=(1, 0))

        self.chip_app = ctk.CTkLabel(head, text="", text_color=MID, fg_color=CARD,
                                     corner_radius=8, height=24, font=font(9, mono=True))

        self._content = ctk.CTkFrame(main_col, fg_color="transparent")
        self._content.grid(row=1, column=0, sticky="nsew", padx=22, pady=(0, 8))
        self._content.grid_rowconfigure(0, weight=1)
        self._content.grid_columnconfigure(0, weight=1)

        bottom = ctk.CTkFrame(main_col, fg_color=SIDEBAR, corner_radius=0, height=30)
        bottom.grid(row=2, column=0, sticky="ew")
        bottom.grid_propagate(False)
        tk.Frame(bottom, bg=LINE, height=1).pack(side="top", fill="x")
        self.status = label(bottom, "", color=DIM, size=9, mono=True)
        self.status.pack(side="left", padx=22)
        label(bottom, "S camera · V voice · P pause · D safe preview · Q quit",
              color=DIM, size=8, mono=True).pack(side="right", padx=22)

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

    def _is_user_speaking(self) -> bool:
        now = time.monotonic()
        if self._listening_requested and self._listener is not None and self._listener.running:
            if self._listener.level >= config.FACE_SPEECH_LEVEL:
                self._last_speech_at = now
                return True
        return (now - self._last_speech_at) < 0.35

    # ═══════════════════════════════════════════════════════════════════
    # Navigation & keys
    # ═══════════════════════════════════════════════════════════════════
    def show_page(self, key: str) -> None:
        if key not in self._pages:
            return
        self._current = key
        page = self._pages[key]
        page.tkraise()
        if hasattr(page, "on_show"):
            page.on_show()
        title, subtitle = PAGE_HEADERS[key]
        put(self.page_title, text=title)
        put(self.page_subtitle, text=subtitle)
        for name, item in self._nav_items.items():
            active = name == key
            put(item["row"], fg_color=CARD_HI if active else "transparent")
            put(item["bar"], fg_color=CYAN if active else "transparent")
            put(item["ico"], color=CYAN if active else DIM)
            put(item["title"], color=INK if active else MID)
            put(item["sub"], color=MID if active else DIM)
        self._frame_seq = -1
        if key == "home":
            self._pages["home"].preview.invalidate()

    def open_calibration(self, tab: str = "Face") -> None:
        self.show_page("bindings")
        self._pages["bindings"].show_tab(tab)
        self._frame_seq = -1

    def _typing(self) -> bool:
        try:
            widget = self.focus_get()
        except (KeyError, tk.TclError):
            return False
        return widget is not None and widget.winfo_class() in ("Entry", "Text", "TEntry")

    def _on_key(self, event: tk.Event) -> None:
        try:
            if event.widget.winfo_toplevel() is not self:
                return
        except (AttributeError, tk.TclError):
            return
        if self._typing() or event.state & 0x4:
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
    # Window minimize / restore / maximize preview recovery
    # ═══════════════════════════════════════════════════════════════════
    def _refresh_previews(self) -> None:
        self._repaint_job = None
        if self._closed or self._is_minimized:
            return
        try:
            if self.state() == "iconic":
                return
        except tk.TclError:
            return
        self._frame_seq = -1
        self._pages["home"].preview.invalidate(redraw_now=self._current == "home")
        if self._current == "bindings":
            active = self._pages["bindings"].active_preview()
            if active is not None:
                active.invalidate(redraw_now=True)
        else:
            self._pages["bindings"].invalidate_previews()

    def _schedule_preview_recovery(self) -> None:
        self._refresh_previews()
        if self._repaint_job is not None:
            try:
                self.after_cancel(self._repaint_job)
            except tk.TclError:
                pass
        try:
            self._repaint_job = self.after(90, self._refresh_previews)
        except tk.TclError:
            self._repaint_job = None

    def _on_unmap(self, event=None) -> None:
        if event is not None and event.widget is not self:
            return
        try:
            state = self.state()
        except tk.TclError:
            return
        if state == "iconic":
            self._is_minimized = True
            self._last_win_state = "iconic"
            if self.cfg["settings"].get("camera_on_minimize", True):
                self._panel.show()
            elif self.worker.running:
                self._resume_camera_on_restore = True
                self.worker.stop(wait=False)

    def _on_map(self, event=None) -> None:
        if event is not None and event.widget is not self:
            return
        self._is_minimized = False
        try:
            self._last_win_state = self.state()
        except tk.TclError:
            self._last_win_state = "normal"
        self._panel.hide()
        if self._resume_camera_on_restore:
            self._resume_camera_on_restore = False
            self.worker.start()
        self._schedule_preview_recovery()

    def _on_window_configure(self, event=None) -> None:
        if event is not None and event.widget is not self:
            return
        try:
            state = self.state()
        except tk.TclError:
            return
        if state != self._last_win_state:
            prev = self._last_win_state
            self._last_win_state = state
            if state != "iconic" and (prev == "iconic" or state == "zoomed" or prev == "zoomed"):
                self._is_minimized = False
                self._schedule_preview_recovery()

    def _open_main(self) -> None:
        self._panel.hide()
        self._is_minimized = False
        self.deiconify()
        self.lift()
        if self._resume_camera_on_restore:
            self._resume_camera_on_restore = False
            self.worker.start()
        self._schedule_preview_recovery()

    # ═══════════════════════════════════════════════════════════════════
    # Thread events & refresh loop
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
                elif kind in ("voice_text", "voice_status", "voice_rejected"):
                    session, *values = payload
                    if self._closed or not self._listening_requested or session != self._voice_session:
                        continue
                    if kind == "voice_text":
                        self._on_voice_text(*values)
                    elif kind == "voice_rejected":
                        self._on_voice_rejected(*values)
                    else:
                        self._on_voice_status(*values)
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
            if self._is_minimized:
                return
            snap = self._snapshot()
            needs_frame = (
                self._current == "home"
                or (self._current == "bindings" and self._pages["bindings"].active_preview() is not None)
            )
            if needs_frame:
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
        listening = self._listening_requested and self._listener is not None and self._listener.running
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
        preview = snap["preview"]
        if mode == "PAUSED":
            put(self.side_status_pill, text="  PAUSED  ", color=AMBER, fg_color=mix(AMBER, CARD, 0.16))
            put(self.pause_btn, text="Resume (P)", fg_color=AMBER, hover_color=AMBER_HOVER, text_color="#1c1404")
        elif preview:
            put(self.side_status_pill, text="  PREVIEW  ", color=AMBER, fg_color=mix(AMBER, CARD, 0.16))
            put(self.pause_btn, text="Pause all (P)", fg_color=CARD_HI, hover_color="#26334c", text_color=INK)
        else:
            put(self.side_status_pill, text="  ACTIVE  ", color=LIME, fg_color=mix(LIME, CARD, 0.16))
            put(self.pause_btn, text="Pause all (P)", fg_color=CARD_HI, hover_color="#26334c", text_color=INK)

        put(self.preview_btn,
            text="Safe Preview: ON" if preview else "Safe Preview: Off",
            color=AMBER if preview else MID,
            border_color=mix(AMBER, LINE, 0.6) if preview else LINE,
            fg_color=mix(AMBER, CARD, 0.12) if preview else "transparent")

        # Show foreground app chip only when an actual app was detected
        if self._fg_exe:
            put(self.chip_app, text=f"  Target: {self._fg_exe[:22]}  ")
            if not self.chip_app.winfo_manager():
                self.chip_app.pack(side="right", pady=6)
        elif self.chip_app.winfo_manager():
            self.chip_app.pack_forget()

        wf_title = app_config.WORKFLOW_META.get(
            "launch" if mode == "LAUNCH" else snap["profile"], (snap["profile"].title(), ""))[0]
        if self._status_text and time.monotonic() < self._status_until:
            text, colour = self._status_text, TONE_COLOURS.get(self._status_tone, MID)
        else:
            state_lbl = "Paused" if mode == "PAUSED" else ("Safe Preview" if preview else "Ready")
            text, colour = f"{state_lbl} · {wf_title}", DIM
        put(self.status, text=text, color=colour)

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
                title = app_config.WORKFLOW_META.get(switched, (switched, ""))[0]
                self.toast(f"Workflow → {title} ({exe})", "ok")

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
        self._resume_camera_on_restore = False
        if self.worker.running:
            self.worker.stop(wait=False)
            self.toast("Camera stopped", "ok")
        else:
            self.worker.start()
            self.toast("Camera starting…", "ok")

    def set_mode(self, mode: str) -> None:
        if mode in MODES:
            self.brain.set_mode(mode)
            msg = {"CONTROL": "Control mode active", "LAUNCH": "App Launcher mode active",
                   "PAUSED": "Paused — gestures and voice are ignored"}[mode]
            self.toast(msg, "warn" if mode == "PAUSED" else "ok")

    def _toggle_pause(self) -> None:
        mode = self.brain.toggle_pause()
        self.toast("Paused — gestures and voice are ignored" if mode == AppMode.PAUSED else "Resumed",
                   "warn" if mode == AppMode.PAUSED else "ok")

    def set_profile(self, name: str) -> None:
        if self.brain.set_profile(name):
            title = app_config.WORKFLOW_META.get(name, (name, ""))[0]
            self.toast(f"Workflow: {title}", "ok")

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
            self.toast("That tile is empty — choose an action in Settings → Quick Pad.", "warn")
            return
        self.trigger(action, "MANUAL", "Quick Pad")

    # ═══════════════════════════════════════════════════════════════════
    # Voice (complete-phrase safe pipeline)
    # ═══════════════════════════════════════════════════════════════════
    def _build_voice_set(self) -> bool:
        voice = self.cfg.get("voice", {})
        # Old saved "instant: true" preferences must never restore unsafe partial execution.
        voice.pop("instant", None)
        apps = self.cfg.get("registered_apps", [])
        self._voice_set = voice_commands.VoiceCommandSet(
            voice.get("commands", []) + voice_commands.app_commands(apps),
            wake_word=bool(voice.get("wake_word", False)))
        signature = (self._voice_set.signature,
                     tuple((app.get("name"), app.get("path_or_url"), app.get("enabled", True)) for app in apps))
        changed = signature != self._voice_signature
        self._voice_signature = signature
        return changed

    def toggle_listen(self) -> None:
        if self._listening_requested and self._listener is not None and self._listener.running:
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
        if self._listener is not None and self._listener.running:
            self.toast("The previous microphone session is stopping. Try again in a moment.", "warn")
            return
        self._build_voice_set()
        if not self._voice_set.phrases():
            self.toast("Add a complete, unambiguous phrase in Controls → Voice first.", "warn")
            return
        self._voice_session += 1
        session = self._voice_session
        self._listening_requested = True
        self._listener = voice_listener.VoiceListener(
            self._voice_set.grammar_phrases(),
            on_result=lambda text, final: self._post("voice_text", (session, text, final)),
            on_status=lambda message: self._post("voice_status", (session, message)),
            on_rejected=lambda text, reason: self._post("voice_rejected", (session, text, reason)))
        self._listener.start()
        self.toast("Listening: say one complete command, then pause briefly.", "ok")

    def _stop_listening(self) -> None:
        self._listening_requested = False
        self._voice_session += 1  # Discard results already queued by the previous session.
        if self._listener is not None:
            self._listener.stop(timeout=1.0)
            if not self._listener.running:
                self._listener = None
        self._caption = ""
        self.toast("Listening stopped", "ok")

    def _on_voice_status(self, message: str) -> None:
        if message == "Stopped":
            self._listening_requested = False
        if message not in ("Listening", "Stopped"):
            self.toast(message, "error")

    def _on_voice_text(self, text: str, final: bool) -> None:
        self._caption = text
        if not final:
            return  # Captions are provisional, never permission to control the OS.
        match = self._voice_set.match(text)
        if match is None:
            self._last_heard = self._heard(text, "none")
        elif match.kind == "wake":
            self._last_heard = self._heard(text, "wake")
        else:
            self._last_heard = self._heard(text, "command", match.label)
            self._fire_voice(match, text)

    def _on_voice_rejected(self, text: str, reason: str) -> None:
        self._caption = text
        self._last_heard = self._heard(text, "rejected", reason=reason)
        self.toast(reason, "warn")

    def _fire_voice(self, match: voice_commands.VoiceMatch, heard: str) -> None:
        label_text, message = self.brain.handle_voice(match.action, self.app_state)
        if label_text:
            self._record("VOICE", label_text, f"“{heard}”")
        if message:
            self.toast(message, "ok" if label_text else "warn")

    def _heard(self, text: str, outcome: str, label_text: str = "", *, test: bool = False,
               reason: str = "") -> dict[str, Any]:
        return {"id": next(_ids), "text": text, "outcome": outcome, "label": label_text,
                "preview": self.brain.preview, "test": test, "reason": reason}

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

    def add_voice_command(self, phrases: list[str], action: str) -> bool:
        normalized = [voice_commands.normalize(phrase) for phrase in phrases]
        if any(not phrase or voice_commands.has_unknown(phrase) or phrase in voice_commands.UNSAFE_FRAGMENTS
               for phrase in normalized):
            self.toast('Use a complete phrase such as "volume up", not a fragment such as "up".', "warn")
            return False
        existing = {phrase: command.action for command in self._voice_set.commands for phrase in command.phrases}
        if any(phrase in existing and existing[phrase] != action for phrase in normalized):
            self.toast("That phrase already belongs to another action. Choose a unique phrase.", "warn")
            return False
        self.cfg.setdefault("voice", {}).setdefault("commands", []).append(
            {"label": phrases[0].title(), "phrases": phrases, "action": action})
        self._commit()
        self.toast(f"Added “{phrases[0]}”", "ok")
        return True

    def remove_voice_command(self, index: int) -> None:
        commands = self.cfg.get("voice", {}).get("commands", [])
        if 0 <= index < len(commands):
            removed = commands.pop(index)
            self._commit()
            self.toast(f"Removed “{removed.get('label', 'phrase')}”", "ok")

    # ═══════════════════════════════════════════════════════════════════
    # Hand & Face calibration and bindings
    # ═══════════════════════════════════════════════════════════════════
    def set_hand_setting(self, key: str, value: Any, save_now: bool = False) -> None:
        self.cfg.setdefault("hands", {})[key] = value
        self._commit(soon=not save_now)

    def start_calibration(self) -> None:
        if not self.worker.running:
            self.toast("Start the camera first (press S).", "warn")
            return
        if self._calibrating:
            return
        if self.worker.request_calibration(config.FACE_CALIBRATION_SEC):
            self._calibrating = True
            self.toast("Calibrating — keep a relaxed face for 2.5 seconds (actions paused).", "ok")

    def reset_calibration(self) -> None:
        self.cfg.setdefault("face", {})["baseline"] = {}
        self._commit()
        self.toast("Face calibration cleared", "ok")

    def _on_calibrated(self, payload: dict[str, Any]) -> None:
        self._calibrating = False
        if payload.get("error"):
            self.toast(payload["error"], "error")
            return
        self.cfg.setdefault("face", {})["baseline"] = face_gestures.clean_baseline(payload.get("baseline"))
        self._commit()
        self.toast("Neutral face calibrated — resting smile, brows and blink levels saved.", "ok")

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
        self.toast(f"{face_gestures.FACE_LABELS[gesture]} updated for {profile}", "ok")

    def set_hand_binding(self, profile: str, gesture: str, action: str) -> None:
        bindings = self.cfg.setdefault("profiles", {}).setdefault(profile, {}).setdefault("gesture_actions", {})
        if action:
            bindings[gesture] = action
        else:
            bindings.pop(gesture, None)
        self._commit()
        self.toast(f"{GESTURE_LABELS.get(gesture, gesture)} updated for {profile}", "ok")

    # ═══════════════════════════════════════════════════════════════════
    # Settings, quick actions and apps
    # ═══════════════════════════════════════════════════════════════════
    def set_setting(self, key: str, value: Any) -> None:
        self.cfg.setdefault("settings", {})[key] = value
        self._commit()
        if key == "preview_mode":
            self.toast("Safe Preview ON — actions are simulated, nothing is sent."
                       if value else "Safe Preview OFF — actions now control your computer.",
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
        self.toast(f"Added “{name.strip()}” (voice: “open {name.strip().lower()}”)", "ok")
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
        voice_changed = self._build_voice_set()
        if voice_changed and self._listening_requested:
            self._stop_listening()
            self._start_listening()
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
            "VisionAssist Guide",
            "Purpose: Hands-free desktop control for media, presentations, windows, and apps.\n"
            "Everything runs offline on your own device.\n\n"
            "1. Pick a workflow on Workspace (Media, Slides, Windows, Apps, Sandbox).\n"
            "2. Hands — hold a steady pose inside the frame until the bar fills.\n"
            "   Use Controls → Hands to pick Strict / Balanced / Responsive.\n"
            "3. Face — run Calibrate neutral face once under Controls → Face.\n"
            "   Normal two-eye blinks and talking are filtered automatically:\n" + face_lines + "\n"
            "4. Voice — turn on Voice (V), say one complete phrase, then pause ~1s.\n"
            "   Add apps (e.g. Chrome) in Settings → Apps & Sites to say 'open chrome'.\n"
            "5. Press D anytime for Safe Preview (test without sending OS keys).",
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

    def _on_close(self) -> None:
        if self._closed:
            return
        self._closed = True
        for job in (self._tick_job, self._repaint_job):
            if job is not None:
                try:
                    self.after_cancel(job)
                except tk.TclError:
                    pass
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
