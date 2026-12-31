"""Enemy-template script index (按敌阵模板复用已通过脚本，不按 quest_id 重复思考).

Schema v2 (v1 files are migrated on first load):
  id, name, shape, hp_per_wave, party, ces, support_criteria, mystic_code,
  skill_command, wave_actions, predicted_turns, predicted_damage_margin, notes,
  success/fail/active (legacy mirrors), tier, stats, revision, last_result, last_failure.

tier is a lifecycle hint: candidate / verified / probation / disabled.  Lookup uses
the P3 ranking fields (shape and HP precision, tier, Wilson lower bound, EWMA,
recent outcomes, and sample count), while later lifecycle rules control which
trial tiers are exposed by default.
"""
from __future__ import annotations

from .runtime_profile import DATA as PROFILE_DATA

import hashlib
import json
import math
import os
import re
import threading
import time
import unicodedata
from pathlib import Path

from . import index_audit, index_health, index_revisions

PROJECT = Path(__file__).resolve().parents[2]
INDEX_DIR = PROFILE_DATA / "index"
FILE = INDEX_DIR / "enemy_scripts.json"
SCHEMA_VERSION = 2
TIERS = ("candidate", "verified", "probation", "disabled")
FAILURE_KINDS = ("timeout", "wrong_screen", "out_of_budget", "damage", "precondition", "exception")
LIFECYCLE_DEFAULTS = {"promote_streak": 2, "promote_min_runs": 2,
                      "promote_min_success_rate": 0.75,
                      "probation_fail_streak": 2, "disable_fail_streak": 3,
                      "max_candidates_per_shape": 20}
_lock = threading.RLock()


def _norm(s):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(s))).casefold()


def _norm_shape(shape):
    if str(shape).strip().lower() in ("*", "any"):
        return "*"
    if isinstance(shape, (list, tuple)):
        shape = "-".join(str(x) for x in shape)
    nums = re.findall(r"\d+", str(shape or ""))
    return "-".join(nums)


def _empty_stats() -> dict:
    return {"runs": 0, "success": 0, "fail": 0, "success_streak": 0, "fail_streak": 0,
            "last_run_at": None, "last_success_at": None, "last_fail_at": None,
            "recent": [], "ewma": None}


def lifecycle_rules() -> dict:
    """Defaults, optionally overridden by index/enemy_script_rules.json."""
    rules = dict(LIFECYCLE_DEFAULTS)
    path = FILE.parent / "enemy_script_rules.json"
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            rules.update({k: v for k, v in raw.items() if k in rules})
    except (OSError, json.JSONDecodeError):
        pass
    return rules


def _apply_lifecycle(s: dict) -> None:
    """Apply the candidate/probation/verified/disabled state machine after one result."""
    rules = lifecycle_rules()
    stats = s.get("stats") or {}
    tier = str(s.get("tier") or "candidate")
    success = int(s.get("success") or 0)
    fail = int(s.get("fail") or 0)
    total = success + fail
    success_rate = success / total if total else 0.0
    success_streak = int(stats.get("success_streak") or 0)
    fail_streak = int(stats.get("fail_streak") or 0)
    new_tier = tier
    reason = ""
    if fail_streak >= int(rules["disable_fail_streak"]):
        new_tier = "disabled"; reason = f"{fail_streak}连败 → disabled"
    elif fail_streak >= int(rules["probation_fail_streak"]):
        new_tier = "probation"; reason = f"{fail_streak}连败 → probation"
    elif (tier in ("candidate", "probation")
          and success_streak >= int(rules["promote_streak"])
          and total >= int(rules["promote_min_runs"])
          and success_rate >= float(rules["promote_min_success_rate"])):
        new_tier = "verified"
        reason = (f"{success_streak}连胜 + 总{total}样本 + 成功率{success_rate:.2f} → verified")
    if new_tier != tier:
        s["tier"] = new_tier
        s["tier_changed_at"] = time.time()
        s["tier_reason"] = reason
    s["active"] = new_tier != "disabled"


