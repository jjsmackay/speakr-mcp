# server-runtime Specification

## Purpose

How the speakr-mcp server is configured, reached and secured, and the rules on errors and response size that every tool follows.

## Requirements

### Requirement: Configuration fails closed
The server SHALL read the Speakr base URL from the environment and refuse to start when it is missing. With stdio, or HTTP in `bearer` mode (the default), it SHALL also read the Speakr API token, refuse to start when it is missing, check it against Speakr at startup and refuse to start when Speakr rejects it (401). When Speakr cannot be reached at startup it SHALL log a warning and start, and report the failure on each tool call.

#### Scenario: Token missing
- **WHEN** `SPEAKR_API_TOKEN` is not set and the server runs over stdio or in `bearer` mode
- **THEN** the server exits with a non-zero status and a message naming the missing variable, without printing any secret

#### Scenario: Token rejected
- **WHEN** Speakr answers the startup check with 401
- **THEN** the server exits with a message saying the token is invalid or expired and where to create a new one

#### Scenario: OAuth mode without a Speakr token
- **WHEN** the server starts in `oauth` mode with every `oauth` setting and no `SPEAKR_API_TOKEN`
- **THEN** it starts

### Requirement: Startup checks what the URL and token reach
When Speakr's startup answer is a redirect, such as a Cloudflare Access login, the server SHALL refuse to start and say the URL does not reach Speakr directly. A token with full access (scopes reported as `full`) SHALL start with a warning that a narrower token is enough.

#### Scenario: Behind a login gate
- **WHEN** the startup check is redirected to a Cloudflare Access login page
- **THEN** the server exits with a message naming Cloudflare Access and asking for an address that reaches Speakr directly, without the redirect's query string

#### Scenario: Full-access token
- **WHEN** Speakr reports the token's scopes as `full`
- **THEN** the server starts and logs a warning that a read-scoped token is enough

### Requirement: Secrets stay out of output
The Speakr token, the HTTP bearer token, the OIDC client secret, the OAuth key and every access or refresh token SHALL NOT appear in logs, tool results, error messages or the process command line.

#### Scenario: Error from Speakr
- **WHEN** a Speakr call fails
- **THEN** the tool error contains the Speakr error code and a fix, and no token value

#### Scenario: OAuth configuration error
- **WHEN** `oauth` mode refuses to start because a setting is invalid
- **THEN** the message names the variable and does not contain the client secret or the OAuth key

### Requirement: Transports
The server SHALL serve stdio by default. With HTTP selected it SHALL serve stateless Streamable HTTP at `/mcp` in `bearer` mode and at `<public URL path>/mcp` in `oauth` mode, SHALL NOT serve the legacy HTTP+SSE transport, and SHALL support MCP protocol revisions 2025-11-25 and 2026-07-28.

#### Scenario: Older client
- **WHEN** a client negotiates protocol revision 2025-11-25
- **THEN** the handshake succeeds and tools can be listed and called

### Requirement: HTTP access control
In HTTP `bearer` mode the server SHALL refuse to start unless `SPEAKR_MCP_HTTP_TOKEN` is set. Every request except `GET /health` SHALL carry `Authorization: Bearer <token>`, compared in constant time; any other request SHALL get 401 with a `WWW-Authenticate: Bearer` header. In both HTTP modes, requests whose Host header is not in the configured allowlist SHALL be refused; in `oauth` mode the public URL's host is always allowed. A token in the query string SHALL NOT be accepted.

#### Scenario: No bearer token
- **WHEN** a request to `/mcp` in `bearer` mode has no `Authorization` header
- **THEN** the server answers 401 with `WWW-Authenticate: Bearer` and does not call Speakr

#### Scenario: Health check
- **WHEN** `GET /health` is requested without a token
- **THEN** the server answers 200 with no recording data

#### Scenario: Unknown Host in OAuth mode
- **WHEN** a request in `oauth` mode carries a Host header that is neither the public URL's host nor in `SPEAKR_MCP_ALLOWED_HOSTS`
- **THEN** the server refuses it

### Requirement: Tool errors are visible to the model
A failed tool call SHALL return a tool result with `isError: true` whose text says what went wrong and how to fix it. Speakr's 401, 403 `insufficient_scope`, 404, 409, 429 and `feature_disabled` responses SHALL each map to a specific fix (new token, scope to add, tool to find the right id, wait time).

#### Scenario: Missing scope
- **WHEN** Speakr answers 403 `insufficient_scope`
- **THEN** the tool result has `isError: true` and names the scope the token needs

#### Scenario: Rate limited
- **WHEN** Speakr answers 429 with `Retry-After: 12`
- **THEN** the tool result has `isError: true` and says to retry after 12 seconds

### Requirement: Tool metadata and results
Every tool SHALL have a `speakr_` snake_case name, explicit `readOnlyHint`, `destructiveHint`, `idempotentHint` and `openWorldHint` annotations, and a declared output schema. Every successful result SHALL carry structured content with null and empty fields removed, plus a short text summary that is not the JSON itself.

#### Scenario: Listing tools
- **WHEN** a client lists tools
- **THEN** every tool shows all four annotations and an output schema

### Requirement: Responses stay small
Lists SHALL be paged with an opaque cursor and capped at 100 items per page. Transcripts SHALL be paged. Tools with a large detailed form SHALL accept `response_format` of `concise` (default) or `detailed`.

#### Scenario: Next page
- **WHEN** a list result has more items
- **THEN** it returns `next_cursor`, and passing it back returns the next page
