from __future__ import annotations

import json
from typing import Any

import pytest
import respx
from fastmcp import Client

from speakr_mcp.tools_write import CONFIG_TOOLS, RECORDING_WRITE_TOOLS, WRITE_TOOLS

from .conftest import TAGS, ServerFactory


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
    assert "archived" in res.content[0].text


async def test_update_files_and_archives_in_one_patch(api: respx.MockRouter, write_client: Client[Any]) -> None:
    api.get("/recordings/9").respond(json=recording([]))
    patch = api.patch("/recordings/9").respond(json={})
    res = await write_client.call_tool(
        "speakr_recording_update", {"recording_id": 9, "folder": "client calls", "archived": True}
    )
    assert not res.is_error, res
    assert patch.call_count == 1
    assert json.loads(patch.calls.last.request.content) == {"folder_id": 5, "is_archived": True}
    assert res.structured_content["changed"] == ["archived", "folder"]


async def test_update_flags_map_to_speakr_fields(api: respx.MockRouter, write_client: Client[Any]) -> None:
    api.get("/recordings/9").respond(json=recording([]))
    patch = api.patch("/recordings/9").respond(json={})
    await write_client.call_tool("speakr_recording_update", {"recording_id": 9, "inbox": False, "starred": True})
    assert json.loads(patch.calls.last.request.content) == {"is_inbox": False, "is_highlighted": True}


async def test_update_unknown_folder_changes_nothing(api: respx.MockRouter, write_client: Client[Any]) -> None:
    patch = api.patch("/recordings/9")
    res = await write_client.call_tool(
        "speakr_recording_update", {"recording_id": 9, "title": "New", "folder": "Client Cals"}, raise_on_error=False
    )
    assert res.is_error
    assert "Client Calls" in res.content[0].text
    assert not patch.called


async def test_update_empty_folder_takes_it_out(api: respx.MockRouter, write_client: Client[Any]) -> None:
    api.get("/recordings/9").respond(json=recording([]))
    patch = api.patch("/recordings/9").respond(json={})
    res = await write_client.call_tool("speakr_recording_update", {"recording_id": 9, "folder": ""})
    assert not res.is_error, res
    assert json.loads(patch.calls.last.request.content) == {"folder_id": None}


@pytest.mark.parametrize("value", ["2026-12-09", "2026-12-09T08:00:00+10:00", "2026-12-08T22:00:00Z", ""])
async def test_update_meeting_date_sent_as_given(api: respx.MockRouter, write_client: Client[Any], value: str) -> None:
    api.get("/recordings/9").respond(json=recording([]))
    patch = api.patch("/recordings/9").respond(json={})
    res = await write_client.call_tool("speakr_recording_update", {"recording_id": 9, "meeting_date": value})
    assert not res.is_error, res
    assert json.loads(patch.calls.last.request.content) == {"meeting_date": value}


@pytest.mark.parametrize("value", ["2026-12-09T08:00:00", "next Tuesday"])
async def test_update_meeting_date_without_zone_refused(
    api: respx.MockRouter, write_client: Client[Any], value: str
) -> None:
    patch = api.patch("/recordings/9")
    res = await write_client.call_tool(
        "speakr_recording_update", {"recording_id": 9, "title": "New", "meeting_date": value}, raise_on_error=False
    )
    assert res.is_error
    assert "+10:00" in res.content[0].text
    assert not patch.called


async def test_update_invalid_meeting_date_from_speakr(api: respx.MockRouter, write_client: Client[Any]) -> None:
    api.get("/recordings/9").respond(json=recording([]))
    api.patch("/recordings/9").respond(400, json={"error": "Invalid meeting_date", "code": "invalid_meeting_date"})
    res = await write_client.call_tool(
        "speakr_recording_update", {"recording_id": 9, "meeting_date": "2026-12-09"}, raise_on_error=False
    )
    assert res.is_error
    assert "2026-12-09T08:00:00+10:00" in res.content[0].text


