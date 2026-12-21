from __future__ import annotations

from pathlib import Path

BEGIN_MARK = "# >>> Cursor Sync 默认排除 >>>"
END_MARK = "# <<< Cursor Sync 默认排除 <<<"

DEFAULT_IGNORE_PATTERNS = [
    ".env",
    ".env.*",
    "*.pem",
    "*.p12",
    "*.pfx",
    "*.key",
    "id_rsa",
    "id_rsa.*",
    "id_ed25519",
    "id_ed25519.*",
    "id_ecdsa",
    "id_ecdsa.*",
    "credentials.json",
    "*credentials*",
    "secrets.json",
    "secret.json",
    "tokens.json",
    "token.json",
    ".ssh/",
    "node_modules/",
    ".venv/",
    "venv/",
    "__pycache__/",
    ".pytest_cache/",
    "dist/",
    "build/",
    "*.sqlite",
    "*.sqlite3",
    "*.vscdb",
    "*.vscdb-shm",
    "*.vscdb-wal",
    "Thumbs.db",
    "Desktop.ini",
]


def managed_block() -> str:
    lines = [BEGIN_MARK, *DEFAULT_IGNORE_PATTERNS, END_MARK, ""]
    return "\n".join(lines)


def ensure_gitignore(project_path: str | Path) -> Path:
    gitignore = Path(project_path) / ".gitignore"
    block = managed_block()
    if not gitignore.exists():
        gitignore.write_text(block, encoding="utf-8")
        return gitignore
    current = gitignore.read_text(encoding="utf-8")
    if BEGIN_MARK in current and END_MARK in current:
        pre = current.split(BEGIN_MARK, 1)[0]
        post = current.split(END_MARK, 1)[1].lstrip("\n")
        gitignore.write_text(pre + block + post, encoding="utf-8")
        return gitignore
    suffix = "" if current.endswith("\n") or current == "" else "\n"
    gitignore.write_text(current + suffix + "\n" + block, encoding="utf-8")
    return gitignore
