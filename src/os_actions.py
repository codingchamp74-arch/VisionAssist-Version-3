"""
src/os_actions.py — VisionAssist v3 real-OS action layer (canonical).

The ONLY module allowed to touch the operating system. Everything else
(hand gestures, face expressions, voice commands) speaks in action strings:

    "media:<key>"   → a whitelisted key chord / media key below
    "launch:<name>" → handled by the dispatcher via src/launcher.py

No arbitrary keys, shell commands or paths can pass through here: ``execute``
looks the key up in ALLOWED_ACTIONS first and refuses anything else.

Delivery: Windows uses ctypes SendInput (the same API pyautogui calls, with no
extra dependency). macOS uses AppleScript key codes, other systems use
playerctl. Volume prefers the exact pycaw endpoint when it is installed.
"""

from __future__ import annotations

import ctypes
import os
import shutil
import subprocess
import threading
from typing import Callable

IS_WINDOWS = os.name == "nt"
IS_MAC = os.uname().sysname == "Darwin" if hasattr(os, "uname") else False

# ── Windows virtual-key codes ────────────────────────────────────────────
VK_LWIN = 0x5B
VK_SHIFT = 0x10
VK_MENU = 0x12          # ALT
VK_CONTROL = 0x11
VK_UP = 0x26
VK_DOWN = 0x28
VK_LEFT = 0x25
VK_RIGHT = 0x27
VK_TAB = 0x09
VK_ESCAPE = 0x1B
VK_F5 = 0x74
VK_SPACE = 0x20
VK_RETURN = 0x0D
VK_HOME = 0x24
VK_END = 0x23
VK_KEY_B = 0x42
VK_KEY_D = 0x44
VK_KEY_S = 0x53
VK_KEY_W = 0x57
VK_KEY_Y = 0x59
VK_KEY_Z = 0x5A
VK_OEM_PLUS = 0xBB
VK_OEM_MINUS = 0xBD
VK_PRIOR = 0x21         # Page Up
VK_NEXT = 0x22          # Page Down
VK_VOLUME_MUTE = 0xAD
VK_VOLUME_DOWN = 0xAE
VK_VOLUME_UP = 0xAF
VK_MEDIA_NEXT = 0xB0
VK_MEDIA_PREV = 0xB1
VK_MEDIA_STOP = 0xB2
VK_MEDIA_PLAY = 0xB3


# ═════════════════════════════════════════════════════════════════════════
# Windows SendInput (ctypes, no dependencies)
# ═════════════════════════════════════════════════════════════════════════

def _send_key(vk: int) -> bool:
    """Press and release one virtual key. True when delivered."""
    return _send_combo((vk,))


def _send_combo(vks: tuple[int, ...]) -> bool:
    """Press a chord (e.g. Win+Shift+S), release in reverse order."""
    if not IS_WINDOWS:
        return False

    c_long32 = ctypes.c_int32
    c_dword32 = ctypes.c_uint32
    c_word16 = ctypes.c_uint16
    ULONG_PTR = ctypes.c_ulonglong if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_ulong

    class _MOUSEINPUT(ctypes.Structure):
        _fields_ = [
            ("dx", c_long32), ("dy", c_long32),
            ("mouseData", c_dword32), ("dwFlags", c_dword32),
            ("time", c_dword32), ("dwExtraInfo", ULONG_PTR),
        ]

    class _KEYBDINPUT(ctypes.Structure):
        _fields_ = [
            ("wVk", c_word16), ("wScan", c_word16),
            ("dwFlags", c_dword32), ("time", c_dword32),
            ("dwExtraInfo", ULONG_PTR),
        ]

    class _HARDWAREINPUT(ctypes.Structure):
        _fields_ = [("uMsg", c_dword32), ("wParamL", c_word16), ("wParamH", c_word16)]

    class _INPUT(ctypes.Structure):
        class _U(ctypes.Union):
            _fields_ = [("mi", _MOUSEINPUT), ("ki", _KEYBDINPUT), ("hi", _HARDWAREINPUT)]
        _anonymous_ = ("u",)
        _fields_ = [("type", c_dword32), ("u", _U)]

    INPUT_KEYBOARD = 1
    KEYEVENTF_KEYUP = 0x0002

    def make(code: int, flags: int) -> _INPUT:
        ev = _INPUT()
        ev.type = INPUT_KEYBOARD
        ev.ki = _KEYBDINPUT(code, 0, flags, 0, 0)
        return ev

    seq = [make(v, 0) for v in vks] + [make(v, KEYEVENTF_KEYUP) for v in reversed(vks)]
    array = (_INPUT * len(seq))(*seq)
    sent = ctypes.windll.user32.SendInput(len(seq), array, ctypes.sizeof(_INPUT))
    return sent == len(seq)