def tags_then(*lists: list[dict[str, Any]]) -> list[respx.MockResponse]:
    return [respx.MockResponse(json={"tags": tags}) for tags in lists]


async def test_update_creates_missing_tag_then_applies(api: respx.MockRouter, write_client: Client[Any]) -> None:
    osprey = {"id": 8, "name": "Osprey", "is_group_tag": False, "can_edit": True}
    tags = api.get("/tags").mock(side_effect=tags_then(TAGS, [*TAGS, osprey]))
    api.get("/recordings/9").mock(
        side_effect=[
            respx.MockResponse(json=recording([1])),
            respx.MockResponse(json={**recording([1]), "tags": [{"id": 1, "name": "Client"}, osprey]}),
        ]
    )
    create = api.post("/tags").respond(json=osprey)
    add = api.post("/recordings/9/tags").respond(json={})
    res = await write_client.call_tool(
        "speakr_recording_update",
        {"recording_id": 9, "add_tags": ["Osprey", "Client"], "create_missing_tags": True},
    )
    assert not res.is_error, res
    assert json.loads(create.calls.last.request.content) == {"name": "Osprey"}
    assert tags.call_count == 2  # the cache was dropped after the create
    assert json.loads(add.calls.last.request.content) == {"tag_ids": [8]}
    assert res.structured_content["created_tags"] == ["Osprey"]
    assert res.structured_content["changed"] == ["+tag:Osprey"]


async def test_update_missing_tag_default_off_suggests(api: respx.MockRouter, write_client: Client[Any]) -> None:
    create = api.post("/tags")
    res = await write_client.call_tool(
        "speakr_recording_update", {"recording_id": 9, "add_tags": ["Kestral"]}, raise_on_error=False
    )
    assert res.is_error
    assert "Kestrel" in res.content[0].text
    assert not create.called


async def test_update_ambiguous_tag_not_created(api: respx.MockRouter, write_client: Client[Any]) -> None:
    twin = {"id": 4, "name": "Kestrel", "is_group_tag": False, "can_edit": True}
    api.get("/tags").respond(json={"tags": [*TAGS, twin]})
    create = api.post("/tags")
    patch = api.patch("/recordings/9")
    res = await write_client.call_tool(
        "speakr_recording_update",
        {"recording_id": 9, "title": "New", "add_tags": ["Kestrel"], "create_missing_tags": True},
        raise_on_error=False,
    )
    assert res.is_error
    assert "More than one tag" in res.content[0].text
    assert not create.called
    assert not patch.called


async def test_update_bad_name_creates_no_tag(api: respx.MockRouter, write_client: Client[Any]) -> None:
    create = api.post("/tags")
    res = await write_client.call_tool(
        "speakr_recording_update",
        {"recording_id": 9, "add_tags": ["Osprey"], "remove_tags": ["Nope"], "create_missing_tags": True},
        raise_on_error=False,
    )
    assert res.is_error
    assert not create.called


async def test_update_second_create_call_creates_nothing(api: respx.MockRouter, write_client: Client[Any]) -> None:
    osprey = {"id": 8, "name": "Osprey", "is_group_tag": False, "can_edit": True}
    api.get("/tags").mock(side_effect=tags_then(TAGS, [*TAGS, osprey], [*TAGS, osprey]))
    tagged = {**recording([]), "tags": [osprey]}
    api.get("/recordings/9").mock(
        side_effect=[respx.MockResponse(json=r) for r in (recording([]), tagged, tagged, tagged)]
    )
    create = api.post("/tags").respond(json=osprey)
    add = api.post("/recordings/9/tags").respond(json={})
    args = {"recording_id": 9, "add_tags": ["Osprey"], "create_missing_tags": True}
    await write_client.call_tool("speakr_recording_update", args)
    res = await write_client.call_tool("speakr_recording_update", args)
    assert create.call_count == 1
    assert add.call_count == 1
    assert "created_tags" not in res.structured_content
    assert res.structured_content["tags"] == ["Osprey"]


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


