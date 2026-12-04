# Design

This document says why speakr-mcp works the way it does. If you're changing it, read this first. The specs in `openspec/specs/` are the binding contract; this is the reasoning behind them.

## Background

Speakr has a REST API (`/api/v1`) with per-user tokens. Each token carries scopes (`read`, `write`, `upload`, `process`, `share`, `delete`, `webhooks`, `account`), can expire or be revoked, and is rate-limited. Speakr's maintainer prefers that agents use that API rather than a built-in MCP server ([Discussion #389](https://github.com/murtaza-nasir/speakr/discussions/389)). You can wrap the OpenAPI document as one MCP tool per endpoint, but that gives an agent dozens of narrow tools and ids to juggle. This server takes the other route: a few tools shaped around what people ask about their meetings.

## Tools

**Task-shaped, few.** Seven read tools and two write tools. One search tool covers words, speakers, tags, folders and dates. It calls Speakr's `/search` when there is text and `/recordings` when there isn't, so the agent doesn't have to choose an endpoint. Each new tool costs every conversation its share of the context window. `tool_budget.json` caps the size of the whole tool list, and a test fails when it grows past the cap.

**Names in, names out.** Agents work with names. They see "the Board tag", not tag 14. Tools take tag, folder and speaker names and look up the ids, with tags and folders cached for 60 seconds. An unknown name fails with the closest matches. Results carry names too: tag names, not tag ids.

**Small results.** Every tool returns structured content against an output schema, plus a one-line text summary. Fields with no value are dropped. Lists are paged with an opaque cursor at 100 items or fewer. Transcripts are paged by time, 150 speaker turns by default. A search match's `start_seconds` can go straight into `speakr_transcript_get`, so the agent reads the moment it found instead of the whole meeting. `speakr_recording_get` never includes the transcript.

**Concise by default.** Tools that can return more take a `response_format`. `concise` is enough for most questions, and `detailed` adds what you need less often, such as diarisation labels, calendar events and file details.

**Annotations are explicit.** Every tool sets all four MCP annotations (`readOnlyHint`, `destructiveHint`, `idempotentHint`, `openWorldHint`). The defaults assume the worst, and a client may use the hints to decide what needs confirmation. `speakr_inquire` changes nothing, but it is marked non-idempotent because the model writes a fresh answer each time.

## Errors

A Speakr failure becomes a tool error (`isError: true`) that says what to do next, so the agent can recover by itself:

| Speakr says | The agent is told |
|---|---|
| 401 | The token is invalid, expired or revoked, and where to make a new one |
| 403 `insufficient_scope` | Which scope the token lacks |
| 403 `feature_disabled` | The feature is off on this Speakr instance; for Inquire, to search and read instead |
| 404 | The recording doesn't exist or isn't visible, and to find the id with a search |
| 429 | How many seconds to wait, from `Retry-After` |
| 3xx | The URL doesn't reach Speakr directly, for example because of a login gate |
| Unreachable | The URL, and to check Speakr is running |

Error text never contains a token or a Speakr stack trace. Unexpected exceptions are masked.

## Writing

The write tools exist only when `SPEAKR_WRITE_TOOLS_ENABLED=true`. An agent connected to a default install cannot change anything. When they are on:

- `speakr_recording_update` sends only the fields passed. It adds and removes tags one at a time, so tags it wasn't told about are never touched. Every tag name is checked before anything changes, and a call that would change nothing is refused.
- `speakr_recording_process` queues one job per call. Arguments that belong to the other action are refused rather than ignored.

There are no delete, share, webhook or upload tools. A test checks that every tool is listed in exactly one of the read set and the write set. Moving a tool between them has to be deliberate.

## Startup

The server fails closed:

- It exits when the URL or token is missing, when Speakr rejects the token, or when Speakr's answer is a redirect.
- It exits when the token lacks `read`, because then no tool can work.
- It warns, but still starts, when Speakr can't be reached, when a token lacks a scope that one tool needs, or when a token has full access.

## Transports

stdio is the default. HTTP mode serves stateless Streamable HTTP at `/mcp`, so any replica can answer any request. It requires a bearer token, compared in constant time, and a `Host` allowlist, and it does not serve the legacy SSE transport. The server speaks MCP 2025-11-25 and 2026-07-28. The dependency pins in `pyproject.toml` say why each bound is there.

## Not built yet

- **Per-user sign-in.** Speakr's `/api/v1/tokens/exchange` can trade a single-sign-on token for a scoped Speakr token. That route would let one HTTP instance serve many users, each acting as themselves. For now, it is one token per instance.
- **Agent evaluations.** The unit tests check behaviour. They don't measure whether an agent picks the right tool for a real question.
