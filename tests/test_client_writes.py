"""Client write calls: method, path, body and the scope named when Speakr refuses."""

from __future__ import annotations

import json

import pytest
import respx
from fastmcp.exceptions import ToolError

from speakr_mcp.client import SpeakrClient

from .conftest import TOKEN, make_settings

NO_SCOPE = {"error": "missing scope", "code": "insufficient_scope"}


@pytest.fixture
def speakr() -> SpeakrClient:
    return SpeakrClient(make_settings())


async def test_create_tag(api: respx.MockRouter, speakr: SpeakrClient) -> None:
    route = api.post("/tags").respond(json={"id": 7, "name": "Osprey"})
    assert await speakr.create_tag("Osprey") == {"id": 7, "name": "Osprey"}
    request = route.calls.last.request
    assert request.method == "POST"
    assert json.loads(request.content) == {"name": "Osprey"}
    assert request.headers["Authorization"] == f"Bearer {TOKEN}"


async def test_create_tag_names_write_scope(api: respx.MockRouter, speakr: SpeakrClient) -> None:
    api.post("/tags").respond(403, json=NO_SCOPE)
    with pytest.raises(ToolError, match="'write' scope"):
        await speakr.create_tag("Osprey")


async def test_assign_speakers(api: respx.MockRouter, speakr: SpeakrClient) -> None:
    route = api.put("/recordings/412/speakers/assign").respond(json={"success": True})
    await speakr.assign_speakers(412, {"SPEAKER_00": "Avery Quinn"})
    request = route.calls.last.request
    assert request.method == "PUT"
    assert json.loads(request.content) == {"speaker_map": {"SPEAKER_00": "Avery Quinn"}, "regenerate_summary": False}


async def test_assign_speakers_names_write_scope(api: respx.MockRouter, speakr: SpeakrClient) -> None:
    api.put("/recordings/412/speakers/assign").respond(403, json=NO_SCOPE)
    with pytest.raises(ToolError, match="'write' scope"):
        await speakr.assign_speakers(412, {"SPEAKER_00": "Avery Quinn"})


async def test_forget_drops_one_kind(api: respx.MockRouter, speakr: SpeakrClient) -> None:
    await speakr.tags()
    await speakr.folders()
    speakr.forget("tags")
    await speakr.tags()
    await speakr.folders()
    calls = [c.request.url.path for c in api.calls]
    assert calls.count("/api/v1/tags") == 2
    assert calls.count("/api/v1/folders") == 1
