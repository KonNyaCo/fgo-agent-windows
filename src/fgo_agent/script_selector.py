"""Unified script-first selector across all FGO index libraries.

Answers two core orchestration questions deterministically before spending LLM turns:
  1. ``select_quest_script(...)``: Given a quest and/or enemy wave shape, can the built-in
     FGA script runner handle it end-to-end (``full_script``), or should we run a trial
     script / fall back to AI reasoning with stored walkthrough guides?
  2. ``select_formation_script(...)``: Given enemy classes/shape and the user's owned roster,
     which indexed team formation + executable script best fits?
"""
from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path

from . import plan_check, board, enemy_index, knowledge_index, memory, runtime_profile, strategy_index, support_index, team_synergy, team_templates


def _norm(text: object) -> str:
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(text or ""))).casefold()


def _is_support_text(name: str) -> bool:
    return bool(re.match(r"^(?:support\b|assist\b|助战|好友)", name.strip(), re.I))


# Unambiguous aliases appearing in this project's local CN presets. Never infer a
# variant from a partial name (both 284 and 386 may be named "Altria Caster").
_PRESET_IDS = {
    "阿尔托莉雅·Caster": 284, "埃列什基伽勒(Beast)": 417, "光之高扬斯卡娅": 314,
    "尼托克丽丝": 120, "诸葛孔明〔埃尔梅罗Ⅱ世〕": 37, "千子村正": 302, "贞德〔Alter〕": 106,
    "玛丽·安托瓦内特〔Alter〕": 407, "奥伯龙": 316, "谜之兰丸X": 328, "雨之魔女梣": 385,
    "伊吹童子(Berserker)": 355, "梅林": 150, "贞德·Alter·Santa·Lily": 141,
    "阿尔托莉雅·卡斯特(Berserker)": 386, "Mash": 1,
}
_ALIASES = {_norm(k): str(v) for k, v in _PRESET_IDS.items()}


def _party_owned_stats(party: list[str], assist_slot: int | None = None) -> dict:
    """Resolve explicit IDs first. Free text and levels cannot override a conflicting ID."""
    box = memory._load()
    names = {}
    for key, member in box.items():
        if isinstance(member, dict) and member.get("name"):
            names.setdefault(_norm(member["name"]), []).append(str(key))
    required, missing, owned, supports = [], [], set(), []
    for pos, raw in enumerate(party or [], 1):
        name = str(raw or "").strip()
        if not name:
            continue
        if pos == assist_slot or (assist_slot is None and _is_support_text(name)):
            supports.append(pos)
            continue
        clean = unicodedata.normalize("NFKC", name.split("+", 1)[0].strip())
        required.append(clean)
        ids = re.findall(r"#(\d+)(?!\d)", clean)
        prefix = re.match(r"^(\d+)(?=\s|$)", clean)
        if prefix:
            ids.append(prefix[1])
        if not ids and "#" not in clean:
            alias = _ALIASES.get(_norm(clean))
            ids = [alias] if alias else names.get(_norm(clean), [])
        number = ids[0] if len(set(ids)) == 1 else None
        if number not in box or number in owned:
            missing.append(clean)
        else:
            owned.add(number)
    return {"roster_available": bool(box), "owned_count": len(owned), "required_count": len(required),
            "coverage": round(len(owned) / len(required), 3) if required and box else None,
            "missing": missing, "support_slots": supports, "owned_ids": sorted(owned),
            "ready": bool(box and required and not missing and len(supports) <= 1)}


def _blocker(plan, check, support, shape=None, hp=None):
    if not check["ready"]:
        return "Box 不可用或编队未核实"
    if problem := plan_check.issue(plan.get("skill_command"), shape=shape, hp=hp):
        return problem
    if plan.get("used_spells"):
        return "历史方案使用令咒"
    if (check["support_slots"] or plan.get("support") or plan.get("support_criteria")) and not support["indexed"]:
        return "未命中助战模板"
    return None


