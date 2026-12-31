"""Standalone Windows queue runner: OpenAI-compatible model API + direct MCP tool loop.

DSH is NOT required at runtime. The user fills API URL / API key / model in the board's
"模型 API 设置" tab (data/llm_settings.json). This worker calls
``<base_url>/chat/completions`` with the curated online fgo MCP tools, executes tool calls
in-process through ``server.mcp.call_tool``, enforces script-first orchestration, single
game-tool-per-turn serialization, deterministic apple budgets, automatic candidate
extraction/backfill, and Issue-2 final-report fact verification.

    python -m fgo_agent.windows_runner
"""
from __future__ import annotations

import asyncio
import ctypes
import json
import os
import re
import signal
import subprocess
import sys
import time
import uuid
from pathlib import Path
from urllib import error as urlerror
from urllib import request as urlrequest

from . import attempts, fact_check, tasks
from .llm_settings import load_settings
from .runtime_profile import DATA as PROFILE_DATA

PROJECT = Path(__file__).resolve().parents[2]
LOG_DIR = PROJECT / "evidence" / "windows_desktop_logs"
PID_FILE = PROFILE_DATA / "windows_runner.pid"
STATE_FILE = PROFILE_DATA / "windows_runner.json"
MAX_TOOL_TEXT = 18000

# Admin/maintenance tools belong in the board UI or manual CLI, not in the online agent's
# every-turn tool schema (reduces prompt bloat and context drift).
_ADMIN_ONLY_TOOLS = frozenset({
    "index_audit_log",
    "list_index_revisions",
    "rollback_index",
    "cleanup_index",
    "quarantine_script",
    "release_quarantined_script",
    "dedupe_candidate_scripts",
    "refresh_icon_index",
})

# Tools that mutate or wait on the live emulator screen: strictly 1 per model turn.
_GAME_ACTION_TOOLS = frozenset({
    "tap", "swipe", "back", "wait", "launch_fgo", "restart_fgo",
    "advance", "act", "open_cards", "play_cards", "close_cards",
    "farm_battle", "execute_enemy_script", "execute_turn_script",
    "select_servant", "select_ce", "select_support", "refresh_support",
    "confirm_support_refresh", "refill_ap",
})

_ACT_SCREEN_ERROR = "not on the battle command screen"

WINDOWS_WORKFLOW_HINT = """
Windows 执行闭环（精简版，与 CLAUDE.md 一致，不冲突）：
0. 主线规划先查 index_chapters()。看到主线列表、地图或下一关标记时，用 record_chapter_index 更新当前章节，只填画面确认的 progress、next_quest、quests、cleared_quests，未知主线/自由关总数留空。历史进度须与画面复核。
1. 脚本优先与固定攻略检索顺序（强制）：进关卡或配队前，先调 `select_quest_script(quest_id, quest_name, shape, hp_per_wave)`；
   - 若返回 `can_run_full_script=true`，直接按其编队/助战进战斗并调对应内置脚本器（`farm_battle` / `execute_enemy_script`），禁止逐回合手操。
   - 若返回无可用脚本（`can_run_full_script=false`），必须按固定顺序查攻略后再配队：
`lookup_quest_guide(...)` → 读取游戏内「攻略提示」→ **`lookup_web_guide(quest_name=..., chapter=..., enemy_class=..., hp_per_wave=...)`**（优先日服 AppMedia / GameWith / Kamigame 与 Mooncell，国服进度慢日服一年；查终章/新本必传章节、敌方职阶与 HP 避免搜到第一部旧冬木。GameWith 有具体机制/整体宝具清杂打法，也可用 direct_url 直接抓已知文章）→ 再配队。取不到外部攻略须如实说明，禁止假装看过。
2. 从者养成刷本：用户给出养成目标或缺少素材时，先调 `plan_upgrade_farming(...)`（需要保存目标先调 `set_upgrade_targets`），按其推荐的刷本顺序与已有脚本执行。
3. 从者战术摘要、色卡配合与编队登记：需要组队时先调 `select_formation_script(...)` → `team_presets()` / `team_templates()`；配队前调用 `servant_brief(name)` 核对宝具卡色（A/B/Q）、范围、技能引起的宝具形态变化（如 Mélusine S3 变身使宝具从 Arts 单体变为 Buster 全体）以及 OC(+1) 与 NP 充能(+%)的区别。遇到无 Atlas `quest_id` 的终章/活动新本时，**严禁盲目沿用上一关旧编队**，必须调用 `register_party(party=[...], quest_name=..., enemy_classes=[...])` 登记 1–6 号位名单——它会自动完成精准职阶解析、职阶克制评估与 `check_party_synergy` 色卡配合校验（杜绝如梅林 Buster S3 配兽艾蕾 Arts 宝具等错配）。
   - 手动战斗进入编队确认页后用 register_party 登记实际顺序（含重复助战、ces、mystic_code），不能抄推荐队伍。选队传 select_formation_script(query=关卡名)，先看 team_synergies。命中时用 lookup_team_synergy 核实当前首发、从者和御主本回合用技总数、敌充能和贯通、open_cards 结果、星及增益剩余回合。plan_battle 传关卡名。截图中的一击不代表通关，不能据此编造指令或校准宝具伤害。
4. 卡主权威性、同从者三连与客将防认错：
   - `open_cards()` 返回的 `battle.servants` → `servants_named` / `servant_name` 以及 `owner_counts` / `same_servant_triple_available`（同从者 ≥3 张可三连+EX）是**唯一权威**，严禁仅凭“卡面看起来像谁”覆盖结构化结果；换队、通关或撤退后旧队名缓存立即失效，新战斗必须重新 `register_party(...)`。
   - 看到「客将从者 / NPC」不显示本名时，直接把屏幕宝具名（如「灼烧殆尽的炎笼」）传给 `lookup_servant("<宝具名>")` 反查真实从者，绝不凭旧笔记猜名。
5. 自动学习模板、职阶纠错与配礼装核实：`select_servant` / `select_ce` 返回 `learning_armed` 时，直接手动点击目标卡面即可自动录模板；落盘后立刻核对编队槽位是否真是目标从者，点错必须立刻 `delete_template(template_id=...)` 删除并重选。看到空白礼装槽且 COST 允许时，严禁凭旧笔记猜“无礼装槽”，必须至少点击一次核实。
  5a. On the support screen call `select_support` before using any filter or sort control. If the target is absent from the current list, call `refresh_support`. On first use, read the button from the screenshot and call `record_support_refresh_button` once. Never treat filter or sort as refresh.
  If the game opens a refresh confirmation dialog, record the affirmative button with `record_support_refresh_confirm_button` and call `confirm_support_refresh` before scanning again.
6. 安全回体、续关硬预算与残局评估解耦：
   - 遇到 `ap_refill` 一律调用 `refill_ap(...)`（严禁圣晶石）。
   - **灵脉石硬预算与残局撤退彻底解耦**：保留任务 `max_continues` 硬预算（不自动使用灵脉石），但**绝不因不依赖灵脉石就在残局不试先撤**！≤2–3 人残兵或打算菜单撤退前，**必须先调用 `evaluate_endgame(...)`**（并按需用 `estimate_np_damage`）逐项核查我方剩余 HP/NP、Mash 减伤/对肃正防御/无敌/毅力、御主技能、同从者三连与敌方下回合动作并实际尝试；仅当证明确无胜线或已达预算/时间上限时才可撤退。
   - 打完或撤退后均应调用 `learn_quest_guide(...)` 沉淀机制：干净通关填 `outcome="cleared"`；依赖续关严禁标 `verified=true`；撤退失败填 `outcome="retreat"` 与 `tried_endgame=true/false` 沉淀失败教训与陷阱。换人 `x` 时后排替补左移至 1 号位（如 `x11`）。
7. 单步操作、目标坚守与终报核验：每轮只调用 1 个游戏操作工具；`set_goal` 仅记录阶段下一步，**绝不能用“停在本关/下次再打”覆盖用户长期目标（如“推进主线直到 AP 用完”）**；写终报前核对本场实际编队、真实从者身份与程序实测回合数，未满足任务目标（如仍有充足 AP 且未通关、无硬 blocker）时不得擅自收工。**绝不得为了满足 AP<25 改刷种火/强化/宝物库等非主线关卡凑指标；当前主线关卡确实打不过时，如实报告 blocker（会被标 blocked），不要把非主线通关当作主线进度。**
"""


def _configure_game_env() -> None:
    """Same environment the old MCP wrapper used: MuMu adb, JDK, writable Java temp."""
    from .windows_desktop import _configure_paths
    _configure_paths()  # adds MuMu adb to PATH and discovers the current FGO_SERIAL
    jdk = PROJECT / ".gradle-home" / "jdks" / "jdk-21.0.13.1+2"
    if jdk.is_dir():
        os.environ.setdefault("JAVA_HOME", str(jdk))
        os.environ["PATH"] = str(jdk / "bin") + os.pathsep + os.environ.get("PATH", "")
    tmp = PROJECT / ".tmp"
    tmp.mkdir(exist_ok=True)
    os.environ["TEMP"] = str(tmp)
    os.environ["TMP"] = str(tmp)
    os.environ.setdefault("JAVA_TOOL_OPTIONS", f"-Djava.io.tmpdir={tmp}")


def _system_prompt() -> str:
    try:
        guide = (PROJECT / "CLAUDE.md").read_text(encoding="utf-8")
    except OSError:
        guide = ""
    return (
        "You are an autonomous FGO agent operating the Windows Android device through the "
        "provided fgo tools. Prefer built-in scripts whenever a verified script can run the "
        "fight; call at most ONE game-action tool per turn; read the screenshot/state before "
        "acting; and ground your final report strictly in the current fight's actual facts.\n\n"
        + guide
    )


def _endpoint(settings: dict) -> str:
    base = str(settings.get("base_url") or "").strip().rstrip("/")
    if not base:
        raise RuntimeError("尚未配置模型 API：请到桌面版「模型 API 设置」填写 API 地址与模型（或设置 FGO_LLM_BASE_URL/FGO_LLM_MODEL）。")
    if base.endswith("/chat/completions"):
        return base
    return base + "/chat/completions"


