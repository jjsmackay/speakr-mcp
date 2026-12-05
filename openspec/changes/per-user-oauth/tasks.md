# Tasks

## 1. Settings

- [ ] 1.1 Add `auth_mode` (`bearer` default, `oauth`) and a frozen `OAuthSettings` (public URL, discovery URL, client ID, client secret, OAuth key, state dir, optional scopes) to `config.py`, with secrets `repr=False`; make `api_token` optional and required only for stdio and `bearer`. Verify with tests in `tests/test_config.py` covering every "OAuth mode settings", "OAuth mode is HTTP only" and "Public URL with a path" scenario, and that no secret appears in any `ConfigError` text or `repr(settings)`.
- [ ] 1.2 Validate the transport/mode pairing in `cli.py` before any network call (stdio + `oauth` refused). Verify with a CLI test that exits non-zero with the `--transport http` message.

## 2. Per-request Speakr credentials

- [ ] 2.1 Change `SpeakrClient` to take the bearer per request from a token source: the configured token in stdio and `bearer` mode, the caller's upstream token in `oauth` mode; drop the default `Authorization` header. Verify existing read and write tool tests still pass and a new test shows two different upstream tokens reach Speakr on two calls.
- [ ] 2.2 Key the tag and folder cache by person (upstream `sub` in `oauth` mode, a fixed key otherwise). Verify with the "Different tags" scenario as a test.
- [ ] 2.3 Make `speakr_error` mode-aware: `oauth` 401 gives the sign-in fix naming the client ID, `oauth` `insufficient_scope` points at `SSO_API_SCOPES` / `SSO_API_CLIENT_SCOPES`. Verify with tests in `tests/test_errors.py` for both, including that the 401 text never mentions creating an API token.
- [ ] 2.4 Add a test that runs every read tool in `oauth` mode and asserts no request goes to `/api/v1/tokens/exchange`.

## 3. OAuth HTTP app

- [ ] 3.1 Build the `OIDCProxy` from `OAuthSettings`: HKDF-derived JWT signing key and storage key from `SPEAKR_MCP_OAUTH_KEY`, disk store under the state dir wrapped in Fernet encryption, consent on, `valid_scopes` from settings. Verify with a unit test that constructs it against a stubbed discovery document.
- [ ] 3.2 Add `build_oauth_app` in `http.py`: FastMCP app mounted at the public URL's path, root path-inserted metadata routes, `<prefix>/.well-known/openid-configuration`, `/health` and `<prefix>/health`, no bare-root `/.well-known/` routes, Host allowlist plus the public host, `proxy_headers=False`. Verify with a test asserting the exact set of answering paths, the issuer value, the 401 `resource_metadata` URL, 404 on bare-root `/.well-known/` paths, a forged `X-Forwarded-Host` not changing metadata, and an unknown Host being refused.
- [ ] 3.3 Verify token binding with tests: a raw upstream JWT as bearer gets 401 without a Speakr call; a token issued by this server under a different key gets 401 after restart; a token survives a restart with the same key and state dir.
- [ ] 3.4 Wire mode selection in `cli.py`: `oauth` runs the `/api/v1/sso/status` startup check (exit on redirect or 404, warn when unreachable) instead of `check_token`. Verify with tests in `tests/test_startup.py` for each outcome.

## 4. Docs

- [ ] 4.1 Update `README.md` (configuration table, security), `docs/deployment.md` (OAuth mode: provider client, Speakr settings, proxy routes, state volume, Docker Compose example), `docs/design.md` (move per-user sign-in out of "Not built yet", describe the token flow), `SECURITY.md`, `.env.example` and `CHANGELOG.md`. Verify every environment variable in `config.py` appears in the README table and `.env.example`.

## 5. Integration

- [ ] 5.1 Run `uv run ruff check . && uv run ruff format --check . && uv run mypy`, `uv run pytest` and `openspec validate --all --strict`, and check the tool budget test still passes; all green.
- [ ] 5.2 Build the Docker image and start it in `oauth` mode against a stubbed discovery URL to confirm it boots and answers `/health` and the 401 challenge.

## Workflow follow-up

- Deploy behind the path-routing proxy, create the provider client, set Speakr's SSO API settings, and add a health monitor.
- Archive the change after the PR merges.
