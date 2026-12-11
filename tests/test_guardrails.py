"""Checks that keep every tool inside the MCP guidelines."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import respx
from fastmcp import Client

from speakr_mcp.server import ALL_TOOLS
from speakr_mcp.tools_read import READ_TOOLS
from speakr_mcp.tools_write import CONFIG_TOOLS, WRITE_TOOLS

BUDGET_FILE = Path(__file__).resolve().parents[1] / "tool_budget.json"
HINTS = ("read_only_hint", "destructive_hint", "idempotent_hint", "open_world_hint")


async def all_tools(api: respx.MockRouter, write_client: Client[Any]) -> list[Any]:
    return list(await write_client.list_tools())


async def test_every_tool_classified_once(api: respx.MockRouter, write_client: Client[Any]) -> None:
    names = {t.name for t in await all_tools(api, write_client)}
    assert not READ_TOOLS & WRITE_TOOLS
    unclassified = names - ALL_TOOLS
    assert not unclassified, f"Add these tools to READ_TOOLS or WRITE_TOOLS: {unclassified}"
    assert names == ALL_TOOLS, f"Classified but not registered: {ALL_TOOLS - names}"


async def test_all_thirteen_tools_registered(api: respx.MockRouter, write_client: Client[Any]) -> None:
    names = {t.name for t in await all_tools(api, write_client)}
    assert len(ALL_TOOLS) == 13
    assert names == ALL_TOOLS
    assert CONFIG_TOOLS <= WRITE_TOOLS


async def test_annotations_explicit(api: respx.MockRouter, write_client: Client[Any]) -> None:
    for tool in await all_tools(api, write_client):
        assert tool.annotations is not None, tool.name
        for hint in HINTS:
            assert getattr(tool.annotations, hint) is not None, f"{tool.name} is missing {hint}"
        if tool.name in READ_TOOLS:
            assert tool.annotations.read_only_hint is True, tool.name
            assert tool.annotations.destructive_hint is False, tool.name
        else:
            assert tool.annotations.read_only_hint is False, tool.name


async def test_names_descriptions_schemas(api: respx.MockRouter, write_client: Client[Any]) -> None:
    for tool in await all_tools(api, write_client):
        assert re.fullmatch(r"speakr_[a-z0-9_]+", tool.name), tool.name
        assert tool.description and len(tool.description) > 60, tool.name
        assert tool.output_schema and tool.output_schema.get("type") == "object", tool.name
        for pname, prop in tool.input_schema.get("properties", {}).items():
            assert pname != "id", f"{tool.name}: name the id, for example recording_id"
            assert "description" in prop or pname in {"date_from", "date_to"} or "$ref" in prop, f"{tool.name}.{pname}"


def tool_list_tokens(tools: list[Any]) -> int:
    payload = [
        {"name": t.name, "description": t.description, "input": t.input_schema, "output": t.output_schema}
        for t in tools
    ]
    # About four characters per token for English and JSON.
    return len(json.dumps(payload, separators=(",", ":"))) // 4


async def test_token_budget(api: respx.MockRouter, write_client: Client[Any]) -> None:
    budget = json.loads(BUDGET_FILE.read_text())
    tools = await all_tools(api, write_client)
    used = tool_list_tokens(tools)
    assert used <= budget["max_tokens"], (
        f"Tool list is ~{used} tokens, over the {budget['max_tokens']} budget in tool_budget.json. "
        "Trim descriptions or schemas, or raise the budget in the same change and say why."
    )
