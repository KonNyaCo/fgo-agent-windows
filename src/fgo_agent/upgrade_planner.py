"""Servant upgrade-goal -> missing materials -> farming quest & script planner.

Connects the user's servant upgrade targets (``upgrade_plan.py`` / ``board.upgrades()`` or
ad-hoc servant/material requests) to high-efficiency Free Quests and already-indexed
executable scripts (``script_selector.py``), preferring quests that can run 100% by script.
"""
from __future__ import annotations

import re
import unicodedata

from . import account, atlas, board, memory, script_selector, upgrade_plan


def _norm(text: object) -> str:
    decomposed = unicodedata.normalize("NFKD", str(text or ""))
    stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return re.sub(r"\s+", "", stripped).casefold()


# Common Chinese / community aliases -> canonical Atlas English material name.
MATERIAL_ALIASES: dict[str, str] = {
    "凶骨": "Evil Bone",
    "骨头": "Evil Bone",
    "英雄之证": "Proof of Hero",
    "井盖": "Proof of Hero",
    "龙牙": "Dragon Fang",
    "虚影之尘": "Void's Dust",
    "黑灰": "Void's Dust",
    "愚者之锁": "Fool's Chain",
    "锁链": "Fool's Chain",
    "魔术髓液": "Mystic Spinal Fluid",
    "髓液": "Mystic Spinal Fluid",
    "宵哭之铁桩": "Stake of Wailing Night",
    "铁桩": "Stake of Wailing Night",
    "励振火药": "Mystic Gunpowder",
    "火药": "Mystic Gunpowder",
    "万死的毒针": "Deadly Poisonous Needle",
    "毒针": "Deadly Poisonous Needle",
    "凤凰羽毛": "Phoenix Feather",
    "羽毛": "Phoenix Feather",
    "禁断书页": "Forbidden Page",
    "书页": "Forbidden Page",
    "无间齿轮": "Endless Gear",
    "齿轮": "Endless Gear",
    "人工生命体幼体": "Homunculus Baby",
    "八连双晶": "Octuplet Crystals",
    "蛇之宝玉": "Serpent Jewel",
    "蛇眼": "Serpent Jewel",
    "陨蹄铁": "Meteor Horseshoe",
    "蹄铁": "Meteor Horseshoe",
    "世界树之种": "Seed of Yggdrasil",
    "核桃": "Seed of Yggdrasil",
    "鬼魂提灯": "Ghost Lantern",
    "提灯": "Ghost Lantern",
    "大骑士勋章": "Great Knight Medal",
    "勋章": "Great Knight Medal",
    "追忆的贝壳": "Shell of Reminiscence",
    "贝壳": "Shell of Reminiscence",
    "蛮神心脏": "Heart of the Foreign God",
    "心脏": "Heart of the Foreign God",
    "混沌之爪": "Claw of Chaos",
    "龙之逆鳞": "Dragon's Reverse Scale",
    "逆鳞": "Dragon's Reverse Scale",
    "精灵根": "Spirit Root",
    "战马的幼角": "Warhorse's Young Horn",
    "血之泪石": "Tearstone of Blood",
    "黑兽脂": "Black Beast Grease",
    "封魔之灯": "Lamp of Evil-Sealing",
    "智慧之圣甲虫像": "Scarab of Wisdom",
    "咒兽胆石": "Cursed Beast Gallstone",
    "原初产毛": "Primordial Lanugo",
    "奇奇神酒": "Mystic Wine",
    "极光之钢": "Aurora Steel",
    "极光钢": "Aurora Steel",
    "闲古铃": "Soundless Bell",
    "铃铛": "Soundless Bell",
    "祸罪之箭头": "Arrowhead of Malice",
    "光银之冠": "Crown of Radiant Silver",
    "煌星碎片": "Fragment of a Twinkling Star",
    "悠久果实": "Fruit of Eternity",
    "神脉灵子": "Divine Leyline Spiritron",
    "虹之线球": "Rainbow Thread Ball",
    "鬼炎鬼灯": "Oni-Flame Lantern",
    "梦幻鳞粉": "Scales of Fantasy",
    "忘却之灰": "Ashes of Oblivion",
    "黄昏仪式剑": "Ceremonial Blade of Twilight",
    "太阳皮": "Sunscale",
    "黒曜鋭刃": "Obsidian Edge",
    "黑曜锐刃": "Obsidian Edge",
    "qp": "QP",
    "量子": "QP",
}

