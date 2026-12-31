"""P6: uniform rollback and safe cleanup over all long-lived indices."""
from __future__ import annotations

import time

from . import index_audit, index_health, index_revisions


def _kind(value: str) -> str:
    k = str(value or "").strip().lower().replace("-", "_")
    aliases = {"script": "enemy_script", "enemy_script": "enemy_script",
               "enemy_scripts": "enemy_script", "scripts": "enemy_script",
               "event": "event", "events": "event", "chapter": "chapter",
               "chapters": "chapter", "flow": "flow", "flows": "flow",
               "guide": "quest_guide", "guides": "quest_guide",
               "quest_guide": "quest_guide", "quest_guides": "quest_guide"}
    if k not in aliases:
        raise ValueError(f"unknown index kind {value!r}")
    return aliases[k]


def list_index_revisions(kind: str, item_id: str) -> list[dict]:
    k = _kind(kind)
    if k == "enemy_script":
        from . import enemy_index as mod
        return index_revisions.list_revisions(mod.INDEX_DIR, "enemy_scripts", str(item_id))
    if k == "event":
        from . import index_store as mod
        return index_revisions.list_revisions(mod.INDEX_DIR, "events", str(item_id))
    if k == "chapter":
        from . import knowledge_index as mod
        return index_revisions.list_revisions(mod.INDEX_DIR, "chapters", str(item_id))
    if k == "quest_guide":
        from . import strategy_index as mod
        return index_revisions.list_revisions(mod.INDEX_DIR, "quest_guides", str(item_id))
    from . import knowledge_index as mod
    return index_revisions.list_revisions(mod.INDEX_DIR, "flows", str(item_id))


def rollback_index(kind: str, item_id: str, revision: int) -> dict:
    """Restore item to snapshot revision. The restored state gets a NEW revision number;
    old snapshots remain untouched, so the rollback itself can be undone."""
    k = _kind(kind); item_id = str(item_id); rev = int(revision)
    if k == "enemy_script":
        from . import enemy_index as ei
        try:
            snap = index_revisions.load_snapshot(ei.INDEX_DIR, "enemy_scripts", item_id, rev)
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}
        if snap is None:
            return {"ok": False, "error": f"no enemy_script revision {rev} for {item_id}"}
        with ei._lock:
            doc = ei._load()
            cur = next((x for x in doc["scripts"] if x.get("id") == item_id), None)
            new_rev = max(int((cur or {}).get("revision") or 0), rev) + 1
            restored = dict(snap); restored["id"] = item_id; restored["revision"] = new_rev
            restored["rolled_back_from_revision"] = rev; restored["rolled_back_at"] = time.time()
            if cur is None:
                doc["scripts"].append(restored)
            else:
                cur.clear(); cur.update(restored)
            ei._save(doc); ei._snapshot(restored, f"rollback to r{rev}")
        index_audit.log("enemy_script", item_id, "rollback", f"rollback to r{rev}",
                        revision=new_rev, extra={"target_revision": rev})
        return {"ok": True, "kind": k, "id": item_id, "revision": new_rev,
                "target_revision": rev, "restored": restored}
    if k == "event":
        from . import index_store as st
        snap = index_revisions.load_snapshot(st.INDEX_DIR, "events", item_id, rev)
        if snap is None:
            return {"ok": False, "error": f"no event revision {rev} for {item_id}"}
        with st._lock:
            doc = st._load()
            cur = next((x for x in doc["events"] if x.get("id") == item_id), None)
            new_rev = max(int((cur or {}).get("revision") or 0), rev) + 1
            restored = dict(snap); restored["id"] = item_id; restored["revision"] = new_rev
            restored["rolled_back_from_revision"] = rev; restored["rolled_back_at"] = time.time()
            if cur is None:
                doc["events"].append(restored)
            else:
                cur.clear(); cur.update(restored)
            st._save(doc); index_revisions.snapshot(st.INDEX_DIR, "events", restored, "rollback")
        index_audit.log("event", item_id, "rollback", f"rollback to r{rev}",
                        revision=new_rev, extra={"target_revision": rev})
        return {"ok": True, "kind": k, "id": item_id, "revision": new_rev,
                "target_revision": rev, "restored": restored}
    if k == "chapter":
        from . import knowledge_index as ki
        snap = index_revisions.load_snapshot(ki.INDEX_DIR, "chapters", item_id, rev)
        if snap is None:
            return {"ok": False, "error": f"no chapter revision {rev} for {item_id}"}
        with ki._lock:
            doc = ki._load(ki.CHAPTERS_FILE, "chapters")
            cur = next((x for x in doc["chapters"] if x.get("id") == item_id), None)
            new_rev = max(int((cur or {}).get("revision") or 0), rev) + 1
            restored = dict(snap); restored["id"] = item_id; restored["revision"] = new_rev
            restored["rolled_back_from_revision"] = rev; restored["rolled_back_at"] = time.time()
            if cur is None:
                doc["chapters"].append(restored)
            else:
                cur.clear(); cur.update(restored)
            ki._save(ki.CHAPTERS_FILE, doc)
            index_revisions.snapshot(ki.INDEX_DIR, "chapters", restored, "rollback")
        index_audit.log("chapter", item_id, "rollback", f"rollback to r{rev}",
                        revision=new_rev, extra={"target_revision": rev})
        return {"ok": True, "kind": k, "id": item_id, "revision": new_rev,
                "target_revision": rev, "restored": restored}
    if k == "quest_guide":
        from . import strategy_index as si
        try:
            snap = index_revisions.load_snapshot(si.INDEX_DIR, "quest_guides", item_id, rev)
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}
        if snap is None:
            return {"ok": False, "error": f"no quest_guide revision {rev} for {item_id}"}
        with si._lock:
            doc = si._load()
            cur = next((x for x in doc["guides"] if x.get("id") == item_id), None)
            new_rev = max(int((cur or {}).get("revision") or 0), rev) + 1
            restored = dict(snap); restored["id"] = item_id; restored["revision"] = new_rev
            restored["rolled_back_from_revision"] = rev; restored["rolled_back_at"] = time.time()
            if cur is None:
                doc["guides"].append(restored)
            else:
                cur.clear(); cur.update(restored)
            si._save(doc)
            index_revisions.snapshot(si.INDEX_DIR, "quest_guides", restored, "rollback")
        index_audit.log("quest_guide", item_id, "rollback", f"rollback to r{rev}",
                        revision=new_rev, extra={"target_revision": rev})
        return {"ok": True, "kind": k, "id": item_id, "revision": new_rev,
                "target_revision": rev, "restored": restored}
    from . import knowledge_index as ki
    snap = index_revisions.load_snapshot(ki.INDEX_DIR, "flows", item_id, rev)
    if snap is None:
        return {"ok": False, "error": f"no flow revision {rev} for {item_id}"}
    with ki._lock:
        doc = ki._load(ki.FLOWS_FILE, "flows")
        cur = next((x for x in doc["flows"] if str(x.get("quest_id")) == item_id), None)
        new_rev = max(int((cur or {}).get("revision") or 0), rev) + 1
        restored = dict(snap); restored["quest_id"] = item_id; restored["revision"] = new_rev
        restored["rolled_back_from_revision"] = rev; restored["rolled_back_at"] = time.time()
        if cur is None:
            doc["flows"].append(restored)
        else:
            cur.clear(); cur.update(restored)
        ki._save(ki.FLOWS_FILE, doc)
        index_revisions.snapshot(ki.INDEX_DIR, "flows", restored, "rollback")
    index_audit.log("flow", item_id, "rollback", f"rollback to r{rev}",
                    revision=new_rev, extra={"target_revision": rev})
    return {"ok": True, "kind": k, "id": item_id, "revision": new_rev,
            "target_revision": rev, "restored": restored}


