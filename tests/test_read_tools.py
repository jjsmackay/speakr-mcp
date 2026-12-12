from __future__ import annotations

from typing import Any

import respx
from fastmcp import Client

from speakr_mcp.output import encode_cursor


def sc(res: Any) -> dict[str, Any]:
    assert not res.is_error, res
    data: dict[str, Any] = res.structured_content
    return data


# -- search ---------------------------------------------------------------------------


async def test_text_search_groups_hits(api: respx.MockRouter, mcp_client: Client[Any]) -> None:
    hits = [
        {
            "recording_id": 412,
            "title": "Weekly sync",
            "meeting_date": "2026-09-29T15:00:00Z",
            "field": "transcript",
            "start_time": 754.23,
            "speaker": "Dana",
            "text": f"budget freeze {i}",
        }
        for i in range(5)
    ] + [
        {
            "recording_id": 398,
            "title": "Budget review",
            "meeting_date": None,
            "field": "summary",
            "start_time": None,
            "speaker": None,
            "text": "budget freeze",
        }
    ]
    route = api.get("/search").respond(json={"results": hits, "mode_used": "keyword", "page": 1, "has_more": True})
    res = await mcp_client.call_tool("speakr_recordings_search", {"text": "budget freeze", "tag": "client"})
    data = sc(res)
    assert [r["recording_id"] for r in data["results"]] == [412, 398]
    assert len(data["results"][0]["matches"]) == 3
    assert data["results"][0]["matches"][0] == {
        "field": "transcript",
        "speaker": "Dana",
        "start_seconds": 754.2,
        "text": "budget freeze 0",
    }
    assert "date" not in data["results"][1]  # None pruned
    assert data["next_cursor"]
    params = route.calls.last.request.url.params
    assert params["q"] == "budget freeze"
    assert params["tag_id"] == "1"
    assert params["mode"] == "auto"
    assert "2 recording(s)" in res.content[0].text

    api.get("/search").respond(json={"results": [], "has_more": False})
    await mcp_client.call_tool("speakr_recordings_search", {"text": "budget freeze", "cursor": data["next_cursor"]})
    assert route.calls.last.request.url.params["page"] == "2"


async def test_list_route_without_text(api: respx.MockRouter, mcp_client: Client[Any]) -> None:
    route = api.get("/recordings").respond(
        json={
            "recordings": [
                {
                    "id": 7,
                    "title": "Site walk",
                    "status": "COMPLETED",
                    "meeting_date": "2026-11-30T01:00:00Z",
                    "participants": "Alice, Sam",
                    "audio_duration": 1830.55,
                    "has_summary": True,
                    "tags": [{"id": 2, "name": "Kestrel"}],
                    "folder": {"id": 6, "name": "Site Visits"},
                    "is_shared": True,
                    "owner": {"name": "Sam"},
                },
            ],
            "pagination": {"page": 1, "total": 1, "has_next": False},
        }
    )
    res = await mcp_client.call_tool(
        "speakr_recordings_search", {"folder": "site visits", "date_from": "2026-11-01", "speaker": "Sam"}
    )
    data = sc(res)
    rec = data["results"][0]
    assert rec == {
        "recording_id": 7,
        "title": "Site walk",
        "date": "2026-11-30T01:00:00Z",
        "status": "COMPLETED",
        "participants": "Alice, Sam",
        "duration_seconds": 1830.5,
        "tags": ["Kestrel"],
        "folder": "Site Visits",
        "has_summary": True,
        "shared_by": "Sam",
    }
    assert "next_cursor" not in data
    params = route.calls.last.request.url.params
    assert params["folder_id"] == "6"
    assert params["include_children"] == "true"
    assert params["q"] == "Sam"  # speaker-only searches participants
    assert params["date_field"] == "meeting_date"


async def test_list_folder_includes_subfolders(api: respx.MockRouter, mcp_client: Client[Any]) -> None:
    route = api.get("/recordings").respond(json={"recordings": [], "pagination": {}})
    await mcp_client.call_tool("speakr_recordings_search", {"folder": "Client Calls"})
    params = route.calls.last.request.url.params
    assert params["folder_id"] == "5"
    assert params["include_children"] == "true"


