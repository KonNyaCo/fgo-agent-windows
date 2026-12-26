"""P1: record a manual battle trace and turn it into a candidate enemy script.

The runner feeds every tool result here.  A trace is reset after every confirmed quest clear
(the starting clear_before is kept in the candidate for provenance).  The candidate is always
created as tier=candidate by enemy_index; it must not silently replace verified scripts.
"""
from __future__ import annotations

import re
import time


class ExtractionError(ValueError):
    """The manual trace could not be turned into a candidate (with a human reason)."""


def new_trace(*, start_step: int, clear_epoch: int, task_title: str = "") -> dict:
    return {
        "started_at": time.time(),
        "start_step": int(start_step),
        "clears_before": int(clear_epoch),
        "task_title": task_title or "",
        "records": [],
        "last_battle": None,
        "saw_withdraw": False,
        "context": {
            "task_title": task_title or "", "shape": None, "hp_per_wave": None,
            "party": [], "ces": [], "support": "", "mystic_code": "",
            "quest_id": None, "name_hint": "", "reference_script_id": None,
        },
    }


_OUTSIDE_BATTLE_SCREENS = frozenset({
    "menu", "support", "repeat", "ap_refill",
    "result", "result_bond", "result_drops", "quest_reward",
})


def _battle_dict(result_state) -> dict | None:
    if isinstance(result_state, dict) and isinstance(result_state.get("battle"), dict):
        return result_state["battle"]
    return None


def parse_scout_text(text: str) -> dict | None:
    """Parse a scout_quest text response into {'shape': '2-1', 'hp_per_wave': [..]}."""
    blocks = re.split(r"(?m)^[ \t]*Wave[ \t]+\d+[ \t]*:[ \t]*\r?\n?", str(text or ""))
    if len(blocks) < 2:
        return None
    counts, hps = [], []
    for block in blocks[1:]:
        values = [int(h.replace(",", "")) for h in re.findall(r"\bHP\s+([\d,]+)\b", block)]
        if values:
            counts.append(len(values))
            hps.append(sum(values))
    if not counts:
        return None
    return {"shape": "-".join(map(str, counts)), "hp_per_wave": hps}


def _update_context(trace: dict, tool: str, args: dict, result_state, text: str) -> None:
    ctx = trace["context"]
    if tool == "lookup_enemy_scripts":
        if args.get("shape"):
            ctx["shape"] = str(args.get("shape"))
        if args.get("hp_per_wave"):
            ctx["hp_per_wave"] = [int(x) for x in args.get("hp_per_wave") or []]
        if isinstance(result_state, dict):
            ctx["lookup_count"] = result_state.get("count")
            rows = result_state.get("scripts") or []
            if rows:
                row = rows[0]
                ctx["reference_script_id"] = row.get("id")
                ctx["name_hint"] = stage = row.get("name") or ""
                for k_src, k_dst in (("party", "party"), ("ces", "ces"),
                                     ("mystic_code", "mystic_code"),
                                     ("support_criteria", "support")):
                    if not ctx.get(k_dst) and row.get(k_src):
                        ctx[k_dst] = row.get(k_src)
                if not ctx.get("hp_per_wave") and row.get("hp_per_wave"):
                    ctx["hp_per_wave"] = row.get("hp_per_wave")
    elif tool == "scout_quest":
        if args.get("quest_id") is not None:
            ctx["quest_id"] = args.get("quest_id")
        parsed = parse_scout_text(text)
        if parsed:
            ctx["shape"] = parsed["shape"]
            ctx["hp_per_wave"] = parsed["hp_per_wave"]
    elif tool == "prepare_battle":
        if args.get("quest_id") is not None:
            ctx["quest_id"] = args.get("quest_id")
        for key in ("party", "ces"):
            if args.get(key):
                ctx[key] = list(args.get(key) or [])
        if args.get("mystic_code"):
            ctx["mystic_code"] = args.get("mystic_code")
    elif tool == "record_flow_index":
        if args.get("quest_id") is not None:
            ctx["quest_id"] = args.get("quest_id")
        for key in ("party", "ces"):
            if args.get(key):
                ctx[key] = list(args.get(key) or [])
        if args.get("mystic_code"):
            ctx["mystic_code"] = args.get("mystic_code")
        if args.get("support"):
            ctx["support"] = args.get("support")
    elif tool == "save_enemy_script":
        if args.get("name"):
            ctx["name_hint"] = args.get("name")
        if args.get("shape"):
            ctx["shape"] = args.get("shape")
        if args.get("hp_per_wave"):
            ctx["hp_per_wave"] = args.get("hp_per_wave")
        for k_src, k_dst in (("party", "party"), ("ces", "ces"),
                             ("mystic_code", "mystic_code"),
                             ("support_criteria", "support")):
            if args.get(k_src):
                ctx[k_dst] = args.get(k_src)
    elif tool == "select_support":
        if isinstance(result_state, dict) and isinstance(result_state.get("support_selected"), dict):
            sel = result_state["support_selected"]
            if sel.get("servant") and not ctx.get("support"):
                ce = f" + {sel['ce']}" if sel.get("ce") else ""
                ctx["support"] = f"{sel['servant']}{ce}"
    elif tool == "select_quest_script":
        if isinstance(result_state, dict):
            if result_state.get("quest_id") and not ctx.get("quest_id"):
                ctx["quest_id"] = result_state.get("quest_id")
            if result_state.get("party") and not ctx.get("party"):
                ctx["party"] = list(result_state.get("party") or [])
            if result_state.get("ces") and not ctx.get("ces"):
                ctx["ces"] = list(result_state.get("ces") or [])
            if result_state.get("support") and not ctx.get("support"):
                ctx["support"] = str(result_state.get("support") or "")
            if result_state.get("mystic_code") and not ctx.get("mystic_code"):
                ctx["mystic_code"] = str(result_state.get("mystic_code") or "")
    elif tool == "bond_fill":
        m_party = re.search(r"(?m)^party\s*=\s*(\[[^\n]+\])", str(text or ""))
        m_ces = re.search(r"(?m)^ces\s*=\s*(\[[^\n]+\])", str(text or ""))
        if m_party:
            try:
                import json as _json
                ctx["party"] = [x for x in _json.loads(m_party.group(1)) if x]
            except Exception:
                pass
        if m_ces:
            try:
                import json as _json
                ctx["ces"] = _json.loads(m_ces.group(1))
            except Exception:
                pass


