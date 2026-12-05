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
        if args.transport == "http" and settings.auth_mode == "bearer":
            settings.require_http()
        if settings.auth_mode == "oauth":
            asyncio.run(check_sso_status(settings))
        else:
            asyncio.run(check_token(settings))
    except ConfigError as exc:
        log.error("%s", exc)
        sys.exit(2)

    client = SpeakrClient(settings)
    mcp = build_server(settings, client)
    log.info("Write tools %s", "enabled" if settings.write_tools_enabled else "disabled")

    if args.transport == "stdio":
        mcp.run(transport="stdio", show_banner=False)
        return

    import uvicorn
    from starlette.applications import Starlette

    from speakr_mcp.http import build_http_app, build_oauth_app

    app: Starlette
    if settings.oauth is not None:
        try:
            app = build_oauth_app(mcp, settings)
        except ConfigError as exc:
            log.error("%s", exc)
            sys.exit(2)
        log.info("Sign-in mode: MCP endpoint %s/mcp", settings.oauth.public_url)
    else:
        app = build_http_app(mcp, settings)
    # Never trust X-Forwarded-*: every public URL comes from SPEAKR_MCP_PUBLIC_URL.
    uvicorn.run(app, host=args.host, port=args.port, log_level=args.log_level.lower(), proxy_headers=False)
