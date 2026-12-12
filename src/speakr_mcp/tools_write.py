"""Write tools. Registered only when SPEAKR_WRITE_TOOLS_ENABLED=true."""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Any, Literal

from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from fastmcp.tools import ToolResult
from mcp.types import ToolAnnotations
from pydantic import Field

from speakr_mcp.client import SHARING_FIELDS, SpeakrClient
from speakr_mcp.models import AssignResult, FolderUpdateResult, ProcessResult, TagUpdateResult, UpdateResult
from speakr_mcp.output import MAX_PROMPT_CHARS, clip, folder_settings, result, schema

RECORDING_WRITE_TOOLS = frozenset({"speakr_recording_update", "speakr_recording_process", "speakr_speakers_assign"})
# Registered only with SPEAKR_CONFIG_TOOLS_ENABLED as well: they change every recording in a folder or with a tag.
CONFIG_TOOLS = frozenset({"speakr_folder_update", "speakr_tag_update"})
WRITE_TOOLS = RECORDING_WRITE_TOOLS | CONFIG_TOOLS

# Speakr's field names, as the agent passes them.
FIELD_NAMES = {"folder_id": "folder", "is_inbox": "inbox", "is_highlighted": "starred", "is_archived": "archived"}

# Overwrites the text fields it is given; the same call twice leaves the same state.
UPDATE = ToolAnnotations(read_only_hint=False, destructive_hint=True, idempotent_hint=True, open_world_hint=False)
# Overwrites speaker names and trains voice profiles; the same map twice leaves the same names.
ASSIGN = ToolAnnotations(read_only_hint=False, destructive_hint=True, idempotent_hint=True, open_world_hint=False)
# Replaces the transcript or summary with a new model run; each call queues a new job.
PROCESS = ToolAnnotations(read_only_hint=False, destructive_hint=True, idempotent_hint=False, open_world_hint=False)


# Overwrites the settings it is given and can share or unshare recordings; the same call twice leaves the same state.
CONFIG = ToolAnnotations(read_only_hint=False, destructive_hint=True, idempotent_hint=True, open_world_hint=False)

FOLDER_FIELD_NAMES = {
    "name": "name",
    "parent_id": "parent",
    "group_id": "group",
    "auto_share_on_apply": "auto_share",
    "custom_prompt": "summary_prompt",
    "default_hotwords": "hotwords",
    "default_initial_prompt": "initial_prompt",
    "default_language": "language",
    "default_min_speakers": "min_speakers",
    "default_max_speakers": "max_speakers",
}
TAG_FIELD_NAMES = {
    "group_id": "group",
    "auto_share_on_apply": "auto_share",
    "custom_prompt": "summary_prompt",
}

TAG_PRECEDENCE = "Hotwords set on a tag in the web UI beat the folder's, and this server cannot read them."


def _meeting_date(value: str) -> str:
    """A bare date, a date-time with a zone, or "" to clear. Speakr reads a date-time without a zone as UTC."""
    text = value.strip()
    if not text:
        return ""
    try:
        date.fromisoformat(text)
        return text
    except ValueError:
        pass
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise ToolError(
            f"meeting_date {value!r} is not a date. Pass a date such as 2026-12-09, a date-time with an offset "
            'such as 2026-12-09T08:00:00+10:00, or "" to clear it.'
        ) from None
    if parsed.tzinfo is None:
        raise ToolError(
            f"meeting_date {value!r} has no offset, and Speakr would read it as UTC. Add the offset, such as "
            "2026-12-09T08:00:00+10:00, or pass a date such as 2026-12-09."
        )
    return text


def _speaker_values(speakers: list[dict[str, Any]]) -> dict[str, str]:
    """Each label and each name a recording shows, folded, to the speaker value its segments carry."""
    values: dict[str, str] = {}
    for s in speakers:
        label = str(s.get("label") or "")
        current = str(s.get("identified_name") or label)
        for key in (label, current):
            if key:
                values.setdefault(key.casefold(), current)
    return values


def _speaker_listing(speakers: list[dict[str, Any]]) -> str:
    return ", ".join(f"{s.get('label')} ({s.get('identified_name') or 'unnamed'})" for s in speakers)