async def test_process_transcribe_with_hotwords_prompt_and_model(
    api: respx.MockRouter, write_client: Client[Any]
) -> None:
    route = api.post("/recordings/9/transcribe").respond(json={"status": "QUEUED"})
    res = await write_client.call_tool(
        "speakr_recording_process",
        {
            "recording_id": 9,
            "action": "transcribe",
            "hotwords": "Kestrel, Larkspur",
            "initial_prompt": "Harbour planning.",
            "transcription_model": "large-v3",
        },
    )
    assert not res.is_error, res
    assert json.loads(route.calls.last.request.content) == {
        "hotwords": "Kestrel, Larkspur",
        "initial_prompt": "Harbour planning.",
        "transcription_model": "large-v3",
    }


@pytest.mark.parametrize("field", ["hotwords", "initial_prompt", "transcription_model"])
async def test_process_summarize_refuses_transcribe_fields(
    api: respx.MockRouter, write_client: Client[Any], field: str
) -> None:
    route = api.post("/recordings/9/summarize").respond(json={})
    res = await write_client.call_tool(
        "speakr_recording_process", {"recording_id": 9, "action": "summarize", field: "x"}, raise_on_error=False
    )
    assert res.is_error
    assert field in res.content[0].text
    assert "only to action 'transcribe'" in res.content[0].text
    assert not route.called


def speakers_412(named: dict[str, str] | None = None) -> dict[str, Any]:
    named = named or {}
    return {
        "speakers": [
            {"label": label, "identified_name": named.get(label), "segment_count": 5}
            for label in ("SPEAKER_00", "SPEAKER_01")
        ],
        "suggestions": {},
    }


def assigned(participants: str) -> dict[str, Any]:
    return {"success": True, "recording": {"id": 412, "participants": participants}, "summary_queued": False}


async def test_assign_names_two_labels(api: respx.MockRouter, write_client: Client[Any]) -> None:
    api.get("/recordings/412/speakers").respond(json=speakers_412())
    route = api.put("/recordings/412/speakers/assign").respond(json=assigned("Avery Quinn, Rowan Hale"))
    names = {"SPEAKER_00": "Avery Quinn", "SPEAKER_01": "Rowan Hale"}
    res = await write_client.call_tool("speakr_speakers_assign", {"recording_id": 412, "names": names})
    assert not res.is_error, res
    assert json.loads(route.calls.last.request.content) == {"speaker_map": names, "regenerate_summary": False}
    assert res.structured_content == {
        "recording_id": 412,
        "participants": "Avery Quinn, Rowan Hale",
        "assigned": names,
    }


async def test_assign_renames_a_named_label_by_its_current_name(
    api: respx.MockRouter, write_client: Client[Any]
) -> None:
    api.get("/recordings/412/speakers").respond(json=speakers_412({"SPEAKER_01": "Rowan Hale"}))
    route = api.put("/recordings/412/speakers/assign").respond(json=assigned("Rowan Hall"))
    res = await write_client.call_tool(
        "speakr_speakers_assign", {"recording_id": 412, "names": {"SPEAKER_01": "Rowan Hall"}}
    )
    assert not res.is_error, res
    # The segments now carry "Rowan Hale", so that is the key Speakr must match.
    assert json.loads(route.calls.last.request.content)["speaker_map"] == {"Rowan Hale": "Rowan Hall"}


async def test_assign_accepts_a_current_name_as_key(api: respx.MockRouter, write_client: Client[Any]) -> None:
    api.get("/recordings/412/speakers").respond(json=speakers_412({"SPEAKER_01": "Rowan Hale"}))
    route = api.put("/recordings/412/speakers/assign").respond(json=assigned("Rowan Hall"))
    res = await write_client.call_tool(
        "speakr_speakers_assign", {"recording_id": 412, "names": {"rowan hale": "Rowan Hall"}}
    )
    assert not res.is_error, res
    assert json.loads(route.calls.last.request.content)["speaker_map"] == {"Rowan Hale": "Rowan Hall"}