def _revision_dir() -> Path:
    return FILE.parent / "revisions" / "enemy_scripts"


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def _snapshot(script: dict, reason: str) -> Path:
    """Write one immutable snapshot for this script revision."""
    rev = int(script.get("revision") or 1)
    path = _revision_dir() / str(script.get("id")) / f"r{rev}.json"
    if path.exists():
        return path
    payload = {"id": script.get("id"), "revision": rev, "saved_at": time.time(),
               "reason": reason, "script": script}
    _atomic_write(path, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
    return path


def _backup_legacy(raw: str) -> Path:
    stamp = time.strftime("%Y%m%d-%H%M%S")
    path = _revision_dir() / f"_legacy_v1_{stamp}.json"
    _atomic_write(path, raw)
    return path


def _normalize_doc(doc: dict) -> bool:
    """Fill v2 fields in-place (idempotent); return whether the document changed."""
    changed = False
    if int(doc.get("version") or 1) != SCHEMA_VERSION:
        doc["version"] = SCHEMA_VERSION
        changed = True
    for s in doc.get("scripts", []):
        if not isinstance(s, dict):
            continue
        if "tier" not in s:
            if not s.get("active", True):
                s["tier"] = "disabled"
            elif int(s.get("success") or 0) + int(s.get("fail") or 0) == 0:
                s["tier"] = "candidate"
            else:
                s["tier"] = "verified"
            changed = True
        if "revision" not in s:
            s["revision"] = 1
            changed = True
        if "last_failure" not in s:
            s["last_failure"] = None
            changed = True
        stats = s.get("stats")
        if not isinstance(stats, dict):
            success = int(s.get("success") or 0)
            fail = int(s.get("fail") or 0)
            stats = _empty_stats()
            stats["success"] = success
            stats["fail"] = fail
            stats["runs"] = success + fail
            lr = s.get("last_result") or {}
            t = lr.get("time") or s.get("updated")
            stats["last_run_at"] = t
            if lr.get("success") is True:
                stats["last_success_at"] = lr.get("time")
            elif lr.get("success") is False:
                stats["last_fail_at"] = lr.get("time")
            s["stats"] = stats
            changed = True
        else:
            for key, value in _empty_stats().items():
                if key not in stats:
                    stats[key] = value
                    changed = True
        if stats.get("ewma") is None:
            total = int(s.get("success") or 0) + int(s.get("fail") or 0)
            if total:
                stats["ewma"] = round(int(s.get("success") or 0) / total, 4)
                changed = True
    return changed


def _load():
    try:
        raw = FILE.read_text(encoding="utf-8")
        doc = json.loads(raw)
        if not (isinstance(doc, dict) and isinstance(doc.get("scripts"), list)):
            raise ValueError("not an enemy_scripts document")
    except (OSError, ValueError, json.JSONDecodeError):
        return {"version": SCHEMA_VERSION, "scripts": []}
    old_version = int(doc.get("version") or 1)
    changed = _normalize_doc(doc)
    if changed:
        if old_version < SCHEMA_VERSION:
            _backup_legacy(raw)
        _save(doc)
        for script in doc.get("scripts", []):
            _snapshot(script, "migration-v1-to-v2" if old_version < SCHEMA_VERSION else "normalize")
    return doc


def _save(doc):
    INDEX_DIR.mkdir(parents=True, exist_ok=True)
    tmp = FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, FILE)


def validate_doc(doc: dict | None = None) -> list[str]:
    """Return schema problems (empty list = OK)."""
    doc = _load() if doc is None else doc
    errors: list[str] = []
    if int(doc.get("version") or 0) != SCHEMA_VERSION:
        errors.append(f"version != {SCHEMA_VERSION}")
    if not isinstance(doc.get("scripts"), list):
        errors.append("scripts is not a list")
        return errors
    for i, s in enumerate(doc["scripts"]):
        if not isinstance(s, dict):
            errors.append(f"scripts[{i}] is not an object"); continue
        if not s.get("id"):
            errors.append(f"scripts[{i}] missing id")
        if s.get("tier") not in TIERS:
            errors.append(f"scripts[{i}] invalid tier {s.get('tier')!r}")
        if not isinstance(s.get("stats"), dict):
            errors.append(f"scripts[{i}] missing stats"); continue
        for key in _empty_stats():
            if key not in s["stats"]:
                errors.append(f"scripts[{i}] stats missing {key}")
        if "revision" not in s:
            errors.append(f"scripts[{i}] missing revision")
        if "last_failure" not in s:
            errors.append(f"scripts[{i}] missing last_failure")
    return errors


