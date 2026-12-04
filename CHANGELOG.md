# Changelog

## 0.1.0 - 2026-12-05

- Read tools: `speakr_recordings_search`, `speakr_recording_get`, `speakr_transcript_get`, `speakr_inquire`, `speakr_speakers_list`, `speakr_tags_list`, `speakr_folders_list`.
- Write toolset, off by default: `speakr_recording_update`, `speakr_recording_process`.
- stdio and stateless Streamable HTTP with a bearer token and a Host allowlist.
- Serves MCP 2025-11-25 and 2026-07-28.
- Startup stops on a redirect (for example a Cloudflare Access login) and accepts a full-access token with a warning.
- Checked against Speakr v0.11.10 on a live instance.
