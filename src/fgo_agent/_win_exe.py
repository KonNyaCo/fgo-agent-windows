"""Entry point for the packaged Windows exe (PyInstaller).

    fgo-agent.exe            -> desktop UI (uvicorn + Edge app window)
    fgo-agent.exe --worker   -> hidden queue runner in the same frozen executable
"""
from __future__ import annotations

import multiprocessing
import os
import sys


def main() -> int:
    multiprocessing.freeze_support()
    # PyInstaller windowed executables have no stdout/stderr.  Uvicorn's logging formatter
    # calls isatty() on these streams while configuring logging, so give it safe objects.
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = sys.stdout
    if "--worker" in sys.argv[1:]:
        from .windows_runner import main as worker_main
        worker_main()
        return 0
    if "--sync-worker" in sys.argv[1:]:
        from .windows_sync import worker_main as sync_worker_main
        sync_worker_main()
        return 0
    from .windows_desktop import main as desktop_main
    return int(desktop_main() or 0)


if __name__ == "__main__":
    raise SystemExit(main())