def save_script(name: str, shape: str, hp_per_wave: list[int] | None, party: list[str],
                ces: list[str], skill_command: str, support_criteria: str = "",
                mystic_code: str = "", wave_actions=None, predicted_turns: int = 0,
                predicted_damage_margin: str = "", notes: str = "",
                template_name: str = "", candidate_kind: str | None = None,
                turn_script: list | None = None, auto_extracted: bool = False,
                extraction: dict | None = None) -> dict:
    shape = _norm_shape(shape)
    if not shape:
        raise ValueError("shape is required, e.g. '3-3-3'")
    hp = [int(x) for x in (hp_per_wave or [])]
    sid_parts = [name, shape, str(hp), json.dumps(party, ensure_ascii=False), skill_command]
    if not skill_command and turn_script:
        sid_parts.append(json.dumps(turn_script, ensure_ascii=False, sort_keys=True))
    sid = "es-" + hashlib.sha1(("|".join(sid_parts)).encode("utf-8")).hexdigest()[:12]
    now = time.time()
    with _lock:
        doc = _load()
        old = next((s for s in doc["scripts"] if s.get("id") == sid), None)
        is_new = old is None
        previous_updated = None if is_new else old.get("updated")
        if old is None:
            old = {"id": sid, "created": now, "success": 0, "fail": 0,
                   "tier": "candidate", "stats": _empty_stats(), "revision": 0,
                   "last_failure": None}
            doc["scripts"].append(old)
        old.update({"name": name, "template_name": template_name or f"{shape} HP {hp or '?'}",
                    "shape": shape, "hp_per_wave": hp, "party": list(party or []),
                    "ces": list(ces or []), "skill_command": skill_command,
                    "support_criteria": support_criteria, "mystic_code": mystic_code,
                    "wave_actions": wave_actions or [], "predicted_turns": int(predicted_turns or 0),
                    "predicted_damage_margin": predicted_damage_margin, "notes": notes,
                    "updated": now, "active": True,
                    "candidate_kind": candidate_kind or old.get("candidate_kind") or "farm_command",
                    "turn_script": (list(turn_script) if turn_script is not None
                                    else old.get("turn_script") or []),
                    "auto_extracted": bool(auto_extracted or old.get("auto_extracted", False)),
                    "extraction": (dict(extraction) if extraction is not None
                                   else old.get("extraction") or {})})
        old["active"] = is_usable(old)
        if is_new:
            old["last_verified_at"] = now
            old["stale"] = False
            old["invalidated_reason"] = None
        elif not old.get("last_verified_at"):
            old["last_verified_at"] = ((old.get("stats") or {}).get("last_success_at")
                                      or previous_updated or old.get("created") or now)
        old["revision"] = int(old.get("revision") or 0) + 1
        _save(doc)
        _snapshot(old, "save_script")
        if old.get("tier") == "candidate":
            dedupe_candidates(shape=shape)
            refreshed = next((x for x in _load().get("scripts", []) if x.get("id") == sid), None)
            if refreshed is not None:
                old = refreshed
        return dict(old)


def _wilson_lower(success: int, fail: int, z: float = 1.96) -> float:
    n = success + fail
    if n <= 0:
        return 0.0
    p = success / n
    center = p + z * z / (2 * n)
    margin = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return (center - margin) / (1 + z * z / n)


def _support_matches(s: dict, available: str) -> bool:
    """Optional hard filter: does the available support text satisfy the script's criteria?"""
    criteria = str(s.get("support_criteria") or "").strip()
    if not criteria:
        return True
    tokens = [t for t in re.split(r"[\s,，;；/|\\\[\]（）()、]+", str(available or "")) if t]
    hay = _norm(criteria + " " + " ".join(str(x) for x in (s.get("party") or [])))
    return any(len(_norm(t)) >= 2 and _norm(t) in hay for t in tokens)


def is_usable(script: dict) -> bool:
    """Apply the same isolation policy to lookup and direct execution by ID."""
    return bool(script.get("active", True) and script.get("tier") != "disabled"
                and not script.get("archived") and not script.get("quarantined")
                and not (script.get("auto_extracted") and not any(script.get("party") or [])))


