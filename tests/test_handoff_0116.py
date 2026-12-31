"""Offline regressions for the 0116 handoff. No live roster, bridge or model calls."""
import asyncio
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from fgo_agent import (
    atlas, board, enemy_index, index_audit, knowledge_index, llm_settings, memory,
    script_selector, script_trace, server, strategy_index, team_synergy, team_templates,
    template_index, windows_actions, windows_runner,
)


@pytest.fixture(autouse=True)
def sandbox(tmp_path, monkeypatch):
    for mod, filename in [
        (strategy_index, "quest_guides.json"), (enemy_index, "enemy_scripts.json"),
        (template_index, "templates.json"), (index_audit, "audit.jsonl"),
        (team_synergy, "team_synergies.json"),
    ]:
        monkeypatch.setattr(mod, "FILE", tmp_path / filename)
        if hasattr(mod, "INDEX_DIR"):
            monkeypatch.setattr(mod, "INDEX_DIR", tmp_path)
    monkeypatch.setattr(template_index, "TEMPLATE_DIR", tmp_path / "templates")
    monkeypatch.setattr(knowledge_index, "INDEX_DIR", tmp_path)
    monkeypatch.setattr(knowledge_index, "CHAPTERS_FILE", tmp_path / "chapters.json")
    monkeypatch.setattr(board, "farms", lambda: [])
    monkeypatch.setattr(team_templates, "load_library", lambda: {})
    monkeypatch.setattr(team_templates, "_state", lambda: {})
    monkeypatch.setattr(script_selector.runtime_profile, "DATA", tmp_path)
    monkeypatch.setattr(memory, "ROSTER", tmp_path / "roster.json")
    monkeypatch.setattr(memory, "goal", lambda: "")
    server.reset_battle_context()
    yield
    server.reset_battle_context()


def test_failed_attempts_cannot_contaminate_a_clear_in_either_order():
    name = "未確認座標X-G"
    def fail():
        return strategy_index.learn_guide(
            quest_name=name, outcome="retreat", verified=True, tried_endgame=True,
            gimmicks=["种子0伤害"], counters=["唯一有效输出"], turn_notes="误判",
            party_plan=["旧队"], used_spells=True, calibration_ratio=0.1)
    assert fail()["verification_status"] == "failure_lesson"
    for payload in (server.lookup_quest_guide(query=name), server.select_quest_script(quest_name=name)):
        assert "failure_lesson" in payload and "未验证" in payload
        assert all(token not in payload for token in ("0伤害", "唯一有效输出", "误判", "旧队", "使用了令咒"))
    assert strategy_index.lookup_guide(query="种子0伤害") == []
    clean = strategy_index.learn_guide(quest_name=name, outcome="cleared", gimmicks=["全体宝具清增援"])
    assert clean["verified"] and clean["calibration_ratio"] is None
    assert clean["gimmicks"] == ["全体宝具清增援"] and not clean["fact_warnings"]
    assert not fail()["verified"]
    updated = strategy_index.lookup_guide(query=name)[0]
    assert updated["verified"] and updated["gimmicks"] == clean["gimmicks"]
    assert len(updated["outcomes"]) == 3 and not updated["party_plan"]
    assert "0伤害" not in server.select_quest_script(quest_name=name)
    assert strategy_index.lookup_guide(quest_id=99999) == []


