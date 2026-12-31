"""P5: expiry / invalidation helpers for long-lived indices and notes.

Nothing here deletes records.  Reads get an annotated copy with ``stale`` and
``invalidated_reason``; verification writes a fresh ``last_verified_at`` (and atlas digest)
so the item can enter lookup again.
"""
from __future__ import annotations

import datetime as _dt
import hashlib
import json
import os
import re
import time


def _run_ttl_days() -> float:
    try:
        return float(os.environ.get("FGO_INDEX_TTL_DAYS", "30"))
    except ValueError:
        return 30.0


TTL_DAYS = _run_ttl_days()


def configured_ttl_days() -> float:
    """Return the current index TTL.

    ``FGO_INDEX_TTL_DAYS`` is a runtime configuration knob.  Keeping the
    environment lookup here means a long-running server observes an updated
    setting without requiring every caller to reload this module.  The public
    ``TTL_DAYS`` constant remains for compatibility with older integrations
    and can still be overridden in tests when the environment is unset.
    """
    raw = os.environ.get("FGO_INDEX_TTL_DAYS")
    if raw is not None:
        try:
            value = float(raw)
            if value >= 0:
                return value
        except (TypeError, ValueError):
            pass
        return 30.0
    try:
        value = float(TTL_DAYS)
        return value if value >= 0 else 30.0
    except (TypeError, ValueError):
        return 30.0


def _date_only(text: str) -> bool:
    return bool(re.fullmatch(r"\d{4}-\d{1,2}-\d{1,2}", text.strip()))


def parse_time(value) -> float | None:
    """Accept epoch numbers and the mixed ISO/space date formats already used by indices."""
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        try:
            return float(value)
        except (ValueError, TypeError):
            return None
    text = str(value).strip()
    if not text:
        return None
    try:
        return _dt.datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp()
    except ValueError:
        pass
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d", "%Y/%m/%d %H:%M"):
        try:
            dt = _dt.datetime.strptime(text, fmt)
            if fmt == "%Y-%m-%d":
                dt = dt.replace(hour=23, minute=59, second=59)
            return dt.timestamp()
        except ValueError:
            continue
    return None


def to_iso(ts: float | None) -> str | None:
    if ts is None:
        return None
    return time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(ts))


def now_iso() -> str:
    return to_iso(time.time())


def evaluate(record: dict, *, ttl_days: float | None = None, now: float | None = None,
             valid_until_key: str = "valid_until", use_valid_until: bool = True,
             current_atlas_digest: str | None = None) -> dict:
    """Return an annotated copy: stale / invalidated_reason / last_verified_at / valid_until.

    * explicit ``valid_until`` wins for events (when ``use_valid_until``)
    * otherwise/furthermore the TTL from last_verified_at (fallback: updated/last_seen)
    * a changed Atlas digest invalidates a flow that recorded an older digest.
    """
    now = time.time() if now is None else float(now)
    ttl_days = configured_ttl_days() if ttl_days is None else float(ttl_days)
    out = dict(record)
    last_raw = record.get("last_verified_at")
    if last_raw is None:
        last_raw = (record.get("updated") if record.get("updated") is not None
                    else record.get("last_seen"))
    last_ts = parse_time(last_raw)
    valid_ts = parse_time(record.get(valid_until_key))

    reason = None
    if record.get("stale") is True:
        reason = str(record.get("invalidated_reason") or "marked stale")
    if valid_ts is not None and use_valid_until:
        deadline = valid_ts
        if now > deadline:
            reason = "valid_until expired: " + (to_iso(deadline) or str(record.get(valid_until_key)))
    elif last_ts is not None:
        deadline = last_ts + ttl_days * 86400
        if now > deadline:
            reason = (f"last_verified_at + TTL({ttl_days:g}d) expired: "
                      f"{to_iso(last_ts)} → {to_iso(deadline)}")
    else:
        deadline = None

    if reason is None and current_atlas_digest and record.get("atlas_digest"):
        if str(record.get("atlas_digest")) != str(current_atlas_digest):
            reason = ("Atlas quest data changed: "
                      f"{record.get('atlas_digest')} → {current_atlas_digest}")

    out["last_verified_at"] = to_iso(last_ts) if last_ts is not None else last_raw
    out["valid_until"] = to_iso(valid_ts) if valid_ts is not None else to_iso(
        last_ts + ttl_days * 86400 if last_ts is not None else None)
    out["stale"] = reason is not None
    out["invalidated_reason"] = reason
    return out


def atlas_quest_digest(quest_id) -> str | None:
    """Stable sha1 of the Atlas quest data (quest index entry + all phases), or None if
    Atlas cannot be reached/parsed. None must not be interpreted as a change."""
    try:
        from . import atlas
        qid = int(quest_id)
        q = next((q for q in atlas.quest_index() if int(q.get("id") or -1) == qid), None)
        if not q:
            return None
        payload = {k: q.get(k) for k in ("id", "name", "originalName", "war", "spot",
                                         "consume", "phases", "phasesWithEnemies")}
        phase_data = {}
        for phase in sorted(set(q.get("phases") or []) | set(q.get("phasesWithEnemies") or [])):
            try:
                phase_data[str(phase)] = atlas.quest_phase(qid, int(phase))
            except Exception as exc:
                phase_data[str(phase)] = {"error": type(exc).__name__}
        payload["phase_data"] = phase_data
        raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str)
        return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]
    except Exception:
        return None
