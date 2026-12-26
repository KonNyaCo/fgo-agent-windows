"""P6 audit log: append-only JSONL of index actions (promote/demote/disable/quarantine/
archive/dedupe/rollback/cleanup)."""
from __future__ import annotations

import json
import threading
import time
from .runtime_profile import DATA as PROFILE_DATA

INDEX_DIR = PROFILE_DATA / "index"
FILE = INDEX_DIR / "audit.jsonl"
# Backward-compatible alias used by older tests/callers that monkeypatch AUDIT_FILE.
AUDIT_FILE = FILE
_DEFAULT_AUDIT_FILE = AUDIT_FILE
_lock = threading.Lock()


def _file_path():
    """Honor either the current ``FILE`` hook or the older ``AUDIT_FILE`` hook."""
    if AUDIT_FILE != _DEFAULT_AUDIT_FILE and AUDIT_FILE != FILE:
        return AUDIT_FILE
    return FILE


def now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime())


def log(kind: str, item_id: str, action: str, reason: str = "", *,
        from_tier: str | None = None, to_tier: str | None = None,
        revision: int | None = None, extra: dict | None = None) -> dict:
    entry = {"time": time.time(), "time_iso": now_iso(), "kind": kind, "id": str(item_id),
             "action": action, "reason": reason}
    if from_tier is not None or to_tier is not None:
        entry["from_tier"] = from_tier
        entry["to_tier"] = to_tier
    if revision is not None:
        entry["revision"] = revision
    if extra:
        entry.update(extra)
    with _lock:
        path = _file_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return entry


def read(limit: int = 100, kind: str | None = None, item_id: str | None = None) -> list[dict]:
    rows: list[dict] = []
    try:
        for line in _file_path().read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                e = json.loads(line)
            except json.JSONDecodeError:
                continue
            if kind and e.get("kind") != kind:
                continue
            if item_id and str(e.get("id")) != str(item_id):
                continue
            rows.append(e)
    except OSError:
        return []
    return rows[-max(0, int(limit)):] if limit else rows
