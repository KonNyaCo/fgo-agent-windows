"""Structured walkthrough / boss-guide memory for AI main-story & high-difficulty reasoning.

Stores verified boss gimmicks, recommended counters, party plans, damage calibration ratios,
and turn notes per quest in ``data/index/quest_guides.json``. Separating structured quest
guides from free-form notes prevents old boss rosters from polluting unrelated final reports.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import time
import unicodedata
from pathlib import Path

from . import fact_check, index_revisions
from .runtime_profile import DATA as PROFILE_DATA

INDEX_DIR = PROFILE_DATA / "index"
FILE = INDEX_DIR / "quest_guides.json"
_lock = threading.RLock()


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


def _norm(text: object) -> str:
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(text or ""))).casefold()


def _load() -> dict:
    try:
        doc = json.loads(FILE.read_text(encoding="utf-8"))
        if isinstance(doc, dict) and isinstance(doc.get("guides"), list):
            return doc
    except (OSError, json.JSONDecodeError):
        pass
    return {"version": 1, "guides": []}


def _save(doc: dict) -> None:
    INDEX_DIR.mkdir(parents=True, exist_ok=True)
    tmp = FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, FILE)


def _guide_id(quest_id: int | str | None, quest_name: str) -> str:
    if quest_id is not None and str(quest_id).strip():
        return f"guide-q-{str(quest_id).strip()}"
    slug = hashlib.sha1(_norm(quest_name).encode("utf-8")).hexdigest()[:12]
    return f"guide-{slug}"


_NON_CLEAN_OUTCOME_RE = re.compile(
    r"(?:leyline|stone|continue|revive|spell|quartz|fail|retreat|withdraw|wipe"
    r"|灵脉石|續關|续关|令咒|圣晶石|复活|失败|撤退|全灭)",
    re.IGNORECASE,
)

_CLEAN_OUTCOMES = frozenset({"win", "success", "cleared", "clean_clear"})
_FAILURE_OUTCOMES = frozenset({"retreat", "retreated", "withdraw", "fail", "failed", "failure",
                               "wipe", "wiped", "defeat", "lost", "撤退", "失败", "全灭", "败北"})


def _guide_view(entry: dict) -> dict:
    """Expose only the fact of a failed attempt, including for pre-migration files."""
    if entry.get("verification_status") != "failure_lesson":
        return dict(entry)
    view = {k: entry[k] for k in ("id", "quest_name", "quest_id", "war", "updated_at",
                                  "revision", "tried_endgame") if k in entry}
    view.update(verified=False, verification_status="failure_lesson",
                warning="未验证的失败教训，推测可能有误。请重新核实游戏内提示和外部攻略。")
    return view


def _is_non_clean_outcome(outcome: str, turn_notes: str = "", used_continue: bool = False, used_spells: bool = False) -> str | None:
    """Return a reason if this clear relied on continues/command spells/revives or was not a clear."""
    if used_continue:
        return "使用了续关道具/全灭续关，不能标记为已验证稳定攻略"
    if used_spells:
        return "使用了令咒，不能标记为已验证稳定攻略"
    out_s = str(outcome or "").strip()
    if out_s and _NON_CLEAN_OUTCOME_RE.search(out_s):
        return f"outcome={out_s!r} 包含续关/令咒/失败记录，不能标记为 verified"
    # Also catch contradictory turn_notes that explicitly admit using leyline stones / continues
    notes_s = str(turn_notes or "")
    if re.search(r"(?:用了|使用(?:了)?)\s*\d+\s*(?:个|颗|划|画)?\s*(?:灵脉石|令咒|圣晶石)|灵脉石续关|令咒续关", notes_s):
        return "turn_notes 记录了灵脉石/令咒续关，不能标记为 verified"
    return None


def learn_guide(
    *,
    quest_id: int | str | None = None,
    quest_name: str = "",
    war: str = "",
    gimmicks: list[str] | None = None,
    counters: list[str] | None = None,
    party_plan: list[str] | None = None,
    turn_notes: str = "",
    outcome: str = "",
    calibration_ratio: float | None = None,
    source: str = "battle_experience",
    verified: bool = False,
    used_continue: bool = False,
    used_spells: bool = False,
    fact_warnings: list[str] | None = None,
    tried_endgame: bool | None = None,
) -> dict:
    """Create or update a persistent quest walkthrough / boss strategy guide."""
    qname = str(quest_name or "").strip()
    if not qname and (quest_id is None or not str(quest_id).strip()):
        raise ValueError("quest_id or quest_name is required")
    gid = _guide_id(quest_id, qname)
    now = _now()
    out_low = str(outcome or "").strip().lower()
    failed = re.split(r"[_ :/-]", out_low, maxsplit=1)[0] in _FAILURE_OUTCOMES
    with _lock:
        doc = _load()
        position = next((i for i, g in enumerate(doc["guides"]) if g.get("id") == gid), None)
        previous = doc["guides"][position] if position is not None else None
        # Never merge an unsuccessful attempt into a walkthrough in either direction.
        # Keep its raw observations in a separate, revisioned record for manual review.
        entry = previous
        if previous and (failed or previous.get("verification_status") == "failure_lesson"):
            index_revisions.snapshot(INDEX_DIR, "quest_guides", entry, "before_isolation")
            entry = None
        if entry is None:
            entry = {
                "id": gid,
                "quest_id": str(quest_id).strip() if quest_id is not None and str(quest_id).strip() else None,
                "quest_name": qname,
                "war": str(war or "").strip(),
                "gimmicks": [],
                "counters": [],
                "party_plan": [],
                "turn_notes": "",
                "calibration_ratio": None,
                "source": source,
                "verified": False,
                "verification_status": "draft",
                "fact_warnings": [],
                "outcomes": [],
                "created_at": now,
                "updated_at": now,
                "revision": 0,
            }
            if previous:
                for key in ("created_at", "revision", "outcomes", "quest_name", "war"):
                    if key in previous:
                        entry[key] = previous[key]
        if qname:
            entry["quest_name"] = qname
        if war:
            entry["war"] = str(war).strip()
        if gimmicks:
            seen = {_norm(x) for x in entry.get("gimmicks", [])}
            for item in gimmicks:
                val = str(item or "").strip()
                if val and _norm(val) not in seen:
                    entry.setdefault("gimmicks", []).append(val)
                    seen.add(_norm(val))
        if counters:
            seen = {_norm(x) for x in entry.get("counters", [])}
            for item in counters:
                val = str(item or "").strip()
                if val and _norm(val) not in seen:
                    entry.setdefault("counters", []).append(val)
                    seen.add(_norm(val))
        if party_plan:
            entry["party_plan"] = [str(x).strip() for x in party_plan if str(x or "").strip()]
        if turn_notes:
            entry["turn_notes"] = str(turn_notes).strip()
        if calibration_ratio is not None:
            try:
                val = float(calibration_ratio)
                if val > 0:
                    entry["calibration_ratio"] = round(val, 4)
            except (TypeError, ValueError):
                pass
        warnings_clean = [str(w).strip() for w in (fact_warnings or []) if str(w or "").strip()]
        identity_blob = "\n".join(
            [str(entry.get("turn_notes") or "")]
            + [str(x) for x in (entry.get("gimmicks") or [])]
            + [str(x) for x in (entry.get("counters") or [])]
            + [str(x) for x in (entry.get("party_plan") or [])]
        )
        identity_conflicts = fact_check.check_identity_conflicts(identity_blob)
        for ic in identity_conflicts:
            if ic not in warnings_clean:
                warnings_clean.append(ic)
        non_clean_reason = _is_non_clean_outcome(
            outcome, turn_notes, used_continue=used_continue, used_spells=used_spells
        )
        if non_clean_reason and non_clean_reason not in warnings_clean:
            warnings_clean.append(non_clean_reason)
        if outcome:
            rec_out = {"time": now, "outcome": str(outcome).strip(), "source": source}
            if tried_endgame is not None:
                rec_out["tried_endgame"] = bool(tried_endgame)
                entry["tried_endgame"] = bool(tried_endgame)
            entry.setdefault("outcomes", []).append(rec_out)
            entry["outcomes"] = entry["outcomes"][-10:]

        src_str = str(source or entry.get("source") or "battle_experience")
        is_external = src_str.lower().startswith("web:")

        # Verification policy:
        # 1. Identity/NP conflicts always block verified=True.
        # 2. External web guides (source="web:<url>") are ALWAYS external_unverified until live-verified.
        # 3. Retreat/failed attempts are stored as failure_lesson (unverified, never overwriting
        #    an existing verified guide's verified flag if already proven).
        # 4. Continue/spell clears or fact-warning entries can never be marked verified=True.
        if failed:
            entry["verified"] = False
            entry["verification_status"] = "failure_lesson"
        elif identity_conflicts:
            entry["verified"] = False
            entry["verification_status"] = "unverified_identity_conflict"
        elif is_external:
            if not entry.get("verified"):
                entry["verified"] = False
                entry["verification_status"] = "external_unverified"
        elif non_clean_reason:
            entry["verified"] = False
            entry["verification_status"] = "unverified_continue"
        elif warnings_clean:
            entry["verified"] = False
            entry["verification_status"] = "unverified_fact_warning"
        elif out_low in _CLEAN_OUTCOMES or verified:
            entry["verified"] = True
            entry["verification_status"] = "verified_clean_clear"
        else:
            entry.setdefault("verification_status", "draft")
        entry["fact_warnings"] = warnings_clean
        entry["source"] = src_str
        entry["updated_at"] = now
        entry["revision"] = int(entry.get("revision") or 0) + 1
        response = _guide_view(entry)
        if failed:
            index_revisions.snapshot(INDEX_DIR, "failure_lessons", entry, "unverified_attempt")
            # Keep only metadata in the searchable index. A prior walkthrough
            # retains its own source, warnings, content and verification status.
            if previous and previous.get("verification_status") != "failure_lesson":
                entry = {**previous, "outcomes": entry["outcomes"], "revision": entry["revision"]}
            else:
                entry = {**response, "created_at": entry["created_at"], "outcomes": entry["outcomes"]}
        if position is None:
            doc["guides"].append(entry)
        else:
            doc["guides"][position] = entry
        _save(doc)
        index_revisions.snapshot(INDEX_DIR, "quest_guides", entry, "learn_guide")
        return response


def lookup_guide(
    quest_id: int | str | None = None,
    query: str | None = None,
    limit: int = 10,
) -> list[dict]:
    """Find stored guides by exact quest_id or fuzzy name/war/gimmick query."""
    with _lock:
        guides = [_guide_view(g) for g in _load()["guides"]]
    if quest_id is not None and str(quest_id).strip():
        qid = str(quest_id).strip()
        exact = [dict(g) for g in guides if str(g.get("quest_id") or "") == qid]
        if exact:
            return exact[:limit]
        # A fuzzy title must never override an explicitly different quest ID.
        guides = [g for g in guides if not g.get("quest_id")]
        if not query:
            return []
    if query:
        q = _norm(query)
        hits = []
        for g in guides:
            blob = _norm(
                " ".join([
                    str(g.get("quest_name") or ""),
                    str(g.get("war") or ""),
                    " ".join(g.get("gimmicks") or []),
                    " ".join(g.get("counters") or []),
                    str(g.get("turn_notes") or ""),
                ])
            )
            if q and q in blob:
                hits.append(dict(g))
        hits.sort(key=lambda x: (bool(x.get("verified")), str(x.get("updated_at") or "")), reverse=True)
        return hits[:limit]
    guides.sort(key=lambda x: (bool(x.get("verified")), str(x.get("updated_at") or "")), reverse=True)
    return [dict(g) for g in guides[:limit]]
