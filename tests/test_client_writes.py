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


ME = {
    "id": 1,
    "group_memberships": [
        {"group_id": 3, "group_name": "Quarry", "role": "member"},
        {"group_id": 4, "group_name": "Harbour", "role": "admin"},
    ],
}


async def test_create_tag_with_body(api: respx.MockRouter, speakr: SpeakrClient) -> None:
    route = api.post("/tags").respond(json={"id": 8, "name": "Kestrel"})
    await speakr.create_tag("Kestrel", {"group_id": 4, "auto_share_on_apply": True})
    assert json.loads(route.calls.last.request.content) == {
        "group_id": 4,
        "auto_share_on_apply": True,
        "name": "Kestrel",
    }


async def test_update_tag(api: respx.MockRouter, speakr: SpeakrClient) -> None:
    route = api.put("/tags/2").respond(json={"id": 2, "name": "Kestrel"})
    await speakr.update_tag(2, {"custom_prompt": "Short."})
    request = route.calls.last.request
    assert request.method == "PUT"
    assert json.loads(request.content) == {"custom_prompt": "Short."}


async def test_create_and_update_folder(api: respx.MockRouter, speakr: SpeakrClient) -> None:
    post = api.post("/folders").respond(201, json={"id": 9, "name": "Harbour"})
    patch = api.patch("/folders/9").respond(json={"id": 9, "name": "Harbour"})
    await speakr.create_folder("Harbour", {"default_hotwords": "Kestrel"})
    await speakr.update_folder(9, {"default_hotwords": ""})
    assert json.loads(post.calls.last.request.content) == {"default_hotwords": "Kestrel", "name": "Harbour"}
    assert json.loads(patch.calls.last.request.content) == {"default_hotwords": ""}


@pytest.mark.parametrize("method", ["create_folder", "update_folder"])
async def test_folder_writes_name_share_scope(api: respx.MockRouter, speakr: SpeakrClient, method: str) -> None:
    body = {"error": "missing scope", "code": "insufficient_scope", "required_scopes": ["share"]}
    api.post("/folders").respond(403, json=body)
    api.patch("/folders/9").respond(403, json=body)
    with pytest.raises(ToolError, match="'share' scope") as info:
        await (speakr.create_folder("Harbour", {}) if method == "create_folder" else speakr.update_folder(9, {}))
    assert TOKEN not in str(info.value)


async def test_transcription(api: respx.MockRouter, speakr: SpeakrClient) -> None:
    api.get("/transcription").respond(json={"connector": None, "capabilities": {}, "models": []})
    assert (await speakr.transcription())["connector"] is None


async def test_me_cached_for_a_minute(api: respx.MockRouter, speakr: SpeakrClient) -> None:
    route = api.get("/users/me").respond(json=ME)
    await speakr.me()
    await speakr.me()
    assert route.call_count == 1
    await speakr.me(fresh=True)
    assert route.call_count == 2


async def test_count_recordings_reads_total(api: respx.MockRouter, speakr: SpeakrClient) -> None:
    route = api.get("/recordings").respond(json={"recordings": [], "pagination": {"total": 14}})
    assert await speakr.count_recordings(2) == 14
    assert dict(route.calls.last.request.url.params) == {"tag_id": "2", "per_page": "1", "page": "1"}


async def test_group_resolution(api: respx.MockRouter, speakr: SpeakrClient) -> None:
    api.get("/users/me").respond(json=ME)
    assert await speakr.resolve_admin_group("harbour") == 4
    with pytest.raises(ToolError, match="not an admin") as member:
        await speakr.resolve_admin_group("Quarry")
    assert "Harbour" in str(member.value)
    with pytest.raises(ToolError, match="Closest: Harbour") as unknown:
        await speakr.resolve_admin_group("Harbor")
    assert "Groups you administer: Harbour" in str(unknown.value)