def test_recommendations_never_register_or_backfill_party(monkeypatch):
    old = {"id": "old", "party": ["旧队"], "ces": ["旧礼装"], "support": "旧助战",
           "mystic_code": "旧制服", "name": "旧脚本", "can_run_full_script": True}
    monkeypatch.setattr(script_selector, "select_quest_script", lambda **kw: old)
    server.select_quest_script(quest_name="X-B")
    assert server._active_party == []
    trace = script_trace.new_trace(start_step=0, clear_epoch=0)
    fight = windows_runner._new_fight_facts(0)
    def observe(name, args, result):
        windows_runner._update_fight_facts(fight, name, args, result, "")
        script_trace.observe(trace, step=len(trace["records"]), tool=name, args=args, result_state=result)

    observe("select_quest_script", {"quest_name": "X-B", "shape": "1", "hp_per_wave": [451430]}, old)
    observe("lookup_enemy_scripts", {"shape": "1"}, {"scripts": [old]})
    observe("prepare_battle", {"party": ["模拟方案"]}, {})
    observe("select_servant", {}, {"indexed_click": {"kind": "servant", "name": "头像"}})
    observe("play_cards", {"cards": [1, 2, 3]}, {"screen": "battle", "battle": {"wave": 1, "turn_in_wave": 1}})
    assert not fight["party"] and fight["quest_name"] == "X-B"
    rec = script_trace.persist_candidate(trace)
    saved = enemy_index.get(rec["id"])
    assert not saved["active"] and saved["extraction"]["party_source"] == "unknown"
    assert not saved["party"] and not saved["ces"] and not saved["support_criteria"]
    assert not saved["mystic_code"] and "旧脚本" not in saved["name"]
    assert not enemy_index.lookup("1", [451430])
    actual = ["汇呆", "C呆", "C呆", "兽艾蕾", "娄希", "玛修"]
    observe("register_party", {"party": actual, "ces": ["黑杯"]}, {"ok": True, "party": actual})
    observe("select_quest_script", {"quest_name": "X-B"}, old)
    assert fight["party"] == actual
    saved = enemy_index.get(script_trace.persist_candidate(trace)["id"])
    assert saved["active"] and saved["extraction"]["party_source"] == "register_party"
    assert saved["party"] == actual and saved["ces"] == ["黑杯"]


def _verified(shape, hp, party):
    row = enemy_index.save_script("通用", shape, hp, party, [], "ab4")
    doc = enemy_index._load()
    next(x for x in doc["scripts"] if x["id"] == row["id"])["tier"] = "verified"
    enemy_index._save(doc)
    return row["id"]


@pytest.mark.parametrize("hp", [[], [451430]])
def test_exact_trial_remains_visible_beside_verified_wildcard(hp):
    memory.ROSTER.write_text('{"1":{"name":"Mash"}}')
    generic = _verified("*", hp, ["Missing"])
    args = {"shape": "1", "hp_per_wave": [451430]}
    before = script_selector.select_quest_script(**args)
    assert not before["can_run_full_script"] and before.get("script_id") != generic
    assert not script_selector.select_quest_script(shape="1")["can_run_full_script"]
    exact = enemy_index.save_script("X-B", "1", [451430], ["Mash"], [], "",
                                    turn_script=[{"wave": 1, "turn_in_wave": 1}])
    result = json.loads(server.lookup_enemy_scripts(**args))
    assert result["recommended"]["id"] == exact["id"] and result["trial_only"]
    sel = script_selector.select_quest_script(**args)
    assert sel["mode"] == "turn_script_trial" and not sel["can_run_full_script"]
    assert all(r["tier"] == "verified" for r in enemy_index.lookup(**args, include_candidates=False))


def test_missing_exact_team_and_direct_quarantined_execution(monkeypatch):
    memory.ROSTER.write_text('{"1":{"name":"Mash"}}')
    sid = _verified("1", [451430], ["Missing"])
    assert not script_selector.select_quest_script(shape="1", hp_per_wave=[451430])["can_run_full_script"]
    assert enemy_index.quarantine_script(sid)
    assert not enemy_index.get(sid)["active"]
    monkeypatch.setattr(server, "_view", lambda st: st)
    for execute in (server.execute_enemy_script, server.execute_turn_script):
        assert "inactive" in str(execute(sid))


@pytest.mark.parametrize("scale", [1, 2 / 3])
def test_solomon_filter_sequence_then_real_portrait_and_index_hit(monkeypatch, scale):
    size = (round(1080 * scale), round(1920 * scale), 3)
    picker = np.random.default_rng(7).integers(0, 256, size, dtype=np.uint8)
    modal = np.full(size, 20, dtype=np.uint8)
    formation = np.full(size, 210, dtype=np.uint8)
    state = SimpleNamespace(frame=picker, screen="support")
    taps = []
    def tap(x, y):
        taps.append((x, y))
        state.frame = state.after
    monkeypatch.setattr(server, "device", lambda: SimpleNamespace(screenshot=lambda: state.frame, tap=tap))
    monkeypatch.setattr(server, "bridge", lambda: SimpleNamespace(call=lambda cmd: {"screen": state.screen}))
    monkeypatch.setattr(server, "_view", lambda st: st)
    monkeypatch.setattr(server.time, "sleep", lambda _: None)
    assert "learning_armed" in server.select_servant("Solomon")
    for x, y, screen, frame in [(1470, 190, "support", modal), (1213, 805, "support", modal),
                                 (1520, 571, "unknown", modal), (1585, 955, "support", picker)]:
        state.after, state.screen = frame, screen
        res = server.tap(round(x * scale), round(y * scale))
        assert "learning_candidate" not in res and "learned_template" not in res
        assert not template_index.list_templates("servant")
    state.after, state.screen = formation, "unknown"
    res = server.tap(round(460 * scale), round(350 * scale))
    assert res["learned_template"]["box"][2:] == [round(112 * scale), round(88 * scale)]
    state.frame, state.screen = picker, "support"
    assert "indexed_click" in server.select_servant("Solomon")
    assert len(template_index.list_templates("servant")) == 1
    assert abs(taps[-1][0] - round(460 * scale)) <= 1