def lookup(shape: str, hp_per_wave: list[int] | None = None, tolerance: float = 0.25,
           include_candidates: bool | None = None,
           support_available: str | None = None, include_stale: bool = False,
           now: float | None = None) -> list[dict]:
    """Return ranked active scripts: exact shape/HP → tier → Wilson → EWMA/recent → samples."""
    shape = _norm_shape(shape)
    hp = [int(x) for x in (hp_per_wave or [])]
    out = []
    stale_out = []
    with _lock:
        scripts = _load()["scripts"]
    for s in scripts:
        if not is_usable(s) or s.get("shape") not in (shape, "*"):
            continue
        # A wildcard with no HP evidence cannot answer a concrete formation query.
        if s.get("shape") == "*" and shape != "*" and not (hp and s.get("hp_per_wave")):
            continue
        s = dict(s)
        if not s.get("last_verified_at"):
            s["last_verified_at"] = ((s.get("stats") or {}).get("last_success_at")
                                     or s.get("updated") or s.get("last_seen"))
        if support_available and not _support_matches(s, support_available):
            continue
        shp = s.get("hp_per_wave") or []
        if hp and shp:
            if len(hp) != len(shp):
                continue
            # Strictly cap upward HP tolerance (default <= 5%) so 3T farm scripts do not
            # fail due to insufficient damage; allow full tolerance for lower-HP waves.
            up_margin = min(tolerance, 0.05)
            if any(int(h) > int(p) * (1 + up_margin) for h, p in zip(hp, shp)):
                continue
            diff = sum(abs(int(h) - int(p)) / max(1, int(p)) for h, p in zip(hp, shp)) / len(hp)
            if diff > tolerance:
                continue
            s = dict(s); s["hp_fit"] = round(1 - diff, 3)
        else:
            s = dict(s); s["hp_fit"] = None
        s = index_health.evaluate(s, now=now, use_valid_until=True)
        if s.get("stale"):
            if include_stale:
                stale_out.append(s)
            continue
        stats = s.get("stats") or {}
        success = int(s.get("success") or 0)
        fail = int(s.get("fail") or 0)
        recent = [int(x) for x in (stats.get("recent") or [])]
        health = dict(s)
        health["wilson_lb"] = round(_wilson_lower(success, fail), 4)
        health["recent_rate"] = round(sum(recent) / len(recent), 4) if recent else None
        health["ewma"] = stats.get("ewma")
        health["ranking"] = {"shape_exact": s.get("shape") == shape, "hp_fit": s.get("hp_fit"),
                             "tier": s.get("tier"), "wilson_lb": health["wilson_lb"],
                             "ewma": health["ewma"], "recent_rate": health["recent_rate"],
                             "recent_n": len(recent), "samples": success + fail,
                             "support_checked": bool(support_available)}
        health["trial_only"] = (s.get("tier") != "verified" or s.get("shape") == "*"
                                or (bool(hp) and s.get("hp_fit") is None)
                                or not str(s.get("skill_command") or "").strip())
        out.append(health)
    if include_candidates is False:
        out = [r for r in out if r.get("tier") == "verified"]
    elif any(not r["trial_only"] for r in out):
        out = [r for r in out if not r["trial_only"]
               or (include_candidates and r.get("tier") != "probation")]
    tier_rank = {"verified": 3, "probation": 2, "candidate": 1}
    out.sort(key=lambda r: (
        r.get("shape") == shape,
        r.get("hp_fit") is not None,
        r.get("hp_fit") if r.get("hp_fit") is not None else -1,
        tier_rank.get(r.get("tier"), 0),
        r.get("wilson_lb") or 0.0,
        r.get("ewma") if r.get("ewma") is not None else -1,
        r.get("recent_rate") if r.get("recent_rate") is not None else -1,
        int((r.get("stats") or {}).get("runs") or 0),
    ), reverse=True)
    for rank, srow in enumerate(out, 1):
        srow["rank"] = rank
        why = ["shape精确" if srow.get("shape") == shape else "shape通配"]
        if srow.get("hp_fit") is not None:
            why.append(f"HP匹配 {round(srow['hp_fit'] * 100)}%")
        elif hp:
            why.append("HP未知")
        why.append(f"tier={srow.get('tier')}")
        why.append(f"Wilson {srow.get('wilson_lb', 0):.3f} "
                   f"({int(srow.get('success') or 0)}胜{int(srow.get('fail') or 0)}负)")
        if srow.get("recent_rate") is not None:
            why.append(f"近{srow['ranking']['recent_n']}次 {round(srow['recent_rate'] * 100)}%")
        if srow.get("ewma") is not None:
            why.append(f"EWMA {srow['ewma']:.2f}")
        why.append(f"样本{srow['ranking']['samples']}")
        if srow["trial_only"]:
            why.append("仅供试验")
        srow["why_selected"] = "；".join(why)
    if include_stale:
        for srow in stale_out:
            srow["rank"] = None
            srow["why_selected"] = ("STALE（已跳过）：" + str(srow.get("invalidated_reason") or "")
                                    + f"；tier={srow.get('tier')}")
        out = out + stale_out
    return out


