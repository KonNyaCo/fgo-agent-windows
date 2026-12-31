"""Offline queue, route and safety regressions. No actual game, network or model calls."""
import json
import asyncio
from pathlib import Path

import numpy as np
import pytest

from fgo_agent import (attempts, board, bridge, device, fixed_routes as routes, fixed_runner as runner,
                       knowledge_index, memory, plan_check, runtime_profile, script_selector, server,
                       support_index, tasks, team_synergy, team_templates, windows_actions,
                       windows_runner as worker)

SCREEN_FIXTURES = Path(__file__).parent / "fixtures" / "screens"
pytestmark = pytest.mark.skipif(
    not (SCREEN_FIXTURES / "formation_menu.png").is_file(),
    reason="需要自备 FGO 画面素材（tests/fixtures/screens），公开源码快照不含游戏截图",
)

COMMAND = "a4,b5"
PLAN = "bbc:test"


@pytest.fixture
def local(tmp_path, monkeypatch):
    monkeypatch.setattr(tasks, "QUEUE", tmp_path / "queue.json")
    monkeypatch.setattr(tasks, "QUEUE_AUDIT", tmp_path / "audit")
    monkeypatch.setattr(windows_actions, "LIVE_EVENTS", tmp_path / "live.jsonl")
    monkeypatch.setattr(routes, "ROOT", tmp_path / "routes")
    monkeypatch.setattr(routes, "_snapshots", routes.OrderedDict())
    monkeypatch.setattr(memory, "ROSTER", tmp_path / "roster.json")
    memory.ROSTER.write_text(json.dumps({"100": {"name": "Alpha"}, "2": {"name": "Beta"}}))
    monkeypatch.setattr(knowledge_index, "list_flows", lambda *a, **kw: [])
    monkeypatch.setattr(board, "farms", lambda: [])
    monkeypatch.setattr(team_templates, "load_library", lambda: {"templates": [
        dict(status="fixed", id="test", game=runtime_profile.SERVER, name="test", farm_command=COMMAND,
             team={"front": ["Alpha", "Beta", "Support"], "back": [], "assist_slot": 3,
                   "assist_servant": "Support"})]})
    monkeypatch.setenv("FGO_SERIAL", "test")
    return tmp_path


def test_actual_parser_and_box(local, monkeypatch):
    assert plan_check.validate(COMMAND) == (2,)
    assert server._command_error("a4,#,b5") is None
    for text in ["T1: act abc -> NP[1]", "T1 act ab3cdeh -> 我方", "phase2: a4,b5", "a4,,b5", "o1", ""]:
        assert server._command_error(text)
    assert plan_check.issue("a4,#,b5", shape="1")
    assert plan_check.issue("a4", shape="1", hp=[5, 6])
    stats = script_selector._party_owned_stats
    for member in ["Unknown Lv100 NP5", "Unknown Lv.100 NP5", "Alpha Alter#999", "Alpha Alter", "NP2"]:
        assert not stats([member])["ready"]
    assert stats(["Alpha", "Beta#2", "support Beta"])["ready"]
    assert not stats(["Alpha", "#100"])["ready"]
    monkeypatch.setattr(knowledge_index, "best_flow", lambda key: dict(
        skill_command="T1 act 注意", party=["Alpha"], verified_count=1))
    assert not script_selector.select_quest_script(quest_id=1)["can_run_full_script"]
    monkeypatch.setattr(knowledge_index, "best_flow", lambda key: dict(
        skill_command="a4", party=["Alpha"], verified_count=1))
    memory.ROSTER.write_text("{}")
    assert not script_selector.select_quest_script(quest_id=1)["can_run_full_script"]
    assert routes.plans()[0]["errors"]


def test_node_identity(local, monkeypatch):
    monkeypatch.setattr(team_synergy, "FILE", local / "case.json")
    team_synergy.FILE.write_text(json.dumps({"synergies": [dict(quest_name="变动坐标点0号",
        aliases=["人理的守护者"], frontline=[dict(name="Alpha", collection_no=100, role="dps")])]}))
    assert team_synergy.lookup("终章 第2节 变动坐标点0号（人理的守护者）")
    assert not team_synergy.lookup("终章 第2节 变动坐标点0号（言峰绮礼）")
    monkeypatch.setattr(board, "farms", lambda: [dict(quest_id=10, quest_name="同名", verified=True,
                                                       skill_command="a4", party=["Alpha"])])
    monkeypatch.setattr(script_selector.strategy_index, "lookup_guide", lambda **kw: [])
    assert not script_selector.select_quest_script(quest_id=20, quest_name="同名")["can_run_full_script"]
    assert not script_selector.select_quest_script(quest_name="同名")["can_run_full_script"]


class Game:
    def __init__(self, frames, steps, result="repeat", fault=None):
        self.frames, self.steps, self.result, self.fault = frames, steps, result, fault
        self.actions, self.played = [], []
        self.page = "quest"
        self.repeating = False
        self.turn = 0
        self.closed = False

    def fgo_running(self):
        return True

    def screenshot(self):
        if self.fault == "device":
            raise OSError("no frame")
        if self.fault == "size":
            return self.frames["quest"][::2]
        if self.fault == self.page:
            return np.zeros_like(self.frames["quest"])
        return self.frames.get(self.page, self.frames["party"])

    def tap(self, x, y):
        step = self.steps[self.page]
        assert (x, y) == (step["x"], step["y"])
        self.actions.append(self.page)
        order = list(self.steps) + ["battle"]
        if self.page == "quest":
            self.repeating = False
        self.page = order[order.index(self.page)+1]
        if self.page == "switch" and self.repeating:
            self.page = "party"
        if self.page == "battle":
            self.turn = 0

    def swipe(self, *a):
        assert self.page == "support"
        self.actions.append("scroll")

    def call(self, cmd, **kwargs):
        if cmd == "peek_screen":
            return dict(screen="ap_refill" if self.fault == "ap" and self.page == "battle" else self.page)
        if cmd == "reset_battle":
            return {}
        if cmd == "fixed_repeat":
            assert self.page == "repeat"
            self.actions.append("repeat")
            self.page = "support"
            return {}
        assert self.page == "battle"
        if cmd == "fixed_turn":
            assert kwargs == {"command": COMMAND, "wave": 1, "turn": self.turn + 1}
            self.turn += 1
            self.played.append(self.turn)
            return {}
        assert cmd == "fixed_advance"
        if self.fault == "withdraw" and self.turn:
            return dict(screen="withdraw")
        if self.fault == "unknown":
            return dict(screen="unknown")
        if self.turn == 2 and self.fault != "extra":
            self.page = "quest" if self.result == "menu" else self.result
            self.repeating = self.result in ("support", "repeat")
            return dict(screen=self.result, saw_result=self.fault != "missing_proof")
        return dict(screen="battle", battle={"wave": 2 if self.fault == "wave" else 1,
                    "turn_in_wave": 1 if self.fault == "stale" else self.turn + 1})

    def close(self):
        self.closed = True


