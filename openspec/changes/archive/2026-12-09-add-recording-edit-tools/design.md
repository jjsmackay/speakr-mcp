# Design

## Context

Write tools today: `speakr_recording_update` and `speakr_recording_process`, both behind `SPEAKR_WRITE_TOOLS_ENABLED`. Tags and folders resolve by name through a per-person cache in `client.py` (60-second TTL). The tool list is about 5,280 tokens against a 5,800 cap.

What Speakr does, checked against upstream main on 2026-12-09:

- `PATCH /recordings/{id}` takes `meeting_date`, `folder_id` (`null` to remove), `is_inbox`, `is_highlighted` and `is_archived`. The three flags are per user: on a shared recording they change only the caller's view and need view access; every other field needs edit access. It checks every field before changing any.
- `meeting_date`: `""` clears it; a bare date is stored as noon UTC; a date-time with an offset is converted; a date-time without one is taken as UTC. Anything else is 400 `invalid_meeting_date`.
- Moving a recording into a group folder can share it, and a scoped token then also needs `share` (403 `insufficient_scope`), as applying a group tag already does. Folders turned off gives 403.
- `POST /tags` refuses a duplicate personal tag name (400 `tag_name_exists`).
- `PUT /recordings/{id}/speakers/assign` takes `speaker_map` of key to name. The key is matched against each segment's current speaker value: the diarisation label until the person is named, the name after. An unmatched key is ignored and the call still succeeds. A name with no saved speaker creates one, and naming trains the speaker's voice profile, which later recordings are matched against. While transcription is pending or running it answers 400 `transcript_not_ready_for_edit`. `regenerate_summary` needs only `write`.

## Decisions

**Extend `speakr_recording_update`, don't add tools for filing.** Folder, date and flags go into the one `PATCH` the tool already sends, so a call that files, dates and archives a recording is one request and fails as a whole.

**`starred`, not `highlighted`.** Speakr's list filter and UI say starred; the read tools use `starred` after `fix-read-dates-and-filters`. The tool maps it to `is_highlighted`.

**Refuse a date-time without an offset.** Speakr would read it as UTC, which puts a Brisbane meeting ten hours out. The tool accepts a bare date, a date-time with `Z` or an offset, or `""` to clear, and refuses anything else before calling Speakr.

**Folder by name, checked first.** Resolved with the existing resolver before any change; `""` sends `folder_id: null`. The description says a group folder can share the recording.

**`create_missing_tags` instead of tag management tools.** Default false. When true, `add_tags` names that don't resolve are created as personal tags before the update, and reported separately in the result. Explicit, so a typo still fails by default with the closest names. A name that exists more than once is still refused as ambiguous, never created. The person's tag cache is dropped after a create so the new tag resolves at once. Alternative considered: `speakr_tag_manage` with `create | update`. Rejected for now: colours, summary prompts and renames are set once in Speakr's UI, and the tool would cost about 450 tokens in every conversation.

**`speakr_speakers_assign` takes label or current name, and checks first.** It reads `GET /recordings/{id}/speakers` and accepts a key that is either an original label (SPEAKER_01) or a name the recording already shows. It sends Speakr the current speaker value for each, so renaming an already-named label works instead of silently matching nothing. An unknown key refuses the whole call before any write and lists the recording's speakers as label and current name. `isMe` is left out.

**No `regenerate_summary`.** `speakr_recording_process` with `summarize` is the one way to summarise, under the `process` scope. Speakr letting a `write` token queue a summary through assign is a gap worth raising upstream, not one to expose.

**Annotations.** `speakr_speakers_assign`: `destructiveHint: true` (overwrites names and trains voice profiles), `idempotentHint: true` (the same map twice leaves the same names). `speakr_recording_update` keeps its current hints; with `create_missing_tags` a second call finds the tags and creates nothing, so it stays idempotent.

**Budget.** Measure after implementing; set `max_tokens` to the figure plus about 10% with the reason in the commit. Estimate about 900 tokens added: about 250 for the new update fields and 650 for the assign tool.

## Risks / Trade-offs

- [An agent names a speaker wrongly and the voice profile learns it] → The description says naming trains voice matching for later recordings and to name only people the agent is sure of. The tool annotation is destructive so clients that confirm will ask.
- [`create_missing_tags` makes stray tags] → Off by default; created tags are listed in the result so the agent can report them.
- [A folder move shares a recording the person didn't mean to share] → The description says so; a token without `share` refuses it with the existing scope error.
- [Shared recordings] → The flags change only the caller's view; other fields need edit access and get the existing 403 mapping. The description says this in one line.

## Migration Plan

Additive. Existing parameters are unchanged. Operators with write tools on get the new tool and fields at the next restart. Rollback is reverting the release.
