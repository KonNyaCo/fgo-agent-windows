"""Client for the Kotlin bridge (bridge/), which runs FGA's own battle modules over adb."""

import json
import os
import shutil
import subprocess
import threading
from pathlib import Path

from mcp.server.mcpserver.exceptions import ToolError

from . import runtime_profile

BINARY = (Path(__file__).resolve().parents[2] / "bridge" / "build" / "install" / "fga-bridge" / "bin"
          / ("fga-bridge.bat" if os.name == "nt" else "fga-bridge"))


class BridgeError(ToolError):
    """An expected failure: the MCP server passes its message on to the agent (other
    exceptions reach the agent as a bare "Error executing tool")."""


class Bridge:
    def __init__(self) -> None:
        if not BINARY.exists():
            raise BridgeError(f"bridge not built: run scripts/build-bridge.sh ({BINARY} missing)")
        server = runtime_profile.SERVER
        env = os.environ.copy()
        env["FGO_SERVER"] = server
        command = [str(BINARY)]
        if os.name == "nt":
            # Avoid the generated .bat: its -Dfga.assets path contains our Unicode workspace path,
            # and cmd.exe reads the .bat in the console code page (936), mangling the path when
            # Python is launched from a non-UTF-8 parent (e.g. the DSH GUI headless runner).
            java = shutil.which("java")
            if not java and os.environ.get("JAVA_HOME"):
                candidate = Path(os.environ["JAVA_HOME"]) / "bin" / "java.exe"
                if candidate.is_file():
                    java = str(candidate)
            if java:
                install = BINARY.parent.parent
                assets = Path(__file__).resolve().parents[2] / "vendor" / "FGA" / "app" / "src" / "main" / "assets"
                command = [
                    java,
                    f"-Dfga.assets={assets}",
                    f"-Dfgo.server={server}",
                    "-cp",
                    str(install / "lib" / "*"),
                    "fgo.bridge.MainKt",
                ]
        self._proc = subprocess.Popen(
            command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=None,
            text=True,
            bufsize=1,
            env=env,
            creationflags=(subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0),
        )
        self._lock = threading.Lock()
        self._read()  # {"ready": true}

    def _read(self) -> dict:
        line = self._proc.stdout.readline()
        if not line:
            raise BridgeError(f"bridge exited with code {self._proc.poll()}")
        return json.loads(line)

    def call(self, cmd: str, **args) -> dict:
        with self._lock:
            self._proc.stdin.write(json.dumps({"cmd": cmd, **args}) + "\n")
            self._proc.stdin.flush()
            reply = self._read()
        if not reply.pop("ok"):
            raise BridgeError(reply["error"])
        return reply

    def close(self) -> None:
        if self._proc.poll() is not None:
            return
        try:
            self.call("quit")
            self._proc.wait(timeout=5)
        except Exception:
            try:
                self._proc.terminate()
                self._proc.wait(timeout=3)
            except Exception:
                try:
                    self._proc.kill()
                except Exception:
                    pass
