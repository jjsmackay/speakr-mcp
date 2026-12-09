# recording-write Specification

## Purpose

The opt-in tools that change a recording or queue it for processing, kept off unless an operator turns them on.

## Requirements

### Requirement: Write tools are off by default
The write tools SHALL NOT be registered unless `SPEAKR_WRITE_TOOLS_ENABLED` is `true`. The write tools are `speakr_recording_update`, `speakr_recording_process` and `speakr_speakers_assign`. Every tool SHALL be classified as read or write; a tool in neither class SHALL fail the test suite.

#### Scenario: Default start
- **WHEN** the server starts without `SPEAKR_WRITE_TOOLS_ENABLED`
- **THEN** listing tools shows no write tool

#### Scenario: Write tools on
- **WHEN** the server starts with `SPEAKR_WRITE_TOOLS_ENABLED=true`
- **THEN** listing tools shows all three write tools

### Requirement: Update a recording without clobbering
`speakr_recording_update` SHALL change only the fields the agent passes (title, participants, notes, summary, meeting date, folder, and the inbox, starred and archived flags) and SHALL add or remove tags by name without touching other tags. It SHALL check every tag and folder name, and the meeting date's form, before changing anything, and SHALL refuse a call that changes nothing.

#### Scenario: Title only
- **WHEN** the agent passes only a new title
- **THEN** only the title changes; notes, summary, participants and tags stay as they were

#### Scenario: Add a tag
- **WHEN** the agent adds tag "Kestrel" to a recording tagged "Client"
- **THEN** the recording is tagged "Client" and "Kestrel"

#### Scenario: File and archive
- **WHEN** the agent passes folder "Clients" and archived `true`
- **THEN** the recording moves into "Clients" and is archived, and nothing else changes

#### Scenario: Unknown folder
- **WHEN** the agent passes folder "Clinets" and a new title
- **THEN** the tool fails before changing the title, and suggests "Clients"

#### Scenario: Out of its folder
- **WHEN** the agent passes folder `""`
- **THEN** the recording is in no folder

### Requirement: Queue processing
`speakr_recording_process` SHALL queue re-transcription (`action: transcribe`, with optional language and speaker counts) or re-summarisation (`action: summarize`, with an optional prompt and prompt mode), and return the queued status. Its description SHALL say that re-transcribing replaces the transcript and summary.

#### Scenario: Re-summarise
- **WHEN** the agent asks to re-summarise recording 412 with extra instructions
- **THEN** Speakr queues the summary and the tool returns the recording's new status

### Requirement: Meeting dates carry their zone
`speakr_recording_update` SHALL accept a meeting date as a bare date, a date-time with `Z` or an offset, or `""` to clear it, and SHALL refuse a date-time without a zone before calling Speakr.

#### Scenario: Local time with offset
- **WHEN** the agent passes meeting date `2026-12-09T08:00:00+10:00`
- **THEN** Speakr stores `2026-12-08T22:00:00` UTC and the read tools show `2026-12-08T22:00:00Z`

#### Scenario: No zone
- **WHEN** the agent passes meeting date `2026-12-09T08:00:00`
- **THEN** the tool fails, changes nothing, and asks for an offset or a bare date

### Requirement: Create missing tags on request
When `create_missing_tags` is true, `speakr_recording_update` SHALL create each `add_tags` name that no tag has as a personal tag, before changing the recording, and SHALL list the tags it created. When it is false or left out, an unknown tag name SHALL fail as before. A name more than one tag has SHALL be refused, never created.

#### Scenario: New tag
- **WHEN** the agent adds tag "Kestrel" with `create_missing_tags: true` and no tag "Kestrel" exists
- **THEN** the tag is created, the recording is tagged "Kestrel", and the result lists "Kestrel" as created

#### Scenario: Default off
- **WHEN** the agent adds tag "Kestral" without `create_missing_tags` and a tag "Kestrel" exists
- **THEN** the tool fails, changes nothing, and suggests "Kestrel"

### Requirement: Name a recording's speakers
`speakr_speakers_assign` SHALL name the people in one recording from a map of key to name, where a key is a diarisation label or a name the recording already shows. It SHALL leave speakers not in the map as they are, SHALL refuse the whole call before any change when a key matches no speaker on the recording, and SHALL return the recording's participants after the change. It SHALL NOT queue a summary.

#### Scenario: Name two labels
- **WHEN** the agent maps SPEAKER_00 to "Avery Quinn" and SPEAKER_01 to "Rowan Hale" on recording 412
- **THEN** the transcript shows those names and the tool returns the new participants

#### Scenario: Fix a wrong name by label
- **WHEN** SPEAKER_01 on recording 412 is already named "Rowan Hale" and the agent maps SPEAKER_01 to "Rowan Hall"
- **THEN** that speaker's lines show "Rowan Hall"

#### Scenario: Key not on the recording
- **WHEN** the agent maps SPEAKER_07 on a recording with speakers SPEAKER_00 and SPEAKER_01
- **THEN** the tool fails without changing anything and lists each speaker's label and current name

#### Scenario: Transcript not ready
- **WHEN** the recording is still being transcribed
- **THEN** the tool fails and says to wait until transcription finishes
