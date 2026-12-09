# Proposal

## Why

With write tools on, an agent can change a recording's text and tags and queue processing, but it cannot do the edits people make by hand after every meeting: file the recording, set its date, mark it read or starred, archive it, and name its speakers. It also cannot tag a recording with a tag that doesn't exist yet. Speakr's API allows all of these.

## What Changes

- `speakr_recording_update` gains `meeting_date`, `folder` (by name, or `""` to take it out of its folder), `inbox`, `starred` and `archived`, and `create_missing_tags`.
- New `speakr_speakers_assign`: names the people in one recording, keyed by diarisation label or by the name a person already has there.
- No new setting. Both stay behind `SPEAKR_WRITE_TOOLS_ENABLED` and need the `write` scope. Moving a recording into a group folder, like applying a group tag, can share it and then also needs `share`.

Depends on `fix-read-dates-and-filters`, which ships first: it adds the inbox, starred and archived state to the read tools and sets the date rule this change follows.

Out of scope: creating, updating or deleting tags, folders and speakers as library items; deleting anything; regenerating the summary from `speakr_speakers_assign` (use `speakr_recording_process`). A later change can add library management if people ask for it.

## Capabilities

### Modified Capabilities
- `recording-write`: `speakr_recording_update` changes more fields and can create missing tags; a new requirement covers naming speakers; the default-off requirement names the new tool.

## Impact

- Code: `tools_write.py`, `client.py` (tag create, speaker assign; tag cache dropped after a create), `models.py` (`UpdateResult` fields, `AssignResult`), `errors.py` if a new code needs a fix.
- Tests: unit tests per scenario against mocked Speakr; `tool_budget.json` measured.
- Docs: `docs/tools.md`, `docs/design.md` (writing section), `README.md` (tool list, scopes), `CHANGELOG.md`.
