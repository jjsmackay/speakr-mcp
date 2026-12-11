from __future__ import annotations

from typing import Any

import httpx
import pytest
import respx
from fastmcp import Client

from speakr_mcp.client import SpeakrClient
from speakr_mcp.errors import speakr_error
from speakr_mcp.server import build_server

from .conftest import CLIENT_ID, TOKEN, SignedIn, make_oauth_settings

OAUTH_ERRORS: dict[str, Any] = {"client_id": CLIENT_ID}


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


# -- oauth mode -----------------------------------------------------------------------


def test_oauth_401_explains_sign_in() -> None:
    error = speakr_error(401, {"error": "bad", "code": "invalid_token"}, scope="read", not_found="", **OAUTH_ERRORS)
    text = str(error)
    assert "did not accept your sign-in" in text
    assert "SSO" in text
    assert f"'{CLIENT_ID}'" in text
    assert "SSO_API_ALLOWED_CLIENTS" in text
    assert "API token" not in text
    assert "SPEAKR_API_TOKEN" not in text
    assert "Create" not in text and "create" not in text


def test_oauth_missing_scope_names_sso_settings() -> None:
    body = {"error": "x", "code": "insufficient_scope", "required_scopes": ["process"]}
    text = str(speakr_error(403, body, scope="process", not_found="", **OAUTH_ERRORS))
    assert "'process' scope" in text
    assert "SSO_API_SCOPES" in text
    assert "SSO_API_CLIENT_SCOPES" in text
    assert "API token" not in text
    assert "SPEAKR_API_TOKEN" not in text


@pytest.mark.parametrize(
    ("status", "body", "expected"),
    [
        (404, {"code": "recording_not_found"}, "use the search"),
        (429, {"code": "rate_limited"}, "Retry after"),
        (403, {"code": "feature_disabled", "error": "Inquire is off"}, "turned off"),
    ],
)
def test_oauth_other_errors_shared(status: int, body: dict[str, Any], expected: str) -> None:
    oauth = str(speakr_error(status, body, scope="read", not_found="use the search", **OAUTH_ERRORS))
    bearer = str(speakr_error(status, body, scope="read", not_found="use the search"))
    assert oauth == bearer
    assert expected in oauth


async def test_oauth_401_through_a_tool(api: respx.MockRouter, signed_in: SignedIn) -> None:
    upstream = "upstream-access-token-do-not-leak"
    signed_in.as_person("person-a", upstream)
    settings = make_oauth_settings()
    api.get("/recordings/9").respond(401, json={"error": "unknown user", "code": "invalid_token"})
    async with Client(build_server(settings, SpeakrClient(settings))) as client:
        text = await call_error(client, "speakr_recording_get", {"recording_id": 9})
    assert "SSO_API_ALLOWED_CLIENTS" in text
    assert upstream not in text


async def test_oauth_missing_scope_through_a_tool(api: respx.MockRouter, signed_in: SignedIn) -> None:
    upstream = "upstream-access-token-do-not-leak"
    signed_in.as_person("person-a", upstream)
    settings = make_oauth_settings()
    api.post("/inquire").respond(
        403, json={"error": "missing scope", "code": "insufficient_scope", "required_scopes": ["process"]}
    )
    async with Client(build_server(settings, SpeakrClient(settings))) as client:
        text = await call_error(client, "speakr_inquire", {"question": "What did we agree?"})
    assert "'process' scope" in text
    assert "SSO_API_SCOPES" in text
    assert "SSO_API_CLIENT_SCOPES" in text
    assert f"'{CLIENT_ID}'" in text
    assert "SPEAKR_API_TOKEN" not in text
    assert upstream not in text


@pytest.mark.parametrize(
    ("tool", "args", "route"),
    [
        ("speakr_folder_update", {"folder": "Harbour", "hotwords": "Kestrel"}, "folders"),
        ("speakr_tag_update", {"tag": "Kestrel", "summary_prompt": "Short."}, "tags"),
    ],
)
async def test_config_group_admin_403(
    api: respx.MockRouter, write_client: Client[Any], tool: str, args: dict[str, Any], route: str
) -> None:
    body = {"error": "Only group admins can edit this", "code": f"group_{route[:-1]}_edit_admin_only"}
    api.get("/folders").respond(json=[{"id": 9, "name": "Harbour"}])
    api.get("/tags").respond(json={"tags": [{"id": 2, "name": "Kestrel"}]})
    api.patch("/folders/9").respond(403, json=body)
    api.put("/tags/2").respond(403, json=body)
    text = await call_error(write_client, tool, args)
    assert "not an admin of that group" in text
    assert "speakr_settings_get" in text


async def test_config_share_scope_403_names_share(api: respx.MockRouter, write_client: Client[Any]) -> None:
    api.get("/folders").respond(json=[{"id": 9, "name": "Harbour", "group_id": 4}])
    api.patch("/folders/9").respond(403, json={"error": "needs share", "code": "insufficient_scope"})
    text = await call_error(write_client, "speakr_folder_update", {"folder": "Harbour", "auto_share": True})
    assert "'share' scope" in text


async def test_config_folders_disabled_403(api: respx.MockRouter, write_client: Client[Any]) -> None:
    api.get("/folders").respond(json=[])
    api.post("/folders").respond(403, json={"error": "Folders are turned off", "code": "folders_disabled"})
    text = await call_error(write_client, "speakr_folder_update", {"folder": "Harbour", "create": True})
    assert "turned off on this Speakr instance" in text


async def test_other_403_mentioning_group_admin_is_generic(api: respx.MockRouter, write_client: Client[Any]) -> None:
    api.get("/folders").respond(json=[{"id": 9, "name": "Harbour"}])
    api.patch("/folders/9").respond(403, json={"error": "Ask a group admin", "code": "folder_edit_denied"})
    text = await call_error(write_client, "speakr_folder_update", {"folder": "Harbour", "hotwords": "Kestrel"})
    assert "not an admin of that group" not in text
    assert "lacks edit access" in text


def test_config_sign_in_share_scope_names_sso() -> None:
    err = speakr_error(
        403,
        {"code": "insufficient_scope", "required_scopes": ["share"]},
        scope="share",
        not_found="x",
        client_id=CLIENT_ID,
    )
    assert "'share' scope" in str(err)
    assert "SSO_API_SCOPES" in str(err)
