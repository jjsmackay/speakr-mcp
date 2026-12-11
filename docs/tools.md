# Tool reference

Every tool returns structured content that matches its output schema, plus a one-line text summary. The server leaves out fields with no value. Every tool sets all four annotations: the read tools are read-only, and the write tools are destructive, because they overwrite what is there.

Failures come back as tool errors (`isError: true`) with a message that says what to do, for example which scope the token is missing or which tool finds the right id.

Every recording timestamp the tools return is UTC and ends in `Z`, for example `2026-12-08T22:00:00Z` for an 08:00 meeting in Brisbane. Convert it to the person's timezone before you show it. Calendar event times are the exception: they come from the invite as written and may have no zone.

Date filters take an ISO date such as `2026-11-30` or a date-time with an offset. A date on its own covers that whole day in UTC. For a local day, pass the start and end with the offset: `date_from` `2026-12-09T00:00:00+10:00`, `date_to` `2026-12-09T23:59:59+10:00`.

## Read tools

### `speakr_recordings_search`

Find recordings. With `text` it searches titles, participants, notes, summaries and transcripts, and returns each matching recording with up to three snippets. Snippets from a transcript include the speaker and start time. Without `text` it lists recordings, newest meeting first.

| Parameter | Type | Default | Notes |
|---|---|---|---|
| `text` | string | | Every word must appear; `"a quoted phrase"` stays together |
| `speaker` | string | | With `text`: only lines this person spoke. Without: recordings whose title or participants contain the name |
| `tag` | string | | Tag name |
| `folder` | string | | Folder name. Listing includes its subfolders; a text search covers the named folder only and its `note` names the subfolders it skipped |
| `date_from`, `date_to` | date or date-time | | Meeting date range, see above |
| `scope` | `own`, `shared`, `all` | `own` | Your recordings, ones shared with you, or both |
| `only` | `inbox`, `starred`, `archived` | | Without `text` only. A text search refuses it |
| `limit` | 1-100 | 20 | Text searches return at most 50 per page |
| `cursor` | string | | `next_cursor` from the previous page, with the same filters |

Returns `results` (each with `recording_id`, `title`, `date`, `status`, `participants`, `duration_seconds`, `tags`, `folder`, `has_summary`, `inbox`, `starred`, `archived`, `shared_by`, `matches`), `next_cursor`, `note`, and for text searches `mode_used`. The flags appear only when true, and only when listing: Speakr's text search doesn't return them. Archived recordings are listed unless you filter.

### `speakr_recording_get`

One recording's title, date, participants, tags, folder, inbox, starred and archived state, summary and notes. While a recording is still queued or processing, the result includes its stage and queue position. It never includes the transcript.

| Parameter | Type | Default | Notes |
|---|---|---|---|
| `recording_id` | integer | required | From a search |
| `response_format` | `concise`, `detailed` | `concise` | `detailed` adds speakers, calendar events and file details |

### `speakr_transcript_get`

What was said, as speaker-labelled segments with times in seconds.

| Parameter | Type | Default | Notes |
|---|---|---|---|
| `recording_id` | integer | required | |
| `start_seconds` | number | | Start here. Use `next_start_seconds` from the last page, or a search match's `start_seconds` |
| `end_seconds` | number | | Stop here |
| `max_segments` | 1-500 | 150 | Speaker turns per page |
| `offset` | integer | 0 | Plain-text transcripts only: character offset from `next_offset` |

Returns `segments` (`start`, `end`, `speaker`, `text`) and `next_start_seconds` while there is more. A transcript without speaker segments comes back as `kind: plain`, with `text` in pages of 20,000 characters.

### `speakr_inquire`

Ask a question across recordings. Speakr finds the relevant transcript passages and its own language model writes an answer with `[n]` citation markers.

| Parameter | Type | Notes |
|---|---|---|
| `question` | string | Required |
| `recording_ids` | integers | Only these recordings |
| `tags`, `folders` | names | Only recordings with these tags or in these folders |
| `speakers` | names | Only what these people said |
| `date_from`, `date_to` | date or date-time | See above |
| `scope` | `own`, `shared`, `all` | Default `own` |

