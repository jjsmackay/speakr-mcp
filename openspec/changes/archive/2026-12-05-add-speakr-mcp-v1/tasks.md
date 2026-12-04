# Tasks

## 1. Scaffold

- [x] 1.1 uv package with pinned `fastmcp>=4.2,<5` and `mcp>=2.3,<3`, ruff, strict mypy and pytest configured; `uv run ruff check`, `uv run mypy src` pass
- [x] 1.2 Settings from env with secrets masked in repr; missing URL or token exits non-zero (unit test)

## 2. Speakr client and errors

- [x] 2.1 Async client for the routes in design.md, token in the header only (respx tests)
- [x] 2.2 Error mapping for 401, 403 `insufficient_scope`, 404, 409, 429 and `feature_disabled` to tool errors with fixes, no token in text (unit tests per code)
- [x] 2.3 Tag and folder name resolution with a 60 s cache and closest-match errors (unit tests)

## 3. Read tools

- [x] 3.1 `speakr_recordings_search`: text route, list route, speaker-only route, cursor (unit tests per route)
- [x] 3.2 `speakr_recording_get`: concise and detailed, processing status while not finished (unit tests)
- [x] 3.3 `speakr_transcript_get`: segments with `next_start_seconds`, plain text by offset (unit tests)
- [x] 3.4 `speakr_inquire` with name filters (unit tests, including `feature_disabled`)
- [x] 3.5 `speakr_speakers_list`, `speakr_tags_list`, `speakr_folders_list` (unit tests; email only in detailed)

## 4. Write tools

- [x] 4.1 `speakr_recording_update`: only passed fields sent, tag add/remove by name, empty call refused (unit tests)
- [x] 4.2 `speakr_recording_process`: transcribe and summarize (unit tests)
- [x] 4.3 Registered only with `SPEAKR_WRITE_TOOLS_ENABLED=true` (unit test)

## 5. Server and transports

- [x] 5.1 Startup token check: 401 exits, unreachable warns (unit tests)
- [x] 5.2 stdio and stateless Streamable HTTP with bearer middleware, `/health` and a Host allowlist (tests: 401 without a token, 200 on `/health`, tools list over HTTP)
- [x] 5.3 Both protocol revisions negotiate (test with a 2025-11-25 initialize)

## 6. Guard-rail tests

- [x] 6.1 Every tool has all four annotations and an output schema (test)
- [x] 6.2 Every tool is in exactly one of `READ_TOOLS` and `WRITE_TOOLS` (test)
- [x] 6.3 `tool_budget.json` token budget test
- [x] 6.4 Opt-in live suite under `pytest -m live`, skipped without `SPEAKR_URL` and `SPEAKR_API_TOKEN`

## 7. Packaging and hygiene

- [x] 7.1 Dockerfile (non-root, HTTP mode) builds; `docker build` succeeds
- [x] 7.2 README, LICENSE, CHANGELOG.md, SECURITY.md, CLAUDE.md, `.env.example`, `.gitignore`
- [x] 7.3 GitHub Actions CI: ruff, mypy, pytest, gitleaks, Docker build