def _chat(settings: dict, messages: list, tools: list | None) -> dict:
    attempts.require_model()
    body: dict = {
        "model": settings.get("model", ""),
        "messages": messages,
        "stream": False,
    }
    if tools:
        body["tools"] = tools
        body["tool_choice"] = "auto"
    if not str(settings.get("model") or "").strip():
        raise RuntimeError("尚未配置模型名称：请到桌面版「模型 API 设置」填写。")
    if settings.get("reasoning_effort"):
        body["reasoning_effort"] = settings["reasoning_effort"]
    data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if settings.get("api_key"):
        headers["Authorization"] = "Bearer " + str(settings["api_key"])
    req = urlrequest.Request(_endpoint(settings), data=data, headers=headers, method="POST")
    timeout = int(settings.get("timeout_seconds") or 300)
    last_error: Exception | None = None
    for attempt in range(3):
        try:
            with attempts.request(settings, "agent" if tools else "planner", attempt, len(data)) as meter:
                with urlrequest.urlopen(req, timeout=timeout) as resp:
                    raw = resp.read()
                try:
                    result = json.loads(raw)
                except json.JSONDecodeError as exc:
                    raise RuntimeError("LLM API 返回的不是 JSON") from exc
                if not isinstance(result, dict):
                    raise RuntimeError("LLM API 返回格式错误")
                meter.update(usage=result.get("usage"), ok=not result.get("error"))
            break
        except urlerror.HTTPError as exc:
            detail = ""
            try:
                detail = exc.read().decode("utf-8", "replace")[:1000]
            except Exception:
                pass
            last_error = RuntimeError(f"LLM API HTTP {exc.code}：{detail}")
            if exc.code in (408, 429, 500, 502, 503, 504) and attempt < 2:
                time.sleep(3 * (attempt + 1))
                continue
            raise last_error from exc
        except (urlerror.URLError, TimeoutError, OSError) as exc:
            last_error = RuntimeError(f"LLM API 请求失败：{exc}")
            if attempt < 2:
                time.sleep(3 * (attempt + 1))
                continue
            raise last_error from exc
    else:
        raise last_error or RuntimeError("LLM API 请求失败")
    if result.get("error"):
        err = result["error"]
        raise RuntimeError(f"LLM API 返回错误：{err.get('message') if isinstance(err, dict) else err}")
    return result


def _assistant_text(message: dict) -> str:
    content = message.get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for part in content:
            if isinstance(part, dict) and part.get("type") in ("text", "output_text"):
                parts.append(str(part.get("text") or ""))
        return "\n".join(parts)
    return ""


def _mcp_parts(result) -> tuple[str, list[str]]:
    """Return (joined text, list of image data URL base64)."""
    texts: list[str] = []
    images: list[str] = []
    for block in getattr(result, "content", None) or []:
        item = block.model_dump() if hasattr(block, "model_dump") else {}
        kind = item.get("type")
        if kind == "text":
            texts.append(str(item.get("text") or ""))
        elif kind == "image":
            mime = item.get("mimeType") or item.get("mime_type") or "image/jpeg"
            data = item.get("data") or ""
            if data:
                images.append(f"data:{mime};base64,{data}")
    return "\n".join(texts), images


def _settlement_from_tool(name: str, args: dict, text: str) -> int:
    """Number of confirmed quest-clear settlements in a successful tool result."""
    try:
        if name == "farm_battle":
            return max(0, int(json.loads(text).get("runs") or 0))
        if name == "execute_enemy_script":
            ex = json.loads(text).get("enemy_script_execution") or {}
            return max(0, int(ex.get("runs") or 0)) if ex.get("success") else 0
        if name == "execute_turn_script":
            ex = json.loads(text).get("turn_script_execution") or {}
            return 1 if ex.get("success") else 0
    except (json.JSONDecodeError, TypeError, ValueError, AttributeError):
        return 0
    return 0


def _detect_settlement(
    name: str,
    args: dict,
    text: str,
    result_state,
    *,
    in_battle_session: bool,
    battle_saw_withdraw: bool,
    battle_saw_result: bool,
    manual_actions: int,
    battle_settled_in_epoch: bool,
    battle_saw_menu_retreat: bool = False,
) -> int:
    """Determine confirmed clear count for a successful tool call.

    P0-1 invariant: returning to ``menu`` / ``ap_refill`` requires positive settlement
    proof (``new_screen == "repeat"``, ``battle_saw_result``, ``saw_result_now``, or an
    explicit reward/result screen). Having ``manual_actions > 0`` alone NEVER proves a
    clear — in-battle menu retreats (战斗菜单 -> 撤退 -> 决定 -> 关闭 -> menu) have
    ``manual_actions > 0``, ``battle_saw_withdraw=False``, and ``saw_result=False``.
    """
    _ = manual_actions  # kept in signature for backwards compatibility; never implies a clear
    clear_count = _settlement_from_tool(name, args, text)
    new_screen = result_state.get("screen") if isinstance(result_state, dict) else None
    saw_result_now = bool(isinstance(result_state, dict) and result_state.get("saw_result"))
    has_battle_state = bool(isinstance(result_state, dict) and result_state.get("battle"))
    positive_settlement = (
        new_screen == "repeat"
        or battle_saw_result
        or saw_result_now
        or new_screen in ("result", "bond", "exp", "drop")
    )

    if (
        not clear_count
        and in_battle_session
        and not battle_saw_withdraw
        and not battle_saw_menu_retreat
        and name in ("play_cards", "advance", "tap", "look")
        and new_screen in ("menu", "repeat", "ap_refill")
        and not has_battle_state
        and positive_settlement
    ):
        clear_count = 1

    return 0 if battle_settled_in_epoch else clear_count


def _drop_old_screenshots(messages: list) -> int:
    """Keep only the newest screenshot message in the model context."""
    dropped = 0
    for message in messages:
        content = message.get("content")
        if isinstance(content, list) and any(
                isinstance(part, dict) and part.get("type") == "image_url" for part in content):
            message["content"] = ("(An earlier screenshot was omitted from model context to save "
                                  "tokens; any index copy remains on disk. Call look() if you need "
                                  "a fresh screenshot.)")
            dropped += 1
    return dropped


def _new_fight_facts(epoch: int) -> dict:
    return {
        "epoch": epoch,
        "quest_id": None,
        "quest_name": "",
        "party": [], "party_source": "unknown",
        "max_field_servants": 0,
        "max_wave": 0,
        "max_turn_in_wave": 0,
        "wave_max_turns": {},
        "observed_total_turns": 0,
        "continues": 0,
        "checked_ce": False,
        "scripts_used": [],
        "used_spells": False,
        "clears": 0,
    }


def _clean_party_names(party: list | None) -> list[str]:
    out: list[str] = []
    for raw in party or []:
        s = str(raw or "").strip()
        if not s:
            continue
        clean = s.split("+", 1)[0].strip()
        for prefix in ("support:", "assist:", "助战:", "助战：", "好友:"):
            if clean.lower().startswith(prefix):
                clean = clean[len(prefix):].strip()
        if clean:
            out.append(clean)
    return out


def _update_fight_facts(fight: dict, name: str, args: dict, result_state, text: str) -> None:
    if name in ("prepare_battle", "register_party", "select_quest_script"):
        if args.get("quest_id") is not None:
            fight["quest_id"] = args["quest_id"]
        if args.get("quest_name"):
            fight["quest_name"] = str(args["quest_name"])[:200]
        if name == "register_party" and isinstance(result_state, dict) and result_state.get("ok"):
            if args.get("ces") is not None:
                fight["checked_ce"] = True
            fight["party"] = _clean_party_names(result_state.get("party") or args.get("party"))[:6]
            fight["party_source"] = "register_party" if fight["party"] else "unknown"
    elif name in ("select_ce", "list_ces", "list_ce_index", "record_ce_template"):
        fight["checked_ce"] = True
    elif name == "act":
        cmd = str(args.get("command") or "")
        if "o" in cmd.lower():
            fight["used_spells"] = True
    elif name in ("farm_battle", "execute_enemy_script", "execute_turn_script"):
        label = args.get("script_id") or args.get("skill_command") or name
        if label not in fight["scripts_used"]:
            fight["scripts_used"].append(str(label))

    if isinstance(result_state, dict) and isinstance(result_state.get("battle"), dict):
        b = result_state["battle"]
        servants = b.get("servants")
        if isinstance(servants, dict):
            fight["max_field_servants"] = max(fight["max_field_servants"], len(servants))
        try:
            w = int(b.get("wave") or 0)
            t = int(b.get("turn_in_wave") or 0)
            fight["max_wave"] = max(fight["max_wave"], w)
            fight["max_turn_in_wave"] = max(fight["max_turn_in_wave"], t)
            if w > 0 and t > 0:
                wm = fight.setdefault("wave_max_turns", {})
                wm[str(w)] = max(int(wm.get(str(w), 0)), t)
                fight["observed_total_turns"] = sum(int(v) for v in wm.values())
        except (TypeError, ValueError):
            pass


_SIDE_QUEST_NAME_RE = re.compile(
    r"种火|種火|修炼场|修練場|宝物库|宝物庫|强化任务|強化クエスト|强化本|幕间|幕間|"
    r"每日任务|每日任務|曜日|QP|经验值|経験値|羁绊|絆|フリークエスト|free\s*quest",
    re.IGNORECASE,
)


def _looks_like_side_quest_name(name: str) -> bool:
    """Obvious AP-sink/grind quests that are NOT main-story progression."""
    return bool(_SIDE_QUEST_NAME_RE.search(str(name or "")))


_SIX_SERVANT_CLAIM_RE = re.compile(
    r"(?:我方|本场|当前|这次|这局|队伍|全队|满编|总计|共)\s*(?:6|六)\s*(?:名|位|人|个)(?:从者|英灵|成员|队|编队)?"
    r"|(?:6|六)\s*(?:名|位|人|个)\s*(?:从者|英灵|成员|人队|人编队|编队)"
    r"|\b3\s*\+\s*3\b|our\s+6\s+servants|\b6[-\s]?member\b",
    re.IGNORECASE,
)

_CLEAR_TURN_CLAIM_RE = re.compile(
    r"(?<!\d)(\d{1,3})(?!\d)\s*(?:回合|T\b)\s*(?:通关|击败|击破|清场|结束|打完|完成|胜出|取胜|拿下)"
    r"|(?:已通关|通关|CLEARED|实战流程|总回合|共耗时|总计|历时)[^\n]{0,40}?(?<!\d)(?<!第)(?<!剩余)(?<!T)(\d{1,3})(?!\d)\s*回合",
    re.IGNORECASE,
)

_NO_CE_SLOT_CLAIM_RE = re.compile(
    r"(?:无礼装槽|没有礼装槽|没有礼装格|无礼装格|礼装槽锁定|禁止礼装|禁用礼装|不可装备礼装|无法装礼装)",
    re.IGNORECASE,
)

