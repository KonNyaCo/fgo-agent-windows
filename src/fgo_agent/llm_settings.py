"""Local model-API settings for the standalone (DSH-free) Windows queue runner.

Stored globally in data/llm_settings.json by default (so all game accounts share one
configuration and plaintext API keys are not duplicated across account folders), with
backwards-compatible read fallback to the active account profile directory if a legacy
per-account llm_settings.json already exists.

Supports optional ``planner_model`` for dual-model routing (strong reasoning model for
initial battle planning/guide learning vs fast vision model for routine turn driving).
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from urllib import error as urlerror
from urllib import parse as urlparse
from urllib import request as urlrequest

from .runtime_profile import DATA as PROFILE_DATA

PROJECT = Path(__file__).resolve().parents[2]
GLOBAL_SETTINGS = PROJECT / "data" / "llm_settings.json"
SETTINGS = PROFILE_DATA / "llm_settings.json"
CATALOG = PROFILE_DATA / "model_api_catalog.json"
GLOBAL_CATALOG = PROJECT / "data" / "model_api_catalog.json"

DEFAULTS = {
    "base_url": "",
    "api_key": "",
    "model": "",
    "planner_model": "",
    "reasoning_effort": "",
    "max_steps": 40,
    "step_budget_mode": "per_clear",
    "timeout_seconds": 300,
}


def _active_settings_path() -> Path:
    """Prefer an explicit per-account override if it exists, otherwise the shared global file."""
    if SETTINGS.exists():
        return SETTINGS
    return GLOBAL_SETTINGS


def _same_origin_base(url_a: str, url_b: str) -> bool:
    """Return True only if both URLs are valid http(s) URLs with identical scheme and netloc."""
    if not url_a or not url_b:
        return False
    pa = urlparse.urlparse(url_a.strip())
    pb = urlparse.urlparse(url_b.strip())
    if pa.scheme not in ("http", "https") or pb.scheme not in ("http", "https"):
        return False
    return pa.scheme.lower() == pb.scheme.lower() and pa.netloc.lower() == pb.netloc.lower()


def load_settings() -> dict:
    out = dict(DEFAULTS)
    path = _active_settings_path()
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                out.update(data)
                if data.get("step_budget_mode") != "per_clear":
                    try:
                        old_max = int(out.get("max_steps") or 0)
                    except (TypeError, ValueError):
                        old_max = 0
                    if old_max == 100:
                        out["max_steps"] = 40
                    out["step_budget_mode"] = "per_clear"
        except (OSError, json.JSONDecodeError):
            pass
    for env, field in (
        ("FGO_LLM_BASE_URL", "base_url"),
        ("FGO_LLM_API_KEY", "api_key"),
        ("FGO_LLM_MODEL", "model"),
        ("FGO_LLM_PLANNER_MODEL", "planner_model"),
        ("FGO_LLM_REASONING_EFFORT", "reasoning_effort"),
    ):
        if os.environ.get(env):
            out[field] = os.environ[env]
    return out


def save_settings(data: dict) -> dict:
    cur = load_settings()
    base = str(data.get("base_url", cur.get("base_url")) or "").strip()
    if base and not base.startswith(("http://", "https://")):
        raise ValueError("API 地址必须以 http:// 或 https:// 开头")
    cur["base_url"] = base
    cur["model"] = str(data.get("model", cur.get("model")) or "").strip()
    cur["planner_model"] = str(data.get("planner_model", cur.get("planner_model")) or "").strip()
    cur["reasoning_effort"] = str(data.get("reasoning_effort", cur.get("reasoning_effort")) or "").strip()
    for field in ("max_steps", "timeout_seconds"):
        if field in data and data[field] not in (None, ""):
            try:
                value = int(data[field])
            except (TypeError, ValueError) as exc:
                raise ValueError(f"{field} 必须是数字") from exc
            cur[field] = max(1, value)
    if data.get("clear_key"):
        cur["api_key"] = ""
    elif data.get("api_key"):
        cur["api_key"] = str(data["api_key"]).strip()
    cur["step_budget_mode"] = "per_clear"
    target = SETTINGS if SETTINGS.exists() else GLOBAL_SETTINGS
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".tmp")
    tmp.write_text(json.dumps(cur, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(target)
    return public_settings()


def public_settings() -> dict:
    s = load_settings()
    key = str(s.get("api_key") or "")
    return {
        "base_url": s.get("base_url", ""),
        "model": s.get("model", ""),
        "planner_model": s.get("planner_model", ""),
        "reasoning_effort": s.get("reasoning_effort", ""),
        "max_steps": s.get("max_steps", 40),
        "timeout_seconds": s.get("timeout_seconds", 300),
        "step_budget_mode": "per_clear",
        "has_key": bool(key),
        "api_key_hint": ("…" + key[-4:]) if len(key) >= 4 else "",
        "configured": bool(s.get("base_url") and s.get("model")),
    }


def catalog() -> dict:
    for path in (CATALOG, GLOBAL_CATALOG):
        if not path.exists():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except (OSError, json.JSONDecodeError):
            continue
    return {"providers": []}


def _models_url(base_url: str) -> str:
    base = (base_url or "").strip().rstrip("/")
    if base.endswith("/chat/completions"):
        base = base[: -len("/chat/completions")]
    if not base:
        raise ValueError("请先填写 API 地址")
    parsed = urlparse.urlparse(base)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("API 地址必须是合法的 http:// 或 https:// 地址")
    return base.rstrip("/") + "/models"


def fetch_models(base_url: str | None = None, api_key: str | None = None) -> dict:
    """GET {base_url}/models and return the actual model ids.

    Security guard: never forward the locally saved ``api_key`` to a caller-supplied
    ``base_url`` whose scheme/host differs from the saved ``base_url`` (prevents cross-site
    or LAN SSRF exfiltration of the saved key).
    """
    saved = load_settings()
    saved_base = str(saved.get("base_url") or "").strip()
    requested_base = (base_url or "").strip()
    base = requested_base or saved_base
    if api_key:
        key = str(api_key).strip()
        key_withheld_cross_origin = False
    elif not requested_base or _same_origin_base(requested_base, saved_base):
        key = str(saved.get("api_key") or "")
        key_withheld_cross_origin = False
    else:
        key = ""
        key_withheld_cross_origin = bool(saved.get("api_key"))
    url = _models_url(base)
    headers = {"Accept": "application/json"}
    if key:
        headers["Authorization"] = "Bearer " + key
    req = urlrequest.Request(url, headers=headers, method="GET")
    try:
        with urlrequest.urlopen(req, timeout=25) as response:
            raw = response.read()
    except urlerror.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read().decode("utf-8", "replace")[:500]
        except Exception:
            pass
        if exc.code in (401, 403) and key_withheld_cross_origin:
            raise ValueError(
                f"读取模型列表失败：HTTP {exc.code}（所填 API 地址与已保存地址不同源，为防密钥泄漏未自动附带旧 Key；请填写该地址的 API Key 或先保存设置）"
            ) from exc
        raise ValueError(f"读取模型列表失败：HTTP {exc.code} {detail}") from exc
    except (urlerror.URLError, TimeoutError, OSError) as exc:
        raise ValueError(f"读取模型列表失败：{exc}") from exc
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError("模型列表接口返回的不是 JSON；这个服务可能不支持 /models，请手动填写模型名") from exc
    rows = data
    if isinstance(data, dict):
        rows = data.get("data", data.get("models", []))
    ids: list[str] = []
    if isinstance(rows, list):
        for row in rows:
            name = row if isinstance(row, str) else (row.get("id") or row.get("name")) if isinstance(row, dict) else None
            if name and str(name) not in ids:
                ids.append(str(name))
    if not ids:
        raise ValueError("模型列表为空或格式无法识别；请在服务商控制台确认模型名后手动填写")
    ids.sort()
    return {"models": ids, "url": url, "count": len(ids)}