async def test_text_search_notes_subfolders_not_searched(api: respx.MockRouter, mcp_client: Client[Any]) -> None:
    route = api.get("/search").respond(json={"results": [], "has_more": False})
    data = sc(await mcp_client.call_tool("speakr_recordings_search", {"text": "haul road", "folder": "Client Calls"}))
    assert "include_children" not in route.calls.last.request.url.params
    assert route.calls.last.request.url.params["folder_id"] == "5"
    assert "not searched: Site Visits" in data["note"]

    data = sc(await mcp_client.call_tool("speakr_recordings_search", {"text": "haul road", "folder": "Site Visits"}))
    assert "note" not in data  # no subfolders, nothing to say


async def test_unknown_tag_lists_close_names(api: respx.MockRouter, mcp_client: Client[Any]) -> None:
    res = await mcp_client.call_tool("speakr_recordings_search", {"tag": "Kestral"}, raise_on_error=False)
    assert res.is_error
    assert "Kestrel" in res.content[0].text


async def test_cursor_from_other_route_refused(api: respx.MockRouter, mcp_client: Client[Any]) -> None:
    res = await mcp_client.call_tool(
        "speakr_recordings_search", {"text": "abc", "cursor": encode_cursor("list", 2)}, raise_on_error=False
    )
    assert res.is_error
    assert "cursor is not valid" in res.content[0].text


async def test_garbage_cursor_refused(api: respx.MockRouter, mcp_client: Client[Any]) -> None:
    res = await mcp_client.call_tool("speakr_recordings_search", {"cursor": "!!!"}, raise_on_error=False)
    assert res.is_error


async def test_list_dates_marked_utc(api: respx.MockRouter, mcp_client: Client[Any]) -> None:
    api.get("/recordings").respond(
        json={
            "recordings": [
                {"id": 1, "meeting_date": "2026-12-08T22:00:00"},
                {"id": 2, "meeting_date": None, "created_at": "2026-12-09T08:00:00+10:00"},
            ],
            "pagination": {"has_next": False},
        }
    )
    data = sc(await mcp_client.call_tool("speakr_recordings_search", {}))
    assert [r["date"] for r in data["results"]] == ["2026-12-08T22:00:00Z", "2026-12-08T22:00:00Z"]


async def test_search_dates_marked_utc(api: respx.MockRouter, mcp_client: Client[Any]) -> None:
    api.get("/search").respond(
        json={"results": [{"recording_id": 1, "meeting_date": "2026-12-08T22:00:00", "text": "x"}], "has_more": False}
    )
    data = sc(await mcp_client.call_tool("speakr_recordings_search", {"text": "haul road"}))
    assert data["results"][0]["date"] == "2026-12-08T22:00:00Z"


# -- recording ------------------------------------------------------------------------

RECORDING = {
    "id": 9,
    "title": "Haul road review",
    "status": "COMPLETED",
    "meeting_date": "2026-12-01T00:00:00Z",
    "created_at": "2026-12-01T02:00:00Z",
    "participants": "Alice",
    "audio_duration": 600.0,
    "tags": [{"id": 1, "name": "Client"}],
    "folder": None,
    "summary": "## Summary\n- Point",
    "notes": "",
    "events": [{"title": "Follow-up", "start_datetime": "2026-12-08T00:00:00Z"}],
    "file_size": 1000,
    "original_filename": "a.mp3",
    "audio_available": True,
    "error_message": None,
}


async def test_recording_concise(api: respx.MockRouter, mcp_client: Client[Any]) -> None:
    route = api.get("/recordings/9").respond(json=RECORDING)
    data = sc(await mcp_client.call_tool("speakr_recording_get", {"recording_id": 9}))
    assert data == {
        "recording_id": 9,
        "title": "Haul road review",
        "status": "COMPLETED",
        "date": "2026-12-01T00:00:00Z",
        "participants": "Alice",
        "duration_seconds": 600.0,
        "tags": ["Client"],
        "summary": "## Summary\n- Point",
    }
    assert route.calls.last.request.url.params["include"] == "summary,notes"  # never the transcript