async def test_assign_unknown_key_changes_nothing(api: respx.MockRouter, write_client: Client[Any]) -> None:
    api.get("/recordings/412/speakers").respond(json=speakers_412({"SPEAKER_00": "Avery Quinn"}))
    route = api.put("/recordings/412/speakers/assign")
    res = await write_client.call_tool(
        "speakr_speakers_assign",
        {"recording_id": 412, "names": {"SPEAKER_00": "Avery Quinn", "SPEAKER_07": "Rowan Hale"}},
        raise_on_error=False,
    )
    assert res.is_error
    text = res.content[0].text
    assert "SPEAKER_07" in text
    assert "SPEAKER_00 (Avery Quinn), SPEAKER_01 (unnamed)" in text
    assert not route.called


async def test_assign_conflicting_keys_refused(api: respx.MockRouter, write_client: Client[Any]) -> None:
    api.get("/recordings/412/speakers").respond(json=speakers_412({"SPEAKER_01": "Rowan Hale"}))
    route = api.put("/recordings/412/speakers/assign")
    res = await write_client.call_tool(
        "speakr_speakers_assign",
        {"recording_id": 412, "names": {"SPEAKER_01": "Rowan Hall", "Rowan Hale": "Rowan Hayle"}},
        raise_on_error=False,
    )
    assert res.is_error
    assert not route.called


async def test_assign_no_speakers_yet(api: respx.MockRouter, write_client: Client[Any]) -> None:
    api.get("/recordings/412/speakers").respond(json={"speakers": []})
    route = api.put("/recordings/412/speakers/assign")
    res = await write_client.call_tool(
        "speakr_speakers_assign", {"recording_id": 412, "names": {"SPEAKER_00": "Avery Quinn"}}, raise_on_error=False
    )
    assert res.is_error
    assert "transcribed" in res.content[0].text
    assert not route.called


async def test_assign_transcript_not_ready(api: respx.MockRouter, write_client: Client[Any]) -> None:
    api.get("/recordings/412/speakers").respond(json=speakers_412())
    api.put("/recordings/412/speakers/assign").respond(
        400, json={"error": "Transcript is being processed", "code": "transcript_not_ready_for_edit"}
    )
    res = await write_client.call_tool(
        "speakr_speakers_assign", {"recording_id": 412, "names": {"SPEAKER_00": "Avery Quinn"}}, raise_on_error=False
    )
    assert res.is_error
    assert "Wait until speakr_recording_get shows it finished" in res.content[0].text


# -- config tools ---------------------------------------------------------------------

ME = {
    "group_memberships": [
        {"group_id": 3, "group_name": "Quarry", "role": "member"},
        {"group_id": 4, "group_name": "Harbour Crew", "role": "admin"},
    ]
}


def folder(**overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "id": 9,
        "name": "Harbour",
        "parent_id": None,
        "group_id": None,
        "group_name": None,
        "is_group_folder": False,
        "recording_count": 12,
        "custom_prompt": None,
        "default_hotwords": None,
        "default_initial_prompt": None,
        "default_language": None,
        "default_min_speakers": None,
        "default_max_speakers": None,
        "auto_share_on_apply": False,
        "share_with_group_lead": False,
    }
    base.update(overrides)
    return base


def folders_then(api: respx.MockRouter, *lists: list[dict[str, Any]]) -> None:
    """Each call to GET /folders gets the next list; the last one repeats."""
    api.get("/folders").mock(
        side_effect=[respx.MockResponse(json=items) for items in lists] + [respx.MockResponse(json=lists[-1])] * 5
    )


async def call(client: Client[Any], tool: str, args: dict[str, Any]) -> Any:
    return await client.call_tool(tool, args, raise_on_error=False)


async def test_config_tools_off_without_flag(api: respx.MockRouter, make_server: ServerFactory) -> None:
    async with Client(make_server(write_tools_enabled=True)) as client:
        names = {t.name for t in await client.list_tools()}
    assert names >= RECORDING_WRITE_TOOLS
    assert not names & CONFIG_TOOLS


