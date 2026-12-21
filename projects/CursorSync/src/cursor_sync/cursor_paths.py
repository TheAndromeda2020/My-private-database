from __future__ import annotations

import os
from pathlib import Path


def cursor_user_dir() -> Path:
    override = os.environ.get("CURSOR_SYNC_CURSOR_USER")
    if override:
        return Path(override)
    appdata = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    return Path(appdata) / "Cursor" / "User"


def cursor_home() -> Path:
    override = os.environ.get("CURSOR_SYNC_CURSOR_HOME")
    if override:
        return Path(override)
    return Path.home() / ".cursor"


def global_db_path() -> Path:
    return cursor_user_dir() / "globalStorage" / "state.vscdb"


def settings_path() -> Path:
    return cursor_user_dir() / "settings.json"


def keybindings_path() -> Path:
    return cursor_user_dir() / "keybindings.json"


def rules_dir() -> Path:
    return cursor_home() / "rules"


def mcp_candidates() -> list[Path]:
    return [
        cursor_home() / "mcp.json",
        cursor_user_dir() / "mcp.json",
        cursor_user_dir() / "globalStorage" / "mcp.json",
    ]


def extensions_manifest() -> Path:
    return cursor_home() / "extensions" / "extensions.json"


def transcript_root() -> Path:
    return cursor_home() / "projects"