def install(monkeypatch, game):
    def forbidden(*a, **kw):
        pytest.fail("model, CLI planner, external service or legacy agent invoked")
    for mod, name in [(worker, "_chat"), (worker, "load_settings"), (worker, "_run_task_async"),
                      (server, "plan_battle"), (worker.urlrequest, "urlopen")]:
        monkeypatch.setattr(mod, name, forbidden)
    monkeypatch.setattr(worker, "_configure_game_env", lambda: None)
    monkeypatch.setattr(device, "Device", lambda serial: game)
    monkeypatch.setattr(bridge, "Bridge", lambda: game)
    monkeypatch.setattr(runner.Controller.__init__, "__defaults__", (lambda delay: None,))


def bind(frames, positions):
    steps = [dict(kind=k, key=routes.snapshot(frames[k]), x=x, y=y) for k, (x,y) in positions.items()]
    return routes.register(dict(plan=PLAN, label="offline", quest_id="fixture", phase=1, waves=1,
                                confirmed=True, steps=steps))


def order(route, count=1):
    return tasks.add("fixed", "离线回放", dict(route=route["id"], count=count))


def attempt_events(tmp_path):
    events = []
    for path in sorted((tmp_path / "attempts").glob("*.jsonl")):
        events += [json.loads(line) for line in path.read_text(encoding="utf8").splitlines()
                   if line.strip()]
    return events


def _without_support_row(image, y=435):
    """Blank only the marked support-row band so the page stays non-blank."""
    frame = image.copy()
    h, w = frame.shape[:2]
    dy = int(h * .065)
    left, right = int(w * .04), int(w * .78)
    frame[max(0, y - dy):y + dy, left:right] = 0
    return frame


def support_scene():
    """Route fixtures plus synthetic Caster/Extra tabs built from real screenshots.

    ``grand_duel_support_select.png`` shows the Caster tab selected.  The
    ``support_extra_tab_strip.png`` crop comes from the T-005 Extra-highlight
    frame so the visible selection border can be checked offline.
    """
    from fgo_agent.bgo.registry import imread_unicode
    folder = Path(__file__).parent / "fixtures" / "screens"
    names = {"quest": "grand_duel_caster_list", "confirm": "grand_duel_caster_vii_confirm",
             "support": "grand_duel_support_select", "party": "grand_duel_party_confirm_new_team"}
    frames = {k: imread_unicode(folder / (name + ".png")) for k, name in names.items()}
    extra_strip = imread_unicode(folder / "support_extra_tab_strip.png")
    caster_absent = _without_support_row(frames["support"])
    extra_present = frames["support"].copy()
    support_index.tab_strip(extra_present)[:] = extra_strip
    extra_absent = _without_support_row(extra_present)
    # The route was recorded on the Extra tab for this offline support scene.
    # Keep the reference and the synthetic live frame consistent with the
    # selected-tab authority used by fixed_runner.
    route_frames = dict(frames, support=extra_present)
    route = bind(route_frames, {"quest": (1330,510), "confirm": (1255,827),
                                "support": (950,435), "party": (1750,1007)})
    return frames, route, caster_absent, extra_present, extra_absent


SWITCH_FRAME_NAMES = {
    "both": "qp_t016_f0097_both.jpg",
    "party_ref": "qp_t016_f0098_party_ref.jpg",
    "switch_only": "qp_t016_f0096_switch_only.jpg",
    "party_only": "qp_t016_f0099_party_only.jpg",
}


def switch_scene(current):
    """Build a switch route from T-016 frames where both refs can match.

    References are switch=f0097 and party=f0098. With those references
    f0097/f0098 match both pages, f0096 matches switch only, and f0099
    matches party only. ``current`` selects the frame shown at the switch step.
    """
    from fgo_agent.bgo.registry import imread_unicode
    folder = Path(__file__).parent / "fixtures" / "screens"
    base = support_scene()[0]
    shots = {key: imread_unicode(folder / name) for key, name in SWITCH_FRAME_NAMES.items()}
    ref_frames = dict(base, switch=shots["both"], party=shots["party_ref"])
    route = bind(ref_frames, {"quest": (1330,510), "confirm": (1255,827),
                              "support": (950,435), "switch": (848,73),
                              "party": (1735,1010)})
    game_frames = dict(base, switch=shots[current], party=shots["party_ref"])
    return route, game_frames, shots


class LoadingSupportGame(Game):
    """Support page whose loading transition swallows any tap sent too early.

    ``support_polls`` counts ``peek_screen`` calls while the support page is up;
    until it exceeds ``loading_polls`` the screen is ``loading`` and taps on the
    class tab are dropped, like the T-005 first Extra tap.
    """

    def __init__(self, frames, steps, loading_polls, caster_absent, extra_present,
                 extra_absent=None):
        super().__init__(frames, steps)
        self.loading_polls = loading_polls
        self.caster_absent = caster_absent
        self.extra_present = extra_present
        self.extra_absent = extra_absent
        self.support_polls = 0
        self.class_reset = False
        self.refresh_dialog = False
        self.refreshed = False

    def _loading(self):
        return (self.page == "support" and not self.class_reset
                and self.support_polls <= self.loading_polls)

    def call(self, cmd, **kwargs):
        if cmd == "peek_screen" and self.page == "support":
            self.support_polls += 1
        if cmd == "peek_screen" and self._loading():
            return dict(screen="loading")
        return super().call(cmd, **kwargs)

    def screenshot(self):
        if self.page == "support":
            if self._loading():
                return np.zeros_like(self.frames["support"])
            if not self.class_reset:
                return self.caster_absent
            if self.extra_absent is not None and not self.refreshed:
                return self.extra_absent
            return self.extra_present
        return super().screenshot()

    def tap(self, x, y):
        if self.page == "support":
            if (x, y) == support_index.tab_center("extra", 1920, 1080):
                if self._loading():
                    self.actions.append("swallowed_extra")
                elif not self.class_reset:
                    self.actions.append("support_tab")
                    self.class_reset = True
                else:
                    self.actions.append("extra_again")
                return
            if self.class_reset and self.extra_absent is not None and not self.refreshed:
                if (x, y) == (1391, 181) and not self.refresh_dialog:
                    self.actions.append("refresh")
                    self.refresh_dialog = True
                    return
                if (x, y) == (1500, 820) and self.refresh_dialog:
                    self.actions.append("confirm_refresh")
                    self.refresh_dialog = False
                    self.refreshed = True
                    return
        return super().tap(x, y)


