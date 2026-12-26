"""Windows stdio entry for the `fgo` MCP server used by the DSH headless queue runner.

Sets the same JDK/TEMP/MuMu-adb environment that the Windows bridge needs, then runs
``fgo-agent serve`` on stdio.  This is intentionally a small wrapper so DSH's mcp-client
entry only needs the venv Python + this script.
"""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

from fgo_agent import windows_desktop  # noqa: E402

windows_desktop._configure_paths()  # adds MuMu adb to PATH

jdk = ROOT / ".gradle-home" / "jdks" / "jdk-21.0.13.1+2"
if jdk.is_dir():
    os.environ.setdefault("JAVA_HOME", str(jdk))
    os.environ["PATH"] = str(jdk / "bin") + os.pathsep + os.environ.get("PATH", "")

tmp = ROOT / ".tmp"
tmp.mkdir(exist_ok=True)
os.environ["TEMP"] = str(tmp)
os.environ["TMP"] = str(tmp)
os.environ["FGO_SERIAL"] = os.environ.get("FGO_SERIAL", "127.0.0.1:16448")
os.environ.setdefault("JAVA_TOOL_OPTIONS", f"-Djava.io.tmpdir={tmp}")

from fgo_agent import main  # noqa: E402

sys.argv = ["fgo-agent", "serve"]
main()
