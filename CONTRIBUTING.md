# Contributing

Issues and pull requests are welcome. For anything bigger than a fix, open an issue first so we can agree on the shape before you write code.

## Setup

```sh
uv sync
uv run pytest
```

Python 3.12 and [uv](https://docs.astral.sh/uv/). The unit tests mock Speakr with respx, so you don't need a Speakr instance.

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

## Commits and pull requests

Commit subjects and PR titles follow [Conventional Commits](https://www.conventionalcommits.org/en/v1.0.0/): `type(scope): summary`, lowercase, imperative, about 72 characters, no full stop. Types: `feat`, `fix`, `docs`, `test`, `refactor`, `perf`, `build`, `ci`, `chore`. Add `!` after the type for a breaking change, such as `feat!: rename speakr_inquire`.

Pull requests are squash-merged, and the PR title becomes the commit on `main`. Write the title as that commit. Put the why in the PR body, and keep it short: what changed, what you checked, anything a reviewer must know before merging.

## Planning changes

This repo specifies behaviour with [OpenSpec](https://github.com/Fission-AI/OpenSpec). The current contract is in `openspec/specs/`. Put a change that adds or alters behaviour in `openspec/changes/<name>/`, with a proposal, spec deltas and tasks, and archive it into `openspec/specs/` once it lands. A bug fix that doesn't change the contract doesn't need one.

## Rules the tests enforce

`tests/test_guardrails.py` fails when a tool breaks these:

- The name is `speakr_` plus snake_case.
- It sets all four annotations.
- It has an output schema, from a model in `models.py`.
- It appears in one of `READ_TOOLS` and `WRITE_TOOLS`, and not both.
- The whole tool list stays under the cap in `tool_budget.json`. Raise the cap only in the change that needs it, and say why.

## Rules the tests can't enforce

- Write tools go in `tools_write.py`, behind `SPEAKR_WRITE_TOOLS_ENABLED`. Tools that change folder or tag settings are in `CONFIG_TOOLS` and also need `SPEAKR_CONFIG_TOOLS_ENABLED`.
- Speakr failures become a `ToolError` through `errors.py`, with a message that tells the agent what to do. Never return an error as a normal result.
- Never log or return a token. Tokens go in request headers only.
- Prefer improving an existing tool over adding a new one. [docs/design.md](docs/design.md) explains why.
