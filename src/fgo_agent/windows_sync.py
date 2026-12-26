"""Real CN account capture for the Windows desktop app.

Triggered by the board's 同步 button (POST /api/sync): root the emulator, install a
per-install mitmproxy CA into the Android 14+ Conscrypt trust store via a tmpfs + zygote
mount-namespace bind mount, run mitmproxy on localhost, route the emulator through
adb reverse, restart FGO and wait for the ac.php account response, then import it.
Everything runs from within fgo-agent (button -> API -> this module); no manual shell.
"""
from __future__ import annotations
from .runtime_profile import DATA as PROFILE_DATA

import asyncio
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from . import runtime_profile

PROJECT = Path(__file__).resolve().parents[2]
CAPTURE_DIR = PROFILE_DATA / "capture"
MITM_CONF = PROJECT / ".tmp" / "mitm-conf"
STATE_FILE = PROFILE_DATA / "windows_sync_state.json"
LOG_FILE = PROJECT / "evidence" / "windows_sync.log"
PORT = 18080
FGO_PACKAGE = runtime_profile.package()
FGO_ACTIVITY = runtime_profile.activity()

_lock = threading.Lock()


def _log(message: str) -> None:
    try:
        LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        with LOG_FILE.open("a", encoding="utf-8") as f:
            f.write(f"[{time.strftime('%H:%M:%S')}] {message}\n")
    except OSError:
        pass


