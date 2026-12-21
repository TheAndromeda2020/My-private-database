from __future__ import annotations

import os
import shutil
from pathlib import Path


def _existing(path: Path) -> str | None:
    if path.is_file():
        return str(path)
    return None


def find_git() -> str | None:
    override = os.environ.get("CURSOR_SYNC_GIT")
    if override and Path(override).is_file():
        return override

    which = shutil.which("git")
    if which:
        return which

    candidates: list[Path] = [
        Path(r"C:\Program Files\Git\cmd\git.exe"),
        Path(r"C:\Program Files\Git\bin\git.exe"),
        Path(r"C:\Program Files (x86)\Git\cmd\git.exe"),
        Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Git" / "cmd" / "git.exe",
    ]

    local_app = Path(os.environ.get("LOCALAPPDATA", ""))
    desktop_root = local_app / "GitHubDesktop"
    if desktop_root.is_dir():
        app_dirs = sorted(desktop_root.glob("app-*"), reverse=True)
        for app_dir in app_dirs:
            candidates.append(app_dir / "resources" / "app" / "git" / "cmd" / "git.exe")
            candidates.append(app_dir / "resources" / "app" / "git" / "mingw64" / "bin" / "git.exe")

    for candidate in candidates:
        found = _existing(candidate)
        if found:
            return found
    return None


def require_git() -> str:
    git = find_git()
    if not git:
        raise FileNotFoundError(
            "未找到 Git。请安装 Git for Windows，或安装 GitHub Desktop 后重试。"
        )
    return git