async def test_config_tools_on_with_both_flags(api: respx.MockRouter, write_client: Client[Any]) -> None:
    names = {t.name for t in await write_client.list_tools()}
    assert CONFIG_TOOLS <= names


async def test_folder_set_hotwords_only(api: respx.MockRouter, write_client: Client[Any]) -> None:
    folders_then(api, [folder()], [folder(default_hotwords="Kestrel, Larkspur")])
    patch = api.patch("/folders/9").respond(json=folder())
    res = await call(write_client, "speakr_folder_update", {"folder": "harbour", "hotwords": "Kestrel, Larkspur"})
    assert not res.is_error, res
    assert json.loads(patch.calls.last.request.content) == {"default_hotwords": "Kestrel, Larkspur"}
    assert res.structured_content["hotwords"] == "Kestrel, Larkspur"
    assert res.structured_content["changed"] == ["hotwords"]
    assert "tag in the web UI" in res.structured_content["note"]


async def test_folder_clear_initial_prompt_says_defaults_apply(
    api: respx.MockRouter, write_client: Client[Any]
) -> None:
    folders_then(api, [folder(default_initial_prompt="A Kestrel recording")], [folder()])
    patch = api.patch("/folders/9").respond(json=folder())
    res = await call(write_client, "speakr_folder_update", {"folder": "Harbour", "initial_prompt": ""})
    assert not res.is_error, res
    assert json.loads(patch.calls.last.request.content) == {"default_initial_prompt": ""}
    assert "account and instance defaults now apply" in res.structured_content["note"]
    assert "initial_prompt" not in res.structured_content


async def test_folder_unknown_name_suggests_and_changes_nothing(
    api: respx.MockRouter, write_client: Client[Any]
) -> None:
    folders_then(api, [folder()])
    patch = api.patch("/folders/9")
    post = api.post("/folders")
    res = await call(write_client, "speakr_folder_update", {"folder": "Harbor", "hotwords": "x"})
    assert res.is_error
    assert "Harbour" in res.content[0].text
    assert not patch.called
    assert not post.called


async def test_folder_create_in_group_with_auto_share(api: respx.MockRouter, write_client: Client[Any]) -> None:
    group_folder = folder(
        id=10, name="Pit", group_id=4, group_name="Harbour Crew", auto_share_on_apply=True, recording_count=0
    )
    folders_then(api, [folder()], [folder(), group_folder])
    api.get("/users/me").respond(json=ME)
    post = api.post("/folders").respond(201, json=group_folder)
    res = await call(
        write_client,
        "speakr_folder_update",
        {"folder": "Pit", "create": True, "group": "harbour crew", "auto_share": True},
    )
    assert not res.is_error, res
    assert json.loads(post.calls.last.request.content) == {
        "name": "Pit",
        "group_id": 4,
        "auto_share_on_apply": True,
    }
    assert res.structured_content["created"] is True
    assert res.structured_content["group"] == "Harbour Crew"
    assert res.structured_content["auto_share"] is True


async def test_folder_create_true_on_existing_folder_changes_it(
    api: respx.MockRouter, write_client: Client[Any]
) -> None:
    folders_then(api, [folder()], [folder(default_language="en")])
    post = api.post("/folders")
    patch = api.patch("/folders/9").respond(json=folder())
    res = await call(write_client, "speakr_folder_update", {"folder": "Harbour", "create": True, "language": "en"})
    assert not res.is_error, res
    assert not post.called
    assert json.loads(patch.calls.last.request.content) == {"default_language": "en"}
    assert res.structured_content["created"] is False


async def test_folder_not_group_admin_changes_nothing(api: respx.MockRouter, write_client: Client[Any]) -> None:
    folders_then(api, [folder()])
    api.get("/users/me").respond(json=ME)
    patch = api.patch("/folders/9")
    res = await call(write_client, "speakr_folder_update", {"folder": "Harbour", "group": "Quarry", "hotwords": "x"})
    assert res.is_error
    assert "Harbour Crew" in res.content[0].text
    assert not patch.called


