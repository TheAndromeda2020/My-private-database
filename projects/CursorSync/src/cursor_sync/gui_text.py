from __future__ import annotations

from cursor_sync.models import SyncResult, SyncStatus


def cloud_label(status: SyncStatus | None) -> str:
    if status is None:
        return "未选择工程"
    if not status.remote_url:
        return "未连接"
    if status.cloud_connected:
        return "已连接"
    return "连接异常"


def status_cards(status: SyncStatus | None, device: str) -> dict[str, str]:
    if status is None:
        return {
            "device": device,
            "project": "未选择工程",
            "cloud": "未选择工程",
            "last_sync": "尚未同步",
            "local_changes": "0",
            "incoming": "0",
        }
    return {
        "device": status.device_name or device,
        "project": status.project_name or "未选择工程",
        "cloud": cloud_label(status),
        "last_sync": status.last_sync_at or "尚未同步",
        "local_changes": str(status.local_change_count),
        "incoming": str(status.incoming_count),
    }


def result_log_lines(result: SyncResult) -> list[str]:
    lines = [result.message]
    if result.backup_id:
        lines.append(f"备份编号：{result.backup_id}")
    if result.blocked_secrets:
        lines.append("敏感文件：")
        lines.extend(f"  {path}" for path in result.blocked_secrets)
    if result.conflicts:
        lines.append("冲突文件：")
        lines.extend(f"  {path}" for path in result.conflicts)
    if result.pending_deletes:
        lines.append("待确认删除的文件：")
        lines.extend(f"  {path}" for path in result.pending_deletes)
    if result.rolled_back:
        lines.append("工作区已恢复到操作前状态。")
    return lines
