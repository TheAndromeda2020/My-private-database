from __future__ import annotations

import queue
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from typing import Callable

from cursor_sync.app_config import AppConfig, device_name, log_dir
from cursor_sync.backup import list_backups, restore_backup
from cursor_sync.git_finder import find_git
from cursor_sync.gui_text import result_log_lines, status_cards
from cursor_sync.models import SyncResult, SyncStatus
from cursor_sync.project_scanner import scan_projects
from cursor_sync.sync_engine import SyncEngine

FONT = ("Microsoft YaHei UI", 10)
FONT_TITLE = ("Microsoft YaHei UI", 16, "bold")
FONT_SMALL = ("Microsoft YaHei UI", 9)
BG = "#f4f6f8"
CARD_BG = "#ffffff"
ACCENT = "#1f6feb"
TEXT = "#1f2328"
MUTED = "#656d76"


class CursorSyncApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("Cursor Sync")
        self.root.geometry("1120x780")
        self.root.minsize(980, 700)
        self.root.configure(bg=BG)
        self.engine = SyncEngine()
        self.config = self.engine.config
        self.jobs: queue.Queue = queue.Queue()
        self.busy = False
        self.current_status: SyncStatus | None = None
        self.card_vars = {
            "device": tk.StringVar(value=device_name()),
            "project": tk.StringVar(value="未选择工程"),
            "cloud": tk.StringVar(value="未选择工程"),
            "last_sync": tk.StringVar(value="尚未同步"),
            "local_changes": tk.StringVar(value="0"),
            "incoming": tk.StringVar(value="0"),
        }
        self.project_var = tk.StringVar()
        self.progress_var = tk.DoubleVar(value=0)
        self._build()
        self.root.after(120, self._poll_jobs)
        self.refresh_projects()
        self.log("欢迎使用 Cursor Sync 2.0。先设置云端私有仓库，再点“同步全部”。")
        if self.config.cloud_url:
            self.log(f"当前云端仓库：{self.config.cloud_url}")
        if not find_git():
            self.log("未找到 Git。请安装 Git for Windows 或 GitHub Desktop。")

    def _build(self) -> None:
        header = tk.Frame(self.root, bg=BG)
        header.pack(fill="x", padx=20, pady=(16, 8))
        tk.Label(header, text="Cursor Sync", font=FONT_TITLE, bg=BG, fg=TEXT).pack(side="left")
        tk.Label(
            header,
            text="2.0  工程、配置和对话同步",
            font=FONT,
            bg=BG,
            fg=MUTED,
        ).pack(side="left", padx=12, pady=(6, 0))

        cards = tk.Frame(self.root, bg=BG)
        cards.pack(fill="x", padx=20, pady=8)
        specs = [
            ("当前设备", "device"),
            ("当前工程", "project"),
            ("云端连接", "cloud"),
            ("最近同步", "last_sync"),
            ("本地修改", "local_changes"),
            ("云端待下载", "incoming"),
        ]
        for index, (title, key) in enumerate(specs):
            row, column = divmod(index, 3)
            card = tk.Frame(cards, bg=CARD_BG, highlightbackground="#d0d7de", highlightthickness=1)
            card.grid(row=row, column=column, sticky="nsew", padx=(0 if column == 0 else 8, 0), pady=(0 if row == 0 else 8, 0))
            cards.grid_columnconfigure(column, weight=1)
            tk.Label(card, text=title, font=FONT_SMALL, bg=CARD_BG, fg=MUTED).pack(anchor="w", padx=12, pady=(10, 0))
            tk.Label(
                card,
                textvariable=self.card_vars[key],
                font=("Microsoft YaHei UI", 12, "bold"),
                bg=CARD_BG,
                fg=TEXT,
                wraplength=280,
                justify="left",
            ).pack(anchor="w", padx=12, pady=(4, 12))

        toolbar = tk.Frame(self.root, bg=BG)
        toolbar.pack(fill="x", padx=20, pady=8)
        tk.Label(toolbar, text="当前工程", font=FONT, bg=BG, fg=TEXT).pack(side="left")
        self.project_combo = ttk.Combobox(toolbar, textvariable=self.project_var, state="readonly", width=42, font=FONT)
        self.project_combo.pack(side="left", padx=8)
        self.project_combo.bind("<<ComboboxSelected>>", self._on_project_selected)

        buttons = tk.Frame(self.root, bg=BG)
        buttons.pack(fill="x", padx=20, pady=4)
        actions = [
            ("扫描工程", self.scan_projects),
            ("添加工程", self.add_project),
            ("初始化仓库", self.init_repo),
            ("连接云端", self.connect_remote),
            ("刷新状态", self.refresh_status),
            ("上传", self.upload),
            ("下载", self.download),
            ("冲突处理", self.open_conflicts),
            ("备份与恢复", self.open_backups),
            ("设置云端仓库", self.set_cloud_repo),
            ("同步全部", self.sync_all),
        ]
        for index, (text, command) in enumerate(actions):
            row, column = divmod(index, 6)
            tk.Button(buttons, text=text, font=FONT, command=command, padx=10, pady=4).grid(
                row=row, column=column, padx=(0, 6), pady=4, sticky="w"
            )

        sync_row = tk.Frame(self.root, bg=BG)
        sync_row.pack(fill="x", padx=20, pady=(4, 8))
        self.sync_button = tk.Button(
            sync_row,
            text="一键同步",
            font=("Microsoft YaHei UI", 12, "bold"),
            bg=ACCENT,
            fg="white",
            activebackground="#1858c7",
            activeforeground="white",
            padx=18,
            pady=6,
            command=self.sync_now,
        )
        self.sync_button.pack(side="left")
        self.progress = ttk.Progressbar(sync_row, variable=self.progress_var, maximum=100)
        self.progress.pack(side="left", fill="x", expand=True, padx=12)

        lists = tk.Frame(self.root, bg=BG)
        lists.pack(fill="both", expand=True, padx=20, pady=4)
        left = tk.LabelFrame(lists, text="本地修改 / 云端变化", font=FONT, bg=BG, fg=TEXT)
        left.pack(side="left", fill="both", expand=True, padx=(0, 8))
        self.change_list = tk.Listbox(left, font=FONT, height=12)
        self.change_list.pack(fill="both", expand=True, padx=8, pady=8)

        right = tk.LabelFrame(lists, text="同步日志", font=FONT, bg=BG, fg=TEXT)
        right.pack(side="left", fill="both", expand=True)
        self.log_text = tk.Text(right, font=FONT, height=12, wrap="word", state="disabled")
        self.log_text.pack(fill="both", expand=True, padx=8, pady=8)

    def log(self, message: str) -> None:
        text = message.rstrip() + "\n"
        self.log_text.configure(state="normal")
        self.log_text.insert("end", text)
        self.log_text.see("end")
        self.log_text.configure(state="disabled")
        path = log_dir() / "app.log"
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(text)

    def refresh_projects(self) -> None:
        self.config.load()
        names = [f"{item.name}  |  {item.path}" for item in self.config.projects]
        self.project_combo["values"] = names
        current = self.config.current()
        if current:
            display = f"{current.name}  |  {current.path}"
            self.project_var.set(display)
            self.refresh_status()
        else:
            self._apply_status(None)

    def _selected_path(self) -> str | None:
        current = self.config.current()
        return current.path if current else None

    def _on_project_selected(self, _event=None) -> None:
        value = self.project_var.get()
        if "  |  " not in value:
            return
        path = value.split("  |  ", 1)[1]
        self.config.select(path)
        self.engine.config = self.config
        self.refresh_status()

    def _apply_status(self, status: SyncStatus | None) -> None:
        self.current_status = status
        cards = status_cards(status, device_name())
        for key, value in cards.items():
            self.card_vars[key].set(value)
        self.change_list.delete(0, "end")
        if not status:
            return
        for item in status.local_changes:
            self.change_list.insert("end", f"本地 [{item.status}] {item.path}")
        for item in status.incoming_changes:
            self.change_list.insert("end", f"云端 [{item.status}] {item.path}")
        if status.message:
            self.log(status.message)

    def _set_busy(self, busy: bool, progress: float = 0) -> None:
        self.busy = busy
        self.progress_var.set(progress)
        state = "disabled" if busy else "normal"
        self.sync_button.configure(state=state)

    def _run_background(self, title: str, worker: Callable[[], object], on_done: Callable[[object], None] | None = None) -> None:
        if self.busy:
            messagebox.showinfo("请稍候", "当前已有同步任务在执行。")
            return
        self._set_busy(True, 15)
        self.log(title)

        def task() -> None:
            try:
                result = worker()
                self.jobs.put(("ok", result, on_done))
            except Exception as exc:
                self.jobs.put(("error", exc, None))

        threading.Thread(target=task, daemon=True).start()

    def _poll_jobs(self) -> None:
        try:
            while True:
                kind, payload, on_done = self.jobs.get_nowait()
                self._set_busy(False, 100 if kind == "ok" else 0)
                if kind == "error":
                    self.log(f"操作失败：{payload}")
                    messagebox.showerror("操作失败", str(payload))
                elif on_done:
                    on_done(payload)
                self.root.after(400, lambda: self.progress_var.set(0) if not self.busy else None)
        except queue.Empty:
            pass
        self.root.after(120, self._poll_jobs)

    def scan_projects(self) -> None:
        def worker():
            return scan_projects()

        def done(paths) -> None:
            if not paths:
                self.log("没有扫描到可用工程。用户主目录不会被当作工程。")
                return
            added = 0
            for path in paths:
                try:
                    self.engine.add_project(str(path))
                    added += 1
                    self.log(f"已登记工程：{path}")
                except Exception as exc:
                    self.log(f"跳过 {path}：{exc}")
            self.config = self.engine.config
            self.refresh_projects()
            self.log(f"扫描完成，登记 {added} 个工程。")

        self._run_background("正在扫描 Cursor 工程…", worker, done)

    def add_project(self) -> None:
        path = filedialog.askdirectory(title="选择 Cursor 工程目录")
        if not path:
            return
        try:
            record = self.engine.add_project(path)
            self.config = self.engine.config
            self.refresh_projects()
            self.log(f"已添加工程：{record.name}")
        except Exception as exc:
            messagebox.showerror("无法添加工程", str(exc))

    def init_repo(self) -> None:
        path = self._require_project()
        if not path:
            return

        def done(result: SyncResult) -> None:
            self._handle_result(result)
            self.refresh_status()

        self._run_background("正在初始化仓库…", lambda: self.engine.init_repo(path), done)

    def connect_remote(self) -> None:
        path = self._require_project()
        if not path:
            return
        dialog = tk.Toplevel(self.root)
        dialog.title("连接云端")
        dialog.geometry("560x180")
        dialog.transient(self.root)
        tk.Label(dialog, text="GitHub 私有仓库地址", font=FONT).pack(anchor="w", padx=16, pady=(16, 6))
        url_var = tk.StringVar()
        entry = tk.Entry(dialog, textvariable=url_var, font=FONT, width=64)
        entry.pack(fill="x", padx=16)
        tk.Label(dialog, text="请使用私有仓库。不要把 Token 写进工程文件。", font=FONT_SMALL, fg=MUTED).pack(
            anchor="w", padx=16, pady=8
        )

        def confirm() -> None:
            url = url_var.get().strip()
            dialog.destroy()
            if not url:
                return

            def done(result: SyncResult) -> None:
                self._handle_result(result)
                self.refresh_status()

            self._run_background("正在连接云端…", lambda: self.engine.connect_remote(url, path), done)

        tk.Button(dialog, text="连接", font=FONT, command=confirm).pack(pady=8)
        entry.focus_set()

    def refresh_status(self) -> None:
        path = self._selected_path()
        if not path:
            self._apply_status(None)
            return

        def done(status: SyncStatus) -> None:
            self._apply_status(status)
            self.log(
                f"状态已刷新：本地修改 {status.local_change_count}，云端待下载 {status.incoming_count}。"
            )

        self._run_background("正在刷新状态…", lambda: self.engine.status(path), done)

    def upload(self) -> None:
        self._run_sync_action("正在上传…", lambda path: self.engine.upload(path))

    def download(self) -> None:
        self._run_sync_action("正在下载…", lambda path: self.engine.download(path))

    def sync_now(self) -> None:
        self._run_sync_action("正在一键同步…", lambda path: self.engine.sync(path))

    def set_cloud_repo(self) -> None:
        dialog = tk.Toplevel(self.root)
        dialog.title("设置云端仓库")
        dialog.geometry("620x200")
        dialog.transient(self.root)
        tk.Label(dialog, text="GitHub 私有仓库地址", font=FONT).pack(anchor="w", padx=16, pady=(16, 6))
        url_var = tk.StringVar(value=self.config.cloud_url)
        entry = tk.Entry(dialog, textvariable=url_var, font=FONT, width=70)
        entry.pack(fill="x", padx=16)
        tk.Label(
            dialog,
            text="两台电脑填写同一个私有仓库。请先在本机登录 GitHub。",
            font=FONT_SMALL,
            fg=MUTED,
        ).pack(anchor="w", padx=16, pady=8)

        def confirm() -> None:
            url = url_var.get().strip()
            dialog.destroy()
            if not url:
                return
            from cursor_sync.full_sync import FullSync

            FullSync(config=self.config).set_cloud(url)
            self.config.load()
            self.log(f"已设置云端仓库：{url}")

        tk.Button(dialog, text="保存", font=FONT, command=confirm).pack(pady=8)
        entry.focus_set()

    def sync_all(self) -> None:
        from cursor_sync.full_sync import FullSync

        def done(result) -> None:
            self._handle_result(result)
            self.refresh_projects()

        def worker():
            import os

            os.environ["CURSOR_SYNC_GIT_INTERACTIVE"] = "1"
            return FullSync(config=self.config).sync_all()

        self._run_background("正在同步工程、配置和对话…", worker, done)

    def _run_sync_action(self, title: str, worker: Callable[[str], SyncResult]) -> None:
        path = self._require_project()
        if not path:
            return

        def done(result: SyncResult) -> None:
            self._handle_result(result)
            if result.conflicts:
                self.open_conflicts(result.conflicts)
            elif result.pending_deletes:
                self._confirm_deletes(result)
            self.refresh_status()

        self._run_background(title, lambda: worker(path), done)

    def _confirm_deletes(self, result: SyncResult) -> None:
        files = "\n".join(result.pending_deletes)
        ok = messagebox.askyesno(
            "确认删除",
            "云端删除了以下本地仍保留的文件。确认后才会删除，并且可以先从备份恢复。\n\n" + files,
        )
        if not ok:
            self.log("已取消删除，本地文件保持不变。")
            return
        path = self._selected_path()
        if not path:
            return
        action = self.engine.download if result.action == "download" else self.engine.sync

        def done(retry: SyncResult) -> None:
            self._handle_result(retry)
            self.refresh_status()

        self._run_background(
            "正在按确认结果继续同步…",
            lambda: action(path, allow_deletes=True),
            done,
        )

    def open_conflicts(self, conflicts: list[str] | None = None) -> None:
        path = self._require_project()
        if not path:
            return
        files = conflicts or (self.current_status.conflicts if self.current_status else [])
        dialog = tk.Toplevel(self.root)
        dialog.title("冲突处理")
        dialog.geometry("560x360")
        dialog.transient(self.root)
        tk.Label(dialog, text="以下文件存在冲突。默认不会覆盖任何一方。", font=FONT).pack(anchor="w", padx=16, pady=(16, 8))
        box = tk.Listbox(dialog, font=FONT_SMALL)
        box.pack(fill="both", expand=True, padx=16, pady=8)
        if files:
            for item in files:
                box.insert("end", item)
        else:
            box.insert("end", "当前没有检测到冲突文件。")

        buttons = tk.Frame(dialog)
        buttons.pack(fill="x", padx=16, pady=12)

        def resolve(strategy: str) -> None:
            dialog.destroy()
            if not files:
                return

            def done(result: SyncResult) -> None:
                self._handle_result(result)
                self.refresh_status()

            self._run_background(
                "正在按所选策略处理冲突…",
                lambda: self.engine.sync(path, conflict_strategy=strategy),
                done,
            )

        tk.Button(buttons, text="保留本地", font=FONT, command=lambda: resolve("keep-local")).pack(side="left")
        tk.Button(buttons, text="保留云端", font=FONT, command=lambda: resolve("keep-remote")).pack(side="left", padx=8)
        tk.Button(buttons, text="取消", font=FONT, command=dialog.destroy).pack(side="right")

    def open_backups(self) -> None:
        path = self._selected_path()
        dialog = tk.Toplevel(self.root)
        dialog.title("备份与恢复")
        dialog.geometry("720x420")
        dialog.transient(self.root)
        tk.Label(dialog, text="同步前会自动备份。恢复会把工程回到所选备份时的状态。", font=FONT).pack(
            anchor="w", padx=16, pady=(16, 8)
        )
        box = tk.Listbox(dialog, font=FONT_SMALL)
        box.pack(fill="both", expand=True, padx=16, pady=8)
        items = list_backups(path)
        for item in items:
            box.insert("end", f"{item.backup_id}    {item.created_at}    {item.project_path}")
        if not items:
            box.insert("end", "没有可用备份。")

        def restore_selected() -> None:
            selection = box.curselection()
            if not selection or not items:
                messagebox.showinfo("备份与恢复", "请先选择一个备份。")
                return
            backup_id = items[selection[0]].backup_id
            if not messagebox.askyesno("确认恢复", f"确定恢复备份 {backup_id} 吗？当前未备份的修改可能被覆盖。"):
                return
            dialog.destroy()

            def done(info) -> None:
                self.log(f"已恢复备份：{info.backup_id}")
                self.refresh_status()

            self._run_background("正在恢复备份…", lambda: restore_backup(backup_id), done)

        tk.Button(dialog, text="恢复所选备份", font=FONT, command=restore_selected).pack(pady=12)

    def _handle_result(self, result: SyncResult) -> None:
        for line in result_log_lines(result):
            self.log(line)
        if not result.ok and result.blocked_secrets:
            messagebox.showwarning("已拦截敏感文件", "发现敏感文件，同步已停止。详情见日志。")

    def _require_project(self) -> str | None:
        path = self._selected_path()
        if not path:
            messagebox.showinfo("请选择工程", "请先扫描或添加一个工程。")
            return None
        return path


def main() -> int:
    root = tk.Tk()
    CursorSyncApp(root)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
