from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class ProjectRecord:
    name: str
    path: str
    remote_url: str = ""
    last_sync_at: str = ""
    last_sync_result: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ProjectRecord":
        return cls(
            name=str(data.get("name") or ""),
            path=str(data.get("path") or ""),
            remote_url=str(data.get("remote_url") or ""),
            last_sync_at=str(data.get("last_sync_at") or ""),
            last_sync_result=str(data.get("last_sync_result") or ""),
        )


@dataclass
class FileChange:
    path: str
    status: str
    location: str


@dataclass
class SyncStatus:
    project_name: str
    project_path: str
    device_name: str
    git_available: bool
    is_repo: bool
    remote_url: str
    cloud_connected: bool
    branch: str
    local_change_count: int
    incoming_count: int
    outgoing_count: int
    conflict_count: int
    pending_delete_count: int
    last_sync_at: str
    local_changes: list[FileChange] = field(default_factory=list)
    incoming_changes: list[FileChange] = field(default_factory=list)
    conflicts: list[str] = field(default_factory=list)
    pending_deletes: list[str] = field(default_factory=list)
    message: str = ""


@dataclass
class BackupInfo:
    backup_id: str
    project_path: str
    created_at: str
    head: str
    branch: str
    backup_dir: str


@dataclass
class SyncResult:
    ok: bool
    action: str
    message: str
    backup_id: str = ""
    conflicts: list[str] = field(default_factory=list)
    blocked_secrets: list[str] = field(default_factory=list)
    pending_deletes: list[str] = field(default_factory=list)
    rolled_back: bool = False
