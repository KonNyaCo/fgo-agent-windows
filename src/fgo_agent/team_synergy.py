"""Account-scoped evidence and conditional planning for crit teams.

Screenshots establish individual observations only. A replay is a read-only,
one-turn rehearsal of a separately supplied trace, never an FGA farm command.
"""
from __future__ import annotations

import json
import re
import unicodedata

from . import memory, runtime_profile

FILE = runtime_profile.DATA / "index" / "team_synergies.json"


def _norm(name: str) -> str:
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", name)).casefold()


def _matches(name: str, member: dict) -> bool:
    value = _norm(name.split("+", 1)[0])
    number = re.search(r"#(\d+)", value)
    if number:
        return int(number[1]) == member["collection_no"]
    value = re.sub(r"^(?:助战|好友|support|assist)[:：]?", "", value)
    value = re.sub(r"(?:(?:lv\.?|np)\d+)+$", "", value)
    return value in {_norm(x) for x in [member["name"], *member.get("aliases", []),
                                        str(member["collection_no"])]}


def lookup(query: str, party: list[str] | None = None) -> list[dict]:
    """Match a node in a longer request. Never substitute a namesake or an old lineup."""
    if not query or not FILE.is_file():
        return []
    try:
        entries = json.loads(FILE.read_text("utf-8"))["synergies"]
    except (OSError, ValueError, KeyError, TypeError):
        return []
    results = []
    if not isinstance(entries, list):
        return []
    for entry in entries:
        if not isinstance(entry, dict) or not entry.get("quest_name") or not entry.get("frontline"):
            continue
        names = {_norm(n) for n in [entry["quest_name"], *entry.get("aliases", [])] if n}
        # A parenthesized enemy qualifies an otherwise shared map node.
        q = _norm(query)
        base, _, suffix = q.partition("(")
        if suffix and q not in names and suffix.rstrip(")") not in names:
            continue
        if not any(q == n or base.endswith(n) for n in names):
            continue
        roles = entry["frontline"]
        roster = memory._load()
        missing = [m["name"] for m in roles if str(m["collection_no"]) not in roster]
        # Slot order can differ. Trust only the actual frontline, not a reserve.
        slots = {m["role"]: next((i for i, name in enumerate((party or [])[:3], 1)
                                  if _matches(name, m)), None) for m in roles}
        results.append({
            **entry, "verified": False, "can_run_full_script": False,
            "party_match": all(slots.values()) if party else None, "role_slots": slots,
            "missing_from_roster": missing, "needs_support_check": bool(missing),
            "trace_complete": False, "replay_ready": False,
        })
    return results


def evaluate(entry: dict, *, skills_used: int | None = None, planned_skills: int = 0,
             enemy_charge: int | None = None, enemy_np_up: bool | None = None,
             cards: list[dict] | None = None, crit_ready: bool | None = None,
             buffs_ready: bool | None = None) -> dict:
    """Compute the next trigger and applicable damage branch from observed state."""
    rules = entry["constraints"]
    thresholds = rules["skill_thresholds"]
    cap = rules["max_charge"]
    if (skills_used is not None and skills_used < 0) or planned_skills < 0:
        raise ValueError("Skill counts cannot be negative")
    if enemy_charge is not None and not 0 <= enemy_charge <= cap:
        raise ValueError("Invalid enemy charge")
    triggers = None
    safe = None
    if skills_used is not None:
        triggers = [t for t in thresholds if skills_used < t <= skills_used + planned_skills]
        safe = next((t - skills_used - 1 for t in thresholds if t > skills_used), None)
    projected = (min(cap, enemy_charge + len(triggers))
                 if enemy_charge is not None and triggers is not None else None)
    danger = (projected if projected is not None else enemy_charge)
    danger = None if danger is None else danger >= rules["defense_from_charge"]
    pierce = True if triggers or (skills_used or 0) >= thresholds[0] else enemy_np_up
    dps = next(m for m in entry["frontline"] if m["role"] == "dps")
    red = [c.get("card") for c in cards or [] if c.get("card") and not c.get("stunned")
           and _matches(c.get("servant_name") or "", dps)
           and str(c.get("type", "")).lower() in ("buster", "b")]
    if entry["party_match"] is not True:
        branch = "check_party"
    elif triggers:
        branch = "reduce_skills"
    elif danger:
        branch = "protect"
    elif cards is not None and (not red or crit_ready is False or buffs_ready is False):
        branch = "fallback"
    elif any(v is None for v in (skills_used, enemy_charge, cards, crit_ready, buffs_ready)):
        branch = "check_state"
    else:
        branch = "crit"
    return {
        "branch": branch, "skill_budget_before_trigger": safe, "thresholds_crossed": triggers,
        "projected_charge": projected, "defense_priority": danger,
        "pierce_risk": pierce, "dps_buster_cards": red if cards is not None else None,
        "advice": entry["branches"][branch],
        "protection": rules["pierce_warning"] if pierce is not False else None,
    }


def replay_turn(entry: dict, trace: list[dict], turn: int, cards: list[dict]) -> dict:
    """Rehearse a user-supplied sequence without tapping. Reject incomplete sequences
    and mismatched hands instead of replaying a random Buster crit by card position.
    """
    if entry["party_match"] is not True or not all(
        entry["role_slots"][member["role"]] == i for i, member in enumerate(entry["frontline"], 1)
    ):
        raise ValueError("Confirm actual frontline order before rehearsal")
    if not 1 <= turn <= len(trace) or len(trace) < entry["observation"]["turn"]:
        raise ValueError("Trace must cover every turn through the observed hit")
    for i, step in enumerate(trace, 1):
        hand = step.get("cards", [])
        nps = step.get("nps", [])
        if (step.get("turn") != i or not isinstance(step.get("act"), str)
                or not isinstance(hand, list) or not isinstance(nps, list)
                or len(hand) + len(nps) != 3 or any(n not in (1, 2, 3) for n in nps)
                or len(set(nps)) != len(nps)
                or not 0 <= step.get("cards_before_np", 0) <= len(hand)
                or any(not isinstance(c, dict) or not c.get("servant_name")
                       or not c.get("type") for c in hand)):
            raise ValueError(f"Incomplete turn {i}: provide act, targets and three ordered picks")
    step = trace[turn - 1]
    chosen = []
    for wanted in step["cards"]:
        cid = next((c["card"] for c in cards if c.get("card") and c["card"] not in chosen
                    and not c.get("stunned") and c.get("servant_name") == wanted["servant_name"]
                    and c.get("type") == wanted["type"]), None)
        if cid is None:
            return {"matched": False, "advice": entry["branches"]["fallback"]}
        chosen.append(cid)
    return {"matched": True, "turn": turn, "act": step["act"], "cards": chosen,
            "nps": step.get("nps", []), "cards_before_np": step.get("cards_before_np", 0),
            "can_run_full_script": False, "mode": "rehearsal"}
