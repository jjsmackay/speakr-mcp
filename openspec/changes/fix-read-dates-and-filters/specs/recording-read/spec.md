# Spec Delta

## ADDED Requirements

### Requirement: Dates are UTC and say so
Every recording timestamp a read tool returns SHALL be in UTC and end in `Z`, whatever form Speakr returned it in. Date filters SHALL accept a date or a date-time with an offset; a bare date SHALL mean that whole day in UTC.

#### Scenario: Morning meeting in Brisbane
- **WHEN** a recording's meeting started at 08:00 in UTC+10 and Speakr returns `2026-12-08T22:00:00`
- **THEN** the tool returns `2026-12-08T22:00:00Z`

#### Scenario: A local day
- **WHEN** the agent passes `date_from` `2026-12-09T00:00:00+10:00` and `date_to` `2026-12-09T23:59:59+10:00`
- **THEN** results include that 08:00 meeting

### Requirement: Folder filter covers subfolders
Listing without text SHALL include recordings in subfolders of the named folder. Text search SHALL search the named folder only and SHALL say in a note which subfolders it did not search.

#### Scenario: Folder with subfolders
- **WHEN** the agent lists folder "Clients", which has a subfolder "Site visits"
- **THEN** results include recordings in "Site visits"

#### Scenario: Text search in a folder with subfolders
- **WHEN** the agent searches for "haul road" in folder "Clients", which has a subfolder "Site visits"
- **THEN** results come from "Clients" only and a note names "Site visits" as not searched

### Requirement: Inbox, starred and archived
Listing without text SHALL filter by `only` (`inbox`, `starred` or `archived`) and SHALL give each result its inbox, starred and archived state. A search with text SHALL refuse `only` without calling Speakr.

#### Scenario: Inbox
- **WHEN** the agent lists with `only: inbox`
- **THEN** every result is in the inbox and is marked so

#### Scenario: only with text
- **WHEN** the agent passes text and `only: archived`
- **THEN** the tool fails without calling Speakr and says text search can't filter by inbox, starred or archived

## MODIFIED Requirements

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
- **THEN** results are recordings whose title or participants contain that name

#### Scenario: Unknown tag
- **WHEN** the agent filters by a tag name that does not exist
- **THEN** the tool returns `isError: true` listing the closest existing tag names

### Requirement: Get a recording
`speakr_recording_get` SHALL return a recording's title, dates, status, participants, duration, tags, folder, inbox, starred and archived state, summary and notes. `detailed` SHALL add speakers with their diarization labels, calendar events and file details. While a recording is not completed or failed, the result SHALL include its queue position and processing stage. The transcript SHALL NOT be included.

#### Scenario: Unknown recording
- **WHEN** the recording id does not exist or cannot be read
- **THEN** the tool returns `isError: true` and points to `speakr_recordings_search`

#### Scenario: Archived recording
- **WHEN** the recording is archived for this user
- **THEN** the result shows it as archived
