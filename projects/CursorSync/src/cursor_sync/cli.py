from __future__ import annotations

import argparse
import sys
from pathlib import Path

from cursor_sync.app_config import AppConfig, backup_root, config_path, device_name, log_dir
from cursor_sync.backup import list_backups, restore_backup
from cursor_sync.git_finder import find_git
from cursor_sync.project_scanner import scan_projects
from cursor_sync.sync_engine import SyncEngine


def _print(text: str = "") -> None:
    print(text)
    if getattr(sys, "frozen", False):
        path = log_dir() / "cli.log"
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(text + "\n")


def cmd_cloud(args: argparse.Namespace) -> int:
    from cursor_sync.full_sync import FullSync

    FullSync().set_cloud(args.url)
    _print(f"已设置云端仓库：{args.url}")
    return 0


def cmd_sync_all(_: argparse.Namespace) -> int:
    from cursor_sync.full_sync import FullSync

    import os

    os.environ["CURSOR_SYNC_GIT_INTERACTIVE"] = "1"
    return _print_result(FullSync().sync_all())


def cmd_doctor(_: argparse.Namespace) -> int:
    git = find_git()
    _print("Cursor Sync 环境检查")
    _print(f"当前设备：{device_name()}")
    _print(f"配置文件：{config_path()}")
    _print(f"备份目录：{backup_root()}")
    if git:
        _print(f"Git：已找到（{git}）")
    else:
        _print("Git：未找到。请安装 Git for Windows 或 GitHub Desktop。")
        return 1
    cursor_user = Path.home() / "AppData" / "Roaming" / "Cursor" / "User"
    _print(f"Cursor 用户目录：{'已找到' if cursor_user.exists() else '未找到'}（{cursor_user}）")
    return 0


def cmd_scan(_: argparse.Namespace) -> int:
    projects = scan_projects()
    if not projects:
        _print("没有扫描到可用的 Cursor 工程。用户主目录不会被当作工程。")
        return 0
    _print("扫描到以下工程：")
    for path in projects:
        _print(f"- {path}")
    return 0


def cmd_projects(_: argparse.Namespace) -> int:
    config = AppConfig()
    if not config.projects:
        _print("还没有添加工程。")
        return 0
    _print("已登记工程：")
    for item in config.projects:
        mark = "（当前）" if item.path == config.current_project else ""
        _print(f"- {item.name}{mark}")
        _print(f"  路径：{item.path}")
        _print(f"  远程：{item.remote_url or '未连接'}")
        _print(f"  最近同步：{item.last_sync_at or '尚未同步'}")
    return 0


def cmd_add(args: argparse.Namespace) -> int:
    engine = SyncEngine()
    record = engine.add_project(args.path, args.name)
    _print(f"已添加工程：{record.name}")
    _print(f"路径：{record.path}")
    return 0


def cmd_init(args: argparse.Namespace) -> int:
    result = SyncEngine().init_repo(args.path)
    _print(result.message)
    return 0 if result.ok else 1


def cmd_connect(args: argparse.Namespace) -> int:
    result = SyncEngine().connect_remote(args.remote, args.path)
    _print(result.message)
    return 0 if result.ok else 1


def _print_status(path: str | None) -> int:
    status = SyncEngine().status(path)
    _print(f"当前设备：{status.device_name}")
    _print(f"当前工程：{status.project_name}")
    _print(f"工程路径：{status.project_path}")
    _print(f"云端连接：{'已连接' if status.cloud_connected else '未连接'}")
    _print(f"远程地址：{status.remote_url or '未配置'}")
    _print(f"最近同步：{status.last_sync_at or '尚未同步'}")
    _print(f"本地修改文件数量：{status.local_change_count}")
    _print(f"云端待下载文件数量：{status.incoming_count}")
    _print(f"待上传提交相关文件数量：{status.outgoing_count}")
    _print(f"冲突文件数量：{status.conflict_count}")
    _print(f"云端待删除文件数量：{status.pending_delete_count}")
    if status.message:
        _print(status.message)
    if status.local_changes:
        _print("本地修改：")
        for item in status.local_changes:
            _print(f"  [{item.status}] {item.path}")
    if status.incoming_changes:
        _print("云端变化：")
        for item in status.incoming_changes:
            _print(f"  [{item.status}] {item.path}")
    if status.conflicts:
        _print("冲突文件：")
        for path in status.conflicts:
            _print(f"  {path}")
    if status.pending_deletes:
        _print("云端删除、本地仍保留的文件：")
        for path in status.pending_deletes:
            _print(f"  {path}")
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    return _print_status(args.path)