_NO_CONTINUE_ALL_CLAIM_RE = re.compile(
    r"(?:全程|全部|均|所有战斗)[^\n]{0,10}(?:无续关|未用灵脉石|未使用灵脉石|无道具通关)",
    re.IGNORECASE,
)


def _extract_claimed_clear_turns(text: str) -> list[int]:
    out: list[int] = []
    for m in _CLEAR_TURN_CLAIM_RE.finditer(str(text or "")):
        raw = m.group(1) or m.group(2)
        if not raw:
            continue
        try:
            n = int(raw)
        except ValueError:
            continue
        if 1 <= n <= 200 and n not in out:
            out.append(n)
    return out


def _audit_quest_guide_args(args: dict, ledger: dict) -> tuple[dict, list[str]]:
    """Cross-check LLM-provided learn_quest_guide args against objective run_ledger facts.

    Returns (patched_args, fact_warnings). Prevents unverified guesses (hallucinated turn counts,
    unverified "no CE slot" claims, or leyline-stone continues marked verified=True) from
    polluting quest_guides.json.
    """
    patched = dict(args)
    ref = ledger.get("last_active_fight") or ledger.get("current_fight") or {}
    warnings: list[str] = list(patched.get("fact_warnings") or [])

    continues = int(ref.get("continues") or 0)
    used_spells = bool(ref.get("used_spells"))
    if continues > 0:
        patched["used_continue"] = True
        patched["verified"] = False
        warnings.append(f"程序观测本场发生 {continues} 次全灭续关（withdraw→battle），已强制设为 verified=false")
    if used_spells:
        patched["used_spells"] = True
        patched["verified"] = False
        warnings.append("程序观测本场使用了令咒，已强制设为 verified=false")

    observed_turns = int(ref.get("observed_total_turns") or ref.get("max_turn_in_wave") or 0)
    if observed_turns > 0:
        claimed = _extract_claimed_clear_turns(str(patched.get("turn_notes") or ""))
        bad_claims = [c for c in claimed if abs(c - observed_turns) >= 3]
        if bad_claims:
            patched["verified"] = False
            warnings.append(
                f"turn_notes 声称 {bad_claims} 回合通关，但程序实际观测本场总回合为 {observed_turns} 回合"
            )

    if not ref.get("checked_ce"):
        blob = " ".join(
            [str(patched.get("turn_notes") or "")]
            + [str(x) for x in (patched.get("gimmicks") or [])]
            + [str(x) for x in (patched.get("party_plan") or [])]
        )
        if _NO_CE_SLOT_CLAIM_RE.search(blob):
            patched["verified"] = False
            warnings.append("攻略声称无礼装槽/禁礼装，但本场未调用 list_ces/select_ce 核实，已降级为 unverified")

    id_blob = "\n".join(
        [str(patched.get("turn_notes") or "")]
        + [str(x) for x in (patched.get("gimmicks") or [])]
        + [str(x) for x in (patched.get("counters") or [])]
        + [str(x) for x in (patched.get("party_plan") or [])]
    )
    id_conflicts = fact_check.check_identity_conflicts(id_blob)
    if id_conflicts:
        patched["verified"] = False
        warnings.extend(id_conflicts)

    if warnings:
        # Deduplicate preserving order
        seen: set[str] = set()
        deduped = []
        for w in warnings:
            if w not in seen:
                seen.add(w)
                deduped.append(w)
        patched["fact_warnings"] = deduped
    return patched, list(patched.get("fact_warnings") or [])


def _resolve_continue_budget(task: dict) -> tuple[int, int]:
    """Return (task_max_continues, per_fight_max_continues).

    Default policy: at most 1 continue per task and at most 1 per fight (never let the agent
    chain multiple leyline stones on a bad party). Override with task['max_continues'] or
    FGO_MAX_CONTINUES (e.g. 0 for strict zero-continue runs).
    """
    raw = task.get("max_continues")
    if raw is None:
        env_raw = os.environ.get("FGO_MAX_CONTINUES", "").strip()
        try:
            task_max = max(0, int(env_raw)) if env_raw else 1
        except ValueError:
            task_max = 1
    else:
        try:
            task_max = max(0, int(raw))
        except (TypeError, ValueError):
            task_max = 1
    per_fight_max = min(task_max, 1)
    return task_max, per_fight_max


_WITHDRAW_RETREAT_SCREENS = frozenset({"menu", "support", "repeat", "ap_refill"})
_MENU_RETREAT_SCREENS = frozenset({"menu", "support", "ap_refill"})


def _is_retreat_after_withdraw(new_screen: str | None, in_battle_session: bool,
                              battle_saw_withdraw: bool) -> bool:
    """A definite out-of-battle screen after ``withdraw`` means the run retreated (撤退).

    A real continue also passes through unknown/loading, so only these definite
    out-of-battle screens clear the pending-withdraw marker. Without this, the next fresh
    battle after a retreat is wrongly counted as a continue (and consumes the hard budget).
    """
    return bool(battle_saw_withdraw and in_battle_session
                and new_screen in _WITHDRAW_RETREAT_SCREENS)


def _is_menu_retreat_from_battle(
    new_screen: str | None,
    result_state,
    *,
    in_battle_session: bool,
    battle_saw_withdraw: bool,
    battle_saw_result: bool,
    clear_count: int = 0,
) -> bool:
    """Detect an in-battle menu retreat (战斗菜单 -> 撤退 -> 决定 -> close_dialog -> menu)
    or any non-settlement exit from an active battle back to menu/support/ap_refill.

    Because ``saw_result`` is False and ``clear_count == 0``, this must clean up battle state,
    invalidate ``_active_party``, and reset ``battle_trace`` WITHOUT incrementing
    ``total_clears``, WITHOUT resetting ``budget_used``, and WITHOUT emitting a candidate.
    """
    if clear_count > 0 or not in_battle_session or battle_saw_withdraw:
        return False
    if new_screen not in _MENU_RETREAT_SCREENS:
        return False
    saw_result_now = bool(isinstance(result_state, dict) and result_state.get("saw_result"))
    has_battle = bool(isinstance(result_state, dict) and result_state.get("battle"))
    if battle_saw_result or saw_result_now or has_battle:
        return False
    return True


_GOAL_SPEND_AP_RE = re.compile(
    r"直到\s*AP\s*(?:用完|耗尽|清零|清完|见底|打完|不够)"
    r"|AP\s*(?:全部|都)?\s*(?:用完|耗尽|清零|清完|见底|打光|花光)"
    r"|(?:清空|清零|清|花完|刷完|用完|耗完|消耗完)\s*AP"
    r"|消耗\s*(?:全部|所有)\s*AP"
    r"|消耗\s*AP\s*(?:直到|到)?\s*(?:用完|耗尽|清零|清完|见底|不够)"
    r"|spend\s+all\s+ap|until\s+ap\s+(?:is\s+)?(?:empty|out|depleted|exhausted)",
    re.IGNORECASE,
)
_GOAL_ONE_SHOT_RE = re.compile(
    r"仅此一次|仅一次|只此一次|只一次|仅限一次|只限一次|仅限1次|只限1次"
    r"|只打一场|只打1场|仅打一场|只打这一场|仅打这一场|单场"
    r"|一次入场|入场\s*(?:仅|只)?\s*1?\s*次|仅入场一次|只入场一次|仅入场1次|只入场1次"
    r"|只挑战一次|仅挑战一次|只尝试一次|仅尝试一次"
    r"|(?:只能|仅能|最多)(?:实际)?(?:入场|尝试|挑战|打|刷)[^。\n]{0,8}?(?:1|一)\s*次"
    r"|不得再战|不可再战|不再再战|禁止再战|不得再次挑战|不得再次战斗"
    r"|不得连续出击|禁止连续出击|不可连续出击|绝不(?:点|再)?连续出击|不点连续出击|不再连续出击|不连续出击"
    r"|成功后(?:立即|立刻|马上)停止|通关后(?:立即|立刻|马上)停止|完成后(?:立即|立刻|马上)停止"
    r"|打完(?:后)?(?:立即|立刻|马上)?停止|只打一次|仅打一次|只刷一场|仅刷一场|只刷一次|仅刷一次"
    r"|(?:只|仅)(?:打|刷|挑战|尝试|入场|进场)(?:这)?(?:一|1)\s*(?:场|次)"
    r"|one[- ]shot|single[- ]run|only\s+one\s+(?:run|attempt|try|battle)"
    r"|stop\s+(?:immediately\s+)?after\s+(?:one|this)\s+(?:run|clear|battle|attempt)",
    re.IGNORECASE,
)
_GOAL_ADVANCE_STORY_RE = re.compile(
    r"推(?:进)?(?:终章|主线|剧情|关卡)|打(?:通|完)(?:终章|主线)|advance\s+story|clear\s+(?:story|main)",
    re.IGNORECASE,
)
_GOAL_RUNS_RE = re.compile(r"(?<!\d)(\d{1,3})\s*(?:把|次|遍|轮)\s*(?:周回|刷本|通关|战斗)")
_GOAL_AP_THRESHOLD_RE = re.compile(r"AP\s*<\s*(\d{1,3})", re.IGNORECASE)
_REPORTED_AP_RATIO_RE = re.compile(
    r"(?:当前|剩余|目前|还有)?\s*AP\s*[:=：为]?\s*(\d{1,4})\s*/\s*(\d{1,4})",
    re.IGNORECASE,
)
_REPORTED_AP_SINGLE_RE = re.compile(
    r"(?:当前|剩余|目前|还有)\s*AP\s*[:=：为]?\s*(\d{1,4})(?!\s*/)",
    re.IGNORECASE,
)
_AP_EXHAUSTED_RE = re.compile(
    r"AP\s*不足|体力不足|行动力不足|AP\s*已(?:用完|耗尽|清零|见底)|已达苹果上限"
    r"|apple\s+budget\s+reached|out\s+of\s+ap|no\s+ap\s+left|无可用副本|关卡尚未开放",
    re.IGNORECASE,
)
_INFRA_BLOCKER_RE = re.compile(
    r"游戏维护|维护中|网络断开|无法连接服务器|ADB\s*断|模拟器(?:未启动|崩溃|无响应)"
    r"|账号未登录|队列已停止|用户要求停止|用户取消|需要用户手动处理|无可用副本|关卡尚未开放|暂无主线",
    re.IGNORECASE,
)
_UNFINISHED_SELF_REPORT_RE = re.compile(
    r"仍未通关|尚未通关|未通关|未推进|0\s*/\s*\d+|停在本关|暂(?:时)?停手"
    r"|下次再(?:打|挑战|来)|未消耗|没花掉|撤退失败|放弃挑战",
    re.IGNORECASE,
)
_DEFER_SUBGOAL_RE = re.compile(
    r"停在本关|暂停推进|下次再(?:打|挑战|来)|放弃本关|不再尝试|等令咒恢复后再",
    re.IGNORECASE,
)


