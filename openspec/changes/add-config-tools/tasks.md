# Tasks

## 1. Config flag and startup

- [x] 1.1 Add `config_tools_enabled` to `config.py` from `SPEAKR_CONFIG_TOOLS_ENABLED`, and refuse to start when it's on and write tools are off. Verify with new cases in `tests/test_config.py`.
- [x] 1.2 In `server.py`, add `share` to the scopes checked at startup when config tools are on (warn, don't exit). Verify with a case in `tests/test_startup.py` for a token with `read`, `write` and `process`.
- [x] 1.3 Add the flag to the README configuration table and the env example. Verify by reading the rendered table.

## 2. Client calls

- [x] 2.1 Add `transcription()`, `me()` (cached per person for 60 seconds, like tags and folders), `create_folder`, `update_folder`, `update_tag` and `count_recordings(tag_id)` to `client.py`. Extend `create_tag` to take a body. Verify with respx cases in `tests/test_client_writes.py`, and check that no token appears in any error.
- [x] 2.2 Add group-name resolution from `/users/me` memberships, with closest-match suggestions and an admin-role check. Verify with unit tests for unknown, member-only and admin groups.

## 3. Read tools

- [x] 3.1 Add `response_format` to `speakr_folders_list` and `speakr_tags_list`, with settings fields on `Folder` and `Tag` in `models.py` and prompts clipped to 2,000 characters. Verify with `tests/test_read_tools.py` cases for concise (no settings) and detailed.
- [x] 3.2 Add `speakr_settings_get` (connector, capabilities, models, default model, groups with role, and a note that tag hotwords set in the web UI take precedence) with a `SettingsResult` model, and list it in `READ_TOOLS`. Verify with read-tool tests, including `connector: null`.

## 4. Process fields

- [x] 4.1 Add `hotwords`, `initial_prompt` and `transcription_model` to the transcribe arguments of `speakr_recording_process`, and point the model description at `speakr_settings_get`. Verify with `tests/test_write_tools.py` cases for the body sent, and for refusing hotwords with `summarize`.

## 5. Config write tools

- [x] 5.1 Add `speakr_folder_update` to `tools_write.py`, registered only with the config flag: resolve names first, partial body, `create`, "" clears, refuse no-op and group change on a folder with subfolders, re-read after the write, fail when sent hotwords or prompt didn't stick, report the recording count after a sharing change, and note defaults after a clear. Add a `FolderUpdateResult` model and a `CONFIG_TOOLS` subset of `WRITE_TOOLS`. Verify with write-tool tests for each `library-config` folder scenario.
- [x] 5.2 Add `speakr_tag_update` the same way: resolve, `create`, ambiguous-name refusal, auto-share flags from the update response, and a count through `count_recordings` after a sharing change. Verify with write-tool tests for each `library-config` tag scenario.
- [x] 5.3 Map Speakr's group-admin and `insufficient_scope` 403s on these routes to the errors the spec describes. Verify with `tests/test_errors.py` cases.
- [x] 5.4 Update the guardrail fixtures so `write_client` registers config tools too. Verify that `tests/test_guardrails.py` covers all thirteen tools.

## 6. Budget and docs

- [x] 6.1 Measure the tool list with every flag on and set `tool_budget.json` `max_tokens` to the measured size plus about 10%, updating `measured_tokens`, `measured_on` and the note. Verify that `test_token_budget` passes.
- [x] 6.2 Update `docs/design.md`: the tool count, the config flag, replace "no tools to manage tags, folders or speakers" with the new line (folders and tags yes; speakers, groups, users and instance settings no), and add the precedence and upstream tag-hotword gap. Update `docs/tools.md` and the README tool list. Verify by reading them against the specs.
- [x] 6.3 Run `uv run pytest`, `uv run ruff check . && uv run ruff format --check . && uv run mypy` and `openspec validate --all`. All pass.

## Workflow follow-up

- Live check: with a disposable test folder on a real Speakr, run `uv run pytest -m live` (read only), then create, update and clear its hotwords through the MCP, delete it in the UI, and record the result in the PR.
- Do the UI jobs in design.md's Migration Plan before setting up client folders through the MCP.
- Archive the change after merge.
- Consider an upstream Speakr PR so v1 tag create and update store `default_hotwords` and `default_initial_prompt`.
