"""One device, one pinned route, zero model clients. Never dispatch via the MCP agent."""
from __future__ import annotations

import os
import re
import time
import uuid

import cv2

from . import fixed_routes, tasks, windows_actions


class Blocked(RuntimeError):
    pass


# Support selection: one initial scan plus at most this many - 1 learned
# refresh+confirm cycles.  Exhausting the bound fails closed; it never loops
# forever and never taps inside a refresh confirmation dialog.
SUPPORT_SCAN_ROUNDS = 5

# Starting the quest from the party-confirm page: the press flash can make the
# route matcher miss for a few frames, so only peek_screen()=="battle" proves
# the tap worked. One initial attempt plus up to five retries while the full
# party-confirm page is confirmed again after a complete wait window.
PARTY_START_MAX_ATTEMPTS = 6
PARTY_START_SETTLE_POLLS = 8
PARTY_START_OBSERVE_POLLS = 120
PARTY_START_POLL_DELAY = .5
PARTY_START_STABLE_HITS = 2
NON_BATTLE_INTERRUPT_SCREENS = frozenset({
    "menu", "support", "repeat", "ap_refill", "withdraw", "inventory_full",
    "close_dialog", "story"})


def validate_payload(payload):
    if not isinstance(payload, dict):
        raise ValueError("需要本地路线")
    key, count = payload.get("route"), payload.get("count", 1)
    if key is None and payload.get("quest_id") is not None and payload.get("phase") is not None:
        key = fixed_routes.by_quest(payload["quest_id"], payload["phase"])
    if not isinstance(key, str) or not re.fullmatch("[a-f0-9]{32}", key):
        raise ValueError("请选择已核对的本地路线")
    if type(count) is not int or not 1 <= count <= 100:
        raise ValueError("周回次数应为 1 到 100 的整数")
    return {"route": key, "count": count}


def _cancelled(task, session):
    return not any(t["id"] == task["id"] and t.get("session") == session and t["status"] == "running"
                   for t in tasks.load())


