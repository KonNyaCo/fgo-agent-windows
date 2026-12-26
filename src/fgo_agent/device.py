"""Talks to the Android container over adb. All coordinates are screen pixels (1280x720)."""

import os
import subprocess

import cv2
import numpy as np

from . import runtime_profile

SERIAL = os.environ.get("FGO_SERIAL", "127.0.0.1:16448")
FGO_PACKAGE = runtime_profile.package()
FGO_ACTIVITY = runtime_profile.activity()


class Device:
    def __init__(self, serial: str = SERIAL):
        self.serial = serial
        subprocess.run(["adb", "connect", serial], capture_output=True, timeout=10,
                       creationflags=(subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0))

    def adb(self, *args: str, timeout: float = 20) -> bytes:
        result = subprocess.run(
            ["adb", "-s", self.serial, *args], capture_output=True, timeout=timeout,
            creationflags=(subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
        )
        if result.returncode != 0:
            raise RuntimeError(f"adb {' '.join(args)} failed: {result.stderr.decode()}")
        return result.stdout

    def shell(self, command: str) -> str:
        return self.adb("shell", command).decode()

    def screenshot(self) -> np.ndarray:
        """Raw framebuffer grab (no PNG encode on the device). Returns a BGR image."""
        raw = self.adb("exec-out", "screencap")
        if len(raw) < 16:
            raise RuntimeError(f"adb screencap returned truncated buffer ({len(raw)} bytes)")
        width, height = np.frombuffer(raw[:8], dtype=np.uint32)
        w, h = int(width), int(height)
        expected = w * h * 4
        if w <= 0 or h <= 0 or expected <= 0 or expected > len(raw):
            raise RuntimeError(f"adb screencap invalid dimensions {w}x{h} (bytes={len(raw)})")
        header = len(raw) - expected
        rgba = np.frombuffer(raw[header:], dtype=np.uint8).reshape(h, w, 4)
        return cv2.cvtColor(rgba, cv2.COLOR_RGBA2BGR)

    def tap(self, x: int, y: int) -> None:
        self.shell(f"input tap {int(x)} {int(y)}")

    def swipe(self, x1: int, y1: int, x2: int, y2: int, ms: int = 300) -> None:
        self.shell(f"input swipe {int(x1)} {int(y1)} {int(x2)} {int(y2)} {int(ms)}")

    def back(self) -> None:
        self.shell("input keyevent KEYCODE_BACK")

    def launch_fgo(self) -> None:
        # Start the activity directly (BGO launch activity observed via adb resolve-activity).
        if FGO_ACTIVITY:
            self.shell(f"am start -n {FGO_ACTIVITY}")
        else:
            self.shell(f"monkey -p {FGO_PACKAGE} -c android.intent.category.LAUNCHER 1")

    def restart_fgo(self) -> None:
        self.shell(f"am force-stop {FGO_PACKAGE}")
        self.launch_fgo()

    def fgo_running(self) -> bool:
        return bool(self.shell(f"pidof {FGO_PACKAGE} || true").strip())


def encode_jpeg(image: np.ndarray, quality: int = 85) -> bytes:
    ok, buf = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, quality])
    if not ok:
        raise RuntimeError("jpeg encode failed")
    return buf.tobytes()
