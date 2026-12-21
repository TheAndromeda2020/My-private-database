from __future__ import annotations

import json
import shutil
from pathlib import Path

from cursor_sync.app_config import backup_root
from cursor_sync.cursor_paths import (
    cursor_user_dir,
    extensions_manifest,
    keybindings_path,
    mcp_candidates,
    rules_dir,
    settings_path,
)
from cursor_sync.redact import dump_json, redact_value, sanitize_mcp


def _backup_file(path: Path) -> None:
    if not path.exists():
        return
    target = backup_root() / "profile" / path.name
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(path, target)


def _read_json(path: Path):
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def _merge_file(local: Path, repo: Path, transform=None) -> str:
    local_exists = local.is_file()
    repo_exists = repo.is_file()
    if not local_exists and not repo_exists:
        return "跳过"
    json_file = local.suffix.lower() == ".json" or repo.suffix.lower() == ".json"
    if repo_exists and (not local_exists or repo.stat().st_mtime > local.stat().st_mtime):
        _backup_file(local)
        local.parent.mkdir(parents=True, exist_ok=True)
        if not json_file:
            shutil.copy2(repo, local)
            return "下载"
        data = _read_json(repo)
        dump_json(local, transform(data) if transform and data is not None else data)
        return "下载"
    if local_exists and (not repo_exists or local.stat().st_mtime >= repo.stat().st_mtime):
        repo.parent.mkdir(parents=True, exist_ok=True)
        if not json_file:
            shutil.copy2(local, repo)
            return "上传"
        data = _read_json(local)
        dump_json(repo, transform(data) if transform and data is not None else redact_value(data))
        return "上传"
    return "跳过"


def export_extensions(repo_dir: Path) -> list[dict[str, str]]:
    manifest = extensions_manifest()
    items: list[dict[str, str]] = []
    if manifest.is_file():
        raw = json.loads(manifest.read_text(encoding="utf-8"))
        if isinstance(raw, list):
            for entry in raw:
                ident = (entry.get("identifier") or {}).get("id") or entry.get("id")
                version = entry.get("version") or ""
                if ident:
                    items.append({"id": str(ident), "version": str(version)})
    dump_json(repo_dir / "extensions.json", items)
    return items


def sync_rules(repo_dir: Path) -> list[str]:
    local = rules_dir()
    remote = repo_dir / "rules"
    notes: list[str] = []
    files: set[Path] = set()
    if local.exists():
        files.update(path.relative_to(local) for path in local.rglob("*") if path.is_file())
    if remote.exists():
        files.update(path.relative_to(remote) for path in remote.rglob("*") if path.is_file())
    for rel in sorted(files):
        action = _merge_file(local / rel, remote / rel)
        if action != "跳过":
            notes.append(f"规则 {rel.as_posix()}：{action}")
    return notes


def sync_mcp(repo_dir: Path) -> str:
    local = next((path for path in mcp_candidates() if path.is_file()), mcp_candidates()[0])
    return _merge_file(local, repo_dir / "mcp.json", transform=sanitize_mcp)


def sync_settings(repo_dir: Path) -> list[str]:
    repo_dir.mkdir(parents=True, exist_ok=True)
    notes = [
        f"settings.json：{_merge_file(settings_path(), repo_dir / 'settings.json')}",
        f"keybindings.json：{_merge_file(keybindings_path(), repo_dir / 'keybindings.json')}",
        f"MCP：{sync_mcp(repo_dir)}",
    ]
    notes.extend(sync_rules(repo_dir))
    export_extensions(repo_dir)
    notes.append("已记录已安装扩展及版本。")
    cursor_user_dir().mkdir(parents=True, exist_ok=True)
    return notes
