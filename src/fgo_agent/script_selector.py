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

from . import board, enemy_index, knowledge_index, memory, runtime_profile, strategy_index, support_index, team_templates


def _norm(text: object) -> str:
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(text or ""))).casefold()


def _owned_index() -> tuple[set[str], set[str]]:
    """Return (owned_collection_nos, owned_normalized_names) from local roster.json."""
    entries = memory._load()
    nos = {str(k) for k in entries.keys()}
    names = {_norm(v.get("name")) for v in entries.values() if isinstance(v, dict) and v.get("name")}
    return nos, names


def _is_support_text(name: str) -> bool:
    low = str(name or "").strip().lower()
    return any(tok in low for tok in ("support", "assist", "助战", "好友"))


def _party_owned_stats(party: list[str], assist_slot: int | None = None) -> dict:
    """Measure how many non-support party members exist in the user's roster."""
    nos, names = _owned_index()
    if not nos and not names:
        return {"roster_available": False, "owned_count": 0, "required_count": 0,
                "coverage": None, "missing": []}
    required = []
    for idx, raw in enumerate(party or []):
        name = str(raw or "").strip()
        if not name:
            continue
        if assist_slot is not None and (idx + 1) == int(assist_slot):
            continue
        if _is_support_text(name):
            continue
        # Strip "+ CE" suffixes used in saved farm plans.
        clean = name.split("+", 1)[0].strip()
        required.append(clean)
    if not required:
        return {"roster_available": True, "owned_count": 0, "required_count": 0,
                "coverage": 1.0, "missing": []}
    owned_count = 0
    missing = []
    for member in required:
        m = re.search(r"#?(\d{1,4})\b", member)
        n_norm = _norm(member)
        hit = (m and m.group(1) in nos) or any(n_norm and (n_norm in on or on in n_norm) for on in names)
        if hit:
            owned_count += 1
        else:
            missing.append(member)
    return {
        "roster_available": True,
        "owned_count": owned_count,
        "required_count": len(required),
        "coverage": round(owned_count / len(required), 3),
        "missing": missing,
    }


