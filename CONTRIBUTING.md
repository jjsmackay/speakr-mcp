# Contributing

Issues and pull requests are welcome. For anything bigger than a fix, open an issue first so we can agree on the shape before you write code.

## Setup

```sh
uv sync
uv run pytest
```

Python 3.12 and [uv](https://docs.astral.sh/uv/). No Speakr is needed for the unit tests, which mock it with respx.

## Before you open a pull request

```sh
uv run ruff check . && uv run ruff format --check . && uv run mypy
uv run pytest
```

CI runs the same checks, plus gitleaks and a Docker build.

If you have a Speakr instance, also run the read-only live checks:

```sh
SPEAKR_URL=https://speakr.example.com SPEAKR_API_TOKEN=... uv run pytest -m live
```

## Planning changes

Behaviour is specified with [OpenSpec](https://github.com/Fission-AI/OpenSpec). The current contract is in `openspec/specs/`. A change that adds or alters behaviour goes in `openspec/changes/<name>/`, with a proposal, spec deltas and tasks, and is archived into `openspec/specs/` once it lands. A bug fix that doesn't change the contract doesn't need one.

## Rules the tests enforce

`tests/test_guardrails.py` fails when a tool breaks these:

- The name is `speakr_` plus snake_case.
- All four annotations are set explicitly.
- It has an output schema, from a model in `models.py`.
- It is listed in exactly one of `READ_TOOLS` and `WRITE_TOOLS`.
- The whole tool list stays under the cap in `tool_budget.json`. Raise the cap only in the change that needs it, and say why.

## Rules the tests can't enforce

- Write tools go in `tools_write.py`, behind `SPEAKR_WRITE_TOOLS_ENABLED`.
- Speakr failures become a `ToolError` through `errors.py`, with a message that tells the agent what to do. Never return an error as a normal result.
- Never log or return a token. Tokens go in request headers only.
- Prefer improving an existing tool over adding a new one. [docs/design.md](docs/design.md) explains why.
