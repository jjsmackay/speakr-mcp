# Changelog

## 0.2.0 - 2026-12-10

- Recording timestamps from the read tools are UTC and end in `Z`. Speakr returned some without a zone, so an agent read a Brisbane morning meeting as the evening before.
- Date filters take a date-time with an offset. Their descriptions say a bare date is a UTC day and how to ask for a local one.
- Listing by folder includes its subfolders. A text search in a folder notes the subfolders it did not search.
- `speakr_recordings_search` takes `only` (`inbox`, `starred` or `archived`) when listing. List results and `speakr_recording_get` show the three flags.
- The `speaker` filter without text is described as what it does: a match on title or participants.
- `speakr_recording_update` sets the meeting date, the folder, and the inbox, starred and archived flags, in the same request as the other fields. A meeting date-time without an offset is refused. `create_missing_tags` creates unknown `add_tags` names as personal tags and lists them in `created_tags`.
- New write tool `speakr_speakers_assign`: names the speakers in one recording, by diarisation label or current name. It never queues a summary.
- Checked against Speakr v0.11.10 on a live instance, with write tools on.

## 0.1.0 - 2026-12-05

- Read tools: `speakr_recordings_search`, `speakr_recording_get`, `speakr_transcript_get`, `speakr_inquire`, `speakr_speakers_list`, `speakr_tags_list`, `speakr_folders_list`.
- Write toolset, off by default: `speakr_recording_update`, `speakr_recording_process`.
- stdio and stateless Streamable HTTP with a bearer token and a Host allowlist.
- HTTP sign-in mode (`SPEAKR_MCP_AUTH=oauth`): an MCP OAuth authorization server in front of the OIDC provider Speakr uses. Each person signs in and acts in Speakr as themselves; the server holds no Speakr token and never calls Speakr's token exchange. Serves under a public URL with a path, keeps encrypted sign-in state on disk, and caches tag and folder names per person. Needs Speakr v0.10.21 or later.
- Serves MCP 2025-11-25 and 2026-07-28.
- Startup stops on a redirect (for example a Cloudflare Access login) and accepts a full-access token with a warning.
- Checked against Speakr v0.11.10 on a live instance.