class LoopSupportGame(LoadingSupportGame):
    """Support page that needs N refresh+confirm cycles and has a cooldown.

    ``refresh_button_match`` is patched by the test to report the button found
    only when ``cooldown == 0``; each confirmation starts a cooldown that
    ticks once per ``peek_screen`` call, like the game's countdown.
    """

    def __init__(self, frames, steps, loading_polls, caster_absent, extra_present,
                 extra_absent, target_after_refreshes=0, cooldown_polls=0,
                 post_refresh_redraw_frames=0):
        super().__init__(frames, steps, loading_polls, caster_absent, extra_present, extra_absent)
        self.target_after_refreshes = target_after_refreshes
        self.cooldown_polls = cooldown_polls
        self.post_refresh_redraw_frames = post_refresh_redraw_frames
        self.redraw_left = 0
        self.redraw_toggle = 0
        self.cooldown = 0
        self.refresh_count = 0

    def call(self, cmd, **kwargs):
        result = super().call(cmd, **kwargs)
        if cmd == "peek_screen" and self.page == "support" and self.cooldown > 0:
            self.cooldown -= 1
        return result

    def screenshot(self):
        if self.page == "support":
            if self._loading():
                return np.zeros_like(self.frames["support"])
            if self.redraw_left > 0:
                self.redraw_left -= 1
                if not hasattr(self, "_redraw_pair"):
                    first = self.extra_absent.copy()
                    second = first.copy()
                    h, w = second.shape[:2]
                    second[int(h * .30):int(h * .60), int(w * .05):int(w * .95)] = 255
                    self._redraw_pair = (first, second)
                self.redraw_toggle ^= 1
                return self._redraw_pair[self.redraw_toggle]
            if not self.class_reset:
                return self.caster_absent
            if self.refresh_count < self.target_after_refreshes:
                return self.extra_absent
            return self.extra_present
        return super().screenshot()

    def tap(self, x, y):
        if self.page == "support":
            if self.redraw_left > 0:
                self.actions.append("tap_during_refresh_loading")
                return
            if self.refresh_dialog:
                if (x, y) == (1500, 820):
                    self.actions.append("confirm_refresh")
                    self.refresh_dialog = False
                    self.refresh_count += 1
                    self.cooldown = self.cooldown_polls
                    self.redraw_left = self.post_refresh_redraw_frames
                else:
                    self.actions.append("tap_during_refresh_dialog")
                return
            if (x, y) == support_index.tab_center("extra", 1920, 1080):
                if self._loading():
                    self.actions.append("swallowed_extra")
                elif not self.class_reset:
                    self.actions.append("support_tab")
                    self.class_reset = True
                else:
                    self.actions.append("extra_again")
                return
            if self.class_reset and (x, y) == (1391, 181):
                if self.cooldown > 0:
                    self.actions.append("refresh_in_cooldown")
                    return
                self.actions.append("refresh")
                self.refresh_dialog = True
                return
        return super().tap(x, y)

    def swipe(self, *args):
        if self.redraw_left > 0:
            self.actions.append("swipe_during_refresh_loading")
        return super().swipe(*args)


class PartyStartGame(Game):
    """Party-confirm fake for the T-010/T-011 press-flash timing.

    A swallowed tap leaves the complete party page up, but
    ``fixed_routes.locate(party)`` misses for ``flicker_polls`` observations
    (a brightened "press flash" frame). A successful tap moves to
    ``success_screen``; for battle, ``transition_polls`` peeks first report
    unknown, like the real battle transition.
    """

    def __init__(self, frames, steps, swallowed=0, flicker_polls=0,
                 success_screen="battle", transition_polls=0):
        super().__init__(frames, steps)
        self.swallowed = swallowed
        self.flicker_polls = flicker_polls
        self.success_screen = success_screen
        self.transition_polls = transition_polls
        self.party_taps = 0
        self.flicker_left = 0
        self.battle_countdown = 0
        self.taps_after_battle = 0
        self._flash = np.clip(frames["party"].astype(np.int16) + 60, 0, 255).astype(np.uint8)

    def call(self, cmd, **kwargs):
        if cmd == "peek_screen" and self.page == "battle" and self.battle_countdown > 0:
            self.battle_countdown -= 1
            return dict(screen="unknown")
        return super().call(cmd, **kwargs)

    def screenshot(self):
        if self.page == "battle" and self.battle_countdown > 0:
            return np.zeros_like(self.frames["quest"])
        if self.page == "party" and self.flicker_left > 0:
            self.flicker_left -= 1
            return self._flash
        return super().screenshot()

    def tap(self, x, y):
        if self.page == "battle":
            self.taps_after_battle += 1
            raise AssertionError("tap after battle screen confirmed")
        if self.page == "party":
            step = self.steps["party"]
            assert (x, y) == (step["x"], step["y"])
            self.party_taps += 1
            self.actions.append("party")
            if self.party_taps <= self.swallowed:
                self.flicker_left = self.flicker_polls
                return
            self.page = self.success_screen
            if self.page == "battle":
                self.turn = 0
                self.battle_countdown = self.transition_polls
            return
        return super().tap(x, y)


class SwitchGame(Game):
    """Game fake for the switch -> party-confirm transition.

    ``advance_after_switch_sample`` models the T-016 state where the complete
    party-confirm page is already shown while navigating the switch step.
    """

    def __init__(self, frames, steps, advance_after_switch_sample=False):
        super().__init__(frames, steps)
        self.advance_after_switch_sample = advance_after_switch_sample
        self.tapped_coords = []

    def screenshot(self):
        image = super().screenshot()
        if self.page == "switch" and self.advance_after_switch_sample:
            self.page = "party"
        return image

    def tap(self, x, y):
        self.tapped_coords.append((x, y))
        return super().tap(x, y)


def test_switch_skipped_when_party_page_already_matches(local, monkeypatch):
    """T-016 f0097/f0098: both refs match, so switch must not tap (848,73)."""
    route, game_frames, _ = switch_scene("both")
    game = SwitchGame(game_frames, {s["kind"]: s for s in route["steps"]},
                      advance_after_switch_sample=True)
    install(monkeypatch, game)
    out = worker.run_task(order(route))
    assert out["status"] == "done", out
    assert game.actions == ["quest", "confirm", "support", "party"]
    assert (848, 73) not in game.tapped_coords
    assert game.tapped_coords.count((1735, 1010)) == 1
    assert out["run_ledger"]["total_clears"] == 1
    assert sum(e["event"] == "switch_skipped" for e in attempt_events(local)) == 1