def _state(phase: str, message: str) -> None:
    try:
        STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
        STATE_FILE.write_text(
            __import__("json").dumps({"phase": phase, "message": message, "time": time.time()},
                                    ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass


def is_running() -> bool:
    return _lock.locked()


def _run(cmd: list[str], timeout: float = 30, input_text: str | None = None):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=timeout, input=input_text,
                              creationflags=(subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0))
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError(f"命令失败 {cmd[:2]}: {exc}") from exc


def _adb(adb: str, serial: str, args: list[str], timeout: float = 30, input_text: str | None = None):
    return _run([adb, "-s", serial, *args], timeout=timeout, input_text=input_text)


def _check(result, what: str) -> None:
    if result.returncode != 0:
        raise RuntimeError(f"{what}失败: {(result.stderr or result.stdout or '').strip()[:600]}")


def _ensure_ca() -> Path:
    """Generate the per-install mitmproxy CA (never shipped/shared)."""
    conf = MITM_CONF
    conf.mkdir(parents=True, exist_ok=True)
    cert = conf / "mitmproxy-ca-cert.pem"
    if not cert.is_file():
        from mitmproxy.certs import CertStore
        _log("creating per-install mitmproxy CA")
        CertStore.from_store(path=conf, basename="mitmproxy", key_size=2048)
    if not cert.is_file():
        raise RuntimeError("mitmproxy CA 证书生成失败")
    return cert


def _cert_filename(cert_path: Path) -> str:
    from cryptography import x509
    from mitmproxy.utils.magisk import subject_hash_old
    ca = x509.load_pem_x509_certificate(cert_path.read_bytes())
    return subject_hash_old(ca).zfill(8) + ".0"


_NUMERIC = re.compile(r"-?(?:0|[1-9][0-9]*)\Z")
# Text fields whose values may legitimately look like pure digits (e.g. a master named "123456").
_KEEP_STRING_KEYS = frozenset({"name", "message", "friendCode", "userName", "comment", "deckName"})


def normalise_capture(path: Path) -> None:
    """The server returns most numbers as JSON strings (svtId:"100100" ...).

    The rest of fgo-agent expects ints (the earlier verified capture was normalised too).
    Recursively convert numeric strings in cache.replaced (keep leading-zero strings and
    known free-text keys).
    """
    doc = json.loads(path.read_text(encoding="utf-8"))
    replaced = doc.get("cache", {}).get("replaced")
    if not isinstance(replaced, dict):
        raise RuntimeError("抓包JSON缺少 cache.replaced")

    def conv(value, key: str | None = None):
        if isinstance(value, dict):
            return {k: conv(v, k) for k, v in value.items()}
        if isinstance(value, list):
            return [conv(v, key) for v in value]
        if isinstance(value, str) and key not in _KEEP_STRING_KEYS and _NUMERIC.match(value):
            return int(value)
        return value

    doc["cache"]["replaced"] = conv(replaced)
    path.write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


INJECT_SCRIPT = r"""
set -e
CERT_PATH="__CERT_PATH__"
CERT_FILENAME="__CERT_FILENAME__"
HAS_APEX=0
if [ -d /apex/com.android.conscrypt/cacerts ]; then HAS_APEX=1; fi
rm -rf /data/local/tmp/tmp-ca-copy
mkdir -p -m 700 /data/local/tmp/tmp-ca-copy
if [ "$HAS_APEX" = "1" ]; then
  cp /apex/com.android.conscrypt/cacerts/* /data/local/tmp/tmp-ca-copy/
else
  cp /system/etc/security/cacerts/* /data/local/tmp/tmp-ca-copy/
fi
mount -t tmpfs tmpfs /system/etc/security/cacerts
mv /data/local/tmp/tmp-ca-copy/* /system/etc/security/cacerts/
cp "$CERT_PATH" "/system/etc/security/cacerts/$CERT_FILENAME"
chown root:root /system/etc/security/cacerts/*
chmod 644 /system/etc/security/cacerts/*
chcon u:object_r:system_file:s0 /system/etc/security/cacerts/* 2>/dev/null || true
# Android < 14: the system CA directory is the live store; the tmpfs mount is enough.
# No nsenter exists on many older emulators (e.g. LDPlayer 9 = Android 9).
if [ "$HAS_APEX" = "0" ]; then
  echo "CA_INJECTED_LEGACY $CERT_FILENAME"
  exit 0
fi
# Android 14+: also bind into zygote's mount namespace so new apps inherit the certs.
NSENTER=""
if command -v nsenter >/dev/null 2>&1; then
  NSENTER="nsenter"
elif toybox 2>/dev/null | grep -qw nsenter; then
  NSENTER="toybox nsenter"
fi
if [ -z "$NSENTER" ]; then
  echo "CA_INJECT_ERROR: Android14+ needs nsenter but this emulator does not provide it" >&2
  exit 2
fi
for Z_PID in $(pidof zygote) $(pidof zygote64); do
  if [ -n "$Z_PID" ]; then
    $NSENTER --mount=/proc/$Z_PID/ns/mnt -- /bin/mount --bind /system/etc/security/cacerts /apex/com.android.conscrypt/cacerts
  fi
done
echo "CA_INJECTED $CERT_FILENAME"
"""


def _worker_command() -> list[str]:
    if getattr(sys, "frozen", False):
        return [sys.executable, "--sync-worker"]
    return [sys.executable, "-m", "fgo_agent._win_exe", "--sync-worker"]


def _start_proxy(env_extra: dict[str, str]) -> subprocess.Popen:
    LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    h = LOG_FILE.open("a", encoding="utf-8")
    env = os.environ.copy()
    env.update(env_extra)
    env["FGO_SYNC_PORT"] = str(PORT)
    env["FGO_SYNC_CONFDIR"] = str(MITM_CONF)
    env["FGO_CAPTURE_DIR"] = str(CAPTURE_DIR)
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    proc = subprocess.Popen(_worker_command(), cwd=str(PROJECT), env=env, stdout=h, stderr=subprocess.STDOUT,
                            creationflags=flags)
    h.close()
    deadline = time.time() + 35
    while time.time() < deadline:
        if proc.poll() is not None:
            raise RuntimeError("mitmproxy 同步子进程提前退出，查看 evidence/windows_sync.log")
        try:
            with socket.create_connection(("127.0.0.1", PORT), timeout=0.3):
                return proc
        except OSError:
            time.sleep(0.3)
    proc.terminate()
    raise RuntimeError("mitmproxy 同步子进程没在35秒内监听本地端口")


def _stop_proxy(proc: subprocess.Popen | None) -> None:
    if proc is None:
        return
    try:
        proc.terminate()
        proc.wait(timeout=5)
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass


def worker_main() -> None:
    """mitmproxy subprocess mode (`fgo-agent.exe --sync-worker`)."""
    port = int(os.environ.get("FGO_SYNC_PORT", str(PORT)))
    confdir = os.environ.get("FGO_SYNC_CONFDIR", str(MITM_CONF))
    from mitmproxy.options import Options
    from mitmproxy.tools.dump import DumpMaster
    from . import capture_addon

    async def serve() -> None:
        opts = Options(listen_host="127.0.0.1", listen_port=port, confdir=confdir)
        master = DumpMaster(opts, with_termlog=False, with_dumper=False)
        master.addons.add(capture_addon)
        await master.run()

    asyncio.run(serve())


def run_sync() -> dict:
    """Blocking capture flow.  Called in a worker thread from POST /api/sync."""
    if runtime_profile.SERVER == "jp":
        raise RuntimeError("日服 profile（FGO_SERVER=jp）不做账号抓包同步；请直接通过屏幕与笔记建档")
    if not _lock.acquire(blocking=False):
        raise RuntimeError("已有同步抓包在运行，请稍候")
    proc = None
    adb = None
    serial = ""
    old_proxy = ""
    proxy_set = False
    try:
        _state("starting", "检查ADB设备")
        from . import windows_desktop
        windows_desktop._configure_paths()
        adb_dir = windows_desktop._find_adb_dir()
        if adb_dir is None:
            raise RuntimeError("没有找到adb（请在设置页做模拟器ADB诊断）")
        adb = str(adb_dir / "adb.exe")
        serial = os.environ.get("FGO_SERIAL") or ""
        if not serial:
            raise RuntimeError("没有识别到模拟器，请先在模拟器里启动FGO，再点同步")
        _log(f"sync start serial={serial} adb={adb}")
        _state("root", "获取模拟器 ADB root 权限")
        r = _adb(adb, serial, ["root"], 15)
        _log("adb root: " + (r.stdout + r.stderr).strip()[:500])
        time.sleep(0.8)
        _adb(adb, serial, ["wait-for-device"], 15)
        who = _adb(adb, serial, ["shell", "id"], 10).stdout
        if "uid=0" not in who:
            raise RuntimeError("ADB 没有 root 权限：请在模拟器设置中开启 root（雷电：设置→其他设置→root权限），重启模拟器后再试")
        if _adb(adb, serial, ["shell", "pm", "path", FGO_PACKAGE], 15).returncode != 0:
            raise RuntimeError(f"模拟器里没找到 {FGO_PACKAGE}（FGO国服）")
        _adb(adb, serial, ["shell", "am", "force-stop", FGO_PACKAGE], 15)

        cert = _ensure_ca()
        fname = _cert_filename(cert)
        remote = f"/data/local/tmp/{fname}"
        _state("inject_ca", "安装抓包CA到Android系统信任库")
        _check(_adb(adb, serial, ["push", str(cert), remote], 20), "push CA")
        script = INJECT_SCRIPT.replace("__CERT_PATH__", remote).replace("__CERT_FILENAME__", fname)
        r = _adb(adb, serial, ["shell"], 60, input_text=script)
        _log("inject: " + (r.stdout + r.stderr).strip()[:1000])
        if r.returncode != 0 or "CA_INJECTED" not in r.stdout:
            raise RuntimeError("CA注入失败: " + (r.stderr or r.stdout or "").strip()[:500])

        _state("proxy", "启动本机 mitmproxy 并配置模拟器代理")
        proc = _start_proxy({})
        old_proxy = _adb(adb, serial, ["shell", "settings", "get", "global", "http_proxy"], 10).stdout.strip()
        _adb(adb, serial, ["reverse", f"tcp:{PORT}", f"tcp:{PORT}"], 15)
        _check(_adb(adb, serial, ["shell", "settings", "put", "global", "http_proxy", f"127.0.0.1:{PORT}"], 15),
               "set http_proxy")
        proxy_set = True
        before = {p.name for p in CAPTURE_DIR.glob("login-top-*.json")}

        _state("waiting", "重启FGO，等待登录抓包（可能需要1-2分钟）")
        if FGO_ACTIVITY:
            _adb(adb, serial, ["shell", "am", "start", "-n", FGO_ACTIVITY], 20)
        else:
            _adb(adb, serial, ["shell", "monkey", "-p", FGO_PACKAGE, "-c", "android.intent.category.LAUNCHER", "1"], 20)
        # Resolve actual screen size so the title tap scales on both 1280x720 and 1920x1080.
        tap_x, tap_y = 660, 845
        try:
            wm = _adb(adb, serial, ["shell", "wm", "size"], 6).stdout
            m = re.search(r"(\d+)x(\d+)", wm)
            if m:
                a, b = int(m.group(1)), int(m.group(2))
                sw, sh = max(a, b), min(a, b)
                tap_x, tap_y = round(sw * 0.344), round(sh * 0.782)
        except Exception:
            pass
        end = time.time() + 170
        captured = None
        while time.time() < end:
            files = sorted(p for p in CAPTURE_DIR.glob("login-top-*.json") if p.name not in before)
            if files:
                captured = files[-1]
                break
            if proc.poll() is not None:
                raise RuntimeError("mitmproxy 同步子进程退出了，查看 evidence/windows_sync.log")
            _adb(adb, serial, ["shell", "input", "tap", str(tap_x), str(tap_y)], 8)
            time.sleep(2.5)
        if captured is None:
            raise RuntimeError("170秒内没抓到登录响应；请确认模拟器里FGO已登录/点击到标题继续，查看 evidence/windows_sync.log 与 data/capture/cn_requests.log")

        _state("importing", "已抓到账号数据，导入从者/礼装")
        normalise_capture(captured)
        from .account import import_capture
        summary = import_capture(captured)
        _log("import: " + summary)
        if " 0 servants" in summary:
            raise RuntimeError("抓包已保存但解析到0名从者（字段格式异常）：" + captured.name)
        _state("done", summary)
        return {"capture": captured.name, "summary": summary}
    except Exception as exc:
        _state("failed", f"{type(exc).__name__}: {exc}")
        _log("ERROR " + f"{type(exc).__name__}: {exc}")
        raise
    finally:
        try:
            if adb and serial and proxy_set:
                _adb(adb, serial, ["shell", "settings", "put", "global", "http_proxy",
                                   old_proxy if old_proxy and old_proxy not in ("null", ":0") else ":0"], 10)
        except Exception:
            pass
        try:
            if adb and serial:
                _adb(adb, serial, ["reverse", "--remove", f"tcp:{PORT}"], 10)
        except Exception:
            pass
        _stop_proxy(proc)
        if _lock.locked():
            try:
                _lock.release()
            except RuntimeError:
                pass