async def test_recording_detailed(api: respx.MockRouter, mcp_client: Client[Any]) -> None:
    api.get("/recordings/9").respond(json=RECORDING)
    api.get("/recordings/9/speakers").respond(
        json={
            "speakers": [
                {"label": "SPEAKER_00", "identified_name": "Alice", "speaker_id": 1, "segment_count": 4, "email": "x@y"}
            ]
        }
    )
    data = sc(await mcp_client.call_tool("speakr_recording_get", {"recording_id": 9, "response_format": "detailed"}))
    assert data["speakers"] == [{"label": "SPEAKER_00", "name": "Alice", "segment_count": 4}]
    assert data["events"] == [{"title": "Follow-up", "start": "2026-12-08T00:00:00Z"}]
    assert data["original_filename"] == "a.mp3"


async def test_recording_timestamps_marked_utc(api: respx.MockRouter, mcp_client: Client[Any]) -> None:
    api.get("/recordings/9").respond(
        json={
            **RECORDING,
            "meeting_date": "2026-12-08T22:00:00",
            "created_at": "2026-12-08T23:00:00",
            "completed_at": "2026-12-08T23:05:00",
            "updated_at": "2026-12-08T23:06:00Z",
        }
    )
    api.get("/recordings/9/speakers").respond(json={"speakers": []})
    data = sc(await mcp_client.call_tool("speakr_recording_get", {"recording_id": 9, "response_format": "detailed"}))
    assert data["date"] == "2026-12-08T22:00:00Z"
    assert data["created_at"] == "2026-12-08T23:00:00Z"
    assert data["completed_at"] == "2026-12-08T23:05:00Z"
    assert data["updated_at"] == "2026-12-08T23:06:00Z"


async def test_recording_in_progress_shows_queue(api: respx.MockRouter, mcp_client: Client[Any]) -> None:
    api.get("/recordings/9").respond(json={**RECORDING, "status": "QUEUED", "summary": None})
    api.get("/recordings/9/status").respond(
        json={"status": "QUEUED", "queue_position": 2, "stage": "transcription", "processing_stage": "queued"}
    )
    data = sc(await mcp_client.call_tool("speakr_recording_get", {"recording_id": 9}))
    assert data["processing"] == {"stage": "transcription", "processing_stage": "queued", "queue_position": 2}


# -- transcript -----------------------------------------------------------------------


async def test_transcript_segments_paged(api: respx.MockRouter, mcp_client: Client[Any]) -> None:
    segs = [
        {
            "index": i,
            "speaker": "Dana",
            "speaker_label": "SPEAKER_00",
            "speaker_id": 3,
            "text": f"line {i}",
            "sentence": f"line {i}",
            "start_time": i * 2.0,
            "end_time": i * 2.0 + 1.5,
        }
        for i in range(3)
    ] + [{"index": 3, "speaker": None, "speaker_label": "SPEAKER_01", "text": "  ", "start_time": 6.0, "end_time": 7.0}]
    route = api.get("/recordings/9/transcript").respond(
        json={"format": "json", "kind": "segments", "duration": 1834.2, "segments": segs, "next_start": 8.04}
    )
    res = await mcp_client.call_tool(
        "speakr_transcript_get", {"recording_id": 9, "start_seconds": 0, "max_segments": 3}
    )
    data = sc(res)
    assert data["segments"][0] == {"start": 0.0, "end": 1.5, "speaker": "Dana", "text": "line 0"}
    assert len(data["segments"]) == 3  # blank segment dropped
    assert data["next_start_seconds"] == 8.0
    params = route.calls.last.request.url.params
    assert params["max_segments"] == "3"
    assert params["format"] == "json"
    assert "continue at 8.0s" in res.content[0].text


async def test_transcript_plain_by_offset(api: respx.MockRouter, mcp_client: Client[Any]) -> None:
    raw = "x" * 25_000
    api.get("/recordings/9/transcript").respond(json={"format": "json", "kind": "plain", "segments": [], "raw": raw})
    data = sc(await mcp_client.call_tool("speakr_transcript_get", {"recording_id": 9}))
    assert len(data["text"]) == 20_000
    assert data["next_offset"] == 20_000
    data = sc(await mcp_client.call_tool("speakr_transcript_get", {"recording_id": 9, "offset": 20_000}))
    assert len(data["text"]) == 5_000
    assert "next_offset" not in data


async def test_transcript_bad_window(api: respx.MockRouter, mcp_client: Client[Any]) -> None:
    res = await mcp_client.call_tool(
        "speakr_transcript_get", {"recording_id": 9, "start_seconds": 10, "end_seconds": 5}, raise_on_error=False
    )
    assert res.is_error


