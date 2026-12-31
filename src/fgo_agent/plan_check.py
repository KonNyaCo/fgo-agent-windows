"""Device-free checks using the same Kotlin parser and policy as fixed_turn."""
from functools import lru_cache
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import zipfile

from . import runtime_profile


class PlanError(ValueError):
    pass


def check_commands(commands: list[str]) -> dict[str, tuple[int, ...]]:
    """Validate a batch in one JVM. An empty tuple denotes an invalid command."""
    lib = runtime_profile.PROJECT / "bridge/build/install/fga-bridge/lib"
    jar = lib / "fga-bridge.jar"
    bundled = runtime_profile.PROJECT / ".gradle-home/jdks/jdk-21.0.13.1+2/bin/java.exe"
    java = str(bundled) if bundled.exists() else shutil.which("java")
    if not java and os.environ.get("JAVA_HOME"):
        java = str(Path(os.environ["JAVA_HOME"]) / "bin" / ("java.exe" if os.name == "nt" else "java"))
    if not java:
        raise PlanError("未找到 Java，无法校验 FGA 命令")
    valid = tuple(dict.fromkeys(c for c in commands if isinstance(c, str) and 0 < len(c) <= 2048
                                and c.isascii() and c.isprintable()))
    if not valid:
        return {}
    try:
        return dict(zip(valid, _parse(java, jar, jar.stat().st_mtime_ns, valid), strict=True))
    except (OSError, KeyError, ValueError, zipfile.BadZipFile, subprocess.SubprocessError) as exc:
        raise PlanError("FGA 离线校验不可用，请检查桥接包和 Java 版本") from exc


@lru_cache(maxsize=128)
def _parse(java, jar, modified, commands):
    # Legacy MainKt ignores --validate and starts an ADB session. Refuse old jars.
    with zipfile.ZipFile(jar) as z:
        z.getinfo("fgo/bridge/FixedPlanKt.class")
    p = subprocess.run(
        [java, "-cp", str(jar.parent / "*"), "fgo.bridge.MainKt", "--validate"],
        input="\n".join(commands) + "\n", encoding="utf-8", capture_output=True,
        timeout=15, check=True, creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
    return tuple(tuple(row["turns"]) if row.get("ok") else ()
                 for row in map(json.loads, p.stdout.splitlines()))


def validate(command: str, *, shape=None, hp=None, waves=None) -> tuple[int, ...]:
    turns = check_commands([command]).get(command) if isinstance(command, str) else None
    if not turns:
        raise PlanError("FGA 命令无效，含空回合、令咒或非脚本内容")
    if shape and shape != "*":
        if not re.fullmatch(r"[1-9]\d*(?:-[1-9]\d*)*", str(shape)):
            raise PlanError("波次格式不正确")
        waves = len(str(shape).split("-"))
    if waves is not None and len(turns) != waves:
        raise PlanError(f"脚本有 {len(turns)} 波，关卡记录为 {waves} 波")
    if hp and (len(hp) != len(turns) or any(type(v) is not int or v <= 0 for v in hp)):
        raise PlanError("血量记录和波次不一致")
    return turns


def issue(command, **kwargs):
    try:
        validate(command, **kwargs)
    except PlanError as exc:
        return str(exc)
    return None