def cleanup_index(kind: str = "all", apply: bool = False) -> dict:
    """Safe cleanup: only archive candidate / expired / (already archived stays kept) items.
    Verified enemy scripts are NEVER touched. Dry-run unless apply=True.
    Nothing is hard-deleted; every action creates a revision and audit entry."""
    k = str(kind or "all").strip().lower().replace("-", "_")
    if k == "all":
        kinds = ["enemy_script", "event", "chapter", "flow"]
    else:
        kinds = [_kind(k)]
    now = time.time()
    targets: list[dict] = []
    protected_verified = 0
    for kind_name in kinds:
        if kind_name == "enemy_script":
            from . import enemy_index as ei
            for s in ei._load().get("scripts", []):
                if s.get("tier") == "verified":
                    protected_verified += 1
                    continue  # never cleanup anything verified (even if stale)
                if s.get("archived"):
                    continue
                health = index_health.evaluate(s, now=now, use_valid_until=True)
                if s.get("tier") == "candidate" or health.get("stale"):
                    targets.append({"kind": kind_name, "id": s.get("id"), "tier": s.get("tier"),
                                    "reason": ("candidate" if s.get("tier") == "candidate"
                                               else health.get("invalidated_reason"))})
        elif kind_name == "event":
            from . import index_store as st
            for e in st._load().get("events", []):
                if e.get("archived"):
                    continue
                h = index_health.evaluate(e, now=now, use_valid_until=True)
                if h.get("stale"):
                    targets.append({"kind": kind_name, "id": e.get("id"),
                                    "reason": h.get("invalidated_reason")})
        elif kind_name == "chapter":
            from . import knowledge_index as ki
            for c in ki._load(ki.CHAPTERS_FILE, "chapters").get("chapters", []):
                if c.get("archived"):
                    continue
                h = index_health.evaluate(c, now=now, use_valid_until=True)
                if h.get("stale"):
                    targets.append({"kind": kind_name, "id": c.get("id"),
                                    "reason": h.get("invalidated_reason")})
        elif kind_name == "quest_guide":
            # Walkthrough guides are structured battle knowledge and are never auto-archived.
            continue
        else:
            from . import knowledge_index as ki
            for f in ki._load(ki.FLOWS_FILE, "flows").get("flows", []):
                if f.get("archived"):
                    continue
                active = f.get("active")
                if not isinstance(active, dict):
                    continue
                digest = None
                if active.get("atlas_digest"):
                    digest = index_health.atlas_quest_digest(f.get("quest_id"))
                h = index_health.evaluate(active, now=now, use_valid_until=True,
                                          current_atlas_digest=digest)
                if h.get("stale"):
                    targets.append({"kind": kind_name, "id": str(f.get("quest_id")),
                                    "reason": h.get("invalidated_reason")})
    applied = []
    if apply:
        from . import enemy_index as ei, index_store as st, knowledge_index as ki
        for t in targets:
            if t["kind"] == "enemy_script":
                ok = ei.archive_script(t["id"], f"cleanup: {t['reason']}")
            elif t["kind"] == "event":
                ok = st.archive_event(t["id"], f"cleanup: {t['reason']}")
            elif t["kind"] == "chapter":
                ok = ki.archive_chapter(t["id"], f"cleanup: {t['reason']}")
            else:
                ok = ki.archive_flow(t["id"], f"cleanup: {t['reason']}")
            applied.append({"kind": t["kind"], "id": t["id"], "ok": bool(ok)})
    return {"ok": True, "apply": bool(apply), "kind": k, "targets": targets,
            "would_archive": 0 if apply else len(targets), "applied": applied,
            "protected_verified": protected_verified}