_GOAL_CONTRACT_OVERRIDE_KEYS = (
    "stop_when", "min_clears", "min_clears_expected", "max_attempts",
    "primary_goal", "spend_ap_until_empty", "advance_story",
    "forbid_ap_burn_detour", "min_ap_threshold", "one_shot", "single_run",
)


def _goal_bool(value):
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and value in (0, 1):
        return bool(value)
    if isinstance(value, str):
        text = value.strip().lower()
        if text in {"1", "true", "yes", "y", "on", "是"}:
            return True
        if text in {"0", "false", "no", "n", "off", "否"}:
            return False
    return None


def _goal_contract_overrides(task: dict) -> dict:
    """Explicit contract fields from payload/params (top-level or nested)."""
    out: dict = {}
    for holder in (task.get("params"), task.get("payload")):
        if not isinstance(holder, dict):
            continue
        for nested_key in ("goal_contract", "contract", "contract_overrides",
                           "goal_overrides", "overrides"):
            nested = holder.get(nested_key)
            if isinstance(nested, dict):
                out.update({k: v for k, v in nested.items() if k in _GOAL_CONTRACT_OVERRIDE_KEYS})
        out.update({k: holder[k] for k in _GOAL_CONTRACT_OVERRIDE_KEYS if k in holder})
    return out


def _extract_task_goal_contract(task: dict) -> dict:
    """Parse structured goal & stop conditions from a queued task (P0-2).

    Explicit one-shot wording (仅此一次/只打一场/单场/...) wins over generic
    AP-burn wording: a price tag such as 消耗AP20 is not a goal to empty AP.
    Explicit contract fields in payload/params override the derived values.
    """
    params = {}
    if isinstance(task.get("params"), dict):
        params.update(task["params"])
    if isinstance(task.get("payload"), dict):
        params.update(task["payload"])
    text = "\n".join([
        str(task.get("title") or ""),
        str(params.get("text") or ""),
        str(params.get("goal") or ""),
        str(task.get("kind") or ""),
    ])
    kind = str(task.get("kind") or "").lower()
    overrides = _goal_contract_overrides(task)
    explicit_one_shot = _goal_bool(overrides.get("one_shot", overrides.get("single_run")))
    one_shot = explicit_one_shot if explicit_one_shot is not None else bool(_GOAL_ONE_SHOT_RE.search(text))
    spend_ap = bool(_GOAL_SPEND_AP_RE.search(text)) and not one_shot
    advance_story = bool(kind == "story" or _GOAL_ADVANCE_STORY_RE.search(text))
    if one_shot:
        # Explicit one-shot wording takes priority: the contract is one verified
        # clear, not an AP-burn / story-progression loop.
        advance_story = False
    farm_runs_target: int | None = None
    if params.get("runs") is not None:
        try:
            farm_runs_target = max(1, int(params["runs"]))
        except (TypeError, ValueError):
            farm_runs_target = None
    if farm_runs_target is None:
        m_runs = _GOAL_RUNS_RE.search(text)
        if m_runs:
            try:
                farm_runs_target = max(1, int(m_runs.group(1)))
            except ValueError:
                farm_runs_target = None
    min_ap_threshold = 25
    m_ap = _GOAL_AP_THRESHOLD_RE.search(text)
    if m_ap:
        try:
            min_ap_threshold = max(1, int(m_ap.group(1)))
        except ValueError:
            min_ap_threshold = 25
    if one_shot:
        min_clears = 1
    else:
        min_clears = farm_runs_target if farm_runs_target is not None else (
            1 if (spend_ap or advance_story or kind == "farm") else 0
        )
    if advance_story:
        stop_when = (
            f"推进主线（需有可归属主线的通关/进度证据）；AP<{min_ap_threshold} 仅是尝试预算，"
            "不是完成条件；禁止用种火/强化/宝物库等非主线关卡凑 AP；"
            "当前主线确实卡关→blocked / 用户停止"
        )
    elif one_shot:
        stop_when = "完成1次核验通关或明确 hard blocker"
    elif spend_ap:
        stop_when = f"AP<{min_ap_threshold}（或确认无可用副本/苹果预算耗尽）/用户停止/明确硬 blocker"
    elif min_clears > 0:
        stop_when = f"完成至少 {min_clears} 次核验通关或遇到明确硬 blocker"
    else:
        stop_when = "完成用户请求或明确说明 blocker"
    contract = {
        "kind": kind,
        "raw_goal": (str(task.get("title") or params.get("text") or "").strip())[:200],
        "primary_goal": "advance_story" if advance_story else ("spend_ap" if spend_ap else "generic"),
        "spend_ap_until_empty": spend_ap,
        "advance_story": advance_story,
        "forbid_ap_burn_detour": advance_story,
        "min_clears_expected": min_clears,
        "min_ap_threshold": min_ap_threshold,
        "stop_when": stop_when,
        "one_shot": one_shot,
        "max_attempts": None,
    }
    # Explicit payload/params overrides always win over derived values.
    for key in ("spend_ap_until_empty", "advance_story", "forbid_ap_burn_detour"):
        if key in overrides:
            value = _goal_bool(overrides[key])
            if value is not None:
                contract[key] = value
    for key in ("min_ap_threshold", "max_attempts"):
        if key in overrides:
            try:
                contract[key] = max(1, int(overrides[key]))
            except (TypeError, ValueError):
                pass
    for key in ("min_clears", "min_clears_expected"):
        if key in overrides:
            try:
                contract["min_clears_expected"] = max(0, int(overrides[key]))
                break
            except (TypeError, ValueError):
                pass
    if isinstance(overrides.get("stop_when"), str) and overrides["stop_when"].strip():
        contract["stop_when"] = overrides["stop_when"].strip()
        if "spend_ap_until_empty" not in overrides:
            # An explicit stop condition that does not ask to empty AP replaces
            # the derived AP-burn acceptance criterion.
            contract["spend_ap_until_empty"] = bool(
                _GOAL_SPEND_AP_RE.search(contract["stop_when"])
                or _GOAL_AP_THRESHOLD_RE.search(contract["stop_when"])
            )
    if isinstance(overrides.get("primary_goal"), str) and overrides["primary_goal"].strip():
        contract["primary_goal"] = overrides["primary_goal"].strip()
    else:
        contract["primary_goal"] = (
            "advance_story" if contract["advance_story"]
            else ("spend_ap" if contract["spend_ap_until_empty"] else "generic")
        )
    if "forbid_ap_burn_detour" not in overrides:
        contract["forbid_ap_burn_detour"] = contract["advance_story"]
    return contract


def _parse_reported_ap(text: str) -> tuple[int, int | None] | None:
    """Extract (current_ap, max_ap) from model final report if present."""
    raw = str(text or "")
    matches_ratio = list(_REPORTED_AP_RATIO_RE.finditer(raw))
    if matches_ratio:
        m = matches_ratio[-1]
        try:
            return int(m.group(1)), int(m.group(2))
        except ValueError:
            pass
    matches_single = list(_REPORTED_AP_SINGLE_RE.finditer(raw))
    if matches_single:
        m = matches_single[-1]
        try:
            return int(m.group(1)), None
        except ValueError:
            pass
    return None


def _evaluate_goal_completion(
    final_text: str,
    task: dict,
    ledger: dict,
    *,
    last_screen: str | None = None,
    blocked_subgoal_seen: bool = False,
) -> dict:
    """Deterministic P0-2 goal-completion verifier for final report exit.

    A story task needs verifiable story clears (AP<25 is only its attempt budget).
    A pure spend-AP task needs AP exhaustion; a one-shot task needs one verified
    clear and never accepts AP exhaustion as a substitute. Missing evidence or
    side-quest AP burning can never turn an unfinished goal into ``done``.
    """
    # Re-derive from the current task text so one-shot / cost wording and
    # explicit payload overrides apply even when an older run_ledger carries a
    # stale goal_contract (e.g. T-020's spend_ap contract).
    contract = _extract_task_goal_contract(task)
    if not (task.get("title") or task.get("kind") or task.get("params") or task.get("payload")):
        contract = ledger.get("goal_contract") or contract
    total_clears = int(ledger.get("total_clears") or 0)
    total_retreats = int(ledger.get("total_retreats") or 0)
    story_clears = int(ledger.get("story_clears") or 0)
    side_clears = int(ledger.get("side_clears") or 0)
    unclassified_clears = int(ledger.get("unclassified_clears") or 0)
    apples_used = int(ledger.get("apples_used") or 0)
    apple_limit = task.get("apples")

    ap_pair = _parse_reported_ap(final_text)
    reported_ap = ap_pair[0] if ap_pair else None
    threshold = int(contract.get("min_ap_threshold") or 25)
    ap_exhausted_signal = bool(
        _AP_EXHAUSTED_RE.search(final_text)
        or (last_screen == "ap_refill" and (apple_limit is not None and apples_used >= int(apple_limit)))
        or (reported_ap is not None and reported_ap < threshold)
    )
    has_infra_blocker = bool(_INFRA_BLOCKER_RE.search(final_text))
    self_admits_unfinished = bool(_UNFINISHED_SELF_REPORT_RE.search(final_text))

    reasons: list[str] = []
    # An advance-story task treats AP<25 as an attempt budget, not a completion
    # condition: real story clears decide it. Only a pure spend-AP task is
    # required to show AP exhaustion here.
    if contract.get("spend_ap_until_empty") and not contract.get("advance_story"):
        if reported_ap is not None and reported_ap >= threshold:
            reasons.append(
                f"任务要求消耗 AP 直到用完（阈值 <{threshold}），但当前仍剩余 AP {reported_ap}"
            )
        elif not ap_exhausted_signal:
            reasons.append(
                f"任务要求消耗 AP 直到用完（阈值 <{threshold}），但终报未提供 AP 数值或明确的"
                " AP 耗尽/回体上限证据，无法确认该目标已完成（即使已有通关也不能通过）"
            )

    min_clears = int(contract.get("min_clears_expected") or 0)
    if contract.get("advance_story"):
        if story_clears < max(1, min_clears):
            ap_note = f"当前仍剩余 AP {reported_ap}；" if reported_ap is not None else ""
            reasons.append(
                f"任务要求推进主线，但程序未记录到可归属主线的通关"
                f"（story_clears={story_clears}，总通关 {total_clears}，"
                f"非主线 clear {side_clears}，未归类 clear {unclassified_clears}）。"
                f"总通关数或种火通关不能替代主线进度；{ap_note}AP<{threshold} 仅是尝试预算，"
                "不是完成条件，AP 耗尽也不能替代主线通关。"
            )
        if side_clears or unclassified_clears:
            reasons.append(
                f"检测到非主线通关 {side_clears} 次、未归类通关 {unclassified_clears} 次："
                f"AP<{threshold} 不能由种火/强化等非主线消耗达成，也不能替代主线进度。"
                "若当前主线卡关，请停止并报告明确 blocker，不要改刷种火等本凑指标。"
            )
    elif min_clears > 0 and total_clears < min_clears:
        # A one-shot contract explicitly requires its verified clear; AP exhaustion
        # cannot substitute for it. Other minimum-clear goals keep the old leniency.
        if contract.get("one_shot") or not (
                ap_exhausted_signal and (reported_ap is None or reported_ap < threshold)):
            reasons.append(
                f"任务期望至少完成 {min_clears} 次核验通关，但当前实际通关 {total_clears} 次"
                + (f"（撤退 {total_retreats} 次）" if total_retreats else "")
            )

    if blocked_subgoal_seen and reasons:
        reasons.append("模型通过 set_goal 写入了「停在本关/下次再打」子目标，不能替代用户长期任务完成")

    if not reasons:
        return {
            "satisfied": True,
            "can_continue": False,
            "terminal_status": "done",
            "reasons": [],
            "reported_ap": reported_ap,
            "story_clears": story_clears,
            "side_clears": side_clears,
            "unclassified_clears": unclassified_clears,
            "contract": contract,
        }

    return {
        "satisfied": False,
        "can_continue": not has_infra_blocker,
        "terminal_status": "blocked",
        "reasons": reasons,
        "reported_ap": reported_ap,
        "story_clears": story_clears,
        "side_clears": side_clears,
        "unclassified_clears": unclassified_clears,
        "contract": contract,
    }


