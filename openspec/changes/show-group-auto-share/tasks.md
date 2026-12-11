## 1. Read side

- [ ] 1.1 `models.py`: add `auto_share: Literal["group", "group admins"] | None` with a description to `Folder` and `Tag`, and `group: str | None` to `Tag`
- [ ] 1.2 `tools_read.py`: a shared helper maps a folder or tag dict to `auto_share` (`None` for personal ones and when the keys are missing); fill it in `speakr_folders_list` and `speakr_tags_list`, and `Tag.group` from `group_name`
- [ ] 1.3 Update the two list tools' descriptions: a group folder or tag with `auto_share` shares every recording filed or tagged with it
- [ ] 1.4 Tests in `tests/test_read_tools.py`: group folder sharing with all members, admins only, none; personal folder; tag list without the fields leaves `auto_share` out

## 2. Write side

- [ ] 2.1 `client.py`: `capabilities()` reads `GET /capabilities` through the per-person cache; returns `{}` on failure
- [ ] 2.2 `tools_write.py`: before changing anything, when `folder` or tags are passed, read folders and tags fresh and work out the sharing sentences for the target folder, the previous folder (from the current recording), added tags and removed tags, using the helper from 1.2
- [ ] 2.3 Add "unless another folder or tag of that group still shares it" to a dropped-share sentence; "may share" for a group tag whose settings are unknown
- [ ] 2.4 When any sentence applies and `capabilities()` says `internal_sharing` is false, replace them with one sentence saying no share was made because sharing is off
- [ ] 2.5 `models.py`: `UpdateResult.sharing: list[str]` with a description; fill it; add a short sharing clause to the summary text when non-empty
- [ ] 2.6 `speakr_recording_update` description: to share with a group, file the recording in a folder or add a tag whose `auto_share` is set (see the list tools); check `auto_share` before filing a meeting that shouldn't be shared
- [ ] 2.7 `errors.py`: a `403 insufficient_scope` with `required_scopes == ["share"]` gets the share-specific message from the spec; tests in `tests/test_errors.py`
- [ ] 2.8 Tests in `tests/test_write_tools.py`: into a sharing folder; into a personal folder (empty `sharing`); out of a sharing folder (dropped sentence); group tag and group folder with unknown settings ("may share"); `/capabilities` 404; sharing off; `/capabilities` failing (assume on); a 403 share refusal changes nothing

## 3. Budget, docs, checks

- [ ] 3.1 Measure the tool list and raise `tool_budget.json` `max_tokens` with the reason in the commit
- [ ] 3.2 `docs/tools.md`: `auto_share` on the two list tools, `sharing` on the update result, how to share with a group; `README.md` scope row wording if it changes
- [ ] 3.3 `CHANGELOG.md` Unreleased entry
- [ ] 3.4 `tests/test_live.py`: folder list entries carry either no `auto_share` or one of the two values (read-only)
- [ ] 3.5 `uv run pytest`, `uv run ruff check . && uv run ruff format --check . && uv run mypy`, `openspec validate --all`