# ═════════════════════════════════════════════════════════════════════════
# Non-Windows helpers
# ═════════════════════════════════════════════════════════════════════════

def _run(cmd: list[str]) -> bool:
    try:
        subprocess.run(cmd, capture_output=True, timeout=3)
        return True
    except Exception:
        return False


_MAC_KEYCODE = {
    "play-pause": 100, "next": 102, "previous": 98,
    "volumemute": 109, "volumedown": 103, "volumeup": 111,
}


def _mac_key(code: int) -> bool:
    return _run([
        "osascript", "-e",
        f'tell application "System Events" to key code {code} using {{fn down}}',
    ])


# ═════════════════════════════════════════════════════════════════════════
# Exact volume endpoint (optional pycaw)
# ═════════════════════════════════════════════════════════════════════════

VOLUME_STEP = 0.02


class _VolumeEndpoint:
    """Per-thread pycaw IAudioEndpointVolume holder (COM is apartment-threaded)."""

    def __init__(self) -> None:
        self._local = threading.local()

    def _get(self):
        cached = getattr(self._local, "ep", None)
        if cached is not None:
            return cached
        if not IS_WINDOWS:
            return None
        try:
            from ctypes import POINTER, cast

            from comtypes import CLSCTX_ALL
            from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume

            devices = AudioUtilities.GetSpeakers()
            interface = devices.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
            ep = cast(interface, POINTER(IAudioEndpointVolume))
        except Exception:
            return None
        self._local.ep = ep
        return ep

    def step(self, delta: float) -> bool:
        ep = self._get()
        if ep is None:
            return False
        try:
            level = ep.GetMasterVolumeLevelScalar()
            ep.SetMasterVolumeLevelScalar(max(0.0, min(1.0, level + delta)), None)
            return True
        except Exception:
            return False

    def toggle_mute(self) -> bool:
        ep = self._get()
        if ep is None:
            return False
        try:
            ep.SetMute(not bool(ep.GetMute()), None)
            return True
        except Exception:
            return False

    def read(self) -> tuple[float | None, bool | None]:
        ep = self._get()
        if ep is None:
            return None, None
        try:
            return float(ep.GetMasterVolumeLevelScalar()), bool(ep.GetMute())
        except Exception:
            return None, None


_volume = _VolumeEndpoint()


# ═════════════════════════════════════════════════════════════════════════
# Whitelist: config key → (human label, runner, repeats-while-held?)
# ═════════════════════════════════════════════════════════════════════════

def _mk_key(vk: int) -> Callable[[], bool]:
    return lambda: _send_key(vk)


def _mk_combo(*vks: int) -> Callable[[], bool]:
    return lambda: _send_combo(tuple(vks))


def _mk_cross(win_vk: int, mac_key: str) -> Callable[[], bool]:
    """Windows → SendInput; macOS → AppleScript; else playerctl."""
    def run() -> bool:
        if IS_WINDOWS:
            return _send_key(win_vk)
        if IS_MAC:
            return _mac_key(_MAC_KEYCODE.get(mac_key, 0))
        return _run(["playerctl", mac_key])
    return run


