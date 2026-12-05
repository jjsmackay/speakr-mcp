# Design

## Context

HTTP mode today is `build_http_app` in `http.py`: FastMCP's Streamable HTTP app at `/mcp` with a static-bearer ASGI middleware. `SpeakrClient` builds one `httpx.AsyncClient` with the Speakr token baked into its default headers, and caches tag and folder lists on the instance. `check_token` calls `/tokens/current` at startup.

Speakr (v0.10.21+) accepts a JWT access token from its own OIDC provider as an API bearer when `SSO_API_TOKENS_ENABLED=true` and the token's client (`azp`, `aud` or RFC 9068 `client_id`) is in `SSO_API_ALLOWED_CLIENTS`. The person's Speakr account must already be linked to the token's `sub` by an SSO sign-in. Scopes come from `SSO_API_SCOPES`, narrowed per client by `SSO_API_CLIENT_SCOPES`.

FastMCP 4.2 ships `OIDCProxy` (`fastmcp.server.auth.oidc_proxy`): it presents itself to MCP clients as an OAuth authorization server with Dynamic Client Registration and CIMD, uses one confidential client at the upstream provider, issues its own short JWTs (audience = its resource URL), stores the upstream tokens encrypted in an `AsyncKeyValue` store, and on each request swaps its JWT for the upstream token, refreshing it when needed. Inside a tool, `get_access_token()` returns the validated upstream token. Its own route layout assumes the app is mounted under the base URL's path: probed with `base_url=https://mcp.example.com/speakr/acme` and `http_app(path="/mcp")`, it serves `/authorize`, `/token`, `/register`, `/auth/callback`, `/consent`, `/.well-known/oauth-authorization-server` and `/mcp` relative to the mount, and the path-inserted `/.well-known/oauth-protected-resource/speakr/acme/mcp` from the root.

The proxy in front (Caddy in the reference deployment) passes the path through unchanged, so this app must itself answer at the prefixed paths.

## Goals / Non-Goals

**Goals:**
- Each person acts in Speakr as themselves, with Speakr enforcing their access.
- Works behind a path-routing proxy on a shared host.
- No Speakr API token stored anywhere in `oauth` mode.

**Non-Goals:**
- Speakr's token exchange. Speakr's own guidance is that a tool server is never an exchange client, so a model can never mint a stored token.
- Running the OIDC provider, or Dynamic Client Registration at the provider. One confidential client at the provider is enough; MCP clients register with this server.
- Redis or other shared stores, and several replicas. One instance per tenant, state on a volume.
- Changing stdio or `bearer` mode.

## Decisions

**Use FastMCP's `OIDCProxy`, not a hand-rolled authorization server or the provider directly.**
Alternatives: (a) point MCP clients straight at Keycloak (`KeycloakAuthProvider`, Keycloak DCR) and forward the same token to Speakr. That passes the client's token through to an upstream API, which the MCP authorization spec forbids, and needs Keycloak 26.6+ DCR open to the internet. (b) The TypeScript `mcp-server-framework` that komodo-mcp uses has the same proxy pattern, but would mean a rewrite in another language. (c) Our own implementation: more code to get wrong in the part that matters most. The proxy keeps the client-facing token (audience = this server) separate from the upstream token (sent only to Speakr).

