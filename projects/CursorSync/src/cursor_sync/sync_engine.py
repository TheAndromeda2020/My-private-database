from __future__ import annotations

from datetime import datetime
from pathlib import Path

from cursor_sync.app_config import AppConfig, device_name
from cursor_sync.backup import create_backup, restore_backup
from cursor_sync.git_finder import find_git
from cursor_sync.git_runner import GitError, GitRunner
from cursor_sync.ignore_rules import ensure_gitignore
from cursor_sync.models import FileChange, ProjectRecord, SyncResult, SyncStatus
from cursor_sync.project_scanner import is_forbidden_project
from cursor_sync.secret_scan import scan_project


class SyncEngine:
    def __init__(self, git: GitRunner | None = None, config: AppConfig | None = None) -> None:
        self.git = git or GitRunner()
        self.config = config or AppConfig()

    def resolve_project(self, path_or_name: str | None) -> ProjectRecord:
        if path_or_name:
            found = self.config.find(path_or_name)
            if found:
                return found
            path = Path(path_or_name).expanduser().resolve()
            return ProjectRecord(name=path.name, path=str(path))
        current = self.config.current()
        if not current:
            raise FileNotFoundError("还没有选择工程。请先执行 add 或 scan。")
        return current

    def add_project(self, path: str, name: str | None = None) -> ProjectRecord:
        project_path = Path(path).expanduser().resolve()
        if not project_path.is_dir():
            raise FileNotFoundError(f"工程目录不存在：{project_path}")
        if is_forbidden_project(project_path):
            raise ValueError(f"出于安全考虑，不能把该目录作为同步工程：{project_path}")
        record = ProjectRecord(name=name or project_path.name, path=str(project_path))
        return self.config.upsert(record)

    def init_repo(self, path_or_name: str | None = None) -> SyncResult:
        project = self.resolve_project(path_or_name)
        root = Path(project.path)
        if is_forbidden_project(root):
            return SyncResult(False, "init", f"出于安全考虑，不能初始化该目录：{root}")
        if not self.git.is_repo(root):
            self.git.run(["init", "-b", "main"], cwd=root)
        self._ensure_identity(root)
        ensure_gitignore(root)
        if self._has_worktree_changes(root) or not self.git.has_commits(root):
            self._commit_all(root, "Cursor Sync: 初始提交")
        self.config.upsert(project)
        return SyncResult(True, "init", f"已初始化工程仓库：{root}")

    def connect_remote(self, remote_url: str, path_or_name: str | None = None) -> SyncResult:
        project = self.resolve_project(path_or_name)
        root = Path(project.path)
        if not self.git.is_repo(root):
            init_result = self.init_repo(str(root))
            if not init_result.ok:
                return init_result
        existing = self.git.remote_url(root)
        if existing and existing != remote_url:
            return SyncResult(
                False,
                "connect",
                f"该工程已连接其他远程地址：{existing}。如需更换，请先手动确认。",
            )
        if not existing:
            self.git.run(["remote", "add", "origin", remote_url], cwd=root)
        fetch = self.git.run(["fetch", "origin"], cwd=root, check=False)
        project.remote_url = remote_url
        self.config.upsert(project)
        if fetch.code != 0 and "couldn't find remote ref" not in (fetch.stderr + fetch.stdout).lower():
            # 空仓库或尚未推送时，fetch 失败是可接受的。
            if "does not appear to be a git repository" in (fetch.stderr + fetch.stdout).lower():
                return SyncResult(False, "connect", f"无法连接远程仓库：{fetch.text}")
        private_hint = ""
        if "github.com" in remote_url.lower() and "github.com" in remote_url.lower():
            private_hint = " 请确认该 GitHub 仓库为私有仓库。"
        return SyncResult(True, "connect", f"已连接远程仓库：{remote_url}.{private_hint}")

    def status(self, path_or_name: str | None = None, fetch: bool = True) -> SyncStatus:
        project = self.resolve_project(path_or_name)
        root = Path(project.path)
        git_available = find_git() is not None
        is_repo = self.git.is_repo(root) if root.exists() else False
        remote = self.git.remote_url(root) if is_repo else project.remote_url
        branch = self.git.current_branch(root) if is_repo else ""
        local_changes: list[FileChange] = []
        incoming: list[FileChange] = []
        conflicts: list[str] = []
        pending_deletes: list[str] = []
        outgoing_count = 0
        cloud_connected = False
        message = ""

        if is_repo:
            local_changes = self._local_changes(root)
            conflicts = self._conflict_files(root)
            if remote and fetch:
                fetched = self.git.run(["fetch", "origin"], cwd=root, check=False)
                cloud_connected = fetched.code == 0 or self._remote_branch_exists(root, branch)
                if fetched.code != 0 and not cloud_connected:
                    message = "已配置远程仓库，但当前无法获取云端状态。"
            elif remote:
                cloud_connected = True
            if cloud_connected and self._remote_branch_exists(root, branch):
                incoming = self._diff_changes(root, f"HEAD...origin/{branch}", "cloud")
                outgoing = self._diff_changes(root, f"origin/{branch}...HEAD", "local")
                outgoing_count = len(outgoing)
                pending_deletes = self._pending_deletes(root, branch)
            elif self.git.has_commits(root):
                outgoing_count = 1 if not remote else outgoing_count

        return SyncStatus(
            project_name=project.name,
            project_path=str(root),
            device_name=device_name(),
            git_available=git_available,
            is_repo=is_repo,
            remote_url=remote,
            cloud_connected=cloud_connected,
            branch=branch,
            local_change_count=len(local_changes),
            incoming_count=len(incoming),
            outgoing_count=outgoing_count,
            conflict_count=len(conflicts),
            pending_delete_count=len(pending_deletes),
            last_sync_at=project.last_sync_at,
            local_changes=local_changes,
            incoming_changes=incoming,
            conflicts=conflicts,
            pending_deletes=pending_deletes,
            message=message,
        )

    def upload(self, path_or_name: str | None = None) -> SyncResult:
        return self._run_guarded("upload", path_or_name, self._upload)

    def download(
        self,
        path_or_name: str | None = None,
        allow_deletes: bool = False,
    ) -> SyncResult:
        return self._run_guarded(
            "download",
            path_or_name,
            lambda project: self._download(project, allow_deletes=allow_deletes),
        )

    def sync(
        self,
        path_or_name: str | None = None,
        allow_deletes: bool = False,
        conflict_strategy: str = "abort",
    ) -> SyncResult:
        return self._run_guarded(
            "sync",
            path_or_name,
            lambda project: self._sync(
                project,
                allow_deletes=allow_deletes,
                conflict_strategy=conflict_strategy,
            ),
        )

    def _run_guarded(self, action: str, path_or_name: str | None, worker) -> SyncResult:
        project = self.resolve_project(path_or_name)
        root = Path(project.path)
        if not root.is_dir():
            return SyncResult(False, action, f"工程目录不存在：{root}")
        if not self.git.is_repo(root):
            return SyncResult(False, action, "工程尚未初始化 Git 仓库，请先执行 init。")
        backup = create_backup(root, self.git)
        try:
            result = worker(project)
            result.backup_id = backup.backup_id
            if result.ok:
                project.last_sync_at = datetime.now().isoformat(timespec="seconds")
                project.last_sync_result = result.message
                self.config.upsert(project)
                return result
            restore_backup(backup.backup_id, self.git)
            result.rolled_back = True
            result.message = result.message + " 已回滚到同步前备份。"
            return result
        except Exception as exc:
            restore_backup(backup.backup_id, self.git)
            return SyncResult(
                False,
                action,
                f"{action} 失败：{exc} 已回滚到同步前备份。",
                backup_id=backup.backup_id,
                rolled_back=True,
            )

    def _upload(self, project: ProjectRecord) -> SyncResult:
        root = Path(project.path)
        blocked = self._guard_secrets(root)
        if blocked:
            return SyncResult(False, "upload", "发现敏感文件，已停止上传。", blocked_secrets=blocked)
        self._ensure_identity(root)
        ensure_gitignore(root)
        self._commit_all(root, f"Cursor Sync: {device_name()} 上传")
        remote = self.git.remote_url(root)
        if not remote:
            return SyncResult(False, "upload", "尚未连接远程仓库，请先执行 connect。")
        if self.config.cloud_url and remote.rstrip("/") == self.config.cloud_url.rstrip("/"):
            return SyncResult(False, "upload", "这个地址是同步仓库，请改用“同步全部”，不要把工程历史直接推上去。")
        self.git.run(["fetch", "origin"], cwd=root, check=False)
        branch = self.git.current_branch(root)
        if self._remote_branch_exists(root, branch) and self._is_behind(root, branch):
            return SyncResult(False, "upload", "云端有新的提交，请先下载或执行双向同步。")
        self.git.run(["push", "-u", "origin", f"HEAD:{branch}"], cwd=root)
        return SyncResult(True, "upload", "上传完成。")

    def _download(self, project: ProjectRecord, allow_deletes: bool) -> SyncResult:
        root = Path(project.path)
        if self._has_worktree_changes(root):
            return SyncResult(False, "download", "本地有未提交修改，请先上传或同步，避免覆盖本地文件。")
        remote = self.git.remote_url(root)
        if not remote:
            return SyncResult(False, "download", "尚未连接远程仓库，请先执行 connect。")
        if self.config.cloud_url and remote.rstrip("/") == self.config.cloud_url.rstrip("/"):
            return SyncResult(False, "download", "这个地址是同步仓库，请改用“同步全部”，不要把同步仓库直接下载进工程。")
        self.git.run(["fetch", "origin"], cwd=root)
        branch = self.git.current_branch(root)
        if not self._remote_branch_exists(root, branch):
            return SyncResult(False, "download", "云端还没有可下载的提交。")
        pending_deletes = self._pending_deletes(root, branch)
        if pending_deletes and not allow_deletes:
            return SyncResult(
                False,
                "download",
                "云端删除了本地仍存在的文件。为避免静默删除，已停止下载。确认后可使用 --allow-deletes。",
                pending_deletes=pending_deletes,
            )
        if self._is_ahead(root, branch) and not self._is_behind(root, branch):
            return SyncResult(False, "download", "本地有尚未上传的提交，请改用双向同步。")
        if self._is_ahead(root, branch) and self._is_behind(root, branch):
            return SyncResult(False, "download", "本地和云端都有新提交，请改用双向同步。")
        self.git.run(["merge", "--ff-only", f"origin/{branch}"], cwd=root)
        return SyncResult(True, "download", "下载完成。")

    def _sync(
        self,
        project: ProjectRecord,
        allow_deletes: bool,
        conflict_strategy: str,
    ) -> SyncResult:
        root = Path(project.path)
        blocked = self._guard_secrets(root)
        if blocked:
            return SyncResult(False, "sync", "发现敏感文件，已停止同步。", blocked_secrets=blocked)
        self._ensure_identity(root)
        ensure_gitignore(root)
        self._commit_all(root, f"Cursor Sync: {device_name()} 同步")
        remote = self.git.remote_url(root)
        if not remote:
            return SyncResult(False, "sync", "尚未连接远程仓库，请先执行 connect。")
        if self.config.cloud_url and remote.rstrip("/") == self.config.cloud_url.rstrip("/"):
            return SyncResult(False, "sync", "这个地址是同步仓库，请改用“同步全部”，不要把工程历史直接推上去。")
        fetch = self.git.run(["fetch", "origin"], cwd=root, check=False)
        branch = self.git.current_branch(root)
        if fetch.code != 0 and not self._remote_branch_exists(root, branch):
            # 空远程：直接推送本地提交。
            self.git.run(["push", "-u", "origin", f"HEAD:{branch}"], cwd=root)
            return SyncResult(True, "sync", "云端为空，已完成本地上传。")
        if self._remote_branch_exists(root, branch):
            pending_deletes = self._pending_deletes(root, branch)
            if pending_deletes and not allow_deletes:
                return SyncResult(
                    False,
                    "sync",
                    "云端删除了本地仍存在的文件。为避免静默删除，已停止同步。确认后可使用 --allow-deletes。",
                    pending_deletes=pending_deletes,
                )
            merge_args = ["merge", "--no-edit", f"origin/{branch}"]
            if conflict_strategy == "keep-local":
                merge_args = ["merge", "--no-edit", "-X", "ours", f"origin/{branch}"]
            elif conflict_strategy == "keep-remote":
                merge_args = ["merge", "--no-edit", "-X", "theirs", f"origin/{branch}"]
            elif conflict_strategy != "abort":
                return SyncResult(False, "sync", f"不支持的冲突策略：{conflict_strategy}")
            merged = self.git.run(merge_args, cwd=root, check=False)
            if merged.code != 0:
                conflicts = self._conflict_files(root)
                self.git.run(["merge", "--abort"], cwd=root, check=False)
                return SyncResult(
                    False,
                    "sync",
                    "检测到冲突，已停止同步，没有覆盖任何一方的文件。",
                    conflicts=conflicts,
                )
        self.git.run(["push", "-u", "origin", f"HEAD:{branch}"], cwd=root)
        return SyncResult(True, "sync", "双向同步完成。")

    def _guard_secrets(self, root: Path) -> list[str]:
        return scan_project(root)

    def _ensure_identity(self, root: Path) -> None:
        name = self.git.run(["config", "user.name"], cwd=root, check=False).stdout.strip()
        email = self.git.run(["config", "user.email"], cwd=root, check=False).stdout.strip()
        if not name:
            self.git.run(["config", "user.name", "Cursor Sync"], cwd=root)
        if not email:
            self.git.run(["config", "user.email", "cursor-sync@local"], cwd=root)

    def _commit_all(self, root: Path, message: str) -> bool:
        self.git.run(["add", "-A"], cwd=root)
        staged = self.git.run(["diff", "--cached", "--name-only"], cwd=root).stdout.strip()
        if not staged and self.git.has_commits(root):
            return False
        if not staged and not self.git.has_commits(root):
            # 允许空仓库先留下一次空提交，便于后续连接远程。
            self.git.run(["commit", "--allow-empty", "-m", message], cwd=root)
            return True
        self.git.run(["commit", "-m", message], cwd=root)
        return True

    def _has_worktree_changes(self, root: Path) -> bool:
        return bool(self.git.run(["status", "--porcelain"], cwd=root).stdout.strip())

    def _local_changes(self, root: Path) -> list[FileChange]:
        output = self.git.run(["status", "--porcelain"], cwd=root).stdout.splitlines()
        changes: list[FileChange] = []
        for line in output:
            if not line.strip():
                continue
            status = line[:2].strip() or line[:2]
            path = line[3:].strip()
            changes.append(FileChange(path=path, status=status, location="local"))
        return changes

    def _conflict_files(self, root: Path) -> list[str]:
        output = self.git.run(["diff", "--name-only", "--diff-filter=U"], cwd=root, check=False)
        return [line.strip() for line in output.stdout.splitlines() if line.strip()]

    def _remote_branch_exists(self, root: Path, branch: str) -> bool:
        result = self.git.run(["rev-parse", "--verify", f"origin/{branch}"], cwd=root, check=False)
        return result.code == 0

    def _is_behind(self, root: Path, branch: str) -> bool:
        result = self.git.run(
            ["rev-list", "--count", f"HEAD..origin/{branch}"],
            cwd=root,
            check=False,
        )
        return result.code == 0 and result.stdout.strip() not in {"", "0"}

    def _is_ahead(self, root: Path, branch: str) -> bool:
        result = self.git.run(
            ["rev-list", "--count", f"origin/{branch}..HEAD"],
            cwd=root,
            check=False,
        )
        return result.code == 0 and result.stdout.strip() not in {"", "0"}

    def _pending_deletes(self, root: Path, branch: str) -> list[str]:
        result = self.git.run(
            ["diff", "--diff-filter=D", "--name-only", f"HEAD...origin/{branch}"],
            cwd=root,
            check=False,
        )
        deletes: list[str] = []
        for line in result.stdout.splitlines():
            rel = line.strip()
            if rel and (root / rel).exists():
                deletes.append(rel)
        return deletes

    def _diff_changes(self, root: Path, rev_range: str, location: str) -> list[FileChange]:
        result = self.git.run(["diff", "--name-status", rev_range], cwd=root, check=False)
        changes: list[FileChange] = []
        for line in result.stdout.splitlines():
            parts = line.split("\t")
            if len(parts) < 2:
                continue
            changes.append(FileChange(path=parts[-1], status=parts[0], location=location))
        return changes