def test_switch_tapped_when_party_page_does_not_match(local, monkeypatch):
    """T-016 f0096: switch matches only, so the original switch tap still runs."""
    route, game_frames, _ = switch_scene("switch_only")
    game = SwitchGame(game_frames, {s["kind"]: s for s in route["steps"]})
    install(monkeypatch, game)
    out = worker.run_task(order(route))
    assert out["status"] == "done", out
    assert game.actions == ["quest", "confirm", "support", "switch", "party"]
    assert game.tapped_coords.count((848, 73)) == 1
    assert game.tapped_coords.count((1735, 1010)) == 1
    assert not any(e["event"] == "switch_skipped" for e in attempt_events(local))
    assert out["run_ledger"]["total_clears"] == 1


def test_switch_shortcut_keeps_skipping_when_switch_does_not_match_but_party_does(local, monkeypatch):
    """T-016 f0099: party matches even though switch does not (old shortcut)."""
    route, game_frames, _ = switch_scene("party_only")
    game = SwitchGame(game_frames, {s["kind"]: s for s in route["steps"]},
                      advance_after_switch_sample=True)
    install(monkeypatch, game)
    out = worker.run_task(order(route))
    assert out["status"] == "done", out
    assert game.actions == ["quest", "confirm", "support", "party"]
    assert (848, 73) not in game.tapped_coords
    assert game.tapped_coords.count((1735, 1010)) == 1
    assert sum(e["event"] == "switch_skipped" for e in attempt_events(local)) == 1
    assert out["run_ledger"]["total_clears"] == 1


def test_real_navigation_replay(local, monkeypatch):
    from fgo_agent.bgo.registry import imread_unicode
    folder = Path(__file__).parent / "fixtures" / "screens"
    names = {"quest": "grand_duel_caster_list", "confirm": "grand_duel_caster_vii_confirm",
             "support": "grand_duel_support_select", "party": "grand_duel_party_confirm_new_team"}
    frames = {k: imread_unicode(folder / (name + ".png")) for k, name in names.items()}
    route = bind(frames, {"quest": (1330,510), "confirm": (1255,827), "support": (950,435), "party": (1750,1007)})
    game = Game(frames, {s["kind"]:s for s in route["steps"]})
    install(monkeypatch, game)
    first = worker.run_task(order(route))
    assert first["status"] == "done" and routes.validated(route), first
    assert game.actions == ["quest", "confirm", "support", "party"]
    game.page = "quest"
    run = worker.run_task(order(route, 2), allow_model=True)
    assert run["status"] == "done" and run["model_requests"] == run["usage_tokens"] == 0
    assert len(set(run["run_ledger"]["battle_ids"])) == 2
    assert game.actions[-3:] == ["repeat", "support", "party"]
    assert game.played == [1, 2] * 3 and game.closed
    assert tasks.load()[-1]["fixed_completed"] == 2


def test_party_start_press_flash_locate_none_does_not_count_as_leaving(local, monkeypatch):
    """T-010/T-011: locate(party) blinks None for a few frames after the tap."""
    frames, route, *_ = support_scene()
    game = PartyStartGame(frames, {s["kind"]: s for s in route["steps"]},
                          swallowed=1, flicker_polls=7)
    install(monkeypatch, game)
    out = worker.run_task(order(route))
    assert out["status"] == "done", out
    assert game.party_taps == 2
    retries = [e for e in attempt_events(local) if e["event"] == "retry_start_battle"]
    assert len(retries) == 1
    assert retries[0]["attempt"] == 1 and retries[0]["next_attempt"] == 2


@pytest.mark.parametrize("swallowed", [1, 2, 3, 4, 5])
def test_party_start_retries_succeed_within_six_attempts(local, monkeypatch, swallowed):
    frames, route, *_ = support_scene()
    game = PartyStartGame(frames, {s["kind"]: s for s in route["steps"]},
                          swallowed=swallowed, flicker_polls=3)
    install(monkeypatch, game)
    out = worker.run_task(order(route))
    assert out["status"] == "done", out
    assert game.party_taps == swallowed + 1
    retries = [e for e in attempt_events(local) if e["event"] == "retry_start_battle"]
    assert [e["attempt"] for e in retries] == list(range(1, swallowed + 1))
    assert [e["next_attempt"] for e in retries] == list(range(2, swallowed + 2))


def test_party_start_blocks_after_six_attempts_and_keeps_pending(local, monkeypatch):
    frames, route, *_ = support_scene()
    assert runner.PARTY_START_MAX_ATTEMPTS == 6
    game = PartyStartGame(frames, {s["kind"]: s for s in route["steps"]},
                          swallowed=99, flicker_polls=3)
    install(monkeypatch, game)
    out = worker.run_task(order(route))
    assert out["status"] == "blocked"
    assert "party_start_no_response_after_retry" in out["error"]
    assert game.party_taps == runner.PARTY_START_MAX_ATTEMPTS == 6
    events = attempt_events(local)
    starts = [e for e in events if e["event"] == "start_battle"]
    retries = [e for e in events if e["event"] == "retry_start_battle"]
    assert len(starts) == 1
    assert [e["attempt"] for e in retries] == [1, 2, 3, 4, 5]
    assert [e["next_attempt"] for e in retries] == [2, 3, 4, 5, 6]
    task = tasks.load()[-1]
    assert task["status"] == "blocked"
    assert task["fixed_pending"] == starts[0]["battle_id"]
    assert task.get("fixed_completed", 0) == 0
    assert not routes.validated(route)
    assert out["failure"]["evidence"]
    assert any((local / "attempts").glob("*.png"))


def test_party_start_success_stops_tapping_once_battle_is_confirmed(local, monkeypatch):
    frames, route, *_ = support_scene()
    game = PartyStartGame(frames, {s["kind"]: s for s in route["steps"]}, swallowed=0)
    install(monkeypatch, game)
    out = worker.run_task(order(route))
    assert out["status"] == "done", out
    assert game.party_taps == 1
    assert game.taps_after_battle == 0
    assert game.actions.count("party") == 1
    assert not [e for e in attempt_events(local) if e["event"] == "retry_start_battle"]


def test_party_start_keeps_sampling_unknown_transition_frames_until_battle(local, monkeypatch):
    frames, route, *_ = support_scene()
    game = PartyStartGame(frames, {s["kind"]: s for s in route["steps"]},
                          swallowed=0, transition_polls=6)
    install(monkeypatch, game)
    out = worker.run_task(order(route))
    assert out["status"] == "done", out
    assert game.party_taps == 1
    assert game.taps_after_battle == 0
    assert not [e for e in attempt_events(local) if e["event"] == "retry_start_battle"]


