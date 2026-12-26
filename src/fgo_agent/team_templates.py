"""BBC farm templates -> our own structured, executable playbooks.

BBC settings encode exact party/support choices and per-wave skills/NPs.  This module
converts the 18 CN farm configs the user pointed at into ``data/bbc_templates.json``.

Verified mapping (from MaaFGO bbc_importer.py):
  BBC skill 1-9: front servant 1-3, each with skills 1-3 -> FGA letters a..i
  BBC skill 10-12: master skills 1-3 -> FGA letters j,k,l
  [skill, 1-3]: ally target; [13, 1-3]: enemy target -> tN
  [12, front, back]: order change -> x<front><backline 1-3>
  roundN_turnM_np: front slots 1-3 -> FGA farm numbers 4,5,6
  servant_0..2: front; servant_3..5: backline
  assistIdx: 0..5, the friend-support slot among those six

BBC card strategy/condition fields, replace mapping and negative special skills are not
losslessly representable by a fixed FGA command.  Such files are imported as reference
templates with status "advanced"; only "fixed" templates are for automatic use.
"""
from __future__ import annotations
from .runtime_profile import DATA as PROFILE_DATA

import json
import os
import time
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[2]
LIBRARY = PROFILE_DATA / "bbc_templates.json"
RESULTS = PROFILE_DATA / "team_template_results.json"
BBC_SETTINGS = Path(os.environ.get("BBC_SETTINGS_DIR", r"F:\BBchannel\settings"))
MASTER_INFO = BBC_SETTINGS.parent / "master_info.json"

BBC_FILES = [
    "【白纸化QP】道满_尼托_孔明_光狐.json",
    "90++Phantasnmoon.json",
    "Caber_陈宫_水C呆_术闪_RBA.json",
    "Caber_仇玛丽_Caber_妖蛾子.json",
    "Caber_仇玛丽_Caber_妖蛾子_光狐.json",
    "Caber_村正_Caber_妖蛾子_光狐.json",
    "Caber_兰丸_Caber.json",
    "Caber_兰丸_黑贞_Caber.json",
    "Caber_马琴_Caber_妖蛾子.json",
    "Caber_泳装艾蕾_Caber_光狐.json",
    "Caber_泳装艾蕾_Caber_妖蛾子_光狐.json",
    "Caber_宇宙凛_Caber_徐福.json",
    "爱尔奎特_光狐_光狐.json",
    "光狐_雨之魔女梣_光狐_妖蛾子_Caber.json",
    "摩根_光狐_光狐.json",
    "水伊吹_水C呆_Caber_妖蛾子.json",
    "所长_光狐_RBA.json",
    "宇宙凛_Caber_Caber.json",
]
SERVANT_LETTERS = "abcdefghi"
MASTER_LETTERS = "jkl"
_TRANSLATE = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")


def _token(raw: object, errors: list[str]) -> str:
    """One BBC skill token (int / [skill,target] / target switch / order change) -> FGA text."""
    if type(raw) is int:
        if 1 <= raw <= 9:
            return SERVANT_LETTERS[raw - 1]
        if 10 <= raw <= 12:
            return MASTER_LETTERS[raw - 10]
        errors.append(f"skill number {raw}")
        return ""
    if isinstance(raw, list):
        if len(raw) == 1 and type(raw[0]) is int:
            return _token(raw[0], errors)
        if len(raw) == 2 and all(type(x) is int for x in raw):
            n, target = raw
            if n == 13:
                if 1 <= target <= 3:
                    return f"t{target}"
                errors.append(f"enemy target {target}")
                return ""
            if n < 0:
                errors.append(f"special skill [{n},{target}]")
                return ""
            if 1 <= n <= 12 and 1 <= target <= 3:
                return _token(n, errors) + str(target)
            errors.append(f"skill target {raw}")
            return ""
        if len(raw) == 3 and all(type(x) is int for x in raw) and raw[0] == 12:
            a, b = raw[1], raw[2]
            if 1 <= a <= 3 and 4 <= b <= 6:
                return f"x{a}{b - 3}"
            if 1 <= b <= 3 and 4 <= a <= 6:
                return f"x{b}{a - 3}"
            errors.append(f"order change {raw}")
            return ""
        errors.append(f"special skill {raw!r}")
        return ""
    errors.append(f"special skill {raw!r}")
    return ""


def _master_name(sn: object) -> str | None:
    """BBC master_equip is the Mystic Code SN; read the CN name from BBC's own master_info."""
    if type(sn) is not int:
        return None
    try:
        data = json.loads(MASTER_INFO.read_text(encoding="utf-8-sig"))
        for name, entry in data.items():
            if isinstance(entry, dict) and entry.get("SN") == sn:
                return name
    except (OSError, json.JSONDecodeError):
        pass
    return None