def register_write_tools(mcp: FastMCP, client: SpeakrClient) -> None:
    @mcp.tool(annotations=UPDATE, output_schema=schema(UpdateResult))
    async def speakr_recording_update(
        recording_id: Annotated[int, Field(ge=1, description="From speakr_recordings_search")],
        title: Annotated[str | None, Field(max_length=200, description="New title")] = None,
        participants: Annotated[
            str | None, Field(max_length=500, description='New participants list, for example "Alice, Bob"')
        ] = None,
        notes: Annotated[
            str | None,
            Field(max_length=200_000, description="Replaces all of your notes. Pass an empty string to clear them."),
        ] = None,
        summary: Annotated[
            str | None,
            Field(max_length=200_000, description="Replaces the whole summary. Pass an empty string to clear it."),
        ] = None,
        meeting_date: Annotated[
            str | None,
            Field(
                max_length=40,
                description='2026-12-09, or a date-time with an offset such as 2026-12-09T08:00:00+10:00; "" clears it',
            ),
        ] = None,
        folder: Annotated[
            str | None,
            Field(
                max_length=200,
                description='Folder name to move it into, as speakr_folders_list shows it; "" takes it out',
            ),
        ] = None,
        inbox: Annotated[bool | None, Field(description="false marks it read")] = None,
        starred: Annotated[bool | None, Field(description="Star or unstar it")] = None,
        archived: Annotated[bool | None, Field(description="Archive or unarchive it; nothing is deleted")] = None,
        add_tags: Annotated[
            list[str] | None, Field(description="Tag names to add, as speakr_tags_list shows them")
        ] = None,
        remove_tags: Annotated[list[str] | None, Field(description="Tag names to take off")] = None,
        create_missing_tags: Annotated[
            bool, Field(description="Create add_tags names no tag has yet, as your own tags")
        ] = False,
    ) -> ToolResult:
        """Change a Speakr recording: title, participants, notes, summary, meeting date, folder, the inbox,
        starred and archived flags, and tags.

        Only the fields you pass change. notes and summary replace the whole text, so to add to them, read
        the current text with speakr_recording_get first and pass the combined text. Tags not named in
        add_tags or remove_tags are left alone. A group folder or group tag can share the recording with
        its group. On a recording shared with you, the flags change only your view.
        """
        body: dict[str, Any] = {
            k: v
            for k, v in {"title": title, "participants": participants, "notes": notes, "summary": summary}.items()
            if v is not None
        }
        if meeting_date is not None:
            body["meeting_date"] = _meeting_date(meeting_date)
        for key, value in (("is_inbox", inbox), ("is_highlighted", starred), ("is_archived", archived)):
            if value is not None:
                body[key] = value
        add_tags = [t for t in add_tags or [] if t.strip()]
        remove_tags = [t for t in remove_tags or [] if t.strip()]
        if not body and folder is None and not add_tags and not remove_tags:
            raise ToolError(
                "Nothing to change. Pass at least one of title, participants, notes, summary, meeting_date, folder, "
                'inbox, starred, archived, add_tags or remove_tags, for example {"recording_id": 412, "archived": true}.'
            )
        overlap = {t.casefold() for t in add_tags} & {t.casefold() for t in remove_tags}
        if overlap:
            raise ToolError(f"These tags are in both add_tags and remove_tags: {', '.join(sorted(overlap))}.")

        # Check every name before changing anything, so a bad name changes nothing.
        if folder is not None:
            body["folder_id"] = (await client.resolve_folders([folder]))[0] if folder.strip() else None
        missing = await client.missing_tags(add_tags) if create_missing_tags and add_tags else []
        new = {m.casefold() for m in missing}
        existing = [t for t in add_tags if t.strip().casefold() not in new]
        add_ids = await client.resolve_tags(existing) if existing else []
        remove_ids = await client.resolve_tags(remove_tags) if remove_tags else []
        current = await client.get_recording(recording_id)
        on_recording = {int(t["id"]) for t in current.get("tags") or []}

        if missing:
            for name in missing:
                await client.create_tag(name)
            client.forget("tags")
            add_ids = await client.resolve_tags(add_tags)

        changed: list[str] = []
        if body:
            await client.update_recording(recording_id, body)
            changed.extend(sorted(FIELD_NAMES.get(k, k) for k in body))
        to_add = [i for i in add_ids if i not in on_recording]
        if to_add:
            await client.add_tags(recording_id, to_add)
            changed.extend(f"+tag:{n}" for n, i in zip(add_tags, add_ids, strict=True) if i in to_add)
        for name, tag_id in zip(remove_tags, remove_ids, strict=True):
            if tag_id in on_recording:
                await client.remove_tag(recording_id, tag_id)
                changed.append(f"-tag:{name}")

        after = await client.get_recording(recording_id)
        out = UpdateResult(
            recording_id=recording_id,
            title=after.get("title"),
            tags=[str(t.get("name")) for t in after.get("tags") or []],
            changed=changed,
            created_tags=missing,
        )
        return result(out, f"Changed {', '.join(changed)}" if changed else "Already as requested; nothing changed")

    @mcp.tool(annotations=PROCESS, output_schema=schema(ProcessResult))
    async def speakr_recording_process(
        recording_id: Annotated[int, Field(ge=1, description="From speakr_recordings_search")],
        action: Annotated[
            Literal["transcribe", "summarize"],
            Field(
                description="transcribe: run transcription again (replaces the transcript, then the summary). summarize: write the summary again."
            ),
        ],
        language: Annotated[
            str | None,
            Field(
                max_length=10, description="transcribe only: ISO 639-1 code such as en; empty string for auto-detect"
            ),
        ] = None,
        min_speakers: Annotated[int | None, Field(ge=1, le=50, description="transcribe only")] = None,
        max_speakers: Annotated[int | None, Field(ge=1, le=50, description="transcribe only")] = None,
        hotwords: Annotated[
            str | None,
            Field(
                max_length=2_000,
                description="transcribe only: comma-separated words to listen for, in place of the tag, folder, "
                "account and instance hotwords",
            ),
        ] = None,
        initial_prompt: Annotated[
            str | None,
            Field(max_length=2_000, description="transcribe only: context for this run, in place of the usual one"),
        ] = None,
        transcription_model: Annotated[
            str | None,
            Field(
                max_length=200,
                description="transcribe only: a model value from speakr_settings_get; Speakr uses its default if unknown",
            ),
        ] = None,
        custom_prompt: Annotated[
            str | None, Field(max_length=20_000, description="summarize only: prompt for this run")
        ] = None,
        prompt_mode: Annotated[
            Literal["replace", "append"] | None,
            Field(description="summarize only: replace the recording's usual prompt, or append to it"),
        ] = None,
        additional_instructions: Annotated[
            str | None,
            Field(max_length=20_000, description="summarize only: context for this run, such as who the client is"),
        ] = None,
    ) -> ToolResult:
        """Queue a Speakr recording to be transcribed or summarised again.

        Re-transcribing replaces the transcript and then the summary, and speaker names may need assigning
        again. Re-summarising replaces the summary. The job runs in the background: check progress with
        speakr_recording_get.
        """
        transcribe_args = {
            "language": language,
            "min_speakers": min_speakers,
            "max_speakers": max_speakers,
            "hotwords": hotwords,
            "initial_prompt": initial_prompt,
            "transcription_model": transcription_model,
        }
        summarize_args = {
            "custom_prompt": custom_prompt,
            "prompt_mode": prompt_mode,
            "additional_instructions": additional_instructions,
        }
        own, other = (transcribe_args, summarize_args) if action == "transcribe" else (summarize_args, transcribe_args)
        stray = [k for k, v in other.items() if v is not None]
        if stray:
            owner = "summarize" if action == "transcribe" else "transcribe"
            raise ToolError(f"{', '.join(stray)} apply only to action '{owner}', not '{action}'. Leave them out.")
        if min_speakers and max_speakers and min_speakers > max_speakers:
            raise ToolError("min_speakers must not be more than max_speakers.")
        if prompt_mode == "append" and not custom_prompt:
            raise ToolError("prompt_mode 'append' needs a custom_prompt to append.")
        body = {k: v for k, v in own.items() if v is not None}
        data = await client.process(recording_id, action, body)
        out = ProcessResult(
            recording_id=recording_id, action=action, status=data.get("status"), message=data.get("message")
        )
        return result(out, f"{action} queued for recording {recording_id}")

    @mcp.tool(annotations=ASSIGN, output_schema=schema(AssignResult))
    async def speakr_speakers_assign(
        recording_id: Annotated[int, Field(ge=1, description="From speakr_recordings_search")],
        names: Annotated[
            dict[str, Annotated[str, Field(min_length=1, max_length=200)]],
            Field(
                min_length=1,
                max_length=50,
                description='Speaker to name, for example {"SPEAKER_00": "Avery Quinn"}. A key is a diarisation '
                "label or a name the recording already shows, as speakr_recording_get detailed lists them.",
            ),
        ],
    ) -> ToolResult:
        """Name the people speaking in one Speakr recording, or correct a name already given.

        Speakers left out of names stay as they are. Naming someone also trains Speakr's voice matching,
        which later recordings are matched against, so name only people you are sure of. Correcting a name
        fixes this recording only; the old name stays as a saved speaker in Speakr. This does not rewrite
        the summary: use speakr_recording_process with action summarize for that.
        """
        blank = [k for k, name in names.items() if not name.strip()]
        if blank:
            raise ToolError(f"Give a name for {', '.join(map(repr, blank))}.")
        speakers = (await client.recording_speakers(recording_id)).get("speakers") or []
        if not speakers:
            raise ToolError(
                f"Recording {recording_id} has no speakers yet. If it is still being transcribed, wait until "
                "speakr_recording_get shows it finished, then try again."
            )
        values = _speaker_values(speakers)
        unknown = [k for k in names if k.strip().casefold() not in values]
        if unknown:
            raise ToolError(
                f"No speaker {', '.join(map(repr, unknown))} on recording {recording_id}. Nothing was changed. "
                f"Its speakers (label and current name): {_speaker_listing(speakers)}."
            )
        speaker_map: dict[str, str] = {}
        for key, name in names.items():
            current = values[key.strip().casefold()]
            if speaker_map.get(current, name.strip()) != name.strip():
                raise ToolError(f"Two keys name the same speaker ({current}) differently. Pass it once.")
            speaker_map[current] = name.strip()
        data = await client.assign_speakers(recording_id, speaker_map)
        rec = data.get("recording") or {}
        out = AssignResult(
            recording_id=recording_id,
            participants=rec.get("participants"),
            assigned={key: name.strip() for key, name in names.items()},
        )
        return result(out, f"Named {len(names)} speaker(s) on recording {recording_id}")


