from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass
from pathlib import Path

from cursor_sync.git_finder import require_git


class GitError(RuntimeError):
    def __init__(self, message: str, stdout: str = "", stderr: str = "", code: int = 1) -> None:
        super().__init__(message)
        self.stdout = stdout
        self.stderr = stderr
        self.code = code


@dataclass
class GitOutput:
    code: int
    stdout: str
    stderr: str

    @property
    def text(self) -> str:
        return (self.stdout or self.stderr).strip()


class GitRunner:
    def __init__(self, git_exe: str | None = None) -> None:
        self.git_exe = git_exe or require_git()

    def run(
        self,
        args: list[str],
        cwd: str | Path | None = None,
        check: bool = True,
        extra_env: dict[str, str] | None = None,
    ) -> GitOutput:
        env = os.environ.copy()
        interactive = os.environ.get("CURSOR_SYNC_GIT_INTERACTIVE") == "1"
        env["GIT_TERMINAL_PROMPT"] = "1" if interactive else "0"
        env["GCM_INTERACTIVE"] = "auto" if interactive else "never"
        env["LC_ALL"] = "C"
        if extra_env:
            env.update(extra_env)
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            completed = subprocess.run(
                [self.git_exe, *args],
                cwd=str(cwd) if cwd else None,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=env,
                creationflags=creationflags,
                timeout=180 if os.environ.get("CURSOR_SYNC_GIT_INTERACTIVE") == "1" else 90,
            )
        except subprocess.TimeoutExpired as exc:
            raise GitError("连接 GitHub 超时。请检查网络，并确认本机已经登录 GitHub。") from exc
        output = GitOutput(completed.returncode, completed.stdout, completed.stderr)
        if check and completed.returncode != 0:
            detail = (completed.stderr or completed.stdout).strip()
            raise GitError(
                f"Git 命令失败：git {' '.join(args)}\n{detail}",
                stdout=completed.stdout,
                stderr=completed.stderr,
                code=completed.returncode,
            )
        return output

    def is_repo(self, path: str | Path) -> bool:
        result = self.run(["rev-parse", "--is-inside-work-tree"], cwd=path, check=False)
        return result.code == 0 and result.stdout.strip() == "true"

    def current_branch(self, path: str | Path) -> str:
        result = self.run(["rev-parse", "--abbrev-ref", "HEAD"], cwd=path, check=False)
        branch = result.stdout.strip()
        if result.code != 0 or not branch or branch == "HEAD":
            return "main"
        return branch

    def head_sha(self, path: str | Path) -> str:
        result = self.run(["rev-parse", "HEAD"], cwd=path, check=False)
        if result.code != 0:
            return ""
        return result.stdout.strip()

    def remote_url(self, path: str | Path, name: str = "origin") -> str:
        result = self.run(["remote", "get-url", name], cwd=path, check=False)
        if result.code != 0:
            return ""
        return result.stdout.strip()

    def has_commits(self, path: str | Path) -> bool:
        result = self.run(["rev-parse", "--verify", "HEAD"], cwd=path, check=False)
        return result.code == 0
