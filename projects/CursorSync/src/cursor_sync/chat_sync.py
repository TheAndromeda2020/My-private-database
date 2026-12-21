from __future__ import annotations

import hashlib
import json
import shutil
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

from cursor_sync.app_config import backup_root, device_name
from cursor_sync.cursor_paths import global_db_path, transcript_root
from cursor_sync.cursor_process import cursor_is_running
from cursor_sync.redact import redact_text, redact_value

LOCK_NAME = "chat.lock"
LOCK_MINUTES = 15


class ChatSyncError(RuntimeError):
    pass


def _require_cursor_quit() -> None:
    if cursor_is_running():
        raise ChatSyncError("Cursor 仍在运行。请完全退出 Cursor 后再迁移对话。")


def backup_database() -> Path | None:
    source = global_db_path()
    if not source.is_file():
        return None
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    target = backup_root() / "chats" / f"state-{stamp}.vscdb"
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, target)
    for suffix in ("-wal", "-shm"):
        extra = Path(str(source) + suffix)
        if extra.exists():
            shutil.copy2(extra, Path(str(target) + suffix))
    return target


def _connect(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(str(path))


def _composer_ids(con: sqlite3.Connection) -> set[str]:
    tables = {row[0] for row in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    ids: set[str] = set()
    if "composerHeaders" in tables:
        ids.update(row[0] for row in con.execute("SELECT composerId FROM composerHeaders"))
    if "cursorDiskKV" in tables:
        for (key,) in con.execute("SELECT key FROM cursorDiskKV WHERE key LIKE 'composerData:%'"):
            ids.add(key.split(":", 1)[1])
    return ids


def export_chats(repo_dir: Path) -> dict[str, int]:
    _require_cursor_quit()
    backup_database()
    chat_dir = repo_dir / "chats"
    composer_dir = chat_dir / "composers"
    composer_dir.mkdir(parents=True, exist_ok=True)
    exported = 0
    skipped = 0
    db = global_db_path()
    if db.is_file():
        con = _connect(db)
        try:
            tables = {row[0] for row in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if "composerHeaders" in tables:
                headers = []
                for row in con.execute(
                    "SELECT composerId, workspaceId, createdAt, lastUpdatedAt, isArchived, isSubagent, value FROM composerHeaders"
                ):
                    headers.append(
                        {
                            "composerId": row[0],
                            "workspaceId": row[1],
                            "createdAt": row[2],
                            "lastUpdatedAt": row[3],
                            "isArchived": row[4],
                            "isSubagent": row[5],
                            "value": redact_text(row[6] or ""),
                        }
                    )
                (chat_dir / "headers.json").write_text(
                    json.dumps(headers, ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
            if "cursorDiskKV" in tables:
                for key, value in con.execute("SELECT key, value FROM cursorDiskKV WHERE key LIKE 'composerData:%'"):
                    composer_id = key.split(":", 1)[1]
                    target = composer_dir / f"{composer_id}.json"
                    if target.exists():
                        skipped += 1
                        continue
                    text = value.decode("utf-8", errors="replace") if isinstance(value, bytes) else str(value)
                    try:
                        payload = redact_value(json.loads(text))
                        target.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
                    except json.JSONDecodeError:
                        target.write_text(redact_text(text), encoding="utf-8")
                    exported += 1
        finally:
            con.close()
    transcript_dir = chat_dir / "transcripts"
    root = transcript_root()
    if root.exists():
        for source in root.glob("**/agent-transcripts/**/*.jsonl"):
            rel = source.relative_to(root)
            target = transcript_dir / rel
            if target.exists():
                if _sha(source) == _sha(target):
                    skipped += 1
                    continue
                target = target.with_name(f"{target.stem}.conflict-{device_name()}{target.suffix}")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(redact_text(source.read_text(encoding="utf-8", errors="replace")), encoding="utf-8")
            exported += 1
    return {"exported": exported, "skipped": skipped}


def import_chats(repo_dir: Path) -> dict[str, int]:
    _require_cursor_quit()
    backup = backup_database()
    imported = 0
    skipped = 0
    db = global_db_path()
    db.parent.mkdir(parents=True, exist_ok=True)
    composer_dir = repo_dir / "chats" / "composers"
    headers_path = repo_dir / "chats" / "headers.json"
    try:
        con = _connect(db)
        try:
            con.execute("CREATE TABLE IF NOT EXISTS cursorDiskKV (key TEXT PRIMARY KEY, value BLOB)")
            con.execute(
                """CREATE TABLE IF NOT EXISTS composerHeaders (
                    composerId TEXT PRIMARY KEY, workspaceId TEXT, createdAt INTEGER,
                    lastUpdatedAt INTEGER, isArchived INTEGER, isSubagent INTEGER,
                    recency INTEGER, checkpointAt INTEGER, subagentTypeName TEXT, value TEXT
                )"""
            )
            existing = _composer_ids(con)
            if composer_dir.exists():
                for path in composer_dir.glob("*.json"):
                    composer_id = path.stem
                    if composer_id in existing:
                        skipped += 1
                        continue
                    con.execute(
                        "INSERT INTO cursorDiskKV(key, value) VALUES (?, ?)",
                        (f"composerData:{composer_id}", path.read_text(encoding="utf-8")),
                    )
                    imported += 1
                    existing.add(composer_id)
            if headers_path.is_file():
                headers = json.loads(headers_path.read_text(encoding="utf-8"))
                for item in headers:
                    composer_id = item.get("composerId")
                    if not composer_id:
                        continue
                    row = con.execute(
                        "SELECT 1 FROM composerHeaders WHERE composerId = ?",
                        (composer_id,),
                    ).fetchone()
                    if row:
                        skipped += 1
                        continue
                    con.execute(
                        """INSERT INTO composerHeaders(
                            composerId, workspaceId, createdAt, lastUpdatedAt, isArchived, isSubagent, value
                        ) VALUES (?, ?, ?, ?, ?, ?, ?)""",
                        (
                            composer_id,
                            item.get("workspaceId"),
                            item.get("createdAt"),
                            item.get("lastUpdatedAt"),
                            item.get("isArchived") or 0,
                            item.get("isSubagent") or 0,
                            item.get("value") or "",
                        ),
                    )
                    imported += 1
            con.commit()
        finally:
            con.close()
    except Exception:
        if backup and backup.is_file():
            shutil.copy2(backup, db)
        raise
    transcript_src = repo_dir / "chats" / "transcripts"
    if transcript_src.exists():
        for source in transcript_src.rglob("*.jsonl"):
            rel = source.relative_to(transcript_src)
            target = transcript_root() / rel
            if target.exists():
                if _sha(source) == _sha(target):
                    skipped += 1
                    continue
                target = target.with_name(f"{target.stem}.conflict-{device_name()}{target.suffix}")
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
            imported += 1
    return {"imported": imported, "skipped": skipped}


def read_lock(repo_dir: Path) -> dict | None:
    path = repo_dir / LOCK_NAME
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def acquire_lock(repo_dir: Path) -> None:
    current = read_lock(repo_dir)
    now = datetime.now()
    if current:
        expires = datetime.fromisoformat(current.get("expires") or now.isoformat())
        if current.get("device") != device_name() and expires > now:
            raise ChatSyncError(f"设备 {current.get('device')} 正在修改对话记录，已停止迁移。")
    payload = {
        "device": device_name(),
        "since": now.isoformat(timespec="seconds"),
        "expires": (now + timedelta(minutes=LOCK_MINUTES)).isoformat(timespec="seconds"),
    }
    (repo_dir / LOCK_NAME).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def release_lock(repo_dir: Path) -> None:
    path = repo_dir / LOCK_NAME
    if path.exists():
        path.unlink()


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()