def _is_continue_tap_on_withdraw(x: int, y: int, screenshot_size: list[int] | tuple[int, int] | None = None) -> bool:
    """Detect taps aimed at continue buttons (leyline stone / command spell / SQ) or their
    right-side Confirm button on the FGO CN/JP withdraw/continue screen, while always allowing
    bottom Retreat ('撤退') and left-side Cancel ('取消')."""
    w, h = (int(screenshot_size[0]), int(screenshot_size[1])) if screenshot_size and len(screenshot_size) >= 2 else (1920, 1080)
    if w <= 0 or h <= 0:
        w, h = 1920, 1080
    nx, ny = float(x) / w, float(y) / h
    # Top row: leyline stone / command spell / Saint Quartz continue cards
    if 0.08 <= nx <= 0.92 and 0.32 <= ny <= 0.54:
        return True
    # Confirmation dialog right-side "决定 / Confirm" button (Cancel is on left nx < 0.48)
    if nx >= 0.54 and 0.54 <= ny <= 0.70:
        return True
    return False


def _validate_final_report(final_text: str, ledger: dict) -> list[str]:
    """Deterministic guard for Issue 2 (final-report context confusion & hallucinated facts).

    Checks the model's final report against observed ground-truth fight facts:
      1. Claims a 6-servant party when the latest active fight had 1..3 explicitly recorded members.
         (Never infers <=3 total party size from max_field_servants because FGO always displays
         at most 3 frontline field slots even for a real 6-servant party.)
      2. Mentions servant names that belonged exclusively to an earlier fight's party and
         never appeared in the latest active fight's party.
      3. Claims a clear turn count exceeding every observed fight's total turns by >= 3 turns
         (e.g. claiming 23 turns when actual observed fights were 15 and 18 turns).
      4. Claims "all fights had zero continues" when any observed fight recorded continues > 0.
    """
    issues: list[str] = []
    ref = ledger.get("last_active_fight") or ledger.get("current_fight") or {}
    party = list(ref.get("party") or [])
    party_count = len(party)

    if 0 < party_count <= 3 and _SIX_SERVANT_CLAIM_RE.search(final_text):
        issues.append(
            f"终报声称有 6 名从者，但本场实际记录编队仅 {party_count} 人：{party}"
        )

    if party:
        cur_lower = {p.casefold() for p in party}
        stale_hits = []
        for old_name in ledger.get("previous_party_names") or []:
            if len(old_name) < 2:
                continue
            if old_name.casefold() in cur_lower:
                continue
            if old_name.casefold() in final_text.casefold():
                stale_hits.append(old_name)
        if stale_hits:
            issues.append(
                f"终报提及了上一场旧队伍的从者 {stale_hits}，但本场实际队伍为 {party}"
            )

    fights: list[dict] = list(ledger.get("completed_fights") or [])
    cur = ledger.get("current_fight")
    if isinstance(cur, dict) and (cur.get("observed_total_turns") or cur.get("max_turn_in_wave")):
        fights.append(cur)
    if not fights and isinstance(ref, dict) and (ref.get("observed_total_turns") or ref.get("max_turn_in_wave")):
        fights.append(ref)

    observed_list = [
        int(f.get("observed_total_turns") or f.get("max_turn_in_wave") or 0)
        for f in fights
        if int(f.get("observed_total_turns") or f.get("max_turn_in_wave") or 0) > 0
    ]
    if observed_list:
        max_obs = max(observed_list)
        claimed = _extract_claimed_clear_turns(final_text)
        overclaimed = [c for c in claimed if c >= max_obs + 3]
        if overclaimed:
            issues.append(
                f"终报声称 {overclaimed} 回合通关，但程序实际观测各场总回合为 {observed_list}（最高 {max_obs} 回合）"
            )

    total_continues = sum(int(f.get("continues") or 0) for f in fights)
    if total_continues > 0 and _NO_CONTINUE_ALL_CLAIM_RE.search(final_text):
        issues.append(
            f"终报声称全程无续关，但程序实际观测到 {total_continues} 次全灭续关（withdraw→battle）"
        )

    for ic in fact_check.check_identity_conflicts(final_text):
        issues.append(ic)
    return issues


def _format_verified_summary(ledger: dict, total_steps: int) -> str:
    ref = ledger.get("last_active_fight") or ledger.get("current_fight") or {}
    completed = list(ledger.get("completed_fights") or [])
    retreated = list(ledger.get("retreated_fights") or [])
    clean_clears = sum(int(f.get("clears") or 0) for f in completed if int(f.get("continues") or 0) == 0 and not f.get("used_spells"))
    continue_clears = sum(int(f.get("clears") or 0) for f in completed if int(f.get("continues") or 0) > 0 or f.get("used_spells"))
    total_continues = int(ledger.get("total_continues") or sum(int(f.get("continues") or 0) for f in completed))
    total_retreats = int(ledger.get("total_retreats") or len(retreated))
    max_continues = ledger.get("max_continues")
    cont_text = f"{total_continues}/{max_continues}" if max_continues is not None else str(total_continues)
    goal_status = ledger.get("goal_status")
    lines = [
        "【程序核验摘要】",
        (f"- 累计通关结算：{ledger.get('total_clears', 0)} 次"
         f"（干净通关 {clean_clears} 次 / 依赖续关或令咒 {continue_clears} 次）"
         f" | 撤退次数：{total_retreats} 次"
         f" | 累计步数：{total_steps} 步 | 使用苹果：{ledger.get('apples_used', 0)} 个 | 续关次数：{cont_text}"),
    ]
    if goal_status == "blocked":
        lines.append("- 任务目标状态：blocked（未满足用户任务停止条件，未标记为 done）")
    for idx, f in enumerate(completed, 1):
        obs_t = int(f.get("observed_total_turns") or f.get("max_turn_in_wave") or 0)
        obs_w = int(f.get("max_wave") or 0)
        cont = int(f.get("continues") or 0)
        parts = []
        if f.get("quest_id") is not None:
            parts.append(f"Quest {f['quest_id']}")
        if obs_t > 0:
            parts.append(f"实测 {obs_t} 回合（max_wave={obs_w or 1}）")
        if cont > 0:
            parts.append(f"全灭续关 {cont} 次（非干净通关）")
        if f.get("used_spells"):
            parts.append("使用令咒（非干净通关）")
        if f.get("party"):
            parts.append(f"登记编队 {len(f['party'])} 人")
        if parts:
            lines.append(f"- 已通关场次 #{idx}：" + " | ".join(parts))
    for idx, f in enumerate(retreated, 1):
        obs_t = int(f.get("observed_total_turns") or f.get("max_turn_in_wave") or 0)
        parts = [f"撤退（未通关，未计入 clears）"]
        if obs_t > 0:
            parts.append(f"撤退前观测 {obs_t} 回合")
        if f.get("party"):
            parts.append(f"登记编队 {len(f['party'])} 人")
        lines.append(f"- 撤退场次 #{idx}：" + " | ".join(parts))
    if not completed and not retreated:
        obs_t = int(ref.get("observed_total_turns") or ref.get("max_turn_in_wave") or 0)
        if obs_t > 0:
            lines.append(f"- 本场观测回合：最高 {obs_t} 回合（max_wave={ref.get('max_wave') or 1}）")
    if ref.get("quest_id") is not None:
        lines.append(f"- 最近场次 Quest ID：{ref['quest_id']}")
    if ref.get("party"):
        lines.append(f"- 本场核验编队（{len(ref['party'])} 人）：{', '.join(ref['party'])}")
    elif ref.get("max_field_servants"):
        lines.append(f"- 本场观测场上人数：最多 {ref['max_field_servants']} 人（未调用 register_party 登记完整名单）")
    if ref.get("scripts_used"):
        lines.append(f"- 使用内置脚本：{', '.join(ref['scripts_used'])}")
    if ref.get("continues"):
        lines.append(f"- 注意：最近场次发生 {ref['continues']} 次全灭续关")
    if ref.get("used_spells"):
        lines.append("- 注意：本场使用了令咒")
    return "\n".join(lines)


