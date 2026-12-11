# Proposal

## Why

Transcripts are picking up invented speech from initial prompts and hotword lists, summaries have stopped, and recordings are filed by hand. Fixing that means reading and changing folder and tag settings, and re-transcribing with better hotwords. Today an agent can do none of it: the server has no tools for folders or tags as library items, and `speakr_recording_process` can't pass hotwords. Speakr's `/api/v1` already covers all of this under the `read`, `write`, `share` and `process` scopes, so the tools work with scoped tokens and with per-user sign-in.

## What Changes

- `speakr_folders_list` and `speakr_tags_list` take `response_format`. `detailed` adds each item's transcription and summary settings: hotwords, initial prompt, summary prompt, language, speaker counts, group, and the auto-share flags.
- New read tool `speakr_settings_get`: the active transcription connector, which optional fields it honours (hotwords, initial prompt, speaker counts), the selectable models and the default, and the user's groups with their role in each.
- `speakr_recording_process` with `action: transcribe` takes `hotwords`, `initial_prompt` and `transcription_model` for that run.
- New write tool `speakr_folder_update`: creates a folder (with `create: true`) or changes one by name. It sets name, parent, group, auto-share flags, summary prompt, hotwords, initial prompt, language and speaker counts, and sends only the fields passed.
- New write tool `speakr_tag_update`: creates or changes a tag by name. It sets name, group, auto-share flags and summary prompt. Speakr's v1 tag routes drop hotwords and initial prompt, so this tool doesn't offer them.
- The two new write tools are registered only when both `SPEAKR_WRITE_TOOLS_ENABLED` and a new `SPEAKR_CONFIG_TOOLS_ENABLED` are `true`. A folder or tag change reaches every recording filed under it, and moving one into a group shares those recordings, so this is a bigger switch than editing one recording.
- `docs/design.md` drops "no tools to manage tags, folders or speakers" and explains the new line: folders and tags yes, speakers, groups, users and instance settings no.
- `tool_budget.json` gets a higher cap, with the reason recorded.

Out of scope:

- Admin routes (`/admin/*`, `/api/admin/*`). They take only a full-access token of an admin user, they're undocumented, and they don't work with sign-in tokens.
- Account-level hotwords and initial prompt (Account settings > Transcription), and the admin defaults. Speakr applies these when a folder sets none. `/api/v1` can't read or change them.
- Deleting folders or tags, groups, users, webhooks, and transcript-quality analysis tools. The read tools already support analysis.

## Capabilities

### New Capabilities
- `library-config`: reading and changing the folder and tag settings that drive transcription, summaries and sharing, plus discovering the active transcription connector and the user's groups.

### Modified Capabilities
- `recording-write`: queueing transcription accepts hotwords, an initial prompt and a model. The write-tool list and the flag that gates it change.
- `recording-read`: folder and tag listings gain a `detailed` form that shows their settings.

## Impact

- Code: `tools_read.py` (list detail, `speakr_settings_get`), `tools_write.py` (two tools, process fields), `models.py`, `client.py` (folder and tag create/update, `/transcription`, `/users/me`), `config.py` and `server.py` (the new flag, and a startup scope check for `share` when config tools are on).
- Tests: read, write, guardrail and startup tests. `tool_budget.json`.
- Docs: `docs/design.md`, README environment table.
- Speakr: needs a version with `GET /api/v1/transcription` and folder hotword fields. The upstream source at c52a8359 has both.
