from __future__ import annotations

import json
import shutil
from pathlib import Path

from cursor_sync.app_config import AppConfig, device_name, local_data_dir
from cursor_sync.chat_sync import ChatSyncError, acquire_lock, export_chats, import_chats, release_lock
from cursor_sync.cursor_process import cursor_is_running
from cursor_sync.git_runner import GitRunner
from cursor_sync.ignore_rules import ensure_gitignore
from cursor_sync.models import SyncResult
from cursor_sync.secret_scan import is_sensitive_filename, scan_project
from cursor_sync.settings_sync import sync_settings

SKIP_NAMES = {".git", "node_modules", ".venv", "venv", "__pycache__", "dist", "build"}
SKIP_SUFFIXES = {".vscdb", ".vscdb-shm", ".vscdb-wal", ".sqlite", ".sqlite3"}


def cloud_dir() -> Path:
    return local_data_dir() / "cloud"


class FullSync:
    def __init__(self, git: GitRunner | None = None, config: AppConfig | None = None) -> None:
        self.git = git or GitRunner()
        self.config = config or AppConfig()

    def set_cloud(self, url: str) -> None:
        self.config.cloud_url = url.strip()
        self.config.save()

    def sync_all(self) -> SyncResult:
        if not self.config.cloud_url:
            return SyncResult(False, "sync-all", "请先设置 GitHub 私有仓库地址。")
        notes: list[str] = []
        try:
            self._ensure_cloud()
            root = cloud_dir()
            self._pull(root)
            notes.extend(sync_settings(root / "cursor-profile"))
            notes.extend(self._sync_projects(root))
            chat_note = self._sync_chats(root, push=False)
            notes.append(chat_note)
            blocked = scan_project(root)
            if blocked:
                return SyncResult(False, "sync-all", "云端同步目录中发现敏感文件，已停止推送。", blocked_secrets=blocked)
            self._commit_push(root)
            result = SyncResult(True, "sync-all", "全部同步完成。\n" + "\n".join(notes))
            self._write_log(result.message)
            return result
        except ChatSyncError as exc:
            result = SyncResult(False, "sync-all", str(exc))
            self._write_log(result.message)
            return result
        except Exception as exc:
            result = SyncResult(False, "sync-all", f"全部同步失败：{exc}")
            self._write_log(result.message)
            return result

    def _write_log(self, message: str) -> None:
        from cursor_sync.app_config import log_dir

        path = log_dir() / "app.log"
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(message.rstrip() + "\n")

    def _ensure_cloud(self) -> None:
        root = cloud_dir()
        url = self.config.cloud_url
        root.parent.mkdir(parents=True, exist_ok=True)
        if not root.exists() or not self.git.is_repo(root):
            empty = (not root.exists()) or (root.is_dir() and not any(root.iterdir()))
            if empty and url:
                cloned = self.git.run(["clone", url, str(root)], check=False)
                if cloned.code != 0:
                    root.mkdir(parents=True, exist_ok=True)
                    self.git.run(["init", "-b", "main"], cwd=root)
                    self.git.run(["remote", "add", "origin", url], cwd=root)
            else:
                root.mkdir(parents=True, exist_ok=True)
                self.git.run(["init", "-b", "main"], cwd=root)
                if url and not self.git.remote_url(root):
                    self.git.run(["remote", "add", "origin", url], cwd=root)
        elif url and not self.git.remote_url(root):
            self.git.run(["remote", "add", "origin", url], cwd=root)
        self._identity(root)
        ensure_gitignore(root)
        gitignore = root / ".gitignore"
        extra = "\nlocal-paths.json\n*.vscdb\n*.vscdb-wal\n*.vscdb-shm\n"
        text = gitignore.read_text(encoding="utf-8")
        if "local-paths.json" not in text:
            gitignore.write_text(text + extra, encoding="utf-8")

    def _pull(self, root: Path) -> None:
        if not self.git.remote_url(root):
            return
        fetched = self.git.run(["fetch", "origin"], cwd=root, check=False)
        if fetched.code != 0:
            listed = self.git.run(["ls-remote", "origin"], cwd=root, check=False)
            if listed.code == 0 and not listed.stdout.strip():
                return
            detail = (fetched.stderr or fetched.stdout or listed.stderr).strip()
            if "Could not connect" in detail or "Failed to connect" in detail:
                raise RuntimeError("无法连接 GitHub。请检查网络后重试。")
            if "Authentication failed" in detail or "could not read Username" in detail or "terminal prompts disabled" in detail:
                raise RuntimeError("GitHub 登录失败。请先在本机登录 GitHub，再重新同步。")
            if "Repository not found" in detail:
                raise RuntimeError("找不到这个 GitHub 仓库。请确认地址正确，并且仓库是你有权限的私有仓库。")
            raise RuntimeError("获取云端失败：" + detail)
        branch = self.git.current_branch(root)
        remote_ref = self.git.run(["rev-parse", "--verify", f"origin/{branch}"], cwd=root, check=False)
        if remote_ref.code != 0:
            return
        if not self.git.has_commits(root):
            self.git.run(["checkout", "-B", branch, f"origin/{branch}"], cwd=root)
            return
        merged = self.git.run(["merge", "--no-edit", f"origin/{branch}"], cwd=root, check=False)
        if merged.code != 0:
            self.git.run(["merge", "--abort"], cwd=root, check=False)
            raise RuntimeError("云端与本地同步目录发生冲突，已停止，没有覆盖文件。")

    def _sync_projects(self, root: Path) -> list[str]:
        notes: list[str] = []
        manifest_path = root / "manifest.json"
        manifest = {"projects": []}
        if manifest_path.is_file():
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        known = {item.get("folder"): item for item in manifest.get("projects", []) if item.get("folder")}
        paths = self._local_paths(root)
        for project in self.config.projects:
            folder = f"projects/{_safe(project.name)}"
            self._mirror(Path(project.path), root / folder)
            paths[project.name] = project.path
            known[folder] = {"name": project.name, "folder": folder}
            notes.append(f"工程 {project.name} 已写入同步目录。")
        for folder, item in known.items():
            name = item.get("name") or Path(folder).name
            local = Path(paths.get(name) or "")
            source = root / folder
            if not source.exists():
                continue
            local_text = paths.get(name) or ""
            local = Path(local_text) if local_text else Path()
            if not local_text or not local.exists():
                local = source
                paths[name] = str(local)
                notes.append(f"工程 {name} 已放到 {local}")
            elif local.resolve() != source.resolve():
                notes.append(f"工程 {name} 已保留本地文件，并写入同步目录。")
            else:
                notes.append(f"工程 {name} 使用同步目录中的文件。")
            if not self.config.find(name):
                self.config.upsert(self.config.find(str(local)) or _record(name, str(local)))
        manifest["projects"] = list(known.values())
        manifest["device"] = device_name()
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        (root / "local-paths.json").write_text(json.dumps(paths, ensure_ascii=False, indent=2), encoding="utf-8")
        return notes

    def _sync_chats(self, root: Path, push: bool = True) -> str:
        profile = root / "cursor-profile"
        profile.mkdir(parents=True, exist_ok=True)
        if cursor_is_running():
            return "Cursor 正在运行，本次不同步对话数据库。请完全退出 Cursor 后再同步对话。"
        acquire_lock(profile)
        try:
            self._commit_push(root)
            exported = export_chats(profile)
            imported = import_chats(profile)
        finally:
            release_lock(profile)
            if push:
                self._commit_push(root)
        return (
            f"对话导出 {exported['exported']} 条，跳过重复 {exported['skipped']} 条；"
            f"导入 {imported['imported']} 条，跳过重复 {imported['skipped']} 条。"
        )

    def _commit_push(self, root: Path) -> None:
        self.git.run(["add", "-A"], cwd=root)
        staged = self.git.run(["diff", "--cached", "--name-only"], cwd=root).stdout.strip()
        if staged or not self.git.has_commits(root):
            if not staged:
                self.git.run(["commit", "--allow-empty", "-m", "Cursor Sync: 初始化云端同步目录"], cwd=root)
            else:
                self.git.run(["commit", "-m", f"Cursor Sync: {device_name()} 全部同步"], cwd=root)
        if self.git.remote_url(root):
            branch = self.git.current_branch(root)
            pushed = self.git.run(["push", "-u", "origin", f"HEAD:{branch}"], cwd=root, check=False)
            if pushed.code != 0:
                detail = (pushed.stderr or pushed.stdout).strip()
                if "could not read Username" in detail or "Authentication failed" in detail or "terminal prompts disabled" in detail:
                    raise RuntimeError("GitHub 登录失败。请先在本机登录 GitHub，再重新同步。")
                if "Could not connect" in detail or "Failed to connect" in detail:
                    raise RuntimeError("无法连接 GitHub。请检查网络后重试。")
                raise RuntimeError("推送到 GitHub 失败：" + detail)

    def _mirror(self, source: Path, destination: Path) -> None:
        if not source.exists():
            return
        destination.mkdir(parents=True, exist_ok=True)
        for item in source.rglob("*"):
            if any(part in SKIP_NAMES for part in item.parts):
                continue
            if item.is_dir():
                continue
            if is_sensitive_filename(item.name) or item.suffix.lower() in SKIP_SUFFIXES:
                continue
            rel = item.relative_to(source)
            target = destination / rel
            if target.exists() and target.stat().st_mtime >= item.stat().st_mtime and target.stat().st_size == item.stat().st_size:
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(item, target)

    def _local_paths(self, root: Path) -> dict[str, str]:
        path = root / "local-paths.json"
        if path.is_file():
            return json.loads(path.read_text(encoding="utf-8"))
        return {}

    def _identity(self, root: Path) -> None:
        name = self.git.run(["config", "user.name"], cwd=root, check=False).stdout.strip()
        email = self.git.run(["config", "user.email"], cwd=root, check=False).stdout.strip()
        if not name:
            self.git.run(["config", "user.name", "Cursor Sync"], cwd=root)
        if not email:
            self.git.run(["config", "user.email", "cursor-sync@local"], cwd=root)


def _safe(name: str) -> str:
    cleaned = "".join(ch if ch.isalnum() or ch in "-_." else "-" for ch in name).strip("-")
    return cleaned or "project"


def _record(name: str, path: str):
    from cursor_sync.models import ProjectRecord

    return ProjectRecord(name=name, path=path)
