"""Live action-bar event log for the standalone Windows LLM runner (no DSH required).

The queue runner truncates this file at the start of each task with a session + prompt
event and appends normalized events as the model works.  The Live page's /feed SSE
follows this file.  Event shapes match the existing browser renderer:
  {"kind": "session", "id": ...}
  {"kind": "prompt"|"think"|"say", "text": ..., "time": ISO}
  {"kind": "call", "id": ..., "tool": ..., "args": {...}, "time": ISO}
  {"kind": "result", "id": ..., "text": ..., "error": false, "time": ISO}
"""
from __future__ import annotations
from .runtime_profile import DATA as PROFILE_DATA

import json
from datetime import datetime
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[2]
LIVE_EVENTS = PROFILE_DATA / "live_events.jsonl"
MAX_TEXT = 6000


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def start_session(session_id: str, prompt: str) -> None:
    LIVE_EVENTS.parent.mkdir(parents=True, exist_ok=True)
    LIVE_EVENTS.write_text("", encoding="utf-8")
    append_event({"kind": "session", "id": session_id, "time": now_iso()})
    append_event({"kind": "prompt", "text": prompt[:MAX_TEXT], "time": now_iso()})


def append_event(event: dict) -> None:
    event.setdefault("time", now_iso())
    with LIVE_EVENTS.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(event, ensure_ascii=False) + "\n")


def load_events() -> list[dict]:
    if not LIVE_EVENTS.exists():
        return []
    events: list[dict] = []
    for line in LIVE_EVENTS.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            events.append(json.loads(line))
        except json.JSONDecodeError:
            pass
    return events
