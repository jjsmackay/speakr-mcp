# recording-read Specification

## Purpose

Finding recordings in Speakr and reading what they hold: metadata, summary, notes, transcript, and the speakers, tags and folders used to filter them.

## Requirements

### Requirement: Search recordings
`speakr_recordings_search` SHALL find recordings by any mix of free text, date range, tag name, folder name, speaker name and scope (`own`, `shared`, `all`), and return one result per recording carrying its id, title and date.

#### Scenario: Text search
- **WHEN** the agent searches for "budget freeze"
- **THEN** each result is a recording with up to three snippets showing where the words occur, with time and speaker for transcript hits

#### Scenario: No text
- **WHEN** the agent filters by tag and date only
- **THEN** results are recordings, newest first, with status, participants and tags

#### Scenario: Speaker only
- **WHEN** the agent gives a speaker name and no text
- **THEN** results are recordings whose participants include that name

#### Scenario: Unknown tag
- **WHEN** the agent filters by a tag name that does not exist
- **THEN** the tool returns `isError: true` listing the closest existing tag names

### Requirement: Get a recording
`speakr_recording_get` SHALL return a recording's title, dates, status, participants, duration, tags, folder, summary and notes. `detailed` SHALL add speakers with their diarization labels, calendar events and file details. While a recording is not completed or failed, the result SHALL include its queue position and processing stage. The transcript SHALL NOT be included.

#### Scenario: Unknown recording
- **WHEN** the recording id does not exist or cannot be read
- **THEN** the tool returns `isError: true` and points to `speakr_recordings_search`

### Requirement: Read a transcript in pages
`speakr_transcript_get` SHALL return speaker-labelled segments with start and end times, filtered to a time window when given, and at most `max_segments` (default 150, cap 500) per call, with `next_start_seconds` when more remain. A transcript without speaker segments SHALL be returned as plain text paged by character offset, at most 20,000 characters per call.

#### Scenario: Long meeting
- **WHEN** a transcript has 900 segments and the agent asks without a window
- **THEN** the result holds the first 150 segments and a `next_start_seconds` to continue from

### Requirement: List speakers, tags and folders
`speakr_speakers_list`, `speakr_tags_list` and `speakr_folders_list` SHALL return names usable as filters in the other tools. Speaker email addresses and aliases SHALL be returned only with `detailed`.

#### Scenario: Tag names
- **WHEN** the agent lists tags
- **THEN** each tag has its name and whether it is a group tag
