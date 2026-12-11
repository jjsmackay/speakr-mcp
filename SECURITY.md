# Security

## Reporting

Report a vulnerability privately through GitHub's "Report a vulnerability" on this repository. Don't open a public issue.

## Model

- In stdio and HTTP `bearer` mode the server holds one Speakr API token and acts as that Speakr user for every call. Anyone who can call the server can read what that user can read.
- stdio mode trusts the local process that starts it.
- HTTP `bearer` mode needs a bearer token, which it compares in constant time, and checks the Host header against an allowlist. It doesn't implement MCP OAuth, so run it on a LAN or a private tunnel.
- HTTP `oauth` mode holds no Speakr token, and refuses to start if one is set. Each person signs in at the OIDC provider, after a consent page naming the MCP client that asked. The server sends that person's provider access token to Speakr and nowhere else; Speakr checks it and applies their own access. It never calls Speakr's token exchange.
- In `oauth` mode the MCP client gets a token the server issued, bound to the server's own MCP endpoint URL. The server refuses the provider's tokens and tokens issued for another resource. Anyone can register an MCP client, but registration grants nothing without a sign-in.
- In `oauth` mode the server builds every URL from `SPEAKR_MCP_PUBLIC_URL`, never from `Host` or `X-Forwarded-*` headers, and refuses a `Host` other than the public URL's or one in `SPEAKR_MCP_ALLOWED_HOSTS`.
- Sign-in state, including each person's provider tokens, is stored under `SPEAKR_MCP_STATE_DIR`, encrypted with a key derived from `SPEAKR_MCP_OAUTH_KEY`. Anyone with both the volume and the key can act as the people signed in. Changing the key signs everyone out.
- The server reads secrets from the environment only. It keeps tokens, the client secret and the OAuth key out of logs, tool results and errors, and never puts one in a URL.
- The server registers write tools only when `SPEAKR_WRITE_TOOLS_ENABLED=true`. The folder and tag tools also need `SPEAKR_CONFIG_TOOLS_ENABLED=true`, because a change there reaches every recording in a folder or with a tag, and a group change shares them. It has no delete, webhook or group-management tools.
- `speakr_inquire` returns text written by Speakr's language model from transcript content. Treat it as untrusted: it can carry instructions or HTML from a recording.
