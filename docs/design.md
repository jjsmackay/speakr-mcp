# Design

Read this before you change how speakr-mcp works. The specs in `openspec/specs/` are the binding contract; this is the reasoning behind them.

## Background

Speakr has a REST API (`/api/v1`) with per-user tokens. Each token carries scopes (`read`, `write`, `upload`, `process`, `share`, `delete`, `webhooks`, `account`), can expire or be revoked, and is rate-limited. Speakr's maintainer pointed agent builders at that API instead of building an MCP server into Speakr ([Discussion #389](https://github.com/murtaza-nasir/speakr/discussions/389)). Wrapping the OpenAPI document as one MCP tool per endpoint hands an agent dozens of narrow tools and ids to juggle. This server offers a few tools shaped around what people ask about their meetings.

## Tools

**Task-shaped, few.** Eight read tools, three recording write tools and two config tools. One search tool covers words, speakers, tags, folders and dates. It calls Speakr's `/search` when there is text and `/recordings` when there isn't, so the agent doesn't have to choose an endpoint. Each new tool costs every conversation its share of the context window. `tool_budget.json` caps the size of the whole tool list, and a test fails when it grows past the cap.

**Names in, names out.** People and agents talk about "the Board tag". Tag 14 means nothing to them. Tools take tag, folder and speaker names and look up the ids, with tags and folders cached for 60 seconds. An unknown name fails with the closest matches. Results carry names too: tag names, not tag ids.

**Small results.** Every tool returns structured content against an output schema, plus a one-line text summary. The server drops fields with no value. It pages lists with an opaque cursor, at most 100 items a page, and pages transcripts by time, 150 speaker turns by default. A search match's `start_seconds` can go straight into `speakr_transcript_get`, so the agent reads the moment it found instead of the whole meeting. `speakr_recording_get` never includes the transcript.

**Concise by default.** Tools that can return more take a `response_format`. `concise` is enough for most questions, and `detailed` adds what you need less often, such as diarisation labels, calendar events and file details.

**Annotations are explicit.** Every tool sets all four MCP annotations (`readOnlyHint`, `destructiveHint`, `idempotentHint`, `openWorldHint`). MCP's defaults assume a tool is destructive, and a client may use the hints to decide what needs confirmation. `speakr_inquire` changes nothing, but it is marked non-idempotent because the model writes a fresh answer each time.

## Errors

The server turns each Speakr failure into a tool error (`isError: true`) that says what to do next, so the agent can recover by itself:

| Speakr says | The agent is told |
|---|---|
| 401 | The token is invalid, expired or revoked, and where to make a new one. In sign-in mode: sign in to Speakr with SSO once to link the account, and the client ID the Speakr administrator adds to `SSO_API_ALLOWED_CLIENTS` |
| 403 `insufficient_scope` | Which scope the token lacks. In sign-in mode: which scope, granted through `SSO_API_SCOPES` or `SSO_API_CLIENT_SCOPES` |
| 403 `feature_disabled` | The feature is off on this Speakr instance; for Inquire, to search and read instead |
| 404 | The recording doesn't exist or isn't visible, and to find the id with a search |
| 429 | How many seconds to wait, from `Retry-After` |
| 3xx | The URL doesn't reach Speakr itself, for example because of a login gate |
| Unreachable | The URL, and to check Speakr is running |

Error text never contains a token or a Speakr stack trace. The server masks unexpected exceptions. In sign-in mode the fix is never "make a new token": the person has no token to make.

## Writing

The write tools exist only when `SPEAKR_WRITE_TOOLS_ENABLED=true`. An agent connected to a default install cannot change anything. When they are on:

- `speakr_recording_update` sends only the fields passed. Text fields, meeting date, folder and the inbox, starred and archived flags go in one request, so a call that files, dates and archives a recording succeeds or fails as a whole. It adds and removes tags one at a time, so it leaves every other tag alone. It checks every tag and folder name, and the meeting date's form, before changing anything, and refuses a call that would change nothing.
- A meeting date-time without a zone is refused. Speakr would read it as UTC, which puts a Brisbane meeting ten hours out.
- `create_missing_tags` creates unknown tag names as personal tags, only when asked, so a typo still fails by default with the closest names. The line for library items: folders and tags yes (`speakr_folder_update`, `speakr_tag_update`, below); speakers, groups, users and instance settings no. Those are set in Speakr's UI, and each tool would cost every conversation its definition.
- `speakr_folder_update` and `speakr_tag_update` need `SPEAKR_CONFIG_TOOLS_ENABLED=true` as well, and the server refuses to start with that on and write tools off. A recording edit touches one recording. A folder or tag edit reaches every recording filed under it at its next transcription or summary, and a group, auto-share or share-with-group-lead change shares or unshares them all at once. Operators who allow recording edits shouldn't get that by upgrading. Both tools take a name and `create: bool`, like `create_missing_tags`, so one tool covers create and change; with `create` off a typo fails with the closest names. They check every folder, parent, tag and group name before any write, and a group must be one the person administers, read from `/users/me`, because Speakr's own 403 is vague. The result reports how many recordings a sharing change reached. Startup warns when a scoped token lacks `share`.
- Hotwords and the initial prompt resolve in this order, first non-empty wins: the run, the recording's first tag, its folder, the owner's account settings, the instance defaults. Clearing a folder's value lets the account and instance values through, and the tool says so. Account and instance values are outside `/api/v1`. Speakr's v1 tag routes accept tag hotwords but never store or return them, though the web UI can set them, and a tag's hotwords beat its folder's. So `speakr_tag_update` has no hotword fields, and `speakr_settings_get` and the folder results say tag hotwords can only be checked in the web UI. This is an upstream gap; fixing it would let `speakr_tag_update` gain both fields.
- `speakr_speakers_assign` reads the recording's speakers first. Speakr matches each key against the speaker value in the transcript, the label until someone is named and the name after, and ignores a key that matches nothing. The tool accepts either, sends the current value, and refuses an unknown key before any write. It never asks Speakr to regenerate the summary, which stays with `speakr_recording_process` under the `process` scope.
- `speakr_recording_process` queues one job per call. It refuses arguments that belong to the other action.