def test_party_start_known_nonbattle_screen_is_reported_by_battle(local, monkeypatch):
    frames, route, *_ = support_scene()
    game = PartyStartGame(frames, {s["kind"]: s for s in route["steps"]},
                          swallowed=0, success_screen="menu")
    install(monkeypatch, game)
    out = worker.run_task(order(route))
    assert out["status"] == "blocked"
    assert "出击中断，当前画面 menu" in out["error"]
    assert game.party_taps == 1
    assert not [e for e in attempt_events(local) if e["event"] == "retry_start_battle"]


@pytest.mark.parametrize("screen", ["menu", "support", "repeat", "ap_refill", "withdraw",
                                    "inventory_full", "close_dialog", "story"])
def test_party_start_does_not_retry_after_known_nonbattle_screen(local, monkeypatch, screen):
    frames, route, *_ = support_scene()
    taps = []

    class Device:
        def tap(self, x, y):
            taps.append((x, y))

        def screenshot(self):
            return frames["party"]

    attempt = type("Attempt", (), {"session": "test-session", "event": lambda *a, **kw: None})()
    bridge_stub = type("Bridge", (), {"call": lambda self, cmd: {"screen": screen}})()
    party_step = next(step for step in route["steps"] if step["kind"] == "party")
    controller = runner.Controller(
        {"id": "task", "fixed_completed": 0, "fixed_pending": None},
        attempt,
        Device(),
        bridge_stub,
        (route, {"party": frames["party"]}, COMMAND, (1,)),
        lambda delay: None,
    )
    monkeypatch.setattr(runner, "_cancelled", lambda *_args: False)
    controller._tap_party_start((party_step["x"], party_step["y"]), frames["party"], party_step)
    assert taps == [(party_step["x"], party_step["y"])]


def test_stale_support_class_is_reset_before_route_match(local, monkeypatch):
    frames, route, caster_absent, extra_present, _ = support_scene()
    monkeypatch.setattr(routes, "support_target", lambda _route: "Ashiya Douman")
    monkeypatch.setattr(support_index, "resolve_class", lambda _servant: "extra")
    game = LoadingSupportGame(frames, {s["kind"]: s for s in route["steps"]},
                              0, caster_absent, extra_present)
    install(monkeypatch, game)
    out = worker.run_task(order(route))
    assert out["status"] == "done", (out, game.actions, game.class_reset)
    assert game.actions == ["quest", "confirm", "support_tab", "support", "party"]


def test_support_class_tap_waits_for_loading_transition(local, monkeypatch):
    """T-005 timing: a tap sent while loading is swallowed; wait, then tap once."""
    frames, route, caster_absent, extra_present, _ = support_scene()
    monkeypatch.setattr(routes, "support_target", lambda _route: "Ashiya Douman")
    monkeypatch.setattr(support_index, "resolve_class", lambda _servant: "extra")
    game = LoadingSupportGame(frames, {s["kind"]: s for s in route["steps"]},
                              5, caster_absent, extra_present)
    install(monkeypatch, game)
    out = worker.run_task(order(route))
    assert out["status"] == "done", (out, game.actions, game.support_polls)
    assert game.actions == ["quest", "confirm", "support_tab", "support", "party"]
    assert "swallowed_extra" not in game.actions
    assert game.support_polls > game.loading_polls


def test_already_selected_support_class_does_not_tap_again(local, monkeypatch):
    frames, route, caster_absent, extra_present, extra_absent = support_scene()
    game = LoadingSupportGame(frames, {s["kind"]: s for s in route["steps"]},
                              0, caster_absent, extra_present, extra_absent)
    game.class_reset = True
    monkeypatch.setattr(routes, "support_target", lambda _route: "Ashiya Douman")
    monkeypatch.setattr(support_index, "resolve_class", lambda _servant: "extra")
    monkeypatch.setattr(support_index, "refresh_button_match", lambda _image: {
        "found": True, "center": [1391, 181], "score": 1.0, "id": "refresh"})
    monkeypatch.setattr(support_index, "refresh_confirm_match", lambda _image: {
        "found": True, "center": [1500, 820], "score": 1.0, "id": "confirm"})
    install(monkeypatch, game)
    out = worker.run_task(order(route))
    assert out["status"] == "done", out
    assert game.actions == ["quest", "confirm", "scroll", "scroll", "scroll",
                            "refresh", "confirm_refresh", "support", "party"]
    assert "extra_again" not in game.actions


def test_recorded_support_tab_wins_over_servant_class(local, monkeypatch):
    from types import SimpleNamespace
    from fgo_agent.bgo.registry import imread_unicode

    root = Path(__file__).resolve().parents[1]
    route_path = root / ".tmp" / "qp-single-run-20261230" / "route-ref-support.png"
    current_path = root / ".tmp" / "qp-single-run-t008-20261231" / "screens" / "f0023.jpg"
    if not route_path.is_file() or not current_path.is_file():
        pytest.skip("support route evidence is not present in this checkout")
    route_ref = imread_unicode(route_path)
    current = imread_unicode(current_path)
    taps = []
    state = {"image": current}

    class Device:
        def screenshot(self):
            return state["image"]

        def tap(self, x, y):
            taps.append((x, y))
            state["image"] = route_ref

    attempt = SimpleNamespace(session="test-session", event=lambda *args, **kwargs: None)
    task = {"id": "task", "fixed_completed": 0, "fixed_pending": None}
    controller = runner.Controller(task, attempt, Device(),
                                   SimpleNamespace(call=lambda cmd: {"screen": "support"}),
                                   ({"plan": "route", "id": "route", "quest_id": "", "phase": "1"},
                                    {"support": route_ref}, "a4", (1,)))
    monkeypatch.setattr(runner, "_cancelled", lambda *_args: False)
    monkeypatch.setattr(routes, "support_target", lambda _route: "Ashiya Douman")
    monkeypatch.setattr(support_index, "resolve_class", lambda _servant: "extra")
    controller._prepare_support_class(current, ref=route_ref)
    assert taps == [support_index.tab_center("recommend", 1920, 1080)]


def test_recorded_support_tab_is_used_when_servant_class_is_unresolved(local, monkeypatch):
    frames, route, caster_absent, extra_present, _ = support_scene()
    taps = []
    state = {"image": caster_absent}

    class Device:
        def screenshot(self):
            return state["image"]

        def tap(self, x, y):
            taps.append((x, y))
            state["image"] = extra_present

    attempt = type("Attempt", (), {"session": "test-session", "event": lambda *a, **kw: None})()
    task = {"id": "task", "fixed_completed": 0, "fixed_pending": None}
    controller = runner.Controller(
        task,
        attempt,
        Device(),
        type("Bridge", (), {"call": lambda self, cmd: {"screen": "support"}})(),
        ({"plan": "route", "id": "route", "quest_id": "", "phase": "1"},
         {"support": route["steps"] and extra_present}, "a4", (1,)),
    )
    monkeypatch.setattr(runner, "_cancelled", lambda *_args: False)
    monkeypatch.setattr(routes, "support_target", lambda _route: "Unknown Servant")
    monkeypatch.setattr(support_index, "resolve_class", lambda _servant: None)
    support_step = next(step for step in route["steps"] if step["kind"] == "support")
    controller._prepare_support_class(caster_absent, step=support_step, ref=extra_present)
    assert taps == [support_index.tab_center("extra", 1920, 1080)]


