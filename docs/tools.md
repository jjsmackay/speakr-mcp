# Tool reference

Every tool returns structured content that matches its output schema, plus a one-line text summary. Fields with no value are left out. Every tool's annotations are set explicitly. Read tools are marked read-only. The write tools are marked destructive, because they overwrite what is there.

Failures come back as tool errors (`isError: true`) with a message that says what to do, for example which scope the token is missing or which tool finds the right id.

Dates are ISO dates such as `2026-11-30`. A date on its own covers that whole day.

## Read tools

### `speakr_recordings_search`

Find recordings. With `text` it searches titles, participants, notes, summaries and transcripts, and returns each matching recording with up to three snippets. Snippets from a transcript include the speaker and start time. Without `text` it lists recordings, newest meeting first.

| Parameter | Type | Default | Notes |
|---|---|---|---|
| `text` | string | | Every word must appear; `"a quoted phrase"` stays together |
| `speaker` | string | | With `text`: only lines this person spoke. Without: recordings they took part in |
| `tag` | string | | Tag name |
| `folder` | string | | Folder name |
| `date_from`, `date_to` | date | | Meeting date range |
| `scope` | `own`, `shared`, `all` | `own` | Your recordings, ones shared with you, or both |
| `limit` | 1-100 | 20 | Text searches return at most 50 per page |
| `cursor` | string | | `next_cursor` from the previous page, with the same filters |

Returns `results` (each with `recording_id`, `title`, `date`, `status`, `participants`, `duration_seconds`, `tags`, `folder`, `has_summary`, `shared_by`, `matches`), `next_cursor`, and for text searches `mode_used`.

### `speakr_recording_get`

One recording's title, date, participants, tags, folder, summary and notes. While a recording is still queued or processing, the result includes its stage and queue position. It never includes the transcript.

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
| `date_from`, `date_to` | date | |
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

## Write tools

Registered only with `SPEAKR_WRITE_TOOLS_ENABLED=true`.

### `speakr_recording_update`

Change a recording's fields, or add and remove tags. Only the fields you pass are sent. All tag names are checked before anything changes, so an unknown name changes nothing. A call that would change nothing is refused.

| Parameter | Type | Notes |
|---|---|---|
| `recording_id` | integer | Required |
| `title`, `participants` | string | |
| `notes`, `summary` | string | Replace the whole field. An empty string clears it |
| `add_tags`, `remove_tags` | names | Other tags are left alone |

Returns the title, the tags now on the recording, and `changed`, the list of fields and tags this call changed.

### `speakr_recording_process`

Queue a recording to be transcribed or summarised again. Not idempotent: each call queues a new job.

| Parameter | Type | Notes |
|---|---|---|
| `recording_id` | integer | Required |
| `action` | `transcribe`, `summarize` | Required. Transcribing again replaces the transcript, then the summary |
| `language` | string | `transcribe` only: ISO 639-1 code; empty for auto-detect |
| `min_speakers`, `max_speakers` | 1-50 | `transcribe` only |
| `custom_prompt` | string | `summarize` only |
| `prompt_mode` | `replace`, `append` | `summarize` only: how `custom_prompt` relates to the usual prompt |
| `additional_instructions` | string | `summarize` only: context for this run |

Passing an argument that belongs to the other action is an error, not something silently ignored.