def test_partial_chapter_updates_preserve_unknown_counts_and_seen_progress():
    title = "终章 第2节 原初特异点冬木"
    server.record_chapter_index(title, progress="5/9", next_quest="X-G", notes="历史", take_screenshot=False)
    server.record_chapter_index(title, next_quest="变动坐标点0号", cleared_quests=["X-G"], take_screenshot=False)
    row, = json.loads(server.index_chapters())
    assert row["next_quest"] == "变动坐标点0号" and row["notes"] == "历史"
    assert row["main_count"] is None and row["free_count"] is None
    assert row["quests"][0]["status"] == "cleared"


@pytest.fixture
def synergy():
    case = {
        "id": "test", "quest_name": "变动坐标点0号", "name": "红卡暴击",
        "confidence": "pending_verification", "evidence": "截图", "turn_script": None,
        "frontline": [
            {"name": "梅林", "role": "buffer", "collection_no": 150, "aliases": ["Merlin"]},
            {"name": "超人俄里翁", "role": "dps", "collection_no": 272, "aliases": ["Super Orion"]},
            {"name": "玛修", "role": "survival", "collection_no": 1, "aliases": ["Mash"]},
        ],
        "observation": {"turn": 8, "damage": 360037, "is_np": False},
        "constraints": {"skill_thresholds": [3, 6, 9], "max_charge": 5,
                        "defense_from_charge": 4, "pierce_warning": "贯通"},
        "branches": {key: key for key in ["check_party", "protect", "crit", "reduce_skills",
                                          "check_state", "fallback"]},
    }
    team_synergy.FILE.write_text(json.dumps({"synergies": [case]}), encoding="utf8")
    memory.ROSTER.write_text('{"1": {}, "150": {}, "60": {}}')
    return case["quest_name"]


def test_team_observation_is_searchable_but_never_a_script(synergy):
    assert not team_synergy.lookup("X-G")
    result = script_selector.select_quest_script(quest_name=synergy)
    assert not result["can_run_full_script"]
    case, = result["team_synergies"]
    assert case["missing_from_roster"] == ["超人俄里翁"]
    assert not case["replay_ready"] and case["turn_script"] is None
    assert not case["verified"] and not case["observation"]["is_np"]
    assert json.loads(server.lookup_quest_guide(query=synergy))["team_synergies"]
    assert not script_selector.select_formation_script(query=synergy)["recommended"]
    candidate = script_selector.select_formation_script(query=synergy, owned_only=False)["recommended"]
    assert candidate["executor"] == "ai_manual" and candidate["trial_only"]


def test_party_charge_threshold_and_hand_branches(synergy):
    def decision(**kwargs):
        args = dict(quest_name=synergy, party=["Merlin", "Super Orion", "Mash"],
                    skills_used=1, planned_skills=1, enemy_charge=2, buffs_ready=True, crit_ready=True,
                    cards=[{"card": 4, "type": "buster", "servant_name": "Super Orion"}])
        result = json.loads(server.lookup_team_synergy(**{**args, **kwargs}))
        return result["synergies"][0]["decision"]
    assert decision()["branch"] == "crit"
    assert decision(cards=[])["branch"] == "fallback"
    assert decision(buffs_ready=False)["branch"] == "fallback"
    assert decision(crit_ready=None)["branch"] == "check_state"
    assert decision(enemy_charge=4, enemy_np_up=True)["branch"] == "protect"
    assert decision(party=["Merlin", "Orion", "Mash"])["branch"] == "check_party"
    assert decision(party=["Merlin", "Super Orion", "替补", "Mash"])["branch"] == "check_party"
    d = decision(skills_used=2, planned_skills=7, enemy_charge=3)
    assert d["thresholds_crossed"] == [3, 6, 9] and d["skill_budget_before_trigger"] == 0
    assert d["projected_charge"] == 5 and d["pierce_risk"] and d["defense_priority"]


