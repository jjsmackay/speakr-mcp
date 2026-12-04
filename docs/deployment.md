# Deployment

There are two ways to run the server.

- **stdio** (the default): your MCP client starts the server as a child process. One user, nothing to host. Use this unless you have a reason not to. Setup is in the [README](../README.md#quick-start).
- **Streamable HTTP**: one long-running instance that clients connect to over the network. Use it to run the server next to Speakr, or to give a client that can't start local processes access to it.

## HTTP mode

HTTP mode is stateless Streamable HTTP at `/mcp`. It answers in JSON, and needs no sticky sessions. The legacy HTTP+SSE transport is not served.

It refuses to start without both of these:

- `SPEAKR_MCP_HTTP_TOKEN`: a random string of at least 32 characters. Clients send it as `Authorization: Bearer <token>`. A token in the query string is never accepted.
- `SPEAKR_MCP_ALLOWED_HOSTS`: the `Host` header values clients will use, comma-separated, with the port when clients use one, for example `speakr-mcp.lan:8000`. Requests with any other `Host` are refused. This blocks DNS-rebinding attacks from a browser.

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

Images built by CI are published to `ghcr.io/jjsmackay/speakr-mcp`.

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

## Things to know

- **One Speakr user per instance.** The server holds one Speakr token, and every call acts as that user. Everyone who can reach an instance sees that user's recordings. For several people, run one instance each. Per-user sign-in through Speakr's token exchange is planned, not built.
- **Keep it private.** HTTP mode doesn't implement MCP OAuth. Run it on a private network or behind a VPN, not on the open internet. If you put a TLS reverse proxy in front, add the proxy's host name to `SPEAKR_MCP_ALLOWED_HOSTS`.
- **Login gates in front of Speakr.** If Speakr sits behind Cloudflare Access or a similar gate, set `SPEAKR_URL` to an address that bypasses it, such as Speakr's address on your network. The gate redirects API calls to its login page, and the server stops at startup with a message saying so.
- **Token scopes.** Read only is enough for the read tools. Add `process` for `speakr_inquire` and for re-processing, and `write` for updates. At startup the server logs the token's scopes, and warns when one a tool needs is missing.