def _print_result(result) -> int:
    _print(result.message)
    if result.backup_id:
        _print(f"备份编号：{result.backup_id}")
    if result.blocked_secrets:
        _print("敏感文件：")
        for path in result.blocked_secrets:
            _print(f"  {path}")
    if result.conflicts:
        _print("冲突文件：")
        for path in result.conflicts:
            _print(f"  {path}")
    if result.pending_deletes:
        _print("待确认删除的文件：")
        for path in result.pending_deletes:
            _print(f"  {path}")
    if result.rolled_back:
        _print("工作区已恢复到操作前状态。")
    return 0 if result.ok else 1


def cmd_upload(args: argparse.Namespace) -> int:
    return _print_result(SyncEngine().upload(args.path))


def cmd_download(args: argparse.Namespace) -> int:
    return _print_result(SyncEngine().download(args.path, allow_deletes=args.allow_deletes))


def cmd_sync(args: argparse.Namespace) -> int:
    return _print_result(
        SyncEngine().sync(
            args.path,
            allow_deletes=args.allow_deletes,
            conflict_strategy=args.conflict_strategy,
        )
    )


def cmd_conflicts(args: argparse.Namespace) -> int:
    status = SyncEngine().status(args.path, fetch=False)
    if not status.conflicts:
        _print("当前没有冲突文件。")
        return 0
    _print("冲突文件：")
    for path in status.conflicts:
        _print(f"  {path}")
    _print("默认同步策略会停止并回滚。确认后可使用 --conflict-strategy keep-local 或 keep-remote。")
    return 1


def cmd_backups(args: argparse.Namespace) -> int:
    items = list_backups(args.path)
    if not items:
        _print("没有可用备份。")
        return 0
    _print("备份列表：")
    for item in items:
        _print(f"- {item.backup_id}  {item.created_at}  {item.project_path}")
    return 0


def cmd_restore(args: argparse.Namespace) -> int:
    info = restore_backup(args.backup_id)
    _print(f"已恢复备份：{info.backup_id}")
    _print(f"工程路径：{info.project_path}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="cursor-sync", description="Cursor Sync 工程同步工具")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("doctor", help="检查运行环境").set_defaults(func=cmd_doctor)
    cloud = sub.add_parser("cloud", help="设置云端私有仓库")
    cloud.add_argument("url")
    cloud.set_defaults(func=cmd_cloud)
    sub.add_parser("sync-all", help="同步工程、配置和对话").set_defaults(func=cmd_sync_all)
    sub.add_parser("scan", help="扫描 Cursor 工程").set_defaults(func=cmd_scan)
    sub.add_parser("projects", help="列出已登记工程").set_defaults(func=cmd_projects)

    add = sub.add_parser("add", help="登记工程")
    add.add_argument("path")
    add.add_argument("--name")
    add.set_defaults(func=cmd_add)

    init = sub.add_parser("init", help="初始化工程仓库")
    init.add_argument("path", nargs="?")
    init.set_defaults(func=cmd_init)

    connect = sub.add_parser("connect", help="连接远程仓库")
    connect.add_argument("path")
    connect.add_argument("remote")
    connect.set_defaults(func=cmd_connect)

    status = sub.add_parser("status", help="查看同步状态")
    status.add_argument("path", nargs="?")
    status.set_defaults(func=cmd_status)

    upload = sub.add_parser("upload", help="上传本地修改")
    upload.add_argument("path", nargs="?")
    upload.set_defaults(func=cmd_upload)

    download = sub.add_parser("download", help="下载云端修改")
    download.add_argument("path", nargs="?")
    download.add_argument("--allow-deletes", action="store_true")
    download.set_defaults(func=cmd_download)

    sync = sub.add_parser("sync", help="双向同步")
    sync.add_argument("path", nargs="?")
    sync.add_argument("--allow-deletes", action="store_true")
    sync.add_argument(
        "--conflict-strategy",
        choices=["abort", "keep-local", "keep-remote"],
        default="abort",
    )
    sync.set_defaults(func=cmd_sync)

    conflicts = sub.add_parser("conflicts", help="查看冲突")
    conflicts.add_argument("path", nargs="?")
    conflicts.set_defaults(func=cmd_conflicts)

    backups = sub.add_parser("backups", help="列出备份")
    backups.add_argument("path", nargs="?")
    backups.set_defaults(func=cmd_backups)

    restore = sub.add_parser("restore", help="恢复备份")
    restore.add_argument("backup_id")
    restore.set_defaults(func=cmd_restore)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except Exception as exc:
        _print(f"操作失败：{exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
