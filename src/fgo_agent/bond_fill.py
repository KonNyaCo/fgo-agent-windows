"""Automatic bond-farming filler for an already chosen necessary party.

HARD RULE: after picking the required servants for a quest, fill the remaining party
slots (up to 6) with owned servants whose bond is not full, in level order (highest
first), each carrying an owned bond-bonus CE — as far as the party COST limit allows.

A user-designated target (data/bond_preferences.json) is always selected before the
level order and kept in the team until its bond reaches the cap.  If a target is
already full it is skipped; the preference remains and takes effect again only if the
cap changes (not normally possible).
"""
from __future__ import annotations
from .runtime_profile import DATA as PROFILE_DATA

import json
from pathlib import Path

from . import account, atlas, memory

PROJECT = Path(__file__).resolve().parents[2]
PREFS = PROFILE_DATA / "bond_preferences.json"
ALIASES = PROFILE_DATA / "bbc_servant_ids.json"


def _read_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def load_prefs() -> dict:
    prefs = _read_json(PREFS, {})
    prefs.setdefault("sort", "level_desc")
    prefs.setdefault("targets", [])
    return prefs


def save_prefs(prefs: dict) -> None:
    PREFS.write_text(json.dumps(prefs, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _alias_ids() -> dict[str, int]:
    data = _read_json(ALIASES, {})
    servants = data.get("servants", {}) if isinstance(data, dict) else {}
    return {str(k): int(v["SN"]) for k, v in servants.items() if isinstance(v, dict) and v.get("SN")}


def owned_status() -> list[dict]:
    """Every owned servant with level, rarity, class, cost and bond cap."""
    tables = account._tables(account.latest_capture())
    caps = {int(c["svtId"]): 10 + int(c.get("friendshipExceedCount") or 0)
            for c in tables.get("userSvtCollection", [])}
    by_no = {str(s.get("collectionNo")): s for s in atlas.servants()}
    out = []
    for no, e in memory._load().items():
        s = by_no.get(str(no))
        if not s:
            continue
        bond = int(e.get("bond") or 0)
        cap = int(caps.get(s["id"], 10))
        out.append({"no": str(no), "id": s["id"], "name": e.get("name", s.get("name")),
                    "class": e.get("class"), "rarity": int(e.get("rarity") or 0),
                    "level": int(e.get("level") or 0), "cost": int(s.get("cost") or 0),
                    "bond": bond, "bond_max": cap, "full": bond >= cap})
    return out


def _bond_ces() -> list[dict]:
    owned = _read_json(memory.CES, {})
    atl = {c["name"]: c for c in atlas.craft_essences()}
    out = []
    for no, e in owned.items():
        c = atl.get(e.get("name"))
        if not c:
            continue
        is_bond = any("friendship" in str(f.get("funcType", "")).lower()
                      for skill in c.get("skills", []) for f in skill.get("functions", []))
        if is_bond:
            out.append({"name": c["name"], "cost": int(c.get("cost") or 0), "rarity": c.get("rarity"),
                        "available": int(e.get("count") or 1), "level": e.get("level")})
    out.sort(key=lambda x: (x["rarity"], x["cost"], x["name"]), reverse=True)
    return out


def _cost_max() -> int:
    tables = account._tables(account.latest_capture())
    try:
        return int(tables["userGame"][0].get("costMax") or 0)
    except (KeyError, IndexError, ValueError):
        return 0


def _match_owned(query: str, owned: list[dict]) -> list[dict]:
    q = str(query).strip().lower()
    numeric = [r for r in owned if r["no"] == q]
    if numeric:
        return numeric
    exact = [r for r in owned if r["name"].lower() == q]
    return exact or [r for r in owned if q and q in r["name"].lower()]


def set_target(query: str, clear: bool = False) -> str:
    """Designate a servant to bond-farm until full; clear=True empties the target list."""
    prefs = load_prefs()
    if clear:
        prefs["targets"] = []
        save_prefs(prefs)
        return "bond targets cleared"
    owned = owned_status()
    matches = _match_owned(query, owned)
    if not matches:
        # Accept a BBC Chinese alias from the downloaded name map.
        alias = _alias_ids().get(query.strip())
        if alias is not None:
            matches = [r for r in owned if r["id"] == alias]
    if not matches:
        return f"no owned servant matches {query!r}"
    if len(matches) > 1:
        return "ambiguous; pass a collection number:\n" + "\n".join(
            f"- #{r['no']} {r['name']} Lv{r['level']} bond {r['bond']}/{r['bond_max']}" for r in matches)
    r = matches[0]
    no = str(r["no"])
    if no not in prefs["targets"]:
        prefs["targets"].append(no)
    save_prefs(prefs)
    return (f"bond target set: #{no} {r['name']} Lv{r['level']} bond {r['bond']}/{r['bond_max']}"
            + (" (already full - will be skipped)" if r["full"] else ""))


def list_targets() -> str:
    prefs = load_prefs()
    if not prefs["targets"]:
        return "no bond targets set"
    rows = {r["no"]: r for r in owned_status()}
    return "\n".join(f"#{no} {rows.get(no, {}).get('name', '?')} "
                     f"bond {rows.get(no, {}).get('bond', '?')}/{rows.get(no, {}).get('bond_max', '?')}"
                     for no in prefs["targets"])


def _resolve_required(name: str, owned: list[dict]) -> tuple[dict | None, int, str | None]:
    """Return (owned record if any, servant cost, svt_id) for a required name/number."""
    name = str(name).strip()
    matches = _match_owned(name, owned)
    if matches:
        r = matches[0]
        return r, r["cost"], r["id"]
    alias = _alias_ids().get(name)
    if alias is not None:
        by_id = [s for s in atlas.servants() if s["id"] == alias]
        if by_id:
            matching = [r for r in owned if r["id"] == alias]
            return (matching[0] if matching else None), int(by_id[0].get("cost") or 0), alias
    return None, 0, None


def _is_support_label(name: str) -> tuple[bool, str]:
    """Detect explicit support markers like 'support:Castoria', '助战:梣', or 'Castoria (support)'."""
    s = str(name or "").strip()
    low = s.lower()
    for prefix in ("support:", "assist:", "助战:", "助战：", "好友:"):
        if low.startswith(prefix):
            return True, s[len(prefix):].strip()
    for suffix in ("(support)", "（support）", "(助战)", "（助战）"):
        if low.endswith(suffix):
            return True, s[:-len(suffix)].strip()
    return False, s


def fill(party: list[str], ces: list[str] | None = None, support_index: int | None = None) -> str:
    """Fill empty slots in an already chosen necessary party under the COST limit.

    party: up to 6 names (use "" for free slots); friend support costs 0 COST in FGO
    (mark via ``support_index`` 0-5, a ``support:`` / ``助战:`` / ``(support)`` label, or
    any servant/duplicate not owned in the roster).
    ces: optional CE names aligned with party ("" for empty). Own required CEs count
    against the COST limit; support CE costs 0 COST.
    Returns the final party/ces arrays and a cost/bond report for prepare_battle.
    """
    owned = owned_status()
    prefs = load_prefs()
    slots = [("" if x is None else str(x).strip()) for x in list(party)[:6]]
    slots += [""] * (6 - len(slots))
    cearr = [("" if x is None else str(x).strip()) for x in list(ces or [])][:6]
    cearr += [""] * (6 - len(cearr))
    limit = _cost_max()
    if limit <= 0:
        return "no COST limit in the current account capture (sync first)"

    required_ids = set()
    required_nos = set()
    required_cost = 0
    support_slots: set[int] = set()
    if support_index is not None and 0 <= int(support_index) < 6:
        support_slots.add(int(support_index))
    problems = []
    for idx, raw_name in enumerate(slots):
        if not raw_name:
            continue
        marked_sup, clean_name = _is_support_label(raw_name)
        r, c, sid = _resolve_required(clean_name, owned)
        if not sid:
            # Also try Atlas direct lookup for friend supports not in local alias table.
            found = atlas.find_servants(clean_name, limit=1)
            if found:
                sid = found[0]["id"]
                c = int(found[0].get("cost") or 0)
            else:
                problems.append(f"required servant not found: {raw_name}")
                continue
        is_support = marked_sup or (idx in support_slots) or (r is None) or (sid in required_ids)
        if is_support:
            support_slots.add(idx)
            # Friend support servant costs 0 party COST in FGO.
            continue
        required_cost += c
        required_ids.add(sid)
        required_nos.add(r["no"])
    if problems:
        return "BOND FILL BLOCKED: " + "; ".join(problems)

    ce_atlas = {c["name"]: c for c in atlas.craft_essences()}
    extra_ce_cost = 0
    for idx, ce in enumerate(cearr):
        if not ce or idx in support_slots:
            continue
        c = ce_atlas.get(ce)
        if c is None:
            try:
                found = atlas.find_craft_essences(ce, limit=1)
                c = found[0] if found else None
            except Exception:
                c = None
        if c:
            extra_ce_cost += int(c.get("cost") or 0)
        else:
            problems.append(f"CE not recognized (cost not counted): {ce}")
    if problems:
        return "BOND FILL BLOCKED: " + "; ".join(problems)

    spent = required_cost + extra_ce_cost
    free = [i for i, x in enumerate(slots) if not x]
    targets = [str(t) for t in prefs.get("targets", [])]
    candidates = [r for r in owned if not r["full"] and r["no"] not in required_nos and r["id"] not in required_ids]
    if prefs.get("sort") == "level_asc":
        candidates.sort(key=lambda r: (r["level"], r["rarity"], r["no"]))
    else:
        candidates.sort(key=lambda r: (-r["level"], -r["rarity"], r["no"]))
    priority = [r for no in targets for r in candidates if r["no"] == no]
    rest = [r for r in candidates if r not in priority]
    cepool = _bond_ces()
    for c in cepool:
        c["left"] = c["available"]

    chosen = []
    skipped_cost = 0
    skipped_full = [r for r in owned if r["full"] and r["no"] not in required_nos]

    # Target servants first (even if lower level), then the rest in level order.
    for r in priority + rest:
        if not free:
            break
        # pick the strongest available bond-bonus CE we can still afford with this servant
        option = None
        for c in cepool:
            if c["left"] > 0 and spent + r["cost"] + c["cost"] <= limit:
                option = c
                break
        if option is None:
            if spent + r["cost"] + (min((c["cost"] for c in cepool if c["left"] > 0), default=9999)) > limit:
                skipped_cost += 1
            continue
        slot = free.pop(0)
        slots[slot] = r["name"]
        cearr[slot] = option["name"]
        option["left"] -= 1
        spent += r["cost"] + option["cost"]
        chosen.append((slot + 1, r, option, "target" if r in priority else "level"))

    lines = [f"BOND FILL (COST {spent}/{limit}; bond CE pool {[(c['name'], c['available']) for c in cepool]})"]
    lines.append("party = " + json.dumps(slots, ensure_ascii=False))
    lines.append("ces   = " + json.dumps(cearr, ensure_ascii=False))
    lines.append(f"added {len(chosen)} bond servants:" if chosen else "added 0 bond servants")
    for slotno, r, c, why in chosen:
        lines.append(f"  slot{slotno}: {r['name']} #{r['no']} Lv{r['level']} cost{r['cost']} bond {r['bond']}/{r['bond_max']} + {c['name']} cost{c['cost']} [{why}]")
    lines.append(f"skipped full-bond: {', '.join(r['name']+'#'+r['no'] for r in skipped_full) or '-'}")
    if skipped_cost:
        lines.append(f"skipped {skipped_cost} candidates: COST/available bond CE too limited")
    remaining = [r for r in owned if not r["full"] and r["no"] not in required_nos and r["id"] not in required_ids and r not in [x[1] for x in chosen]]
    if remaining:
        lines.append("next candidates (level order): " + ", ".join(f"{r['name']}#{r['no']} Lv{r['level']}" for r in remaining[:10]))
    if targets:
        lines.append("bond targets: " + ", ".join(targets))
    if not free:
        lines.append("all 6 slots are filled")
    return "\n".join(lines)
