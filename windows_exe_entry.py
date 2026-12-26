"""Top-level PyInstaller entry point for fgo-agent.exe."""
from fgo_agent._win_exe import main

if __name__ == "__main__":
    raise SystemExit(main())
