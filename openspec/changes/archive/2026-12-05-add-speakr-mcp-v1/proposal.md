# Proposal

## Why

Speakr has no MCP server, and the maintainer declined to build one (Discussion #389). The only community server wraps the OpenAPI document one tool per endpoint, and serves one static token. Agents need a small, task-shaped way to find and read recordings. The reasoning is in `docs/design.md`.

## What Changes

- New Python MCP server, `speakr-mcp`, against the Speakr `/api/v1` REST API (upstream v0.11.x).
- Read tools: search recordings, get a recording, page through a transcript, ask across recordings (Inquire), list speakers, tags and folders.
- Write toolset, unregistered unless an env flag turns it on: update a recording's fields and tags, queue re-transcription or re-summarisation.
- Transports: stdio (default), and stateless Streamable HTTP that refuses to start without a bearer token and a Host allowlist.
- One Speakr API token per server process, from env. Per-user OAuth through `/api/v1/tokens/exchange` is out of scope.
- Shares, deletes, webhooks and upload are out of scope.

## Capabilities

### New Capabilities
- `recording-read`: finding recordings and reading their metadata, summaries, notes, transcripts, and the speakers, tags and folders used to filter them.
- `recording-inquire`: answering a question across recordings with Speakr's own Inquire.
- `recording-write`: the opt-in tools that change a recording or queue it for processing.
- `server-runtime`: configuration, transports, auth, error reporting and response-size rules every tool follows.

### Modified Capabilities

## Impact

- New repo with a Python package, Dockerfile, CI and tests. No change to Speakr.
- Needs a Speakr API token: `read` for the read tools, plus `process` for Inquire, plus `write` and `process` for the write toolset.
- Every tool call is a Speakr API call and counts against Speakr's per-token rate limits (120/min read, 10/min process).
