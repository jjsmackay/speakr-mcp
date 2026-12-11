# Proposal

## Why

Teams share meetings in Speakr by filing them in a group folder or tagging them with a group tag set to auto-share. Today an agent can file and tag through `speakr_recording_update`, but it can't see which folders share, and Speakr's responses never say that a share happened. So an agent can share a meeting with a whole group without knowing it, or fail to share one it was asked to share. Collaboration is the main reason teams use this server, so the sharing that a change causes has to be visible before and after the call.

## What Changes

- `speakr_folders_list` shows, for each group folder, who it auto-shares with: the whole group, or the group admins only.
- `speakr_tags_list` shows the same for group tags when Speakr returns the settings. Speakr v0.12.1 returns them; earlier releases leave them out, and then the field is absent and nothing breaks.
- `speakr_recording_update` reports the group auto-shares its folder move and added tags set off, and the ones a move out or a removed tag drops. It reads them from the folder and tag settings, because Speakr's response doesn't report them. When internal sharing is off on the instance, it says no share was made.
- A refusal for the missing `share` scope explains that the folder or tag would share the recording, and how to file it without sharing.
- Tool descriptions tell agents how to share with a group (pick a folder or tag that auto-shares) and to check before filing a meeting into one.

Out of scope: sharing with one person and listing who can see a recording. Speakr's v1 API has no routes for either; an upstream feature request asks for them. A `speakr_recording_share` tool follows once they exist.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `recording-read`: the folder and tag lists report each group folder's and tag's auto-share target.
- `recording-write`: the update result reports the group auto-shares the call set off or dropped, and a missing `share` scope gets a specific fix.

## Impact

- `src/speakr_mcp/models.py`: `Folder` and `Tag` gain `auto_share`; `UpdateResult` gains `sharing`.
- `src/speakr_mcp/tools_read.py`, `tools_write.py`, `client.py` (one cached `/capabilities` read), `errors.py`.
- `tool_budget.json`: a small rise for the new fields and description text.
- Docs: `docs/tools.md`, `README.md`, `CHANGELOG.md`.
- No new tools, no new scopes. Works with Speakr v0.11.10 and later.
