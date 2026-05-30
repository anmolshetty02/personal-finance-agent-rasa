from __future__ import annotations
import json
from pathlib import Path
from typing import Any, Dict, Optional

USERS_STORE = Path(".data/users.json")
LEGACY_STORE = Path(".data/accounts.json")


def _load_users() -> Dict[str, Any]:
    if not USERS_STORE.exists():
        return {"users": {}}
    try:
        return json.loads(USERS_STORE.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {"users": {}}


def _save_users(data: Dict[str, Any]) -> None:
    USERS_STORE.parent.mkdir(parents=True, exist_ok=True)
    USERS_STORE.write_text(json.dumps(data, indent=2), encoding="utf-8")


def get_user_from_sender(sender_id: str) -> str:
    """Extract username from sender_id formatted as 'username-sessionhex'."""
    return sender_id.split("-")[0] if "-" in sender_id else sender_id


def load_accounts(username: str = "default") -> Dict[str, Any]:
    data = _load_users()
    user = data.get("users", {}).get(username)
    if user:
        return {"accounts": user.get("accounts", {})}
    # Legacy fallback
    if LEGACY_STORE.exists():
        try:
            return json.loads(LEGACY_STORE.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {"accounts": {}}


def save_accounts(accounts_data: Dict[str, Any], username: str = "default") -> None:
    data = _load_users()
    if username in data.get("users", {}):
        data["users"][username]["accounts"] = accounts_data.get("accounts", {})
        _save_users(data)
    else:
        LEGACY_STORE.parent.mkdir(parents=True, exist_ok=True)
        LEGACY_STORE.write_text(json.dumps(accounts_data, indent=2), encoding="utf-8")


def get_accounts(data: Dict[str, Any]) -> Dict[str, Any]:
    return data.get("accounts", {})


def find_account_for_symbol(data: Dict[str, Any], symbol: str) -> Optional[str]:
    for acct_id, acct in get_accounts(data).items():
        if symbol.upper() in acct.get("holdings", {}):
            return acct_id
    return None


def validate_login(username: str, password: str) -> Optional[Dict[str, str]]:
    data = _load_users()
    user = data.get("users", {}).get(username.lower())
    if user and user.get("password") == password:
        return {"username": username.lower(), "name": user["name"], "role": user["role"]}
    return None


def load_user_alpaca_creds(username: str) -> Optional[Dict[str, str]]:
    data = _load_users()
    user = data.get("users", {}).get(username)
    if user and user.get("alpaca_api_key") and user.get("alpaca_api_secret"):
        return {"api_key": user["alpaca_api_key"], "api_secret": user["alpaca_api_secret"]}
    return None


def save_user_alpaca_creds(username: str, api_key: str, api_secret: str) -> bool:
    data = _load_users()
    if username not in data.get("users", {}):
        return False
    data["users"][username]["alpaca_api_key"] = api_key
    data["users"][username]["alpaca_api_secret"] = api_secret
    _save_users(data)
    return True
