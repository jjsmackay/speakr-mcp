# Tasks

Start after `fix-read-dates-and-filters` is merged.

## 1. Client

- [ ] 1.1 Add `create_tag(name)` (`POST /tags`, `write`) and `assign_speakers(recording_id, speaker_map)` (`PUT /recordings/{id}/speakers/assign`, `write`, never `regenerate_summary`), and a per-person cache drop for one kind; respx tests check method, path, body and scope

## 2. Recording update

- [ ] 2.1 Add `meeting_date`, `folder`, `inbox`, `starred`, `archived` to `speakr_recording_update`, all in the one `PATCH`; refuse a date-time without an offset before calling Speakr; resolve the folder before any change; `""` sends `folder_id: null`; update the "nothing to change" message; tests for file-and-archive, unknown folder changing nothing, `""` folder, offset-less date refused, `""` date clearing, and `invalid_meeting_date` mapping to a fix
- [ ] 2.2 Add `create_missing_tags`; create unresolved names as personal tags before the update, drop the tag cache, report them in `UpdateResult.created_tags`; tests for create-then-apply, default off still failing with closest names, an ambiguous name refused and not created, and a second call creating nothing

## 3. Speaker names

- [ ] 3.1 Add `speakr_speakers_assign` with `AssignResult` in `models.py` and a `WRITE_TOOLS` entry; tests for naming two labels, renaming a label already named (sends the current name as the key), a current name as key, an unknown key refused before any write with the speakers listed, and `transcript_not_ready_for_edit` mapping to a fix
- [ ] 3.2 Description says naming trains voice matching for later recordings

## 4. Docs and budget

- [ ] 4.1 Update `docs/tools.md`, the writing section of `docs/design.md`, `README.md` (tool list, `share` for group folders and tags) and `CHANGELOG.md`
- [ ] 4.2 Measure the tool list with write tools on and set `tool_budget.json` `max_tokens` to the figure plus about 10%, updating `measured_tokens` and `measured_on`
- [x] 4.3 Upstream Speakr issue: `regenerate_summary` on speaker assign queues a summary under the `write` scope alone. Handed to the speakr session on 2026-12-09

## 5. Checks

- [ ] 5.1 `uv run pytest`, `uv run ruff check . && uv run ruff format --check . && uv run mypy`, `openspec validate --all --strict` all pass
- [ ] 5.2 Against a non-production Speakr with write tools on: file, date and archive a recording; tag it with a new tag through `create_missing_tags`; name a speaker, then rename the same label; confirm each step in the Speakr UI
