# speakr-mcp

[![CI](https://github.com/jjsmackay/speakr-mcp/actions/workflows/ci.yml/badge.svg)](https://github.com/jjsmackay/speakr-mcp/actions/workflows/ci.yml)
[![Licence: MIT](https://img.shields.io/badge/licence-MIT-blue.svg)](LICENSE)
![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-blue.svg)
![MCP 2025-11-25 and 2026-07-28](https://img.shields.io/badge/MCP-2025--11--25%20%7C%202026--07--28-6e56cf.svg)

An [MCP](https://modelcontextprotocol.io) server for [Speakr](https://github.com/murtaza-nasir/speakr), the self-hosted transcription and meeting-notes app. It gives an AI agent such as Claude a small set of tools to find your recordings, read their summaries, notes and transcripts, and ask questions across them.

> "What did we agree with the supplier about delivery dates last month?"
>
> "Find the call where Sam mentioned the budget, and show me what was said around it."
>
> "Summarise every recording tagged *Board* since 1 October."

It talks to Speakr's `/api/v1` REST API with a Speakr API token or, in HTTP sign-in mode, with each person's own single sign-on. I've tested it against Speakr v0.11.10.

## Why this server

- **Task-shaped tools.** One search tool covers words, speakers, tags, folders and dates. The thirteen tools take about 9,000 tokens of definitions with every flag on.
- **Look things up by name.** You pass tags, folders and speakers as names, and the server finds the ids. An unknown name returns the closest matches.
- **Small results.** Each call returns structured data with a one-line summary. The server drops empty fields and pages long transcripts by time, so an agent can jump to the moment a search found.
- **Read-only by default.** You turn on the write tools yourself, and the folder and tag tools with a second switch. There are no delete, share or webhook tools.
- **Errors an agent can act on.** A missing scope, a disabled feature, a rate limit or an unknown recording each comes back with what to do next.
- **Tokens stay secret.** The server sends them in request headers and keeps them out of logs, results and errors.

[docs/design.md](docs/design.md) explains these choices.

## Tools

| Tool | What it does | Token scope |
|---|---|---|
| `speakr_recordings_search` | Find recordings by words, speaker, tag, folder or date | `read` |
| `speakr_recording_get` | One recording's details, summary and notes, or its processing stage | `read` |
| `speakr_transcript_get` | The speaker-labelled transcript, paged by time | `read` |
| `speakr_inquire` | Ask a question across recordings; get an answer with citations | `process` |
| `speakr_speakers_list` | People named in Speakr | `read` |
| `speakr_tags_list` | Your tags; `detailed` shows group, summary prompt, language and speaker counts | `read` |
| `speakr_folders_list` | Your folders; `detailed` shows hotwords, prompts, language, speaker counts and auto-share | `read` |
| `speakr_settings_get` | The transcription connector, what it honours, the models you can pick, and your groups with your role | `read` |
| `speakr_recording_update` | Change title, participants, notes, summary, meeting date or folder; mark read, starred or archived; add or remove tags, creating missing ones on request | `write`, plus `share` for a group folder or tag |
| `speakr_speakers_assign` | Name the people speaking in a recording | `write` |
| `speakr_recording_process` | Queue a recording for transcription (with hotwords, an initial prompt or a model) or summarising again | `process` |
| `speakr_folder_update` | Create or change a folder: parent, group, auto-share, summary prompt, hotwords, initial prompt, language, speaker counts | `write`, plus `share` for group or auto-share changes |
| `speakr_tag_update` | Create or change a tag: group, auto-share, summary prompt | `write`, plus `share` for group or auto-share changes |

The server adds the three recording write tools only when `SPEAKR_WRITE_TOOLS_ENABLED=true`, and the last two, `speakr_folder_update` and `speakr_tag_update`, only when `SPEAKR_CONFIG_TOOLS_ENABLED=true` as well. A folder or tag change reaches every recording filed under it, and a group change shares them. `speakr_inquire` also needs Inquire turned on in Speakr. [docs/tools.md](docs/tools.md) lists every parameter and output.

## Quick start

You need Speakr v0.11 or later, a Speakr API token, and [uv](https://docs.astral.sh/uv/).

**1. Create a token.** In Speakr, open Account settings > API tokens. Choose **Read only** for the read tools. Add `process` for `speakr_inquire`, and `write` if you will turn on the write tools, with `share` to file recordings in group folders or add group tags.

**2. Add the server to your MCP client.**

Claude Code:

```sh
claude mcp add speakr \
  -e SPEAKR_URL=https://speakr.example.com \
  -e SPEAKR_API_TOKEN=your-token \
  -- uvx --from git+https://github.com/jjsmackay/speakr-mcp speakr-mcp
```

Claude Desktop, in `claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "speakr": {
      "command": "uvx",
      "args": ["--from", "git+https://github.com/jjsmackay/speakr-mcp", "speakr-mcp"],
      "env": {
        "SPEAKR_URL": "https://speakr.example.com",
        "SPEAKR_API_TOKEN": "your-token"
      }
    }
  }
}
```

Other clients that start a stdio server take the same command and environment.

**3. Ask about a meeting.** The server checks the token when it starts. If Speakr rejects the token, or the URL doesn't reach Speakr, it exits with a message in the client's MCP log saying what to fix.

To run one shared instance over HTTP in Docker, see [docs/deployment.md](docs/deployment.md). It covers sign-in mode too, where several people use one instance and each acts in Speakr as themselves.

## Configuration

| Variable | Needed | Meaning |
|---|---|---|
| `SPEAKR_URL` | yes | Speakr's base URL, such as `https://speakr.example.com` |
| `SPEAKR_API_TOKEN` | stdio and `bearer` | A Speakr API token. Must not be set in `oauth` mode |
| `SPEAKR_WRITE_TOOLS_ENABLED` | no | `true` adds the three recording write tools. Off by default |
| `SPEAKR_CONFIG_TOOLS_ENABLED` | no | `true` adds `speakr_folder_update` and `speakr_tag_update`, which change settings for every recording in a folder or with a tag. Needs `SPEAKR_WRITE_TOOLS_ENABLED=true` too, or the server won't start. Off by default |
| `SPEAKR_TIMEOUT_SECONDS` | no | Timeout for Speakr calls, default 30. Inquire always gets 120 |
| `SPEAKR_MCP_AUTH` | no | HTTP auth mode: `bearer` (the default) or `oauth` |
| `SPEAKR_MCP_HTTP_TOKEN` | HTTP `bearer` | Bearer token clients must send, at least 32 characters. Must not be set in `oauth` mode |
| `SPEAKR_MCP_ALLOWED_HOSTS` | HTTP `bearer` | Comma-separated `Host` header values to accept. Optional in `oauth` mode, which always accepts the public URL's host on any port. Exact names, no wildcards; an entry with a port matches only that port |
| `SPEAKR_MCP_PUBLIC_URL` | `oauth` | The https URL clients reach the server at, path included, such as `https://mcp.example.com/speakr`. The MCP endpoint is this plus `/mcp` |
| `SPEAKR_MCP_OIDC_DISCOVERY_URL` | `oauth` | The OIDC provider's discovery URL, such as `https://sso.example.com/realms/acme/.well-known/openid-configuration` |
| `SPEAKR_MCP_OIDC_CLIENT_ID` | `oauth` | This server's client ID at the provider |
| `SPEAKR_MCP_OIDC_CLIENT_SECRET` | `oauth` | That client's secret |
| `SPEAKR_MCP_OAUTH_KEY` | `oauth` | A random secret of at least 32 characters. Signs the server's tokens and encrypts its sign-in state |
| `SPEAKR_MCP_STATE_DIR` | `oauth` | A writable directory for sign-in state. Put it on a volume |
| `SPEAKR_MCP_OIDC_SCOPES` | no | Scopes to ask the provider for, default `openid profile email` |

`SPEAKR_URL` has to reach Speakr itself. A login gate such as Cloudflare Access redirects API calls to its login page, and the server refuses to start. Use an address on your network, or one the gate lets through.

## Security

- With a Speakr API token, the server acts as the Speakr user who owns the token. Anyone who can call it can read what that user can read.
- Use the narrowest token that works. The server warns at startup when a token has full access.
- HTTP `bearer` mode needs a bearer token and a `Host` allowlist. Run it on a private network or behind a VPN.
- HTTP `oauth` mode holds no Speakr token. Each person signs in through the OIDC provider Speakr already uses, and Speakr applies that person's own access to every call.
- `speakr_inquire` answers are written by Speakr's language model from transcript text. Treat them as untrusted input.

[SECURITY.md](SECURITY.md) has the full model and how to report a vulnerability.

## Development

```sh
uv sync
uv run pytest                 # unit tests, Speakr mocked
uv run pytest -m live         # read-only checks against a real Speakr; needs SPEAKR_URL and SPEAKR_API_TOKEN
uv run ruff check . && uv run ruff format --check . && uv run mypy
```

[CONTRIBUTING.md](CONTRIBUTING.md) covers how to plan a change and what the tests enforce.

## Licence

[MIT](LICENSE). speakr-mcp is an independent project. The Speakr maintainers don't run it.