def _same(current: Any, value: Any) -> bool:
    """Is a stored value what the caller asked for? Empty text and null are the same."""
    if isinstance(value, bool):
        return bool(current) == value
    if isinstance(value, str):
        return str(current or "").strip() == value.strip()
    return bool(current == value)


def _matches(items: list[dict[str, Any]], name: str) -> list[dict[str, Any]]:
    return [i for i in items if str(i.get("name", "")).strip().casefold() == name.strip().casefold()]


def _ambiguous(kind: str, name: str, found: list[dict[str, Any]]) -> ToolError:
    ids = ", ".join(str(i.get("id")) for i in found)
    return ToolError(
        f"The {kind} name {name!r} is ambiguous: more than one {kind} has it (ids {ids}), for example a personal "
        "and a group one. Nothing was changed. Rename one in Speakr to tell them apart."
    )


def _shared_with(item: dict[str, Any], group: str | None) -> str | None:
    """Who a folder or tag shares its recordings with, or None when it shares them with no one."""
    if not item.get("group_id"):
        return None
    name = group or "the group"
    if item.get("auto_share_on_apply"):
        return f"every member of {name}"
    if item.get("share_with_group_lead"):
        return f"the admins of {name}"
    return None


def _sharing_note(
    kind: str, count: int | None, after: dict[str, Any], group: str | None, before: dict[str, Any] | None = None
) -> str | None:
    """What sharing the `count` recordings in a folder or with a tag have after a sharing change.

    `before` is the item as it was, when known. A tag's share flags aren't in Speakr's tag list, so for a tag
    only the state after the change is described.
    """
    if count is None:
        return None
    plural = "recording" if count == 1 else "recordings"
    where = "in the folder" if kind == "folder" else "with the tag"
    now = _shared_with(after, group)
    if now:
        return f"The {count} {plural} {where} are now shared with {now}."
    if before is not None and not _shared_with(before, None):
        return None
    return f"This {kind} no longer shares its {count} {plural} with anyone; shares made by hand or by another group folder or tag stay."


