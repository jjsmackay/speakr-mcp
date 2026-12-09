"""Opt-in checks against a real Speakr instance: `uv run pytest -m live`.

Needs SPEAKR_URL and SPEAKR_API_TOKEN (a read-only token is enough). Read tools only; nothing is changed.
Record anything this finds in docs/LIVE_FINDINGS.md.
"""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from typing import Any

import pytest
from fastmcp import Client

from speakr_mcp.client import SpeakrClient
from speakr_mcp.config import Settings
from speakr_mcp.server import build_server, check_token

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(
        not (os.environ.get("SPEAKR_URL") and os.environ.get("SPEAKR_API_TOKEN")),
        reason="SPEAKR_URL and SPEAKR_API_TOKEN not set",
    ),
]


@pytest.fixture
async def live() -> AsyncIterator[Client[Any]]:
    settings = Settings.from_env()
    await check_token(settings)
    async with Client(build_server(settings, SpeakrClient(settings))) as client:
        yield client


async def test_list_and_read(live: Client[Any]) -> None:
    res = await live.call_tool("speakr_recordings_search", {"limit": 3})
    assert not res.is_error, res.content
    results = res.structured_content.get("results", [])
    if not results:
        pytest.skip("No recordings on this instance")
    assert all(r["date"].endswith("Z") for r in results if r.get("date")), results
    rid = results[0]["recording_id"]
    detail = await live.call_tool("speakr_recording_get", {"recording_id": rid, "response_format": "detailed"})
    assert not detail.is_error, detail.content
    for field in ("date", "created_at", "completed_at", "updated_at"):
        value = detail.structured_content.get(field)
        assert value is None or value.endswith("Z"), (field, value)
    transcript = await live.call_tool("speakr_transcript_get", {"recording_id": rid, "max_segments": 5})
    assert not transcript.is_error, transcript.content


async def test_text_search(live: Client[Any]) -> None:
    res = await live.call_tool("speakr_recordings_search", {"text": "the meeting", "limit": 5})
    assert not res.is_error, res.content


async def test_lists(live: Client[Any]) -> None:
    for name in ("speakr_speakers_list", "speakr_tags_list", "speakr_folders_list"):
        res = await live.call_tool(name, {})
        assert not res.is_error, (name, res.content)
