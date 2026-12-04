# Security

## Reporting

Report a vulnerability privately through GitHub's "Report a vulnerability" on this repository. Don't open a public issue.

## Model

- The server holds one Speakr API token and acts as that Speakr user for every call. Anyone who can call the server can read what that user can read.
- stdio mode trusts the local process that starts it.
- HTTP mode needs a bearer token, which it compares in constant time, and checks the Host header against an allowlist. It doesn't implement MCP OAuth, so run it on a LAN or a private tunnel.
- The server reads tokens from the environment only. It keeps them out of logs, tool results and errors, and never puts one in a URL.
- The server registers write tools only when `SPEAKR_WRITE_TOOLS_ENABLED=true`. It has no delete, share or webhook tools.
- `speakr_inquire` returns text written by Speakr's language model from transcript content. Treat it as untrusted: it can carry instructions or HTML from a recording.
