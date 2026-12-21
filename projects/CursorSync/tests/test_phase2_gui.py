from __future__ import annotations

import os
import tempfile
import tkinter as tk
import unittest
from pathlib import Path

from cursor_sync.app_config import AppConfig
from cursor_sync.gui import CursorSyncApp
from cursor_sync.gui_text import cloud_label, result_log_lines, status_cards
from cursor_sync.models import SyncResult, SyncStatus


def _status(**overrides) -> SyncStatus:
    data = dict(
        project_name="demo",
        project_path=r"D:\Projects\demo",
        device_name="TEST-PC",
        git_available=True,
        is_repo=True,
        remote_url="https://github.com/example/demo.git",
        cloud_connected=True,
        branch="main",
        local_change_count=2,
        incoming_count=3,
        outgoing_count=1,
        conflict_count=0,
        pending_delete_count=0,
        last_sync_at="2026-12-21T20:00:00",
    )
    data.update(overrides)
    return SyncStatus(**data)


class Phase2GuiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        os.environ["CURSOR_SYNC_HOME"] = str(Path(self.temp.name) / "appdata")
        os.environ["CURSOR_SYNC_LOCAL"] = str(Path(self.temp.name) / "local")
        os.environ["CURSOR_SYNC_DEVICE"] = "TEST-PC"

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_status_cards_and_cloud_label(self) -> None:
        cards = status_cards(_status(), "TEST-PC")
        self.assertEqual(cards["device"], "TEST-PC")
        self.assertEqual(cards["project"], "demo")
        self.assertEqual(cards["cloud"], "已连接")
        self.assertEqual(cards["local_changes"], "2")
        self.assertEqual(cards["incoming"], "3")
        self.assertEqual(cloud_label(_status(remote_url="", cloud_connected=False)), "未连接")
        self.assertEqual(cloud_label(None), "未选择工程")

    def test_result_log_lines(self) -> None:
        result = SyncResult(
            False,
            "sync",
            "检测到冲突，已停止同步，没有覆盖任何一方的文件。",
            backup_id="demo-1",
            conflicts=["same.txt"],
            rolled_back=True,
        )
        lines = result_log_lines(result)
        self.assertTrue(any("冲突文件" in line for line in lines))
        self.assertTrue(any("same.txt" in line for line in lines))
        self.assertTrue(any("备份编号" in line for line in lines))

    def test_main_window_shows_required_fields(self) -> None:
        root = tk.Tk()
        root.withdraw()
        try:
            app = CursorSyncApp(root)
            self.assertEqual(root.title(), "Cursor Sync")
            self.assertEqual(app.card_vars["device"].get(), "TEST-PC")
            self.assertEqual(app.card_vars["project"].get(), "未选择工程")
            self.assertEqual(app.sync_button.cget("text"), "一键同步")
            self.assertTrue(app.progress.winfo_exists())
            self.assertTrue(app.log_text.winfo_exists())
            app._apply_status(_status())
            self.assertEqual(app.card_vars["project"].get(), "demo")
            self.assertEqual(app.card_vars["cloud"].get(), "已连接")
            self.assertEqual(app.card_vars["local_changes"].get(), "2")
            self.assertEqual(app.card_vars["incoming"].get(), "3")
            self.assertEqual(app.card_vars["last_sync"].get(), "2026-12-21T20:00:00")
        finally:
            root.destroy()

    def test_select_project_updates_config(self) -> None:
        config = AppConfig()
        project = Path(self.temp.name) / "demo-project"
        project.mkdir()
        from cursor_sync.sync_engine import SyncEngine

        engine = SyncEngine(config=config)
        engine.add_project(str(project), "demo-project")
        selected = config.select(str(project))
        self.assertIsNotNone(selected)
        self.assertEqual(config.current_project, str(project.resolve()))


if __name__ == "__main__":
    unittest.main()