**The upstream token goes to Speakr per request; no exchange.**
`SpeakrClient.request` takes the bearer per call from a token source. In `bearer` mode and stdio the source returns the configured token; in `oauth` mode it returns `get_access_token().token`, and raises a tool error if there is none (which FastMCP's auth middleware should already have prevented). The `httpx.AsyncClient` no longer carries an `Authorization` default header in either mode, so a missing per-request token can't fall back to a shared one.
The proxy runs with `token_expiry_threshold_seconds=60`: an upstream token with a minute or less left is refreshed before the call, so Speakr never gets one that expires in flight. The provider's access-token lifetime must be well above 60 seconds, or every call refreshes.

**Per-person name cache.**
The cache key becomes `(person, kind)`, where person is the upstream token's `sub` claim in `oauth` mode and a fixed key otherwise. Entries keep the 60-second lifetime. The cache stays in memory; it is small and losing it on restart costs one call.

**App layout under the prefix.**
`build_oauth_app` returns a Starlette app that:
- mounts FastMCP's `http_app(path="/mcp")` at the public URL's path, or at `""` when the path is empty (the inner app's routes can't be lifted out: FastMCP's request-context and authentication middleware and `app.state` live on that app, not on its routes);
- serves at the root the path-inserted metadata FastMCP expects there (`/.well-known/oauth-protected-resource<prefix>/mcp`), plus `/.well-known/oauth-authorization-server<prefix>` (RFC 8414 path insertion for the issuer) and `<prefix>/.well-known/openid-configuration` (OIDC path appending), all returning the same authorization-server document;
- removes or never registers the bare `/.well-known/...` routes at the root;
- serves `GET /health` at the root for the container health check, and at `<prefix>/health` for the proxy route.
Tests assert the exact set of answering paths, so a FastMCP upgrade that moves routes fails loudly.

**Host allowlist and forwarded headers.**
The `oauth` app's outermost middleware is our own `StrictHostGuard`: the `Host` header must be the public URL's host (any port) or an exact `SPEAKR_MCP_ALLOWED_HOSTS` entry (an entry with a port matches only that port; no wildcards), else 421. Loopback names pass only on `GET`/`HEAD` of `/health` and `<prefix>/health`, for the container health check. FastMCP's `HostOriginGuardMiddleware` can't do the Host check alone: its allowlist always admits `localhost`, `127.0.0.1`, `::1` and the bind address, which the spec forbids. It stays behind our guard in strict mode with every host allowed, so FastMCP's Origin check still applies, with the public URL's origin as the allowed origin. `bearer` mode keeps FastMCP's guard as it was. uvicorn runs with `proxy_headers=False`, so `X-Forwarded-*` is never trusted; every URL comes from `SPEAKR_MCP_PUBLIC_URL`.

**State store.**
FastMCP's disk key-value store under `SPEAKR_MCP_STATE_DIR`, wrapped in FastMCP's Fernet encryption wrapper with a key derived from `SPEAKR_MCP_OAUTH_KEY` by HKDF with a fixed info string. The JWT signing key is derived from the same secret with a different info string, so one secret drives both and the two keys never coincide. A wrong key on restart makes stored entries undecryptable; the wrapper must treat that as a miss (sign-in again), not a crash. If FastMCP's wrapper raises instead, the store gets a thin wrapper that returns a miss and logs once.

**Upstream scopes.**
The upstream sign-in asks for `openid profile email` unless the optional `SPEAKR_MCP_OIDC_SCOPES` overrides it. Keycloak returns a refresh token for the standard flow without `offline_access`, so it isn't requested by default. MCP clients see `valid_scopes` limited to what is configured.

**Consent.**
Keep FastMCP's consent page (`require_authorization_consent=True`). It is the defence against a malicious registered client riding an existing provider session.

**Startup check in `oauth` mode.**
`GET /api/v1/sso/status` with no credentials. It can't tell us whether our client ID is allowed (that field only covers exchange clients), so a misconfigured Speakr shows up as the 401 sign-in error on the first tool call. That message names the client ID so an admin knows what to add.

**Mode-aware errors.**
`speakr_error` takes the auth mode. In `oauth` mode 401 and `insufficient_scope` get the texts in the specs; every other mapping is shared.

**Settings shape.**
`Settings` gains `auth_mode` and an optional `OAuthSettings` (frozen dataclass, secrets with `repr=False`). `api_token` becomes optional, required by validation in stdio and `bearer` mode only. `Settings.from_env` validates per mode; the CLI validates the transport/mode pairing before any network call.

## Risks / Trade-offs

- [FastMCP route layout changes in a minor release] → the path-set test fails; the pin is `fastmcp>=4.2,<5` and the lock file fixes the exact version in the image.
- [Speakr not configured for SSO tokens] → every call fails with the sign-in error naming the client ID; the deployment doc lists the three Speakr settings.
- [Keycloak access token lifetime is short (5 minutes by default)] → the proxy refreshes transparently; the refresh token lifetime (SSO session idle) bounds how long a person stays signed in.
- [State volume lost] → everyone signs in again; nothing else is lost.
- [Anyone on the internet can register an MCP client] → registration alone grants nothing: tokens come only after a provider sign-in and the consent page, and Speakr still checks the person.
- [The person's Speakr scopes are whatever the admin set for this client] → documented; write tools stay behind `SPEAKR_WRITE_TOOLS_ENABLED` as well.

## Migration Plan

Additive: existing `bearer` and stdio deployments need no change. To move an HTTP deployment to `oauth`: create the confidential client at the provider with redirect `<public URL>/auth/callback`; on Speakr set `SSO_API_TOKENS_ENABLED=true`, add the client ID to `SSO_API_ALLOWED_CLIENTS`, and set its scopes; replace `SPEAKR_API_TOKEN` and `SPEAKR_MCP_HTTP_TOKEN` with the `oauth` settings and a state volume. Rollback is restoring the old environment.