def test_loading_transition_refreshes_only_after_verified_extra_tab(local, monkeypatch):
    """The single refresh runs on Extra, and the class tab is not tapped again."""
    frames, route, caster_absent, extra_present, extra_absent = support_scene()
    monkeypatch.setattr(routes, "support_target", lambda _route: "Ashiya Douman")
    monkeypatch.setattr(support_index, "resolve_class", lambda _servant: "extra")
    monkeypatch.setattr(support_index, "refresh_button_match", lambda _image: {
        "found": True, "center": [1391, 181], "score": 1.0, "id": "refresh"})
    monkeypatch.setattr(support_index, "refresh_confirm_match", lambda _image: {
        "found": True, "center": [1500, 820], "score": 1.0, "id": "confirm"})
    game = LoadingSupportGame(frames, {s["kind"]: s for s in route["steps"]},
                              5, caster_absent, extra_present, extra_absent)
    install(monkeypatch, game)
    out = worker.run_task(order(route))
    assert out["status"] == "done", (out, game.actions, game.support_polls)
    assert game.actions == ["quest", "confirm", "support_tab",
                            "scroll", "scroll", "scroll",
                            "refresh", "confirm_refresh", "support", "party"]
    assert game.actions.count("support_tab") == 1
    assert game.actions.count("swallowed_extra") == 0
    assert game.actions.count("extra_again") == 0


def test_support_refresh_loop_hits_after_two_refreshes_and_respects_cooldown(local, monkeypatch):
    """Round 3 (initial + 2 learned refresh+confirm cycles) finally matches."""
    frames, route, caster_absent, extra_present, extra_absent = support_scene()
    monkeypatch.setattr(routes, "support_target", lambda _route: "Ashiya Douman")
    monkeypatch.setattr(support_index, "resolve_class", lambda _servant: "extra")
    game = LoopSupportGame(frames, {s["kind"]: s for s in route["steps"]}, 5,
                           caster_absent, extra_present, extra_absent,
                           target_after_refreshes=2, cooldown_polls=30)
    monkeypatch.setattr(support_index, "refresh_button_match", lambda _image: {
        "found": game.cooldown <= 0, "center": [1391, 181], "score": 1.0, "id": "refresh"})
    monkeypatch.setattr(support_index, "refresh_confirm_match", lambda _image: {
        "found": True, "center": [1500, 820], "score": 1.0, "id": "confirm"})
    install(monkeypatch, game)
    out = worker.run_task(order(route))
    assert out["status"] == "done", (out, game.actions)
    assert game.refresh_count == 2
    assert game.actions == ["quest", "confirm", "support_tab",
                            "scroll", "scroll", "scroll",
                            "refresh", "confirm_refresh",
                            "scroll", "scroll", "scroll",
                            "refresh", "confirm_refresh",
                            "support", "party"]
    assert game.actions.count("support_tab") == 1
    assert game.actions.count("extra_again") == 0
    assert game.actions.count("swallowed_extra") == 0
    assert game.actions.count("refresh_in_cooldown") == 0
    assert game.actions.count("tap_during_refresh_dialog") == 0
    # Inside each confirmation dialog only refresh -> confirm may happen.
    for index, action in enumerate(game.actions):
        if action == "refresh":
            assert game.actions[index + 1] == "confirm_refresh"


def test_support_refresh_waits_for_list_to_settle_after_confirm(local, monkeypatch):
    """No scan/tap/swipe may happen while the refreshed support list redraws.

    ``peek_screen`` already says ``support`` and the Extra tab highlight is
    stable during the redraw; only the changing list area gives the instability
    away, so a tab-only readiness check would swipe too early.
    """
    frames, route, caster_absent, extra_present, extra_absent = support_scene()
    monkeypatch.setattr(routes, "support_target", lambda _route: "Ashiya Douman")
    monkeypatch.setattr(support_index, "resolve_class", lambda _servant: "extra")
    game = LoopSupportGame(frames, {s["kind"]: s for s in route["steps"]}, 5,
                           caster_absent, extra_present, extra_absent,
                           target_after_refreshes=1, cooldown_polls=0,
                           post_refresh_redraw_frames=20)
    monkeypatch.setattr(support_index, "refresh_button_match", lambda _image: {
        "found": game.cooldown <= 0, "center": [1391, 181], "score": 1.0, "id": "refresh"})
    monkeypatch.setattr(support_index, "refresh_confirm_match", lambda _image: {
        "found": True, "center": [1500, 820], "score": 1.0, "id": "confirm"})
    install(monkeypatch, game)
    out = worker.run_task(order(route))
    assert out["status"] == "done", (out, game.actions)
    assert game.actions == ["quest", "confirm", "support_tab",
                            "scroll", "scroll", "scroll",
                            "refresh", "confirm_refresh", "support", "party"]
    assert game.actions.count("swipe_during_refresh_loading") == 0
    assert game.actions.count("tap_during_refresh_loading") == 0
    assert game.actions.count("support_tab") == 1


def test_support_refresh_loop_exhausted_blocks_and_keeps_evidence(local, monkeypatch):
    """The bound is one initial scan + four refresh cycles, then fail closed."""
    frames, route, caster_absent, extra_present, extra_absent = support_scene()
    monkeypatch.setattr(routes, "support_target", lambda _route: "Ashiya Douman")
    monkeypatch.setattr(support_index, "resolve_class", lambda _servant: "extra")
    assert runner.SUPPORT_SCAN_ROUNDS == 5
    game = LoopSupportGame(frames, {s["kind"]: s for s in route["steps"]}, 5,
                           caster_absent, extra_present, extra_absent,
                           target_after_refreshes=99, cooldown_polls=10)
    monkeypatch.setattr(support_index, "refresh_button_match", lambda _image: {
        "found": game.cooldown <= 0, "center": [1391, 181], "score": 1.0, "id": "refresh"})
    monkeypatch.setattr(support_index, "refresh_confirm_match", lambda _image: {
        "found": True, "center": [1500, 820], "score": 1.0, "id": "confirm"})
    install(monkeypatch, game)
    out = worker.run_task(order(route))
    assert out["status"] == "blocked"
    assert "未找到唯一匹配画面" in out["error"]
    assert out["failure"]["evidence"]
    assert any((local / "attempts").glob("*.png"))
    assert "party" not in game.actions
    assert not routes.validated(route)
    assert out["run_ledger"]["total_clears"] == 0
    rounds = runner.SUPPORT_SCAN_ROUNDS
    assert game.refresh_count == rounds - 1 == 4
    assert game.actions.count("refresh") == 4
    assert game.actions.count("confirm_refresh") == 4
    assert game.actions.count("scroll") == 3 * rounds
    assert game.actions.count("support_tab") == 1
    assert game.actions.count("extra_again") == 0
    assert game.actions.count("swallowed_extra") == 0
    assert game.actions.count("refresh_in_cooldown") == 0
    assert game.actions.count("tap_during_refresh_dialog") == 0
    for index, action in enumerate(game.actions):
        if action == "refresh":
            assert game.actions[index + 1] == "confirm_refresh"


