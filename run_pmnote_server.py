"""Launcher for running PMNote as a plain MCP server from any project."""

from __future__ import annotations

import sys
import os
import json
from pathlib import Path


def _debug_log(event: str, payload: object | None = None) -> None:
    log_path = os.environ.get("PMNOTE_MCP_DEBUG_LOG")
    if not log_path:
        return
    try:
        target = Path(log_path).expanduser()
        target.parent.mkdir(parents=True, exist_ok=True)
        record = {"event": event, "payload": payload}
        with target.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")
    except Exception:
        return


def main() -> int:
    _debug_log(
        "launcher_start",
        {"argv": sys.argv, "cwd": str(Path.cwd()), "executable": sys.executable},
    )
    script_root = Path(__file__).resolve().parent / "scripts"
    if str(script_root) not in sys.path:
        sys.path.insert(0, str(script_root))

    from pmnote_mcp.server import main as server_main

    try:
        return server_main()
    except Exception as exc:
        _debug_log("launcher_exception", {"type": type(exc).__name__, "message": str(exc)})
        raise


if __name__ == "__main__":
    raise SystemExit(main())