async def test_folder_unknown_group_lists_administered(api: respx.MockRouter, write_client: Client[Any]) -> None:
    folders_then(api, [folder()])
    api.get("/users/me").respond(json=ME)
    res = await call(write_client, "speakr_folder_update", {"folder": "Harbour", "group": "Nowhere"})
    assert res.is_error
    assert "Groups you administer: Harbour Crew" in res.content[0].text


async def test_folder_unknown_parent_fails_before_any_write(api: respx.MockRouter, write_client: Client[Any]) -> None:
    folders_then(api, [folder(), folder(id=2, name="Clients")])
    patch = api.patch("/folders/9")
    res = await call(write_client, "speakr_folder_update", {"folder": "Harbour", "parent": "Clinets", "hotwords": "x"})
    assert res.is_error
    assert "Clients" in res.content[0].text
    assert not patch.called


async def test_folder_with_subfolders_cannot_change_group(api: respx.MockRouter, write_client: Client[Any]) -> None:
    folders_then(api, [folder(), folder(id=10, name="Child", parent_id=9)])
    api.get("/users/me").respond(json=ME)
    patch = api.patch("/folders/9")
    res = await call(write_client, "speakr_folder_update", {"folder": "Harbour", "group": "Harbour Crew"})
    assert res.is_error
    assert "subfolders" in res.content[0].text
    assert not patch.called


async def test_folder_sharing_change_reports_count(api: respx.MockRouter, write_client: Client[Any]) -> None:
    before = folder(group_id=4, group_name="Harbour Crew", is_group_folder=True)
    folders_then(api, [before], [{**before, "auto_share_on_apply": True}])
    patch = api.patch("/folders/9").respond(json=before)
    res = await call(write_client, "speakr_folder_update", {"folder": "Harbour", "auto_share": True})
    assert not res.is_error, res
    assert json.loads(patch.calls.last.request.content) == {"auto_share_on_apply": True}
    assert res.structured_content["recordings"] == 12
    assert (
        "12 recordings in the folder are now shared with every member of Harbour Crew" in res.structured_content["note"]
    )


async def test_folder_into_group_without_sharing_claims_nothing_ended(
    api: respx.MockRouter, write_client: Client[Any]
) -> None:
    api.get("/users/me").respond(
        json={"group_memberships": [{"group_id": 4, "group_name": "Harbour Crew", "role": "admin"}]}
    )
    before = folder()
    folders_then(api, [before], [{**before, "group_id": 4, "group_name": "Harbour Crew"}])
    api.patch("/folders/9").respond(json=before)
    res = await call(write_client, "speakr_folder_update", {"folder": "Harbour", "group": "Harbour Crew"})
    assert not res.is_error, res
    assert "no longer shares" not in (res.structured_content.get("note") or "")


async def test_folder_lead_only_after_auto_share_off(api: respx.MockRouter, write_client: Client[Any]) -> None:
    before = folder(group_id=4, group_name="Harbour Crew", auto_share_on_apply=True, share_with_group_lead=True)
    folders_then(api, [before], [{**before, "auto_share_on_apply": False}])
    api.patch("/folders/9").respond(json=before)
    res = await call(write_client, "speakr_folder_update", {"folder": "Harbour", "auto_share": False})
    assert not res.is_error, res
    assert "now shared with the admins of Harbour Crew" in res.structured_content["note"]


async def test_folder_sharing_off_says_access_ended(api: respx.MockRouter, write_client: Client[Any]) -> None:
    before = folder(group_id=4, group_name="Harbour Crew", auto_share_on_apply=True)
    folders_then(api, [before], [{**before, "auto_share_on_apply": False}])
    api.patch("/folders/9").respond(json=before)
    res = await call(write_client, "speakr_folder_update", {"folder": "Harbour", "auto_share": False})
    assert not res.is_error, res
    assert "no longer shares its 12 recordings" in res.structured_content["note"]


async def test_folder_update_with_no_folders_suggests_create(api: respx.MockRouter, write_client: Client[Any]) -> None:
    folders_then(api, [])
    res = await call(write_client, "speakr_folder_update", {"folder": "Harbour", "hotwords": "Kestrel"})
    assert res.is_error
    assert "create: true" in res.content[0].text