def test_planner_and_np_estimate_keep_crit_damage_separate(synergy, monkeypatch):
    monkeypatch.setattr(server, "bridge", lambda: SimpleNamespace(call=lambda _: {"screen": "menu"}))
    monkeypatch.setattr(llm_settings, "load_settings", lambda: {"base_url": "mock", "model": "test"})
    seen = []
    def chat(settings, msgs, tools):
        seen.append(msgs[-1]["content"])
        return {"choices": [{"message": {"content": "OK"}}]}
    monkeypatch.setattr(windows_runner, "_chat", chat)
    monkeypatch.setattr(atlas, "find_servants", lambda *a, **k: [{"collectionNo": 272, "lvMax": 90}])
    def no_damage(*args):
        raise ValueError("non-damaging NP")
    monkeypatch.setattr(atlas, "np_damage", no_damage)
    knowledge_index.upsert_chapter("冬木", next_quest=synergy)
    server.plan_battle("计划", quest_name=synergy)
    assert "冬木" in seen[0] and "360037" in seen[0] and "skill_thresholds" in seen[0]
    estimate = server.estimate_np_damage("Super Orion", "saber", "human", quest_name=synergy)
    assert "non-damaging" in estimate and "不计入宝具伤害" in estimate


def test_rehearsal_needs_complete_trace_and_matching_cards(synergy):
    party = ["Merlin", "Super Orion", "Mash"]
    cards = [{"card": 4, "servant_name": "Super Orion", "type": "buster"}]
    trace = [{"turn": i, "act": "", "cards": cards, "nps": [1, 3]} for i in range(1, 9)]
    with pytest.raises(ValueError):
        server.rehearse_team_turn(synergy, party, trace[:-1], 1, cards)
    assert not json.loads(server.rehearse_team_turn(synergy, party, trace, 8, []))["matched"]
    res = json.loads(server.rehearse_team_turn(synergy, party, trace, 8, cards))
    assert res["matched"] and res["cards"] == [4] and not res["can_run_full_script"]


@pytest.mark.parametrize("recovered", [True, False])
def test_act_screen_error_counts_reset_only_after_successful_act(monkeypatch, recovered):
    order = ["act", "act" if recovered else "wait"] * 3
    knowledge_index.upsert_chapter("冬木", next_quest="新节点")
    class MCP:
        n = 0

        async def list_tools(self):
            return []

        async def call_tool(self, name, args):
            self.n += 1
            if self.n % 2:
                raise RuntimeError("not on the battle command screen")
            block = SimpleNamespace(model_dump=lambda: {"type": "text", "text": '{"screen":"battle"}'})
            return SimpleNamespace(content=[block], is_error=False)

    mcp = MCP()
    monkeypatch.setattr(server, "mcp", mcp)
    monkeypatch.setattr(windows_actions, "start_session", lambda *args: None)
    monkeypatch.setattr(windows_actions, "append_event", lambda *args: None)
    monkeypatch.setattr(windows_runner, "_system_prompt", lambda: "sys")
    def chat(settings, messages, tools):
        assert "新节点" in messages[1]["content"]
        if mcp.n == len(order):
            return {"choices": [{"message": {"content": "游戏维护中，已停止。"}}]}
        call = {"id": str(mcp.n), "type": "function",
                "function": {"name": order[mcp.n], "arguments": "{}"}}
        return {"choices": [{"message": {"tool_calls": [call]}}]}
    monkeypatch.setattr(windows_runner, "_chat", chat)
    task = {"id": "t", "kind": "story", "title": "推进主线", "payload": {"war_name": "冬木", "war": 1, "quests": []}}
    run = windows_runner._run_task_async(task, {"model": "mock", "max_steps": 20}, "demo")
    if recovered:
        asyncio.run(run)
        assert mcp.n == 6
    else:
        with pytest.raises(RuntimeError, match="已熔断"):
            asyncio.run(run)
        assert mcp.n == 5
