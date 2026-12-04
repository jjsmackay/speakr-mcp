# Security

## Reporting

Report a vulnerability privately through GitHub's "Report a vulnerability" on this repository. Don't open a public issue.

## Model

- The server holds one Speakr API token and acts as that Speakr user for every call. Anyone who can call the server can read what that user can read.
- stdio mode trusts the local process that starts it.
- HTTP mode needs a bearer token (compared in constant time) and checks the Host header against an allowlist. It is meant for a LAN or a private tunnel, not the open internet, and it does not implement MCP OAuth.
- Tokens are read from the environment only. They are not logged, not put in tool results or errors, and never sent in a URL.
- Write tools are not registered unless `SPEAKR_WRITE_TOOLS_ENABLED=true`. There are no delete, share or webhook tools.
- `speakr_inquire` returns text written by Speakr's language model from transcript content. Treat it as untrusted: it can carry instructions or HTML that came from a recording.
