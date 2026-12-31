"""What the agent keeps between sessions: free-form notes and a roster of the user's servants.

Both are plain files under data/ (notes/<topic>.md, roster.json) so the user can read and edit
them too. data/ is the user's account data and stays out of git.
"""

import json
import re
import time
from pathlib import Path

from . import atlas, fact_check, index_health, runtime_profile

DATA = runtime_profile.DATA
NOTES = DATA / "notes"
ROSTER = DATA / "roster.json"
NOTE_META = NOTES / "_meta.json"
_RECHECK_WORDS = ("解锁", "開放", "开放", "条件", "條件", "需先", "前置")


def _load_note_meta() -> dict:
    try:
        raw = json.loads(NOTE_META.read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _save_note_meta(meta: dict) -> None:
    NOTE_META.parent.mkdir(parents=True, exist_ok=True)
    NOTE_META.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _note_ttl_check(topic: str) -> dict:
    """For unlock-condition notes, TTL→needs_recheck metadata only. Never edits/deletes .md."""
    path = _topic_path(topic)
    if not path.exists():
        return {}
    meta = _load_note_meta()
    entry = meta.get(path.stem, {})
    if entry.get("needs_recheck"):
        return entry
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return entry
    if not any(word in text for word in _RECHECK_WORDS):
        return entry
    last_ts = index_health.parse_time(entry.get("last_verified_at")) or path.stat().st_mtime
    ttl_days = index_health.configured_ttl_days()
    if time.time() > last_ts + ttl_days * 86400:
        entry = {**entry, "needs_recheck": True, "marked_at": index_health.now_iso(),
                 "invalidated_reason": (f"unlock-condition note: last_verified_at + TTL"
                                        f"({ttl_days:g}d) expired")}
        meta[path.stem] = entry
        _save_note_meta(meta)
    return entry


def mark_note_needs_recheck(topic: str, reason: str = "") -> dict:
    """Attach needs_recheck metadata; the note body (unlock conditions) is left untouched."""
    path = _topic_path(topic)
    meta = _load_note_meta()
    entry = dict(meta.get(path.stem) or {})
    entry.update({"needs_recheck": True, "marked_at": index_health.now_iso(),
                  "invalidated_reason": reason or "manual needs_recheck"})
    meta[path.stem] = entry
    _save_note_meta(meta)
    return {"ok": True, "topic": path.stem, "needs_recheck": True,
            "invalidated_reason": entry["invalidated_reason"]}


def mark_note_verified(topic: str) -> dict:
    path = _topic_path(topic)
    if not path.exists():
        return {"ok": False, "error": f"no notes on {topic!r}"}
    meta = _load_note_meta()
    entry = dict(meta.get(path.stem) or {})
    entry.update({"needs_recheck": False, "last_verified_at": index_health.now_iso(),
                  "invalidated_reason": None})
    meta[path.stem] = entry
    _save_note_meta(meta)
    return {"ok": True, "topic": path.stem, "needs_recheck": False,
            "last_verified_at": entry["last_verified_at"]}


# --- notes ---

def _topic_path(topic: str) -> Path:
    slug = re.sub(r"[^\w-]+", "-", topic.strip().lower()).strip("-")
    if not slug:
        raise ValueError("topic is empty")
    return NOTES / f"{slug}.md"


def read_notes(topic: str | None = None) -> str:
    if topic:
        path = _topic_path(topic)
        if not path.exists():
            return f"no notes on {topic!r} yet"
        text = path.read_text(encoding="utf-8")
        meta = _note_ttl_check(topic)
        banners: list[str] = []
        if meta.get("needs_recheck"):
            banners.append(
                f"⚠ needs_recheck: {meta.get('invalidated_reason') or 'needs recheck'}\n"
                "（笔记正文没有删除；请重新验证解锁条件，再 mark_note_verified）"
            )
        conflicts = fact_check.check_identity_conflicts(text)
        if conflicts:
            banners.append(
                "⚠ 历史笔记身份/宝具冲突告警（以 Atlas/lookup_servant 权威数据为准，严禁沿用旧误判或编造剧情换宝具）：\n- "
                + "\n- ".join(conflicts)
            )
        if banners:
            return "\n".join(banners) + "\n---\n" + text
        return text
    topics = sorted(NOTES.glob("*.md")) if NOTES.exists() else []
    if not topics:
        return "no notes yet"
    lines = []
    for path in topics:
        text = path.read_text(encoding="utf-8")
        first = next((l for l in text.splitlines() if l.strip()), "")
        meta = _note_ttl_check(path.stem)
        flags = []
        if meta.get("needs_recheck"):
            flags.append("needs_recheck")
        if fact_check.check_identity_conflicts(text):
            flags.append("identity_warning")
        flag = f" [{','.join(flags)}]" if flags else ""
        lines.append(f"- {path.stem}{flag} ({len(text)} chars): {first[:100]}")
    return "Topics (read one with read_notes(topic)):\n" + "\n".join(lines)


def write_note(topic: str, text: str, replace: bool = False) -> str:
    path = _topic_path(topic)
    path.parent.mkdir(parents=True, exist_ok=True)
    conflicts = fact_check.check_identity_conflicts(text)
    if replace or not path.exists():
        path.write_text(text.rstrip() + "\n", encoding="utf-8")
    else:
        with path.open("a", encoding="utf-8") as f:
            f.write(f"\n## {time.strftime('%Y-%m-%d %H:%M')}\n{text.rstrip()}\n")
    if conflicts:
        return (f"saved to notes/{path.name} — ⚠ 事实冲突警告（请立刻用 lookup_servant 核实并更正笔记）："
                + "；".join(conflicts))
    return f"saved to notes/{path.name}"


# --- current goal ---

GOAL = DATA / "goal.txt"


def goal() -> str:
    return GOAL.read_text(encoding="utf-8").strip() if GOAL.exists() else ""


def set_goal(text: str) -> None:
    GOAL.parent.mkdir(parents=True, exist_ok=True)
    GOAL.write_text(text.strip() + "\n", encoding="utf-8")


# --- roster ---

FIELDS = ("level", "np", "skills", "appends", "ascension", "grails", "bond", "grand", "ce", "fou", "np_version", "note")


def _load() -> dict:
    return json.loads(ROSTER.read_text(encoding="utf-8")) if ROSTER.exists() else {}


def _save(roster: dict) -> None:
    ROSTER.parent.mkdir(parents=True, exist_ok=True)
    ROSTER.write_text(json.dumps(roster, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def update_servant(servant: str, **fields) -> str:
    matches = atlas.find_servants(servant, limit=3)
    if not matches:
        return f"no servant matches {servant!r}; use the collection number"
    s = matches[0]
    roster = _load()
    entry = roster.get(str(s["collectionNo"]), {})
    entry.update({"name": s["name"], "class": s["className"], "rarity": s["rarity"]})
    entry.update({k: v for k, v in fields.items() if k in FIELDS and v is not None})
    entry["updated"] = time.strftime("%Y-%m-%d")
    roster[str(s["collectionNo"])] = entry
    _save(roster)
    text = f"saved #{s['collectionNo']} {s['name']} ({s['className']}): {format_entry(entry)}"
    if len(matches) > 1:
        others = ", ".join(f"#{m['collectionNo']} {m['name']} ({m['className']})" for m in matches[1:])
        text += f"\nOther matches for {servant!r}: {others}. Use the collection number if this was the wrong one."
    return text


def format_entry(e: dict) -> str:
    parts = []
    if "level" in e:
        parts.append(f"Lv{e['level']}")
    if "np" in e:
        parts.append(f"NP{e['np']}")
    if "skills" in e:
        parts.append("skills " + "/".join(map(str, e["skills"])))
    if "appends" in e:
        parts.append("appends " + "/".join(map(str, e["appends"])))
    if "ascension" in e:
        parts.append(f"asc {e['ascension']}")
    if e.get("grails"):
        parts.append(f"grails {e['grails']}")
    if "bond" in e:
        parts.append(f"bond {e['bond']}")
    if e.get("grand"):
        parts.append("GRAND")
    if e.get("ce"):
        parts.append(f"CE {e['ce']}")
    if "fou" in e:
        parts.append(f"Fou +{e['fou']}")
    if e.get("np_version"):
        parts.append(f"NP version {e['np_version']}")
    if e.get("note"):
        parts.append(f"({e['note']})")
    return " ".join(parts)


def roster(query: str | None = None, class_name: str | None = None) -> str:
    entries = _load()
    if not entries:
        return "roster is empty"
    rows = []
    for no, e in sorted(entries.items(), key=lambda kv: (kv[1].get("class", ""), -kv[1].get("rarity", 0), kv[1]["name"])):
        if class_name and e.get("class", "").lower() != class_name.lower():
            continue
        if query and query.lower() not in e["name"].lower() and query != no:
            continue
        rows.append(f"#{no} {e['name']} [{e.get('class')} {e.get('rarity')}*] {format_entry(e)}")
    return "\n".join(rows) if rows else "no roster entries match"


def owned(collection_no: int) -> dict | None:
    return _load().get(str(collection_no))


# --- craft essences ---

CES = DATA / "ces.json"
CE_FIELDS = ("level", "mlb", "count", "note")


def update_ce(ce: str, **fields) -> str:
    matches = atlas.find_craft_essences(ce, limit=3)
    if not matches:
        return f"no craft essence matches {ce!r}; use the collection number"
    c = matches[0]
    ces = json.loads(CES.read_text(encoding="utf-8")) if CES.exists() else {}
    entry = ces.get(str(c["collectionNo"]), {})
    entry.update({"name": c["name"], "rarity": c["rarity"]})
    entry.update({k: v for k, v in fields.items() if k in CE_FIELDS and v is not None})
    entry["updated"] = time.strftime("%Y-%m-%d")
    ces[str(c["collectionNo"])] = entry
    CES.parent.mkdir(parents=True, exist_ok=True)
    CES.write_text(json.dumps(ces, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    text = f"saved CE #{c['collectionNo']} {c['name']}: {_format_ce(entry)}"
    if len(matches) > 1:
        others = ", ".join(f"#{m['collectionNo']} {m['name']}" for m in matches[1:])
        text += f"\nOther matches for {ce!r}: {others}. Use the collection number if this was the wrong one."
    return text


def _format_ce(e: dict) -> str:
    parts = [f"{e.get('rarity')}*"]
    if "level" in e:
        parts.append(f"Lv{e['level']}")
    if e.get("mlb"):
        parts.append("MLB")
    if "count" in e:
        parts.append(f"x{e['count']}")
    if e.get("note"):
        parts.append(f"({e['note']})")
    return " ".join(parts)


def owned_ce(collection_no: int) -> dict | None:
    ces = json.loads(CES.read_text(encoding="utf-8")) if CES.exists() else {}
    return ces.get(str(collection_no))


def list_ces(query: str | None = None) -> str:
    ces = json.loads(CES.read_text(encoding="utf-8")) if CES.exists() else {}
    rows = [f"#{no} {e['name']} {_format_ce(e)}"
            for no, e in sorted(ces.items(), key=lambda kv: (-kv[1].get("rarity", 0), kv[1]["name"]))
            if not query or query.lower() in e["name"].lower() or query == no]
    return "\n".join(rows) if rows else ("no CEs recorded yet" if not ces else "no CEs match")
