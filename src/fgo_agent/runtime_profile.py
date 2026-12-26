"""Select the active game-account profile.

`accounts.json` lives in the project root and maps account id → name, server and data dir.
`FGO_ACCOUNT` is the explicit override (used when the desktop restarts after switching).
Legacy `FGO_SERVER`/`FGO_DATA_DIR` overrides remain supported.
"""

import json
import os
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[2]
ACCOUNTS_FILE = PROJECT / "accounts.json"
_ALIASES = {"cn": "cn", "bilibili": "cn", "国服": "cn",
            "jp": "jp", "japan": "jp", "日服": "jp"}


def _server_name(value: str | None) -> str:
    return _ALIASES.get((value or "cn").strip().lower(), "cn")


def read_accounts() -> dict:
    try:
        doc = json.loads(ACCOUNTS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"version": 1, "active": None, "accounts": [], "next_id": 2}
    doc.setdefault("accounts", [])
    doc.setdefault("next_id", len(doc["accounts"]) + 1)
    return doc


def _select_account():
    doc = read_accounts()
    accounts = doc.get("accounts") or []
    wanted = (os.environ.get("FGO_ACCOUNT") or "").strip()
    legacy_override = bool(os.environ.get("FGO_SERVER") or os.environ.get("FGO_DATA_DIR"))
    if not wanted and not legacy_override:
        wanted = str(doc.get("active") or "")
    if wanted:
        for account in accounts:
            if str(account.get("id")) == wanted:
                return account
    return None


_ACCOUNT = _select_account()
if _ACCOUNT is not None:
    ACCOUNT_ID = str(_ACCOUNT.get("id") or "")
    ACCOUNT_NAME = str(_ACCOUNT.get("name") or ACCOUNT_ID)
    SERVER = _server_name(_ACCOUNT.get("server"))
    DATA = Path(os.environ.get("FGO_DATA_DIR") or (PROJECT / str(_ACCOUNT.get("data") or "data")))
else:
    ACCOUNT_ID = ""
    ACCOUNT_NAME = ""
    SERVER = _server_name(os.environ.get("FGO_SERVER"))
    DATA = Path(os.environ.get("FGO_DATA_DIR") or (PROJECT / ("data-jp" if SERVER == "jp" else "data")))


def package() -> str:
    if os.environ.get("FGO_PACKAGE"):
        return os.environ["FGO_PACKAGE"]
    return "com.aniplex.fategrandorder" if SERVER == "jp" else "com.bilibili.fatego"


def activity() -> str:
    """Empty for JP: launch via monkey (activity name varies by JP client build)."""
    if "FGO_ACTIVITY" in os.environ:
        return os.environ["FGO_ACTIVITY"]
    return "" if SERVER == "jp" else "com.bilibili.fatego/.EmptyClass"
