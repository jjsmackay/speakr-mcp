"""oauth mode at the client: each call carries the caller's upstream token, names are cached per person."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

import pytest
import respx
from fastmcp import Client
from fastmcp.server.auth import AccessToken

from speakr_mcp import client as client_module
from speakr_mcp.client import SpeakrClient
from speakr_mcp.server import build_server
from speakr_mcp.tools_read import READ_TOOLS

from .conftest import TAGS, make_oauth_settings

TOKEN_A = "upstream-access-token-person-a"
TOKEN_B = "upstream-access-token-person-b"


class SignedIn:
    """Stands in for the validated upstream token FastMCP's auth middleware puts on the request."""

    def __init__(self) -> None:
        self.current: AccessToken | None = None

    def as_person(self, sub: str, token: str) -> None:
        self.current = AccessToken(
            token=token, client_id="mcp-client", scopes=["openid"], subject=sub, claims={"sub": sub}
        )


@pytest.fixture
def signed_in(monkeypatch: pytest.MonkeyPatch) -> SignedIn:
    holder = SignedIn()
    monkeypatch.setattr(client_module, "get_access_token", lambda: holder.current)
    return holder


@pytest.fixture
async def oauth_client(api: respx.MockRouter, signed_in: SignedIn) -> AsyncIterator[Client[Any]]:
    settings = make_oauth_settings()
    async with Client(build_server(settings, SpeakrClient(settings))) as client:
        yield client


async def test_each_call_sends_the_callers_token(
    api: respx.MockRouter, signed_in: SignedIn, oauth_client: Client[Any]
) -> None:
    route = api.get("/recordings/9").respond(json={"id": 9, "title": "T", "status": "COMPLETED"})
    signed_in.as_person("person-a", TOKEN_A)
    await oauth_client.call_tool("speakr_recording_get", {"recording_id": 9})
    signed_in.as_person("person-b", TOKEN_B)
    await oauth_client.call_tool("speakr_recording_get", {"recording_id": 9})
    sent = [call.request.headers["Authorization"] for call in route.calls]
    assert sent == [f"Bearer {TOKEN_A}", f"Bearer {TOKEN_B}"]


async def test_no_sign_in_no_call(api: respx.MockRouter, signed_in: SignedIn, oauth_client: Client[Any]) -> None:
    route = api.get("/recordings/9").respond(json={"id": 9, "title": "T", "status": "COMPLETED"})
    res = await oauth_client.call_tool("speakr_recording_get", {"recording_id": 9}, raise_on_error=False)
    assert res.is_error
    assert "sign in" in res.content[0].text  # type: ignore[union-attr]
    assert not route.calls


async def test_names_are_cached_per_person(
    api: respx.MockRouter, signed_in: SignedIn, oauth_client: Client[Any]
) -> None:
    def tags_for(request: Any) -> Any:
        import httpx

        if request.headers["Authorization"] == f"Bearer {TOKEN_A}":
            return httpx.Response(200, json={"tags": [*TAGS, {"id": 40, "name": "Board"}]})
        return httpx.Response(200, json={"tags": TAGS})

    tags = api.get("/tags").mock(side_effect=tags_for)
    search = api.get("/recordings").respond(json={"recordings": [], "pagination": {"page": 1, "has_next": False}})

    signed_in.as_person("person-a", TOKEN_A)
    listed = await oauth_client.call_tool("speakr_tags_list", {})
    assert "Board" in {t["name"] for t in listed.structured_content["tags"]}  # type: ignore[index]

    signed_in.as_person("person-b", TOKEN_B)
    res = await oauth_client.call_tool("speakr_recordings_search", {"tag": "Board"}, raise_on_error=False)
    assert res.is_error
    assert "No tag named 'Board'" in res.content[0].text  # type: ignore[union-attr]
    assert not search.calls
    assert tags.calls.last.request.headers["Authorization"] == f"Bearer {TOKEN_B}"

    # Person A's names are still cached for A.
    signed_in.as_person("person-a", TOKEN_A)
    calls_before = len(tags.calls)
    await oauth_client.call_tool("speakr_recordings_search", {"tag": "Board"})
    assert len(tags.calls) == calls_before
    assert search.calls.last.request.url.params["tag_id"] == "40"


READ_TOOL_ARGS: dict[str, dict[str, Any]] = {
    "speakr_recordings_search": {"text": "haul road", "tag": "Client", "folder": "Client Calls"},
    "speakr_recording_get": {"recording_id": 9},
    "speakr_transcript_get": {"recording_id": 9},
    "speakr_inquire": {"question": "What did we agree?", "tags": ["Kestrel"]},
    "speakr_speakers_list": {},
    "speakr_tags_list": {},
    "speakr_folders_list": {},
}


async def test_no_token_exchange_in_any_read_tool(
    api: respx.MockRouter, signed_in: SignedIn, oauth_client: Client[Any]
) -> None:
    assert set(READ_TOOL_ARGS) == READ_TOOLS
    exchange = api.post("/tokens/exchange").respond(json={"token": "should-never-be-minted"})
    api.get("/search").respond(json={"results": [], "has_more": False})
    api.get("/recordings/9").respond(json={"id": 9, "title": "T", "status": "COMPLETED"})
    api.get("/recordings/9/transcript").respond(json={"format": "json", "kind": "segments", "segments": []})
    api.post("/inquire").respond(json={"answer": "x", "citations": []})
    api.get("/speakers").respond(json={"speakers": []})
    signed_in.as_person("person-a", TOKEN_A)
    for name, args in READ_TOOL_ARGS.items():
        res = await oauth_client.call_tool(name, args, raise_on_error=False)
        assert not res.is_error, (name, res)
    assert not exchange.called
    assert all("/tokens/" not in call.request.url.path for call in api.calls)
    assert {call.request.headers["Authorization"] for call in api.calls} == {f"Bearer {TOKEN_A}"}
