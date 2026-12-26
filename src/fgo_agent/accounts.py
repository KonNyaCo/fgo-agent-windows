"""Multiple game accounts: every account gets its own data directory.

The registry is ``accounts.json`` in the project root (shared by all accounts). Account data
stays isolated: CN's roster/capture/notes/templates are never copied into a new account.
"""

from __future__ import annotations

import json
import os
import shutil
import time
from pathlib import Path

from . import runtime_profile

PROJECT = runtime_profile.PROJECT
ACCOUNTS_FILE = runtime_profile.ACCOUNTS_FILE
SERVER_LABELS = {"cn": "国服", "jp": "日服"}

# Public defaults only; account-specific data (roster/ces/capture/notes/index/templates/queue)
# and plaintext LLM API keys (llm_settings.json is shared globally via llm_settings.py) must
# never be duplicated into a new account folder.
SHARED_DEFAULTS = (
    "model_api_catalog.json", "bbc_servant_ids.json",
)
SHARED_DEFAULT_INDEX = ("enemy_scripts.json", "bbc_assets_local.json")


def load() -> dict:
    return runtime_profile.read_accounts()


def save(doc: dict) -> None:
    ACCOUNTS_FILE.parent.mkdir(parents=True, exist_ok=True)
    temp = ACCOUNTS_FILE.with_suffix(".tmp")
    temp.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp.replace(ACCOUNTS_FILE)


def _public(account: dict, doc: dict) -> dict:
    data_dir = PROJECT / str(account.get("data") or "data")
    return {"id": account.get("id"), "name": account.get("name") or account.get("id"),
            "server": account.get("server") or "cn", "data": account.get("data") or "data",
            "exists": data_dir.exists(), "active": account.get("id") == doc.get("active"),
            "current": account.get("id") == runtime_profile.ACCOUNT_ID}


def list_accounts() -> dict:
    doc = load()
    accounts = [_public(a, doc) for a in doc.get("accounts") or []]
    return {"active": doc.get("active"), "current": runtime_profile.ACCOUNT_ID,
            "current_server": runtime_profile.SERVER, "accounts": accounts}


def get(account_id: str) -> dict | None:
    return next((a for a in load().get("accounts") or [] if a.get("id") == account_id), None)


def set_active(account_id: str) -> dict:
    doc = load()
    if not any(a.get("id") == account_id for a in doc.get("accounts") or []):
        raise ValueError(f"unknown account {account_id!r}")
    doc["active"] = account_id
    save(doc)
    return next(a for a in doc["accounts"] if a.get("id") == account_id)


def _copy_defaults(dst: Path) -> None:
    src_root = PROJECT / "data"
    dst.mkdir(parents=True, exist_ok=True)
    for name in SHARED_DEFAULTS:
        src = src_root / name
        if src.is_file() and not (dst / name).exists():
            shutil.copy2(src, dst / name)
    for name in SHARED_DEFAULT_INDEX:
        src = src_root / "index" / name
        if src.is_file():
            (dst / "index").mkdir(parents=True, exist_ok=True)
            if not (dst / "index" / name).exists():
                shutil.copy2(src, dst / "index" / name)


def create(name: str, server: str = "cn") -> dict:
    name = " ".join(str(name or "").split())
    if not name:
        raise ValueError("账号名称不能为空")
    if len(name) > 50:
        raise ValueError("账号名称太长")
    server = str(server or "cn").lower()
    if server not in SERVER_LABELS:
        raise ValueError("server must be cn or jp")
    doc = load()
    accounts = doc.get("accounts") or []
    if any((a.get("name") or "").strip().lower() == name.lower() for a in accounts):
        raise ValueError("已有同名账号")
    n = int(doc.get("next_id") or len(accounts) + 1)
    while True:
        account_id = f"acc{n}"
        n += 1
        if not any(a.get("id") == account_id for a in accounts):
            break
    data_rel = f"data-accounts/{account_id}"
    account = {"id": account_id, "name": name, "server": server,
               "data": data_rel, "created": time.time()}
    _copy_defaults(PROJECT / data_rel)
    doc["accounts"] = accounts + [account]
    doc["next_id"] = n
    save(doc)
    return _public(account, doc)


def switch(account_id: str) -> dict:
    account = set_active(account_id)
    # Updated when the desktop restarts; runtime_profile reads this before its imports.
    os.environ["FGO_ACCOUNT"] = account_id
    return account