# -- inquire --------------------------------------------------------------------------


async def test_inquire_resolves_filters(api: respx.MockRouter, mcp_client: Client[Any]) -> None:
    route = api.post("/inquire").respond(
        json={
            "answer": "We moved it [1].",
            "citations": [
                {
                    "n": 1,
                    "recording_id": 412,
                    "title": "Weekly sync",
                    "start_time": 754,
                    "quote": None,
                    "url": "/recordings/412",
                }
            ],
            "mode_used": "rag",
            "steps": 0,
            "usage": None,
        }
    )
    res = await mcp_client.call_tool(
        "speakr_inquire",
        {
            "question": " What about the haul road? ",
            "tags": ["Kestrel"],
            "folders": ["Client Calls"],
            "speakers": ["Dana"],
        },
    )
    data = sc(res)
    assert data["citations"] == [{"n": 1, "recording_id": 412, "title": "Weekly sync", "start_seconds": 754.0}]
    assert res.content[0].text == "We moved it [1]."
    import json

    body = json.loads(route.calls.last.request.content)
    assert body == {
        "question": "What about the haul road?",
        "scope": "own",
        "mode": "auto",
        "stream": False,
        "filters": {"tag_ids": [2], "folder_ids": [5], "speakers": ["Dana"]},
    }


async def test_inquire_no_filters_key_when_empty(api: respx.MockRouter, mcp_client: Client[Any]) -> None:
    route = api.post("/inquire").respond(json={"answer": "x", "citations": []})
    await mcp_client.call_tool("speakr_inquire", {"question": "anything?", "tags": []})
    import json

    assert "filters" not in json.loads(route.calls.last.request.content)


async def test_inquire_feature_disabled(api: respx.MockRouter, mcp_client: Client[Any]) -> None:
    api.post("/inquire").respond(403, json={"error": "Inquire is off", "code": "feature_disabled"})
    res = await mcp_client.call_tool("speakr_inquire", {"question": "anything?"}, raise_on_error=False)
    assert res.is_error
    assert "speakr_recordings_search" in res.content[0].text


async def test_inquire_needs_process_scope(api: respx.MockRouter, mcp_client: Client[Any]) -> None:
    api.post("/inquire").respond(403, json={"error": "x", "code": "insufficient_scope", "required_scopes": ["process"]})
    res = await mcp_client.call_tool("speakr_inquire", {"question": "anything?"}, raise_on_error=False)
    assert res.is_error
    assert "'process'" in res.content[0].text


# -- lists ----------------------------------------------------------------------------


async def test_speakers_email_only_detailed(api: respx.MockRouter, mcp_client: Client[Any]) -> None:
    api.get("/speakers").respond(
        json={
            "speakers": [
                {"id": 1, "name": "Dana", "use_count": 3, "email": "d@x", "aliases": ["D"], "has_voice_profile": True},
                {"id": 2, "name": "Alice", "use_count": 9, "email": None, "aliases": []},
            ]
        }
    )
    data = sc(await mcp_client.call_tool("speakr_speakers_list", {}))
    assert data["speakers"] == [{"name": "Alice", "use_count": 9}, {"name": "Dana", "use_count": 3}]
    data = sc(await mcp_client.call_tool("speakr_speakers_list", {"name_contains": "d", "response_format": "detailed"}))
    assert data["speakers"] == [
        {"name": "Dana", "use_count": 3, "has_voice_profile": True, "email": "d@x", "aliases": ["D"]}
    ]


async def test_speakers_paged(api: respx.MockRouter, mcp_client: Client[Any]) -> None:
    api.get("/speakers").respond(json={"speakers": [{"id": i, "name": f"P{i}", "use_count": i} for i in range(150)]})
    data = sc(await mcp_client.call_tool("speakr_speakers_list", {}))
    assert len(data["speakers"]) == 100
    data = sc(await mcp_client.call_tool("speakr_speakers_list", {"cursor": data["next_cursor"]}))
    assert len(data["speakers"]) == 50
    assert "next_cursor" not in data


