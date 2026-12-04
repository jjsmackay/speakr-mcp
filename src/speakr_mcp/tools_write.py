"""Write tools. Registered only when SPEAKR_WRITE_TOOLS_ENABLED=true."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from fastmcp.tools import ToolResult
from mcp.types import ToolAnnotations
from pydantic import Field

from speakr_mcp.client import SpeakrClient
from speakr_mcp.models import ProcessResult, UpdateResult
from speakr_mcp.output import result, schema

WRITE_TOOLS = frozenset({"speakr_recording_update", "speakr_recording_process"})

# Overwrites the text fields it is given; the same call twice leaves the same state.
UPDATE = ToolAnnotations(read_only_hint=False, destructive_hint=True, idempotent_hint=True, open_world_hint=False)
# Replaces the transcript or summary with a new model run; each call queues a new job.
PROCESS = ToolAnnotations(read_only_hint=False, destructive_hint=True, idempotent_hint=False, open_world_hint=False)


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
        add_tags: Annotated[
            list[str] | None, Field(description="Tag names to add, as speakr_tags_list shows them")
        ] = None,
        remove_tags: Annotated[list[str] | None, Field(description="Tag names to take off")] = None,
    ) -> ToolResult:
        """Change a Speakr recording's title, participants, notes or summary, or add and remove tags.

        Only the fields you pass change; everything else stays as it is. notes and summary replace the
        whole text, so to add to them, read the current text with speakr_recording_get first and pass the
        combined text. Tags not named in add_tags or remove_tags are left alone.
        """
        fields: dict[str, Any] = {
            k: v
            for k, v in {"title": title, "participants": participants, "notes": notes, "summary": summary}.items()
            if v is not None
        }
        add_tags = [t for t in add_tags or [] if t.strip()]
        remove_tags = [t for t in remove_tags or [] if t.strip()]
        if not fields and not add_tags and not remove_tags:
            raise ToolError(
                "Nothing to change. Pass at least one of title, participants, notes, summary, add_tags or remove_tags, "
                'for example {"recording_id": 412, "title": "Haul road review"}.'
            )
        overlap = {t.casefold() for t in add_tags} & {t.casefold() for t in remove_tags}
        if overlap:
            raise ToolError(f"These tags are in both add_tags and remove_tags: {', '.join(sorted(overlap))}.")

        # Resolve every name before changing anything, so a bad name changes nothing.
        add_ids = await client.resolve_tags(add_tags) if add_tags else []
        remove_ids = await client.resolve_tags(remove_tags) if remove_tags else []
        current = await client.get_recording(recording_id)
        on_recording = {int(t["id"]) for t in current.get("tags") or []}

        changed: list[str] = []
        if fields:
            await client.update_recording(recording_id, fields)
            changed.extend(sorted(fields))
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
