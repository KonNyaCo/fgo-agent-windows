"""Windows-only desktop trial: local board server + a Microsoft Edge app window.

This is deliberately separate from the original Qt/Linux desktop path in
``desktop/__init__.py``.  It uses only what a stock Windows box has:

* the project's own uvicorn/Starlette board server (``fgo_agent.view``)
* Microsoft Edge or the Edge WebView2 runtime (Windows 10/11)

No systemd, bash, uv, PySide6 or scrcpy is needed for the window itself.  Live video
falls back to ADB screenshot polling on Windows (see ``stream.py``).  The Linux-only
control endpoints return 501 on Windows so the board cannot accidentally try to call
systemd or a shell script.

Run with::

    fgo-agent desktop-win [--port 8765]

or double-click ``scripts\\fgo-agent-desktop.cmd``.
"""

from __future__ import annotations

import argparse
import ctypes
import json
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import traceback
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

from .version import APP_VERSION

PROJECT = Path(__file__).resolve().parents[2]
LOG_DIR = PROJECT / "evidence" / "windows_desktop_logs"
DEFAULT_PORT = 8765

_LOGFILE = None
_restart_event = threading.Event()
_config_lock = threading.Lock()


def request_restart() -> None:
    """Called by the account-switch API; main() closes the window and relaunches itself."""
    _restart_event.set()


def _log(message: str) -> None:
    line = f"[{datetime.now().strftime('%H:%M:%S')}] {message}"
    if sys.stdout is not None:
        try:
            print(line, flush=True)
        except OSError:
            pass
    if _LOGFILE is not None:
        try:
            _LOGFILE.write(line + "\n")
            _LOGFILE.flush()
        except OSError:
            pass