async def test_tags_and_folders(api: respx.MockRouter, mcp_client: Client[Any]) -> None:
    data = sc(await mcp_client.call_tool("speakr_tags_list", {}))
    assert data["tags"][2] == {"name": "Kestrel", "is_group_tag": True, "can_edit": True}
    data = sc(await mcp_client.call_tool("speakr_folders_list", {}))
    assert data["folders"][1] == {
        "name": "Site Visits",
        "parent": "Client Calls",
        "is_group_folder": True,
        "group": "Ops",
        "recording_count": 3,
    }


async def test_folders_off(api: respx.MockRouter, mcp_client: Client[Any]) -> None:
    api.get("/folders").respond(json=[])
    data = sc(await mcp_client.call_tool("speakr_folders_list", {}))
    assert "turned off" in data["note"]
    res = await mcp_client.call_tool("speakr_recordings_search", {"folder": "x"}, raise_on_error=False)
    assert res.is_error
    assert "no folders" in res.content[0].text


async def test_speaker_last_used_marked_utc(api: respx.MockRouter, mcp_client: Client[Any]) -> None:
    api.get("/speakers").respond(json={"speakers": [{"id": 1, "name": "Dana", "last_used": "2026-12-08T22:00:00"}]})
    data = sc(await mcp_client.call_tool("speakr_speakers_list", {}))
    assert data["speakers"][0]["last_used"] == "2026-12-08T22:00:00Z"


async def test_date_filters_with_offset_pass_unchanged(api: respx.MockRouter, mcp_client: Client[Any]) -> None:
    start, end = "2026-12-09T00:00:00+10:00", "2026-12-09T23:59:59+10:00"
    listed = api.get("/recordings").respond(json={"recordings": [], "pagination": {}})
    await mcp_client.call_tool("speakr_recordings_search", {"date_from": start, "date_to": end})
    params = listed.calls.last.request.url.params
    assert (params["date_from"], params["date_to"]) == (start, end)

    searched = api.get("/search").respond(json={"results": [], "has_more": False})
    await mcp_client.call_tool("speakr_recordings_search", {"text": "haul road", "date_from": start, "date_to": end})
    params = searched.calls.last.request.url.params
    assert (params["date_from"], params["date_to"]) == (start, end)


async def test_only_filters_list(api: respx.MockRouter, mcp_client: Client[Any]) -> None:
    route = api.get("/recordings").respond(
        json={"recordings": [{"id": 1, "is_inbox": True, "is_highlighted": False, "is_archived": False}]}
    )
    for value in ("inbox", "starred", "archived"):
        await mcp_client.call_tool("speakr_recordings_search", {"only": value})
        params = route.calls.last.request.url.params
        assert params[value] == "true"
        assert not ({"inbox", "starred", "archived"} - {value}) & set(params.keys())
    data = sc(await mcp_client.call_tool("speakr_recordings_search", {"only": "inbox"}))
    assert data["results"] == [{"recording_id": 1, "inbox": True}]  # false flags dropped


async def test_only_refused_with_text(api: respx.MockRouter, mcp_client: Client[Any]) -> None:
    before = api.calls.call_count
    res = await mcp_client.call_tool(
        "speakr_recordings_search", {"text": "haul road", "only": "archived", "tag": "Client"}, raise_on_error=False
    )
    assert res.is_error
    assert "can't filter by inbox, starred or archived" in res.content[0].text
    assert api.calls.call_count == before  # refused without calling Speakr


async def test_recording_flags(api: respx.MockRouter, mcp_client: Client[Any]) -> None:
    api.get("/recordings/9").respond(json={**RECORDING, "is_inbox": False, "is_highlighted": True, "is_archived": True})
    data = sc(await mcp_client.call_tool("speakr_recording_get", {"recording_id": 9}))
    assert data["archived"] is True
    assert data["starred"] is True
    assert "inbox" not in data


DETAILED_FOLDER = {
    "id": 9,
    "name": "Harbour",
    "parent_id": None,
    "is_group_folder": True,
    "group_name": "Quarry",
    "recording_count": 4,
    "custom_prompt": "Focus on actions.",
    "default_hotwords": "Kestrel, Larkspur",
    "default_initial_prompt": "x" * 2500,
    "default_language": "en",
    "default_min_speakers": 2,
    "default_max_speakers": 6,
    "group_id": 4,
    "auto_share_on_apply": True,
    "share_with_group_lead": False,
}