async def test_folder_auto_share_needs_a_group(api: respx.MockRouter, write_client: Client[Any]) -> None:
    folders_then(api, [folder()])
    patch = api.patch("/folders/9")
    res = await call(write_client, "speakr_folder_update", {"folder": "Harbour", "auto_share": True})
    assert res.is_error
    assert "group" in res.content[0].text
    assert not patch.called


async def test_folder_without_share_scope_names_it(api: respx.MockRouter, write_client: Client[Any]) -> None:
    before = folder(group_id=4, group_name="Harbour Crew")
    folders_then(api, [before])
    api.patch("/folders/9").respond(
        403, json={"error": "scope", "code": "insufficient_scope", "required_scopes": ["share"]}
    )
    res = await call(write_client, "speakr_folder_update", {"folder": "Harbour", "auto_share": True})
    assert res.is_error
    assert "'share' scope" in res.content[0].text


async def test_folder_hotwords_that_did_not_stick_fail(api: respx.MockRouter, write_client: Client[Any]) -> None:
    folders_then(api, [folder()], [folder()])
    api.patch("/folders/9").respond(json=folder())
    res = await call(write_client, "speakr_folder_update", {"folder": "Harbour", "hotwords": "Kestrel"})
    assert res.is_error
    assert "older than the folder hotword fields" in res.content[0].text


async def test_folder_nothing_to_change_refused(api: respx.MockRouter, write_client: Client[Any]) -> None:
    folders_then(api, [folder()])
    res = await call(write_client, "speakr_folder_update", {"folder": "Harbour"})
    assert res.is_error
    assert "Nothing to change" in res.content[0].text


async def test_folder_already_as_requested_writes_nothing(api: respx.MockRouter, write_client: Client[Any]) -> None:
    folders_then(api, [folder(default_hotwords="Kestrel")])
    patch = api.patch("/folders/9")
    res = await call(write_client, "speakr_folder_update", {"folder": "Harbour", "hotwords": "Kestrel"})
    assert not res.is_error, res
    assert not patch.called
    assert "Already as requested" in res.structured_content["note"]


async def test_folder_ambiguous_name_refused(api: respx.MockRouter, write_client: Client[Any]) -> None:
    folders_then(api, [folder(), folder(id=10, group_id=4)])
    res = await call(write_client, "speakr_folder_update", {"folder": "Harbour", "hotwords": "x"})
    assert res.is_error
    assert "ambiguous" in res.content[0].text


KESTREL = {"id": 2, "name": "Kestrel", "is_group_tag": False, "can_edit": True, "custom_prompt": None, "group_id": None}


async def test_tag_create_group_tag_with_auto_share(api: respx.MockRouter, write_client: Client[Any]) -> None:
    api.get("/tags").respond(json={"tags": [{"id": 1, "name": "Client"}]})
    api.get("/users/me").respond(json=ME)
    post = api.post("/tags").respond(
        201, json={"id": 8, "name": "Kestrel", "group_id": 4, "group_name": "Harbour Crew"}
    )
    put = api.put("/tags/8").respond(
        json={"id": 8, "name": "Kestrel", "group_id": 4, "group_name": "Harbour Crew", "auto_share_on_apply": True}
    )
    res = await call(
        write_client,
        "speakr_tag_update",
        {"tag": "Kestrel", "create": True, "group": "Harbour Crew", "auto_share": True},
    )
    assert not res.is_error, res
    assert json.loads(post.calls.last.request.content) == {"name": "Kestrel", "group_id": 4}
    assert json.loads(put.calls.last.request.content) == {"auto_share_on_apply": True}
    assert res.structured_content["created"] is True
    assert res.structured_content["group"] == "Harbour Crew"
    assert res.structured_content["auto_share"] is True