class Controller:
    def __init__(self, task, attempt, device, bridge, resolved, wait=time.sleep):
        self.task, self.attempt, self.device, self.bridge = task, attempt, device, bridge
        self.route, self.refs, self.command, self.turns = resolved
        self.wait = wait
        self.last_image = None
        self.completed = task.get("fixed_completed", 0)
        self.pending = task.get("fixed_pending")
        self.clears = []
        self.stage = "准备"

    def guard(self):
        if _cancelled(self.task, self.attempt.session):
            raise Blocked("任务已停止")

    def note(self, stage, **values):
        self.stage = stage
        self.attempt.event("step", stage=stage, **values)
        windows_actions.append_event({"kind": "say", "text": stage})

    def checkpoint(self):
        if not tasks.update_attempt(self.task["id"], self.attempt.session,
                                    fixed_pending=self.pending, fixed_completed=self.completed,
                                    run_ledger=self.ledger()):
            raise Blocked("队列状态已改变")

    def ledger(self):
        return dict(total_clears=len(self.clears), battle_ids=self.clears, apples_used=0,
                    total_continues=0, total_retreats=0, route=self.route["id"],
                    quest_id=self.route["quest_id"], phase=self.route["phase"])

    def observe(self):
        self.guard()
        self.last_image = self.device.screenshot()
        return self.last_image

    def call(self, cmd, **fields):
        self.guard()
        return self.bridge.call(cmd, **fields)

    def _wait_support_interactive(self, image=None, polls=40):
        """Wait until the support picker is the live, settled screen.

        ``peek_screen`` must report ``support`` (not loading/transition) and two
        consecutive screenshots must show the same non-blank class-tab row and
        the same support list area (the list may still be redrawing after a
        refresh).  Only then is a class-tab tap meaningful instead of being
        swallowed by the still-running transition.  Returns the settled
        screenshot or None.
        """
        from . import support_index
        previous = None
        wanted = self.refs["support"].shape
        for _ in range(polls):
            if self.call("peek_screen")["screen"] != "support":
                previous = None
                self.wait(.35)
                continue
            current = image if image is not None else self.observe()
            image = None
            if current.shape != wanted:
                raise Blocked("分辨率已变动")
            if (previous is not None and support_index.tab_strip_stable(previous, current)
                    and support_index.page_stable(previous, current)):
                return current
            previous = current
            self.wait(.35)
        return None

    def _prepare_support_class(self, image, step=None, ref=None):
        """Restore the route's servant class when the support page was left on another tab.

        The saved route image remains the final authority. The tap is only a
        precondition for matching that image and is skipped when the plan uses
        an explicitly recommended-list target.  It may only be sent after the
        picker has settled, and is verified from the visible tab selection; a
        tap that changed nothing is retried at most once at the same known
        tab centre.
        """
        target = fixed_routes.support_target(self.route)
        try:
            from . import support_index
        except Exception:
            return image
        if not target:
            return image
        label = str(target)
        if "推荐" in label or "recommend" in label.casefold():
            target_class = "recommend"
        else:
            target_class = support_index.resolve_class(label)
        # The recorded route screenshot is authoritative once the plan target
        # has a resolvable servant class. This keeps a route recorded on
        # Recommend from being redirected to Extra merely because the servant
        # itself belongs to Extra.
        recorded_class = support_index.selected_tab(ref) if ref is not None else None
        # Use the recorded tab when the plan label cannot be resolved from the local atlas.
        # The route screenshot remains self-contained and authoritative for this precondition.
        generic_labels = {"support", "friend", "assist", "supportservant", "friendsupport"}
        if not target_class and label.strip().casefold() in generic_labels:
            return image
        cls = recorded_class or target_class
        if not cls:
            return image
        ready = self._wait_support_interactive(image)
        if ready is None:
            raise Blocked("未确认助战选择页可交互")
        if step is not None and ref is not None and fixed_routes.locate(ready, ref, step):
            # The page settled directly onto the recorded support row.
            return ready
        height, width = ready.shape[:2]
        x, y = support_index.tab_center(cls, width, height)
        if support_index.tab_tile_selected(ready, cls):
            self._support_class = cls
            self._support_class_tile = support_index.tab_tile(ready, cls)
            return ready
        after = ready
        for _attempt in range(2):
            self.guard()
            self.device.tap(x, y)
            self.wait(.8)
            after = self._wait_support_interactive()
            if after is None:
                raise Blocked("切换助战后未确认助战选择页")
            if support_index.tab_tile_selected(after, cls):
                self._support_class = cls
                self._support_class_tile = support_index.tab_tile(after, cls)
                return after
            # No visible change means the tap was swallowed or the game stayed
            # on another tab. Retry the known centre once, then fail closed.
            if _attempt == 0:
                self.attempt.event("retry_support_tab", reason="support_tab_selection_unchanged")
            ready = after
        raise Blocked("support_tab_no_response_after_retry")

    def _verify_support_class_after_refresh(self, cls, expected_tile):
        """Fail closed if the refresh changed the class tab away from the target."""
        from . import support_index
        image = self._wait_support_interactive()
        if image is None:
            raise Blocked("刷新后未确认助战选择页")
        if not support_index.tab_tile_stable(expected_tile, image, cls):
            raise Blocked("刷新后助战职阶页签变化，未重复切换")

    def _wait_refresh_button(self, polls=60, delay=.5):
        """Wait for the learned refresh button to become clickable again.

        After a refresh the button shows a countdown and the learned template
        does not match (score ~0.30 instead of ~0.997).  Waiting for the match
        to return avoids tapping a disabled control or spinning on it.
        """
        from . import support_index
        wanted = self.refs["support"].shape
        for _ in range(polls):
            if self.call("peek_screen")["screen"] != "support":
                raise Blocked("未确认助战选择页")
            image = self.observe()
            if image.shape != wanted:
                raise Blocked("分辨率已变动")
            match = support_index.refresh_button_match(image)
            if match.get("found"):
                return image, match
            self.wait(delay)
        raise Blocked("助战刷新按钮冷却中或未学习")

    def _refresh_support_for_route(self):
        """Refresh through the learned button + confirmation templates, once per round."""
        if self.call("peek_screen")["screen"] != "support":
            raise Blocked("未确认助战选择页")
        from . import support_index
        _, match = self._wait_refresh_button()
        x, y = match["center"]
        self.guard()
        self.device.tap(int(x), int(y))
        self.wait(1.0)
        confirm = support_index.refresh_confirm_match(self.observe())
        if not confirm.get("found"):
            raise Blocked("助战刷新确认按钮未学习")
        x, y = confirm["center"]
        self.guard()
        self.device.tap(int(x), int(y))
        self.wait(2.0)

    def _wait_party_start_stable(self, ref, step, polls=40):
        """Wait for consecutive confirmed party-confirm samples before a retry.

        Returns ``battle``/a known non-battle screen name (pass-through), or
        ``party`` after PARTY_START_STABLE_HITS consecutive route matches.
        Returns None when the page cannot be re-confirmed within the budget.
        """
        hits = 0
        for _ in range(polls):
            self.guard()
            screen = self.call("peek_screen")["screen"]
            if screen == "battle":
                return "battle"
            if screen in NON_BATTLE_INTERRUPT_SCREENS:
                return screen
            image = self.observe()
            if image.shape != ref.shape:
                raise Blocked("分辨率已变动")
            if fixed_routes.locate(image, ref, step) is not None:
                hits += 1
                if hits >= PARTY_START_STABLE_HITS:
                    return "party"
            else:
                hits = 0
            self.wait(PARTY_START_POLL_DELAY)
        return None

    def _wait_party_start_outcome(self, ref, step):
        """Sample one tap's result; only peek_screen()=="battle" means success.

        A missing route match during the press flash is not a departure. Keep
        sampling; after one full wait window a complete party-confirm page is
        reported as ``party`` (tap swallowed), while known non-battle screens
        are returned for battle() to raise its existing interrupt error.
        """
        for poll in range(PARTY_START_OBSERVE_POLLS):
            self.guard()
            screen = self.call("peek_screen")["screen"]
            if screen == "battle":
                return "battle"
            if screen in NON_BATTLE_INTERRUPT_SCREENS:
                return screen
            image = self.observe()
            if image.shape != ref.shape:
                raise Blocked("分辨率已变动")
            if (poll + 1 >= PARTY_START_SETTLE_POLLS
                    and fixed_routes.locate(image, ref, step) is not None):
                return "party"
            self.wait(PARTY_START_POLL_DELAY)
        return None

    def _tap_party_start(self, pos, ref, step):
        """Tap the party-start button until peek_screen() confirms ``battle``.

        The complete party-confirm page after a full wait window means the tap
        was swallowed, not that the page was left. Up to
        PARTY_START_MAX_ATTEMPTS taps (one initial plus five retries) are sent
        only after the page was re-confirmed as stable. Success is never
        inferred from locate==None, and screen=="battle" stops all tapping.
        """
        for attempt in range(1, PARTY_START_MAX_ATTEMPTS + 1):
            if attempt > 1:
                state = self._wait_party_start_stable(ref, step)
                if state == "battle":
                    return
                if state in NON_BATTLE_INTERRUPT_SCREENS:
                    return
                if state != "party":
                    raise Blocked("party_start_page_unstable_before_retry")
            self.guard()
            self.device.tap(*pos)
            self.wait(1.0)
            outcome = self._wait_party_start_outcome(ref, step)
            if outcome == "battle":
                return
            if outcome in NON_BATTLE_INTERRUPT_SCREENS:
                return
            if outcome is None:
                raise Blocked("party_start_no_battle_confirmation")
            # Still the complete party-confirm page after a full wait window:
            # this tap was swallowed. Retry only from a re-confirmed page.
            if attempt < PARTY_START_MAX_ATTEMPTS:
                self.attempt.event("retry_start_battle", attempt=attempt,
                                   next_attempt=attempt + 1,
                                   reason="party_start_page_unchanged")
                continue
            raise Blocked("party_start_no_response_after_retry")

    def navigate(self, via_repeat):
        # Only the support list may be scrolled. A missing transition never replays a tap.
        self._support_class = None
        self._support_class_tile = None
        for step in self.route["steps"]:
            kind = step["kind"]
            if via_repeat and kind in ("quest", "confirm", "switch"):
                continue
            self.note({"quest": "选关", "confirm": "关卡确认", "support": "匹配助战",
                       "switch": "选择预设队伍", "party": "核对编队与出击"}[kind])
            # Support may need several list updates: scan this class tab with
            # the usual three scrolls, run one learned refresh+confirm chain,
            # wait for the list to settle, then scan again. SUPPORT_SCAN_ROUNDS
            # includes the initial scan and is a hard bound.
            rounds = SUPPORT_SCAN_ROUNDS if kind == "support" else 1
            # Class preparation belongs to this support visit, not to one scan
            # round: resetting it after the refresh tapped the class tab again.
            support_class_handled = False
            support_class = None
            support_class_tile = None
            for scan_round in range(rounds):
                self.guard()
                prior = None
                stable_hits = 0
                scrolls = 0
                for poll in range(40):
                    ref = self.refs[kind]
                    image = self.observe()
                    if image.shape != ref.shape:
                        raise Blocked("分辨率已变动")
                    pos = fixed_routes.locate(image, ref, step)
                    if kind == "support" and not support_class_handled:
                        support_class_handled = True
                        if not pos:
                            image = self._prepare_support_class(image, step, ref)
                            support_class = self._support_class
                            support_class_tile = self._support_class_tile
                            if image.shape != ref.shape:
                                raise Blocked("分辨率已变动")
                            pos = fixed_routes.locate(image, ref, step)
                    if kind == "switch":
                        # Selecting the support can already leave the game on the
                        # target preset's party-confirm page (T-016). Tapping the
                        # switch control then makes the start button ignore taps.
                        # Never tap switch when the party reference already matches;
                        # this also keeps the old re-entry short-circuit where the
                        # switch reference itself did not match.
                        party = self.route["steps"][-1]
                        if fixed_routes.locate(image, self.refs["party"], party) is not None:
                            self.attempt.event("switch_skipped", reason="party_page_already_matched")
                            break
                    if pos:
                        stable_hits = stable_hits + 1 if pos == prior else 1
                    else:
                        stable_hits = 0
                    required_stable_hits = 4 if kind == "party" else 2
                    if pos and stable_hits >= required_stable_hits:
                        if kind == "support" and self.call("peek_screen")["screen"] != "support":
                            raise Blocked("未确认助战选择页")
                        if kind == "party":
                            # Persist intent BEFORE the only action that starts combat. A retry may
                            # never silently pay AP twice after a crash or delayed game response.
                            self.pending = uuid.uuid4().hex
                            self.checkpoint()
                            self.attempt.event("start_battle", battle_id=self.pending)
                        self.guard()
                        if kind == "party":
                            self._tap_party_start(pos, ref, step)
                        else:
                            self.device.tap(*pos)
                            self.wait(.6)
                        break
                    prior = pos
                    if (not pos and kind == "support" and poll in (12, 20, 28) and scrolls < 3
                            and self.call("peek_screen")["screen"] == "support"):
                        h, w = image.shape[:2]
                        self.guard()
                        self.device.swipe(w // 2, int(h * .8), w // 2, int(h * .33), 450)
                        scrolls += 1
                        self.wait(.9)
                    else:
                        self.wait(.35)
                else:
                    if kind == "support" and scan_round + 1 < rounds:
                        self._refresh_support_for_route()
                        if support_class is not None and support_class_tile is not None:
                            self._verify_support_class_after_refresh(support_class, support_class_tile)
                        continue
                    raise Blocked("未找到唯一匹配画面，未重复点击")
                break

    def battle(self):
        self.note("等待战斗开始")
        self.call("reset_battle")
        for _ in range(90):
            screen = self.call("peek_screen")["screen"]
            if screen == "battle":
                break
            if screen in NON_BATTLE_INTERRUPT_SCREENS:
                raise Blocked(f"出击中断，当前画面 {screen}")
            self.wait(.75)
        else:
            raise Blocked("等待战斗超时")
        state = self.call("fixed_advance", timeout=25)
        last_wave = last_turn = 0
        for _ in range(sum(self.turns)):
            if state.get("screen") != "battle" or state.get("saw_result"):
                raise Blocked("战斗状态不明确")
            info = state.get("battle") or {}
            wave, turn = info.get("wave"), info.get("turn_in_wave")
            if (type(wave) is not int or type(turn) is not int or not 1 <= wave <= len(self.turns)
                    or not 1 <= turn <= self.turns[wave - 1]
                    or (wave, turn) not in ((last_wave + 1, 1), (last_wave, last_turn + 1))):
                raise Blocked(f"计划外波次或回合 {wave}/{turn}")
            self.note(f"第 {wave} 波 · 第 {turn} 回合", battle_id=self.pending)
            self.call("fixed_turn", command=self.command, wave=wave, turn=turn)
            last_wave, last_turn = wave, turn
            state = self.call("fixed_advance", timeout=180)
            screen = state.get("screen")
            if screen == "battle" and not state.get("saw_result"):
                continue
            if (wave != len(self.turns) or state.get("saw_result") is not True
                    or screen not in {"menu", "support", "repeat", "ap_refill"}):
                raise Blocked(f"未确认最终结算，当前画面 {screen}")
            battle_id = self.pending
            self.clears.append(battle_id)
            self.completed += 1
            self.pending = None
            self.checkpoint()
            self.note(f"确认通关，累计 {self.completed} 场", battle_id=battle_id, screen=screen)
            return screen
        raise Blocked("已用完脚本回合，未确认通关")

    def execute(self, count):
        if self.pending:
            raise Blocked("上次出击结果未知，已拒绝重复开战。核实游戏进度后按剩余次数新建任务")
        screen = "menu"
        while self.completed < count:
            self.guard()
            if screen == "ap_refill":
                raise Blocked("体力不足，禁止自动补充")
            if screen == "repeat":
                self.note("再战")
                self.call("fixed_repeat")
                self.wait(1)
            self.navigate(screen in ("support", "repeat"))
            screen = self.battle()

    def evidence(self):
        try:
            image = self.device.screenshot()
            path = self.attempt.path.with_suffix(".png")
            path.write_bytes(cv2.imencode(".png", image)[1].tobytes())
            return path.name
        except Exception:
            return None


def run(task, attempt, configure):
    windows_actions.start_session(attempt.session, "本地脚本 · " + task["title"])
    controller = bridge = None
    try:
        payload = validate_payload(task["payload"])
        if task.get("fixed_pending"):
            raise Blocked("上次出击结果未知，禁止自动重开。请先核实战果")
        resolved = fixed_routes.resolve(payload["route"])
        if payload["count"] > 1 and not fixed_routes.validated(resolved[0]):
            raise Blocked("新路线需要先确认单次通关，才可连续周回")
        configure()
        from .bridge import Bridge
        from .device import Device
        serial = os.environ.get("FGO_SERIAL")
        if not serial:
            raise Blocked("未找到唯一设备，请核对 ADB 设置")
        device = Device(serial)
        if not device.fgo_running():
            raise Blocked("未检测到当前区服的游戏进程")
        bridge = Bridge()
        controller = Controller(task, attempt, device, bridge, resolved)
        controller.execute(payload["count"])
        fixed_routes.mark_validated(controller.route, controller.clears)
        report = f"本地脚本完成 {controller.completed}/{payload['count']} 场，未调用模型或补充体力。"
        return dict(status="done", exit=0, report=report, error=None, run_ledger=controller.ledger())
    except Exception as exc:
        stage = controller.stage if controller else "预检"
        message = f"{stage} · {exc}"
        if controller and controller.pending:
            fixed_routes.invalidate(controller.route)
        proof = controller.evidence() if controller and not _cancelled(task, attempt.session) else None
        attempt.event("blocked", stage=stage, reason=str(exc)[:500], evidence=proof)
        windows_actions.append_event({"kind": "say", "text": message})
        return dict(status="blocked", exit=2, report=message, error=message, failure_kind="fixed",
                    failure={"stage": stage, "evidence": proof},
                    run_ledger=controller.ledger() if controller else {"total_clears": 0})
    finally:
        if bridge is not None:
            bridge.close()
