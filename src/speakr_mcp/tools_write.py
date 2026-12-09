"""Write tools. Registered only when SPEAKR_WRITE_TOOLS_ENABLED=true."""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Any, Literal

from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from fastmcp.tools import ToolResult
from mcp.types import ToolAnnotations
from pydantic import Field

from speakr_mcp.client import SpeakrClient
from speakr_mcp.models import AssignResult, ProcessResult, UpdateResult
from speakr_mcp.output import result, schema

WRITE_TOOLS = frozenset({"speakr_recording_update", "speakr_recording_process", "speakr_speakers_assign"})

# Speakr's field names, as the agent passes them.
FIELD_NAMES = {"folder_id": "folder", "is_inbox": "inbox", "is_highlighted": "starred", "is_archived": "archived"}

# Overwrites the text fields it is given; the same call twice leaves the same state.
UPDATE = ToolAnnotations(read_only_hint=False, destructive_hint=True, idempotent_hint=True, open_world_hint=False)
# Overwrites speaker names and trains voice profiles; the same map twice leaves the same names.
ASSIGN = ToolAnnotations(read_only_hint=False, destructive_hint=True, idempotent_hint=True, open_world_hint=False)
# Replaces the transcript or summary with a new model run; each call queues a new job.
PROCESS = ToolAnnotations(read_only_hint=False, destructive_hint=True, idempotent_hint=False, open_world_hint=False)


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
        transcribe_args = {"language": language, "min_speakers": min_speakers, "max_speakers": max_speakers}
        summarize_args = {
            "custom_prompt": custom_prompt,
            "prompt_mode": prompt_mode,
            "additional_instructions": additional_instructions,
        }
        own, other = (transcribe_args, summarize_args) if action == "transcribe" else (summarize_args, transcribe_args)
        stray = [k for k, v in other.items() if v is not None]
        if stray:
            raise ToolError(f"{', '.join(stray)} do not apply to action '{action}'. Leave them out.")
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