def test_missing_support_row_uses_learned_refresh_chain(local, monkeypatch):
    from fgo_agent import support_index
    from fgo_agent.bgo.registry import imread_unicode

    folder = Path(__file__).parent / "fixtures" / "screens"
    names = {"quest": "grand_duel_caster_list", "confirm": "grand_duel_caster_vii_confirm",
             "support": "grand_duel_support_select", "party": "grand_duel_party_confirm_new_team"}
    frames = {k: imread_unicode(folder / (name + ".png")) for k, name in names.items()}
    route = bind(frames, {"quest": (1330,510), "confirm": (1255,827),
                          "support": (950,435), "party": (1750,1007)})
    stale = np.zeros_like(frames["support"])

    class RefreshGame(Game):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.refresh_dialog = False
            self.refreshed = False

        def screenshot(self):
            if self.page == "support" and not self.refreshed:
                return stale
            return super().screenshot()

        def tap(self, x, y):
            if self.page == "support" and not self.refreshed:
                if (x, y) == (1391, 181) and not self.refresh_dialog:
                    self.actions.append("refresh")
                    self.refresh_dialog = True
                    return
                if (x, y) == (1500, 820) and self.refresh_dialog:
                    self.actions.append("confirm_refresh")
                    self.refresh_dialog = False
                    self.refreshed = True
                    return
            return super().tap(x, y)

    monkeypatch.setattr(support_index, "refresh_button_match", lambda _image: {
        "found": True, "center": [1391, 181], "score": 1.0, "id": "refresh"})
    monkeypatch.setattr(support_index, "refresh_confirm_match", lambda _image: {
        "found": True, "center": [1500, 820], "score": 1.0, "id": "confirm"})
    game = RefreshGame(frames, {s["kind"]: s for s in route["steps"]})
    install(monkeypatch, game)
    out = worker.run_task(order(route))
    assert out["status"] == "done", out
    assert game.actions == ["quest", "confirm", "scroll", "scroll", "scroll",
                            "refresh", "confirm_refresh", "support", "party"]

@pytest.fixture
def sample(local):
    rng = np.random.default_rng(19)
    frames = {k:rng.integers(0, 256, (540,960,3), dtype=np.uint8) for k in routes.KINDS}
    route = bind(frames, {k:(400,270) for k in frames})
    return route, frames, {s["kind"]:s for s in route["steps"]}


@pytest.mark.parametrize("fault", ["quest", "confirm", "support", "switch", "party", "withdraw",
                                   "wave", "stale", "extra", "missing_proof", "ap", "unknown", "size", "device"])
def test_fail_closed(sample, monkeypatch, fault):
    route, frames, steps = sample
    for _ in range(2):
        game = Game(frames, steps, "menu", fault)
        install(monkeypatch, game)
        out = worker.run_task(order(route))
        assert out["status"] == "blocked" and out["usage_tokens"] == out["model_requests"] == 0
        assert not out["run_ledger"]["total_clears"]
        assert not routes.validated(route) and game.closed
        if fault in {"quest", "confirm", "support", "switch", "party", "size", "device"}:
            assert "party" not in game.actions
        assert game.actions.count("scroll") <= 3 and game.actions.count("party") <= 1
        assert "repeat" not in game.actions
        if "party" in game.actions:
            t = tasks.load()[-1]
            assert t["fixed_pending"]
            tasks.retry(t["id"])
            assert worker.run_task(tasks.load()[-1])["status"] == "blocked"
            assert game.actions.count("party") == 1


@pytest.mark.parametrize("screen", ["repeat","menu","support","ap_refill"])
def test_run_limits_and_repeat(sample, monkeypatch, screen):
    route, frames, steps = sample
    game = Game(frames, steps, screen)
    install(monkeypatch, game)
    assert worker.run_task(order(route, 2))["status"] == "blocked"
    assert not game.actions
    first = worker.run_task(order(route))
    assert first["status"] == "done", first
    for n in (1, 2):
        game.page = "quest"
        game.actions.clear()
        game.played.clear()
        result = worker.run_task(order(route, n))
        expected = 1 if screen == "ap_refill" else n
        assert game.actions.count("party") == expected
        assert result["run_ledger"]["total_clears"] == expected
        assert result["model_requests"] == result["usage_tokens"] == 0
        assert (result["status"] == "done") == (expected == n)


def test_changed_party_and_cancel(sample, monkeypatch):
    route, frames, steps = sample
    ref = frames["party"]
    bad = ref.copy()
    bad[150:350,250:350] = 0
    assert not routes.locate(bad, ref, steps["party"])
    game = Game(frames, steps)
    install(monkeypatch,game)
    def cancel():
        tasks.stop_running_tasks()
        return frames["quest"]
    game.screenshot = cancel
    worker.run_task(order(route))
    assert not game.actions and tasks.load()[-1]["status"] == "stopped"
    memory.ROSTER.write_text("{}")
    with pytest.raises(ValueError, match="Box"):
        routes.resolve(route["id"])


@pytest.mark.parametrize("kind", ["quest", "confirm", "party"])
def test_dynamic_page_decorations_do_not_break_matching(sample, kind):
    route, frames, steps = sample
    ref = frames[kind]
    changed = ref.copy()
    # Simulate AP/resource counters, event banners, and last-used decorations
    # changing while the stable page and the tap target remain untouched.
    changed[int(ref.shape[0] * .78):] = 0
    changed[:int(ref.shape[0] * .08), :int(ref.shape[1] * .45)] = 255
    assert routes.locate(changed, ref, steps[kind]) == (steps[kind]["x"], steps[kind]["y"])

    top, bottom = int(ref.shape[0] * .17), int(ref.shape[0] * .70)
    left, right = int(ref.shape[1] * .5625), int(ref.shape[1] * .875)
    if kind == "confirm":
        top, bottom = int(ref.shape[0] * .095), int(ref.shape[0] * .345)
        left, right = int(ref.shape[1] * .135), int(ref.shape[1] * .865)
    elif kind == "party":
        left, right = 0, ref.shape[1]
    changed[top:bottom, left:right] = 0
    assert routes.locate(changed, ref, steps[kind]) is None


