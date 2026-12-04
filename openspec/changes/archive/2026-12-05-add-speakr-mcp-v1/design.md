# Design

## Context

Speakr v0.11.10 exposes `/api/v1` with per-user, scoped, expiring tokens sent in a header. Errors carry a stable `code`. Rate limits are per token and per endpoint (read 120/min, process 10/min, search 30/min). The relevant routes are `GET /recordings`, `/search`, `/recordings/{id}`, `/recordings/{id}/status`, `/recordings/{id}/transcript`, `/recordings/{id}/speakers`, `/tags`, `/folders`, `/speakers`, `/tokens/current`, `POST /inquire`, `PATCH /recordings/{id}`, `POST`/`DELETE /recordings/{id}/tags`, `POST /recordings/{id}/transcribe` and `/summarize`.

## Goals / Non-Goals

**Goals:**
- Nine tools in total, each a whole job for the agent.
- Names in, names out for tags and folders.

**Non-Goals:**
- Per-user OAuth and token exchange. One token per process; a shared HTTP deployment serves one Speakr user.
- MCP Registry publishing, resources and prompts.

## Decisions

- **FastMCP 4 on `mcp` 2.3.** Pinned `fastmcp>=4.2,<5` and `mcp>=2.3,<3`: the SDK serves 2025-11-25 and 2026-07-28. Alternative was FastMCP 3, which stays on 2025-11-25.
- **One HTTP client per process** (`httpx.AsyncClient`, token in `Authorization: Bearer`, 30 s timeout, 120 s for Inquire). No retry on 429: the agent gets the wait time and decides.
- **Search picks its route.** Text goes to `/search` (`mode=auto`), and hits are grouped by recording, with at most three snippets each. No text goes to `/recordings`, with `q=<speaker>` when only a speaker is given, because `/search` requires `q` and `/recordings` searches participants. The cursor is base64 JSON `{"p": page}` tied to the route, so it can't be replayed against the other one.
- **Name resolution** goes through `GET /tags` and `GET /folders`, cached for 60 s per process. An unknown name is a tool error that lists the closest matches (difflib).
- **Transcript paging** uses Speakr's own `start`, `end` and `max_segments` with `next_start`. Segments are trimmed to `start`, `end`, `speaker` and `text`. Plain transcripts are sliced by character offset in the server.
- **Errors.** Every Speakr failure raises `ToolError`, which FastMCP returns as `isError: true`. One mapping table from (status, code) to fix text.
- **Results.** Tools return `ToolResult` with a one-line text summary and structured content built from Pydantic models, with `None` and empty values removed. The output schema comes from the same models.
- **Write gating.** Write tools sit in their own module and are registered only when `SPEAKR_WRITE_TOOLS_ENABLED=true`. Tool names are listed in `READ_TOOLS` and `WRITE_TOOLS`, and a test checks every registered tool is in exactly one. Section 7's first preference (off by default) is the guard. Two-stage confirmation is deferred: the server has no delete tool.
- **Tag edits** use `POST /recordings/{id}/tags` for adds and `DELETE /recordings/{id}/tags/{tag_id}` for removes, rather than `PUT`, so tags the agent didn't name are never sent and can't be dropped.
- **HTTP auth** is a small ASGI middleware with a static bearer token compared through `hmac.compare_digest`, exempting `GET /health`. FastMCP's `StaticTokenVerifier` is documented as test-only. Host and Origin checks use FastMCP's `host_origin_protection=True` with `SPEAKR_MCP_ALLOWED_HOSTS`.

## Risks / Trade-offs

- [One token serves every HTTP caller] → HTTP mode is documented as single-user, LAN-only, behind a bearer token. Per-user OAuth through token exchange is the next change.
- [Inquire answers are untrusted model text that can contain HTML] → Passed through as text for the model. The description says the answer is Speakr's model output.
- [Speakr API drift] → An opt-in live suite (`pytest -m live`) against a real instance. `/api/v1/capabilities` is logged at startup.
- [Token budget creep] → `tool_budget.json` records the tool-list size, and a test fails when it grows past the budget.

## Migration Plan

New service. Deploy as a container when HTTP is wanted, or run with `uvx`/`uv run` over stdio. Rollback is removing the client config entry.
