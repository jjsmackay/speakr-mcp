# Proposal

## Why

HTTP mode holds one Speakr token, so everyone who reaches an instance acts as one Speakr user, and the only gate is a shared bearer token. That rules out a hosted instance that several people use, and it can't be offered as a remote connector to clients such as claude.ai, which sign in with OAuth and can't send a static header. Speakr v0.10.21 and later accept an access token from the same OIDC provider that signs people in to Speakr, which lets the server act as each person without holding any Speakr token.

## What Changes

- A new HTTP auth mode, `oauth`, chosen with `SPEAKR_MCP_AUTH=oauth`. The existing static-bearer mode stays the default and stays as it is. stdio is unchanged.
- In `oauth` mode the server is an MCP OAuth authorization server in front of an upstream OIDC provider (Keycloak, Pocket ID, Authentik and the like). MCP clients register and sign in through it; each person signs in at the provider.
- Each tool call sends the caller's own upstream access token to Speakr as the bearer. Speakr checks it and applies that person's recordings, shares and scope limits. The server holds no Speakr API token in this mode, refuses to start if one is set, and never calls Speakr's token exchange.
- The server is reachable under a configured public URL that may carry a path, such as `https://mcp.example.com/speakr/acme`. That URL sets the MCP endpoint, the OAuth issuer, the protected-resource metadata and the token audience, so several servers can share one host behind a path-routing proxy. Nothing is served at the bare root `/.well-known/` locations.
- OAuth state (client registrations, sessions, the upstream tokens) persists in an encrypted store in a configured directory, so a restart doesn't sign everyone out.
- Name lookups (tags, folders) are cached per person, not per instance.
- Tool errors in `oauth` mode tell the person how to fix a refused sign-in instead of telling them to make a new token.
- Startup fails closed when any `oauth` setting is missing or invalid, and refuses a Speakr URL that redirects.

## Capabilities

### New Capabilities
- `user-sign-in`: the `oauth` HTTP mode: its settings, how a person signs in, how their identity reaches Speakr, where the OAuth endpoints and metadata live under a path prefix, and how its state is stored.

### Modified Capabilities
- `server-runtime`: configuration no longer always needs a Speakr token (only stdio and bearer mode do); the HTTP access-control requirement applies to bearer mode only; the Speakr 401 error depends on the mode.

## Impact

- Code: `config.py` (new settings and validation), `http.py` (a second app builder for `oauth`), `client.py` (per-request token and per-person name cache), `cli.py` and `server.py` (mode selection and the startup check), `errors.py` (mode-aware 401 text).
- Dependencies: none new. FastMCP 4 already ships the OIDC proxy, the key-value stores and the encryption wrapper.
- Docs: README, `docs/deployment.md`, `docs/design.md` (moves per-user sign-in out of "Not built yet"), `SECURITY.md`, `.env.example`, `CHANGELOG.md`.
- Deployment: a confidential client at the OIDC provider, and on Speakr `SSO_API_TOKENS_ENABLED=true` with this client in `SSO_API_ALLOWED_CLIENTS` (never in `SSO_API_EXCHANGE_CLIENTS`). Each person signs in to Speakr with SSO once so their account is linked.
