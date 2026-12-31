"""Long-lived local event index (数据在 data/index/events.json + data/index/events/*.jpg).

Rules:
- An event is keyed by its normalized title. Re-runs (复刻) update the same record and never
  reset first_seen/quests/notes.
- Nothing is removed automatically when an event is absent from a scan; only the user's
  manual delete (DELETE /api/index/events/{id}) removes it.
- The screenshot is stored for display in the 活动 page (cover = first screenshot, latest =
  newest screenshot).
"""
from __future__ import annotations
from .runtime_profile import DATA as PROFILE_DATA

import hashlib
import json
import os
import re
import threading
import time
import unicodedata
from pathlib import Path

from . import index_audit, index_health, index_revisions

PROJECT = Path(__file__).resolve().parents[2]
INDEX_DIR = PROFILE_DATA / "index"
EVENTS_FILE = INDEX_DIR / "events.json"
EVENT_IMAGE_DIR = INDEX_DIR / "events"
_lock = threading.Lock()


def _now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


def _norm_title(title: str) -> str:
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(title))).casefold()


def event_id_for(title: str) -> str:
    return "evt-" + hashlib.sha1(_norm_title(title).encode("utf-8")).hexdigest()[:12]


def _load() -> dict:
    try:
        data = json.loads(EVENTS_FILE.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("events"), list):
            return data
    except (OSError, json.JSONDecodeError):
        pass
    return {"version": 1, "events": []}


def _save(data: dict) -> None:
    INDEX_DIR.mkdir(parents=True, exist_ok=True)
    tmp = EVENTS_FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, EVENTS_FILE)


def list_events(include_stale: bool = False, now: float | None = None,
                include_archived: bool = False) -> list[dict]:
    """Events annotated for expiry; stale events are skipped unless include_stale."""
    with _lock:
        evs = _load()["events"]
    out = []
    for e in evs:
        ev = index_health.evaluate(e, now=now, use_valid_until=True)
        if ev.get("archived") and not include_archived:
            continue
        if ev["stale"] and not include_stale:
            continue
        out.append(ev)
    return sorted(out, key=lambda e: e.get("last_seen") or "", reverse=True)


def get_event(eid: str) -> dict | None:
    return next((e for e in list_events(include_stale=True, include_archived=True)
                 if e.get("id") == eid), None)


def _image_name(eid: str, suffix: str) -> str:
    return f"events/{eid}-{suffix}.jpg"


def _store_image(eid: str, suffix: str, screenshot: bytes) -> str:
    EVENT_IMAGE_DIR.mkdir(parents=True, exist_ok=True)
    rel = _image_name(eid, suffix)
    (INDEX_DIR / rel).write_bytes(screenshot)
    return rel


def upsert_event(title: str, main_count: int | None = None, free_count: int | None = None,
                 quests: list[str] | None = None, notes: str | None = None,
                 screenshot: bytes | None = None, valid_until: str | None = None) -> dict:
    """Create/update by normalized title. Existing key -> rerun: preserve history/counters."""
    title = str(title or "").strip()
    if not title:
        raise ValueError("event title is required")
    eid = event_id_for(title)
    now = _now_iso()
    with _lock:
        doc = _load()
        ev = next((x for x in doc["events"] if x.get("id") == eid), None)
        if ev is None:
            ev = {
                "id": eid,
                "title": title,
                "title_norm": _norm_title(title),
                "first_seen": now,
                "last_seen": now,
                "seen_count": 0,
                "main_count": 0,
                "free_count": 0,
                "quests": [],
                "notes": "",
                "cover_image": None,
                "latest_image": None,
            }
            doc["events"].append(ev)
        ev["last_seen"] = now
        ev["last_verified_at"] = now
        ev["stale"] = False
        ev["invalidated_reason"] = None
        ev["archived"] = False
        ev["archived_at"] = None
        ev["archive_reason"] = None
        # A re-verification without a newly observed end date returns the
        # record to the normal last_verified_at + TTL policy.  Keeping an old
        # expired valid_until would make the refresh ineffective.
        ev["valid_until"] = str(valid_until).strip() if valid_until is not None else None
        ev["seen_count"] = int(ev.get("seen_count") or 0) + 1
        if main_count is not None:
            ev["main_count"] = max(0, int(main_count))
        if free_count is not None:
            ev["free_count"] = max(0, int(free_count))
        if notes is not None:
            ev["notes"] = str(notes)
        if screenshot:
            if not ev.get("cover_image"):
                ev["cover_image"] = _store_image(eid, "cover", screenshot)
            ev["latest_image"] = _store_image(eid, "latest", screenshot)
        old_names = {_norm_title(q.get("name", "")) for q in ev.get("quests", []) if isinstance(q, dict)}
        for name in quests or []:
            name = str(name).strip()
            if not name or _norm_title(name) in old_names:
                continue
            ev.setdefault("quests", []).append(
                {"name": name, "kind": "unknown", "ap": 0, "status": "unexplored", "notes": ""})
            old_names.add(_norm_title(name))
        ev["revision"] = int(ev.get("revision") or 0) + 1
        _save(doc)
        index_revisions.snapshot(INDEX_DIR, "events", ev, "upsert_event")
        return dict(ev)


def event_image_bytes(eid: str) -> tuple[bytes, str] | None:
    ev = get_event(eid)
    if not ev:
        return None
    for key in ("latest_image", "cover_image"):
        rel = ev.get(key)
        if rel:
            p = (INDEX_DIR / rel).resolve()
            try:
                p.relative_to(INDEX_DIR.resolve())
            except ValueError:
                continue
            if p.is_file():
                return p.read_bytes(), "image/jpeg"
    return None


def archive_event(eid: str, reason: str = "user_deleted") -> bool:
    """Soft-delete: keep the record, screenshots and revision history as archived."""
    with _lock:
        doc = _load()
        ev = next((e for e in doc["events"] if e.get("id") == eid), None)
        if ev is None:
            return False
        ev["archived"] = True
        ev["archived_at"] = _now_iso()
        ev["archive_reason"] = reason
        ev["invalidated_reason"] = f"archived: {reason}"
        ev["revision"] = int(ev.get("revision") or 0) + 1
        _save(doc)
        index_revisions.snapshot(INDEX_DIR, "events", ev, "archive")
        index_audit.log("event", eid, "archive", reason, revision=ev.get("revision"))
        return True


def delete_event(eid: str) -> bool:
    """Backward-compatible API name; P6 does not hard-delete, it archives."""
    return archive_event(eid, "user_deleted")
