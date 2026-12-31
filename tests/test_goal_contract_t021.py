"""T-021 regressions: one-shot goal constraints vs AP-cost wording (offline only).

The fixture is a minimized, de-identified example of a one-shot task whose AP
price was previously misread as a request to spend AP until empty.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from fgo_agent import windows_runner

FIXTURE = Path(__file__).parent / "fixtures" / "one_shot_ap_cost_task.json"


def _t020_task():
    return json.loads(FIXTURE.read_text(encoding="utf8"))


def _contract(text, **extra):
    return windows_runner._extract_task_goal_contract(
        {"kind": "custom", "title": text, "payload": {"text": text, **extra}})


def test_t021_one_shot_ap_cost_text_is_not_spend_ap():
    task = _t020_task()
    assert "消耗AP20" in task["payload"]["text"]
    contract = windows_runner._extract_task_goal_contract(task)
    assert contract["spend_ap_until_empty"] is False
    assert contract["primary_goal"] == "generic"
    assert contract["advance_story"] is False
    assert contract["min_clears_expected"] == 1
    assert contract["min_ap_threshold"] == 25
    assert contract["one_shot"] is True
    assert contract["stop_when"] == "完成1次核验通关或明确 hard blocker"


@pytest.mark.parametrize("text", [
    "（推荐等级80、消耗AP20、带「-完成-」标记）",
    "本关 AP消耗20，请确认。",
    "入场需消耗 AP 20，推荐等级80",
])
def test_t021_ap_cost_wording_is_not_spend_ap_goal(text):
    assert windows_runner._GOAL_SPEND_AP_RE.search(text) is None
    contract = _contract(text)
    assert contract["spend_ap_until_empty"] is False


@pytest.mark.parametrize("text", [
    "帮我推进终章主线，直到AP用完",
    "消耗所有AP", "消耗全部AP", "清AP", "刷完AP", "用完AP", "把AP用完",
    "花完AP", "AP耗尽", "spend all AP", "until AP empty", "until AP is exhausted",
])
def test_t021_ap_empty_phrases_still_trigger_spend_ap(text):
    assert windows_runner._GOAL_SPEND_AP_RE.search(text) is not None
    contract = _contract(text)
    assert contract["spend_ap_until_empty"] is True


def test_t021_stale_buggy_contract_is_recomputed_as_one_shot_done():
    task = _t020_task()
    ledger = task["run_ledger"]
    assert ledger["total_clears"] == 1 and ledger["side_clears"] == 1
    # The old run stored the stale (buggy) contract; evaluation must re-derive
    # the one-shot contract from the task text instead of trusting it.
    assert ledger["goal_contract"]["spend_ap_until_empty"] is True
    result = windows_runner._evaluate_goal_completion(task["report"], task, ledger)
    assert result["reported_ap"] == 136
    assert result["contract"]["one_shot"] is True
    assert result["contract"]["spend_ap_until_empty"] is False
    assert result["satisfied"] is True
    assert result["terminal_status"] == "done"
    assert result["reasons"] == []


@pytest.mark.parametrize("text", [
    "只打一场，成功后立即停止；本关消耗AP20。",
    "仅此一次：通关后立即停止，不得再战；当前 AP 136/142。",
    "本轮只能实际入场/尝试1次，AP不足或异常立即停止。",
])
def test_t021_one_shot_with_ap_wording_is_satisfied_by_one_clear(text):
    contract = _contract(text)
    assert contract["one_shot"] is True
    assert contract["spend_ap_until_empty"] is False
    assert contract["min_clears_expected"] == 1
    assert contract["stop_when"] == "完成1次核验通关或明确 hard blocker"
    ledger = {"total_clears": 1, "story_clears": 0, "side_clears": 1,
              "unclassified_clears": 0, "total_retreats": 0, "apples_used": 0,
              "goal_contract": contract}
    task = {"kind": "custom", "title": text, "payload": {"text": text}}
    result = windows_runner._evaluate_goal_completion(
        "已通关1场，当前 AP 136/142；遵守一次性约束已停止。", task, ledger)
    assert result["satisfied"] is True
    assert result["terminal_status"] == "done"


def test_t021_one_shot_still_rejects_zero_clears():
    task = _t020_task()
    contract = windows_runner._extract_task_goal_contract(task)
    ledger = {"total_clears": 0, "story_clears": 0, "side_clears": 0,
              "unclassified_clears": 0, "total_retreats": 0, "apples_used": 0,
              "goal_contract": contract}
    result = windows_runner._evaluate_goal_completion(
        "仅此一次，当前 AP 136/142，未通关。", task, ledger)
    assert result["satisfied"] is False
    assert any("核验通关" in reason for reason in result["reasons"])
    # AP exhaustion cannot substitute for the one required verified clear.
    result_low_ap = windows_runner._evaluate_goal_completion(
        "仅此一次，当前 AP 5/142，未通关。", task, ledger)
    assert result_low_ap["reported_ap"] == 5
    assert result_low_ap["satisfied"] is False
    assert any("核验通关" in reason for reason in result_low_ap["reasons"])


def test_t021_one_shot_takes_priority_over_story_wording():
    contract = _contract("推进终章主线，但仅此一次，只打一场，成功后立即停止。")
    assert contract["one_shot"] is True
    assert contract["advance_story"] is False
    assert contract["spend_ap_until_empty"] is False
    assert contract["primary_goal"] == "generic"
    assert contract["stop_when"] == "完成1次核验通关或明确 hard blocker"


def test_t021_advance_story_ap_threshold_is_budget_not_completion_condition():
    task = {"kind": "custom", "title": "帮我推进终章主线，直到AP用完",
            "payload": {"text": "帮我推进终章主线，直到AP用完"}, "apples": 0}
    contract = windows_runner._extract_task_goal_contract(task)
    assert contract["advance_story"] is True
    assert contract["spend_ap_until_empty"] is True
    assert contract["primary_goal"] == "advance_story"
    assert "不是完成条件" in contract["stop_when"]

    ledger = {"total_clears": 1, "story_clears": 1, "side_clears": 0,
              "unclassified_clears": 0, "total_retreats": 0, "apples_used": 0}
    done = windows_runner._evaluate_goal_completion(
        "已推进终章主线1节并确认通关，当前 AP 120/142。", task, ledger)
    assert done["reported_ap"] == 120
    assert done["satisfied"] is True
    assert done["terminal_status"] == "done"

    no_story = windows_runner._evaluate_goal_completion(
        "当前 AP 5/142，尚未通关主线。", task,
        {**ledger, "total_clears": 0, "story_clears": 0})
    assert no_story["satisfied"] is False
    assert any("推进主线" in reason for reason in no_story["reasons"])


def test_t021_explicit_payload_contract_overrides_take_priority():
    task = {"kind": "custom", "title": "消耗所有AP",
            "payload": {"text": "消耗所有AP",
                        "stop_when": "完成1次核验通关或明确 hard blocker",
                        "min_clears": 1, "max_attempts": 3}}
    contract = windows_runner._extract_task_goal_contract(task)
    assert contract["spend_ap_until_empty"] is False
    assert contract["stop_when"] == "完成1次核验通关或明确 hard blocker"
    assert contract["min_clears_expected"] == 1
    assert contract["max_attempts"] == 3
    assert contract["primary_goal"] == "generic"
    result = windows_runner._evaluate_goal_completion(
        "已通关1场，当前 AP 136/142。", task,
        {"total_clears": 1, "story_clears": 0, "side_clears": 1,
         "unclassified_clears": 0, "total_retreats": 0, "apples_used": 0,
         "goal_contract": contract})
    assert result["satisfied"] is True
    assert result["terminal_status"] == "done"


def test_t021_explicit_contract_fields_from_params_and_nested_dict():
    task = {"kind": "custom", "params": {"text": "消耗所有AP", "min_clears": 2},
            "payload": {"text": "消耗所有AP", "contract": {
                "stop_when": "完成2次核验通关", "max_attempts": 4}}}
    contract = windows_runner._extract_task_goal_contract(task)
    assert contract["min_clears_expected"] == 2
    assert contract["stop_when"] == "完成2次核验通关"
    assert contract["max_attempts"] == 4
    assert contract["spend_ap_until_empty"] is False