Returns `answer` (Markdown) and `citations` (`n`, `recording_id`, `title`, `start_seconds`). Needs the `process` scope and Inquire turned on in Speakr. It can take up to two minutes. The answer is model output drawn from your transcripts, so check a citation with `speakr_transcript_get` before relying on it.

### `speakr_speakers_list`

People named in Speakr, most used first. These names work as the `speaker` filter.

| Parameter | Type | Default | Notes |
|---|---|---|---|
| `name_contains` | string | | Filter by part of a name |
| `response_format` | `concise`, `detailed` | `concise` | `detailed` adds email and aliases |
| `cursor` | string | | Pages of 100 |

### `speakr_tags_list` and `speakr_folders_list`

Your tags and folders, in pages of 100 (`cursor`). Folders include their parent folder and recording count.

| Parameter | Type | Default | Notes |
|---|---|---|---|
| `response_format` | `concise`, `detailed` | `concise` | `detailed` adds the settings. Folders: summary prompt, hotwords, initial prompt, language, speaker counts, group and the auto-share flags. Tags: group, summary prompt, language and speaker counts, which is all Speakr's tag list returns. Prompts are clipped to 2,000 characters |
| `cursor` | string | | Pages of 100 |

### `speakr_settings_get`

The active transcription connector, whether it uses hotwords, an initial prompt and speaker counts, the models you can pass as `transcription_model` with the default, and each group you belong to with your role (`admin` or `member`). Only a group admin can put a folder or tag in a group. It changes nothing and takes no parameters.

A connector that ignores hotwords means hotwords on a folder or a run have no effect, and the `note` says so. The `note` also says that hotwords set on a tag in the web UI beat a folder's, and that this server can't read them. `connector` is absent on legacy setups.

## Write tools

Registered only with `SPEAKR_WRITE_TOOLS_ENABLED=true`.

### `speakr_recording_update`

Change a recording's fields, file it, set its date or flags, or add and remove tags. The tool sends only the fields you pass, all in one request. It checks every tag and folder name and the date's form before changing anything, so a bad one changes nothing. It refuses a call that would change nothing.

| Parameter | Type | Notes |
|---|---|---|
| `recording_id` | integer | Required |
| `title`, `participants` | string | |
| `notes`, `summary` | string | Replace the whole field. An empty string clears it |
| `meeting_date` | date or date-time | `2026-12-09`, or a date-time with `Z` or an offset such as `2026-12-09T08:00:00+10:00`. `""` clears it. A date-time without a zone is refused: Speakr would read it as UTC |
| `folder` | name | Moves the recording into this folder. `""` takes it out of its folder |
| `inbox`, `starred`, `archived` | boolean | `inbox: false` marks it read. Archiving deletes nothing |
| `add_tags`, `remove_tags` | names | Other tags are left alone |
| `create_missing_tags` | boolean | Default `false`. When `true`, `add_tags` names no tag has are created as your own tags first. A name more than one tag has is still refused |

Returns the title, the tags now on the recording, `changed` (the fields and tags this call changed) and `created_tags`.

Moving a recording into a group folder, like adding a group tag, can share it with the group, and then the token also needs the `share` scope. On a recording shared with you, `inbox`, `starred` and `archived` change only your view; the other fields need edit access.

### `speakr_speakers_assign`

Name the people speaking in one recording, or correct a name already given.

| Parameter | Type | Notes |
|---|---|---|
| `recording_id` | integer | Required |
| `names` | object | Key to name, for example `{"SPEAKER_00": "Avery Quinn"}`. A key is a diarisation label or a name the recording already shows, as `speakr_recording_get` with `detailed` lists them |

Speakers not in `names` stay as they are. A key that matches no speaker on the recording refuses the whole call, and the error lists each speaker's label and current name. Returns the recording's `participants` after the change and `assigned`, each key and the name it now has.

