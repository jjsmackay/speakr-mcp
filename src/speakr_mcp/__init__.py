"""MCP server for Speakr: find, read and ask across recorded meetings."""

from __future__ import annotations

__version__ = "0.1.0"


def main() -> None:
    from speakr_mcp.cli import main as cli_main

    cli_main()