def _find_adb_dir() -> Path | None:
    """Locate the adb shipped with the MuMu Player install.

    The project's device/stream modules call the bare ``adb`` command, so after
    finding it we prepend its directory to PATH for this process.
    """
    override = os.environ.get("FGO_ADB_DIR") or os.environ.get("FGO_ADB")
    if override:
        p = Path(override)
        if p.is_file():
            p = p.parent
        if (p / "adb.exe").is_file() or (p / "adb").is_file():
            return p

    # Portable exe carries a minimal adb next to itself; prefer it over a random PATH adb.
    packaged = PROJECT / "adb"
    if (packaged / "adb.exe").is_file():
        return packaged

    found = shutil.which("adb")
    if found:
        return Path(found).resolve().parent

    candidates = [
        Path(r"G:\MuMu Player 12\nx_device\15.0\shell"),
        Path(r"C:\Program Files\Netease\MuMuPlayer-12.0\shell"),
        Path(r"C:\Program Files\Netease\MuMuPlayer-12.0\nx_device\15.0\shell"),
        Path(r"D:\MuMu Player 12\nx_device\15.0\shell"),
        Path(r"E:\MuMu Player 12\nx_device\15.0\shell"),
    ]
    for candidate in candidates:
        if (candidate / "adb.exe").is_file():
            return candidate

    for base in (Path(os.environ.get("ProgramFiles", r"C:\Program Files")),
                 Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"))):
        if not base.is_dir():
            continue
        try:
            for hit in base.glob("**/MuMu*/nx_device/*/shell/adb.exe"):
                return hit.parent
        except OSError:
            pass
    return None


def _configure_paths() -> None:
    """Make the same adb that the bridge uses discoverable by Device/stream.

    Serialized by ``_config_lock`` so concurrent ``POST /api/adb`` rescans cannot
    race while closing/rebuilding cached ``Device`` / ``Bridge`` handles.
    """
    with _config_lock:
        _configure_paths_locked()


def _configure_paths_locked() -> None:
    # adb 36 (bundled) logs to %TEMP%\\adb.log.  A stale/locked file there made
    # "adb start-server" fail with Permission denied, so give all adb children a private
    # writable temp directory before any discovery attempt.
    try:
        adb_temp = PROJECT / ".tmp" / "adbtemp"
        adb_temp.mkdir(parents=True, exist_ok=True)
        os.environ["TEMP"] = str(adb_temp)
        os.environ["TMP"] = str(adb_temp)
    except OSError:
        pass
    adb_dir = _find_adb_dir()
    if adb_dir is not None:
        current = os.environ.get("PATH", "")
        if str(adb_dir).lower() not in current.lower():
            os.environ["PATH"] = str(adb_dir) + os.pathsep + current
        os.environ.setdefault("FGO_ADB_DIR", str(adb_dir))
        _log(f"adb: {adb_dir}")
    else:
        _log("adb not found; set FGO_ADB_DIR to the MuMu shell directory for Live view")
    # Generic emulator discovery: LDPlayer/BlueStacks/Nox/MEmu/逍遥/MuMu expose adb on
    # localhost ports.  Prefer a device where FGO is running; FGO_SERIAL is an explicit hint.
    try:
        if adb_dir is not None:
            from . import emulator_adb
            serial = emulator_adb.discover_serial(adb_dir)
            if serial:
                os.environ["FGO_SERIAL"] = serial
                # device.SERIAL is captured at import; update it plus any cached Device when
                # a rescan happens after the board has already served a request.
                device_mod = sys.modules.get("fgo_agent.device")
                if device_mod is not None:
                    device_mod.SERIAL = serial
                for mod_name in ("fgo_agent.server", "fgo_agent.api"):
                    mod = sys.modules.get(mod_name)
                    if mod is not None and hasattr(mod, "_device"):
                        mod._device = None
                    if mod is not None:
                        old_bridge = getattr(mod, "_bridge", None)
                        if old_bridge is not None:
                            mod._bridge = None
                            try:
                                old_bridge.close()
                            except Exception:
                                pass
                _log(f"FGO_SERIAL: {serial}")
            else:
                _log("no online adb device found; start an emulator with FGO (or set FGO_SERIAL)")
    except Exception as exc:
        _log(f"adb serial discovery failed: {type(exc).__name__}: {exc}")


def _find_edge() -> Path | None:
    override = os.environ.get("FGO_WINDOWS_BROWSER")
    if override and Path(override).is_file():
        return Path(override)
    candidates = [
        Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) /
        r"Microsoft\Edge\Application\msedge.exe",
        Path(os.environ.get("ProgramFiles", r"C:\Program Files")) /
        r"Microsoft\Edge\Application\msedge.exe",
        Path(os.environ.get("LOCALAPPDATA", "")) / r"Microsoft\Edge\Application\msedge.exe",
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    found = shutil.which("msedge")
    return Path(found) if found else None


def _api_up(port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/queue", timeout=1.5) as response:
            return response.status == 200
    except Exception:
        return False


def _port_open(port: int) -> bool:
    with socket.socket() as sock:
        sock.settimeout(0.5)
        return sock.connect_ex(("127.0.0.1", port)) == 0


def _focus_existing_desktop_window() -> bool:
    """Bring an already-open 迦勒底终端 window to the front; never opens a new one."""
    user32 = ctypes.windll.user32
    found: list[int] = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def callback(hwnd, _lparam):
        if user32.IsWindowVisible(hwnd):
            n = user32.GetWindowTextLengthW(hwnd)
            if n:
                buf = ctypes.create_unicode_buffer(n + 1)
                user32.GetWindowTextW(hwnd, buf, n + 1)
                if "迦勒底终端" in buf.value or "Chaldea Terminal" in buf.value:
                    found.append(int(hwnd))
        return True

    user32.EnumWindows(callback, 0)
    if not found:
        return False
    user32.ShowWindow(found[0], 9)  # SW_RESTORE
    user32.SetForegroundWindow(found[0])
    return True


class _BoardServer:
    """Owns a uvicorn server running the project's existing Starlette app in a thread."""

    def __init__(self, port: int) -> None:
        self.port = port
        self.server = None
        self.thread: threading.Thread | None = None
        self.owned = False

    def start(self) -> None:
        if _api_up(self.port):
            _log(f"existing board API on 127.0.0.1:{self.port}; using it (not owned)")
            return
        if _port_open(self.port):
            raise RuntimeError(f"port {self.port} is in use by something that is not the board API")
        # Import after _configure_paths(): stream builds its adb command from PATH.
        import uvicorn
        from . import view

        config = uvicorn.Config(view.app, host="127.0.0.1", port=self.port,
                                log_level="warning", access_log=False)
        self.server = uvicorn.Server(config)
        self.thread = threading.Thread(target=self.server.run, name="fgo-windows-board", daemon=True)
        self.thread.start()
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            if _api_up(self.port):
                self.owned = True
                _log(f"board API up on http://127.0.0.1:{self.port}")
                return
            if self.thread and not self.thread.is_alive():
                break
            time.sleep(0.25)
        raise RuntimeError("board API did not become ready within 30 seconds")

    def stop(self) -> None:
        if not self.owned or self.server is None:
            return
        self.server.should_exit = True
        if self.thread is not None:
            self.thread.join(timeout=15)
        _log("board API stopped")
        self.owned = False


def main(port: int = DEFAULT_PORT) -> int:
    global _LOGFILE
    _restart_event.clear()
    if os.name != "nt":
        raise SystemExit("desktop-win is a Windows-only entry; use the original Linux desktop entry on Linux")
    if sys.stdout is None or sys.stderr is None:  # pythonw
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        _LOGFILE = open(LOG_DIR / f"desktop-{datetime.now().strftime('%Y%m%d-%H%M%S')}.log",
                        "a", encoding="utf-8")
    else:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        _LOGFILE = open(LOG_DIR / f"desktop-{datetime.now().strftime('%Y%m%d-%H%M%S')}.log",
                        "a", encoding="utf-8")
    _log(f"fgo-agent v{APP_VERSION}")

    # Single-instance: repeated double-clicks must not spawn extra Edge windows (friends saw
    # a cascade of 迦勒底终端 windows).  If our board API is already running, just focus it.
    if _api_up(port):
        _log("existing fgo-agent desktop is already running; focusing its window")
        if not _focus_existing_desktop_window():
            _log("existing board API has no visible 迦勒底终端 window to focus")
        return 0

    _configure_paths()
    edge = _find_edge()
    if edge is None:
        _log("Microsoft Edge not found; install Edge or set FGO_WINDOWS_BROWSER")
        return 2

    board = _BoardServer(port)
    try:
        board.start()
        profile = PROJECT / ".tmp" / "fgo_windows_desktop_edge_profile"
        profile.mkdir(parents=True, exist_ok=True)
        # Edge can restore crash-session windows; those stack up as copies of the board.
        # We only ever want one app window, so clear saved session tabs before opening it.
        sessions = profile / "Default" / "Sessions"
        if sessions.exists():
            try:
                shutil.rmtree(sessions)
                _log("cleared Edge session-restore files")
            except OSError as exc:
                _log(f"could not clear Edge sessions: {type(exc).__name__}: {exc}")
        crash_dir = profile / "Crashpad" / "reports"
        existing_dumps = {p.name for p in crash_dir.glob("*.dmp")} if crash_dir.is_dir() else set()
        use_sandbox = os.environ.get("FGO_EDGE_USE_SANDBOX", "").strip().lower() in ("1", "true", "yes")
        args = [
            str(edge),
            f"--app=http://127.0.0.1:{port}/board",
            f"--user-data-dir={profile}",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-background-mode",
            "--window-size=1500,950",
            "--disable-gpu",
            "--disable-session-crashed-bubble",
            "--hide-crash-restore-bubble",
        ]
        if not use_sandbox:
            # Edge's renderer crashes on some Windows hosts when --user-data-dir sits outside
            # %LOCALAPPDATA% without AppContainer ACL; this private --app window only loads the
            # local 127.0.0.1 board. Set FGO_EDGE_USE_SANDBOX=1 to test sandboxed launch.
            args.append("--no-sandbox")
        if os.environ.get("FGO_EDGE_DEBUG_PORT"):
            args.extend([f"--remote-debugging-port={os.environ['FGO_EDGE_DEBUG_PORT']}",
                         "--remote-allow-origins=*"])
        _log(f"opening Edge app window: {args[1]} (sandbox={'on' if use_sandbox else 'off'})")
        window = subprocess.Popen(args, cwd=str(PROJECT))
        _log(f"Edge pid {window.pid}; waiting for the window to close")
        crash_warned = False
        while window.poll() is None:
            if not crash_warned and crash_dir.is_dir():
                new_dumps = sorted({p.name for p in crash_dir.glob("*.dmp")} - existing_dumps)
                if new_dumps:
                    crash_warned = True
                    _log(f"WARNING: Edge renderer Crashpad dump detected ({', '.join(new_dumps)}); "
                         "if the board is blank, check Edge sandbox / profile permissions.")
            if _restart_event.wait(0.25):
                _log("account switch requested; closing window for restart")
                try:
                    window.terminate()
                    window.wait(timeout=5)
                except Exception:
                    pass
                break
        rc = window.returncode
        _log(f"Edge window closed (exit_code={rc})")
    except KeyboardInterrupt:
        _log("interrupted")
    except Exception as exc:  # surface the reason in the log/console and exit non-zero
        _log(f"ERROR: {type(exc).__name__}: {exc}")
        _log(traceback.format_exc())
        return 1
    finally:
        board.stop()
        if _LOGFILE is not None:
            _LOGFILE.close()
            _LOGFILE = None
    if _restart_event.is_set():
        try:
            time.sleep(1.0)  # let the board socket close fully before the new process probes it
            if getattr(sys, "frozen", False):
                command = [sys.executable]
            else:
                command = list(getattr(sys, "orig_argv", []) or [])
                if not command:
                    command = [sys.executable, *sys.argv]
            subprocess.Popen(command, cwd=str(PROJECT), env=os.environ.copy(),
                             creationflags=(subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0))
            _log("relaunched desktop for the switched account")
        except Exception:
            _log("relaunch failed: " + traceback.format_exc())
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(prog="fgo-agent desktop-win")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    args = parser.parse_args()
    raise SystemExit(main(args.port))
