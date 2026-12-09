# Upstream issues

Handed to the speakr session on 2026-12-09. Drafts live in `~/.claude/monkey/murtaza-nasir__speakr/issues-2026-12-09.md`; none filed yet.

- Dates without a zone on `/recordings`: Speakr keeps naive UTC on purpose for compatibility. The draft asks only that the API reference say these values are UTC. This change treats naive values as UTC and does not depend on it.
- `include_children` on `/search`: feature request. When it lands, the subfolder note on text search can go.
