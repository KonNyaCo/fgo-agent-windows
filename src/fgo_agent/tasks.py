"""The task queue the board fills and the runner works through, one task at a time.

One emulator and one account means one agent session at a time (a second login kicks the
first out), so this is a queue, not a pool. data/queue.json holds it so the board, the desktop
app and the runner all see the same thing.
"""

import json
import os
import subprocess
import threading
import time
import uuid

from . import memory

QUEUE = memory.DATA / "queue.json"
QUEUE_AUDIT = memory.DATA / "queue_audit.jsonl"
RUNNER_UNIT = "fgo-agent-queue"
AGENT_UNIT = "fgo-agent-run"
SYNC_UNIT = "fgo-agent-sync"
_queue_lock = threading.RLock()

RULES = """Rules: apples (gold, silver, bronze) may be used for AP{apples}. Never spend Saint Quartz,
never summon, never buy anything. Command spells only as a last resort. Do NOT rely on leyline
stones (灵脉石) to brute-force bad parties{continues}. Call game tools one at a time. Write what
you learn in notes. End with a short report: what you did, what is left, why."""

PROMPTS = {
    "quests": """Clear these quests, in this order:
{quest_list}
For each: find it in the game (interludes: 幕間の物語, strengthening: 強化クエスト, or the servant's own
entry), check find_quest + prepare_battle, read the party restriction, build a party with fitting
CEs (roster, list_ces, find_owned) and clear it. Skip one with a hard gimmick after one failed try
and say why.""",
    "story": """Clear the uncleared quests of 「{war_name}」 (war {war}): first the main story quests, then
the free quests (each pays Saint Quartz on its first clear). Quests:
{quest_list}""",
    "farm": """Farm {item}: collect {count} more of it.
1. Pick the free quest with the best drop rate for it that you can clear in 3 turns (one wave per
   turn). Check its enemies with find_quest + prepare_battle.
2. Exploratory runs: find a party, support and turn plan that clears it in exactly 3 turns. Try at
   most 3 runs. Write the plan with save_farm_plan (party, support, FGA skill command per wave).
3. Then farm it with farm_battle(skill_command): start each run yourself (pick the plan's
   support; after the first run FGA's Repeat brings you back to support select), and FGA plays
   the battle. Keep going until you have {count} more, or the apple budget is spent.
If no 3-turn plan works, farm with the best plan you found and say how many turns it takes.""",
    "custom": "{text}",
}


def _audit(action: str, detail: dict) -> None:
    try:
        QUEUE_AUDIT.parent.mkdir(parents=True, exist_ok=True)
        row = {"time": time.time(), "pid": os.getpid(), "action": action, **detail}
        with QUEUE_AUDIT.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    except OSError:
        pass


def load() -> list[dict]:
    with _queue_lock:
        if not QUEUE.exists():
            return []
        last_err: Exception | None = None
        for attempt in range(4):
            try:
                raw = QUEUE.read_text(encoding="utf-8")
                if not raw.strip():
                    if attempt < 3:
                        time.sleep(0.03 * (attempt + 1))
                        continue
                    return []
                data = json.loads(raw)
                return data if isinstance(data, list) else []
            except (OSError, json.JSONDecodeError) as exc:
                last_err = exc
                time.sleep(0.03 * (attempt + 1))
        raise RuntimeError(f"failed to read {QUEUE}: {last_err}")


def save(tasks: list[dict]) -> None:
    with _queue_lock:
        QUEUE.parent.mkdir(parents=True, exist_ok=True)
        # Unique per-call temp file prevents cross-process Windows queue.tmp collisions
        tmp = QUEUE.with_name(f".queue.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp")
        payload = json.dumps(tasks, ensure_ascii=False, indent=2) + "\n"
        try:
            tmp.write_text(payload, encoding="utf-8")
            for attempt in range(5):
                try:
                    os.replace(tmp, QUEUE)
                    return
                except PermissionError:
                    if attempt == 4:
                        raise
                    time.sleep(0.04 * (attempt + 1))
        finally:
            try:
                if tmp.exists():
                    tmp.unlink()
            except OSError:
                pass


def add(kind: str, title: str, payload: dict, apples: int | None = None,
        max_continues: int | None = None) -> dict:
    if kind == "quests" and isinstance(payload, dict) and isinstance(payload.get("quests"), list):
        quests = payload["quests"]
        if len(quests) == 1 and isinstance(quests[0], dict) and "phase" in quests[0]:
            from .fixed_routes import by_quest
            kind, payload = "fixed", {"route": by_quest(quests[0]["quest_id"], quests[0]["phase"])}
    if kind == "fixed":
        from .fixed_runner import validate_payload
        payload = validate_payload(payload)
        apples = max_continues = 0
    elif kind not in PROMPTS:
        raise ValueError(f"unknown task kind {kind!r}; one of {', '.join(PROMPTS)}")
    task = {"id": uuid.uuid4().hex[:8], "kind": kind, "title": title, "payload": payload,
            "apples": apples, "status": "queued", "created": time.time()}
    if max_continues is not None:
        task["max_continues"] = max(0, int(max_continues))
    with _queue_lock:
        save(load() + [task])
    _audit("add", {"task_id": task["id"], "kind": kind, "title": title})
    return task