async def _run_task_async(task: dict, settings: dict, session_id: str) -> dict:
    from . import script_trace, server
    from . import windows_actions as wa

    # Always start a task with clean per-battle context (prevents stale _brief bleed).
    server.reset_battle_context(reset_bridge=False)

    goal_contract = _extract_task_goal_contract(task)
    prompt = tasks.prompt(task) + "\n\n" + WINDOWS_WORKFLOW_HINT
    if goal_contract["advance_story"]:
        prompt += "\n主线规划前已读取 index_chapters()，以下为历史记录，以实机画面为准。\n" + server.index_chapters()[:4000]
    wa.start_session(session_id, prompt)
    tools_raw = await server.mcp.list_tools()
    tools = [
        {
            "type": "function",
            "function": {
                "name": t.name,
                "description": t.description or "",
                "parameters": t.input_schema or {"type": "object", "properties": {}},
            },
        }
        for t in tools_raw
        if t.name not in _ADMIN_ONLY_TOOLS
    ]
    messages: list = [
        {"role": "system", "content": _system_prompt()},
        {"role": "user", "content": prompt},
    ]
    max_steps = int(settings.get("max_steps") or 40)
    apple_limit = task.get("apples")
    total_usage = 0
    consecutive_failures = 0
    total_failures = 0
    failure_counts: dict[str, int] = {}
    final = ""
    budget_used = 0
    total_steps = 0
    last_screen = None
    last_screenshot_size: list[int] | None = None
    in_battle_session = False
    battle_saw_withdraw = False
    battle_saw_result = False
    party_hint_sent_in_epoch = False
    enemy_lookup_miss = None
    pending_enemy_save = None
    clear_epoch = 0
    battle_settled_in_epoch = False
    report_retries = 0
    goal_retries = 0
    blocked_subgoal_seen = False
    terminal_status = "done"
    terminal_error: str | None = None
    task_max_continues, fight_max_continues = _resolve_continue_budget(task)
    battle_trace = script_trace.new_trace(
        start_step=0, clear_epoch=0, task_title=str(task.get("title") or "")
    )
    run_ledger: dict = {
        "total_clears": 0,
        "story_clears": 0,
        "side_clears": 0,
        "unclassified_clears": 0,
        "total_retreats": 0,
        "apples_used": 0,
        "total_continues": 0,
        "max_continues": task_max_continues,
        "goal_contract": goal_contract,
        "goal_status": "in_progress",
        "completed_fights": [],
        "retreated_fights": [],
        "previous_party_names": [],
        "current_fight": _new_fight_facts(0),
        "last_active_fight": None,
    }
    auto_candidates: list[dict] = []
    auto_extraction_errors: list[str] = []
    auto_notice: str | None = None

    while budget_used < max_steps:
        budget_used += 1
        total_steps += 1
        step = total_steps
        reply = _chat(settings, messages, tools)
        choices = reply.get("choices") or []
        if not choices:
            raise RuntimeError(f"LLM API 没有 choices：{str(reply)[:500]}")
        message = choices[0].get("message") or {}
        content = _assistant_text(message)
        reasoning = message.get("reasoning_content") or ""
        if isinstance(reasoning, list):
            reasoning = "\n".join(str(x.get("text") if isinstance(x, dict) else x) for x in reasoning)
        if reasoning and str(reasoning).strip():
            wa.append_event({"kind": "think", "text": str(reasoning)[:wa.MAX_TEXT]})
        if content.strip():
            wa.append_event({"kind": "say", "text": content[:wa.MAX_TEXT]})
        tool_calls = message.get("tool_calls") or []
        usage = reply.get("usage") or {}
        try:
            total_usage += int(usage.get("total_tokens") or 0)
        except (TypeError, ValueError):
            pass

        assistant: dict = {"role": "assistant", "content": content if content else None}
        if reasoning:
            assistant["reasoning_content"] = reasoning
        if tool_calls:
            assistant["tool_calls"] = tool_calls
        messages.append(assistant)

        if not tool_calls:
            candidate_final = content.strip()
            if not candidate_final:
                raise RuntimeError(f"LLM API 返回空回复（finish_reason={choices[0].get('finish_reason')}）")
            # Deterministic Issue 2 check before accepting the final report.
            violations = _validate_final_report(candidate_final, run_ledger)
            if violations and report_retries < 1:
                report_retries += 1
                ref = run_ledger.get("last_active_fight") or run_ledger.get("current_fight") or {}
                correction = (
                    "【系统终报核验拦截】检测到你的最终报告与本场程序记录的客观事实矛盾：\n- "
                    + "\n- ".join(violations)
                    + "\n本场权威核验事实："
                    + json.dumps(ref, ensure_ascii=False)
                    + "\n请严格依据本场事实重写简短终报，不要混入上一场或旧笔记中的从者名单与人数。"
                )
                wa.append_event({"kind": "say", "text": correction})
                messages.append({"role": "user", "content": correction})
                continue

            # Deterministic P0-2 goal-completion acceptance gate.
            goal_eval = _evaluate_goal_completion(
                candidate_final,
                task,
                run_ledger,
                last_screen=last_screen,
                blocked_subgoal_seen=blocked_subgoal_seen,
            )
            if not goal_eval["satisfied"]:
                if goal_eval["can_continue"] and goal_retries < 2 and budget_used < max_steps:
                    goal_retries += 1
                    push_msg = (
                        "【系统目标验收拒绝】任务尚未达成完成条件"
                        f"（stop_when={goal_contract['stop_when']}），不能结束并标记为 done：\n- "
                        + "\n- ".join(goal_eval["reasons"])
                        + f"\n当前步数预算：{budget_used}/{max_steps}（累计 {total_steps} 步）。"
                        "请立即继续执行下一次尝试（例如：先调用 lookup_quest_guide / lookup_web_guide "
                        "查日服攻略，用 servant_brief 与 register_party 核对色卡配合与职阶克制，重配队伍再战，"
                        "或在残局先调用 evaluate_endgame 并实际尝试防御/宝具手段）。"
                        "你不能用 set_goal('停在本关/下次再打') 覆盖用户的长期任务；"
                        "仅当达成目标或确有无法绕过的明确硬 blocker 时才允许结束（未达标会被标为 blocked）。"
                        + (
                            " 禁止为了满足 AP<25 改刷种火/强化/宝物库等非主线关卡；"
                            "若当前主线关卡确实打不过，请如实报告明确 blocker（任务会 blocked），"
                            "不要把非主线通关当作主线进度。"
                            if goal_contract.get("forbid_ap_burn_detour") else ""
                        )
                    )
                    wa.append_event({"kind": "say", "text": push_msg})
                    messages.append({"role": "user", "content": push_msg})
                    continue
                terminal_status = "blocked"
                run_ledger["goal_status"] = "blocked"
                terminal_error = "任务目标未完成（已标为 blocked）：" + "；".join(goal_eval["reasons"])
                wa.append_event({"kind": "say", "text": terminal_error})
            else:
                terminal_status = "done"
                run_ledger["goal_status"] = "done"
                terminal_error = None

            final = candidate_final
            break

        image_parts: list = []
        game_action_used_this_turn = False
        for tc in tool_calls:
            tc_id = tc.get("id") or f"call_{step}"
            fn = tc.get("function") or {}
            name = str(fn.get("name") or "")
            raw_args = fn.get("arguments") or "{}"
            try:
                args = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
                if not isinstance(args, dict):
                    args = {}
            except json.JSONDecodeError:
                args = {}
                wa.append_event({"kind": "result", "id": tc_id, "text": f"invalid JSON arguments: {raw_args}",
                                 "error": True})
                messages.append({"role": "tool", "tool_call_id": tc_id,
                                 "content": f"ERROR: arguments were not valid JSON: {raw_args}"})
                continue

            # Hard rule: execute at most ONE live game-action tool per LLM turn.
            if name in _GAME_ACTION_TOOLS:
                if game_action_used_this_turn:
                    skip_msg = (
                        f"SKIPPED {name}: call at most ONE game-action tool per turn; "
                        "read the fresh screenshot before deciding your next game action."
                    )
                    wa.append_event({"kind": "result", "id": tc_id, "text": skip_msg, "error": False})
                    messages.append({"role": "tool", "tool_call_id": tc_id, "content": skip_msg})
                    continue
                game_action_used_this_turn = True

            # Hard deterministic apple-budget guard.
            if name == "refill_ap" and apple_limit is not None:
                if run_ledger["apples_used"] >= int(apple_limit):
                    deny = (
                        f"ERROR: apple budget reached (used {run_ledger['apples_used']} / "
                        f"limit {int(apple_limit)}). Stop farming and write the final report; "
                        "do not spend more apples or Saint Quartz."
                    )
                    wa.append_event({"kind": "result", "id": tc_id, "text": deny, "error": True})
                    messages.append({"role": "tool", "tool_call_id": tc_id, "content": deny})
                    continue

            # Hard deterministic leyline-stone / command-spell continue budget guard on withdraw screen.
            if name == "tap" and last_screen == "withdraw":
                cur_fight_cont = int(run_ledger["current_fight"].get("continues") or 0)
                total_cont = int(run_ledger.get("total_continues") or 0)
                budget_exhausted = (total_cont >= task_max_continues) or (cur_fight_cont >= fight_max_continues)
                if budget_exhausted and _is_continue_tap_on_withdraw(
                    int(args.get("x") or 0), int(args.get("y") or 0), last_screenshot_size
                ):
                    deny = (
                        f"ERROR: continue budget reached (本场续关 {cur_fight_cont}/{fight_max_continues}, "
                        f"本任务累计 {total_cont}/{task_max_continues})。用户明确要求不得过度依赖灵脉石/令咒续关！"
                        "请点击画面下方「撤退」退出战斗，重新评估敌方职阶并组建克制编队，或在最终报告中说明卡关原因并停手。"
                    )
                    wa.append_event({"kind": "result", "id": tc_id, "text": deny, "error": True})
                    messages.append({"role": "tool", "tool_call_id": tc_id, "content": deny})
                    continue

            guide_audit_warnings: list[str] = []
            if name == "learn_quest_guide":
                args, guide_audit_warnings = _audit_quest_guide_args(args, run_ledger)

            wa.append_event({"kind": "call", "id": tc_id, "tool": name, "args": args})
            try:
                result = await server.mcp.call_tool(name, args)
                text, images = _mcp_parts(result)
                is_error = bool(getattr(result, "is_error", False))
            except Exception as exc:
                text = f"TOOL ERROR {type(exc).__name__}: {exc}"
                images, is_error = [], True
            if guide_audit_warnings and not is_error:
                warn_suffix = "\n【攻略核验提醒】" + "；".join(guide_audit_warnings)
                text = (text or "") + warn_suffix
            if name == "set_goal" and not is_error:
                goal_blob = " ".join(str(v or "") for v in args.values())
                if _DEFER_SUBGOAL_RE.search(goal_blob):
                    blocked_subgoal_seen = True
                    text = (text or "") + (
                        "\n【目标保护提醒】set_goal 仅用于阶段性备注，不能用「停在本关/下次再打」覆盖用户长期任务"
                        f"（{goal_contract['raw_goal'] or '当前任务'}）。未达成停止条件时交终报会被拒绝或标为 blocked。"
                    )
            wa.append_event({"kind": "result", "id": tc_id, "text": text[:wa.MAX_TEXT], "error": is_error})
            out = text[:MAX_TOOL_TEXT] or "(no text)"
            if is_error:
                out = "ERROR: " + out
            messages.append({"role": "tool", "tool_call_id": tc_id, "content": out})
            for url in images:
                image_parts.append({"type": "image_url", "image_url": {"url": url}})

            if is_error:
                consecutive_failures += 1
                total_failures += 1
                signature = (text or "")[:180].strip().lower()
                if name == "act" and _ACT_SCREEN_ERROR in signature:
                    signature = _ACT_SCREEN_ERROR
                    auto_notice = "战斗指令界面尚未就绪。请先 wait / look 确认进入指令界面，再核对技能状态后操作。"
                failure_counts[signature] = failure_counts.get(signature, 0) + 1
                if (consecutive_failures >= 5 or failure_counts[signature] >= 3
                        or total_failures >= 20):
                    reason = (text or "unknown tool error")[:300].replace("\n", " ")
                    note = (f"已熔断：连续 {consecutive_failures} 次工具失败，"
                            f"同一错误出现 {failure_counts[signature]} 次，累计失败 {total_failures} 次。"
                            "已停止重试，请检查模拟器/ADB连接后重新提交任务。")
                    wa.append_event({"kind": "say", "text": note + " 最后错误：" + reason})
                    raise RuntimeError(note + " 最后错误：" + reason)
                continue

            consecutive_failures = 0
            # A confirmed successful retry resolves this tool's previous transient
            # failures. Unrelated look/wait calls do not reset a stuck action.
            if name == "act":
                failure_counts.pop(_ACT_SCREEN_ERROR, None)
            if name == "refill_ap":
                run_ledger["apples_used"] += 1

            try:
                result_state = json.loads(text)
            except (json.JSONDecodeError, TypeError):
                result_state = None
            new_screen = result_state.get("screen") if isinstance(result_state, dict) else None
            if isinstance(result_state, dict) and isinstance(result_state.get("screenshot_size"), list):
                last_screenshot_size = result_state["screenshot_size"]

            withdraw_retreat = _is_retreat_after_withdraw(new_screen, in_battle_session, battle_saw_withdraw)

            if new_screen == "battle":
                if battle_saw_withdraw and in_battle_session:
                    run_ledger["current_fight"]["continues"] += 1
                    run_ledger["total_continues"] += 1
                battle_settled_in_epoch = False
                in_battle_session = True
                battle_saw_withdraw = False
                if not party_hint_sent_in_epoch and not run_ledger["current_fight"]["party"]:
                    party_hint_sent_in_epoch = True
                    party_tip = (
                        "【编队登记提示】当前进入战斗但尚未登记 1-6 号位从者名单（导致 open_cards 无法显示真实从者名）。"
                        "即使关卡没有 Atlas quest_id，也可立即调用 register_party(party=[...], enemy_classes=[...]) "
                        "登记本场队伍并核验职阶克制与色卡配合。"
                    )
                    auto_notice = (auto_notice + "\n" + party_tip) if auto_notice else party_tip
            elif new_screen == "cards" or name in ("act", "open_cards", "play_cards"):
                if battle_saw_withdraw and in_battle_session:
                    run_ledger["current_fight"]["continues"] += 1
                    run_ledger["total_continues"] += 1
                in_battle_session = True
                battle_saw_withdraw = False
            elif new_screen == "withdraw":
                battle_saw_withdraw = True
                cur_fc = int(run_ledger["current_fight"].get("continues") or 0)
                tot_c = int(run_ledger.get("total_continues") or 0)
                if tot_c >= task_max_continues or cur_fc >= fight_max_continues:
                    wipe_notice = (
                        f"【续关预算红线】已达续关上限（本场 {cur_fc}/{fight_max_continues}，本任务 {tot_c}/{task_max_continues}），"
                        "程序已锁定续关按钮区。请点击「撤退」退出战斗，记录失败教训后重新查攻略、核对色卡与克制再组建新队。"
                    )
                else:
                    wipe_notice = (
                        f"【全灭重评提醒】已触发全灭续关界面（当前已用续关 {tot_c}/{task_max_continues}）。"
                        "请结合剩余血量与胜算决策：仅当 Boss 仅剩最后残血、使用至多 1 颗灵脉石可稳妥收尾时才考虑续关；"
                        "若仍剩多条血或配队明显错配，请撤退并调用 learn_quest_guide(outcome='retreat') 记录教训后重配队伍。"
                    )
                auto_notice = (auto_notice + "\n" + wipe_notice) if auto_notice else wipe_notice
            if isinstance(result_state, dict) and result_state.get("saw_result"):
                battle_saw_result = True

            _update_fight_facts(run_ledger["current_fight"], name, args, result_state, text)
            if (run_ledger["current_fight"]["party"]
                    or run_ledger["current_fight"]["max_field_servants"] > 0
                    or run_ledger["current_fight"]["scripts_used"]):
                run_ledger["last_active_fight"] = dict(run_ledger["current_fight"])

            script_trace.observe(battle_trace, step=step, tool=name, args=args,
                                 result_state=result_state, text=text, error=False)

            clear_count = 0 if withdraw_retreat else _detect_settlement(
                name,
                args,
                text,
                result_state,
                in_battle_session=in_battle_session,
                battle_saw_withdraw=battle_saw_withdraw,
                battle_saw_result=battle_saw_result,
                manual_actions=script_trace.manual_action_count(battle_trace),
                battle_settled_in_epoch=battle_settled_in_epoch,
            )
            menu_retreat = (not withdraw_retreat) and _is_menu_retreat_from_battle(
                new_screen,
                result_state,
                in_battle_session=in_battle_session,
                battle_saw_withdraw=battle_saw_withdraw,
                battle_saw_result=battle_saw_result,
                clear_count=clear_count,
            )

            if withdraw_retreat or menu_retreat:
                # P0-1 & P1: confirmed retreat (either after withdraw or via in-battle menu).
                # NEVER increment total_clears, NEVER reset budget_used, NEVER extract candidate!
                in_battle_session = False
                battle_saw_withdraw = False
                battle_saw_result = False
                party_hint_sent_in_epoch = False
                run_ledger["total_retreats"] = int(run_ledger.get("total_retreats") or 0) + 1
                retreated_fight = dict(run_ledger["current_fight"])
                retreated_fight["outcome"] = "retreat"
                retreated_fight["retreated"] = True
                run_ledger["retreated_fights"].append(retreated_fight)
                run_ledger["last_active_fight"] = retreated_fight
                for pname in retreated_fight.get("party") or []:
                    if pname not in run_ledger["previous_party_names"]:
                        run_ledger["previous_party_names"].append(pname)
                run_ledger["current_fight"] = _new_fight_facts(clear_epoch)
                server.reset_battle_context(reset_bridge=False)
                battle_trace = script_trace.new_trace(
                    start_step=total_steps + 1, clear_epoch=clear_epoch,
                    task_title=str(task.get("title") or ""),
                )
                retreat_kind = "全灭撤退" if withdraw_retreat else "战斗菜单撤退"
                wa.append_event({"kind": "say", "text": (
                    f"已确认{retreat_kind}（未通关结算，累计撤退 {run_ledger['total_retreats']} 次）："
                    f"不计入通关数、不生成候选脚本、步数预算不重置（{budget_used}/{max_steps}），"
                    "已清除旧编队缓存。"
                )})
                retreat_tip = (
                    f"【{retreat_kind}确认】本次撤退未通关，未计入通关次数且旧队名缓存已失效。"
                    "请调用 learn_quest_guide(..., outcome='retreat', tried_endgame=true/false) "
                    "把本局机制/陷阱沉淀为失败教训；下次进战前请先查攻略（含 lookup_web_guide）"
                    "并重新调用 register_party(...) 登记新编队。"
                )
                auto_notice = (auto_notice + "\n" + retreat_tip) if auto_notice else retreat_tip

            if name in ("lookup_enemy_scripts", "select_quest_script"):
                if isinstance(result_state, dict):
                    if name == "lookup_enemy_scripts" and int(result_state.get("count") or 0) == 0:
                        enemy_lookup_miss = str(args.get("shape") or "unknown")
                    elif name == "select_quest_script" and not result_state.get("can_run_full_script"):
                        if args.get("shape"):
                            enemy_lookup_miss = str(args.get("shape"))
            if name in ("save_enemy_script", "update_and_optimize_script"):
                enemy_lookup_miss = None
                pending_enemy_save = None
            if clear_count and enemy_lookup_miss:
                pending_enemy_save = enemy_lookup_miss

            if clear_count:
                battle_settled_in_epoch = True
                in_battle_session = False
                battle_saw_withdraw = False
                battle_saw_result = False
                budget_used = 0
                run_ledger["total_clears"] += int(clear_count)
                run_ledger["current_fight"]["clears"] += int(clear_count)
                finished_fight = dict(run_ledger["current_fight"])
                qname = str(finished_fight.get("quest_name") or "").strip()
                if not qname:
                    run_ledger["unclassified_clears"] += int(clear_count)
                elif _looks_like_side_quest_name(qname):
                    run_ledger["side_clears"] += int(clear_count)
                else:
                    run_ledger["story_clears"] += int(clear_count)
                run_ledger["completed_fights"].append(finished_fight)
                run_ledger["last_active_fight"] = finished_fight
                for pname in finished_fight.get("party") or []:
                    if pname not in run_ledger["previous_party_names"]:
                        run_ledger["previous_party_names"].append(pname)

                # Clear stale module-level _brief between fights so old rosters do not bleed.
                server.reset_battle_context(reset_bridge=False)

                wa.append_event({"kind": "say", "text": (
                    f"已确认通关结算（{clear_count} 次）：步数预算清零，"
                    f"下一次本重新获得 {max_steps} 步。已累计执行 {total_steps} 步。")})

                if (name in ("advance", "play_cards", "record_flow_index")
                        and script_trace.manual_action_count(battle_trace) > 0):
                    try:
                        learned = script_trace.persist_candidate(battle_trace)
                        auto_candidates.append(learned)
                        auto_notice = (
                            f"已从本轮手动通关轨迹提炼候选脚本 {learned.get('id')}"
                            f"（{learned.get('candidate_kind')}，{learned.get('turn_count')}回合）。"
                        )
                        if learned.get("active"):
                            auto_notice += "候选仅供试验，验证后才可升级，无需重复保存。"
                        else:
                            auto_notice += "候选已停用，仅供复盘。不得根据推荐阵容补写或升级。"
                        wa.append_event({"kind": "say", "text": auto_notice})
                        pending_enemy_save = None
                        enemy_lookup_miss = None
                    except Exception as exc:
                        reason = f"{type(exc).__name__}: {exc}"
                        auto_extraction_errors.append(reason)
                        wa.append_event({"kind": "say", "text": "自动提炼候选脚本失败：" + reason})
                        auto_notice = f"【自动提炼失败】{reason}。请按原流程手动 save_enemy_script / update_and_optimize_script。"

                clear_epoch += int(clear_count or 1)
                party_hint_sent_in_epoch = False
                run_ledger["current_fight"] = _new_fight_facts(clear_epoch)
                battle_trace = script_trace.new_trace(
                    start_step=total_steps + 1, clear_epoch=clear_epoch,
                    task_title=str(task.get("title") or ""))
                # Explicit battle boundary in conversation history (Issue 2 guard) + walkthrough prompt.
                guide_hint = (
                    "若本关属于主线/高难首通（即使 Atlas 尚无 quest_id），请调用 "
                    "learn_quest_guide(quest_name=..., gimmicks=..., counters=..., outcome='cleared') "
                    "把本战机制与解法沉淀到结构化攻略库。"
                )
                boundary = (
                    f"--- [场次 #{clear_epoch} 已结算（累计 {run_ledger['total_clears']} 次）；"
                    "后续进入新战斗将重新核验编队与状态，严禁把前一场队伍混入新场报告] ---\n"
                    + guide_hint
                )
                auto_notice = (auto_notice + "\n" + boundary) if auto_notice else boundary

            if goal_contract["advance_story"] and new_screen == "menu" and last_screen != "menu":
                chapter_tip = ("如画面是主线地图或关卡列表，请先调用 record_chapter_index "
                               "记录可见进度和下一节点，未知项留空。")
                auto_notice = (auto_notice + "\n" + chapter_tip) if auto_notice else chapter_tip
            if new_screen:
                last_screen = new_screen

        if image_parts:
            _drop_old_screenshots(messages)
            messages.append({
                "role": "user",
                "content": [
                    {
                        "type": "text",
                        "text": (
                            f"Latest screenshot(s) returned by the tool call(s) above (step {step}). "
                            "Older screenshots are omitted from context; local index copies remain on disk."
                        ),
                    }
                ] + image_parts,
            })
        if auto_notice:
            messages.append({"role": "user", "content": auto_notice})
            auto_notice = None
        if pending_enemy_save:
            messages.append({"role": "user", "content": (
                f"【系统强制下一步】敌阵 shape={pending_enemy_save} 尚无可复用脚本，而本次已经确认通关。"
                "请先调用 update_and_optimize_script(...) 或 save_enemy_script(...) 写入敌阵索引后再继续。")})
            wa.append_event({"kind": "say", "text": (
                f"提醒：敌阵 {pending_enemy_save} 首次通关，下一步须先写入敌阵索引。")})
            pending_enemy_save = None

    if budget_used >= max_steps and not final:
        last_rec = next((r for r in reversed(battle_trace.get("records", []))
                         if r.get("command")), {})
        error = RuntimeError(f"达到单次结算步数预算 {max_steps}（累计已执行 {total_steps} 步，"
                             "尚未确认通关结算），模型仍未给出最终回复")
        error.failure_kind = "out_of_budget"
        error.failure = {"kind": "out_of_budget", "step_index": total_steps,
                         "screen": last_screen, "wave": last_rec.get("pre_wave"),
                         "turn": last_rec.get("pre_turn"), "command": last_rec.get("command")}
        raise error

    summary_block = _format_verified_summary(run_ledger, total_steps)
    full_report = (final + "\n\n" + summary_block).strip()
    return {
        "status": terminal_status,
        "goal_status": run_ledger.get("goal_status") or terminal_status,
        "finished": time.time(),
        "exit": 0 if terminal_status == "done" else 2,
        "report": full_report[:20000],
        "turns": total_steps,
        "session": session_id,
        "error": terminal_error,
        "usage_tokens": total_usage,
        "auto_candidates": auto_candidates,
        "auto_extraction_errors": auto_extraction_errors,
        "run_ledger": {
        "total_clears": run_ledger["total_clears"],
        "story_clears": run_ledger.get("story_clears", 0),
        "side_clears": run_ledger.get("side_clears", 0),
        "unclassified_clears": run_ledger.get("unclassified_clears", 0),
            "total_retreats": run_ledger["total_retreats"],
            "apples_used": run_ledger["apples_used"],
            "total_continues": run_ledger["total_continues"],
            "max_continues": run_ledger["max_continues"],
            "goal_status": run_ledger.get("goal_status"),
            "goal_contract": run_ledger.get("goal_contract"),
            "last_active_fight": run_ledger["last_active_fight"],
        },
    }


