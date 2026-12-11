# Design

## Context

Speakr shares a recording with a group in two ways through API v1: filing it in a group folder, or tagging it with a group tag, where that folder or tag has `auto_share_on_apply` (every member) or `share_with_group_lead` (group admins) set. Checked against v0.11.10 (production) and master c52a8359 (v0.12.0):

- `GET /folders` returns `group_name`, `auto_share_on_apply` and `share_with_group_lead` on each folder.
- `GET /tags` returns `is_group_tag` and `group_id`, and from v0.12.1 also `group_name`, `auto_share_on_apply` and `share_with_group_lead` (upstream PR 801). Earlier releases leave the settings out.
- `PUT /recordings/{id}` and `POST /recordings/{id}/tags` never say whether a share was made. Moving out of a folder or removing a tag calls `drop_stale_auto_shares`, which keeps a share that another folder or tag still justifies.
- Auto-shares are only made when internal sharing is on. `GET /capabilities` returns `features.internal_sharing` for any valid token.
- On master, a move or tag that would share needs the `share` scope and is refused with `403 insufficient_scope` before anything changes. v0.11.10 checks this for tags only, not for a folder move.

## Goals / Non-Goals

Goals: an agent can see which folders and tags share before it files a meeting, and the update result says what sharing the call caused.

Non-goals: sharing with a person, listing who can see a recording, changing a folder's or tag's settings, public links. v1 has no routes for the first two, and the others are admin work outside a meeting assistant's job.

## Decisions

**One `auto_share` field on `Folder` and `Tag`.** Values `"group"` (auto_share_on_apply; members include admins) or `"group admins"` (share_with_group_lead alone), absent otherwise. Two booleans would make every agent work out the same thing. The group's name is already in `group`; `Tag` gains `group` too, from `group_name` when Speakr sends it.

**`UpdateResult.sharing` is a list of plain sentences.** For example "Shared with Field team (all members) through folder Site visits" and "Auto-share with Field team through folder Site visits dropped, unless another folder or tag of that group still shares it". Agents relay these to people as they are; a structured form would need a sentence built from it anyway. Empty when nothing shares.

**Infer from settings, don't diff shares.** v1 can't list a recording's shares, so the tool reads the target folder, the previous folder and the added and removed tags' settings before the change. The sentence says what Speakr does for those settings. A share that already existed is reported again, which is still true afterwards.

**Fresh folder and tag lists when sharing is in play.** Names resolve from the per-person cache. When the call moves a folder or changes tags, the settings are read fresh once, so a setting changed in the last few minutes isn't misreported. One extra GET on those calls only.

**Settings unknown means "may share".** Detect by the keys Speakr sends, never by its version string (Speakr's own guidance for `/capabilities`). When a group folder's or group tag's entry has no `auto_share_on_apply` key, as on Speakr before v0.11.0 for folders and before v0.12.1 for tags, the sentence says the tag may share the recording with its group. This turns into a definite statement on its own once Speakr's tag list carries the fields; no change needed here.

**Check `/capabilities` once per person, only when needed.** Read through the same per-person cache as tags and folders, and only when a sharing source is involved. When `internal_sharing` is false, `sharing` holds one sentence saying no share was made because sharing is off. A failed or missing `/capabilities` read (the route arrived in v0.11.0) means assume on: claiming a share that didn't happen is safer than hiding one that did.

**Share-scope refusals get their own fix.** In `errors.py`, a `403 insufficient_scope` whose `required_scopes` is `["share"]` explains that the folder or tag would share the recording, that `share` is needed for that, and that a folder or tag that doesn't share needs no extra scope. Other scope refusals keep the current text.

## Risks / Trade-offs

- **Settings change between read and write.** A folder's setting could change in the second between the fresh read and the move. Rare, and the result is a wrong sentence, not a wrong share. Accepted.
- **v0.11.10 moves into a sharing folder without the `share` scope.** The result still reports the share, which is the point: the agent learns about it even where Speakr didn't ask.
- **Recipient-side moves.** A person who can edit a recording shared with them can file it in their group folder. Speakr applies the same rules, so the same report holds.
- **Budget.** Two optional fields and a few description lines. Expect roughly 150 to 250 tokens; `max_tokens` rises in this change with that reason.

## Migration

None. New fields are optional and absent when they don't apply. No new scopes and no new tools.