# High-efficiency classic Free Quests (canonical Atlas material name -> candidate free quests).
# Matches quests dynamically via Atlas quest_index (originalName/name/spot) so quest IDs stay accurate.
MATERIAL_FREE_QUESTS: dict[str, list[dict]] = {
    "Evil Bone": [
        {"war_hint": "Fuyuki", "spot_hint": "X-C", "quest_hint": "Burning Forest", "ap": 4, "note": "冬木 X-C（最高 AP 效率）"},
        {"war_hint": "Fuyuki", "spot_hint": "X-G", "quest_hint": "Stronghold", "ap": 15, "note": "冬木 X-G（单局掉率高）"},
    ],
    "Proof of Hero": [
        {"war_hint": "Okeanos", "spot_hint": "Pirate Ship", "quest_hint": "Pirate Ship", "ap": 12, "note": "俄刻阿诺斯 海盗船"},
        {"war_hint": "America", "spot_hint": "Dallas", "quest_hint": "Dallas", "ap": 17, "note": "北美 达拉斯"},
    ],
    "Dragon Fang": [
        {"war_hint": "Okeanos", "spot_hint": "Island of Wyverns", "quest_hint": "Wyvern", "ap": 14, "note": "俄刻阿诺斯 翼龙之岛"},
        {"war_hint": "America", "spot_hint": "Deming", "quest_hint": "Deming", "ap": 17, "note": "北美 德明"},
    ],
    "Void's Dust": [
        {"war_hint": "America", "spot_hint": "Charlotte", "quest_hint": "Charlotte", "ap": 20, "note": "北美 夏洛特（兼掉井盖）"},
    ],
    "Fool's Chain": [
        {"war_hint": "Camelot", "spot_hint": "Wasteland of Death", "quest_hint": "Wasteland of Death", "ap": 19, "note": "第六章 死之荒野"},
    ],
    "Mystic Spinal Fluid": [
        {"war_hint": "Shinjuku", "spot_hint": "Shinjuku Station", "quest_hint": "Shinjuku Station", "ap": 21, "note": "新宿站"},
    ],
    "Stake of Wailing Night": [
        {"war_hint": "Salem", "spot_hint": "Gallows Hill", "quest_hint": "Gallows Hill", "ap": 21, "note": "塞勒姆 绞刑架之丘"},
    ],
    "Mystic Gunpowder": [
        {"war_hint": "Anastasia", "spot_hint": "Yaga Smolensk", "quest_hint": "Yaga Smolensk", "ap": 21, "note": "2.1 雅嘎·斯摩棱斯克"},
    ],
    "Phoenix Feather": [
        {"war_hint": "Salem", "spot_hint": "Town Hall", "quest_hint": "Town Hall", "ap": 21, "note": "塞勒姆 市政厅"},
        {"war_hint": "Agartha", "spot_hint": "Nightless City", "quest_hint": "Nightless City", "ap": 21, "note": "雅戈泰 不夜城"},
    ],
    "Forbidden Page": [
        {"war_hint": "Shinjuku", "spot_hint": "Shinjuku 2-chome", "quest_hint": "2-chome", "ap": 21, "note": "新宿二丁目"},
        {"war_hint": "London", "spot_hint": "Hyde Park", "quest_hint": "Hyde Park", "ap": 20, "note": "伦敦 海德公园"},
    ],
    "Endless Gear": [
        {"war_hint": "Shinjuku", "spot_hint": "Barrel Tower", "quest_hint": "Barrel Tower", "ap": 21, "note": "新宿 巴雷尔塔"},
        {"war_hint": "America", "spot_hint": "Chicago", "quest_hint": "Chicago", "ap": 21, "note": "北美 芝加哥"},
    ],
    "Great Knight Medal": [
        {"war_hint": "Camelot", "spot_hint": "Royal Castle", "quest_hint": "Royal Castle", "ap": 21, "note": "第六章 王城"},
    ],
    "Shell of Reminiscence": [
        {"war_hint": "Babylonia", "spot_hint": "Observatory", "quest_hint": "Observatory", "ap": 21, "note": "第七章 观测所"},
    ],
    "Heart of the Foreign God": [
        {"war_hint": "Salem", "spot_hint": "Carter Residence", "quest_hint": "Carter", "ap": 21, "note": "塞勒姆 卡特宅邸"},
    ],
    "Aurora Steel": [
        {"war_hint": "Gotterdammerung", "spot_hint": "Castle of Ice", "quest_hint": "Castle of Ice", "ap": 21, "note": "2.2 雪与冰之城"},
    ],
    "Soundless Bell": [
        {"war_hint": "SIN", "spot_hint": "Binhai", "quest_hint": "Binhai", "ap": 21, "note": "2.3 领主府/滨海"},
    ],
    "QP": [
        {"war_hint": "Chaldea Gate", "spot_hint": "Treasure Vault", "quest_hint": "Enter the Treasure Vault", "ap": 40, "note": "迦勒底之门 宝物库极级"},
    ],
}


def canonical_material_name(name: str) -> str:
    s = str(name or "").strip()
    if not s:
        return ""
    if s in MATERIAL_ALIASES:
        return MATERIAL_ALIASES[s]
    low = s.lower()
    if low in MATERIAL_ALIASES:
        return MATERIAL_ALIASES[low]
    return s