def observe(trace: dict | None, *, step: int, tool: str, args: dict,
            result_state=None, text: str = "", error: bool = False) -> dict | None:
    """Append one tool step to the trace (pre-state is the previous battle state)."""
    if trace is None:
        return None
    pre = trace.get("last_battle") if isinstance(trace.get("last_battle"), dict) else {}
    post = _battle_dict(result_state)
    screen = result_state.get("screen") if isinstance(result_state, dict) else None
    rec = {
        "step": int(step), "tool": tool, "ok": not error, "screen": screen,
        "pre_wave": pre.get("wave"), "pre_turn": pre.get("turn_in_wave"),
        "wave": post.get("wave") if post else None,
        "turn": post.get("turn_in_wave") if post else None,
    }
    if tool == "act":
        rec["command"] = str(args.get("command") or "")
    elif tool == "play_cards":
        rec["cards"] = [int(x) for x in (args.get("cards") or [])]
        rec["nps"] = [int(x) for x in (args.get("nps") or [])]
        rec["cards_before_np"] = int(args.get("cards_before_np") or 0)
    if screen == "withdraw":
        trace["saw_withdraw"] = True
    trace["records"].append(rec)
    if not error:
        _update_context(trace, tool, args, result_state, text)
    if isinstance(post, dict) and post.get("wave") and post.get("turn_in_wave"):
        trace["last_battle"] = dict(post)
    elif screen in _OUTSIDE_BATTLE_SCREENS:
        # Only clear last_battle when we genuinely leave combat; transient screens during a
        # fight (unknown, death_animation, between_waves, loading, close_dialog, withdraw)
        # must preserve battle context so the next act/play_cards can still be placed.
        trace["last_battle"] = None
    return rec


def manual_action_count(trace: dict | None) -> int:
    if not trace:
        return 0
    return sum(1 for r in trace.get("records", [])
               if r.get("ok") and r.get("tool") in ("act", "play_cards") and
               (r.get("command") or r.get("nps") or r.get("cards")))