def parse_bbc(name: str) -> dict:
    """Parse one BBC settings JSON into a template.  ValueError if the file is unusable."""
    data = json.loads((BBC_SETTINGS / name).read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict) or "servant_0_name" not in data:
        raise ValueError("not a BBC settings config")
    names = [data.get(f"servant_{i}_name") or None for i in range(6)]
    assist_idx = data.get("assistIdx")
    if type(assist_idx) is not int or not 0 <= assist_idx < 6:
        assist_idx = None

    errors: list[str] = []
    warnings: list[str] = []
    waves: list[dict] = []
    for r in (1, 2, 3):
        turns = data.get(f"round{r}_turns")
        if turns is None:
            turns = 1
        if type(turns) is not int or not 0 <= turns <= 20:
            errors.append(f"round{r}_turns invalid: {turns!r}")
            turns = 0
        turn_list: list[dict] = []
        for t in range(turns):
            raw_skills = data.get(f"round{r}_turn{t}_skill") or []
            raw_nps = data.get(f"round{r}_turn{t}_np") or []
            toks: list[str] = []
            for raw in raw_skills:
                token = _token(raw, errors)
                if token:
                    toks.append(token)
            nps: list[int] = []
            for n in raw_nps:
                if type(n) is not int or not 1 <= n <= 3:
                    errors.append(f"round{r} turn{t} NP slot {n!r}")
                else:
                    nps.append(n)
            token_list = list(toks) + [str(n + 3) for n in nps]
            turn_list.append({"skills": toks, "np": nps, "fga": "".join(token_list)})
        waves.append({"turns": turn_list})

    # Fields that cannot be losslessly represented by a fixed skill/NP command.
    for key, value in data.items():
        if not key.startswith("round"):
            continue
        if key.endswith(("_strategy", "_condition", "_replace", "_extraSkill", "_extraStrategy")):
            if value not in (None, [], {}, 0, "", False):
                warnings.append(f"BBC advanced field not converted: {key}")

    status = "fixed" if not errors and not warnings else "advanced"
    if errors:
        warnings.extend(f"cannot convert: {e}" for e in errors)
    return {
        "id": "bbc_" + Path(name).stem,
        "source_file": name,
        "name": Path(name).stem,
        "game": "CN",
        "usage": "farm",
        "status": status,
        "mystic_code_id": data.get("master_equip"),
        "mystic_code": _master_name(data.get("master_equip")),
        "team": {
            "front": names[:3],
            "back": names[3:],
            "assist_slot": assist_idx + 1 if assist_idx is not None else None,
            "assist_servant": names[assist_idx] if assist_idx is not None else None,
        },
        "assist": {
            "mode": data.get("assistMode"),
            "equip": data.get("assistEquip"),
            "only_friend": bool(data.get("onlyFriendAssist")),
            "full_equip": bool(data.get("fullEquip")),
            "np_level": data.get("NPlevel"),
            "skills_level": data.get("skillsLevel"),
            "servant_level": data.get("servantLevel"),
        },
        "waves": waves,
        "farm_command": ",#,".join(",".join(t["fga"] for t in w["turns"]) for w in waves),
        "warnings": warnings,
        "notes": [
            "BBC only gives assist CE; own servant CEs are not in the file.",
            "Quest id/hidden conditions are not in the BBC file.",
            "Fixed templates must still be validated once in a real run before trusting.",
        ],
    }


def build_library() -> dict:
    templates = []
    for name in BBC_FILES:
        try:
            templates.append(parse_bbc(name))
        except Exception as exc:
            templates.append({"id": "bbc_" + Path(name).stem, "source_file": name,
                              "status": "error", "warnings": [f"{type(exc).__name__}: {exc}"]})
    result = {"version": 1, "built_at": time.time(), "templates": templates}
    LIBRARY.parent.mkdir(parents=True, exist_ok=True)
    tmp = LIBRARY.with_suffix(".tmp")
    tmp.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(LIBRARY)
    return result


def load_library() -> dict:
    if not LIBRARY.exists():
        return {"templates": []}
    return json.loads(LIBRARY.read_text(encoding="utf-8"))


def _state() -> dict:
    if RESULTS.exists():
        try:
            return json.loads(RESULTS.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            pass
    return {}


def record_result(template_id: str, outcome: str, note: str = "") -> str:
    """Remember whether a template worked.  outcome: success | fail."""
    if outcome not in ("success", "fail"):
        raise ValueError("outcome must be success or fail")
    if not any(t.get("id") == template_id for t in load_library().get("templates", [])):
        raise ValueError(f"unknown template id: {template_id}")
    state = _state()
    row = state.get(template_id, {"success": 0, "fail": 0, "verified": False, "notes": []})
    row[outcome] += 1
    if outcome == "success":
        row["verified"] = True
    row["last"] = time.time()
    if note:
        row["last_note"] = note[:500]
        row["notes"] = (row.get("notes", []) + [note[:500]])[-20:]
    state[template_id] = row
    RESULTS.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return f"{template_id}: success {row['success']} / fail {row['fail']} (verified={row['verified']})"


def _find(query: str | None, templates: list[dict]) -> list[dict]:
    if not query:
        return templates
    q = query.lower()
    return [t for t in templates if q in json.dumps(t, ensure_ascii=False).lower()]


def query_templates(query: str | None = None, include_advanced: bool = False,
                    limit: int = 20) -> str:
    """Small text catalog for an MCP tool, including verified stats."""
    lib = load_library()
    state = _state()
    rows = lib.get("templates", [])
    rows = _find(query, rows)
    if not include_advanced:
        rows = [t for t in rows if t.get("status") == "fixed"]
    parts = []
    for t in rows[:limit]:
        st = state.get(t["id"], {})
        flags = f"{t.get('status')} verified={st.get('verified', False)}"
        parts.append(f"{t['id']} [{flags}]\n  team: {t.get('team')}\n  MC: {t.get('mystic_code')} "
                     f"({t.get('mystic_code_id')})\n  command: {t.get('farm_command')}\n"
                     f"  warnings: {'; '.join(t.get('warnings', [])) or '-'}")
    tail = f"\n... {len(rows) - limit} more; narrow the query." if len(rows) > limit else ""
    return (f"BBC templates ({len(rows)} shown of {len(lib.get('templates', []))}):\n" + "\n".join(parts) + tail)


def main() -> None:
    result = build_library()
    fixed = sum(t.get("status") == "fixed" for t in result["templates"])
    print(f"wrote {LIBRARY}: {len(result['templates'])} templates, {fixed} fixed, "
          f"{len(result['templates']) - fixed} advanced/error")


if __name__ == "__main__":
    main()