def run_task(task: dict, *, allow_model=False) -> dict:
    """Dispatch before reading any model configuration. No fallback from a local order."""
    local = task["kind"] == "fixed" or not allow_model
    session = ("fixed-" if local else "api-") + uuid.uuid4().hex[:12]
    task = tasks.begin_attempt(task["id"], session)
    with attempts.Attempt(task["id"], session, local) as attempt:
        try:
            if task["kind"] == "fixed":
                from . import fixed_runner
                fields = fixed_runner.run(task, attempt, _configure_game_env)
            elif local:
                fields = dict(status="blocked", report="任务缺少本地路线，未调用模型", exit=2)
            else:
                settings = load_settings()
                _configure_game_env()
                fields = asyncio.run(_run_task_async(task, settings, session))
        except Exception as exc:
            fields = {"status": "failed", "exit": None, "report": "",
                      "error": f"{type(exc).__name__}: {exc}"[:4000],
                      "failure_kind": getattr(exc, "failure_kind", "exception"),
                      "failure": getattr(exc, "failure", None)}
        fields.update(session=session, finished=time.time(), **attempt.totals())
        attempt.event("finish", status=fields["status"], **attempt.totals())
        tasks.update_attempt(task["id"], session, **fields)
        return fields


def main() -> None:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    started = time.time()
    PID_FILE.parent.mkdir(parents=True, exist_ok=True)
    PID_FILE.write_text(str(os.getpid()), encoding="utf-8")
    STATE_FILE.write_text(json.dumps({"status": "running", "pid": os.getpid(), "started": started}, ensure_ascii=False),
                          encoding="utf-8")
    try:
        legacy = os.environ.get("FGO_WORKER_MODE") == "legacy"
        # Freeze the batch. A newly added or retried order cannot join a paid run.
        batch = [t for t in tasks.load() if t["status"] == "queued" and (t["kind"] != "fixed") == legacy]
        for task in batch:
            try:
                result = run_task(task, allow_model=legacy)
                if not legacy and result["status"] != "done":
                    break
            except Exception as exc:
                tasks.update(task["id"], status="failed", finished=time.time(),
                             error=f"{type(exc).__name__}: {exc}")
    finally:
        try:
            PID_FILE.unlink(missing_ok=True)
        except OSError:
            pass
        STATE_FILE.write_text(json.dumps({"status": "idle", "finished": time.time()}, ensure_ascii=False),
                              encoding="utf-8")