def _support_ready(support_desc: str) -> dict:
    """Check whether support_index already has a matching template for the required support."""
    desc = str(support_desc or "").strip()
    if not desc:
        return {"indexed": False, "matches": 0}
    entries = support_index.list_entries()
    level = re.search(r"\blv\.?\s*(\d+)", desc, re.I)
    np = re.search(r"\bnp\s*(\d+)", desc, re.I)
    skills = re.search(r"\b(\d{1,2})/(\d{1,2})/(\d{1,2})\b", desc)
    name = re.split(r"\s+(?:lv\.?\s*\d|np\s*\d|\d+/|\+)", desc, maxsplit=1, flags=re.I)[0]
    name = re.sub(r"^(?:好友|助战|support\b|assist\b)\s*", "", name, flags=re.I)
    hits = [e for e in entries if not e.get("archived") and e.get("active", True)
            and _norm(e.get("servant") or "") == _norm(name) and name
            and support_index.matches(e, name, desc.split("+", 1)[1].strip() if "+" in desc else None,
                                      int(level[1]) if level else None,
                                      list(map(int, skills.groups())) if skills else None,
                                      int(np[1]) if np else 0)]
    return {"indexed": bool(hits), "matches": len(hits),
            "sample_ids": [e.get("id") for e in hits[:3]]}