def _resolve_atlas_quest(hint: dict) -> dict | None:
    try:
        qlist = atlas.quest_index()
    except Exception:
        return None
    w_hint = _norm(hint.get("war_hint"))
    s_hint = _norm(hint.get("spot_hint"))
    q_hint = _norm(hint.get("quest_hint"))
    for q in qlist:
        w = _norm(q.get("war"))
        s = _norm(q.get("spot"))
        n = _norm(q.get("name"))
        if w_hint and w_hint not in w:
            continue
        if (s_hint and s_hint in s) or (q_hint and q_hint in n):
            return q
    return None


def _current_inventory_counts() -> tuple[dict[int, int], int]:
    """Return ({itemId: num}, qp_have) from the latest capture if available, else ({}, 0)."""
    try:
        tables = account._tables(account.latest_capture())
    except Exception:
        return {}, 0
    items = {int(i["itemId"]): int(i["num"]) for i in tables.get("userItem", []) if "itemId" in i}
    user_game = tables.get("userGame") or []
    qp_have = int(user_game[0].get("qp") or 0) if user_game else 0
    return items, qp_have


def _missing_from_adhoc_servants(servants: list[dict]) -> tuple[list[dict], int]:
    """Compute material needs directly from Atlas for ad-hoc servant upgrade specs,
    subtracting current inventory & QP when an account capture is available."""
    inv_items, qp_have = _current_inventory_counts()
    totals: dict[str, dict] = {}
    qp_total = 0
    for spec in servants:
        query = str(spec.get("servant") or spec.get("name") or spec.get("no") or "").strip()
        if not query:
            continue
        found = atlas.find_servants(query, limit=1)
        if not found:
            continue
        s = found[0]
        mine = memory.owned(s["collectionNo"]) or {}
        cur_asc = int(spec.get("current_ascension", mine.get("ascension", 0)) or 0)
        tgt_asc = max(cur_asc, int(spec.get("ascension", 4) or 0))
        cur_skills = list(spec.get("current_skills") or mine.get("skills") or [1, 1, 1])
        tgt_skills = list(spec.get("skills") or [10, 10, 10])
        steps = board._steps(s.get("ascensionMaterials", {}), cur_asc, tgt_asc)
        for c, g in zip(cur_skills, tgt_skills):
            steps += board._steps(s.get("skillMaterials", {}), int(c or 1), max(int(c or 1), int(g or 1)))
        for step in steps:
            qp_total += int(step.get("qp") or 0)
            for entry in step.get("items", []):
                item = entry.get("item") or {}
                name = str(item.get("name") or "")
                if not name:
                    continue
                item_id = item.get("id")
                have_amt = int(inv_items.get(int(item_id), 0)) if item_id is not None else 0
                row = totals.setdefault(name, {"id": item_id, "name": name, "need": 0, "have": have_amt})
                row["need"] += int(entry.get("amount") or 0)
    missing = [dict(r, missing=max(0, r["need"] - r["have"])) for r in totals.values() if r["need"] > r["have"]]
    missing.sort(key=lambda r: -r["missing"])
    qp_shortage = max(0, qp_total - qp_have)
    return missing, qp_shortage


