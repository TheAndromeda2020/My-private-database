from __future__ import annotations

import json
import os
from pathlib import Path
from urllib.parse import unquote, urlparse

PROJECT_MARKERS = (
    ".git",
    ".cursor",
    "package.json",
    "pyproject.toml",
    "requirements.txt",
    "Cargo.toml",
    "go.mod",
    "*.sln",
)


def _home() -> Path:
    return Path.home().resolve()


def forbidden_project_paths() -> set[Path]:
    home = _home()
    blocked = {
        home,
        Path(home.anchor),
        home / "AppData",
        home / "Application Data",
        home / "Desktop",
        home / "Documents",
        home / "Downloads",
        Path(os.environ.get("WINDIR", r"C:\Windows")),
        Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")),
    }
    appdata = os.environ.get("APPDATA")
    local = os.environ.get("LOCALAPPDATA")
    if appdata:
        blocked.add(Path(appdata))
        blocked.add(Path(appdata) / "Cursor")
    if local:
        blocked.add(Path(local))
    return {path.resolve() for path in blocked if path}


def is_forbidden_project(path: str | Path) -> bool:
    resolved = Path(path).expanduser().resolve()
    if resolved in forbidden_project_paths():
        return True
    blocked_trees: list[Path] = []
    appdata = os.environ.get("APPDATA")
    local = os.environ.get("LOCALAPPDATA")
    if appdata:
        blocked_trees.extend(
            [
                Path(appdata) / "Cursor",
                Path(appdata) / "CursorSync",
            ]
        )
    if local:
        blocked_trees.append(Path(local) / "CursorSync")
    for tree in blocked_trees:
        try:
            resolved.relative_to(tree.resolve())
            return True
        except (ValueError, OSError):
            continue
    return False


def file_uri_to_path(uri: str) -> Path | None:
    if not uri:
        return None
    parsed = urlparse(uri)
    if parsed.scheme != "file":
        return None
    raw = unquote(parsed.path)
    if raw.startswith("/") and len(raw) >= 3 and raw[2] == ":":
        raw = raw[1:]
    return Path(raw)


def _looks_like_project(path: Path) -> bool:
    if not path.is_dir() or is_forbidden_project(path):
        return False
    for marker in PROJECT_MARKERS:
        if marker.startswith("*"):
            if any(path.glob(marker)):
                return True
        elif (path / marker).exists():
            return True
    return False


def _cursor_user_dir() -> Path:
    appdata = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    return Path(appdata) / "Cursor" / "User"


def scan_cursor_workspaces() -> list[Path]:
    found: list[Path] = []
    storage_root = _cursor_user_dir() / "workspaceStorage"
    if storage_root.is_dir():
        for workspace_json in storage_root.glob("*/workspace.json"):
            try:
                data = json.loads(workspace_json.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            folder = data.get("folder") or ""
            path = file_uri_to_path(folder)
            if path and path.is_dir() and not is_forbidden_project(path):
                found.append(path.resolve())
    storage_json = _cursor_user_dir() / "globalStorage" / "storage.json"
    if storage_json.is_file():
        try:
            data = json.loads(storage_json.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            data = {}
        associations = ((data.get("profileAssociations") or {}).get("workspaces") or {})
        for uri in associations:
            path = file_uri_to_path(uri)
            if path and path.is_dir() and not is_forbidden_project(path):
                found.append(path.resolve())
    return _unique(found)


def scan_common_folders(max_depth: int = 2) -> list[Path]:
    roots = [_home() / "Desktop", _home() / "Documents", _home() / "Projects", _home() / "source"]
    found: list[Path] = []
    for root in roots:
        if not root.is_dir():
            continue
        found.extend(_scan_dir(root, max_depth))
    return _unique(found)


def _scan_dir(root: Path, depth: int) -> list[Path]:
    found: list[Path] = []
    if depth < 0:
        return found
    try:
        children = list(root.iterdir())
    except OSError:
        return found
    for child in children:
        if not child.is_dir() or child.name.startswith("."):
            continue
        if _looks_like_project(child):
            found.append(child.resolve())
        elif depth > 0:
            found.extend(_scan_dir(child, depth - 1))
    return found


def scan_projects() -> list[Path]:
    return _unique([*scan_cursor_workspaces(), *scan_common_folders()])


def _unique(paths: list[Path]) -> list[Path]:
    seen: set[str] = set()
    result: list[Path] = []
    for path in paths:
        key = str(path).lower()
        if key in seen:
            continue
        seen.add(key)
        result.append(path)
    return result
