"""P6: immutable per-record revision snapshots + lookup for rollback.

Layout: <base>/revisions/<kind>/<item id>/r<revision>.json
The existing enemy_script snapshots use the key "script"; all new snapshots use "record".
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path


def revisions_dir(base: Path | str, kind: str) -> Path:
    return Path(base) / "revisions" / str(kind)


def _item_id(record: dict) -> str:
    value = record.get("id")
    if value is None:
        value = record.get("quest_id")
    if value is None:
        raise ValueError("revision record needs id or quest_id")
    return str(value)


def snapshot(base: Path | str, kind: str, record: dict, reason: str = "save") -> Path:
    rev = int(record.get("revision") or 1)
    folder = revisions_dir(base, kind) / _item_id(record)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"r{rev}.json"
    if path.exists():
        return path
    payload = {"id": _item_id(record), "revision": rev, "saved_at": time.time(),
               "reason": reason, "record": record}
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)
    return path


def list_revisions(base: Path | str, kind: str, item_id: str) -> list[dict]:
    folder = revisions_dir(base, kind) / str(item_id)
    rows = []
    if not folder.exists():
        return rows
    for path in sorted(folder.glob("r*.json"), key=lambda p: (len(p.stem), p.stem)):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            rows.append({"revision": data.get("revision", _parse_rev(path)),
                         "saved_at": data.get("saved_at"), "reason": data.get("reason"),
                         "tainted": bool(data.get("tainted")),
                         "tainted_reason": data.get("tainted_reason"),
                         "file": str(path)})
        except (OSError, json.JSONDecodeError):
            continue
    return rows


def mark_tainted(base: Path | str, kind: str, item_id: str, revision: int, reason: str) -> bool:
    """Mark an immutable revision snapshot as tainted so rollback_index refuses to restore it."""
    path = revisions_dir(base, kind) / str(item_id) / f"r{int(revision)}.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    data["tainted"] = True
    data["tainted_reason"] = str(reason or "marked tainted")
    data["tainted_at"] = time.time()
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)
    return True


def _parse_rev(path: Path) -> int | None:
    try:
        return int(path.stem[1:])
    except ValueError:
        return None


def load_snapshot(base: Path | str, kind: str, item_id: str, revision: int,
                  *, allow_tainted: bool = False) -> dict | None:
    path = revisions_dir(base, kind) / str(item_id) / f"r{int(revision)}.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if data.get("tainted") and not allow_tainted:
        raise ValueError(
            f"revision r{int(revision)} for {kind}/{item_id} is marked tainted "
            f"({data.get('tainted_reason') or 'corrupted historical data'}) and cannot be rolled back"
        )
    rec = data.get("record") if isinstance(data.get("record"), dict) else None
    if rec is None:
        rec = data.get("script") if isinstance(data.get("script"), dict) else None
    if rec is None and all(k not in data for k in ("record", "script")):
        rec = data  # very old raw snapshot
    return dict(rec) if isinstance(rec, dict) else None
