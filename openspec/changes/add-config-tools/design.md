# Design

## Context

See proposal.md for the motivation. These facts come from Speakr at c52a8359 (`src/api/api_v1.py`, `src/services/transcription_defaults.py`, `docs/user-guide/api-reference.md`) and shape the approach:

- Transcription settings resolve in this order, first non-empty wins: the request, then the recording's first tag, then its folder, then the owner's account settings, then the admin defaults (`admin_default_hotwords`, `admin_default_initial_prompt`). An empty value is stored as null, so clearing a folder's prompt lets the account and admin values through. It does not block them.
- `POST /api/v1/folders` and `PATCH /api/v1/folders/{id}` accept every folder field, including `default_hotwords`, `default_initial_prompt`, `custom_prompt`, `group_id`, `parent_id`, `auto_share_on_apply` and `share_with_group_lead`.
- `POST` and `PUT /api/v1/tags` validate `default_hotwords` and `default_initial_prompt` but never store them, and `GET /api/v1/tags` doesn't return them or the auto-share flags, though its OpenAPI schema lists the hotword fields. The web UI can set tag hotwords. This is an upstream gap.
- `GET /api/v1/tags` has no recording count. `GET /api/v1/recordings` filtered by tag does, through its total.
- A group, auto-share or share-with-group-lead change shares or unshares the existing recordings at once, and needs the `share` scope. Speakr checks the scope before changing anything.
- `/api/v1` has no group endpoints. `GET /api/v1/users/me` returns `group_memberships` with `group_id`, `group_name` and `role`.
- `GET /api/v1/transcription` returns the connector, its capability flags, the selectable models and the default model.
- Account-level and admin-level hotwords and prompts are outside `/api/v1`.

`tool_budget.json` caps the tool list at 6,850 tokens, and it measured 6,229 on 2026-12-09. Two write tools and one read tool won't fit in the 621 left.

## Goals / Non-Goals

**Goals:**
- Every config setting an agent needs in order to diagnose the transcript leak and set up client folders can be read in at most two calls.
- A config write follows the same rules as `speakr_recording_update`: names in, partial update, every name checked before any write, refused when nothing changes.

**Non-Goals:**
- Tag hotwords and initial prompt. Speakr's v1 drops them. Fix that upstream first.
- A dry-run mode. The result already shows the settings after the change, and every field can be set back.

## Decisions

**Upsert by name with `create`, not separate create tools.** `speakr_folder_update` and `speakr_tag_update` take a name and `create: bool = False`, like `create_missing_tags`. Each tool definition costs every conversation tokens, so one tool per item type halves the cost. With `create` off by default, a typo fails with the closest names and never makes a stray folder. Alternative: `*_create` and `*_update` pairs, which cost twice the tokens for no extra safety.

**A second flag, `SPEAKR_CONFIG_TOOLS_ENABLED`.** A recording edit touches one recording. A folder edit touches every recording in the folder, at its next transcription or summary, and a group change shares them all at once. Operators who already allow recording edits shouldn't get that by upgrading. Requiring the write flag as well keeps the repo rule that write tools sit behind `SPEAKR_WRITE_TOOLS_ENABLED`, and starting with config on but write off fails closed. Alternative: one flag. Simpler, but it widens existing installs without anyone choosing it.

**`speakr_settings_get` is one read tool for the connector and groups.** An agent needs the connector's capabilities to know whether hotwords do anything, and the user's groups and roles to pick a group. Both are small and needed at the same moment, so one call and one tool definition cover both. It is always registered, since it only reads. Alternative: a group list in the error text only. That's cheaper, but the agent then learns the group names by failing first.

**Settings go in the list tools' `detailed` form, not in new get tools.** `speakr_folders_list` and `speakr_tags_list` already page these items. `detailed` adds the settings, with prompts clipped to 2,000 characters, and `concise` stays as it is. That keeps the default small and adds no tool.

**Group names come from `/users/me`.** They're resolved like folder names: case-folded, with the closest matches on a miss. A group where the role isn't `admin` is refused before the write, because Speakr would refuse it anyway with a vaguer 403. The membership list is cached per person for 60 seconds, alongside tags and folders.

**Clearing says what takes over.** When a call clears hotwords or the initial prompt, the result says that the account and instance defaults now apply. Otherwise an agent clearing a folder's prompt would believe it had removed the prompt everywhere.

**The share count comes from Speakr's own counts.** After a sharing change, the result reports the folder's `recording_count` re-read after the write, or for a tag the total from one recordings-list call filtered by that tag, one item per page. The tag's auto-share flags come from the update response, since the tag list doesn't return them.

**Process gets three transcribe-only fields.** `hotwords`, `initial_prompt` and `transcription_model` join the existing `transcribe_args`, so the stray-argument check covers them for free. `transcription_model` is passed through, and Speakr falls back to its default for an unknown value. The description points to `speakr_settings_get` for valid values.

**Budget.** Measure after implementation and set `max_tokens` to the measured size plus about 10%, with the reason in the commit. Output schemas drop the null branches, defaults and titles pydantic generates, since results never carry null fields. That paid for the new tools: with every flag on the list measured 6,768 tokens, under the old cap, and the cap is now 7,450.

## Risks / Trade-offs

- [An agent turns on auto-share for a folder of private recordings] → It needs the config flag and the `share` scope, the description states the effect, the tool is marked destructive so clients can ask for confirmation, and the result reports the count. Turning auto-share off ends the access it gave.
- [Clearing a folder prompt doesn't stop the leak, because the account or admin default still applies] → The result says so, and the migration plan below clears those in the UI first.
- [Tag hotwords set in the web UI beat folder hotwords, and v1 can neither read nor change them] → `speakr_settings_get` and the folder results say that tag hotwords set in the web UI take precedence and can only be checked there. The migration plan includes that check.
- [A Speakr older than the folder hotword fields drops them silently] → After the write, the tool compares what was sent with what came back. When hotwords or the initial prompt didn't stick, it fails and says the Speakr version is too old.
- [A larger tool list for every conversation] → Only `speakr_settings_get` and the `response_format` parameters reach installs without the config flag, about 300 tokens.

## Migration Plan

Deploy: release as a minor version. Existing installs see the new read tool and parameters only. The config tools need `SPEAKR_CONFIG_TOOLS_ENABLED=true`, and the token or sign-in needs `share` for sharing changes. Rollback: unset the flag, or pin the previous release.

One-off jobs in the Speakr UI, before the MCP tools are used to set up folders:

1. Admin > Settings: clear the admin default initial prompt. Keep the admin default hotwords to a short list of names every recording needs, or leave them empty and set hotwords per folder.
2. Account settings > Transcription, for each user who records: clear the initial prompt and hotwords. If the admin defaults are clean, a prompt here is the source of the leak.
3. Tags (web UI): check that no tag carries hotwords or an initial prompt, since a tag's values beat its folder's.
4. Admin > LLM config: fix the text-model client if summaries are being skipped.
5. Admin > Groups: create the groups that folders will be shared with.
6. Admin > Users: create accounts for anyone who records but has none, or have them sign in once through SSO.

Then, through the MCP: create the group folders with auto-share, set each folder's hotwords, create the project tags, and re-transcribe the worst-affected recordings to check that the leak is gone.

## Open Questions

- Does upstream want a fix to store tag hotwords and initial prompt on v1 tag create and update? If it lands, `speakr_tag_update` can gain both fields in a later change.