def select_quest_script(
    *,
    quest_id: int | str | None = None,
    quest_name: str | None = None,
    shape: str | None = None,
    hp_per_wave: list[int] | None = None,
    support_available: str | None = None,
    include_candidates: bool = False,
) -> dict:
    """Unified script-first resolver across flows, farms, enemy_scripts, templates & guides.

    Priority (strict script-first):
      1. Active verified quest flow (``flows.json``) with native FGA ``skill_command``
      2. Verified saved farm plan (``data/farms/<quest_id>.json``) with ``skill_command``
      3. Verified enemy-formation script (``enemy_scripts.json``) with ``skill_command``
      4. Candidate / trial script (``enemy_scripts.json`` ``farm_command`` or ``turn_script``)
      5. Stored quest walkthrough guide (``quest_guides.json``) -> AI reasoning with guide
      6. Fallback -> fresh AI scout + reasoning + auto-learning
    """
    candidates_considered: list[dict] = []

    # 1. Exact quest best flow (highest priority: strictly optimized by no-spells > turns > steps)
    if quest_id is not None and str(quest_id).strip():
        best = knowledge_index.best_flow(quest_id)
        if isinstance(best, dict) and str(best.get("skill_command") or "").strip():
            sup_info = _support_ready(best.get("support") or "")
            pcheck = _party_owned_stats(best.get("party") or [])
            roster_ok = pcheck["ready"]
            blocker = _blocker(best, pcheck, sup_info, shape, hp_per_wave)
            if not best.get("verified_count"):
                blocker = "未验证的关卡流程"
            return {
                "mode": "full_script" if not blocker else ("script_blocked" if roster_ok else "script_missing_servants"),
                "can_run_full_script": not blocker, "blocked_reason": blocker,
                "source": "knowledge_flow",
                "executor": "farm_battle",
                "quest_id": str(quest_id),
                "skill_command": best["skill_command"],
                "party": best.get("party") or [],
                "ces": best.get("ces") or [],
                "support": best.get("support") or "",
                "mystic_code": best.get("mystic_code") or "",
                "turns": best.get("turns"),
                "verified_count": best.get("verified_count", 1),
                "support_template": sup_info,
                "party_check": pcheck,
                "instruction": (
                    "直接按该最优周回方案编队选助战，进战斗后调用 farm_battle(skill_command) 全自动刷完，不要逐回合手操。"
                    if not blocker else f"禁止自动执行。{blocker}，请核对编队、助战和命令。"
                ),
            }

    # 2. Saved quest farm plan (data/farms/*.json)
    saved_farms = board.farms()
    matched_farm = None
    if quest_id is not None and str(quest_id).strip():
        matched_farm = next((p for p in saved_farms if str(p.get("quest_id")) == str(quest_id)), None)
    if matched_farm is None and quest_id is None and quest_name:
        qn = _norm(quest_name)
        matches = [p for p in saved_farms if qn and qn == _norm(p.get("quest_name") or "")]
        matched_farm = matches[0] if len(matches) == 1 else None
    if matched_farm and str(matched_farm.get("skill_command") or "").strip():
        verified = matched_farm.get("verified") is True
        candidates_considered.append({"source": "saved_farm", "quest_id": matched_farm.get("quest_id"),
                                      "verified": verified, "turns": matched_farm.get("turns")})
        if verified or include_candidates:
            sup_info = _support_ready(matched_farm.get("support") or "")
            pcheck = _party_owned_stats(matched_farm.get("party") or [])
            roster_ok = pcheck["ready"]
            blocker = _blocker(matched_farm, pcheck, sup_info, shape, hp_per_wave)
            if not verified or quest_id is None:
                blocker = "缺少已验证的关卡 ID"
            can_run = not blocker
            return {
                "mode": ("full_script" if can_run else ("script_missing_servants" if not roster_ok else "script_trial")),
                "can_run_full_script": can_run, "blocked_reason": blocker,
                "source": "saved_farm",
                "executor": "farm_battle",
                "quest_id": matched_farm.get("quest_id"),
                "quest_name": matched_farm.get("quest_name"),
                "skill_command": matched_farm["skill_command"],
                "party": matched_farm.get("party") or [],
                "support": matched_farm.get("support") or "",
                "mystic_code": matched_farm.get("mystic_code") or "",
                "turns": matched_farm.get("turns"),
                "support_template": sup_info,
                "party_check": pcheck,
                "instruction": (
                    "已命中本关保存的周回计划：直接复用编队与助战，进战斗调用 farm_battle(skill_command)，结束后调用 record_farm_result。"
                    if can_run else f"禁止自动执行。{blocker}，请核对编队、助战和命令。"
                ),
            }

    # 3. Enemy-formation script index (verified first, then candidate trial)
    if shape:
        rows = enemy_index.lookup(
            shape,
            hp_per_wave,
            include_candidates=True if include_candidates else None,
            support_available=support_available,
        )
        for top in rows:
            has_cmd = bool(str(top.get("skill_command") or "").strip())
            if not has_cmd and not top.get("turn_script"):
                continue
            check = _party_owned_stats(top.get("party") or [])
            if check["missing"]:
                candidates_considered.append({"source": "enemy_script", "id": top.get("id"),
                                              "missing": check["missing"]})
                continue
            support = _support_ready(top.get("support_criteria") or "")
            blocker = _blocker(top, check, support, shape, hp_per_wave) if has_cmd else "仅有回合记录"
            full = (not blocker and top.get("tier") == "verified" and not top.get("trial_only")
                    and shape != "*" and shape == top.get("shape") and bool(hp_per_wave)
                    and hp_per_wave == top.get("hp_per_wave")
                    and (quest_id is None or str(quest_id) == str(top.get("quest_id"))))
            executor = "execute_enemy_script" if has_cmd else "execute_turn_script"
            return {
                "mode": "full_script" if full else ("script_trial" if has_cmd else "turn_script_trial"),
                "can_run_full_script": full, "trial_only": not full,
                "source": "enemy_script", "executor": executor, "script_id": top.get("id"),
                **{k: top.get(k) for k in ("name", "tier", "shape", "hp_per_wave",
                                           "predicted_turns", "why_selected")},
                "skill_command": top.get("skill_command") or "",
                "party": top.get("party") or [], "ces": top.get("ces") or [],
                "support": top.get("support_criteria") or "",
                "mystic_code": top.get("mystic_code") or "",
                "support_template": support, "blocked_reason": blocker,
                "party_check": check,
                "instruction": ("核对编队、礼装和助战后调用 execute_enemy_script。"
                                if full else "仅供试验，需先核对实际编队、敌方机制与行动条件，禁止直接全自动执行。"),
            }

    # Conditional observations inform planning only, never the full-script flag.
    synergies = team_synergy.lookup(quest_name or "")
    # 4. Stored story / boss walkthrough guide (including failure lessons & external_unverified)
    guides = (strategy_index.lookup_guide(quest_id=quest_id, query=quest_name, limit=3)
              if quest_name or quest_id is not None else [])
    if guides:
        top_g = guides[0]
        vstat = str(top_g.get("verification_status") or "")
        if vstat == "failure_lesson":
            inst = (
                "尚无可复用的全自动周回脚本，但命中了本关【历史失败教训/陷阱记录】（unverified）："
                "未验证推测可能有误，已隔离正文。请核实游戏内提示并用 lookup_web_guide 查攻略。"
            )
        elif vstat == "external_unverified":
            inst = (
                "尚无可复用的全自动周回脚本，命中了【外部攻略草稿 (external_unverified)】：请结合游戏内攻略提示与实战核实每条机制，"
                "通关后再更新本地攻略库。"
            )
        else:
            inst = "尚无可复用的全自动周回脚本，但命中了历史攻略记录：请结合该攻略的机制与对策推进，通关后自动提炼/优化脚本。"
        return {
            "mode": "ai_reasoning_with_guide",
            "can_run_full_script": False,
            "source": "quest_guide",
            "guide_status": vstat or ("verified" if top_g.get("verified") else "unverified"),
            "executor": "ai_manual",
            "team_synergies": synergies,
            "guide": top_g,
            "other_guides": len(guides) - 1,
            "candidates_considered": candidates_considered,
            "instruction": inst,
        }

    return {
        "mode": "ai_reasoning",
        "team_synergies": synergies,
        "can_run_full_script": False,
        "source": None,
        "executor": "ai_manual",
        "candidates_considered": candidates_considered,
        "instruction": (
            "索引库暂无可用脚本或攻略：请按固定顺序执行 "
            "lookup_quest_guide -> 阅读游戏内攻略提示 -> lookup_web_guide(quest_name, chapter, enemy_class, hp_per_wave) 查日服攻略 "
            "-> scout_quest/prepare_battle 或 register_party(party, enemy_classes) 核验职阶与色卡配合后再进战。"
        ),
    }


