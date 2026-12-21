from __future__ import annotations

import json
import shutil
from datetime import datetime
from pathlib import Path

from cursor_sync.app_config import backup_root
from cursor_sync.git_runner import GitRunner
from cursor_sync.models import BackupInfo

SKIP_DIR_NAMES = {".git", "node_modules", ".venv", "venv", "__pycache__", "dist", "build"}


def _stamp() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S-%f")


def _project_key(project_path: Path) -> str:
    return project_path.name or "project"


def create_backup(project_path: str | Path, git: GitRunner | None = None) -> BackupInfo:
    root = Path(project_path).resolve()
    git = git or GitRunner()
    backup_id = f"{_project_key(root)}-{_stamp()}"
    target = backup_root() / backup_id
    files_dir = target / "files"
    files_dir.mkdir(parents=True, exist_ok=False)
    _copy_tree(root, files_dir)
    info = BackupInfo(
        backup_id=backup_id,
        project_path=str(root),
        created_at=datetime.now().isoformat(timespec="seconds"),
        head=git.head_sha(root) if git.is_repo(root) else "",
        branch=git.current_branch(root) if git.is_repo(root) else "",
        backup_dir=str(target),
    )
    (target / "meta.json").write_text(
        json.dumps(info.__dict__, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return info


def list_backups(project_path: str | Path | None = None) -> list[BackupInfo]:
    root = backup_root()
    if not root.exists():
        return []
    items: list[BackupInfo] = []
    for meta in sorted(root.glob("*/meta.json"), reverse=True):
        data = json.loads(meta.read_text(encoding="utf-8"))
        info = BackupInfo(**data)
        if project_path and Path(info.project_path).resolve() != Path(project_path).resolve():
            continue
        items.append(info)
    return items


def restore_backup(backup_id: str, git: GitRunner | None = None) -> BackupInfo:
    git = git or GitRunner()
    target = backup_root() / backup_id
    meta_path = target / "meta.json"
    if not meta_path.exists():
        raise FileNotFoundError(f"找不到备份：{backup_id}")
    info = BackupInfo(**json.loads(meta_path.read_text(encoding="utf-8")))
    project = Path(info.project_path)
    files_dir = target / "files"
    if git.is_repo(project):
        git.run(["merge", "--abort"], cwd=project, check=False)
        if info.head:
            git.run(["reset", "--hard", info.head], cwd=project)
    _restore_tree(files_dir, project)
    return info


def _copy_tree(source: Path, destination: Path) -> None:
    for item in source.iterdir():
        if item.name in SKIP_DIR_NAMES:
            continue
        dest = destination / item.name
        if item.is_dir():
            dest.mkdir(parents=True, exist_ok=True)
            _copy_tree(item, dest)
        elif item.is_file():
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(item, dest)


def _restore_tree(backup_files: Path, project: Path) -> None:
    existing = {
        path.relative_to(project)
        for path in project.rglob("*")
        if path.is_file() and ".git" not in path.parts
    }
    restored: set[Path] = set()
    for item in backup_files.rglob("*"):
        rel = item.relative_to(backup_files)
        dest = project / rel
        if item.is_dir():
            dest.mkdir(parents=True, exist_ok=True)
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(item, dest)
        restored.add(rel)
    for rel in existing - restored:
        target = project / rel
        if target.exists() and target.is_file():
            target.unlink()
