"""Windows replacements for the Linux-only desktop game controls (adb based, no docker/emu.sh)."""

from __future__ import annotations

import ctypes
import time

from .device import Device, FGO_PACKAGE

# The BGO build on this Windows/MuMu setup (seen via dumpsys window).
WIN_ACTIVITY = "com.bilibili.fatego/.UnityPlayerNativeActivity"
WINDOW_KEYWORDS = ("bgo", "fate/grand order", "fgo", "mumu模拟器", "mumu")


def game_action(action: str) -> bool:
    """Start/stop just the game process inside the already-running MuMu emulator."""
    dev = Device()
    if action == "up":
        dev.shell(f"am start -n {WIN_ACTIVITY}")
        time.sleep(0.8)
    elif action == "down":
        dev.shell(f"am force-stop {FGO_PACKAGE}")
        time.sleep(0.5)
    else:
        raise ValueError("action is up or down")
    return dev.fgo_running()


def _titles(user32) -> list[tuple[int, str]]:
    found: list[tuple[int, str]] = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def callback(hwnd, _lparam):
        if user32.IsWindowVisible(hwnd):
            n = user32.GetWindowTextLengthW(hwnd)
            if n:
                buf = ctypes.create_unicode_buffer(n + 1)
                user32.GetWindowTextW(hwnd, buf, n + 1)
                if buf.value:
                    found.append((int(hwnd), buf.value))
        return True

    user32.EnumWindows(callback, 0)
    return found


def activate_window() -> str:
    """Restore and foreground the running MuMu/game window. Returns its title."""
    user32 = ctypes.windll.user32
    candidates = [(h, t) for h, t in _titles(user32) if any(k in t.lower() for k in WINDOW_KEYWORDS)]
    if not candidates:
        raise RuntimeError("no MuMu/game window found")

    def score(item: tuple[int, str]) -> int:
        title = item[1].lower()
        if "bgo" in title:
            return 100
        if "fate" in title or "fgo" in title:
            return 90
        if "mumu模拟器" in title:
            return 80
        return 10

    hwnd, title = max(candidates, key=score)
    user32.ShowWindow(hwnd, 9)  # SW_RESTORE
    user32.SetForegroundWindow(hwnd)
    return title