def test_small_page_translation_does_not_break_matching(sample):
    route, frames, steps = sample
    ref = frames["quest"]
    shifted = np.roll(ref, 9, axis=0)
    # Keep the test translation free of wraparound pixels at the top edge.
    shifted[:9] = ref[:1]
    assert routes.locate(shifted, ref, steps["quest"]) == (
        steps["quest"]["x"], steps["quest"]["y"])


def test_multiple_matches_rejected(sample):
    route, frames, steps = sample
    ref = frames["support"]
    altered = ref.copy()
    altered[340:410] = ref[235:305]
    assert routes.locate(altered, ref, steps["support"]) is None
    shifted = np.roll(ref, 100, axis=0)
    assert routes.locate(shifted, ref, steps["support"]) == (400,370)


def test_attempt_accounting_and_retry(local, monkeypatch):
    t = tasks.add("custom", "test", {"text":"test"})
    tasks.update(t["id"], status="failed", error="old", session="old", usage_tokens=74475912, cost=200)
    tasks.retry(t["id"])
    assert not {"usage_tokens","error","session","cost"} & tasks.load()[0].keys()
    tasks.begin_attempt(t["id"], "new")
    with attempts.Attempt(t["id"], "new", True):
        with pytest.raises(RuntimeError, match="纯脚本"):
            worker._chat({}, [], [])
        with pytest.raises(RuntimeError, match="纯脚本"):
            server.plan_battle("test")
    class Reply:
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def read(self):
            return b'{"choices":[],"usage":{"total_tokens":39,"prompt_tokens":27,"completion_tokens":12}}'
    items = iter([None, Reply(), Reply()])
    def send(*a, **kw):
        r = next(items)
        if r is None:
            raise TimeoutError()
        return r
    monkeypatch.setattr(worker.time,"sleep",lambda _:None)
    monkeypatch.setattr(worker.urlrequest,"urlopen",send)
    cfg = dict(base_url="https://example.invalid", model="abc", api_key="SECRET_SENTINEL")
    with attempts.Attempt(t["id"], "new", False) as meter:
        worker._chat(cfg, [], ["tool"])
        worker._chat(cfg, [], [])
        assert meter.calls == 3 and meter.steps == 1 and meter.unknown == 1 and meter.tokens == 78
        assert "SECRET_SENTINEL" not in meter.path.read_text(encoding="utf8")
    assert tasks.load()[0]["usage_tokens"] == 78


def test_missing_route_does_not_load_model(local, monkeypatch):
    install(monkeypatch, None)
    result = worker.run_task(order({"id":"0"*32}))
    assert result["status"] == "blocked"
    assert result["model_requests"] == result["usage_tokens"] == 0
    with pytest.raises(ValueError):
        order({"id":"0"*32}, -1)


def test_fixed_batch_excludes_model_tasks(local, sample, monkeypatch):
    route, frames, steps = sample
    game = Game(frames, steps)
    install(monkeypatch, game)
    for attr in ("LOG_DIR", "PID_FILE", "STATE_FILE"):
        monkeypatch.setattr(worker, attr, local / attr)
    monkeypatch.delenv("FGO_WORKER_MODE", raising=False)
    tasks.add("custom", "legacy", {"text": "legacy"})
    t = tasks.add("quests", "known", {"quests": [{"quest_id": "fixture", "phase": 1}]})
    assert t["kind"] == "fixed" and t["apples"] == t["max_continues"] == 0
    with pytest.raises(ValueError):
        tasks.add("fixed", "other", {"quest_id": "fixture", "phase": 2})
    worker.main()
    old, done = tasks.load()
    assert old["status"] == "queued"
    assert done["status"] == "done" and done["model_requests"] == 0
    assert game.actions == list(steps)


def test_api_preview_and_order(local, sample, monkeypatch):
    from fgo_agent import api
    from starlette.requests import Request
    route, frames, steps = sample
    monkeypatch.setattr(api, "_busy", lambda: None)
    monkeypatch.setattr(api, "_input_device", lambda: Game(frames, steps))
    def req(method, body=None):
        async def recv():
            return {"type":"http.request","body":json.dumps(body).encode()}
        return Request({"type":"http","method":method,"path":"/api/fixed",
                        "headers":[(b"host",b"localhost"),(b"content-type",b"application/json")]},recv)
    preview = asyncio.run(api.fixed_routes_api(req("GET")))
    assert json.loads(preview.body)["routes"][0]["id"] == route["id"]
    image = asyncio.run(api.fixed_routes_api(req("POST", {"action":"snapshot"})))
    assert json.loads(image.body)["width"] == 960
    assert not tasks.load()
    assert not routes.validated(route)


def test_support_minima_and_stale(local, monkeypatch):
    entry = dict(id="e", servant="Mage", level=99, skills=[10,9,10], np_level=2)
    monkeypatch.setattr(script_selector.support_index, "list_entries", lambda: [entry])
    ready = script_selector._support_ready
    assert ready("Mage Lv99 NP2 10/9/10")["indexed"]
    for name in ["Mage Alter", "Mage Lv100", "Mage NP3", "Mage 10/10/10"]:
        assert not ready(name)["indexed"]
    entry["archived"] = True
    assert not ready("Mage")["indexed"]


def test_repeated_result_and_cost_policy(local):
    for tool in ("record_farm_result","record_template_result","record_flow_index"):
        assert worker._settlement_from_tool(tool, {"outcome":"success"}, '{"quest_id": 5}') == 0
    assert json.loads(server.record_flow_index(2, 1, "o1", party=["Alpha"]))["accepted"] is False
    assert not json.loads(server.save_enemy_script("test", "3-1", [100], ["Alpha"], [], "a4"))["ok"]


def test_index_assist_returns_suggestion_without_tap(local, monkeypatch):
    from fgo_agent import api, fixed_routes, llm_settings, windows_runner
    frame = np.full((540, 960, 3), 120, dtype=np.uint8)
    monkeypatch.setattr(fixed_routes, "get_snapshot", lambda key: frame)
    monkeypatch.setattr(llm_settings, "load_settings", lambda: {"base_url": "mock", "model": "vision"})
    monkeypatch.setattr(windows_runner, "_chat", lambda *args, **kwargs: {
        "choices": [{"message": {"content": '{"x": 400, "y": 270, "confidence": 0.92, "label": "关卡", "reason": "目标清晰"}'}}],
        "usage": {"total_tokens": 10},
    })
    result = api._fixed_index_assist({"key": "frame", "kind": "quest"})
    assert result["x"] == 400 and result["y"] == 270
    assert result["usable"] is True and result["kind"] == "quest"
