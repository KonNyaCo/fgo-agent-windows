"""Generic local emulator ADB discovery for Windows.

We ship a standard adb; emulator-specific adb builds are not required.  Most emulators
expose their adb bridge on a TCP port (LDPlayer/BlueStacks 5555(+), Nox 62001/62025+,
MEmu/逍遥 21503/21513+, MuMu dynamic 16xxx ...).  We try those localhost ports, then
choose an online device.

LDPlayer advertises every instance twice: e.g. 127.0.0.1:5555 AND emulator-5554 both
have ro.serialno 00497e09.  We group aliases by ro.serialno so this is treated as ONE
device, not a multi-device conflict.  Selection priority:
  1. a device where com.bilibili.fatego is actually running
  2. an explicit FGO_SERIAL hint (online, or connectable directly)
  3. the only distinct online device
Set FGO_SERIAL explicitly for multi-instance setups.  The port scan is a bounded
one-shot; it never kills/restarts the adb server or loops.
"""
from __future__ import annotations

import os
import subprocess
import time
from pathlib import Path

from . import runtime_profile


def _target_package() -> str:
    return runtime_profile.package()

# LDPlayer 9/14: 5555 + index*2; BlueStacks list from MAA docs; other known defaults.
PORTS = set([5554, 5555, 5556, 5557, 5559, 5561, 5563, 5565, 5567, 5575, 5585, 5595, 7555])
PORTS.update(62001 + i for i in range(0, 3))
PORTS.update(62025 + i for i in range(0, 5))
PORTS.update(21503 + 10 * i for i in range(0, 8))
PORTS.update(16384 + 32 * i for i in range(0, 8))   # MuMu 12-style fallback
PORTS.update([58526, 58527])                           # WSA
PORTS.update(5555 + 2 * i for i in range(0, 16))       # LDPlayer index 0..15
CANDIDATES = sorted(PORTS)


def _run(args: list[str], timeout: float = 8) -> subprocess.CompletedProcess | None:
    try:
        return subprocess.run(args, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=timeout,
                              creationflags=(subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0))
    except (OSError, subprocess.TimeoutExpired):
        return None


def parse_devices(adb: str) -> list[tuple[str, str]]:
    r = _run([adb, "devices"], 12)
    out: list[tuple[str, str]] = []
    if not r:
        return out
    for line in r.stdout.splitlines()[1:]:
        parts = line.strip().split("\t")
        if len(parts) == 2 and parts[0]:
            out.append((parts[0], parts[1]))
    return out


def _shell(adb: str, serial: str, command: str, timeout: float = 6) -> str:
    r = _run([adb, "-s", serial, "shell", command], timeout)
    return (r.stdout.strip() if r else "")


def _fgo_running(adb: str, serial: str) -> bool:
    text = _shell(adb, serial, f"pidof {_target_package()}")
    return bool(text) and text.split()[0].isdigit()


def _online(devices: list[tuple[str, str]]) -> list[str]:
    return [serial for serial, state in devices if state == "device"]


def _identity(adb: str, serial: str) -> str:
    for prop in ("ro.serialno", "ro.boot.serialno"):
        value = _shell(adb, serial, f"getprop {prop}").strip()
        if value and value not in ("unknown", "00000000"):
            return value
    return ""


def _groups(adb: str, devices: list[tuple[str, str]] | None = None) -> list[list[str]]:
    """Online serials grouped by actual device identity (dedupes LDPlayer aliases)."""
    online = _online(devices if devices is not None else parse_devices(adb))
    by_id: dict[str, list[str]] = {}
    for serial in online:
        key = _identity(adb, serial) or ("serial:" + serial)
        by_id.setdefault(key, []).append(serial)
    return list(by_id.values())


def _prefer_alias(group: list[str]) -> str:
    # emulator-NNNN is the stable VirtualBox/Android name and usually survives reconnect.
    for serial in group:
        if serial.startswith("emulator-"):
            return serial
    return group[0]


def _choose_running(adb: str, groups: list[list[str]]) -> str | None:
    for group in groups:
        for serial in group:
            if _fgo_running(adb, serial):
                return _prefer_alias(group)
    return None


def discover_serial(adb_dir: str | os.PathLike | None = None) -> str | None:
    """Return the best online device serial, or None.  Side effect: adb connect attempts."""
    adb_exe = Path(adb_dir) / "adb.exe" if adb_dir else Path("adb.exe")
    adb = str(adb_exe)
    hint = (os.environ.get("FGO_SERIAL") or "").strip()
    _run([adb, "start-server"], 12)

    groups = _groups(adb)
    chosen = _choose_running(adb, groups)
    if chosen:
        return chosen

    # A previously discovered / user-set serial that is online is authoritative for the
    # subsequent operations in this process (avoids rescanning on every task).
    if hint and any(hint in group for group in groups):
        return hint

    # Try an explicit hint even if `adb devices` didn't list it yet.
    if hint:
        _run([adb, "connect", hint], 3)
        groups = _groups(adb)
        chosen = _choose_running(adb, groups)
        if chosen:
            return chosen
        if any(hint in group for group in groups):
            return hint

    # Bounded one-shot scan of common emulator ports.  Do NOT loop forever, do NOT
    # repeatedly restart adb (that froze machines).  A few LDPlayer aliases may appear;
    # _groups() collapses them by ro.serialno.
    deadline = time.monotonic() + 10.0
    for port in CANDIDATES:
        if time.monotonic() > deadline:
            break
        _run([adb, "connect", f"127.0.0.1:{port}"], 0.8)
    # Parse once at the end: calling adb devices/getprop after every connect caused hundreds
    # of subprocesses (~30-60s) and froze busy machines.
    groups = _groups(adb)
    chosen = _choose_running(adb, groups)
    if chosen:
        return chosen

    if hint and any(hint in group for group in groups):
        return hint
    if len(groups) == 1:
        return _prefer_alias(groups[0])
    if groups:
        serials = [g[0] for g in groups]
        print(f"[adb] {len(groups)} distinct emulators online, none running FGO: {serials}. "
              "Start FGO in the wanted instance, or set FGO_SERIAL (e.g. 127.0.0.1:5557).",
              flush=True)
        return _prefer_alias(groups[0])
    return None


def list_summary(adb_dir: str | os.PathLike | None = None) -> str:
    """Human-readable diagnostic for the settings page's 设备诊断 button."""
    adb_exe = Path(adb_dir) / "adb.exe" if adb_dir else Path("adb.exe")
    adb = str(adb_exe)
    devices = parse_devices(adb)
    lines = ["installed adb: " + adb,
             "FGO_SERIAL env: " + (os.environ.get("FGO_SERIAL") or "(not set)")]
    lines += [f"{s} [{state}] fgo_running={_fgo_running(adb, s) if state == 'device' else False}"
              for s, state in devices] or ["no adb devices"]
    return "\n".join(lines)