async def test_tag_summary_prompt_only(api: respx.MockRouter, write_client: Client[Any]) -> None:
    api.get("/tags").respond(json={"tags": [KESTREL]})
    put = api.put("/tags/2").respond(json={**KESTREL, "custom_prompt": "Short."})
    count = api.get("/recordings")
    res = await call(write_client, "speakr_tag_update", {"tag": "kestrel", "summary_prompt": "Short."})
    assert not res.is_error, res
    assert json.loads(put.calls.last.request.content) == {"custom_prompt": "Short."}
    assert res.structured_content["summary_prompt"] == "Short."
    assert not count.called
    assert "recordings" not in res.structured_content


async def test_tag_ambiguous_name_refused(api: respx.MockRouter, write_client: Client[Any]) -> None:
    api.get("/tags").respond(json={"tags": [KESTREL, {**KESTREL, "id": 3, "is_group_tag": True, "group_id": 4}]})
    put = api.put("/tags/2")
    res = await call(write_client, "speakr_tag_update", {"tag": "Kestrel", "summary_prompt": "x"})
    assert res.is_error
    assert "ambiguous" in res.content[0].text
    assert not put.called


async def test_tag_unknown_suggests(api: respx.MockRouter, write_client: Client[Any]) -> None:
    api.get("/tags").respond(json={"tags": [KESTREL]})
    res = await call(write_client, "speakr_tag_update", {"tag": "Kestrle", "summary_prompt": "x"})
    assert res.is_error
    assert "Kestrel" in res.content[0].text


async def test_tag_sharing_change_counts_recordings(api: respx.MockRouter, write_client: Client[Any]) -> None:
    api.get("/tags").respond(json={"tags": [{**KESTREL, "group_id": 4}]})
    api.get("/users/me").respond(json=ME)
    api.put("/tags/2").respond(
        json={**KESTREL, "group_id": 4, "group_name": "Harbour Crew", "auto_share_on_apply": True}
    )
    count = api.get("/recordings").respond(json={"recordings": [], "pagination": {"total": 7}})
    res = await call(write_client, "speakr_tag_update", {"tag": "Kestrel", "auto_share": True})
    assert not res.is_error, res
    assert count.calls.last.request.url.params["tag_id"] == "2"
    assert res.structured_content["recordings"] == 7
    assert (
        "7 recordings with the tag are now shared with every member of Harbour Crew" in res.structured_content["note"]
    )


async def test_tag_without_share_scope_names_it(api: respx.MockRouter, write_client: Client[Any]) -> None:
    api.get("/tags").respond(json={"tags": [{**KESTREL, "group_id": 4}]})
    api.put("/tags/2").respond(403, json={"error": "scope", "code": "insufficient_scope"})
    res = await call(write_client, "speakr_tag_update", {"tag": "Kestrel", "auto_share": True})
    assert res.is_error
    assert "'share' scope" in res.content[0].text


async def test_tag_nothing_to_change_refused(api: respx.MockRouter, write_client: Client[Any]) -> None:
    res = await call(write_client, "speakr_tag_update", {"tag": "Client"})
    assert res.is_error
    assert "Nothing to change" in res.content[0].text


async def test_personal_folder_hides_share_flags(api: respx.MockRouter, write_client: Client[Any]) -> None:
    # Speakr keeps both flags true on personal folders, where they do nothing.
    before = folder(auto_share_on_apply=True, share_with_group_lead=True)
    folders_then(api, [before], [{**before, "default_hotwords": "Kestrel"}])
    api.patch("/folders/9").respond(json=before)
    res = await call(write_client, "speakr_folder_update", {"folder": "Harbour", "hotwords": "Kestrel"})
    assert not res.is_error, res
    assert "auto_share" not in res.structured_content
    assert "share_with_group_lead" not in res.structured_content


async def test_unknown_folder_suggests_create(api: respx.MockRouter, write_client: Client[Any]) -> None:
    folders_then(api, [folder()])
    res = await call(write_client, "speakr_folder_update", {"folder": "Quarry", "hotwords": "Kestrel"})
    assert res.is_error
    assert "create: true" in res.content[0].text
