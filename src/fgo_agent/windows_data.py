"""Windows data bridge: the existing FGOAssistantApp box snapshot -> this project's data/.

The original Linux board needs a raw login capture (`data/capture/login-top-*.json`) for
resources/quest/story tables.  That capture is not present on this Windows workspace.  What
does exist is the verified box snapshot from the FGOAssistantApp data directory (212 servants,
357 CEs, capture 2026-12-23).  This module imports its roster/CE summary into
``data/roster.json`` / ``data/ces.json`` and gives the board a clearly-labelled snapshot view
instead of a 404.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

from . import memory

PROJECT = Path(__file__).resolve().parents[2]
DEFAULT_PROFILE = Path(
    os.environ.get("FGO_BOX_PROFILE")
    or Path.home() / "FGOAssistantApp" / "data" / "accounts" / "bgo" / "box" / "box_profile.json"
)
_ICON = "data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7"


def _profile() -> tuple[Path, dict]:
    profile = DEFAULT_PROFILE
    if not profile.is_file():
        raise FileNotFoundError(
            f"no box snapshot found at {profile}; set FGO_BOX_PROFILE to an FGOAssistantApp box_profile.json"
        )
    return profile, json.loads(profile.read_text(encoding="utf-8"))


def import_snapshot(profile: Path | None = None) -> dict:
    """Write the snapshot's servant/CE summary into this project's data/*.json."""
    if profile is None:
        path, data = _profile()
    else:
        path, data = profile, json.loads(profile.read_text(encoding="utf-8"))
    roster = {}
    for s in data.get("servants", []):
        no = s.get("collection_no")
        if no is None:
            continue
        entry = {k: s[k] for k in ("name", "class", "rarity", "level", "ascension", "bond_level") if k in s}
        entry["skills"] = list(s.get("skills") or [])
        np_levels = s.get("np_levels") or []
        if np_levels:
            entry["np"] = max(np_levels)
        if s.get("exceed_count"):
            entry["grails"] = s["exceed_count"]
        if s.get("grand"):
            entry["grand"] = True
        if "bond_level" in s:
            entry["bond"] = s["bond_level"]
        if "fou" not in entry and ("atk_fou" in s or "hp_fou" in s):
            entry["fou"] = [s.get("atk_fou", 0), s.get("hp_fou", 0)]
        roster[str(no)] = entry
    ces = {}
    for c in data.get("craft_essences", []):
        no = c.get("collection_no")
        if no is None:
            continue
        entry = {"name": c.get("name", ""), "rarity": c.get("rarity", 0)}
        levels = c.get("levels") or []
        if levels:
            entry["level"] = max(levels)
        if c.get("limit_break"):
            entry["mlb"] = True
        if "copies" in c:
            entry["count"] = c["copies"]
        ces[str(no)] = entry

    memory.DATA.mkdir(parents=True, exist_ok=True)
    memory.ROSTER.write_text(json.dumps(roster, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    memory.CES.write_text(json.dumps(ces, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    summary = {"profile": str(path), "roster": len(roster), "ces": len(ces),
               "built_at": data.get("built_at"), "imported_at": time.time()}
    (memory.DATA / "windows_snapshot.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return summary


def board_snapshot() -> dict:
    """A board.board()-shaped response built from the available box snapshot.

    No raw capture tables exist here, so quest/story/upgrade-plan sections are empty.  The
    response carries windows_snapshot=True so the board page can label it as a snapshot.
    """
    path, data = _profile()
    try:
        snapshot = json.loads((memory.DATA / "windows_snapshot.json").read_text(encoding="utf-8"))
        roster = json.loads(memory.ROSTER.read_text(encoding="utf-8"))
        ces = json.loads(memory.CES.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        summary = import_snapshot(path)
        roster, ces = json.loads(memory.ROSTER.read_text(encoding="utf-8")), json.loads(memory.CES.read_text(encoding="utf-8"))
        snapshot = summary
    icons = {k: _ICON for k in ("gold", "silver", "bronze", "saint_quartz", "qp")}
    return {
        "synced_at": data.get("built_at", time.time()),
        "windows_snapshot": True,
        "snapshot_counts": {"servants": len(roster), "ces": len(ces), "built_at": data.get("built_at")},
        "resources": {
            "level": 0, "ap_max": 0, "cost_max": 113, "qp": 0, "saint_quartz": 0,
            "mana_prisms": 0, "rare_prisms": 0,
            "apples": {"gold": 0, "silver": 0, "bronze": 0}, "icons": icons,
            "command_spells_back": 0,
        },
        "quests": {"open": [], "locked": []},
        "upgrades": {"servants": [], "missing": [], "qp": {"need": 0, "have": 0}, "has_plan": False},
        "story": [{
            "war": 0, "banner": None,
            "name": "原始登录 capture 未迁移：主线/自由本进度未知（这里只显示从者/礼装快照）",
            "main": [], "free": [],
        }],
        "farms": [],
    }
