"""Command line entry point."""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys

from speakr_mcp.client import SpeakrClient
from speakr_mcp.config import ConfigError, Settings
from speakr_mcp.server import build_server, check_sso_status, check_token


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="speakr-mcp", description="MCP server for Speakr")
    parser.add_argument("--transport", choices=["stdio", "http"], default="stdio")
    parser.add_argument("--host", default="127.0.0.1", help="HTTP bind address (default 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--log-level", default="INFO")
    args = parser.parse_args(argv)

    # Logs go to stderr: stdout carries the MCP stream in stdio mode.
    logging.basicConfig(level=args.log_level.upper(), stream=sys.stderr, format="%(levelname)s %(name)s: %(message)s")
    log = logging.getLogger("speakr_mcp")

    try:
        settings = Settings.from_env()
        settings.require_transport(args.transport)
        if settings.oauth is not None:
            asyncio.run(check_sso_status(settings))
        else:
            if args.transport == "http":
                settings.require_http()
            asyncio.run(check_token(settings))
        mcp = build_server(settings, SpeakrClient(settings))
        if args.transport == "http":
            from speakr_mcp.http import build_http_app, build_oauth_app

            app = build_oauth_app(mcp, settings) if settings.oauth is not None else build_http_app(mcp, settings)
    except ConfigError as exc:
        log.error("%s", exc)
        sys.exit(2)

    log.info("Write tools %s", "enabled" if settings.write_tools_enabled else "disabled")
    if args.transport == "stdio":
        mcp.run(transport="stdio", show_banner=False)
        return

    import uvicorn

    if settings.oauth is not None:
        log.info("Sign-in mode: MCP endpoint %s/mcp", settings.oauth.public_url)
    # Never trust X-Forwarded-*: every public URL comes from SPEAKR_MCP_PUBLIC_URL.
    uvicorn.run(app, host=args.host, port=args.port, log_level=args.log_level.lower(), proxy_headers=False)
