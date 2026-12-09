# Deployment

There are two ways to run the server.

- **stdio** (the default): your MCP client starts the server as a child process. One user, nothing to host. Use this unless you have a reason not to. Setup is in the [README](../README.md#quick-start).
- **Streamable HTTP**: one long-running instance that clients connect to over the network. Use it to run the server next to Speakr, or to give a client that can't start local processes access to it.

HTTP has two auth modes, set with `SPEAKR_MCP_AUTH`:

- **`bearer`** (the default): one Speakr API token for the instance and one shared bearer token for clients. Every call acts as the token's Speakr user. For a private network.
- **`oauth`**: people sign in through the OIDC provider Speakr already uses (Keycloak, Pocket ID, Authentik and the like), and each acts in Speakr as themselves. The server holds no Speakr token. Clients that sign in with OAuth, such as claude.ai's custom connectors, can use it. See [Sign-in mode](#sign-in-mode-oauth).

## HTTP mode

HTTP mode is stateless Streamable HTTP at `/mcp`. It answers in JSON and needs no sticky sessions. It doesn't serve the legacy HTTP+SSE transport. This section covers `bearer` mode.

It refuses to start without both of these:

- `SPEAKR_MCP_HTTP_TOKEN`: a random string of at least 32 characters. Clients send it as `Authorization: Bearer <token>`. The server ignores a token in the query string.
- `SPEAKR_MCP_ALLOWED_HOSTS`: the `Host` header values clients will use, comma-separated, with the port when clients use one, for example `speakr-mcp.lan:8000`. The server refuses any other `Host`, which blocks DNS-rebinding attacks from a browser.

Generate a token with:

```sh
python -c "import secrets; print(secrets.token_urlsafe(32))"
```

`GET /health` needs no token, and returns `{"status": "ok", "version": "..."}`.

### Docker

The image runs as a non-root user and serves HTTP on port 8000. It has a health check.

```sh
cp .env.example .env    # then fill it in
docker build -t speakr-mcp .
docker run -d --name speakr-mcp --env-file .env -p 8000:8000 speakr-mcp
```

CI publishes images to `ghcr.io/jjsmackay/speakr-mcp`.

With Docker Compose, next to Speakr:

```yaml
services:
  speakr-mcp:
    image: ghcr.io/jjsmackay/speakr-mcp:latest
    restart: unless-stopped
    env_file: .env
    ports:
      - "8000:8000"
```

If the MCP server and Speakr share a Compose network, `SPEAKR_URL` can be Speakr's service name, such as `http://speakr:8899`.

### Without Docker

```sh
uvx --from git+https://github.com/jjsmackay/speakr-mcp speakr-mcp --transport http --host 0.0.0.0 --port 8000
```

`--log-level` takes `DEBUG`, `INFO`, `WARNING` or `ERROR`. Logs go to stderr.

### Connecting a client

Point the client at `http://<host>:8000/mcp` with the bearer token. For Claude Code:

```sh
claude mcp add --transport http speakr http://speakr-mcp.lan:8000/mcp \
  --header "Authorization: Bearer your-http-token"
```

## Sign-in mode (oauth)

In `oauth` mode the server is an MCP OAuth authorization server in front of your OIDC provider. An MCP client registers with the server and sends the person to sign in. The server shows a consent page naming the client, then sends the person on to the provider. After they sign in, the client gets a token from this server, never the provider's. On each tool call the server sends that person's own provider access token to Speakr, and Speakr checks it and applies their recordings, shares and scopes. The server refreshes the provider token before use once it has 60 seconds or less left, so set the provider's access-token lifetime well above a minute (Keycloak's default of 5 minutes is fine). It never calls Speakr's token exchange, and it never sees a Speakr API token.

It needs Speakr v0.10.21 or later, and an https address in front of it.

### 1. A client at the provider

Create one confidential client (a client with a secret) for this server, using the authorization-code flow. Its redirect URI is your public URL plus `/auth/callback`, for example `https://mcp.example.com/speakr/auth/callback`. In Keycloak that is an OpenID Connect client with client authentication on and the standard flow enabled. Pocket ID and Authentik call it an OIDC client or provider with a secret.

MCP clients don't register at the provider. They register with this server, so you don't need dynamic client registration at the provider.

### 2. Speakr settings

On Speakr:

- `SSO_API_TOKENS_ENABLED=true`, so Speakr accepts the provider's access tokens as API bearers.
- Add this server's client ID to `SSO_API_ALLOWED_CLIENTS`.
- Set the scopes those tokens get with `SSO_API_SCOPES`, or for this client alone with `SSO_API_CLIENT_SCOPES`. `read` is enough for the read tools. Add `process` for `speakr_inquire`, and `write` for the write tools, with `share` to file recordings in group folders or add group tags.
- Never add this server's client to `SSO_API_EXCHANGE_CLIENTS`. The server doesn't need it, and it would let a token be traded for a stored Speakr token.

Each person signs in to Speakr in a browser with SSO once, so Speakr links their account to their provider identity. Until they do, their tool calls fail with a message telling them to.

### 3. Server settings

```sh
SPEAKR_URL=http://speakr:8899
SPEAKR_MCP_AUTH=oauth
SPEAKR_MCP_PUBLIC_URL=https://mcp.example.com/speakr
SPEAKR_MCP_OIDC_DISCOVERY_URL=https://sso.example.com/realms/acme/.well-known/openid-configuration
SPEAKR_MCP_OIDC_CLIENT_ID=speakr-mcp
SPEAKR_MCP_OIDC_CLIENT_SECRET=...
SPEAKR_MCP_OAUTH_KEY=...
SPEAKR_MCP_STATE_DIR=/var/lib/speakr-mcp
```