def _turns_with_warnings(trace: dict) -> tuple[list[dict], list[str]]:
    turns: list[dict] = []
    by_key: dict[tuple, dict] = {}
    warnings: list[str] = []
    last_wave: int | None = None
    last_turn: int | None = None
    last_turn_closed = False  # True right after play_cards finished a turn

    records = trace.get("records", [])
    for idx, r in enumerate(records):
        # Track any battle state observed on non-action tools (look / advance / open_cards)
        if r.get("ok") and r.get("wave") and r.get("turn") and r.get("tool") not in ("act", "play_cards"):
            rw, rt = int(r["wave"]), int(r["turn"])
            if (rw, rt) != (last_wave, last_turn):
                last_wave, last_turn = rw, rt
                last_turn_closed = False

        if not r.get("ok") or r.get("tool") not in ("act", "play_cards"):
            continue
        if r.get("command") is None and r.get("cards") is None and r.get("nps") is None:
            continue

        tool = r.get("tool")
        step = r.get("step")
        pre_w, pre_t = r.get("pre_wave"), r.get("pre_turn")
        post_w, post_t = r.get("wave"), r.get("turn")
        # Treat 0/0 as invalid/uninitialized
        if pre_w is not None and int(pre_w) <= 0:
            pre_w = None
        if pre_t is not None and int(pre_t) <= 0:
            pre_t = None
        if post_w is not None and int(post_w) <= 0:
            post_w = None
        if post_t is not None and int(post_t) <= 0:
            post_t = None

        wave: int | None = None
        turn: int | None = None
        inferred_reason: str | None = None

        if pre_w is not None and pre_t is not None:
            # If the previous action already closed that exact turn with play_cards, a brand-new
            # act/play_cards whose pre_state is stale (because advance returned death_animation or
            # withdraw instead of battle) belongs to the next turn!
            if last_turn_closed and last_wave == int(pre_w) and last_turn == int(pre_t):
                if tool == "act" and post_w is not None and post_t is not None:
                    wave, turn = int(post_w), int(post_t)
                    inferred_reason = f"step {step} act pre_battle 滞后，采用自身返回 W{wave}T{turn}"
                else:
                    wave, turn = int(pre_w), int(pre_t) + 1
                    inferred_reason = f"step {step} {tool} 紧接上回合结束且缺少新回合 battle，推断为 W{wave}T{turn}"
            else:
                wave, turn = int(pre_w), int(pre_t)
        elif tool == "act" and post_w is not None and post_t is not None:
            # act executes within the active turn; its post battle state is the exact turn.
            wave, turn = int(post_w), int(post_t)
            inferred_reason = f"step {step} act 缺少 pre_battle，回退使用自身返回 W{wave}T{turn}"
        elif last_wave is not None and last_turn is not None:
            if last_turn_closed:
                wave, turn = last_wave, last_turn + 1
                inferred_reason = f"step {step} {tool} 缺少 pre_battle，按上回合顺推为 W{wave}T{turn}"
            else:
                wave, turn = last_wave, last_turn
                inferred_reason = f"step {step} {tool} 缺少 pre_battle，沿用同回合 W{wave}T{turn}"
        elif tool == "play_cards" and post_w is not None and post_t is not None:
            if int(post_t) > 1:
                wave, turn = int(post_w), int(post_t) - 1
            else:
                wave, turn = max(1, int(post_w) - 1), 1
            inferred_reason = f"step {step} play_cards 缺少 pre_battle，按返回状态反推为 W{wave}T{turn}"
        else:
            # Look ahead to the next battle state in the trace before defaulting to W1T1.
            ahead = next(
                ((int(x["wave"]), int(x["turn"])) for x in records[idx + 1:]
                 if x.get("ok") and x.get("wave") and x.get("turn") and int(x["wave"]) > 0 and int(x["turn"]) > 0),
                None,
            )
            if ahead and tool == "act":
                wave, turn = ahead
                inferred_reason = f"step {step} act 缺少 battle，前瞻采用 W{wave}T{turn}"
            else:
                wave, turn = 1, 1
                inferred_reason = f"step {step} {tool} 缺少 battle，默认归入 W1T1"

        if inferred_reason:
            warnings.append(inferred_reason)

        key = (int(wave), int(turn))
        item = by_key.get(key)
        if item is None:
            item = {"wave": int(wave), "turn_in_wave": int(turn), "act": "",
                    "cards": [], "nps": []}
            by_key[key] = item
            turns.append(item)
        if tool == "act":
            item["act"] += str(r.get("command") or "")
            last_wave, last_turn = int(wave), int(turn)
            last_turn_closed = False
        elif tool == "play_cards":
            item["cards"] = list(r.get("cards") or [])
            item["nps"] = list(r.get("nps") or [])
            item["cards_before_np"] = int(r.get("cards_before_np") or 0)
            last_wave, last_turn = int(wave), int(turn)
            last_turn_closed = True
            # If play_cards returned the next turn's battle state directly, advance cursor
            if post_w is not None and post_t is not None:
                pw, pt = int(post_w), int(post_t)
                if (pw, pt) != (last_wave, last_turn):
                    last_wave, last_turn = pw, pt
                    last_turn_closed = False
    if not turns:
        raise ExtractionError("本轮没有 act/play_cards 战斗动作")
    return turns, warnings


def _turns(trace: dict) -> list[dict]:
    turns, _ = _turns_with_warnings(trace)
    return turns


