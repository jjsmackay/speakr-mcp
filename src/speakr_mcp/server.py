"""Server assembly: tools, health route and startup checks."""

from __future__ import annotations

import logging

import httpx
from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from starlette.requests import Request
from starlette.responses import JSONResponse

from speakr_mcp import __version__
from speakr_mcp.client import SpeakrClient
from speakr_mcp.config import ConfigError, Settings
from speakr_mcp.errors import SpeakrRedirected, SpeakrUnreachable
from speakr_mcp.tools_read import READ_TOOLS, register_read_tools
from speakr_mcp.tools_write import WRITE_TOOLS, register_config_tools, register_write_tools

log = logging.getLogger("speakr_mcp")

INSTRUCTIONS = """\
Speakr holds recorded meetings, calls and voice notes with transcripts, summaries and notes.
Find recordings with speakr_recordings_search, then read one with speakr_recording_get (summary,
notes) or speakr_transcript_get (what was said, paged). For a question across many recordings,
use speakr_inquire. Tag, folder and speaker names come from the *_list tools.
"""


async def health(_: Request) -> JSONResponse:
    """GET /health: no credentials, no call to Speakr."""
    return JSONResponse({"status": "ok", "version": __version__})


def build_server(settings: Settings, client: SpeakrClient) -> FastMCP:
    mcp = FastMCP(
        name="speakr",
        instructions=INSTRUCTIONS,
        version=__version__,
        mask_error_details=True,
        strict_input_validation=True,
    )
    register_read_tools(mcp, client)
    if settings.write_tools_enabled:
        register_write_tools(mcp, client)
        if settings.config_tools_enabled:
            register_config_tools(mcp, client)
    mcp.custom_route("/health", methods=["GET"], include_in_schema=False)(health)
    return mcp


ALL_TOOLS = READ_TOOLS | WRITE_TOOLS
FULL_SCOPE = "full"


async def check_token(settings: Settings, transport: httpx.AsyncBaseTransport | None = None) -> None:
    """Fail closed on a rejected token; warn and carry on if Speakr is unreachable."""
    client = SpeakrClient(settings, transport=transport)
    try:
        token = await client.token_current()
    except ToolError as exc:
        message = str(exc)
        if "rejected the API token" in message:
            raise ConfigError(message) from None
        if "redirected the call" in message:
            raise ConfigError(message) from None
        if "Could not reach Speakr" in message:
            log.warning("%s Starting anyway; tool calls will fail until Speakr is reachable.", message)
            return
        # 404 not_found means a session or SSO token; anything else is worth a warning, not a stop.
        log.warning("Token check inconclusive: %s", message)
        return
    finally:
        await client.aclose()
    scopes = token.get("scopes")
    # Speakr stores a full-access token as NULL and reports it as ["full"].
    if not scopes or FULL_SCOPE in scopes:
        log.warning(
            "Speakr token '%s' has full access, including delete and share. "
            "A token scoped to read (plus process for inquire, write for updates) is enough.",
            token.get("name"),
        )
        return
    log.info("Speakr token '%s' scopes: %s", token.get("name"), ", ".join(scopes))
    if scopes:
        needed = {"read"} | ({"write", "process"} if settings.write_tools_enabled else set())
        if settings.config_tools_enabled:
            needed.add("share")
        missing = needed - set(scopes)
        if "read" in missing:
            raise ConfigError("The Speakr token has no 'read' scope, so no tool can work. Create a token with 'read'.")
        if "share" in missing:
            log.warning("Token lacks 'share'; group and auto-share changes from the config tools will fail.")
            missing.discard("share")
        if missing:
            log.warning("Token lacks scope(s) %s; tools that need them will return errors.", ", ".join(sorted(missing)))
        if "process" not in scopes:
            log.warning("Token lacks 'process'; speakr_inquire will return an error.")


SSO_STATUS_PATH = "/sso/status"


async def check_sso_status(settings: Settings, transport: httpx.AsyncBaseTransport | None = None) -> None:
    """`oauth` mode startup check: Speakr is reachable directly and new enough to accept sign-ins.

    The call carries no credentials. Whether Speakr accepts this server's client ID only shows
    on the first tool call, as the sign-in error naming the client ID.
    """
    client = SpeakrClient(settings, transport=transport)
    try:
        response = await client.get_unauthenticated(SSO_STATUS_PATH)
    except SpeakrUnreachable as exc:
        log.warning("%s Starting anyway; tool calls will fail until Speakr is reachable.", exc)
        return
    except SpeakrRedirected as exc:
        raise ConfigError(str(exc)) from None
    finally:
        await client.aclose()
    if response.status_code == 404:
        raise ConfigError(
            f"Speakr at {settings.speakr_url} has no /api/v1{SSO_STATUS_PATH}. oauth mode needs Speakr v0.10.21 "
            "or later; upgrade Speakr, or use bearer mode with SPEAKR_API_TOKEN."
        )
    if not response.is_success:
        log.warning("Speakr answered the SSO status check with HTTP %s. Starting anyway.", response.status_code)
        return
    log.info("Speakr accepts sign-ins from its OIDC provider; each person acts as themselves.")
