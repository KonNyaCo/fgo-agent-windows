# -*- mode: python ; coding: utf-8 -*-
# PyInstaller onedir build for the Windows desktop app + standalone queue worker.
from pathlib import Path
import sys

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = Path(SPECPATH).resolve()
sys.path.insert(0, str(ROOT / "src"))

# Imported dynamically from inside functions, so enumerate the package modules explicitly.
hiddenimports = [name for name in collect_submodules("fgo_agent")
                 if not name.startswith("fgo_agent.desktop")]
hiddenimports += collect_submodules("mcp")
hiddenimports += collect_submodules("uvicorn")
hiddenimports += collect_submodules("mitmproxy")
hiddenimports += ["sqlite3", "ssl", "certifi"]

datas = collect_data_files("fgo_agent", include_py_files=False)
datas += collect_data_files("mcp")
datas += collect_data_files("mitmproxy", include_py_files=False)

a = Analysis(
    [str(ROOT / "windows_exe_entry.py")],
    pathex=[str(ROOT / "src")],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["PySide6", "PyQt5", "PyQt6", "tkinter"],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="fgo-agent",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="fgo-agent")