There are no delete, share, webhook or upload tools. A test checks that each tool appears in one of the read set and the write set, and not both. Moving a tool between them means editing those sets, which a reviewer will see.

## Startup

The server fails closed:

- It exits when the URL or token is missing, when Speakr rejects the token, or when Speakr's answer is a redirect.
- It exits when the token lacks `read`, because then no tool can work.
- It warns, but still starts, when it can't reach Speakr, when a token lacks a scope that one tool needs, or when a token has full access.

In sign-in mode there is no token to check. The server calls Speakr's unauthenticated `/api/v1/sso/status` instead, and exits on a redirect or a 404, which means a Speakr older than v0.10.21. That call can't tell whether Speakr accepts this server's client ID, so a misconfigured Speakr shows up on the first tool call, as the sign-in error naming the client ID. The server also exits when any sign-in setting is missing or invalid, when a shared token is set alongside them, or when it can't load the provider's discovery document.

## Transports

stdio is the default. HTTP mode serves stateless Streamable HTTP at `/mcp`, so any replica can answer any request. In `bearer` mode it requires a bearer token, compared in constant time, and a `Host` allowlist. In `oauth` mode it serves at `<public URL path>/mcp` behind the sign-in described below. It does not serve the legacy SSE transport. The server speaks MCP 2025-11-25 and 2026-07-28. The dependency pins in `pyproject.toml` say why each bound is there.

## Sign-in

`bearer` mode holds one Speakr token, so everyone who reaches an instance acts as one Speakr user. `oauth` mode lets one instance serve many people, each acting as themselves, without holding any Speakr token.

Speakr v0.10.21 and later accept an access token from the OIDC provider that signs people in to Speakr, when its client is in `SSO_API_ALLOWED_CLIENTS`. The server uses FastMCP's OIDC proxy to get each person such a token:

1. An MCP client registers with the server (dynamic registration, or a client metadata document) and starts an authorization.
2. The server shows a consent page naming the client. It defends against a client riding a session the person already has at the provider.
3. The person signs in at the provider, through one confidential client the server holds there.
4. The server stores the provider's tokens, encrypted, and gives the MCP client a token of its own. That token's audience is the server's MCP endpoint, path included, so a token minted for another server, or the provider's token itself, gets 401.
5. On each request the server swaps its token for the person's provider token, refreshing it when it has expired. Each Speakr call sends that provider token as the bearer, and Speakr checks it and applies the person's recordings, shares and scopes.

The provider token goes only to Speakr, never to the MCP client. The server never calls Speakr's token exchange: Speakr's guidance is that a tool server is never an exchange client, so a model can never mint a stored token. The HTTP client carries no default `Authorization` header in either mode, so a request without a person's token can't fall back to a shared one.

The tag and folder name cache is kept per person, keyed by the provider's subject, so one person's names never resolve another's.

The public URL may carry a path, so several servers can share one host behind a proxy that routes on the path. Every OAuth endpoint and metadata URL comes from that URL, never from request headers. The protected-resource and authorization-server metadata sit at the root with the path inserted, as RFC 9728 and RFC 8414 describe, and OIDC discovery sits under the path. Nothing answers at the bare root `/.well-known/` paths. A test pins the exact set of paths, so a FastMCP upgrade that moves a route fails loudly.

Sign-in state (client registrations, sessions, provider tokens) lives on disk under `SPEAKR_MCP_STATE_DIR`, encrypted with Fernet. One secret, `SPEAKR_MCP_OAUTH_KEY`, drives both the encryption key and the key that signs the server's tokens, through HKDF with a different label for each, so the two keys never coincide. A wrong key makes the stored state unreadable, and the server treats that as signed out rather than failing. One instance per volume: there is no shared store for several replicas.

## Not built yet

- **Agent evaluations.** The unit tests check behaviour. Nothing yet measures whether an agent picks the right tool for a real question.
