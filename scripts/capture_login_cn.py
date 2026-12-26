"""mitmproxy addon for CN/Bilibili FGO: save the account-wide login response.

JP capture_login.py filters host "fate-go" and path "/login/top".  CN/BGO traffic is
on *.bili-fate.bilibiligame.net and account responses may be base64-wrapped.  This
addon logs every request path (no bodies) and saves a response only when it is actual
account data: after optional base64 decoding its JSON contains "userGame"/"userSvt".
It never saves SDK OAuth tokens (B站 login ...), member.php config, etc.
"""
import base64
import time
from pathlib import Path

from mitmproxy import http

OUT = Path(__file__).resolve().parents[1] / "data" / "capture"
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
    # Temporary probes for the CN account endpoints (login.php / logintomembercenter.php / ac.php).
    if any(name in path.lower() for name in ("login.php", "logintomembercenter.php", "ac.php")):
        try:
            stamp = time.strftime("%Y%m%d-%H%M%S")
            probe = OUT / f"probe-{stamp}-{path.rsplit('/', 1)[-1]}.bin"
            probe.write_bytes(raw)
            print(f"CN probe saved {len(raw)} bytes: {host}{path} -> {probe.name}")
        except OSError:
            pass
    doc = raw
    if raw[:1] not in (b"{", b"["):
        try:
            decoded = base64.b64decode(raw)
            if decoded.lstrip()[:1] in (b"{", b"["):
                doc = decoded
        except Exception:
            pass
    if b'"userGame"' not in doc and b'"userSvt"' not in doc:
        return
    OUT.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    path_out = OUT / f"login-top-{stamp}.json"
    path_out.write_bytes(doc)
    print(f"CN account data saved ({len(doc)} bytes): {host}{path} -> {path_out}")