def remove(task_id: str) -> None:
    with _queue_lock:
        items = load()
        kept = [t for t in items if t["id"] != task_id or t["status"] == "running"]
        if len(kept) != len(items):
            save(kept)
            _audit("remove", {"task_id": task_id, "remaining": len(kept)})


def _fresh(task: dict) -> dict:
    # Keep the original order and durable clear count, never a previous attempt's result.
    stale = {"session", "started", "finished", "error", "report", "turns", "usage_tokens",
             "usage_unknown", "model_requests", "cost", "failure_kind", "failure", "exit", "log",
             "auto_candidates", "auto_extraction_errors", "run_ledger", "goal_status"}
    return {k: v for k, v in task.items() if k not in stale}


def begin_attempt(task_id, session):
    with _queue_lock:
        items = load()
        for i, item in enumerate(items):
            if item["id"] == task_id and item["status"] == "queued":
                items[i] = dict(_fresh(item), status="running", session=session, started=time.time(),
                                model_requests=0, usage_tokens=0, usage_unknown=0, turns=0)
                save(items)
                return items[i]
    raise RuntimeError("任务已被移除或状态改变")


def update_attempt(task_id, session_id, **fields):
    with _queue_lock:
        items = load()
        for item in items:
            if item["id"] == task_id and item.get("session") == session_id and item["status"] == "running":
                item.update(fields)
                save(items)
                return True
    return False


def retry(task_id: str) -> None:
    """Put a stopped, failed, or blocked order back in line; the next run starts it in a fresh session."""
    with _queue_lock:
        save([_fresh(t) | {"status": "queued"} if t["id"] == task_id and t["status"] in ("stopped", "failed", "blocked") else t for t in load()])
    _audit("retry", {"task_id": task_id})


def update(task_id: str, **fields) -> None:
    with _queue_lock:
        save([t | fields if t["id"] == task_id else t for t in load()])


def stop_running_tasks(reason: str = "任务已由用户手动停止。") -> list[str]:
    """Atomically mark every currently-running task as stopped (never removes queue entries)."""
    with _queue_lock:
        items = load()
        stopped_ids: list[str] = []
        now = time.time()
        for t in items:
            if t.get("status") == "running":
                t["status"] = "stopped"
                t["finished"] = now
                if not t.get("error"):
                    t["error"] = reason
                stopped_ids.append(t["id"])
        if stopped_ids:
            save(items)
            _audit("stop", {"stopped_ids": stopped_ids, "remaining": len(items)})
        return stopped_ids


def recover_interrupted() -> list[str]:
    """A task left `running` after its Windows runner died (app closed/restarted) is stale.
    Mark it failed with a retry hint instead of showing a permanent 'running' ghost."""
    with _queue_lock:
        items = load()
        changed = []
        for t in items:
            if t.get("status") == "running":
                t["status"] = "failed"
                t["finished"] = time.time()
                t["error"] = ("任务被中断：Windows runner 已不在运行（可能应用被关闭或重启），"
                              "本次未完成。点击「重试」可重新排队。")
                changed.append(t["id"])
        if changed:
            save(items)
            _audit("recover_interrupted", {"task_ids": changed})
        return changed


def prompt(task: dict) -> str:
    payload = dict(task["payload"])
    if "quests" in payload:
        payload["quest_list"] = "\n".join(f"- {q['name']} (quest {q['quest_id']}{', ' + q['who'] if q.get('who') else ''})"
                                          for q in payload["quests"])
    apples = "" if task.get("apples") is None else f", at most {task['apples']} apples in this task"
    max_cont = task.get("max_continues")
    if max_cont is None:
        raw_env = os.environ.get("FGO_MAX_CONTINUES", "").strip()
        try:
            max_cont = max(0, int(raw_env)) if raw_env else 1
        except ValueError:
            max_cont = 1
    else:
        max_cont = max(0, int(max_cont))
    if max_cont == 0:
        continues = " (STRICT BUDGET: 0 leyline-stone/command-spell continues allowed; on wipe, retreat and rebuild party)"
    else:
        continues = (
            f" (budget: at most {max_cont} continue in this task, ONLY if the boss is nearly dead; "
            "on wipe with a bad class matchup, retreat and rebuild party instead of spending stones)"
        )
    return PROMPTS[task["kind"]].format(**payload) + "\n\n" + RULES.format(apples=apples, continues=continues)


def unit_active(unit: str) -> bool:
    if os.name == "nt":
        # The Windows desktop trial uses local Python processes; systemd is Linux-only.
        return False
    return subprocess.run(["systemctl", "--user", "is-active", "--quiet", unit]).returncode == 0


def state() -> dict:
    if os.name == "nt":
        try:
            from .windows_runner import is_running
            runner = is_running()
        except Exception:
            runner = False
        if not runner:
            recover_interrupted()
        return {"tasks": load(), "runner": runner, "agent": False, "syncing": False}
    return {"tasks": load(), "runner": unit_active(RUNNER_UNIT), "agent": unit_active(AGENT_UNIT),
            "syncing": unit_active(SYNC_UNIT)}