def select_formation_script(
    *,
    enemy_classes: list[str] | None = None,
    shape: str | None = None,
    hp_per_wave: list[int] | None = None,
    query: str | None = None,
    owned_only: bool = True,
    limit: int = 5,
) -> dict:
    """Rank indexed team formations + executable scripts across presets, flows, enemy scripts & BBC templates."""
    ranked: list[dict] = []
    q_norm = _norm(query or "")
    class_tokens = [_norm(c) for c in (enemy_classes or []) if str(c or "").strip()]

    # Keep incomplete teams visible for support planning even with owned_only.
    synergies = team_synergy.lookup(query or "")
    for case in synergies:
        if owned_only and case["missing_from_roster"]:
            continue
        ranked.append({
            "source": "team_synergy", "id": case["id"], "name": case["name"],
            "party": [m["name"] for m in case["frontline"]], "executor": "ai_manual",
            "verified": False, "can_run_full_script": False, "trial_only": True,
            "constraints": case["constraints"], "confidence": case["confidence"],
            "missing": case["missing_from_roster"], "score": 120 if case["missing_from_roster"] else 260,
        })

    # A. Verified enemy scripts matching shape/HP
    if shape:
        for row in enemy_index.lookup(shape, hp_per_wave, include_candidates=True):
            pcheck = _party_owned_stats(row.get("party") or [])
            if owned_only and not pcheck["ready"]:
                continue
            has_cmd = bool(str(row.get("skill_command") or "").strip())
            score = (300 if not row["trial_only"] else 180) + (50 if has_cmd else 0)
            ranked.append({
                "source": "enemy_script",
                "id": row.get("id"),
                "name": row.get("name"),
                "tier": row.get("tier"), "trial_only": row["trial_only"],
                "executor": "execute_enemy_script" if has_cmd else "execute_turn_script",
                "party": row.get("party") or [],
                "ces": row.get("ces") or [],
                "support": row.get("support_criteria") or "",
                "mystic_code": row.get("mystic_code") or "",
                "skill_command": row.get("skill_command") or "",
                "turns": row.get("predicted_turns"),
                "owned_check": pcheck,
                "score": score,
            })

    # B. Saved team presets (data/team_presets.json)
    presets_path = runtime_profile.DATA / "team_presets.json"
    if presets_path.exists():
        try:
            raw = json.loads(presets_path.read_text(encoding="utf-8"))
            items = raw if isinstance(raw, list) else raw.get("presets", raw.get("teams", []))
            if isinstance(items, dict):
                items = [{"slot": k, **(v if isinstance(v, dict) else {"note": str(v)})} for k, v in items.items()]
            for item in items or []:
                if not isinstance(item, dict):
                    continue
                blob = _norm(json.dumps(item, ensure_ascii=False))
                if q_norm and q_norm not in blob:
                    continue
                preset_party = item.get("party") or []
                pcheck = _party_owned_stats(preset_party)
                if owned_only and preset_party and not pcheck["ready"]:
                    continue
                class_bonus = sum(20 for ct in class_tokens if ct in blob)
                ranked.append({
                    "source": "team_preset",
                    "id": str(item.get("slot") or item.get("id") or item.get("name") or ""),
                    "name": item.get("name") or item.get("purpose") or f"队伍槽 {item.get('slot', '?')}",
                    "executor": "farm_battle" if item.get("skill_command") else "preset_party",
                    "party": preset_party,
                    "ces": item.get("ces") or [],
                    "support": item.get("support") or "",
                    "mystic_code": item.get("mystic_code") or "",
                    "skill_command": item.get("skill_command") or "",
                    "purpose": item.get("purpose") or item.get("note") or "",
                    "owned_check": pcheck,
                    "score": 210 + class_bonus + (30 if item.get("skill_command") else 0),
                })
        except (OSError, json.JSONDecodeError):
            pass

    # C. Fixed BBC team templates (executable FGA farm_command)
    lib = team_templates.load_library()
    t_state = team_templates._state()
    for tpl in lib.get("templates", []):
        if tpl.get("status") != "fixed":
            continue
        blob = _norm(json.dumps(tpl, ensure_ascii=False))
        if q_norm and q_norm not in blob:
            continue
        team = tpl.get("team") or {}
        full_party = (team.get("front") or []) + (team.get("back") or [])
        pcheck = _party_owned_stats(full_party, assist_slot=team.get("assist_slot"))
        if owned_only and not pcheck["ready"]:
            continue
        st = t_state.get(tpl.get("id"), {})
        verified = bool(st.get("verified"))
        class_bonus = sum(15 for ct in class_tokens if ct in blob)
        ranked.append({
            "source": "bbc_template",
            "id": tpl.get("id"),
            "name": tpl.get("name"),
            "verified": verified,
            "executor": "farm_battle",
            "party": full_party,
            "assist_slot": team.get("assist_slot"),
            "support": team.get("assist_servant") or "",
            "mystic_code": tpl.get("mystic_code") or "",
            "skill_command": tpl.get("farm_command") or "",
            "owned_check": pcheck,
            "score": (200 if verified else 140) + class_bonus,
        })

    ranked.sort(key=lambda r: r.get("score", 0), reverse=True)
    return {
        "count": len(ranked[:limit]),
        "total_candidates": len(ranked),
        "team_synergies": synergies,
        "formations": ranked[:limit],
        "recommended": ranked[0] if ranked else None,
    }
