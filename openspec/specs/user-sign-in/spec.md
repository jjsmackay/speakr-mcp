# user-sign-in Specification

## Purpose

Lets one HTTP instance serve many people, each signing in through the OIDC provider that Speakr already uses and acting in Speakr as themselves, with no shared Speakr token.

## Requirements

### Requirement: OAuth mode settings
With `SPEAKR_MCP_AUTH=oauth` and the HTTP transport, the server SHALL require `SPEAKR_URL`, `SPEAKR_MCP_PUBLIC_URL`, `SPEAKR_MCP_OIDC_DISCOVERY_URL`, `SPEAKR_MCP_OIDC_CLIENT_ID`, `SPEAKR_MCP_OIDC_CLIENT_SECRET`, `SPEAKR_MCP_OAUTH_KEY` (at least 32 characters) and `SPEAKR_MCP_STATE_DIR`, and SHALL refuse to start, naming each missing or invalid variable, when any is absent.

#### Scenario: Client secret missing
- **WHEN** the server starts in `oauth` mode without `SPEAKR_MCP_OIDC_CLIENT_SECRET`
- **THEN** it exits with a non-zero status and a message naming that variable, without printing any secret

#### Scenario: Short key
- **WHEN** `SPEAKR_MCP_OAUTH_KEY` is shorter than 32 characters
- **THEN** the server exits with a message saying the key must be at least 32 characters

#### Scenario: Unknown mode
- **WHEN** `SPEAKR_MCP_AUTH` is set to a value other than `bearer` or `oauth`
- **THEN** the server exits with a message listing the two accepted values

### Requirement: OAuth mode is HTTP only
`oauth` mode SHALL be refused with the stdio transport, and the server SHALL refuse to start in `oauth` mode when `SPEAKR_API_TOKEN` or `SPEAKR_MCP_HTTP_TOKEN` is set, so that no shared credential can stand in for a person's sign-in.

#### Scenario: Shared Speakr token set
- **WHEN** the server starts in `oauth` mode with `SPEAKR_API_TOKEN` set
- **THEN** it exits with a message saying `oauth` mode acts as each person and the shared token must be removed

#### Scenario: stdio
- **WHEN** `SPEAKR_MCP_AUTH=oauth` is set and the transport is stdio
- **THEN** the server exits with a message saying `oauth` needs `--transport http`

### Requirement: Public URL with a path
`SPEAKR_MCP_PUBLIC_URL` SHALL be an absolute `https` URL with no query, fragment or credentials, and MAY carry a path. The server SHALL build every OAuth endpoint, callback and metadata URL from it and SHALL NOT derive them from the request's `Host` or `X-Forwarded-*` headers. The MCP endpoint SHALL be `<public URL>/mcp`.

#### Scenario: Path prefix
- **WHEN** the public URL is `https://mcp.example.com/speakr/acme`
- **THEN** the server answers MCP requests at `/speakr/acme/mcp` and not at `/mcp`

#### Scenario: Forged forwarded host
- **WHEN** a request carries `X-Forwarded-Host: evil.example`
- **THEN** every URL in the server's OAuth metadata and challenges still names `mcp.example.com`

#### Scenario: Plain http
- **WHEN** the public URL starts with `http://`
- **THEN** the server refuses to start and asks for an https URL

### Requirement: Unauthenticated requests are challenged
A request to the MCP endpoint without a valid token issued by this server SHALL get 401 with `WWW-Authenticate: Bearer` carrying `resource_metadata` set to the absolute URL of this server's protected-resource metadata, and SHALL NOT reach Speakr.

#### Scenario: No token
- **WHEN** a client posts to `/speakr/acme/mcp` with no `Authorization` header
- **THEN** the answer is 401, its `WWW-Authenticate` header names `resource_metadata="https://mcp.example.com/.well-known/oauth-protected-resource/speakr/acme/mcp"`, and Speakr receives no request

### Requirement: Discovery metadata under the prefix
The issuer SHALL be the public URL, with one trailing `/` when it has no path, and identical in every metadata document, token and redirect. Protected-resource metadata SHALL be at `/.well-known/oauth-protected-resource<prefix>/mcp`, and authorization-server metadata at `/.well-known/oauth-authorization-server<prefix>` and `<prefix>/.well-known/openid-configuration`. With a path, nothing SHALL be served at the bare root `/.well-known/` paths.

#### Scenario: Authorization-server metadata
- **WHEN** a client fetches `/.well-known/oauth-authorization-server/speakr/acme`
- **THEN** the document's `issuer` is `https://mcp.example.com/speakr/acme` and its endpoints sit under that URL

