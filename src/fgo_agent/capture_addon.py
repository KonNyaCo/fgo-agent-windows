"""mitmproxy addon for CN/Bilibili FGO: save the account-wide login response.

Same detection as scripts/capture_login_cn.py, but the output directory is passed by
the packaged sync worker via FGO_CAPTURE_DIR (the exe's writable data directory).
"""
import base64
import json
import os
import time
from pathlib import Path
from urllib.parse import unquote_to_bytes

from mitmproxy import http

OUT = Path(os.environ.get("FGO_CAPTURE_DIR") or (Path(__file__).resolve().parents[1] / "data" / "capture"))
DIAG = OUT / "cn_requests.log"


def response(flow: http.HTTPFlow) -> None:
    host = flow.request.pretty_host
    path = flow.request.path.split("?")[0]
    try:
        OUT.mkdir(parents=True, exist_ok=True)
        with DIAG.open("a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%H:%M:%S')} {flow.request.method} {host}{path} -> {flow.response.status_code}\n")
    except OSError:
        pass
    if "bili-fate" not in host.lower() or flow.response.status_code != 200:
        return
    raw = flow.response.content or b""
    if any(name in path.lower() for name in ("login.php", "logintomembercenter.php", "ac.php")):
        try:
            stamp = time.strftime("%Y%m%d-%H%M%S")
            probe = OUT / f"probe-{stamp}-{path.rsplit('/', 1)[-1]}.bin"
            probe.write_bytes(raw)
            print(f"CN probe saved {len(raw)} bytes: {host}{path} -> {probe.name}", flush=True)
        except OSError:
            pass
    doc = raw
    if raw[:1] not in (b"{", b"["):
        # Sometimes the base64 body is URL-encoded (e.g. its trailing '=' is %3D).
        wire = unquote_to_bytes(raw) if b"%" in raw else raw
        try:
            decoded = base64.b64decode(wire)
            if decoded.lstrip()[:1] in (b"{", b"["):
                doc = decoded
        except Exception:
            pass
    if b'"userGame"' not in doc and b'"userSvt"' not in doc:
        return
    try:
        parsed = json.loads(doc)
        replaced = parsed.get("cache", {}).get("replaced")
    except (ValueError, AttributeError):
        return
    if not isinstance(replaced, dict) or not (replaced.get("userSvt") or replaced.get("userGame")):
        return
    OUT.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    path_out = OUT / f"login-top-{stamp}.json"
    path_out.write_bytes(doc)
    print(f"CN account data saved ({len(doc)} bytes): {host}{path} -> {path_out}", flush=True)