def plan_upgrade_farming(
    *,
    servants: list[dict] | None = None,
    materials: list[str] | dict[str, int] | None = None,
    max_quests: int = 5,
) -> dict:
    """Given servant upgrade targets (saved or ad-hoc) or missing materials, recommend
    farming quests and select ready-to-run scripts (preferring verified full scripts)."""
    missing: list[dict] = []
    qp_shortage = 0
    source = "saved_upgrade_plan"

    if materials:
        source = "explicit_materials"
        if isinstance(materials, dict):
            for k, v in materials.items():
                cname = canonical_material_name(k)
                if cname:
                    missing.append({"name": cname, "missing": max(1, int(v or 1)), "need": max(1, int(v or 1)), "have": 0})
        else:
            for item in materials:
                cname = canonical_material_name(str(item))
                if cname:
                    missing.append({"name": cname, "missing": 1, "need": 1, "have": 0})
    elif servants:
        source = "adhoc_servants"
        missing, qp_shortage = _missing_from_adhoc_servants(servants)
    else:
        try:
            tables = account._tables(account.latest_capture())
            up = board.upgrades(tables)
            missing = list(up.get("missing") or [])
            qp_info = up.get("qp") or {}
            qp_shortage = max(0, int(qp_info.get("need") or 0) - int(qp_info.get("have") or 0))
            if not up.get("has_plan"):
                return {
                    "ok": False,
                    "source": source,
                    "error": "尚未设置从者养成计划：请先在面板「养成计划」设置目标，或调用 set_upgrade_targets / 传 materials 参数。",
                    "missing_materials": [],
                    "recommended_runs": [],
                }
        except FileNotFoundError:
            targets = upgrade_plan.load_targets()
            if not targets:
                return {
                    "ok": False,
                    "source": source,
                    "error": "尚无账号抓包数据且未设置养成计划：请传入 servants 或 materials 参数（日服可直接传目标材料或从者养成规格）。",
                    "missing_materials": [],
                    "recommended_runs": [],
                }
            source = "saved_upgrade_plan_no_capture"
            adhoc = [{"no": no, **spec} for no, spec in targets.items()]
            missing, qp_shortage = _missing_from_adhoc_servants(adhoc)

    if qp_shortage > 0 and not any(_norm(m.get("name")) == "qp" for m in missing):
        missing.append({"name": "QP", "missing": qp_shortage, "need": qp_shortage, "have": 0})

    saved_farms = board.farms()
    runs_by_key: dict[str, dict] = {}

    for mat in missing:
        mat_name = canonical_material_name(str(mat.get("name") or ""))
        if not mat_name:
            continue
        m_norm = _norm(mat_name)
        m_need = int(mat.get("missing") or 1)

        # 1. Match saved farming plans directly targeting this material (highest priority)
        for fp in saved_farms:
            target = canonical_material_name(str(fp.get("target_item") or ""))
            if not target or (m_norm not in _norm(target) and _norm(target) not in m_norm):
                continue
            qid = fp.get("quest_id")
            key = f"q:{qid}"
            decision = script_selector.select_quest_script(quest_id=qid, quest_name=fp.get("quest_name"))
            rec = runs_by_key.setdefault(key, {
                "quest_id": qid,
                "quest_name": fp.get("quest_name"),
                "source": "saved_farm_plan",
                "target_materials": [],
                "total_missing_weight": 0,
                "can_run_full_script": bool(decision.get("can_run_full_script")),
                "script_decision": decision,
                "note": fp.get("notes") or "已保存对应素材的刷本脚本",
            })
            if mat_name not in rec["target_materials"]:
                rec["target_materials"].append(mat_name)
                rec["total_missing_weight"] += min(m_need, 500)

        # 2. Match curated Free Quests & check if index library already has a script for each
        for hint in MATERIAL_FREE_QUESTS.get(mat_name, []):
            resolved = _resolve_atlas_quest(hint)
            qid = resolved.get("id") if resolved else None
            qname = resolved.get("name") if resolved else hint.get("quest_hint")
            key = f"q:{qid}" if qid else f"hint:{hint.get('war_hint')}:{hint.get('spot_hint')}"
            decision = script_selector.select_quest_script(quest_id=qid, quest_name=qname)
            rec = runs_by_key.setdefault(key, {
                "quest_id": qid,
                "quest_name": qname,
                "war": resolved.get("war") if resolved else hint.get("war_hint"),
                "spot": resolved.get("spot") if resolved else hint.get("spot_hint"),
                "ap": resolved.get("consume") if resolved else hint.get("ap"),
                "source": "free_quest_drop_table",
                "target_materials": [],
                "total_missing_weight": 0,
                "can_run_full_script": bool(decision.get("can_run_full_script")),
                "script_decision": decision,
                "note": hint.get("note") or "",
            })
            if mat_name not in rec["target_materials"]:
                rec["target_materials"].append(mat_name)
                rec["total_missing_weight"] += min(m_need, 500)

    ranked = sorted(
        runs_by_key.values(),
        key=lambda r: (
            bool(r.get("can_run_full_script")),
            len(r.get("target_materials") or []),
            int(r.get("total_missing_weight") or 0),
            -(int(r.get("ap") or 99)),
        ),
        reverse=True,
    )[:max(1, int(max_quests or 5))]

    top = ranked[0] if ranked else None
    if top and top.get("can_run_full_script"):
        next_action = (
            f"优先使用已有全自动脚本刷 {top.get('quest_name')} (quest_id={top.get('quest_id')})，"
            f"目标素材 {', '.join(top.get('target_materials') or [])}；执行器={top['script_decision'].get('executor')}。"
        )
    elif top:
        next_action = (
            f"推荐刷 {top.get('quest_name')} (quest_id={top.get('quest_id')}) 获取 "
            f"{', '.join(top.get('target_materials') or [])}；该关尚无已验证脚本，请先 AI 探索 1 次并自动沉淀/优化脚本。"
        )
    else:
        next_action = "当前缺口素材未命中内置自由本表（可能是活动限定素材或棋子/秘石），请结合活动页/修炼场决定关卡。"

    return {
        "ok": True,
        "source": source,
        "qp_shortage": qp_shortage,
        "missing_materials": missing[:20],
        "recommended_runs": ranked,
        "next_action": next_action,
    }
