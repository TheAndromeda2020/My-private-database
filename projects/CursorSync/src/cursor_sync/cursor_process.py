from __future__ import annotations

import os
import subprocess


def cursor_is_running() -> bool:
    if os.environ.get("CURSOR_SYNC_ASSUME_CURSOR_QUIT") == "1":
        return False
    if os.environ.get("CURSOR_SYNC_ASSUME_CURSOR_RUNNING") == "1":
        return True
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    result = subprocess.run(
        ["tasklist", "/FI", "IMAGENAME eq Cursor.exe", "/FO", "CSV", "/NH"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=creationflags,
    )
    return "Cursor.exe" in (result.stdout or "")
