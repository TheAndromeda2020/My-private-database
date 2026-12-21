from __future__ import annotations

import json
import os
import socket
from pathlib import Path

from cursor_sync.models import ProjectRecord


def app_data_dir() -> Path:
    override = os.environ.get("CURSOR_SYNC_HOME")
    if override:
        return Path(override)
    appdata = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    return Path(appdata) / "CursorSync"


def local_data_dir() -> Path:
    override = os.environ.get("CURSOR_SYNC_LOCAL")
    if override:
        return Path(override)
    local = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(local) / "CursorSync"


def config_path() -> Path:
    return app_data_dir() / "config.json"


def backup_root() -> Path:
    return local_data_dir() / "backups"


def log_dir() -> Path:
    return local_data_dir() / "logs"


def device_name() -> str:
    return os.environ.get("CURSOR_SYNC_DEVICE") or socket.gethostname()


class AppConfig:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or config_path()
        self.projects: list[ProjectRecord] = []
        self.current_project: str = ""
        self.cloud_url: str = ""
        self.load()

    def load(self) -> None:
        if not self.path.exists():
            self.projects = []
            self.current_project = ""
            self.cloud_url = ""
            return
        data = json.loads(self.path.read_text(encoding="utf-8"))
        self.projects = [ProjectRecord.from_dict(item) for item in data.get("projects", [])]
        self.current_project = str(data.get("current_project") or "")
        self.cloud_url = str(data.get("cloud_url") or "")

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "current_project": self.current_project,
            "cloud_url": self.cloud_url,
            "projects": [item.to_dict() for item in self.projects],
        }
        self.path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    def find(self, path_or_name: str) -> ProjectRecord | None:
        needle = path_or_name.strip()
        resolved = str(Path(needle).expanduser().resolve()) if needle else ""
        for item in self.projects:
            if item.name == needle:
                return item
            try:
                if str(Path(item.path).resolve()) == resolved:
                    return item
            except OSError:
                if item.path == needle:
                    return item
        return None

    def upsert(self, record: ProjectRecord) -> ProjectRecord:
        existing = self.find(record.path) or self.find(record.name)
        if existing:
            existing.name = record.name or existing.name
            existing.path = record.path
            if record.remote_url:
                existing.remote_url = record.remote_url
            if record.last_sync_at:
                existing.last_sync_at = record.last_sync_at
            if record.last_sync_result:
                existing.last_sync_result = record.last_sync_result
            self.current_project = existing.path
            self.save()
            return existing
        self.projects.append(record)
        self.current_project = record.path
        self.save()
        return record

    def current(self) -> ProjectRecord | None:
        if self.current_project:
            found = self.find(self.current_project)
            if found:
                return found
        return self.projects[0] if self.projects else None

    def select(self, path_or_name: str) -> ProjectRecord | None:
        found = self.find(path_or_name)
        if found:
            self.current_project = found.path
            self.save()
        return found