def get(script_id: str) -> dict | None:
    with _lock:
        return next((dict(s) for s in _load()["scripts"] if s.get("id") == script_id), None)


def record_result(script_id: str, success: bool, actual_turns: int = 0,
                  actual_hp_left: str = "", note: str = "",
                  failure: dict | None = None) -> dict:
    with _lock:
        doc = _load()
        s = next((x for x in doc["scripts"] if x.get("id") == script_id), None)
        if s is None:
            raise ValueError(f"unknown enemy script {script_id}")
        now = time.time()
        kind = str((failure or {}).get("kind") or "unknown")
        if not success and kind == "out_of_budget":
            # The runner ran out of *process* steps; this is not evidence the script itself
            # is bad. Track separately and do not affect success/fail streaks.
            s["budget_aborts"] = int(s.get("budget_aborts") or 0) + 1
        elif success:
            s["success"] = int(s.get("success") or 0) + 1
        else:
            s["fail"] = int(s.get("fail") or 0) + 1
        stats = s.setdefault("stats", _empty_stats())
        stats["success"] = int(s.get("success") or 0)
        stats["fail"] = int(s.get("fail") or 0)
        stats["runs"] = stats["success"] + stats["fail"]
        stats["last_run_at"] = now
        if success:
            stats["success_streak"] = int(stats.get("success_streak") or 0) + 1
            stats["fail_streak"] = 0
            stats["last_success_at"] = now
            s["last_verified_at"] = now
            s["stale"] = False
            s["invalidated_reason"] = None
        elif kind != "out_of_budget":
            stats["fail_streak"] = int(stats.get("fail_streak") or 0) + 1
            stats["success_streak"] = 0
            stats["last_fail_at"] = now
        if success or kind != "out_of_budget":
            outcome = 1 if success else 0
            recent = list(stats.get("recent") or [])
            recent.append(outcome)
            stats["recent"] = recent[-10:]
            previous_ewma = stats.get("ewma")
            stats["ewma"] = (float(outcome) if previous_ewma is None
                             else round(0.25 * outcome + 0.75 * float(previous_ewma), 4))
        if not success:
            f = dict(failure or {})
            f["kind"] = kind
            for key in ("wave", "turn", "step_index", "screen", "command", "screenshot"):
                f.setdefault(key, None)
            if f.get("step_index") is None and f.get("step") is not None:
                f["step_index"] = f.get("step")
            f.setdefault("step", f.get("step_index"))
            f["note"] = note
            f["time"] = now
            s["last_failure"] = f
        pred = int(s.get("predicted_turns") or 0)
        dev = None
        if pred and actual_turns:
            dev = {"predicted_turns": pred, "actual_turns": int(actual_turns),
                   "delta_turns": int(actual_turns) - pred,
                   "prediction_ok": int(actual_turns) <= pred}
        if not success and isinstance(s.get("last_failure"), dict):
            s["last_failure"]["deviation"] = dev
            s["last_failure"]["last_turn"] = s["last_failure"].get("turn")
        s["last_result"] = {"success": bool(success), "actual_turns": int(actual_turns or 0),
                            "actual_hp_left": actual_hp_left, "note": note,
                            "deviation": dev, "time": now}
        tier_change = None
        quarantine_event = None
        quarantine_release = None
        if not (not success and kind == "out_of_budget"):
            previous_tier = s.get("tier")
            _apply_lifecycle(s)
            new_tier = s.get("tier")
            if new_tier != previous_tier:
                action = {"verified": "promote", "probation": "demote",
                          "disabled": "disable"}.get(new_tier, "tier_change")
                tier_change = (action, previous_tier, new_tier,
                               str(s.get("tier_reason") or ""))
            if (not success and kind in ("exception", "wrong_screen")
                    and int(stats.get("fail_streak") or 0) >= 2
                    and not s.get("quarantined")):
                s["quarantined"] = True
                s["quarantined_at"] = now
                s["quarantine_reason"] = (f"{int(stats.get('fail_streak') or 0)}连败 "
                                          f"{kind} → 可疑脚本 quarantine")
                quarantine_event = s["quarantine_reason"]
            if (success and s.get("quarantined")
                    and int(stats.get("success_streak") or 0) >= int(lifecycle_rules()["promote_streak"])
                    and new_tier == "verified"):
                s["quarantined"] = False
                s["quarantined_released_at"] = now
                quarantine_release = f"连续{int(stats.get('success_streak') or 0)}成功重新验证 → 解除 quarantine"
        s["active"] = is_usable(s)
        s["revision"] = int(s.get("revision") or 0) + 1
        _save(doc)
        _snapshot(s, "record_result")
        if tier_change:
            action, old_tier, new_tier, reason = tier_change
            index_audit.log("enemy_script", script_id, action, reason, from_tier=old_tier,
                            to_tier=new_tier, revision=s["revision"])
        if quarantine_event:
            index_audit.log("enemy_script", script_id, "quarantine", quarantine_event,
                            from_tier=s.get("tier"), to_tier=s.get("tier"),
                            revision=s["revision"])
        if quarantine_release:
            index_audit.log("enemy_script", script_id, "quarantine_release", quarantine_release,
                            from_tier=s.get("tier"), to_tier=s.get("tier"),
                            revision=s["revision"])
        return dict(s)