def _support_ready(support_desc: str) -> dict:
    """Check whether support_index already has a matching template for the required support."""
    desc = str(support_desc or "").strip()
    if not desc:
        return {"indexed": False, "matches": 0}
    entries = support_index.list_entries()
    d_norm = _norm(desc)
    hits = [e for e in entries if _norm(e.get("servant")) and _norm(e.get("servant")) in d_norm]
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
            roster_ok = not (pcheck["roster_available"] and pcheck["coverage"] is not None and pcheck["coverage"] < 1.0)
            return {
                "mode": "full_script" if roster_ok else "script_missing_servants",
                "can_run_full_script": roster_ok,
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
                    if roster_ok
                    else f"命中最优周回方案但当前账号缺少从者 {pcheck['missing']}，请先通过 select_formation_script 寻找可替代编队或人工补位。"
                ),
            }

    # 2. Saved quest farm plan (data/farms/*.json)
    saved_farms = board.farms()
    matched_farm = None
    if quest_id is not None and str(quest_id).strip():
        matched_farm = next((p for p in saved_farms if str(p.get("quest_id")) == str(quest_id)), None)
    if matched_farm is None and quest_name:
        qn = _norm(quest_name)
        matched_farm = next(
            (p for p in saved_farms if qn and qn in _norm(p.get("quest_name") or "")),
            None,
        )
    if matched_farm and str(matched_farm.get("skill_command") or "").strip():
        verified = bool(matched_farm.get("verified", True))
        candidates_considered.append({"source": "saved_farm", "quest_id": matched_farm.get("quest_id"),
                                      "verified": verified, "turns": matched_farm.get("turns")})
        if verified or include_candidates:
            sup_info = _support_ready(matched_farm.get("support") or "")
            pcheck = _party_owned_stats(matched_farm.get("party") or [])
            roster_ok = not (pcheck["roster_available"] and pcheck["coverage"] is not None and pcheck["coverage"] < 1.0)
            can_run = verified and roster_ok
            return {
                "mode": ("full_script" if can_run else ("script_missing_servants" if not roster_ok else "script_trial")),
                "can_run_full_script": can_run,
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
                    if roster_ok
                    else f"命中已保存周回计划但当前账号缺少从者 {pcheck['missing']}，请先通过 select_formation_script 寻找可替代编队。"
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
        if rows:
            top = rows[0]
            has_cmd = bool(str(top.get("skill_command") or "").strip())
            has_turn_script = bool(top.get("turn_script"))
            is_verified = top.get("tier") == "verified"
            sup_info = _support_ready(top.get("support_criteria") or "")
            if has_cmd:
                return {
                    "mode": "full_script" if is_verified else "script_trial",
                    "can_run_full_script": is_verified,
                    "source": "enemy_script",
                    "executor": "execute_enemy_script",
                    "script_id": top.get("id"),
                    "name": top.get("name"),
                    "tier": top.get("tier"),
                    "shape": top.get("shape"),
                    "hp_per_wave": top.get("hp_per_wave"),
                    "skill_command": top.get("skill_command"),
                    "party": top.get("party") or [],
                    "ces": top.get("ces") or [],
                    "support": top.get("support_criteria") or "",
                    "mystic_code": top.get("mystic_code") or "",
                    "predicted_turns": top.get("predicted_turns"),
                    "why_selected": top.get("why_selected"),
                    "support_template": sup_info,
                    "party_check": _party_owned_stats(top.get("party") or []),
                    "instruction": (
                        "已命中敌阵索引脚本：直接按 party/ces/support 入场，在战斗画面调用 "
                        f"execute_enemy_script({top.get('id')!r}) 整场自动执行，禁止逐回合手操。"
                    ),
                }
            if has_turn_script:
                return {
                    "mode": "turn_script_trial",
                    "can_run_full_script": False,
                    "source": "enemy_script",
                    "executor": "execute_turn_script",
                    "script_id": top.get("id"),
                    "name": top.get("name"),
                    "tier": top.get("tier"),
                    "party": top.get("party") or [],
                    "ces": top.get("ces") or [],
                    "support": top.get("support_criteria") or "",
                    "mystic_code": top.get("mystic_code") or "",
                    "predicted_turns": top.get("predicted_turns"),
                    "why_selected": top.get("why_selected"),
                    "instruction": (
                        "命中候选回合脚本：入场后调用 "
                        f"execute_turn_script({top.get('id')!r}) 试验回放；若能精简为纯宝具轴则用 "
                        "update_and_optimize_script 升级为 FGA 全自动脚本。"
                    ),
                }

    # 4. Stored story / boss walkthrough guide (including failure lessons & external_unverified)
    guides = strategy_index.lookup_guide(quest_id=quest_id, query=quest_name, limit=3)
    if guides:
        top_g = guides[0]
        vstat = str(top_g.get("verification_status") or "")
        if vstat == "failure_lesson":
            inst = (
                "尚无可复用的全自动周回脚本，但命中了本关【历史失败教训/陷阱记录】（unverified）："
                "请先阅读其中的撤退原因与机制陷阱，必要时用 lookup_web_guide 查日服攻略并重建克制编队，避免重蹈覆辙。"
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
            "guide": top_g,
            "other_guides": len(guides) - 1,
            "candidates_considered": candidates_considered,
            "instruction": inst,
        }

    return {
        "mode": "ai_reasoning",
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

    # A. Verified enemy scripts matching shape/HP
    if shape:
        for row in enemy_index.lookup(shape, hp_per_wave, include_candidates=True):
            pcheck = _party_owned_stats(row.get("party") or [])
            if owned_only and pcheck["roster_available"] and pcheck["coverage"] is not None and pcheck["coverage"] < 1.0:
                continue
            has_cmd = bool(str(row.get("skill_command") or "").strip())
            score = (300 if row.get("tier") == "verified" else 180) + (50 if has_cmd else 0)
            ranked.append({
                "source": "enemy_script",
                "id": row.get("id"),
                "name": row.get("name"),
                "tier": row.get("tier"),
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
                if owned_only and preset_party and pcheck["roster_available"] and pcheck["coverage"] is not None and pcheck["coverage"] < 1.0:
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
        full_party = [x for x in (team.get("front") or []) + (team.get("back") or []) if x]
        pcheck = _party_owned_stats(full_party, assist_slot=team.get("assist_slot"))
        if owned_only and pcheck["roster_available"] and pcheck["coverage"] is not None and pcheck["coverage"] < 1.0:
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
        "formations": ranked[:limit],
        "recommended": ranked[0] if ranked else None,
    }
