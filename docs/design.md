# Design

Read this before you change how speakr-mcp works. The specs in `openspec/specs/` are the binding contract; this is the reasoning behind them.

## Background

Speakr has a REST API (`/api/v1`) with per-user tokens. Each token carries scopes (`read`, `write`, `upload`, `process`, `share`, `delete`, `webhooks`, `account`), can expire or be revoked, and is rate-limited. Speakr's maintainer pointed agent builders at that API instead of building an MCP server into Speakr ([Discussion #389](https://github.com/murtaza-nasir/speakr/discussions/389)). Wrapping the OpenAPI document as one MCP tool per endpoint hands an agent dozens of narrow tools and ids to juggle. This server offers a few tools shaped around what people ask about their meetings.

## Tools

**Task-shaped, few.** Seven read tools and two write tools. One search tool covers words, speakers, tags, folders and dates. It calls Speakr's `/search` when there is text and `/recordings` when there isn't, so the agent doesn't have to choose an endpoint. Each new tool costs every conversation its share of the context window. `tool_budget.json` caps the size of the whole tool list, and a test fails when it grows past the cap.

**Names in, names out.** People and agents talk about "the Board tag". Tag 14 means nothing to them. Tools take tag, folder and speaker names and look up the ids, with tags and folders cached for 60 seconds. An unknown name fails with the closest matches. Results carry names too: tag names, not tag ids.

**Small results.** Every tool returns structured content against an output schema, plus a one-line text summary. The server drops fields with no value. It pages lists with an opaque cursor, at most 100 items a page, and pages transcripts by time, 150 speaker turns by default. A search match's `start_seconds` can go straight into `speakr_transcript_get`, so the agent reads the moment it found instead of the whole meeting. `speakr_recording_get` never includes the transcript.

**Concise by default.** Tools that can return more take a `response_format`. `concise` is enough for most questions, and `detailed` adds what you need less often, such as diarisation labels, calendar events and file details.

**Annotations are explicit.** Every tool sets all four MCP annotations (`readOnlyHint`, `destructiveHint`, `idempotentHint`, `openWorldHint`). MCP's defaults assume a tool is destructive, and a client may use the hints to decide what needs confirmation. `speakr_inquire` changes nothing, but it is marked non-idempotent because the model writes a fresh answer each time.

## Errors

The server turns each Speakr failure into a tool error (`isError: true`) that says what to do next, so the agent can recover by itself:

| Speakr says | The agent is told |
|---|---|
| 401 | The token is invalid, expired or revoked, and where to make a new one |
| 403 `insufficient_scope` | Which scope the token lacks |
| 403 `feature_disabled` | The feature is off on this Speakr instance; for Inquire, to search and read instead |
| 404 | The recording doesn't exist or isn't visible, and to find the id with a search |
| 429 | How many seconds to wait, from `Retry-After` |
| 3xx | The URL doesn't reach Speakr itself, for example because of a login gate |
| Unreachable | The URL, and to check Speakr is running |

Error text never contains a token or a Speakr stack trace. The server masks unexpected exceptions.

## Writing

The write tools exist only when `SPEAKR_WRITE_TOOLS_ENABLED=true`. An agent connected to a default install cannot change anything. When they are on:

- `speakr_recording_update` sends only the fields passed. It adds and removes tags one at a time, so it leaves every other tag alone. It checks every tag name before changing anything, and refuses a call that would change nothing.
- `speakr_recording_process` queues one job per call. It refuses arguments that belong to the other action.

There are no delete, share, webhook or upload tools. A test checks that each tool appears in one of the read set and the write set, and not both. Moving a tool between them means editing those sets, which a reviewer will see.

## Startup

The server fails closed:

- It exits when the URL or token is missing, when Speakr rejects the token, or when Speakr's answer is a redirect.
- It exits when the token lacks `read`, because then no tool can work.
- It warns, but still starts, when it can't reach Speakr, when a token lacks a scope that one tool needs, or when a token has full access.

## Transports

stdio is the default. HTTP mode serves stateless Streamable HTTP at `/mcp`, so any replica can answer any request. It requires a bearer token, compared in constant time, and a `Host` allowlist, and it does not serve the legacy SSE transport. The server speaks MCP 2025-11-25 and 2026-07-28. The dependency pins in `pyproject.toml` say why each bound is there.

## Not built yet

- **Per-user sign-in.** Speakr's `/api/v1/tokens/exchange` can trade a single-sign-on token for a scoped Speakr token. With it, one HTTP instance could serve many users, each acting as themselves. For now, it is one token per instance.
- **Agent evaluations.** The unit tests check behaviour. Nothing yet measures whether an agent picks the right tool for a real question.
