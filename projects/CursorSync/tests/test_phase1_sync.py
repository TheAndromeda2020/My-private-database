from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

from cursor_sync.app_config import AppConfig
from cursor_sync.backup import list_backups
from cursor_sync.git_finder import find_git
from cursor_sync.git_runner import GitRunner
from cursor_sync.ignore_rules import BEGIN_MARK, ensure_gitignore
from cursor_sync.project_scanner import is_forbidden_project, scan_projects
from cursor_sync.secret_scan import scan_project
from cursor_sync.sync_engine import SyncEngine


class Phase1SyncTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        os.environ["CURSOR_SYNC_HOME"] = str(self.root / "appdata")
        os.environ["CURSOR_SYNC_LOCAL"] = str(self.root / "local")
        os.environ["CURSOR_SYNC_DEVICE"] = "TEST-PC"
        git_exe = find_git()
        self.assertIsNotNone(git_exe, "测试环境必须能找到 Git")
        os.environ["CURSOR_SYNC_GIT"] = git_exe or ""
        self.git = GitRunner(git_exe)
        self.config = AppConfig()
        self.engine = SyncEngine(self.git, self.config)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _project(self, name: str) -> Path:
        path = self.root / name
        path.mkdir(parents=True, exist_ok=True)
        (path / "README.md").write_text(f"{name}\n", encoding="utf-8")
        return path

    def _bare(self) -> Path:
        bare = self.root / "cloud.git"
        self.git.run(["init", "--bare", "-b", "main", str(bare)])
        return bare

    def _prepare_linked_project(self, name: str, bare: Path) -> Path:
        project = self._project(name)
        self.engine.add_project(str(project))
        init_result = self.engine.init_repo(str(project))
        self.assertTrue(init_result.ok, init_result.message)
        connect = self.engine.connect_remote(str(bare), str(project))
        self.assertTrue(connect.ok, connect.message)
        return project

    def test_find_git(self) -> None:
        self.assertTrue(Path(find_git() or "").is_file())

    def test_scan_excludes_home_directory(self) -> None:
        self.assertTrue(is_forbidden_project(Path.home()))
        scanned = [str(path).lower() for path in scan_projects()]
        self.assertNotIn(str(Path.home().resolve()).lower(), scanned)

    def test_ignore_and_secret_scan(self) -> None:
        project = self._project("secret-demo")
        ensure_gitignore(project)
        gitignore = (project / ".gitignore").read_text(encoding="utf-8")
        self.assertIn(BEGIN_MARK, gitignore)
        (project / ".env").write_text("API_KEY=demo\n", encoding="utf-8")
        (project / "id_rsa").write_text("dummy\n", encoding="utf-8")
        (project / "notes.txt").write_text(
            "-----BEGIN OPENSSH PRIVATE KEY-----\n"
            + ("A" * 64)
            + "\n-----END OPENSSH PRIVATE KEY-----\n",
            encoding="utf-8",
        )
        hits = scan_project(project)
        self.assertIn(".env", hits)
        self.assertIn("id_rsa", hits)
        self.assertIn("notes.txt", hits)

    def test_upload_blocks_secrets(self) -> None:
        bare = self._bare()
        project = self._prepare_linked_project("blocked", bare)
        (project / ".env").write_text("TOKEN=abc\n", encoding="utf-8")
        result = self.engine.upload(str(project))
        self.assertFalse(result.ok)
        self.assertTrue(result.blocked_secrets)
        self.assertTrue(result.rolled_back)

    def test_upload_download_between_two_machines(self) -> None:
        bare = self._bare()
        machine_a = self._prepare_linked_project("machine-a", bare)
        upload = self.engine.upload(str(machine_a))
        self.assertTrue(upload.ok, upload.message)

        machine_b = self.root / "machine-b"
        self.git.run(["clone", str(bare), str(machine_b)])
        self.engine.add_project(str(machine_b), "machine-b")
        (machine_a / "hello.txt").write_text("from-a\n", encoding="utf-8")
        upload = self.engine.upload(str(machine_a))
        self.assertTrue(upload.ok, upload.message)

        download = self.engine.download(str(machine_b))
        self.assertTrue(download.ok, download.message)
        self.assertEqual((machine_b / "hello.txt").read_text(encoding="utf-8"), "from-a\n")

        status = self.engine.status(str(machine_b))
        self.assertEqual(status.device_name, "TEST-PC")
        self.assertTrue(status.cloud_connected)
        self.assertGreaterEqual(status.local_change_count, 0)

    def test_bidirectional_sync(self) -> None:
        bare = self._bare()
        machine_a = self._prepare_linked_project("sync-a", bare)
        self.assertTrue(self.engine.upload(str(machine_a)).ok)

        machine_b = self.root / "sync-b"
        self.git.run(["clone", str(bare), str(machine_b)])
        self.engine.add_project(str(machine_b), "sync-b")

        (machine_a / "a.txt").write_text("A\n", encoding="utf-8")
        self.assertTrue(self.engine.sync(str(machine_a)).ok)
        (machine_b / "b.txt").write_text("B\n", encoding="utf-8")
        self.assertTrue(self.engine.sync(str(machine_b)).ok)
        self.assertTrue(self.engine.sync(str(machine_a)).ok)
        self.assertTrue((machine_a / "b.txt").exists())
        self.assertTrue((machine_b / "a.txt").exists())

    def test_conflict_does_not_overwrite(self) -> None:
        bare = self._bare()
        machine_a = self._prepare_linked_project("conflict-a", bare)
        (machine_a / "same.txt").write_text("base\n", encoding="utf-8")
        self.assertTrue(self.engine.upload(str(machine_a)).ok)

        machine_b = self.root / "conflict-b"
        self.git.run(["clone", str(bare), str(machine_b)])
        self.engine.add_project(str(machine_b), "conflict-b")

        (machine_a / "same.txt").write_text("from-a\n", encoding="utf-8")
        self.assertTrue(self.engine.sync(str(machine_a)).ok)
        (machine_b / "same.txt").write_text("from-b\n", encoding="utf-8")
        result = self.engine.sync(str(machine_b))
        self.assertFalse(result.ok)
        self.assertTrue(result.conflicts)
        self.assertTrue(result.rolled_back)
        self.assertEqual((machine_b / "same.txt").read_text(encoding="utf-8"), "from-b\n")

    def test_download_refuses_silent_delete(self) -> None:
        bare = self._bare()
        machine_a = self._prepare_linked_project("delete-a", bare)
        (machine_a / "keep.txt").write_text("keep\n", encoding="utf-8")
        self.assertTrue(self.engine.upload(str(machine_a)).ok)

        machine_b = self.root / "delete-b"
        self.git.run(["clone", str(bare), str(machine_b)])
        self.engine.add_project(str(machine_b), "delete-b")

        (machine_a / "keep.txt").unlink()
        self.assertTrue(self.engine.upload(str(machine_a)).ok)
        result = self.engine.download(str(machine_b))
        self.assertFalse(result.ok)
        self.assertIn("keep.txt", result.pending_deletes)
        self.assertTrue((machine_b / "keep.txt").exists())

        allowed = self.engine.download(str(machine_b), allow_deletes=True)
        self.assertTrue(allowed.ok, allowed.message)
        self.assertFalse((machine_b / "keep.txt").exists())

    def test_backup_created_and_listed(self) -> None:
        bare = self._bare()
        project = self._prepare_linked_project("backup-demo", bare)
        result = self.engine.upload(str(project))
        self.assertTrue(result.ok, result.message)
        backups = list_backups(project)
        self.assertTrue(backups)
        self.assertEqual(backups[0].backup_id, result.backup_id)

    def test_multiple_projects(self) -> None:
        first = self._project("proj-1")
        second = self._project("proj-2")
        self.engine.add_project(str(first))
        self.engine.add_project(str(second))
        names = {item.name for item in self.config.projects}
        self.assertEqual(names, {"proj-1", "proj-2"})

    def test_refuse_home_directory_as_project(self) -> None:
        with self.assertRaises(ValueError):
            self.engine.add_project(str(Path.home()))


if __name__ == "__main__":
    unittest.main()
