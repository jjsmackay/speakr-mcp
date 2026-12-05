# Changelog

## 0.1.0 - unreleased

- Read tools: `speakr_recordings_search`, `speakr_recording_get`, `speakr_transcript_get`, `speakr_inquire`, `speakr_speakers_list`, `speakr_tags_list`, `speakr_folders_list`.
- Write toolset, off by default: `speakr_recording_update`, `speakr_recording_process`.
- stdio and stateless Streamable HTTP with a bearer token and a Host allowlist.
- HTTP sign-in mode (`SPEAKR_MCP_AUTH=oauth`): an MCP OAuth authorization server in front of the OIDC provider Speakr uses. Each person signs in and acts in Speakr as themselves; the server holds no Speakr token and never calls Speakr's token exchange. Serves under a public URL with a path, keeps encrypted sign-in state on disk, and caches tag and folder names per person. Needs Speakr v0.10.21 or later.
- Serves MCP 2025-11-25 and 2026-07-28.
- Startup stops on a redirect (for example a Cloudflare Access login) and accepts a full-access token with a warning.
- Checked against Speakr v0.11.10 on a live instance.