Leave `SPEAKR_API_TOKEN` and `SPEAKR_MCP_HTTP_TOKEN` unset: the server refuses to start in `oauth` mode if either is set, so no shared credential can stand in for a person. It also refuses to start when a setting is missing, when the public URL isn't https, when `SPEAKR_MCP_OAUTH_KEY` is shorter than 32 characters, when it can't load the discovery document, or when Speakr answers with a redirect or is too old. If Speakr is unreachable it logs a warning and starts.

`SPEAKR_MCP_OAUTH_KEY` signs the tokens the server issues and encrypts its sign-in state. Generate it the same way as the bearer token above. Changing it signs everyone out; they sign in again on their next call.

The server asks the provider for `openid profile email`. Set `SPEAKR_MCP_OIDC_SCOPES` to ask for something else. Keycloak returns a refresh token without `offline_access`, so a person stays signed in until their SSO session ends.

### 4. The path prefix and the proxy

The public URL can carry a path, so several servers can share one host behind a proxy that routes on the path. Every URL the server hands out comes from `SPEAKR_MCP_PUBLIC_URL`. It ignores `X-Forwarded-*` headers.

With `SPEAKR_MCP_PUBLIC_URL=https://mcp.example.com/speakr`, the server answers at:

| Path | What |
|---|---|
| `/speakr/mcp` | The MCP endpoint |
| `/speakr/authorize`, `/speakr/token`, `/speakr/register`, `/speakr/consent`, `/speakr/auth/callback` | OAuth endpoints, plus `/speakr/revoke` when the provider supports revocation |
| `/.well-known/oauth-protected-resource/speakr/mcp` | Protected-resource metadata |
| `/.well-known/oauth-authorization-server/speakr` | Authorization-server metadata |
| `/speakr/.well-known/openid-configuration` | The same document, for clients that use OIDC discovery |
| `/health`, `/speakr/health` | Health check |

It serves nothing at the bare `/.well-known/` paths, so other services on the host can use them. Route the prefix and the two prefixed `/.well-known/` paths to the server, and pass the path through unchanged. With Caddy:

```
mcp.example.com {
	@speakr path /speakr /speakr/* /.well-known/oauth-protected-resource/speakr/* /.well-known/oauth-authorization-server/speakr
	reverse_proxy @speakr speakr-mcp:8000
}
```

The server checks the `Host` header on every request and answers anything else with 421:

- The public URL's host is always allowed, on any port, whether or not the proxy passes the port on.
- Each `SPEAKR_MCP_ALLOWED_HOSTS` entry is an exact name. An entry with a port, such as `speakr-mcp.lan:8000`, matches only that port; one without matches any port. There are no wildcards.
- `localhost`, `127.0.0.1` and `::1` are refused, except for `GET` and `HEAD` on `/health` and `<prefix>/health`, so a container health check on the loopback address still works.

Browser requests that carry an `Origin` header must come from the public URL's origin.

### 5. The state volume

Client registrations, sessions and each person's provider tokens live in `SPEAKR_MCP_STATE_DIR`, encrypted with a key derived from `SPEAKR_MCP_OAUTH_KEY`. Put it on a volume so a restart doesn't sign everyone out. If you lose the volume, everyone signs in again and nothing else is lost. The server clears expired entries every hour.

Run one instance per volume. The server isn't built for several replicas sharing state.

### Docker Compose

```yaml
services:
  speakr-mcp:
    image: ghcr.io/jjsmackay/speakr-mcp:latest
    restart: unless-stopped
    env_file: .env
    volumes:
      - speakr-mcp-state:/var/lib/speakr-mcp
    expose:
      - "8000"

volumes:
  speakr-mcp-state:
```

The image creates `/var/lib/speakr-mcp` owned by its non-root user, so a named volume there is writable.

### Connecting a client

Give the client the MCP endpoint, `https://mcp.example.com/speakr/mcp`, and no token. It finds the sign-in from the server's metadata. In claude.ai, add it as a custom connector. For Claude Code:

```sh
claude mcp add --transport http speakr https://mcp.example.com/speakr/mcp
```

## Things to know

- **One Speakr user per instance in `bearer` mode.** The server holds one Speakr token, and every call acts as that user. Everyone who can reach the instance sees that user's recordings. For several people, use sign-in mode.
- **Keep `bearer` mode private.** It has a shared bearer token, not MCP OAuth. Run it on a private network or behind a VPN, not on the open internet. If you put a TLS reverse proxy in front, add the proxy's host name to `SPEAKR_MCP_ALLOWED_HOSTS`.
- **Sign-in mode can face the internet** behind a TLS proxy. Anyone can register an MCP client, but registration alone grants nothing: a token comes only after a provider sign-in and the consent page, and Speakr still checks the person.
- **Login gates in front of Speakr.** If Speakr sits behind Cloudflare Access or a similar gate, set `SPEAKR_URL` to an address that skips it, such as Speakr's address on your network. The gate redirects API calls to its login page, and the server stops at startup with a message saying so.
- **Token scopes.** Read only is enough for the read tools. Add `process` for `speakr_inquire` and for re-processing, and `write` for updates. At startup the server logs the token's scopes, and warns when one a tool needs is missing.