def _pid_alive(pid: int) -> bool:
    if os.name != "nt":
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False
    try:
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(0x1000, False, int(pid))  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        code = ctypes.c_ulong()
        ok = kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
        kernel32.CloseHandle(handle)
        return bool(ok) and code.value == 259  # STILL_ACTIVE
    except Exception:
        return False


def _write_runner_state(payload: dict) -> None:
    try:
        STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = STATE_FILE.with_name(f".windows_runner.{os.getpid()}.{uuid.uuid4().hex[:6]}.tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, STATE_FILE)
    except OSError:
        pass


def is_running() -> bool:
    try:
        pid = int(PID_FILE.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return False
    if _pid_alive(pid):
        return True
    try:
        PID_FILE.unlink(missing_ok=True)
    except OSError:
        pass
    # Keep diagnostic windows_runner.json consistent when cleaning up a stale PID.
    try:
        cur = json.loads(STATE_FILE.read_text(encoding="utf-8")) if STATE_FILE.exists() else {}
    except (OSError, json.JSONDecodeError):
        cur = {}
    if cur.get("status") == "running":
        _write_runner_state({"status": "idle", "stale_pid_cleaned": pid, "finished": time.time()})
    return False


def start(*, legacy=False) -> int:
    """Start the hidden worker process; returns its PID. Caller should check is_running first."""
    if is_running():
        raise RuntimeError("the Windows queue runner is already running")
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    log = LOG_DIR / f"queue-runner-{time.strftime('%Y%m%d-%H%M%S')}.log"
    env = os.environ.copy()
    env["FGO_WORKER_MODE"] = "legacy" if legacy else "fixed"
    env["PYTHONPATH"] = str(PROJECT / "src") + os.pathsep + env.get("PYTHONPATH", "")
    flags = 0
    if os.name == "nt":
        flags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
    command = ([sys.executable, "--worker"] if getattr(sys, "frozen", False)
               else [sys.executable, "-m", "fgo_agent.windows_runner"])
    with open(log, "a", encoding="utf-8") as handle:
        proc = subprocess.Popen(command, cwd=str(PROJECT),
                                env=env, stdout=handle, stderr=handle, creationflags=flags)
    time.sleep(0.3)
    return proc.pid


def stop() -> None:
    pid: int | None = None
    try:
        pid = int(PID_FILE.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        pid = None
    if pid is not None:
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True,
                           creationflags=subprocess.CREATE_NO_WINDOW)
        else:
            try:
                os.kill(pid, signal.SIGTERM)
            except OSError:
                pass
    try:
        PID_FILE.unlink(missing_ok=True)
    except OSError:
        pass
    # taskkill /F bypasses the worker's finally block, so stop() must persist stopped state itself.
    _write_runner_state({"status": "stopped", "pid": pid, "stopped": time.time()})


if __name__ == "__main__":
    main()
