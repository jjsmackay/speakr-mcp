from __future__ import annotations

from typing import Any

import httpx
import pytest
import respx
from fastmcp import Client

from .conftest import TOKEN


async def call_error(client: Client[Any], name: str, args: dict[str, Any]) -> str:
    res = await client.call_tool(name, args, raise_on_error=False)
    assert res.is_error, res
    text = res.content[0].text  # type: ignore[union-attr]
    assert TOKEN not in text
    return text


@pytest.mark.parametrize(
    ("status", "body", "headers", "expected"),
    [
        (401, {"error": "bad", "code": "invalid_token"}, {}, "Account settings > API tokens"),
        (
            403,
            {"error": "x", "code": "insufficient_scope", "required_scopes": ["read"]},
            {},
            "lacks the 'read' scope",
        ),
        (403, {"error": "Need edit access", "code": "forbidden"}, {}, "lacks edit access"),
        (404, {"error": "nope", "code": "recording_not_found"}, {}, "speakr_recordings_search"),
        (429, {"error": "slow", "code": "token_rate_limit_exceeded"}, {"Retry-After": "12"}, "Retry after 12 seconds"),
        (500, {"error": "Traceback ..."}, {}, "internal error (HTTP 500)"),
        (400, {"error": "bad date", "code": "invalid_parameter"}, {}, "invalid_parameter"),
    ],
)
async def test_speakr_errors_become_tool_errors(
    api: respx.MockRouter,
    mcp_client: Client[Any],
    status: int,
    body: dict[str, Any],
    headers: dict[str, str],
    expected: str,
) -> None:
    api.get("/recordings/9").respond(status, json=body, headers=headers)
    text = await call_error(mcp_client, "speakr_recording_get", {"recording_id": 9})
    assert expected in text


async def test_unreachable(api: respx.MockRouter, mcp_client: Client[Any]) -> None:
    api.get("/recordings/9").mock(side_effect=httpx.ConnectError("boom"))
    text = await call_error(mcp_client, "speakr_recording_get", {"recording_id": 9})
    assert "Could not reach Speakr" in text


@pytest.mark.parametrize(
    ("location", "expected"),
    [
        ("https://acme.cloudflareaccess.com/cdn-cgi/access/login/x?kid=secret", "Cloudflare Access"),
        ("https://sso.example.com/login?next=/api", "redirected the call to sso.example.com"),
    ],
)
async def test_redirect_explained(api: respx.MockRouter, mcp_client: Client[Any], location: str, expected: str) -> None:
    api.get("/recordings/9").respond(302, headers={"Location": location})
    text = await call_error(mcp_client, "speakr_recording_get", {"recording_id": 9})
    assert expected in text
    assert "kid=" not in text and "next=" not in text


async def test_non_json_success(api: respx.MockRouter, mcp_client: Client[Any]) -> None:
    api.get("/recordings/9").respond(200, text="<html>login</html>")
    text = await call_error(mcp_client, "speakr_recording_get", {"recording_id": 9})
    assert "not JSON" in text


async def test_token_sent_in_header_only(api: respx.MockRouter, mcp_client: Client[Any]) -> None:
    route = api.get("/recordings/9").respond(json={"id": 9, "title": "T", "status": "COMPLETED"})
    await mcp_client.call_tool("speakr_recording_get", {"recording_id": 9})
    request = route.calls.last.request
    assert request.headers["Authorization"] == f"Bearer {TOKEN}"
    assert TOKEN not in str(request.url)
