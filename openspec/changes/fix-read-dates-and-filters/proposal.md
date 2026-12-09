# Proposal

## Why

The read tools misreport when a meeting happened. Speakr stores meeting dates in UTC but returns them from `/recordings` and `/recordings/{id}` without a zone, and the tools pass them through, so an agent reads 08:00 in Brisbane (`2026-12-08T22:00:00`) as 10 pm the day before. Bare dates in filters are UTC days, so "meetings on 9 December" misses everything before 10 am in Brisbane. Two smaller gaps: the folder filter leaves out subfolders, and nothing shows or filters a recording's inbox, starred or archived state. These ship before the new write tools, which set those flags.

## What Changes

- Every recording timestamp the tools return is UTC and ends in `Z`.
- The date filters take a date or a date-time with an offset. Their descriptions say a bare date is a UTC day and how to ask for a local day.
- Listing without text includes recordings in subfolders of the named folder. Text search keeps the named folder only, because Speakr's `/search` has no subfolder option, and says so in a note when the folder has subfolders.
- `speakr_recordings_search` gains `only` (`inbox`, `starred` or `archived`) for listing without text. Results and `speakr_recording_get` carry the three flags.
- The `speaker` filter without text is described as what it is: a match on title or participants.

Out of scope: a timezone setting, changing whether archived recordings are listed by default.

## Capabilities

### Modified Capabilities
- `recording-read`: dates are UTC with a zone; date filters take offsets; folder filter covers subfolders when listing; inbox, starred and archived are shown and filterable; the speaker-only search is described accurately.

## Impact

- Code: `output.py` (one UTC date helper), `tools_read.py`, `models.py` (flag fields, date field descriptions).
- Tests: unit tests per scenario; the tool budget rises by the measured amount, if at all.
- Docs: `docs/tools.md`, `CHANGELOG.md`.
- Upstream: an issue on Speakr for `meeting_date` without a zone on `/recordings`, and for an `include_children` option on `/search`.
