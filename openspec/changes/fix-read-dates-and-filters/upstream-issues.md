# Upstream issues (drafts)

Drafts for murtaza-nasir/speakr, for Jono to file. Checked against Speakr v0.12.0.

## 1. `/api/v1/recordings` returns timestamps without a zone

**Title:** API: `/recordings` returns `meeting_date`, `created_at` and `completed_at` without a timezone

`GET /api/v1/recordings` and `GET /api/v1/recordings/{id}` return `meeting_date`, `created_at` and `completed_at` as naive ISO strings, for example `2026-12-08T22:00:00`. The values are UTC, but nothing says so. `GET /api/v1/search` returns `meeting_date` with `Z`, and `updated_at` already ends in `Z`, so the same recording's date reads differently depending on the route.

A client that treats a naive value as local time shows an 08:00 meeting in UTC+10 as 22:00 the day before.

Suggested fix: serialise these fields with `Z`, as `_z()` in `src/services/search_v1.py` already does for `/search`. Clients that parse ISO 8601 keep working.

## 2. `/api/v1/search` has no `include_children`

**Title:** API: `include_children` option for `/search`

`GET /api/v1/recordings` takes `include_children=true` with `folder_id` to include recordings in descendant folders (#585). `GET /api/v1/search` filters on one folder id only, so a text search in a folder misses its subfolders, and a client can't make listing and searching agree.

Suggested fix: accept `include_children=true` on `/search` with the same meaning as on `/recordings`.