def archive_script(script_id: str, reason: str = "archived") -> bool:
    with _lock:
        doc = _load()
        s = next((x for x in doc["scripts"] if x.get("id") == script_id), None)
        if s is None:
            return False
        s["archived"] = True
        s["archived_at"] = time.time()
        s["archive_reason"] = reason
        s["revision"] = int(s.get("revision") or 0) + 1
        _save(doc)
        _snapshot(s, "archive")
        index_audit.log("enemy_script", script_id, "archive", reason,
                        revision=s["revision"])
        return True


def quarantine_script(script_id: str, reason: str = "manual quarantine") -> bool:
    with _lock:
        doc = _load()
        s = next((x for x in doc["scripts"] if x.get("id") == script_id), None)
        if s is None:
            return False
        s["quarantined"] = True
        s["active"] = False
        s["quarantined_at"] = time.time()
        s["quarantine_reason"] = reason
        s["revision"] = int(s.get("revision") or 0) + 1
        _save(doc)
        _snapshot(s, "quarantine")
        index_audit.log("enemy_script", script_id, "quarantine", reason,
                        from_tier=s.get("tier"), to_tier=s.get("tier"),
                        revision=s["revision"])
        return True


def release_quarantine_script(script_id: str, reason: str = "manual revalidation") -> bool:
    with _lock:
        doc = _load()
        s = next((x for x in doc["scripts"] if x.get("id") == script_id), None)
        if s is None:
            return False
        s["quarantined"] = False
        s["active"] = is_usable({**s, "active": True})
        s["quarantine_released_at"] = time.time()
        s["quarantine_release_reason"] = reason
        s["revision"] = int(s.get("revision") or 0) + 1
        _save(doc)
        _snapshot(s, "quarantine_release")
        index_audit.log("enemy_script", script_id, "quarantine_release", reason,
                        from_tier=s.get("tier"), to_tier=s.get("tier"),
                        revision=s["revision"])
        return True


def _candidate_content_key(s: dict) -> str:
    payload = {"shape": s.get("shape"), "hp": s.get("hp_per_wave") or [],
               "party": s.get("party") or [], "ces": s.get("ces") or [],
               "skill_command": s.get("skill_command") or "",
               "turn_script": s.get("turn_script") or [],
               "support_criteria": s.get("support_criteria") or "",
               "mystic_code": s.get("mystic_code") or ""}
    return json.dumps(payload, ensure_ascii=False, sort_keys=True)


def _candidate_quality(s: dict) -> tuple:
    success = int(s.get("success") or 0); fail = int(s.get("fail") or 0)
    st = s.get("stats") or {}
    return (success, -fail, round(_wilson_lower(success, fail), 4),
            float(st.get("ewma") or 0), int(st.get("success_streak") or 0),
            float(s.get("updated") or 0))


