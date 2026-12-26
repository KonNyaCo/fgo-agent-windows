"""Built-in ascension/skill plan (no Chaldea required).

Stored in data/upgrade_plan.json:
  {"targets": {"37": {"ascension": 4, "skills": [10,10,10],
                      "appendSkills": [0,0,0,0,0], "grail": 0}, ...}}
Keys are collection numbers, matching the Chaldea plan target format used by board.upgrades().
"""
from __future__ import annotations
from .runtime_profile import DATA as PROFILE_DATA

import json
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[2]
PLAN_FILE = PROFILE_DATA / "upgrade_plan.json"


def _int(value, lo: int, hi: int, default: int = 0) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        number = default
    return max(lo, min(hi, number))


def _normalise_target(raw: dict) -> dict:
    raw = raw or {}
    skills = list(raw.get("skills") or [0, 0, 0])
    skills = (skills + [0, 0, 0])[:3]
    appends = list(raw.get("appendSkills", raw.get("appends", [])) or [0, 0, 0, 0, 0])
    appends = (appends + [0, 0, 0, 0, 0])[:5]
    return {
        "ascension": _int(raw.get("ascension"), 0, 4),
        "skills": [_int(v, 0, 10) for v in skills],
        "appendSkills": [_int(v, 0, 10) for v in appends],
        "grail": _int(raw.get("grail"), 0, 5),
    }


def load_targets() -> dict[int, dict]:
    try:
        raw = json.loads(PLAN_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    targets = raw.get("targets") if isinstance(raw, dict) else None
    if not isinstance(targets, dict):
        return {}
    out: dict[int, dict] = {}
    for key, value in targets.items():
        try:
            out[int(key)] = _normalise_target(value)
        except (TypeError, ValueError):
            continue
    return out


def save_targets(raw_targets: dict) -> dict[int, dict]:
    """Normalise and write the plan. Empty dict removes all targets (file stays valid)."""
    out: dict[int, dict] = {}
    for key, value in (raw_targets or {}).items():
        try:
            number = int(key)
        except (TypeError, ValueError):
            continue
        if isinstance(value, dict):
            out[number] = _normalise_target(value)
    PLAN_FILE.parent.mkdir(parents=True, exist_ok=True)
    PLAN_FILE.write_text(json.dumps({"targets": {str(k): v for k, v in out.items()}},
                                    ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return out
