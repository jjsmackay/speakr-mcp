# Tasks

## 1. Dates

- [ ] 1.1 Add a UTC date helper to `output.py` (naive gains `Z`, aware converts to UTC, empty stays empty) and use it for every recording timestamp in `tools_read.py` (`date`, `created_at`, `completed_at`, `updated_at`, speaker `last_used`); unit tests for naive, offset, `Z` and empty input
- [ ] 1.2 Rewrite the `date_from` and `date_to` descriptions (bare date is a UTC day, offset example for a local day) and the date field descriptions in `models.py`; tests that a filter with an offset reaches Speakr unchanged on both the list and search paths

## 2. Filters and flags

- [ ] 2.1 Send `include_children=true` on the list path when a folder is named; on the text path add a note naming subfolders not searched; tests for both
- [ ] 2.2 Add `only` (`inbox | starred | archived`) to `speakr_recordings_search`, list path only, refused with `text`; tests for each value and the refusal
- [ ] 2.3 Add `inbox`, `starred`, `archived` to list results and `RecordingDetail`; test that false values are dropped
- [ ] 2.4 Describe the speaker filter without text as a match on title or participants; update the tool description and spec scenario

## 3. Docs and budget

- [ ] 3.1 Update `docs/tools.md` and `CHANGELOG.md`
- [ ] 3.2 Measure the tool list; raise `tool_budget.json` only if over, with the figure in the commit
- [ ] 3.3 Draft the two upstream Speakr issues (`meeting_date` without a zone on `/recordings`; `include_children` on `/search`) for Jono to file

## 4. Checks

- [ ] 4.1 `uv run pytest`, `uv run ruff check . && uv run ruff format --check . && uv run mypy`, `openspec validate --all --strict` all pass
- [ ] 4.2 `uv run pytest -m live` against a non-production Speakr: a recording's date ends in `Z` and matches the time shown in Speakr's UI for its timezone
