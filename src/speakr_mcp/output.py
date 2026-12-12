"""Shared output helpers: compact structured content plus a short text summary."""

from __future__ import annotations

import base64
import json
from datetime import UTC, datetime
from typing import Any, Literal

from fastmcp.exceptions import ToolError
from fastmcp.tools import ToolResult
from mcp.types import TextContent
from pydantic import BaseModel

ResponseFormat = Literal["concise", "detailed"]

MAX_PROMPT_CHARS = 2_000


def prune(value: Any) -> Any:
    """Drop None, empty strings, empty lists and empty dicts, recursively."""
    if isinstance(value, dict):
        out = {k: prune(v) for k, v in value.items()}
        return {k: v for k, v in out.items() if v not in (None, "", [], {})}
    if isinstance(value, list):
        return [prune(v) for v in value if v not in (None, "", [], {})]
    return value


def result(model: BaseModel, summary: str) -> ToolResult:
    data = prune(model.model_dump(mode="json"))
    return ToolResult(content=[TextContent(type="text", text=summary)], structured_content=data)


def schema(model: type[BaseModel]) -> dict[str, Any]:
    """The model's output schema, without what costs tokens and tells the model nothing.

    Results never carry null or empty fields (see `result`), so a field's null branch and its
    default go, and so do pydantic's generated titles.
    """
    compact: dict[str, Any] = _compact(model.model_json_schema())
    return compact


def _compact(node: Any) -> Any:
    if isinstance(node, list):
        return [_compact(n) for n in node]
    if not isinstance(node, dict):
        return node
    out: dict[str, Any] = {}
    for key, value in node.items():
        if key in ("title", "default"):
            continue
        if key in ("properties", "$defs"):
            out[key] = {name: _compact(sub) for name, sub in value.items()}
        else:
            out[key] = _compact(value)
    branches = out.get("anyOf")
    if isinstance(branches, list):
        kept = [b for b in branches if b != {"type": "null"}]
        if len(kept) == 1 and isinstance(kept[0], dict):
            del out["anyOf"]
            out = {**kept[0], **out}
        else:
            out["anyOf"] = kept
    return out


def encode_cursor(route: str, page: int) -> str:
    raw = json.dumps({"r": route, "p": page}, separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def decode_cursor(cursor: str | None, route: str) -> int:
    if not cursor:
        return 1
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        data = json.loads(base64.urlsafe_b64decode(padded.encode()))
        page = int(data["p"])
        if data["r"] != route or page < 1:
            raise ValueError
    except (ValueError, KeyError, TypeError):
        raise ToolError(
            "That cursor is not valid for this search. Pass the next_cursor from the previous result, "
            "with the same filters, or leave cursor out to start again."
        ) from None
    return page


def clip(text: str | None, limit: int) -> str | None:
    if text is None or len(text) <= limit:
        return text
    return text[: limit - 1].rstrip() + "…"


def folder_settings(f: dict[str, Any]) -> dict[str, Any]:
    """A folder's transcription, summary and sharing settings, from Speakr's folder object.

    Speakr keeps the share flags on personal folders too, where they do nothing, so they are
    shown only for a group folder.
    """
    grouped = f.get("group_id") is not None
    return {
        "auto_share": f.get("auto_share_on_apply") if grouped else None,
        "share_with_group_lead": f.get("share_with_group_lead") if grouped else None,
        "summary_prompt": clip(f.get("custom_prompt"), MAX_PROMPT_CHARS),
        "hotwords": f.get("default_hotwords"),
        "initial_prompt": clip(f.get("default_initial_prompt"), MAX_PROMPT_CHARS),
        "language": f.get("default_language"),
        "min_speakers": f.get("default_min_speakers"),
        "max_speakers": f.get("default_max_speakers"),
    }


def utc(value: Any) -> str | None:
    """A Speakr timestamp in UTC, ending in Z.

    Speakr stores naive UTC, so a value without a zone gains Z and a value with an offset is
    converted. Empty stays empty; anything that isn't a timestamp passes through unchanged.
    """
    if value is None or value == "":
        return None
    text = str(value)
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return text
    parsed = parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed.astimezone(UTC)
    return parsed.isoformat().replace("+00:00", "Z")
