"""Fetch only the FGA sources/assets needed by bridge/build.gradle.kts.

The full upstream archive is dominated by docs/reference-images (over 100 MB).
The bridge only compiles libautomata/src, scripts/src and reads app assets.
Every file is checked against the git blob SHA from the pinned GitHub tree.
"""
from __future__ import annotations

import concurrent.futures
import hashlib
import json
import ssl
import time
import urllib.request
import urllib.parse
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SHA = "e138a15273dee9cac342833ee2d8aee93d8ae700"  # snek-git/fgo-agent vendor/FGA submodule pin
TREE = ROOT / "vendor" / "FGA_TREE.json"
DEST = ROOT / "vendor" / "FGA"
RAW = f"https://raw.githubusercontent.com/Fate-Grand-Automata/FGA/{SHA}/"
PREFIXES = ("libautomata/src/", "scripts/src/", "app/src/main/assets/")


def blob_sha(data: bytes) -> str:
    return hashlib.sha1(b"blob " + str(len(data)).encode() + b"\0" + data).hexdigest()


def fetch_one(item: tuple[str, str, int], ctx) -> tuple[str, int]:
    path, expected, size = item
    url = RAW + path
    out = DEST / path
    if out.exists() and blob_sha(out.read_bytes()) == expected:
        return path, 0
    last = None
    for attempt in range(5):
        try:
            req = urllib.request.Request(
                url.replace(path, urllib.parse.quote(path, safe="/")),
                headers={"User-Agent": "dsh-fgo-agent-port"},
            )
            data = urllib.request.urlopen(req, context=ctx, timeout=60).read()
            if len(data) != size:
                raise IOError(f"size {len(data)} != {size}")
            if blob_sha(data) != expected:
                raise IOError("git blob sha mismatch")
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(data)
            return path, len(data)
        except Exception as e:
            last = e
            time.sleep(1 + attempt)
    raise RuntimeError(f"{path}: {last}")


def main() -> None:
    tree = json.loads(TREE.read_text(encoding="utf-8"))
    files = [
        (x["path"], x["sha"], x.get("size", 0))
        for x in tree["tree"]
        if x["type"] == "blob" and x["path"].startswith(PREFIXES)
    ]
    print(f"subset: {len(files)} files, {sum(s for _, _, s in files)/1048576:.2f} MB", flush=True)
    ctx = ssl._create_unverified_context()
    fetched = 0
    total = 0
    errors = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
        futures = {ex.submit(fetch_one, x, ctx): x[0] for x in files}
        for done, fut in enumerate(concurrent.futures.as_completed(futures), 1):
            try:
                path, n = fut.result()
                fetched += 1
                total += n
                if n or done % 50 == 0:
                    print(f"{done}/{len(files)} {path} ({n} bytes)", flush=True)
            except Exception as e:
                errors.append(str(e))
                print("ERR", repr(e), flush=True)
    print(f"done files={fetched} downloaded_bytes={total} errors={len(errors)}", flush=True)
    if errors:
        raise SystemExit(1)
    (ROOT / "vendor" / "FGA_COMMIT.json").write_text(json.dumps({
        "repo": "https://github.com/Fate-Grand-Automata/FGA",
        "commit": SHA,
        "scope": "libautomata/src, scripts/src, app/src/main/assets",
        "files": len(files),
        "byte_verification": "git blob SHA matches pinned tree for every file",
    }, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