def _share_flags_need_group(flags: tuple[bool | None, bool | None], group_id: Any) -> None:
    if any(flags) and group_id is None:
        raise ToolError(
            "auto_share and share_with_group_lead apply to group items only. Pass a group, or leave them out."
        )


def register_config_tools(mcp: FastMCP, client: SpeakrClient) -> None:
    """Folder and tag settings. Registered only with both the write and the config flags."""

    @mcp.tool(annotations=CONFIG, output_schema=schema(FolderUpdateResult))
    async def speakr_folder_update(
        folder: Annotated[
            str, Field(min_length=1, max_length=200, description="Folder name, as speakr_folders_list shows it")
        ],
        create: Annotated[bool, Field(description="Create the folder if no folder has this name")] = False,
        new_name: Annotated[str | None, Field(max_length=200, description="Rename the folder")] = None,
        parent: Annotated[
            str | None, Field(max_length=200, description='Parent folder name; "" makes it top level')
        ] = None,
        group: Annotated[
            str | None, Field(max_length=200, description='Group name, from speakr_settings_get; "" makes it personal')
        ] = None,
        auto_share: Annotated[bool | None, Field(description="Group folders: share recordings with the group")] = None,
        share_with_group_lead: Annotated[
            bool | None, Field(description="Group folders: share with group admins")
        ] = None,
        summary_prompt: Annotated[
            str | None, Field(max_length=20_000, description='Summary prompt for recordings here; "" clears it')
        ] = None,
        hotwords: Annotated[
            str | None, Field(max_length=2_000, description='Comma-separated words to listen for; "" clears them')
        ] = None,
        initial_prompt: Annotated[
            str | None, Field(max_length=2_000, description='Transcription context prompt; "" clears it')
        ] = None,
        language: Annotated[
            str | None, Field(max_length=10, description='ISO 639-1 code such as en; "" clears it')
        ] = None,
        min_speakers: Annotated[int | None, Field(ge=1, le=50, description="Fewest speakers")] = None,
        max_speakers: Annotated[int | None, Field(ge=1, le=50, description="Most speakers")] = None,
    ) -> ToolResult:
        """Create or change a Speakr folder by name. Only the fields you pass change; "" clears a text field.

        Settings apply to every recording in the folder at its next transcription or summary. Changing group,
        auto_share or share_with_group_lead shares or unshares every recording in the folder at once, and needs
        the share scope and group admin rights.
        """
        name = folder.strip()
        wanted: dict[str, Any] = {
            "name": new_name.strip() if new_name is not None else None,
            "auto_share_on_apply": auto_share,
            "share_with_group_lead": share_with_group_lead,
            "custom_prompt": summary_prompt,
            "default_hotwords": hotwords,
            "default_initial_prompt": initial_prompt,
            "default_language": language,
            "default_min_speakers": min_speakers,
            "default_max_speakers": max_speakers,
        }
        wanted = {k: v for k, v in wanted.items() if v is not None}
        if min_speakers and max_speakers and min_speakers > max_speakers:
            raise ToolError("min_speakers must not be more than max_speakers.")

        folders = await client.folders(fresh=True)
        found = _matches(folders, name)
        if len(found) > 1:
            raise _ambiguous("folder", name, found)
        existing = found[0] if found else None
        if existing is None and not create:
            if not folders:
                raise ToolError(f"There are no folders yet. Pass create: true to make {name!r}.")
            try:
                await client.resolve_folders([name])  # unknown name: fails with the closest names
            except ToolError as err:
                raise ToolError(f"{err} To make a new folder {name!r}, pass create: true.") from None
            raise ToolError(f"No folder named {name!r}. Pass create: true to make it.")  # pragma: no cover
        if existing is None and new_name is not None:
            raise ToolError("new_name renames a folder that exists. To create one, pass the name as folder.")
        if existing is not None and not wanted and parent is None and group is None:
            raise ToolError(
                "Nothing to change. Pass at least one of new_name, parent, group, auto_share, share_with_group_lead, "
                "summary_prompt, hotwords, initial_prompt, language, min_speakers or max_speakers."
            )

        # Check every name before changing anything.
        if parent is not None:
            parent_id = (await client.resolve_folders([parent]))[0] if parent.strip() else None
            if existing is not None and parent_id == existing.get("id"):
                raise ToolError("A folder cannot be its own parent.")
            wanted["parent_id"] = parent_id
        if group is not None:
            group_id = await client.resolve_admin_group(group) if group.strip() else None
            if existing is not None and group_id != existing.get("group_id"):
                if any(f.get("parent_id") == existing.get("id") for f in folders):
                    raise ToolError(
                        f"Folder {name!r} has subfolders, so it cannot change group. "
                        "Move the subfolders out first, or make a new folder in the group."
                    )
            wanted["group_id"] = group_id
        effective_group = wanted["group_id"] if "group_id" in wanted else (existing or {}).get("group_id")
        _share_flags_need_group((auto_share, share_with_group_lead), effective_group)

        created = existing is None
        if existing is not None:
            diff = {k: v for k, v in wanted.items() if not _same(existing.get(k), v)}
            if not diff:
                after = existing
                changed: dict[str, Any] = {}
            else:
                data = await client.update_folder(int(existing["id"]), diff)
                changed = diff
                folder_id = int(existing["id"])
        else:
            data = await client.create_folder(name, wanted)
            changed = wanted
            folder_id = int(data["id"])
        if changed:
            reread = [f for f in await client.folders(fresh=True) if f.get("id") == folder_id]
            after = reread[0] if reread else data
            for key in ("default_hotwords", "default_initial_prompt"):
                if key in changed and not _same(after.get(key), changed[key]):
                    raise ToolError(
                        f"Speakr saved the folder but not {key.removeprefix('default_').replace('_', ' ')}. "
                        "This Speakr is older than the folder hotword fields; upgrade it. Other fields were changed."
                    )

        names = {f.get("id"): f.get("name") for f in await client.folders()}
        notes: list[str] = []
        if not changed:
            notes.append("Already as requested; nothing changed.")
        cleared = [
            label
            for key, label in (("default_hotwords", "hotwords"), ("default_initial_prompt", "initial prompt"))
            if changed.get(key) == ""
        ]
        if cleared:
            notes.append(
                f"The {' and '.join(cleared)} are cleared here, so account and instance defaults now apply to "
                "recordings in this folder."
            )
        if "default_hotwords" in changed or "default_initial_prompt" in changed:
            notes.append(TAG_PRECEDENCE)
        sharing = bool(SHARING_FIELDS & set(changed))
        count = after.get("recording_count") if sharing else None
        note = _sharing_note("folder", count, after, after.get("group_name"), existing)
        if note:
            notes.append(note)
        out = FolderUpdateResult(
            folder=str(after.get("name") or name),
            created=created,
            changed=[FOLDER_FIELD_NAMES.get(k, k) for k in changed],
            parent=names.get(after.get("parent_id")),
            group=after.get("group_name"),
            recordings=count,
            **folder_settings(after),
            note=" ".join(notes) or None,
        )
        verb = "Created" if created else "Changed" if changed else "No change to"
        return result(out, f"{verb} folder {out.folder}" + (f": {', '.join(out.changed)}" if out.changed else ""))

    @mcp.tool(annotations=CONFIG, output_schema=schema(TagUpdateResult))
    async def speakr_tag_update(
        tag: Annotated[str, Field(min_length=1, max_length=200, description="Tag name, as speakr_tags_list shows it")],
        create: Annotated[bool, Field(description="Create the tag if no tag has this name")] = False,
        new_name: Annotated[str | None, Field(max_length=200, description="Rename the tag")] = None,
        group: Annotated[
            str | None, Field(max_length=200, description='Group name, from speakr_settings_get; "" makes it personal')
        ] = None,
        auto_share: Annotated[
            bool | None, Field(description="Group tags: share tagged recordings with the group")
        ] = None,
        share_with_group_lead: Annotated[bool | None, Field(description="Group tags: share with group admins")] = None,
        summary_prompt: Annotated[
            str | None, Field(max_length=20_000, description='Summary prompt for recordings with the tag; "" clears it')
        ] = None,
    ) -> ToolResult:
        """Create or change a Speakr tag by name. Only the fields you pass change; "" clears the summary prompt.

        Changing group, auto_share or share_with_group_lead shares or unshares every recording with the tag at
        once, and needs the share scope and group admin rights. Tag hotwords can't be set here.
        """
        name = tag.strip()
        wanted: dict[str, Any] = {
            "name": new_name.strip() if new_name is not None else None,
            "auto_share_on_apply": auto_share,
            "share_with_group_lead": share_with_group_lead,
            "custom_prompt": summary_prompt,
        }
        wanted = {k: v for k, v in wanted.items() if v is not None}

        tags = await client.tags(fresh=True)
        found = _matches(tags, name)
        if len(found) > 1:
            raise _ambiguous("tag", name, found)
        existing = found[0] if found else None
        if existing is None and not create:
            await client.resolve_tags([name])  # unknown name: fails with the closest names
            raise ToolError(f"No tag named {name!r}. Pass create: true to make it.")  # pragma: no cover
        if existing is None and new_name is not None:
            raise ToolError("new_name renames a tag that exists. To create one, pass the name as tag.")
        if existing is not None and not wanted and group is None:
            raise ToolError(
                "Nothing to change. Pass at least one of new_name, group, auto_share, share_with_group_lead "
                "or summary_prompt."
            )
        if group is not None:
            wanted["group_id"] = await client.resolve_admin_group(group) if group.strip() else None
        effective_group = wanted["group_id"] if "group_id" in wanted else (existing or {}).get("group_id")
        _share_flags_need_group((auto_share, share_with_group_lead), effective_group)

        flags: dict[str, Any] = {
            k: wanted.pop(k) for k in ("auto_share_on_apply", "share_with_group_lead") if k in wanted
        }
        created = existing is None
        if existing is not None:
            diff = {k: v for k, v in wanted.items() if not _same(existing.get(k), v)}
            # The tag list does not return the flags, so a flag that is passed is always sent.
            diff.update({k: v for k, v in flags.items() if k not in existing or not _same(existing.get(k), v)})
            data = await client.update_tag(int(existing["id"]), diff) if diff else existing
            tag_id = int(existing["id"])
            changed = diff
        else:
            data = await client.create_tag(name, wanted)
            tag_id = int(data["id"])
            changed = dict(wanted)
            if flags:
                data = await client.update_tag(tag_id, flags)
                changed.update(flags)
        client.forget("tags")

        notes: list[str] = []
        if not changed:
            notes.append("Already as requested; nothing changed.")
        sharing = bool(SHARING_FIELDS & set(changed))
        count: int | None = None
        group_name = data.get("group_name")
        if not group_name and data.get("group_id") is not None:
            memberships = (await client.me()).get("group_memberships") or []
            group_name = next((m.get("group_name") for m in memberships if m.get("group_id") == data["group_id"]), None)
        if sharing:
            count = 0 if created else await client.count_recordings(tag_id)
        note = _sharing_note("tag", count, data, group_name)
        if note:
            notes.append(note)
        out = TagUpdateResult(
            tag=str(data.get("name") or name),
            created=created,
            changed=[TAG_FIELD_NAMES.get(k, k) for k in changed],
            group=group_name,
            auto_share=data.get("auto_share_on_apply") if data.get("group_id") is not None else None,
            share_with_group_lead=data.get("share_with_group_lead") if data.get("group_id") is not None else None,
            summary_prompt=clip(data.get("custom_prompt"), MAX_PROMPT_CHARS),
            recordings=count,
            note=" ".join(notes) or None,
        )
        verb = "Created" if created else "Changed" if changed else "No change to"
        return result(out, f"{verb} tag {out.tag}" + (f": {', '.join(out.changed)}" if out.changed else ""))