def dedupe_candidates(shape: str | None = None) -> list[dict]:
    """Archive exact duplicate candidates (and overflow candidates per shape).

    Verified scripts are never archived. A candidate identical to a verified script is
    archived in favour of the verified one."""
    archived: list[dict] = []
    with _lock:
        doc = _load()
        scripts = doc["scripts"]
        groups: dict[str, list[dict]] = {}
        for s in scripts:
            if not is_usable(s) or s.get("tier") not in ("candidate", "verified"):
                continue
            if shape is not None and _norm_shape(shape) not in (s.get("shape"), "*"):
                continue
            groups.setdefault(_candidate_content_key(s), []).append(s)
        touched: set[str] = set()
        for members in groups.values():
            candidates = [m for m in members if m.get("tier") == "candidate"]
            if not candidates:
                continue
            verified = [m for m in members if m.get("tier") == "verified"]
            if verified:
                keeper = max(verified, key=_candidate_quality)
                reason = f"duplicate of verified {keeper.get('id')}"
            elif len(candidates) > 1:
                keeper = max(candidates, key=_candidate_quality)
                reason = f"exact duplicate candidate of {keeper.get('id')}"
            else:
                continue
            for c in candidates:
                if c is keeper:
                    continue
                c["archived"] = True; c["archived_at"] = time.time()
                c["archive_reason"] = reason; c["duplicate_of"] = keeper.get("id")
                c["revision"] = int(c.get("revision") or 0) + 1
                touched.add(c["id"])
                archived.append({"id": c["id"], "kept_id": keeper.get("id"), "reason": reason})
        # hard cap for a flood of different candidates with the same shape
        cap = int(lifecycle_rules().get("max_candidates_per_shape") or 0)
        if cap > 0:
            by_shape: dict[str, list[dict]] = {}
            for s in scripts:
                if not is_usable(s) or s.get("tier") != "candidate":
                    continue
                if shape is not None and _norm_shape(shape) not in (s.get("shape"), "*"):
                    continue
                by_shape.setdefault(str(s.get("shape")), []).append(s)
            for shp, members in by_shape.items():
                if len(members) <= cap:
                    continue
                survivors = sorted(members, key=_candidate_quality, reverse=True)[:cap]
                keep_ids = {x.get("id") for x in survivors}
                for c in members:
                    if c.get("id") in keep_ids:
                        continue
                    reason = f"same-shape candidate overflow (cap={cap})"
                    c["archived"] = True; c["archived_at"] = time.time()
                    c["archive_reason"] = reason
                    c["revision"] = int(c.get("revision") or 0) + 1
                    touched.add(c["id"])
                    archived.append({"id": c["id"], "kept_id": None, "reason": reason})
        if touched:
            _save(doc)
            for s in scripts:
                if s.get("id") in touched:
                    _snapshot(s, "dedupe_archive")
                    index_audit.log("enemy_script", s["id"], "dedupe_archive",
                                    s.get("archive_reason") or "dedupe", revision=s.get("revision"),
                                    extra={"kept_id": s.get("duplicate_of")})
    return archived


def enrich_script(script_id: str, *, party: list[str] | None = None,
                  ces: list[str] | None = None, support_criteria: str | None = None,
                  mystic_code: str | None = None, quest_id: int | str | None = None,
                  notes: str | None = None) -> dict | None:
    """Backfill missing metadata (e.g. from record_flow_index) onto an existing script."""
    with _lock:
        doc = _load()
        s = next((x for x in doc["scripts"] if x.get("id") == script_id), None)
        if s is None:
            return None
        changed = False
        if party and not s.get("party"):
            s["party"] = list(party)
            changed = True
        if ces and not s.get("ces"):
            s["ces"] = list(ces)
            changed = True
        if support_criteria and not s.get("support_criteria"):
            s["support_criteria"] = str(support_criteria)
            changed = True
        if mystic_code and not s.get("mystic_code"):
            s["mystic_code"] = str(mystic_code)
            changed = True
        if quest_id is not None:
            ext = s.setdefault("extraction", {})
            if not ext.get("quest_id"):
                ext["quest_id"] = quest_id
                changed = True
        if notes:
            s["notes"] = (str(s.get("notes") or "") + " | " + str(notes)).strip(" |")
            changed = True
        if changed:
            s["updated"] = time.time()
            s["revision"] = int(s.get("revision") or 0) + 1
            _save(doc)
            _snapshot(s, "enrich_script")
        return dict(s)


