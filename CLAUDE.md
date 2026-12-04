# speakr-mcp

MCP server for Speakr's `/api/v1`. Python 3.12, uv, FastMCP 4 on `mcp` 2.3.

## Rules

- Read `docs/design.md` before changing tool shape, errors or transports.
- Plan behaviour changes in OpenSpec: `openspec/changes/<name>/`, then apply and archive. Specs in `openspec/specs/` are the contract.
- Every new tool: `speakr_` snake_case name, all four annotations set, an output model in `models.py`, listed in `READ_TOOLS` or `WRITE_TOOLS`. `tests/test_guardrails.py` enforces this.
- Write tools go in `tools_write.py` and stay behind `SPEAKR_WRITE_TOOLS_ENABLED`.
- Speakr failures become `ToolError` via `errors.py`; never return an error as a normal result.
- Never log or return a token. Tokens go in headers only.
- `tool_budget.json` caps the tool-list size. Raise it only with a reason.
- Test data uses made-up names. Never real people, clients or hosts.

## Commands

```sh
uv run pytest                 # unit tests
uv run pytest -m live         # real Speakr, read-only; needs SPEAKR_URL, SPEAKR_API_TOKEN
uv run ruff check . && uv run ruff format --check . && uv run mypy
openspec validate --all
```

## Speakr API reference

Upstream docs: `docs/user-guide/api-reference.md` in murtaza-nasir/speakr. Scope per route is in `/api/v1/openapi.json` (`x-required-scopes`).
