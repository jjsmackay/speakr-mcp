# Design

## Context

Speakr stores `meeting_date`, `created_at` and `completed_at` as naive UTC. `/search` returns `meeting_date` with `Z`; `/recordings` and `/recordings/{id}` return all three without a zone. `updated_at` already ends in `Z`. Every date filter in Speakr reads a value without a zone as UTC, converts a value with an offset to UTC, and treats a bare `date_to` as the whole UTC day.

Folders nest (`parent_id`). `GET /recordings` takes `include_children=true`; `/search` filters on one folder id only. `GET /recordings` filters on `inbox`, `starred` and `archived`; `/search` cannot.

## Decisions

**Mark UTC, don't convert.** One helper in `output.py` turns a Speakr timestamp into UTC with `Z`: naive values gain `Z`, values with an offset are converted. The agent knows the person's timezone; the server doesn't, and a setting for it would be wrong for every person in sign-in mode. Alternative considered: `SPEAKR_TIMEZONE`. Rejected: it adds configuration and is per-instance where the need is per-person.

**Filters take offsets, no parsing of our own.** The tools pass date filters to Speakr as given. Speakr already accepts offsets and refuses bad values with a 400 that maps to a fix. The descriptions carry the rule: a bare date is a UTC day; for a local day pass the start with its offset, for example `2026-12-09T00:00:00+10:00`.

**Calendar event times pass through.** They come from the invite, may be floating, and are not Speakr's timestamps. Their field description says so.

**Subfolders when listing, a note when searching.** Listing sends `include_children=true`. Text search can't, so the result carries a note naming the folder's subfolders that were not searched. A request to Speakr for `include_children` on `/search` removes the note later.

**One `only` filter, listing only.** `only: inbox | starred | archived` maps to Speakr's `inbox=true`, `starred=true` or `archived=true`. With `text` it is refused with a message saying text search can't filter by these. One enum costs less than three booleans and nobody needs two at once. Archived recordings stay in default results, as Speakr returns them; the flag on each result lets the agent tell.

**Flags on results.** List results and `speakr_recording_get` gain `inbox`, `starred` and `archived`, dropped when false like every other empty field. Text search results don't, because `/search` doesn't return them.

## Risks / Trade-offs

- [An agent ignores the `Z` and reads UTC as local] → The `date` field descriptions say UTC.
- [Tool list grows] → One enum and three booleans in output schemas; measured, cap raised only if needed.
