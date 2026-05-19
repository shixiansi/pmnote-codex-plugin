"""Launcher for running PMNote as a plain MCP server from any project."""

from __future__ import annotations

import sys
from pathlib import Path


def main() -> int:
    script_root = Path(__file__).resolve().parent / "scripts"
    if str(script_root) not in sys.path:
        sys.path.insert(0, str(script_root))

    from pmnote_mcp.server import main as server_main

    return server_main()


if __name__ == "__main__":
    raise SystemExit(main())