ALLOWED_ACTIONS: dict[str, tuple[str, Callable[[], bool], bool]] = {
    # ── Media transport ─────────────────────────────────────────────
    "playpause": ("Play / Pause", _mk_cross(VK_MEDIA_PLAY, "play-pause"), False),
    "stop": ("Stop", _mk_cross(VK_MEDIA_STOP, "stop"), False),
    "nexttrack": ("Next Track", _mk_cross(VK_MEDIA_NEXT, "next"), False),
    "prevtrack": ("Previous Track", _mk_cross(VK_MEDIA_PREV, "previous"), False),
    # ── Volume ──────────────────────────────────────────────────────
    "volumemute": ("Mute", _mk_cross(VK_VOLUME_MUTE, "volumemute"), False),
    "volumeup": ("Volume Up", _mk_cross(VK_VOLUME_UP, "volumeup"), True),
    "volumedown": ("Volume Down", _mk_cross(VK_VOLUME_DOWN, "volumedown"), True),
    # ── Presentation ────────────────────────────────────────────────
    "right": ("→ Next Slide", _mk_key(VK_RIGHT), False),
    "left": ("← Prev Slide", _mk_key(VK_LEFT), False),
    "f5": ("Start Slideshow", _mk_key(VK_F5), False),
    "escape": ("End / Escape", _mk_key(VK_ESCAPE), False),
    "b": ("Black Screen", _mk_key(VK_KEY_B), False),
    "w": ("White Screen", _mk_key(VK_KEY_W), False),
    "home": ("First Slide", _mk_key(VK_HOME), False),
    "end": ("Last Slide", _mk_key(VK_END), False),
    # ── Window management ───────────────────────────────────────────
    "winmax": ("Maximize Window", _mk_combo(VK_LWIN, VK_UP), False),
    "winmin": ("Minimize Window", _mk_combo(VK_LWIN, VK_DOWN), False),
    "winsnapperight": ("Snap Window Right", _mk_combo(VK_LWIN, VK_RIGHT), False),
    "winsnapleft": ("Snap Window Left", _mk_combo(VK_LWIN, VK_LEFT), False),
    "showdesktop": ("Show Desktop", _mk_combo(VK_LWIN, VK_KEY_D), False),
    "switchwin": ("Switch Window", _mk_combo(VK_MENU, VK_TAB), False),
    "screenshot": ("Snip Screenshot", _mk_combo(VK_LWIN, VK_SHIFT, VK_KEY_S), False),
    # ── Editing & navigation ────────────────────────────────────────
    "undo": ("Undo", _mk_combo(VK_CONTROL, VK_KEY_Z), False),
    "redo": ("Redo", _mk_combo(VK_CONTROL, VK_KEY_Y), False),
    "zoomin": ("Zoom In", _mk_combo(VK_CONTROL, VK_OEM_PLUS), False),
    "zoomout": ("Zoom Out", _mk_combo(VK_CONTROL, VK_OEM_MINUS), False),
    "pageup": ("Page Up", _mk_key(VK_PRIOR), False),
    "pagedown": ("Page Down", _mk_key(VK_NEXT), False),
    # ── General ─────────────────────────────────────────────────────
    "space": ("Space", _mk_key(VK_SPACE), False),
    "enter": ("Enter", _mk_key(VK_RETURN), False),
}


def execute(action_key: str) -> tuple[bool, str]:
    """Run one whitelisted action. Returns (ok, label-or-error)."""
    entry = ALLOWED_ACTIONS.get(action_key)
    if entry is None:
        return False, f"Unknown media action: '{action_key}'"
    label, fn, _ = entry

    if action_key == "volumeup" and _volume.step(+VOLUME_STEP):
        return True, label
    if action_key == "volumedown" and _volume.step(-VOLUME_STEP):
        return True, label
    if action_key == "volumemute" and _volume.toggle_mute():
        return True, label

    try:
        ok = fn()
        return (True, label) if ok else (False, f"'{action_key}' was blocked by the OS")
    except Exception as exc:
        return False, f"Media action '{action_key}' failed: {exc}"


def get_label(action_key: str) -> str:
    entry = ALLOWED_ACTIONS.get(action_key)
    return entry[0] if entry else action_key


def is_repeating(action_key: str) -> bool:
    entry = ALLOWED_ACTIONS.get(action_key)
    return bool(entry and entry[2])




# ═════════════════════════════════════════════════════════════════════════
# Foreground-window detection (auto profile switching)
# ═════════════════════════════════════════════════════════════════════════

def get_active_exe() -> str | None:
    """Lowercase exe of the foreground window, e.g. 'spotify.exe'."""
    if IS_WINDOWS:
        try:
            user32 = ctypes.windll.user32
            hwnd = user32.GetForegroundWindow()
            if not hwnd:
                return None
            pid = ctypes.c_ulong()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            kernel = ctypes.windll.kernel32
            handle = kernel.OpenProcess(0x0400 | 0x0010, False, pid.value)
            if not handle:
                return None
            try:
                buf = ctypes.create_unicode_buffer(260)
                psapi = ctypes.windll.psapi
                if psapi.GetModuleBaseNameW(handle, None, buf, 260):
                    return os.path.basename(buf.value).lower() or None
                return None
            finally:
                kernel.CloseHandle(handle)
        except Exception:
            return None
    return _active_exe_unix()




def _active_exe_unix() -> str | None:
    for tool, args in (
        ("xdotool", ["xdotool", "getactivewindow", "getwindowpid"]),
        ("xprop", ["xprop", "-id", "active", "_NET_WM_PID"]),
    ):
        if not shutil.which(tool):
            continue
        try:
            out = subprocess.run(args, capture_output=True, text=True, timeout=2)
            pid = "".join(ch for ch in out.stdout if ch.isdigit())
            if not pid:
                continue
            with open(f"/proc/{pid}/comm", encoding="utf-8") as fh:
                return fh.read().strip().lower() or None
        except Exception:
            continue
    return None

