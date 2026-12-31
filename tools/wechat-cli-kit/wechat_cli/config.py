"""Configuration persistence for standalone local mode."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any


def config_dir() -> Path:
    override = str(os.environ.get("WECHAT_CLI_HOME", "") or "").strip()
    if override:
        return Path(override).expanduser()
    return Path.home() / ".wechat-cli"


def config_file() -> Path:
    return config_dir() / "config.json"


def cache_dir() -> Path:
    override = str(os.environ.get("WECHAT_CLI_CACHE_DIR", "") or "").strip()
    if override:
        return Path(override).expanduser()
    local_app = str(os.environ.get("LOCALAPPDATA", "") or "").strip()
    if local_app:
        return Path(local_app) / "wechat-cli" / "cache"
    return config_dir() / "cache"


def load_config() -> dict[str, Any]:
    path = config_file()
    if not path.is_file():
        return {"default_account": "", "accounts": {}}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            data.setdefault("default_account", "")
            data.setdefault("accounts", {})
            return data
    except Exception:
        pass
    return {"default_account": "", "accounts": {}}


def save_config(data: dict[str, Any]) -> Path:
    path = config_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)
    return path


def upsert_account(
    name: str,
    *,
    db_storage: str = "",
    db_key: str = "",
    decrypted_dir: str = "",
    set_default: bool = True,
) -> Path:
    cfg = load_config()
    accounts = cfg.setdefault("accounts", {})
    entry = dict(accounts.get(name) or {})
    if db_storage:
        entry["db_storage"] = str(Path(db_storage).expanduser().resolve())
    if db_key:
        entry["db_key"] = str(db_key).strip().lower()
    if decrypted_dir:
        entry["decrypted_dir"] = str(Path(decrypted_dir).expanduser().resolve())
    accounts[name] = entry
    if set_default or not cfg.get("default_account"):
        cfg["default_account"] = name
    return save_config(cfg)


def import_from_account_keys_file(keys_file: Path) -> list[str]:
    """Import accounts from WeChatDataAnalysis's ``account_keys.json``."""
    path = Path(keys_file).expanduser().resolve(strict=True)
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("Invalid account_keys.json format.")
    imported: list[str] = []
    for account_name, item in raw.items():
        if not isinstance(item, dict):
            continue
        db_key = str(item.get("db_key") or "").strip()
        db_storage = str(item.get("db_key_source_db_storage_path") or "").strip()
        if not db_storage:
            wxid_dir = str(item.get("db_key_source_wxid_dir") or "").strip()
            if wxid_dir:
                db_storage = str(Path(wxid_dir) / "db_storage")
        decrypted_candidate = path.parent / "databases" / account_name
        decrypted_dir = str(decrypted_candidate) if decrypted_candidate.is_dir() else ""
        if not db_storage and not decrypted_dir:
            continue
        upsert_account(
            account_name,
            db_storage=db_storage,
            db_key=db_key,
            decrypted_dir=decrypted_dir,
            set_default=(len(imported) == 0),
        )
        imported.append(account_name)
    return imported
