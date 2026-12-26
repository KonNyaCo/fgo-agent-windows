"""Regression tests for v0.8.0 core fixes and 6-pillar workflow features.

Covers:
  - llm_settings SSRF / saved API-key origin isolation
  - api._guard_mutation CSRF / Origin / Content-Type guard
  - support_index >= skill matching and resolution scaling
  - enemy_index upward HP safety cap (+5%), enrich_script, and optimize_or_update
  - script_trace NP + filler face-card compilation to native FGA farm_command
  - strategy_index structured quest walkthrough guide learning
  - script_selector script-first priority resolution
  - upgrade_planner material alias + saved-script priority selection
  - windows_runner Issue-2 deterministic final-report validator
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))


def test_llm_settings_same_origin_key_guard(tmp_path, monkeypatch):
    from fgo_agent import llm_settings

    global_cfg = tmp_path / "global_llm.json"
    acct_cfg = tmp_path / "acct_llm.json"
    monkeypatch.setattr(llm_settings, "GLOBAL_SETTINGS", global_cfg)
    monkeypatch.setattr(llm_settings, "SETTINGS", acct_cfg)
    for env in ("FGO_LLM_BASE_URL", "FGO_LLM_API_KEY", "FGO_LLM_MODEL", "FGO_LLM_PLANNER_MODEL"):
        monkeypatch.delenv(env, raising=False)

    llm_settings.save_settings({
        "base_url": "https://api.trusted.example/v1",
        "api_key": "sk-secret-key-1234",
        "model": "gpt-4o",
        "planner_model": "o3",
    })

    captured_headers = []

    class _FakeResp:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return json.dumps({"data": [{"id": "gpt-4o"}]}).encode("utf-8")

    def fake_urlopen(req, timeout=25):
        captured_headers.append(dict(req.header_items()))
        return _FakeResp()

    monkeypatch.setattr(llm_settings.urlrequest, "urlopen", fake_urlopen)

    # Same origin: saved API key IS forwarded
    llm_settings.fetch_models("https://api.trusted.example/v1", None)
    assert captured_headers[-1].get("Authorization") == "Bearer sk-secret-key-1234"

    # Different origin without explicit api_key: saved API key MUST NOT be leaked
    llm_settings.fetch_models("https://evil.attacker.example/v1", None)
    assert "Authorization" not in captured_headers[-1]


def test_support_index_skills_minimum_and_scaling():
    from fgo_agent import support_index

    entry = {
        "servant": "Altria Caster",
        "ce": "Chaldea Lunchtime",
        "level": 90,
        "skills": [10, 10, 10],
        "np_level": 2,
    }
    assert support_index.matches(entry, "Altria Caster", "Lunchtime", 90, [1, 10, 1], 1)
    assert not support_index.matches(entry, "Altria Caster", "Lunchtime", 90, [10, 10, 10], 3)
    assert not support_index.matches({**entry, "skills": [8, 10, 10]}, "Altria Caster", None, 90, [10, 10, 1], 1)

    # Resolution scaling from 1920x1080 -> 1280x720
    cx, cy = support_index.tab_center("caster", 1280, 720)
    assert 440 <= cx <= 465 and 115 <= cy <= 125


def test_enemy_index_upward_hp_cap_and_optimize_update(tmp_path, monkeypatch):
    from fgo_agent import enemy_index, index_audit

    idx_dir = tmp_path / "index"
    monkeypatch.setattr(enemy_index, "INDEX_DIR", idx_dir)
    monkeypatch.setattr(enemy_index, "FILE", idx_dir / "enemy_scripts.json")
    monkeypatch.setattr(index_audit, "INDEX_DIR", idx_dir)
    monkeypatch.setattr(index_audit, "FILE", idx_dir / "audit.jsonl")

    s = enemy_index.save_script(
        name="3-3-3 bone",
        shape="3-3-3",
        hp_per_wave=[30000, 60000, 120000],
        party=["Castoria", "Castoria", "Spishtar"],
        ces=["", "", "Black Grail"],
        skill_command="ab3c4,#,de3f5,#,j6",
        predicted_turns=4,
    )
    enemy_index.record_result(s["id"], True, actual_turns=4)
    enemy_index.record_result(s["id"], True, actual_turns=4)

    # +20% higher HP must be rejected (cap is <= +5%)
    assert enemy_index.lookup("3-3-3", [30000, 60000, 144000]) == []
    # +3% higher HP or -15% lower HP still matches
    assert len(enemy_index.lookup("3-3-3", [30000, 60000, 123000])) == 1
    assert len(enemy_index.lookup("3-3-3", [26000, 52000, 105000])) == 1

    # Enrich candidate metadata
    cand = enemy_index.save_script(
        name="auto-3-3-3",
        shape="3-3-3",
        hp_per_wave=[30000, 60000, 120000],
        party=[],
        ces=[],
        skill_command="",
        candidate_kind="turn_script",
        turn_script=[{"wave": 1, "turn_in_wave": 1, "act": "a", "nps": [1], "cards": [1, 2]}],
    )
    enriched = enemy_index.enrich_script(cand["id"], party=["A", "B", "C"], support_criteria="Castoria")
    assert enriched is not None and enriched["party"] == ["A", "B", "C"]

    # Optimize & update with a strictly better 3T native farm_command
    opt = enemy_index.optimize_or_update(
        name="3-3-3 bone 3T",
        shape="3-3-3",
        hp_per_wave=[30000, 60000, 120000],
        party=["Castoria", "Castoria", "Spishtar"],
        ces=["", "", "Black Grail"],
        skill_command="abc4,#,def5,#,j6",
        actual_turns=3,
    )
    assert opt["ok"] is True
    assert opt["optimized"] is True
    assert cand["id"] in opt["superseded"]


def test_script_trace_compiles_np_plus_filler_cards():
    from fgo_agent import script_trace

    turns = [
        {"wave": 1, "turn_in_wave": 1, "act": "ab1", "nps": [1], "cards": [2, 4], "cards_before_np": 0},
        {"wave": 2, "turn_in_wave": 1, "act": "de1", "nps": [1], "cards": [1, 3], "cards_before_np": 0},
        {"wave": 3, "turn_in_wave": 1, "act": "j", "nps": [1], "cards": [2, 5], "cards_before_np": 0},
    ]
    cmd, reason = script_trace.build_farm_command(turns)
    assert cmd == "ab14,#,de14,#,j4"
    assert reason == ""

    # Pure face-card wave still stays turn_script
    crit_turns = [
        {"wave": 1, "turn_in_wave": 1, "act": "a", "nps": [], "cards": [1, 2, 3], "cards_before_np": 0},
    ]
    cmd2, reason2 = script_trace.build_farm_command(crit_turns)
    assert cmd2 is None and "无宝具" in reason2


def test_strategy_index_and_script_selector_priority(tmp_path, monkeypatch):
    from fgo_agent import board, enemy_index, knowledge_index, memory, script_selector, strategy_index, support_index, team_templates

    idx_dir = tmp_path / "index"
    monkeypatch.setattr(knowledge_index, "INDEX_DIR", idx_dir)
    monkeypatch.setattr(knowledge_index, "FLOWS_FILE", idx_dir / "flows.json")
    monkeypatch.setattr(strategy_index, "INDEX_DIR", idx_dir)
    monkeypatch.setattr(strategy_index, "FILE", idx_dir / "quest_guides.json")
    monkeypatch.setattr(enemy_index, "INDEX_DIR", idx_dir)
    monkeypatch.setattr(enemy_index, "FILE", idx_dir / "enemy_scripts.json")
    monkeypatch.setattr(support_index, "INDEX_DIR", idx_dir)
    monkeypatch.setattr(support_index, "FILE", idx_dir / "supports.json")
    monkeypatch.setattr(board, "FARMS", tmp_path / "farms")
    monkeypatch.setattr(memory, "ROSTER", tmp_path / "roster.json")
    monkeypatch.setattr(team_templates, "LIBRARY", tmp_path / "bbc.json")
    monkeypatch.setattr(team_templates, "RESULTS", tmp_path / "bbc_res.json")

    # 1. With only a guide -> ai_reasoning_with_guide
    strategy_index.learn_guide(
        quest_id=940001,
        quest_name="Boss Fight",
        gimmicks=["Break bar 1: buff block"],
        counters=["Remove debuffs"],
        outcome="win",
    )
    res1 = script_selector.select_quest_script(quest_id=940001, quest_name="Boss Fight")
    assert res1["mode"] == "ai_reasoning_with_guide"
    assert res1["can_run_full_script"] is False

    # 2. Once a verified flow is recorded -> full_script takes priority!
    knowledge_index.record_flow(
        940001,
        party=["Altria Caster", "Space Ishtar"],
        skill_command="abc4,#,def5,#,j6",
        turns=3,
        outcome="success",
    )
    res2 = script_selector.select_quest_script(quest_id=940001, quest_name="Boss Fight")
    assert res2["mode"] == "full_script"
    assert res2["can_run_full_script"] is True
    assert res2["executor"] == "farm_battle"


def test_upgrade_planner_prefers_saved_script(tmp_path, monkeypatch):
    from fgo_agent import board, enemy_index, knowledge_index, memory, support_index, upgrade_planner

    farms_dir = tmp_path / "farms"
    farms_dir.mkdir(parents=True, exist_ok=True)
    (farms_dir / "10001.json").write_text(
        json.dumps({
            "quest_id": 10001,
            "quest_name": "Fuyuki X-C",
            "target_item": "Evil Bone",
            "party": ["Arash", "Castoria"],
            "support": "Castoria",
            "skill_command": "a4,#,b5,#,c6",
            "turns": 3,
            "verified": True,
        }),
        encoding="utf-8",
    )
    idx_dir = tmp_path / "index"
    monkeypatch.setattr(board, "FARMS", farms_dir)
    monkeypatch.setattr(knowledge_index, "INDEX_DIR", idx_dir)
    monkeypatch.setattr(knowledge_index, "FLOWS_FILE", idx_dir / "flows.json")
    monkeypatch.setattr(enemy_index, "INDEX_DIR", idx_dir)
    monkeypatch.setattr(enemy_index, "FILE", idx_dir / "enemy_scripts.json")
    monkeypatch.setattr(support_index, "INDEX_DIR", idx_dir)
    monkeypatch.setattr(support_index, "FILE", idx_dir / "supports.json")
    monkeypatch.setattr(memory, "ROSTER", tmp_path / "roster.json")
    monkeypatch.setattr(upgrade_planner, "_resolve_atlas_quest", lambda hint: None)

    plan = upgrade_planner.plan_upgrade_farming(materials={"凶骨": 45})
    assert plan["ok"] is True
    assert plan["recommended_runs"][0]["quest_id"] == 10001
    assert plan["recommended_runs"][0]["can_run_full_script"] is True


def test_windows_runner_issue2_final_report_validator():
    from fgo_agent import windows_runner

    ledger = {
        "previous_party_names": ["安徒生", "玉藻前", "孔明"],
        "last_active_fight": {
            "quest_id": 999,
            "party": ["汇呆", "C呆", "雨之魔女梣"],
            "max_field_servants": 3,
        },
        "current_fight": {"party": [], "max_field_servants": 0},
    }
    bad = "本场战斗我方6名从者（安徒生、玉藻前、孔明等）顺利通关。"
    violations = windows_runner._validate_final_report(bad, ledger)
    assert len(violations) == 2

    good = "本场3人编队（汇呆、C呆、雨之魔女梣）3回合稳定通关。"
    assert windows_runner._validate_final_report(good, ledger) == []


def test_api_guard_mutation_blocks_cross_origin():
    from fgo_agent import api

    req_bad_origin = SimpleNamespace(headers={"host": "127.0.0.1:8765", "origin": "https://evil.example", "content-type": "application/json"})
    resp = api._guard_mutation(req_bad_origin, require_json=True)
    assert resp is not None and resp.status_code == 403

    req_bad_ct = SimpleNamespace(headers={"host": "127.0.0.1:8765", "origin": "http://127.0.0.1:8765", "content-type": "text/plain"})
    resp2 = api._guard_mutation(req_bad_ct, require_json=True)
    assert resp2 is not None and resp2.status_code == 415

    req_ok = SimpleNamespace(headers={"host": "127.0.0.1:8765", "origin": "http://127.0.0.1:8765", "content-type": "application/json"})
    assert api._guard_mutation(req_ok, require_json=True) is None


def test_windows_runner_settlement_across_unknown_to_menu():
    from fgo_agent import windows_runner

    # Story/boss clear: play_cards -> unknown -> advance -> menu (saw_result=True)
    c1 = windows_runner._detect_settlement(
        "advance",
        {"timeout": 120},
        json.dumps({"screen": "menu", "saw_result": True}),
        {"screen": "menu", "saw_result": True},
        in_battle_session=True,
        battle_saw_withdraw=False,
        battle_saw_result=False,
        manual_actions=19,
        battle_settled_in_epoch=False,
    )
    assert c1 == 1

    # Defeat / withdraw -> menu must NOT be counted as a clear
    c2 = windows_runner._detect_settlement(
        "advance",
        {"timeout": 120},
        json.dumps({"screen": "menu", "saw_result": False}),
        {"screen": "menu", "saw_result": False},
        in_battle_session=True,
        battle_saw_withdraw=True,
        battle_saw_result=False,
        manual_actions=5,
        battle_settled_in_epoch=False,
    )
    assert c2 == 0

    # Duplicate settlement via record_flow_index after advance already settled must return 0
    c3 = windows_runner._detect_settlement(
        "record_flow_index",
        {"outcome": "success"},
        json.dumps({"quest_id": 12345}),
        {"quest_id": 12345},
        in_battle_session=False,
        battle_saw_withdraw=False,
        battle_saw_result=False,
        manual_actions=0,
        battle_settled_in_epoch=True,
    )
    assert c3 == 0


def test_windows_runner_final_report_validator_regressions():
    from fgo_agent import windows_runner

    # Exact wording from legacy incident 5d11941a ("我方 6 人只剩 ...") must be caught
    ledger_3 = {
        "previous_party_names": ["安徒生", "玉藻前", "孔明"],
        "last_active_fight": {
            "quest_id": 4000602,
            "party": ["玛修", "汇呆", "光之高扬斯卡娅"],
            "max_field_servants": 3,
        },
        "current_fight": {"party": [], "max_field_servants": 0},
    }
    legacy_bad = "我方 6 人只剩 光之高扬斯卡娅（HP 352），玛修、汇呆、安徒生、玉藻前、孔明都已经阵亡。"
    violations = windows_runner._validate_final_report(legacy_bad, ledger_3)
    assert len(violations) == 2

    # Manual UI 6-servant fight without prepare_battle (party=[], max_field=3) must NOT false-positive
    ledger_manual_6 = {
        "previous_party_names": [],
        "last_active_fight": {
            "quest_id": None,
            "party": [],
            "max_field_servants": 3,
        },
        "current_fight": {"party": [], "max_field_servants": 0},
    }
    valid_6 = "本场我方6名从者 19 回合击败 BOSS，无令咒无圣晶石。"
    assert windows_runner._validate_final_report(valid_6, ledger_manual_6) == []


def test_server_select_servant_learning_guards(monkeypatch):
    import numpy as np
    from fgo_agent import server, template_index

    # Filter button at (1465, 197) on 1920x1080 must be outside picker card grid
    assert server._in_picker_card_grid(1465, 197, 1920, 1080) is False
    # Real servant card portrait at (1071, 400) must be inside picker card grid
    assert server._in_picker_card_grid(1071, 400, 1920, 1080) is True

    stale_frame = np.full((1080, 1920, 3), 20, dtype=np.uint8)
    filtered_frame = np.full((1080, 1920, 3), 80, dtype=np.uint8)
    formation_frame = np.full((1080, 1920, 3), 200, dtype=np.uint8)

    state_box = {"frame": stale_frame, "after_frame": formation_frame, "screen": "support", "tapped": False}
    recorded: list[dict] = []

    class _FakeDev:
        def screenshot(self):
            return state_box["after_frame"] if state_box["tapped"] else state_box["frame"]

        def tap(self, x, y):
            state_box["tapped"] = True

    class _FakeBridge:
        def call(self, cmd, **kwargs):
            return {"screen": state_box["screen"]}

    def fake_record(kind, name, image, x0, y0, cw, ch, *args, **kwargs):
        recorded.append({"kind": kind, "name": name, "mean": float(image.mean()), "box": [x0, y0, cw, ch]})
        return {"id": "servant-test"}

    monkeypatch.setattr(server, "device", lambda: _FakeDev())
    monkeypatch.setattr(server, "bridge", lambda: _FakeBridge())
    monkeypatch.setattr(server, "_view", lambda st=None, acted=True: [json.dumps(st or {}, ensure_ascii=False)])
    monkeypatch.setattr(server.time, "sleep", lambda _: None)
    monkeypatch.setattr(template_index, "record", fake_record)

    server._arm_learning("servant", "卢希", stale_frame, armed_screen="support")

    # 1. Tap filter button (1465, 197) -> modal pops up (big diff) but screen stays "support": MUST NOT learn!
    state_box.update({"frame": stale_frame, "after_frame": formation_frame, "screen": "support", "tapped": False})
    res1 = json.loads(server.tap(1465, 197, wait=0)[0])
    assert "learned_template" not in res1
    assert recorded == []
    assert server._learn_pending is not None

    # 2. Tap inside card grid while screen still stays "support": MUST NOT persist yet
    state_box.update({"frame": filtered_frame, "after_frame": formation_frame, "screen": "support", "tapped": False})
    res2 = json.loads(server.tap(1071, 400, wait=0)[0])
    assert "learned_template" not in res2
    assert recorded == []

    # 3. Tap real servant portrait after filtering -> exits picker (screen="unknown"): learns from FRESH frame!
    state_box.update({"frame": filtered_frame, "after_frame": formation_frame, "screen": "unknown", "tapped": False})
    res3 = json.loads(server.tap(1071, 400, wait=0)[0])
    assert "learned_template" in res3
    assert len(recorded) == 1
    assert recorded[0]["mean"] == 80.0  # cropped from fresh filtered_frame, NOT stale_frame (20.0)
    assert recorded[0]["box"][2:] == [112, 88]
    assert "verify_hint" in res3["learned_template"]
    assert server._learn_pending is None


def test_upgrade_planner_adhoc_inventory_and_diacritics(monkeypatch):
    from fgo_agent import atlas, memory, upgrade_planner

    # Diacritic folding: Gotterdammerung matches Götterdämmerung
    assert upgrade_planner._norm("Gotterdammerung") == upgrade_planner._norm("Götterdämmerung")

    fake_svt = {
        "collectionNo": 999,
        "name": "Test Servant",
        "ascensionMaterials": {
            "0": {"qp": 100000, "items": [{"item": {"id": 6501, "name": "Evil Bone"}, "amount": 10}]},
        },
        "skillMaterials": {
            "1": {"qp": 200000, "items": [{"item": {"id": 6502, "name": "Proof of Hero"}, "amount": 5}]},
        },
    }
    monkeypatch.setattr(atlas, "find_servants", lambda q, limit=1: [fake_svt])
    monkeypatch.setattr(memory, "owned", lambda no: {"ascension": 0, "skills": [1, 1, 1]})
    # Already own 15 Evil Bone (>=10) and 2 Proof of Hero (<5), plus 500k QP (>=300k)
    monkeypatch.setattr(upgrade_planner, "_current_inventory_counts", lambda: ({6501: 15, 6502: 2}, 500000))

    missing, qp_shortage = upgrade_planner._missing_from_adhoc_servants([
        {"servant": "Test Servant", "ascension": 1, "skills": [2, 1, 1]},
    ])
    names = {m["name"]: m["missing"] for m in missing}
    assert "Evil Bone" not in names  # already satisfied by inventory!
    assert names.get("Proof of Hero") == 3
    assert qp_shortage == 0


def test_script_selector_blocks_missing_servants(tmp_path, monkeypatch):
    from fgo_agent import board, enemy_index, knowledge_index, memory, script_selector, strategy_index, support_index

    idx_dir = tmp_path / "index"
    roster_file = tmp_path / "roster.json"
    roster_file.write_text(json.dumps({"284": {"name": "Altria Caster"}}), encoding="utf-8")
    monkeypatch.setattr(knowledge_index, "INDEX_DIR", idx_dir)
    monkeypatch.setattr(knowledge_index, "FLOWS_FILE", idx_dir / "flows.json")
    monkeypatch.setattr(strategy_index, "INDEX_DIR", idx_dir)
    monkeypatch.setattr(strategy_index, "FILE", idx_dir / "quest_guides.json")
    monkeypatch.setattr(enemy_index, "INDEX_DIR", idx_dir)
    monkeypatch.setattr(enemy_index, "FILE", idx_dir / "enemy_scripts.json")
    monkeypatch.setattr(support_index, "INDEX_DIR", idx_dir)
    monkeypatch.setattr(support_index, "FILE", idx_dir / "supports.json")
    monkeypatch.setattr(board, "FARMS", tmp_path / "farms")
    monkeypatch.setattr(memory, "ROSTER", roster_file)

    knowledge_index.record_flow(
        940099,
        party=["Altria Caster", "Space Ishtar"],
        skill_command="abc4,#,def5,#,j6",
        turns=3,
        outcome="success",
    )
    res = script_selector.select_quest_script(quest_id=940099)
    assert res["can_run_full_script"] is False
    assert res["mode"] == "script_missing_servants"
    assert "Space Ishtar" in res["party_check"]["missing"]


def test_index_maintenance_quest_guide_rollback(tmp_path, monkeypatch):
    from fgo_agent import index_audit, index_maintenance, strategy_index

    idx_dir = tmp_path / "index"
    monkeypatch.setattr(strategy_index, "INDEX_DIR", idx_dir)
    monkeypatch.setattr(strategy_index, "FILE", idx_dir / "quest_guides.json")
    monkeypatch.setattr(index_audit, "INDEX_DIR", idx_dir)
    monkeypatch.setattr(index_audit, "FILE", idx_dir / "audit.jsonl")

    g1 = strategy_index.learn_guide(quest_name="冬木第2战", gimmicks=["开场减伤"], turn_notes="v1")
    strategy_index.learn_guide(quest_name="冬木第2战", gimmicks=["开场减伤", "破血加防"], turn_notes="v2")
    revs = index_maintenance.list_index_revisions("quest_guide", g1["id"])
    assert len(revs) >= 2
    rb = index_maintenance.rollback_index("quest_guide", g1["id"], 1)
    assert rb["ok"] is True
    assert rb["restored"]["turn_notes"] == "v1"


def test_script_trace_recovers_from_missing_pre_battle_and_transients():
    from fgo_agent import script_trace

    trace = script_trace.new_trace(start_step=1, clear_epoch=0, task_title="X-A 复现")
    # 1. Opening act with NO prior battle state (pre_wave/pre_turn=None), act itself returns W1T1
    script_trace.observe(
        trace, step=1, tool="act", args={"command": "ac2"},
        result_state={"screen": "battle", "battle": {"wave": 1, "turn_in_wave": 1, "servants": {"1": 1, "2": 2, "3": 3}}},
    )
    # 2. T1 play_cards returns death_animation (transient screen must NOT wipe last_battle!)
    script_trace.observe(
        trace, step=2, tool="play_cards", args={"cards": [1, 2], "nps": [2]},
        result_state={"screen": "death_animation"},
    )
    # 3. T2 skipped look/act after death_animation: direct open_cards + play_cards
    script_trace.observe(
        trace, step=3, tool="open_cards", args={},
        result_state={"screen": "cards"},
    )
    script_trace.observe(
        trace, step=4, tool="play_cards", args={"cards": [3, 4, 5], "nps": []},
        result_state={"screen": "battle", "battle": {"wave": 1, "turn_in_wave": 3, "servants": {"1": 1, "2": 2}}},
    )
    # 4. T3 play_cards -> withdraw -> tap continue ("unknown") -> T4 act returns W1T4
    script_trace.observe(
        trace, step=5, tool="play_cards", args={"cards": [1, 2, 3], "nps": []},
        result_state={"screen": "withdraw"},
    )
    script_trace.observe(
        trace, step=6, tool="tap", args={"x": 1310, "y": 650},
        result_state={"screen": "unknown"},
    )
    script_trace.observe(
        trace, step=7, tool="act", args={"command": "dgh"},
        result_state={"screen": "battle", "battle": {"wave": 1, "turn_in_wave": 4, "servants": {"1": 1, "2": 2, "3": 3}}},
    )
    script_trace.observe(
        trace, step=8, tool="play_cards", args={"cards": [], "nps": [1, 2, 3]},
        result_state={"screen": "menu", "saw_result": True},
    )

    cand = script_trace.extract_candidate(trace)
    assert cand["predicted_turns"] == 4
    turns = [(t["wave"], t["turn_in_wave"]) for t in cand["turn_script"]]
    assert turns == [(1, 1), (1, 2), (1, 3), (1, 4)]
    assert cand["extraction"]["saw_withdraw"] is True
    assert any("withdraw" in w for w in cand["extraction"]["warnings"])


def test_strategy_index_blocks_verified_on_continue_and_warnings(tmp_path, monkeypatch):
    from fgo_agent import strategy_index

    idx_dir = tmp_path / "index"
    monkeypatch.setattr(strategy_index, "INDEX_DIR", idx_dir)
    monkeypatch.setattr(strategy_index, "FILE", idx_dir / "quest_guides.json")

    # Even if the caller passes verified=True, leyline-stone continue MUST stay verified=False
    g1 = strategy_index.learn_guide(
        quest_name="终章 X-A",
        gimmicks=["3条血条"],
        turn_notes="18回合通关，用了2个灵脉石续关",
        outcome="cleared_with_2_leyline_stones",
        verified=True,
    )
    assert g1["verified"] is False
    assert g1["verification_status"] == "unverified_continue"
    assert g1["fact_warnings"]

    # Fact warning from runner also prevents verified=True
    g2 = strategy_index.learn_guide(
        quest_name="终章 X-C",
        gimmicks=["无礼装槽(锁定)"],
        turn_notes="23回合通关",
        outcome="cleared",
        verified=True,
        fact_warnings=["实际观测为 15 回合"],
    )
    assert g2["verified"] is False
    assert g2["verification_status"] == "unverified_fact_warning"

    # Genuine clean clear with no warnings is allowed to be verified=True
    g3 = strategy_index.learn_guide(
        quest_name="终章 X-C 核验版",
        gimmicks=["3阶段暗匿者"],
        turn_notes="15回合通关",
        outcome="cleared",
    )
    assert g3["verified"] is True
    assert g3["verification_status"] == "verified_clean_clear"


def test_template_index_delete_and_relabel(tmp_path, monkeypatch):
    import numpy as np
    from fgo_agent import template_index

    idx_dir = tmp_path / "index"
    monkeypatch.setattr(template_index, "INDEX_DIR", idx_dir)
    monkeypatch.setattr(template_index, "FILE", idx_dir / "templates.json")
    monkeypatch.setattr(template_index, "TEMPLATE_DIR", idx_dir / "templates")

    img = np.full((1080, 1920, 3), 120, dtype=np.uint8)
    rec = template_index.record("servant", "汇呆", img, 800, 320, 112, 88)
    tid = rec["id"]
    assert (idx_dir / rec["template"]).is_file()

    # Relabel mislabeled template to its real servant name
    relabeled = template_index.relabel_template(tid, "尼禄·新娘")
    assert relabeled["ok"] is True
    new_tid = relabeled["template"]["id"]
    assert new_tid != tid
    assert (idx_dir / relabeled["template"]["template"]).is_file()
    assert not (idx_dir / rec["template"]).is_file()

    # Delete removes both JSON entry and PNG file
    deleted = template_index.delete_template(template_id=new_tid)
    assert deleted["deleted_count"] == 1
    assert template_index.list_templates("servant") == []
    assert not (idx_dir / relabeled["template"]["template"]).is_file()


def test_server_open_cards_annotates_servant_names_and_battle(monkeypatch):
    import numpy as np
    from fgo_agent import cardmarks, server

    class _FakeBridge:
        def call(self, cmd, **kwargs):
            assert cmd == "cards"
            return {
                "battle": {"wave": 1, "turn_in_wave": 8, "servants": {"1": 1, "2": 2}},
                "cards": [
                    {"card": 1, "type": "arts", "affinity": "weak", "stunned": False, "servant": 1, "field_slot": 1},
                    {"card": 2, "type": "buster", "affinity": "normal", "stunned": False, "servant": 2, "field_slot": 2},
                ],
            }

    class _FakeDev:
        def screenshot(self):
            return np.zeros((1080, 1920, 3), dtype=np.uint8)

    monkeypatch.setattr(server, "bridge", lambda: _FakeBridge())
    monkeypatch.setattr(server, "device", lambda: _FakeDev())
    monkeypatch.setattr(cardmarks, "support_cards", lambda img: [True, False])
    monkeypatch.setattr(server, "_view", lambda st=None, acted=True: [json.dumps(st or {}, ensure_ascii=False)])

    server.reset_battle_context(reset_bridge=False)
    server.set_active_party(["诸葛孔明", "安徒生", "梅林"])
    res = json.loads(server.open_cards()[0])
    assert res["battle"]["turn_in_wave"] == 8
    assert res["cards"][0]["servant_name"] == "诸葛孔明"
    assert res["cards"][0]["support"] is True
    assert res["cards"][1]["servant_name"] == "安徒生"
    server.reset_battle_context(reset_bridge=False)


def test_windows_runner_audits_quest_guide_and_final_report_turns():
    from fgo_agent import windows_runner

    # Case 1: X-C observed 15 turns, no CE check -> catches 23-turn hallucination & unverified no-CE claim
    ledger_xc = {
        "completed_fights": [
            {
                "epoch": 0, "quest_id": None, "party": ["孔明", "尼禄·新娘", "贞德·Alter", "安徒生", "梅林", "梣"],
                "max_field_servants": 3, "max_wave": 1, "max_turn_in_wave": 15,
                "wave_max_turns": {"1": 15}, "observed_total_turns": 15,
                "continues": 0, "checked_ce": False, "scripts_used": [], "used_spells": False, "clears": 1,
            }
        ],
        "last_active_fight": {
            "epoch": 0, "quest_id": None, "party": ["孔明", "尼禄·新娘", "贞德·Alter", "安徒生", "梅林", "梣"],
            "max_field_servants": 3, "max_wave": 1, "max_turn_in_wave": 15,
            "wave_max_turns": {"1": 15}, "observed_total_turns": 15,
            "continues": 0, "checked_ce": False, "scripts_used": [], "used_spells": False, "clears": 1,
        },
        "current_fight": windows_runner._new_fight_facts(1),
        "previous_party_names": [],
    }
    patched, warnings = windows_runner._audit_quest_guide_args(
        {
            "quest_name": "未確認座標X-C",
            "gimmicks": ["特殊编队，无礼装槽(锁定)"],
            "turn_notes": "实战流程(23回合通关)：T15收尾",
            "outcome": "cleared",
            "verified": True,
        },
        ledger_xc,
    )
    assert patched["verified"] is False
    assert len(warnings) == 2
    assert any("15" in w for w in warnings)
    assert any("礼装" in w for w in warnings)

    # Final report claiming 23 turns when actual max is 15 must be flagged
    bad_report = "未確認座標X-C 已通关，无令咒无灵脉石，23回合通关。"
    violations = windows_runner._validate_final_report(bad_report, ledger_xc)
    assert any("23" in v and "15" in v for v in violations)

    # Case 2: X-A observed 18 turns with 2 continues -> forces verified=False & catches "全程无续关"
    ledger_xa = {
        "completed_fights": [
            *ledger_xc["completed_fights"],
            {
                "epoch": 1, "quest_id": None, "party": [], "max_field_servants": 3,
                "max_wave": 1, "max_turn_in_wave": 18, "wave_max_turns": {"1": 18},
                "observed_total_turns": 18, "continues": 2, "checked_ce": True,
                "scripts_used": [], "used_spells": False, "clears": 1,
            },
        ],
        "last_active_fight": {
            "epoch": 1, "quest_id": None, "party": [], "max_field_servants": 3,
            "max_wave": 1, "max_turn_in_wave": 18, "wave_max_turns": {"1": 18},
            "observed_total_turns": 18, "continues": 2, "checked_ce": True,
            "scripts_used": [], "used_spells": False, "clears": 1,
        },
        "current_fight": windows_runner._new_fight_facts(2),
        "previous_party_names": [],
    }
    patched_xa, warnings_xa = windows_runner._audit_quest_guide_args(
        {"quest_name": "未確認座標X-A", "turn_notes": "18回合通关", "outcome": "cleared", "verified": True},
        ledger_xa,
    )
    assert patched_xa["verified"] is False
    assert patched_xa["used_continue"] is True
    assert any("2 次全灭续关" in w for w in warnings_xa)

    bad_cont_report = "本次两战均无续关，18回合通关。"
    v_cont = windows_runner._validate_final_report(bad_cont_report, ledger_xa)
    assert any("续关" in v for v in v_cont)

    summary = windows_runner._format_verified_summary(ledger_xa, 217)
    assert "实测 15 回合" in summary and "实测 18 回合" in summary and "全灭续关 2 次" in summary

