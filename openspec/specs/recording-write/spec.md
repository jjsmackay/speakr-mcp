# recording-write Specification

## Purpose

The opt-in tools that change a recording or queue it for processing, kept off unless an operator turns them on.

## Requirements

### Requirement: Write tools are off by default
The write tools SHALL NOT be registered unless `SPEAKR_WRITE_TOOLS_ENABLED` is `true`. Every tool SHALL be classified as read or write; a tool in neither class SHALL fail the test suite.

#### Scenario: Default start
- **WHEN** the server starts without `SPEAKR_WRITE_TOOLS_ENABLED`
- **THEN** listing tools shows no write tool

### Requirement: Update a recording without clobbering
`speakr_recording_update` SHALL change only the fields the agent passes (title, participants, notes, summary) and SHALL add or remove tags by name without touching other tags. It SHALL refuse a call that changes nothing.

#### Scenario: Title only
- **WHEN** the agent passes only a new title
- **THEN** only the title changes; notes, summary, participants and tags stay as they were

#### Scenario: Add a tag
- **WHEN** the agent adds tag "Kestrel" to a recording tagged "Client"
- **THEN** the recording is tagged "Client" and "Kestrel"

### Requirement: Queue processing
`speakr_recording_process` SHALL queue re-transcription (`action: transcribe`, with optional language and speaker counts) or re-summarisation (`action: summarize`, with an optional prompt and prompt mode), and return the queued status. Its description SHALL say that re-transcribing replaces the transcript and summary.

#### Scenario: Re-summarise
- **WHEN** the agent asks to re-summarise recording 412 with extra instructions
- **THEN** Speakr queues the summary and the tool returns the recording's new status
