from __future__ import annotations

import sys


def _attach_console() -> None:
    if sys.platform != "win32":
        return
    if not getattr(sys, "frozen", False):
        return
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32
        attached = kernel32.AttachConsole(-1)
        if not attached:
            kernel32.AllocConsole()
        sys.stdout = open("CONOUT$", "w", encoding="utf-8", errors="replace")
        sys.stderr = open("CONOUT$", "w", encoding="utf-8", errors="replace")
        sys.stdin = open("CONIN$", "r", encoding="utf-8", errors="replace")
    except Exception:
        pass


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args and args[0] in {"--cli", "-c"}:
        _attach_console()
        from cursor_sync.cli import main as cli_main

        return cli_main(args[1:])
    if args:
        _attach_console()
        from cursor_sync.cli import main as cli_main

        return cli_main(args)
    from cursor_sync.gui import main as gui_main

    return gui_main()


if __name__ == "__main__":
    raise SystemExit(main())