async def test_folders_detailed_shows_settings(api: respx.MockRouter, mcp_client: Client[Any]) -> None:
    api.get("/folders").respond(json=[DETAILED_FOLDER])
    data = sc(await mcp_client.call_tool("speakr_folders_list", {"response_format": "detailed"}))
    folder = data["folders"][0]
    assert folder["hotwords"] == "Kestrel, Larkspur"
    assert folder["summary_prompt"] == "Focus on actions."
    assert folder["auto_share"] is True
    assert folder["share_with_group_lead"] is False
    assert folder["language"] == "en"
    assert (folder["min_speakers"], folder["max_speakers"]) == (2, 6)
    assert len(folder["initial_prompt"]) == 2000
    assert folder["initial_prompt"].endswith("…")


async def test_folders_concise_shows_no_settings(api: respx.MockRouter, mcp_client: Client[Any]) -> None:
    api.get("/folders").respond(json=[DETAILED_FOLDER])
    folder = sc(await mcp_client.call_tool("speakr_folders_list", {}))["folders"][0]
    assert folder == {
        "name": "Harbour",
        "is_group_folder": True,
        "group": "Quarry",
        "recording_count": 4,
    }


async def test_tags_detailed_shows_settings(api: respx.MockRouter, mcp_client: Client[Any]) -> None:
    api.get("/tags").respond(
        json={
            "tags": [
                {
                    "id": 2,
                    "name": "Kestrel",
                    "is_group_tag": True,
                    "can_edit": True,
                    "group_name": "Quarry",
                    "custom_prompt": "p" * 2500,
                    "default_language": "en",
                    "default_min_speakers": 2,
                    "default_max_speakers": 4,
                }
            ]
        }
    )
    tag = sc(await mcp_client.call_tool("speakr_tags_list", {"response_format": "detailed"}))["tags"][0]
    assert tag["group"] == "Quarry"
    assert len(tag["summary_prompt"]) == 2000
    assert (tag["language"], tag["min_speakers"], tag["max_speakers"]) == ("en", 2, 4)
    concise = sc(await mcp_client.call_tool("speakr_tags_list", {}))["tags"][0]
    assert "summary_prompt" not in concise
    assert "group" not in concise


TRANSCRIPTION = {
    "connector": "whisperx",
    "capabilities": {"hotwords": True, "initial_prompt": True, "speaker_count_control": False},
    "models": [{"value": "large-v3", "label": "Large v3"}],
    "default_model": "large-v3",
}
ME = {
    "group_memberships": [
        {"group_id": 3, "group_name": "Quarry", "role": "member"},
        {"group_id": 4, "group_name": "Harbour", "role": "admin"},
    ]
}


async def test_settings_get(api: respx.MockRouter, mcp_client: Client[Any]) -> None:
    api.get("/transcription").respond(json=TRANSCRIPTION)
    api.get("/users/me").respond(json=ME)
    data = sc(await mcp_client.call_tool("speakr_settings_get", {}))
    assert data["connector"] == "whisperx"
    assert data["capabilities"] == {"hotwords": True, "initial_prompt": True, "speaker_counts": False}
    assert data["models"] == [{"value": "large-v3", "label": "Large v3"}]
    assert data["default_model"] == "large-v3"
    assert data["groups"] == [{"name": "Quarry", "role": "member"}, {"name": "Harbour", "role": "admin"}]
    assert "tag in the web UI beat a folder" in data["note"]


async def test_settings_get_null_connector(api: respx.MockRouter, mcp_client: Client[Any]) -> None:
    api.get("/transcription").respond(json={"connector": None, "capabilities": {}, "models": []})
    api.get("/users/me").respond(json={})
    data = sc(await mcp_client.call_tool("speakr_settings_get", {}))
    assert "connector" not in data
    assert "legacy" in data["note"]


async def test_settings_get_says_when_hotwords_ignored(api: respx.MockRouter, mcp_client: Client[Any]) -> None:
    api.get("/transcription").respond(
        json={"connector": "plain", "capabilities": {"hotwords": False, "initial_prompt": False}, "models": []}
    )
    api.get("/users/me").respond(json=ME)
    data = sc(await mcp_client.call_tool("speakr_settings_get", {}))
    assert "ignores hotwords" in data["note"]
