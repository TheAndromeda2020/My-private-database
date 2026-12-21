from __future__ import annotations

import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path

from cursor_sync.app_config import AppConfig
from cursor_sync.chat_sync import ChatSyncError, acquire_lock, export_chats, import_chats
from cursor_sync.full_sync import FullSync, cloud_dir
from cursor_sync.git_finder import find_git
from cursor_sync.git_runner import GitRunner
from cursor_sync.redact import sanitize_mcp
from cursor_sync.sync_engine import SyncEngine


class V2SyncTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self._env = {
            "CURSOR_SYNC_HOME": str(self.root / "app"),
            "CURSOR_SYNC_LOCAL": str(self.root / "local-a"),
            "CURSOR_SYNC_DEVICE": "PC-A",
            "CURSOR_SYNC_CURSOR_USER": str(self.root / "cursor-user-a"),
            "CURSOR_SYNC_CURSOR_HOME": str(self.root / "cursor-home-a"),
            "CURSOR_SYNC_ASSUME_CURSOR_QUIT": "1",
        }
        os.environ.update(self._env)
        os.environ.pop("CURSOR_SYNC_ASSUME_CURSOR_RUNNING", None)
        git_exe = find_git()
        self.assertTrue(git_exe)
        self.git = GitRunner(git_exe)
        self.bare = self.root / "cloud.git"
        self.git.run(["init", "--bare", "-b", "main", str(self.bare)])

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _seed_machine_a(self) -> Path:
        project = self.root / "demo"
        project.mkdir()
        (project / "main.py").write_text("print('a')\n", encoding="utf-8")
        user = Path(os.environ["CURSOR_SYNC_CURSOR_USER"])
        user.mkdir(parents=True)
        (user / "settings.json").write_text('{"editor.fontSize": 16}\n', encoding="utf-8")
        home = Path(os.environ["CURSOR_SYNC_CURSOR_HOME"])
        (home / "rules").mkdir(parents=True)
        (home / "rules" / "zh.md").write_text("用中文回答\n", encoding="utf-8")
        (home / "mcp.json").write_text(
            json.dumps({"mcpServers": {"demo": {"command": "npx", "env": {"TOKEN": "secret-value"}}}}),
            encoding="utf-8",
        )
        (home / "extensions").mkdir()
        (home / "extensions" / "extensions.json").write_text(
            json.dumps([{"identifier": {"id": "demo.ext"}, "version": "1.2.3"}]),
            encoding="utf-8",
        )
        db = user / "globalStorage" / "state.vscdb"
        db.parent.mkdir(parents=True)
        con = sqlite3.connect(db)
        con.execute("CREATE TABLE cursorDiskKV (key TEXT PRIMARY KEY, value BLOB)")
        con.execute(
            "CREATE TABLE composerHeaders (composerId TEXT PRIMARY KEY, workspaceId TEXT, createdAt INTEGER, lastUpdatedAt INTEGER, isArchived INTEGER, isSubagent INTEGER, recency INTEGER, checkpointAt INTEGER, subagentTypeName TEXT, value TEXT)"
        )
        con.execute(
            "INSERT INTO cursorDiskKV(key, value) VALUES (?, ?)",
            ("composerData:chat-1", json.dumps({"composerId": "chat-1", "text": "你好"})),
        )
        con.execute(
            "INSERT INTO composerHeaders(composerId, workspaceId, createdAt, value) VALUES (?, ?, ?, ?)",
            ("chat-1", "ws", 1, '{"composerId":"chat-1"}'),
        )
        con.commit()
        con.close()
        engine = SyncEngine(self.git, AppConfig())
        engine.add_project(str(project), "demo")
        return project

    def test_mcp_strips_secrets(self) -> None:
        cleaned = sanitize_mcp({"mcpServers": {"demo": {"command": "npx", "env": {"TOKEN": "abc"}}}})
        self.assertEqual(cleaned["mcpServers"]["demo"]["command"], "npx")
        self.assertNotIn("env", cleaned["mcpServers"]["demo"])

    def test_chat_refuses_when_cursor_running(self) -> None:
        os.environ["CURSOR_SYNC_ASSUME_CURSOR_RUNNING"] = "1"
        os.environ.pop("CURSOR_SYNC_ASSUME_CURSOR_QUIT", None)
        with self.assertRaises(ChatSyncError):
            export_chats(self.root / "profile")

    def test_chat_lock_blocks_other_device(self) -> None:
        profile = self.root / "profile"
        profile.mkdir()
        acquire_lock(profile)
        os.environ["CURSOR_SYNC_DEVICE"] = "PC-B"
        with self.assertRaises(ChatSyncError):
            acquire_lock(profile)

    def test_two_machines_sync_without_manual_git(self) -> None:
        self._seed_machine_a()
        sync_a = FullSync(self.git, AppConfig())
        sync_a.set_cloud(str(self.bare))
        result = sync_a.sync_all()
        self.assertTrue(result.ok, result.message)
        cloud = cloud_dir()
        self.assertTrue((cloud / "projects" / "demo" / "main.py").is_file())
        self.assertTrue((cloud / "cursor-profile" / "settings.json").is_file())
        self.assertTrue((cloud / "cursor-profile" / "extensions.json").is_file())
        mcp = json.loads((cloud / "cursor-profile" / "mcp.json").read_text(encoding="utf-8"))
        self.assertNotIn("env", mcp["mcpServers"]["demo"])
        self.assertFalse(any(cloud.rglob("*.vscdb")))

        os.environ["CURSOR_SYNC_LOCAL"] = str(self.root / "local-b")
        os.environ["CURSOR_SYNC_HOME"] = str(self.root / "app-b")
        os.environ["CURSOR_SYNC_DEVICE"] = "PC-B"
        os.environ["CURSOR_SYNC_CURSOR_USER"] = str(self.root / "cursor-user-b")
        os.environ["CURSOR_SYNC_CURSOR_HOME"] = str(self.root / "cursor-home-b")
        sync_b = FullSync(self.git, AppConfig())
        sync_b.set_cloud(str(self.bare))
        result_b = sync_b.sync_all()
        self.assertTrue(result_b.ok, result_b.message)
        settings = Path(os.environ["CURSOR_SYNC_CURSOR_USER"]) / "settings.json"
        self.assertTrue(settings.is_file())
        self.assertIn("editor.fontSize", settings.read_text(encoding="utf-8"))
        rules = Path(os.environ["CURSOR_SYNC_CURSOR_HOME"]) / "rules" / "zh.md"
        self.assertTrue(rules.is_file())
        db = Path(os.environ["CURSOR_SYNC_CURSOR_USER"]) / "globalStorage" / "state.vscdb"
        self.assertTrue(db.is_file())
        con = sqlite3.connect(db)
        row = con.execute("SELECT value FROM cursorDiskKV WHERE key = 'composerData:chat-1'").fetchone()
        con.close()
        self.assertIsNotNone(row)
        again = import_chats(cloud_dir() / "cursor-profile")
        self.assertGreaterEqual(again["skipped"], 1)


if __name__ == "__main__":
    unittest.main()
