from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from typing import Any

import pytest
import respx
from fastmcp import Client, FastMCP

from speakr_mcp.client import SpeakrClient
from speakr_mcp.config import Settings
from speakr_mcp.server import build_server

BASE = "https://speakr.test"
API = f"{BASE}/api/v1"
TOKEN = "spk-test-token-value-do-not-leak"
HTTP_TOKEN = "h" * 40

TAGS = [
    {"id": 1, "name": "Client", "is_group_tag": False, "can_edit": True},
    {"id": 2, "name": "Kestrel", "is_group_tag": True, "can_edit": True},
    {"id": 3, "name": "Internal", "is_group_tag": False, "can_edit": True},
]
FOLDERS = [
    {"id": 5, "name": "Client Calls", "parent_id": None, "is_group_folder": False, "recording_count": 12},
    {
        "id": 6,
        "name": "Site Visits",
        "parent_id": 5,
        "is_group_folder": True,
        "group_name": "Ops",
        "recording_count": 3,
    },
]


def make_settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {"speakr_url": BASE, "api_token": TOKEN}
    values.update(overrides)
    return Settings(**values)


@pytest.fixture
def api() -> respx.MockRouter:
    with respx.mock(base_url=API, assert_all_called=False) as router:
        router.get("/tags").respond(json={"tags": TAGS})
        router.get("/folders").respond(json=FOLDERS)
        yield router


ServerFactory = Callable[..., FastMCP]


@pytest.fixture
def make_server() -> ServerFactory:
    def factory(**overrides: Any) -> FastMCP:
        settings = make_settings(**overrides)
        return build_server(settings, SpeakrClient(settings))

    return factory


@pytest.fixture
async def mcp_client(api: respx.MockRouter, make_server: ServerFactory) -> AsyncIterator[Client[Any]]:
    async with Client(make_server()) as client:
        yield client


@pytest.fixture
async def write_client(api: respx.MockRouter, make_server: ServerFactory) -> AsyncIterator[Client[Any]]:
    async with Client(make_server(write_tools_enabled=True)) as client:
        yield client