Naming someone trains Speakr's voice matching, which later recordings are matched against, so name only people you are sure of. Correcting a name fixes that recording only: the old name stays as a saved speaker, which you can rename or delete in Speakr. The tool never rewrites the summary: use `speakr_recording_process` with `summarize` for that. While a recording is being transcribed, Speakr refuses and the tool says to wait.

### `speakr_recording_process`

Queue a recording for transcription or summarising again. Each call queues a new job, so calling twice runs twice.

| Parameter | Type | Notes |
|---|---|---|
| `recording_id` | integer | Required |
| `action` | `transcribe`, `summarize` | Required. Transcribing again replaces the transcript, then the summary |
| `language` | string | `transcribe` only: ISO 639-1 code; empty for auto-detect |
| `min_speakers`, `max_speakers` | 1-50 | `transcribe` only |
| `hotwords` | string | `transcribe` only: comma-separated words, used in place of the tag, folder, account and instance hotwords for this run |
| `initial_prompt` | string | `transcribe` only: context for this run, in place of the usual one |
| `transcription_model` | string | `transcribe` only: a model `value` from `speakr_settings_get`. Speakr uses its default for an unknown value |
| `custom_prompt` | string | `summarize` only |
| `prompt_mode` | `replace`, `append` | `summarize` only: how `custom_prompt` relates to the usual prompt |
| `additional_instructions` | string | `summarize` only: context for this run |

The tool refuses an argument that belongs to the other action.

## Config tools

Registered only with `SPEAKR_WRITE_TOOLS_ENABLED=true` and `SPEAKR_CONFIG_TOOLS_ENABLED=true`. They change the settings that apply to every recording in a folder or with a tag, at its next transcription or summary. Changing `group`, `auto_share` or `share_with_group_lead` shares or unshares every recording in the folder or with the tag at once, needs the `share` scope, and needs you to be an admin of the group. Both tools take names, send only the fields you pass, check every name before any write, refuse a call with nothing to change, and return the settings after the change.

Settings resolve in this order, first non-empty wins: the run, the recording's first tag, its folder, the owner's account settings, then the instance defaults. An empty string clears a field, and the account and instance defaults then apply. Account and instance hotwords and prompts are outside the API, so this server can't read or change them.

### `speakr_folder_update`

| Parameter | Type | Notes |
|---|---|---|
| `folder` | name | Required. The folder to change |
| `create` | boolean | Default `false`. When `true` and no folder has the name, create it. An existing folder is changed as if `create` were not passed |
| `new_name` | string | Rename an existing folder |
| `parent` | name | Parent folder. `""` makes it top level |
| `group` | name | A group you administer, from `speakr_settings_get`. `""` makes the folder personal. Refused for a folder with subfolders |
| `auto_share`, `share_with_group_lead` | boolean | Group folders only |
| `summary_prompt`, `hotwords`, `initial_prompt`, `language` | string | `""` clears the field |
| `min_speakers`, `max_speakers` | 1-50 | |

Returns the folder's settings after the change, `changed`, `created`, a `note`, and after a sharing change `recordings`, the number of recordings in the folder. The tool re-reads the folder after the write and fails when hotwords or the initial prompt did not stick, which means Speakr is too old for those fields.

### `speakr_tag_update`

| Parameter | Type | Notes |
|---|---|---|
| `tag` | name | Required. A name more than one tag has is refused |
| `create` | boolean | Default `false`. Creates a tag no tag has the name of |
| `new_name` | string | Rename an existing tag |
| `group` | name | A group you administer. `""` makes the tag personal |
| `auto_share`, `share_with_group_lead` | boolean | Group tags only |
| `summary_prompt` | string | `""` clears it |

Returns the tag's settings after the change, `changed`, `created`, a `note`, and after a sharing change `recordings`, the number of recordings with the tag. There are no hotword or initial prompt fields: Speakr's v1 tag routes drop them, so set those on a tag in the web UI.