def optimize_or_update(
    name: str,
    shape: str,
    hp_per_wave: list[int] | None,
    party: list[str],
    ces: list[str],
    skill_command: str,
    *,
    actual_turns: int,
    used_spells: bool = False,
    steps: int = 0,
    support_criteria: str = "",
    mystic_code: str = "",
    turn_script: list | None = None,
    notes: str = "",
) -> dict:
    """Self-learning script optimizer: save a proven script and upgrade/supersede any
    strictly inferior active script for the same (shape, hp_per_wave).

    Strict quality order:
      1. No command spells > used command spells
      2. Native FGA farm_command > manual turn_script
      3. Fewer actual turns
      4. Fewer operation steps
    """
    shape_norm = _norm_shape(shape)
    if not shape_norm:
        raise ValueError("shape is required, e.g. '3-3-3'")
    is_native = bool(str(skill_command or "").strip())
    cand_kind = "farm_command" if is_native else "turn_script"
    saved = save_script(
        name=name,
        shape=shape_norm,
        hp_per_wave=hp_per_wave,
        party=party,
        ces=ces,
        skill_command=skill_command,
        support_criteria=support_criteria,
        mystic_code=mystic_code,
        predicted_turns=int(actual_turns or 0),
        notes=notes,
        candidate_kind=cand_kind,
        turn_script=turn_script,
    )
    recorded = record_result(
        saved["id"],
        success=not used_spells,
        actual_turns=int(actual_turns or 0),
        note=(notes or "optimize_or_update") + (" (used command spells)" if used_spells else ""),
    )

    def _perf_key(item: dict) -> tuple:
        last = item.get("last_result") or {}
        turns = int(last.get("actual_turns") or item.get("predicted_turns") or 999)
        native = 1 if str(item.get("skill_command") or "").strip() else 0
        no_spells = 0 if "command spell" in str(last.get("note") or "").lower() else 1
        return (no_spells, native, -turns)

    new_key = (0 if used_spells else 1, 1 if is_native else 0, -int(actual_turns or 999))
    superseded: list[str] = []
    if not used_spells:
        peers = lookup(shape_norm, hp_per_wave, tolerance=0.05, include_candidates=True)
        with _lock:
            doc = _load()
            by_id = {x.get("id"): x for x in doc["scripts"]}
            new_row = by_id.get(saved["id"])
            for peer in peers:
                pid = peer.get("id")
                if pid == saved["id"] or pid not in by_id:
                    continue
                old_row = by_id[pid]
                if new_key > _perf_key(old_row):
                    superseded.append(pid)
                    # Only auto-archive inferior non-verified candidates; for verified scripts
                    # record the optimization link so operators can inspect/rollback safely.
                    if old_row.get("tier") != "verified":
                        old_row["archived"] = True
                        old_row["archived_at"] = time.time()
                        old_row["archive_reason"] = f"superseded by faster/better script {saved['id']}"
                        old_row["superseded_by"] = saved["id"]
                        old_row["revision"] = int(old_row.get("revision") or 0) + 1
                        _snapshot(old_row, "superseded")
            if new_row is not None and superseded:
                new_row["supersedes"] = sorted(set((new_row.get("supersedes") or []) + superseded))
                new_row["updated"] = time.time()
                new_row["revision"] = int(new_row.get("revision") or 0) + 1
                _save(doc)
                _snapshot(new_row, "optimize_update")
                index_audit.log(
                    "enemy_script",
                    saved["id"],
                    "optimize_update",
                    f"优化并更新脚本（turns={actual_turns}, kind={cand_kind}, superseded={superseded}）",
                    from_tier=recorded.get("tier"),
                    to_tier=new_row.get("tier"),
                    revision=new_row["revision"],
                    extra={"superseded": superseded, "steps": int(steps or 0)},
                )
    return {
        "ok": True,
        "script_id": saved["id"],
        "tier": recorded.get("tier"),
        "candidate_kind": cand_kind,
        "actual_turns": int(actual_turns or 0),
        "superseded": superseded,
        "optimized": bool(superseded),
    }