#### Scenario: Root public URL
- **WHEN** the public URL is `https://mcp.example.com`
- **THEN** every metadata document names the issuer `https://mcp.example.com/`, and so do the `iss` claim of issued tokens and the `iss` on the sign-in redirect

#### Scenario: Bare root
- **WHEN** the public URL has a path and a client fetches `/.well-known/oauth-authorization-server` or `/.well-known/oauth-protected-resource`
- **THEN** the answer is 404

### Requirement: Tokens are bound to this server
The server SHALL accept only access tokens it issued whose audience is its own MCP endpoint URL, path included. A token issued for another resource, or by the upstream provider directly, SHALL get 401.

#### Scenario: Upstream token presented directly
- **WHEN** a client sends an access token from the OIDC provider itself as the bearer
- **THEN** the server answers 401 and does not call Speakr

### Requirement: Each person acts as themselves in Speakr
For every Speakr call made during a tool call in `oauth` mode, the server SHALL send the calling person's current upstream access token as `Authorization: Bearer`, and no other credential. It SHALL refresh an expired upstream token before use when the provider issued a refresh token. It SHALL NOT call Speakr's `/api/v1/tokens/exchange`.

#### Scenario: Two people
- **WHEN** person A and person B each call `speakr_recordings_search`
- **THEN** Speakr receives A's upstream token on A's calls and B's on B's, and each sees only what Speakr lets them see

#### Scenario: No exchange
- **WHEN** any tool runs in `oauth` mode
- **THEN** no request is made to `/api/v1/tokens/exchange`

### Requirement: Name lookups are per person
Cached tag and folder lists SHALL be kept separately for each signed-in person, so one person's names are never used to resolve or list another person's.

#### Scenario: Different tags
- **WHEN** person A has a tag named "Board" and person B does not, and A lists tags before B filters by "Board"
- **THEN** B's call fails with no tag named "Board" rather than using A's tag id

### Requirement: Refused sign-in is explained
When Speakr answers 401 to a call made with a person's upstream token, the tool error SHALL say that Speakr did not accept the sign-in, that the person signs in to Speakr in a browser with SSO once to link their account, and that the Speakr administrator adds this server's client ID to `SSO_API_ALLOWED_CLIENTS` if it still fails. It SHALL NOT tell them to create an API token.

#### Scenario: Account not linked
- **WHEN** Speakr answers 401 to a person's call
- **THEN** the tool result has `isError: true`, names the client ID, and does not mention creating an API token

### Requirement: Missing scope is explained
When Speakr answers 403 `insufficient_scope` to a call made with a person's upstream token, the tool error SHALL name the scope and say that the Speakr administrator grants it through `SSO_API_SCOPES` or `SSO_API_CLIENT_SCOPES`, rather than telling the person to recreate a token.

#### Scenario: Missing scope in OAuth mode
- **WHEN** Speakr answers 403 `insufficient_scope` to a call made with a person's sign-in
- **THEN** the tool result has `isError: true`, names the scope, and names `SSO_API_SCOPES` and `SSO_API_CLIENT_SCOPES`

### Requirement: Sign-in state survives restarts
Client registrations, issued tokens and upstream tokens SHALL be stored under `SPEAKR_MCP_STATE_DIR`, encrypted with a key derived from `SPEAKR_MCP_OAUTH_KEY`, so a restart with the same key and directory keeps everyone signed in. Changing the key SHALL sign everyone out rather than fail.

#### Scenario: Restart
- **WHEN** the server restarts with the same key and state directory
- **THEN** a token issued before the restart is still accepted

#### Scenario: Key changed
- **WHEN** the server restarts with a different `SPEAKR_MCP_OAUTH_KEY`
- **THEN** tokens issued before are rejected with 401 and the server starts normally

### Requirement: Consent before redirect
Before sending a person to the OIDC provider, the server SHALL show a consent page naming the MCP client that asked, so a sign-in started by an unknown client is not completed silently.

#### Scenario: New client
- **WHEN** a newly registered MCP client starts an authorization
- **THEN** the server shows a consent page naming that client before redirecting to the provider

### Requirement: OAuth mode startup check
At startup in `oauth` mode the server SHALL call Speakr's unauthenticated `/api/v1/sso/status`. It SHALL refuse to start when the answer is a redirect, or 404 (a Speakr older than v0.10.21), and SHALL log a warning and start when Speakr cannot be reached.

#### Scenario: Old Speakr
- **WHEN** `/api/v1/sso/status` answers 404
- **THEN** the server exits with a message saying `oauth` mode needs Speakr v0.10.21 or later

#### Scenario: Speakr down
- **WHEN** Speakr cannot be reached at startup
- **THEN** the server logs a warning and starts
