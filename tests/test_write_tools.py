from __future__ import annotations

import json
from typing import Any

import respx
from fastmcp import Client

from speakr_mcp.tools_write import WRITE_TOOLS

from .conftest import ServerFactory


async def test_write_tools_off_by_default(api: respx.MockRouter, make_server: ServerFactory) -> None:
    async with Client(make_server()) as client:
        names = {t.name for t in await client.list_tools()}
    assert not names & WRITE_TOOLS


async def test_write_tools_on_with_flag(api: respx.MockRouter, write_client: Client[Any]) -> None:
    names = {t.name for t in await write_client.list_tools()}
    assert WRITE_TOOLS <= names


def recording(tags: list[int]) -> dict[str, Any]:
    names = {1: "Client", 2: "Kestrel", 3: "Internal"}
    return {"id": 9, "title": "T", "status": "COMPLETED", "tags": [{"id": i, "name": names[i]} for i in tags]}


async def test_update_title_only(api: respx.MockRouter, write_client: Client[Any]) -> None:
    api.get("/recordings/9").respond(json=recording([1]))
    patch = api.patch("/recordings/9").respond(json={})
    tags_post = api.post("/recordings/9/tags")
    res = await write_client.call_tool("speakr_recording_update", {"recording_id": 9, "title": "New"})
    assert not res.is_error
    assert json.loads(patch.calls.last.request.content) == {"title": "New"}
    assert not tags_post.called
    assert res.structured_content["changed"] == ["title"]


async def test_update_clears_notes_with_empty_string(api: respx.MockRouter, write_client: Client[Any]) -> None:
    api.get("/recordings/9").respond(json=recording([]))
    patch = api.patch("/recordings/9").respond(json={})
    await write_client.call_tool("speakr_recording_update", {"recording_id": 9, "notes": ""})
    assert json.loads(patch.calls.last.request.content) == {"notes": ""}


async def test_update_tags_by_name(api: respx.MockRouter, write_client: Client[Any]) -> None:
    api.get("/recordings/9").mock(
        side_effect=[respx.MockResponse(json=recording([1, 3])), respx.MockResponse(json=recording([1, 2]))]
    )
    add = api.post("/recordings/9/tags").respond(json={})
    remove = api.delete("/recordings/9/tags/3").respond(json={})
    other_remove = api.delete("/recordings/9/tags/1")
    res = await write_client.call_tool(
        "speakr_recording_update", {"recording_id": 9, "add_tags": ["kestrel", "Client"], "remove_tags": ["Internal"]}
    )
    assert not res.is_error, res
    assert json.loads(add.calls.last.request.content) == {"tag_ids": [2]}  # Client already on it
    assert remove.called
    assert not other_remove.called
    assert res.structured_content["tags"] == ["Client", "Kestrel"]
    assert res.structured_content["changed"] == ["+tag:kestrel", "-tag:Internal"]


async def test_update_bad_tag_changes_nothing(api: respx.MockRouter, write_client: Client[Any]) -> None:
    patch = api.patch("/recordings/9")
    res = await write_client.call_tool(
        "speakr_recording_update", {"recording_id": 9, "title": "x", "add_tags": ["Nope"]}, raise_on_error=False
    )
    assert res.is_error
    assert not patch.called


async def test_update_nothing_refused(api: respx.MockRouter, write_client: Client[Any]) -> None:
    res = await write_client.call_tool("speakr_recording_update", {"recording_id": 9}, raise_on_error=False)
    assert res.is_error
    assert "Nothing to change" in res.content[0].text


async def test_process_transcribe(api: respx.MockRouter, write_client: Client[Any]) -> None:
    route = api.post("/recordings/9/transcribe").respond(
        json={"success": True, "status": "QUEUED", "message": "Transcription queued"}
    )
    res = await write_client.call_tool(
        "speakr_recording_process", {"recording_id": 9, "action": "transcribe", "language": "en", "max_speakers": 4}
    )
    assert res.structured_content == {
        "recording_id": 9,
        "action": "transcribe",
        "status": "QUEUED",
        "message": "Transcription queued",
    }
    assert json.loads(route.calls.last.request.content) == {"language": "en", "max_speakers": 4}


async def test_process_summarize(api: respx.MockRouter, write_client: Client[Any]) -> None:
    route = api.post("/recordings/9/summarize").respond(json={"status": "SUMMARIZING"})
    await write_client.call_tool(
        "speakr_recording_process",
        {"recording_id": 9, "action": "summarize", "additional_instructions": "Client is Kestrel."},
    )
    assert json.loads(route.calls.last.request.content) == {"additional_instructions": "Client is Kestrel."}


async def test_process_rejects_stray_args(api: respx.MockRouter, write_client: Client[Any]) -> None:
    res = await write_client.call_tool(
        "speakr_recording_process", {"recording_id": 9, "action": "summarize", "language": "en"}, raise_on_error=False
    )
    assert res.is_error
    assert "language" in res.content[0].text
