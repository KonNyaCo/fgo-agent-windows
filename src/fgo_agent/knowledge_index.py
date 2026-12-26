"""Chapter and best-flow (周回方案) index.

Chapters: screenshot + title + main/free counts + quest names; persistent, rerun=同一条.
Flows: one ACTIVE best solution per quest_id. Successes compared by: no command spell,
fewer turns, fewer operation steps. Only a strictly better successful solution replaces.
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
CHAPTERS_FILE = INDEX_DIR / "chapters.json"
FLOWS_FILE = INDEX_DIR / "flows.json"
_lock = threading.Lock()


def _now():
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


def _norm(s):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(s))).casefold()


def _load(path, key):
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(d, dict) and isinstance(d.get(key), list):
            return d
    except (OSError, json.JSONDecodeError):
        pass
    return {"version": 1, key: []}


def _save(path, data):
    INDEX_DIR.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def _image(folder, eid, suffix, jpeg_bytes):
    d = INDEX_DIR / folder
    d.mkdir(parents=True, exist_ok=True)
    rel = f"{folder}/{eid}-{suffix}.jpg"
    (INDEX_DIR / rel).write_bytes(jpeg_bytes)
    return rel


def list_chapters(include_stale: bool = False, now: float | None = None,
                  include_archived: bool = False):
    with _lock:
        rows = _load(CHAPTERS_FILE, "chapters")["chapters"]
    out = []
    for row in rows:
        ev = index_health.evaluate(row, now=now, use_valid_until=True)
        if ev.get("archived") and not include_archived:
            continue
        if ev.get("stale") and not include_stale:
            continue
        out.append(ev)
    return sorted(out, key=lambda x: x.get("last_seen") or "", reverse=True)


def upsert_chapter(title, main_count=None, free_count=None, quests=None, notes=None, screenshot=None):
    title = str(title or "").strip()
    if not title:
        raise ValueError("chapter title is required")
    eid = "chapter-" + hashlib.sha1(_norm(title).encode("utf-8")).hexdigest()[:12]
    now = _now()
    with _lock:
        doc = _load(CHAPTERS_FILE, "chapters")
        ev = next((x for x in doc["chapters"] if x.get("id") == eid), None)
        if ev is None:
            ev = {"id": eid, "title": title, "first_seen": now, "last_seen": now,
                  "seen_count": 0, "main_count": 0, "free_count": 0, "quests": [],
                  "notes": "", "cover_image": None, "latest_image": None}
            doc["chapters"].append(ev)
        ev["last_seen"] = now
        ev["last_verified_at"] = now
        ev["stale"] = False
        ev["invalidated_reason"] = None
        ev["archived"] = False
        ev["archived_at"] = None
        ev["archive_reason"] = None
        ev["seen_count"] = int(ev.get("seen_count") or 0) + 1
        if main_count is not None:
            ev["main_count"] = max(0, int(main_count))
        if free_count is not None:
            ev["free_count"] = max(0, int(free_count))
        if notes is not None:
            ev["notes"] = str(notes)
        if screenshot:
            if not ev.get("cover_image"):
                ev["cover_image"] = _image("chapters", eid, "cover", screenshot)
            ev["latest_image"] = _image("chapters", eid, "latest", screenshot)
        names = {_norm(q.get("name", "")) for q in ev.get("quests", [])}
        for q in quests or []:
            name = str(q).strip()
            if not name or _norm(name) in names:
                continue
            ev.setdefault("quests", []).append({"name": name, "status": "unexplored"})
            names.add(_norm(name))
        ev["revision"] = int(ev.get("revision") or 0) + 1
        _save(CHAPTERS_FILE, doc)
        index_revisions.snapshot(INDEX_DIR, "chapters", ev, "upsert_chapter")
        return dict(ev)


def archive_chapter(chapter_id: str, reason: str = "archived") -> bool:
    with _lock:
        doc = _load(CHAPTERS_FILE, "chapters")
        ev = next((x for x in doc["chapters"] if x.get("id") == chapter_id), None)
        if ev is None:
            return False
        ev["archived"] = True
        ev["archived_at"] = _now()
        ev["archive_reason"] = reason
        ev["revision"] = int(ev.get("revision") or 0) + 1
        _save(CHAPTERS_FILE, doc)
        index_revisions.snapshot(INDEX_DIR, "chapters", ev, "archive")
        index_audit.log("chapter", chapter_id, "archive", reason, revision=ev.get("revision"))
        return True


def _save_flow_record(doc: dict, flow: dict, reason: str) -> None:
    flow["revision"] = int(flow.get("revision") or 0) + 1
    _save(FLOWS_FILE, doc)
    index_revisions.snapshot(INDEX_DIR, "flows", flow, reason)


def record_flow(quest_id, party=None, ces=None, support="", mystic_code="", skill_command="",
                turns=0, steps=0, used_spells=False, outcome="success", note=""):
    """Record a run for quest_id. Only strictly better successful runs become active best."""
    qid = str(quest_id).strip()
    if not qid:
        raise ValueError("quest_id is required")
    now = _now()
    outcome = str(outcome).lower()
    now_rec = {"time": now, "outcome": outcome, "turns": int(turns or 0),
               "steps": int(steps or 0), "used_spells": bool(used_spells), "note": note}
    with _lock:
        doc = _load(FLOWS_FILE, "flows")
        old = next((f for f in doc["flows"] if str(f.get("quest_id")) == qid), None)
        if old is None:
            old = {"quest_id": qid, "active": None, "fail_count": 0, "history": []}
            doc["flows"].append(old)
        if old.get("archived"):
            old["archived"] = False
            old["archived_at"] = None
            old["archive_reason"] = None
        # one compact history entry only
        old.setdefault("history", []).append(now_rec)
        old["history"] = old["history"][-5:]
        if outcome != "success":
            old["fail_count"] = int(old.get("fail_count") or 0) + 1
            _save_flow_record(doc, old, "record_flow_fail")
            return {"accepted": False, "reason": "failed run counted; active solution unchanged",
                    "quest_id": qid, "active": old.get("active")}
        candidate = {"party": list(party or []), "ces": list(ces or []), "support": support,
                     "mystic_code": mystic_code, "skill_command": skill_command,
                     "turns": int(turns or 0), "steps": int(steps or 0),
                     "used_spells": bool(used_spells), "note": note, "updated": now,
                     "last_verified_at": now,
                     "atlas_digest": index_health.atlas_quest_digest(qid),
                     "verified_count": 1}
        prev = old.get("active")
        if prev is not None and prev.get("skill_command") == skill_command and \
                prev.get("party") == candidate["party"] and prev.get("ces") == candidate["ces"]:
            prev["verified_count"] = int(prev.get("verified_count") or 1) + 1
            prev["last_verified_at"] = now
            if candidate.get("atlas_digest"):
                prev["atlas_digest"] = candidate.get("atlas_digest")
            prev["stale"] = False
            prev["invalidated_reason"] = None
            _save_flow_record(doc, old, "record_flow_verify")
            return {"accepted": False, "reason": "same solution verified again", "quest_id": qid,
                    "active": prev, "verified_count": prev["verified_count"]}

        def rank(x):
            return (0 if x.get("used_spells") else 1, -int(x.get("turns") or 0),
                    -int(x.get("steps") or 0))

        accepted = prev is None or rank(candidate) > rank(prev)
        if accepted:
            old["active"] = candidate
        _save_flow_record(doc, old, "record_flow_accept" if accepted else "record_flow_reject")
        return {"accepted": accepted, "quest_id": qid, "active": old.get("active"),
                "reason": "new best activated" if accepted else "not better; existing best kept"}


def list_flows(quest_id=None, include_stale: bool = False, now: float | None = None,
               check_atlas: bool = True, include_archived: bool = False):
    with _lock:
        flows = list(_load(FLOWS_FILE, "flows")["flows"])
    if quest_id is not None:
        flows = [f for f in flows if str(f.get("quest_id")) == str(quest_id)]
    out = []
    for flow in flows:
        if flow.get("archived") and not include_archived:
            continue
        active = flow.get("active")
        if not isinstance(active, dict):
            out.append(dict(flow))
            continue
        digest = None
        if check_atlas and active.get("atlas_digest"):
            digest = index_health.atlas_quest_digest(flow.get("quest_id"))
        annotated = index_health.evaluate(active, now=now, use_valid_until=True,
                                          current_atlas_digest=digest)
        rec = dict(flow); rec["active"] = annotated
        rec["stale"] = bool(annotated.get("stale"))
        rec["invalidated_reason"] = annotated.get("invalidated_reason")
        rec["archived"] = bool(flow.get("archived"))
        if rec["stale"] and not include_stale:
            continue
        out.append(rec)
    return out


def best_flow(quest_id):
    f = list_flows(quest_id)
    return f[0].get("active") if f else None


def archive_flow(quest_id: str, reason: str = "archived") -> bool:
    qid = str(quest_id)
    with _lock:
        doc = _load(FLOWS_FILE, "flows")
        flow = next((x for x in doc["flows"] if str(x.get("quest_id")) == qid), None)
        if flow is None:
            return False
        flow["archived"] = True
        flow["archived_at"] = _now()
        flow["archive_reason"] = reason
        flow["revision"] = int(flow.get("revision") or 0) + 1
        _save(FLOWS_FILE, doc)
        index_revisions.snapshot(INDEX_DIR, "flows", flow, "archive")
        index_audit.log("flow", qid, "archive", reason, revision=flow.get("revision"))
        return True