def build_farm_command(turns: list[dict]) -> tuple[str | None, str]:
    """Build an FGA whole-battle skill_command from recorded turns.

    In FGO, casting 1 or 2 NPs still requires picking 1-2 filler face cards to make 3 cards;
    FGA automatically fills remaining face cards after NPs. So a turn with NPs and
    ``cards_before_np == 0`` compiles cleanly into an FGA farm_command! Only pure face-card
    turns (no NPs) or turns depending on ``cards_before_np > 0`` fall back to turn_script.
    """
    pieces: list[str] = []
    prev_wave = None
    for t in turns:
        nps = list(t.get("nps") or [])
        cards = list(t.get("cards") or [])
        before_np = int(t.get("cards_before_np") or 0)
        if before_np > 0:
            return None, "存在宝具前指定面卡（cards_before_np > 0）；保留 turn_script"
        if cards and not nps:
            return None, "存在纯面卡/暴击回合（无宝具）；farm_command 不能表达指定面卡序列"
        np_digits = []
        for n in nps:
            if n not in (1, 2, 3):
                return None, f"非法 NP 位次 {n!r}"
            np_digits.append(str(n + 3))
        seg = str(t.get("act") or "") + "".join(np_digits)
        if not seg:
            return None, f"wave {t.get('wave')} turn {t.get('turn_in_wave')} 没有动作"
        if prev_wave is not None:
            pieces.append(",#," if int(t.get("wave")) != prev_wave else ",")
        pieces.append(seg)
        prev_wave = int(t.get("wave"))
    command = "".join(pieces)
    return (command or None), ("" if command else "空命令")


def extract_candidate(trace: dict) -> dict:
    """Turn a recorded battle trace into candidate fields. Raises ExtractionError(reason)."""
    if manual_action_count(trace) == 0:
        raise ExtractionError("本轮没有 act/play_cards 战斗动作")
    turns, infer_warnings = _turns_with_warnings(trace)
    farm_command, farm_reason = build_farm_command(turns)
    kind = "farm_command" if farm_command else "turn_script"
    ctx = dict(trace.get("context") or {})
    shape = str(ctx.get("shape") or "").strip()
    warnings: list[str] = list(infer_warnings)
    if trace.get("saw_withdraw"):
        warnings.append("本场经历过全灭续关（withdraw），候选脚本仅作复盘参考")
    if not shape:
        shape = "*"
        warnings.append("缺少 shape，candidate 以 * 保存")
    hp = [int(x) for x in (ctx.get("hp_per_wave") or [])]
    if not hp:
        warnings.append("缺少 hp_per_wave")
    if not ctx.get("party"):
        warnings.append("缺少队伍 party")
    if not farm_command:
        warnings.append(farm_reason or "非 farm_command，保存 turn_script")
    name = str(ctx.get("name_hint") or ctx.get("task_title") or "自动提炼战斗")
    name = f"自动提炼-{name}" if not str(name).startswith("自动提炼") else str(name)
    steps = [{k: r.get(k) for k in
              ("step", "tool", "ok", "screen", "pre_wave", "pre_turn", "wave", "turn",
               "command", "cards", "nps")}
             for r in trace.get("records", [])]
    return {
        "name": name, "shape": shape, "hp_per_wave": hp,
        "party": list(ctx.get("party") or []), "ces": list(ctx.get("ces") or []),
        "support_criteria": str(ctx.get("support") or ""),
        "mystic_code": str(ctx.get("mystic_code") or ""),
        "skill_command": farm_command or "",
        "candidate_kind": kind, "turn_script": turns,
        "predicted_turns": len(turns),
        "notes": "自动从手动通关轨迹提炼；candidate 尚未用新执行器验证。",
        "extraction": {"warnings": warnings, "source_steps": steps,
                       "step_count": len(steps), "clears_before": trace.get("clears_before"),
                       "start_step": trace.get("start_step"),
                       "saw_withdraw": bool(trace.get("saw_withdraw")),
                       "quest_id": ctx.get("quest_id"),
                       "reference_script_id": ctx.get("reference_script_id")},
    }


def persist_candidate(trace: dict) -> dict:
    """Extract and save a tier=candidate script. Raises ExtractionError on failure."""
    from . import enemy_index
    fields = extract_candidate(trace)
    saved = enemy_index.save_script(
        fields["name"], fields["shape"], fields["hp_per_wave"], fields["party"],
        fields["ces"], fields["skill_command"], fields["support_criteria"],
        fields["mystic_code"], None, fields["predicted_turns"], "", fields["notes"],
        "", candidate_kind=fields["candidate_kind"], turn_script=fields["turn_script"],
        auto_extracted=True, extraction=fields["extraction"],
    )
    return {"id": saved.get("id"), "name": saved.get("name"),
            "tier": saved.get("tier"), "candidate_kind": fields["candidate_kind"],
            "warnings": fields["extraction"]["warnings"],
            "turn_count": len(fields["turn_script"]), "skill_command": fields["skill_command"]}
