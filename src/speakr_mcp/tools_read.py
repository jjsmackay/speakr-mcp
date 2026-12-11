"""Read tools. None of them change anything in Speakr."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from fastmcp.tools import ToolResult
from mcp.types import ToolAnnotations
from pydantic import Field

from speakr_mcp.client import SpeakrClient
from speakr_mcp.models import (
    Capabilities,
    Citation,
    Event,
    Folder,
    FolderList,
    GroupRole,
    InquireAnswer,
    Match,
    ModelChoice,
    Processing,
    RecordingDetail,
    RecordingSpeaker,
    RecordingSummary,
    SearchResult,
    Segment,
    SettingsResult,
    Speaker,
    SpeakerList,
    Tag,
    TagList,
    Transcript,
)
from speakr_mcp.output import (
    MAX_PROMPT_CHARS,
    ResponseFormat,
    clip,
    decode_cursor,
    encode_cursor,
    folder_settings,
    result,
    schema,
    utc,
)

READ = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False)
# Inquire changes nothing, but the model's answer differs between calls.
READ_NON_IDEMPOTENT = ToolAnnotations(
    read_only_hint=True, destructive_hint=False, idempotent_hint=False, open_world_hint=False
)

READ_TOOLS = frozenset(
    {
        "speakr_recordings_search",
        "speakr_recording_get",
        "speakr_transcript_get",
        "speakr_inquire",
        "speakr_speakers_list",
        "speakr_tags_list",
        "speakr_folders_list",
        "speakr_settings_get",
    }
)

MAX_MATCHES_PER_RECORDING = 3
MAX_SUMMARY_CHARS = 20_000
PLAIN_PAGE_CHARS = 20_000
LIST_PAGE = 100
FINISHED = {"COMPLETED", "FAILED"}

Scope = Literal["own", "shared", "all"]
Only = Literal["inbox", "starred", "archived"]
DateFrom = Annotated[
    str | None,
    Field(
        description="ISO date or date-time. A bare date is a UTC day; for a local day pass the start with its offset, for example 2026-12-09T00:00:00+10:00"
    ),
]
DateTo = Annotated[
    str | None,
    Field(
        description="ISO date or date-time. A bare date includes that whole UTC day; for a local day pass its end with the offset, for example 2026-12-09T23:59:59+10:00"
    ),
]


def _round(value: Any) -> float | None:
    return round(float(value), 1) if isinstance(value, (int, float)) else None


def _tag_names(rec: dict[str, Any]) -> list[str]:
    return [str(t.get("name")) for t in rec.get("tags") or [] if t.get("name")]


def _folder_name(rec: dict[str, Any]) -> str | None:
    folder = rec.get("folder")
    return str(folder.get("name")) if isinstance(folder, dict) and folder.get("name") else None


def _flag(value: Any) -> bool | None:
    """True, or None so the field drops out of the result."""
    return True if value else None


def _owner(rec: dict[str, Any]) -> str | None:
    if not rec.get("is_shared"):
        return None
    owner = rec.get("owner") or {}
    return owner.get("name") or owner.get("username") or "another user"


def _subfolders(folders: list[dict[str, Any]], folder_id: int) -> list[str]:
    """Names of every folder below folder_id, nearest first."""
    names: list[str] = []
    parents: set[Any] = {folder_id}
    seen: set[Any] = {folder_id}
    while parents:
        children = [f for f in folders if f.get("parent_id") in parents and f.get("id") not in seen]
        parents = {f.get("id") for f in children}
        seen |= parents
        names += [str(f.get("name")) for f in children]
    return names


def _page_slice(items: list[Any], cursor: str | None, route: str) -> tuple[list[Any], str | None]:
    page = decode_cursor(cursor, route)
    start = (page - 1) * LIST_PAGE
    chunk = items[start : start + LIST_PAGE]
    more = start + LIST_PAGE < len(items)
    return chunk, encode_cursor(route, page + 1) if more else None


def register_read_tools(mcp: FastMCP, client: SpeakrClient) -> None:
    @mcp.tool(annotations=READ, output_schema=schema(SearchResult))
    async def speakr_recordings_search(
        text: Annotated[
            str | None,
            Field(
                min_length=2,
                max_length=500,
                description='Words to find in titles, participants, notes, summaries and transcripts. Every word must appear; "a quoted phrase" stays together. Leave out to list recordings by date.',
            ),
        ] = None,
        speaker: Annotated[
            str | None,
            Field(
                description="Person's name. With text: only transcript lines this person spoke. Without text: recordings whose title or participants contain the name."
            ),
        ] = None,
        tag: Annotated[str | None, Field(description="Tag name, as speakr_tags_list shows it")] = None,
        folder: Annotated[str | None, Field(description="Folder name, as speakr_folders_list shows it")] = None,
        date_from: DateFrom = None,
        date_to: DateTo = None,
        scope: Annotated[Scope, Field(description="own recordings, recordings shared with me, or all")] = "own",
        only: Annotated[
            Only | None, Field(description="Without text only: just inbox, starred or archived recordings")
        ] = None,
        limit: Annotated[
            int, Field(ge=1, le=100, description="Results per page. Text searches return at most 50 matches per page.")
        ] = 20,
        cursor: Annotated[str | None, Field(description="next_cursor from the previous page")] = None,
    ) -> ToolResult:
        """Find Speakr recordings (meetings, calls, voice notes) by words, speaker, tag, folder or date.

        With `text`, each result is a recording with up to three snippets showing where the words occur,
        including the speaker and start time of transcript lines. Without `text`, results are recordings,
        newest meeting first, and `speaker` matches the title or participants. Use the recording_id with speakr_recording_get for the summary and notes,
        or speakr_transcript_get for what was said. To ask a question across recordings, use speakr_inquire.
        """
        if text and only:
            raise ToolError(
                "Text search can't filter by inbox, starred or archived. Drop `only`, or drop `text` to list."
            )
        tag_ids = await client.resolve_tags([tag]) if tag else []
        folder_ids = await client.resolve_folders([folder]) if folder else []
        common: dict[str, Any] = {
            "tag_id": tag_ids[0] if tag_ids else None,
            "folder_id": folder_ids[0] if folder_ids else None,
            "date_from": date_from,
            "date_to": date_to,
            "date_field": "meeting_date",
            "scope": scope,
        }

        if text:
            page = decode_cursor(cursor, "search")
            data = await client.search(
                {**common, "q": text, "speaker": speaker, "mode": "auto", "limit": min(limit, 50), "page": page}
            )
            grouped: dict[int, RecordingSummary] = {}
            for hit in data.get("results") or []:
                rid = int(hit["recording_id"])
                rec = grouped.get(rid)
                if rec is None:
                    rec = grouped[rid] = RecordingSummary(
                        recording_id=rid, title=hit.get("title"), date=utc(hit.get("meeting_date"))
                    )
                if len(rec.matches) < MAX_MATCHES_PER_RECORDING:
                    rec.matches.append(
                        Match(
                            field=hit.get("field"),
                            speaker=hit.get("speaker"),
                            start_seconds=_round(hit.get("start_time")),
                            text=hit.get("text"),
                        )
                    )
            notes: list[str] = []
            if data.get("degraded_reason"):
                notes.append(f"Semantic search unavailable ({data['degraded_reason']}); keyword search used.")
            if folder_ids:
                skipped = _subfolders(await client.folders(), folder_ids[0])
                if skipped:
                    notes.append("Text search covers the named folder only; not searched: " + ", ".join(skipped) + ".")
            out = SearchResult(
                results=list(grouped.values()),
                next_cursor=encode_cursor("search", page + 1) if data.get("has_more") else None,
                mode_used=data.get("mode_used"),
                note=" ".join(notes) or None,
            )
            summary = f"{len(out.results)} recording(s) match {text!r}" + (" (more pages)" if out.next_cursor else "")
            return result(out, summary)

        page = decode_cursor(cursor, "list")
        data = await client.list_recordings(
            {
                **common,
                "q": speaker,
                "include_children": True if folder_ids else None,
                **({only: True} if only else {}),  # Speakr takes inbox=, starred=, archived=
                "page": page,
                "per_page": limit,
                "sort_by": "meeting_date",
                "sort_order": "desc",
            }
        )
        recs = [
            RecordingSummary(
                recording_id=int(r["id"]),
                title=r.get("title"),
                date=utc(r.get("meeting_date") or r.get("created_at")),
                status=r.get("status"),
                participants=r.get("participants"),
                duration_seconds=_round(r.get("audio_duration")),
                tags=_tag_names(r),
                folder=_folder_name(r),
                has_summary=r.get("has_summary"),
                inbox=_flag(r.get("is_inbox")),
                starred=_flag(r.get("is_highlighted")),
                archived=_flag(r.get("is_archived")),
                shared_by=_owner(r),
            )
            for r in data.get("recordings") or []
        ]
        pagination = data.get("pagination") or {}
        out = SearchResult(
            results=recs, next_cursor=encode_cursor("list", page + 1) if pagination.get("has_next") else None
        )
        total = pagination.get("total")
        summary = f"{len(recs)} recording(s)" + (f" of {total}" if total is not None else "")
        return result(out, summary)

    @mcp.tool(annotations=READ, output_schema=schema(RecordingDetail))
    async def speakr_recording_get(
        recording_id: Annotated[int, Field(ge=1, description="From speakr_recordings_search")],
        response_format: Annotated[
            ResponseFormat,
            Field(
                description="concise: metadata, summary and notes. detailed: adds speakers, calendar events and file details."
            ),
        ] = "concise",
    ) -> ToolResult:
        """Get one Speakr recording: title, date, participants, tags, folder, summary and notes.

        Shows the processing stage and queue position while a recording is still being transcribed or
        summarised. Does not include the transcript: use speakr_transcript_get for that.
        """
        rec = await client.get_recording(recording_id, include="summary,notes")
        status = rec.get("status")
        detail = RecordingDetail(
            recording_id=int(rec.get("id", recording_id)),
            title=rec.get("title"),
            status=status,
            date=utc(rec.get("meeting_date") or rec.get("created_at")),
            participants=rec.get("participants"),
            duration_seconds=_round(rec.get("audio_duration")),
            tags=_tag_names(rec),
            folder=_folder_name(rec),
            inbox=_flag(rec.get("is_inbox")),
            starred=_flag(rec.get("is_highlighted")),
            archived=_flag(rec.get("is_archived")),
            summary=clip(rec.get("summary"), MAX_SUMMARY_CHARS),
            notes=clip(rec.get("notes"), MAX_SUMMARY_CHARS),
            error_message=rec.get("error_message"),
        )
        if status and status not in FINISHED:
            st = await client.recording_status(recording_id)
            detail.processing = Processing(
                stage=st.get("stage"),
                processing_stage=st.get("processing_stage"),
                queue_position=st.get("queue_position"),
                progress=st.get("progress"),
            )
        if response_format == "detailed":
            spk = await client.recording_speakers(recording_id)
            detail.speakers = [
                RecordingSpeaker(
                    label=s.get("label"), name=s.get("identified_name"), segment_count=s.get("segment_count")
                )
                for s in spk.get("speakers") or []
            ]
            detail.events = [
                Event(
                    title=e.get("title"),
                    start=e.get("start_datetime"),
                    end=e.get("end_datetime"),
                    location=e.get("location"),
                    description=e.get("description"),
                )
                for e in rec.get("events") or []
            ]
            detail.created_at = utc(rec.get("created_at"))
            detail.original_filename = rec.get("original_filename")
            detail.file_size_bytes = rec.get("file_size")
            detail.audio_available = rec.get("audio_available")
            detail.completed_at = utc(rec.get("completed_at"))
            detail.updated_at = utc(rec.get("updated_at"))
        return result(detail, f"{detail.title or 'Untitled'} ({status or 'unknown status'})")

    @mcp.tool(annotations=READ, output_schema=schema(Transcript))
    async def speakr_transcript_get(
        recording_id: Annotated[int, Field(ge=1, description="From speakr_recordings_search")],
        start_seconds: Annotated[
            float | None,
            Field(
                ge=0,
                description="Read from this time. Use next_start_seconds from the previous page, or start_seconds from a search match.",
            ),
        ] = None,
        end_seconds: Annotated[float | None, Field(gt=0, description="Stop at this time")] = None,
        max_segments: Annotated[int, Field(ge=1, le=500, description="Speaker turns per page")] = 150,
        offset: Annotated[
            int, Field(ge=0, description="Plain transcripts only: character offset, from next_offset")
        ] = 0,
    ) -> ToolResult:
        """Read what was said in a Speakr recording, as speaker-labelled segments with times in seconds.

        Pages through long transcripts: pass next_start_seconds back as start_seconds to continue. To jump
        to a moment found by speakr_recordings_search, pass that match's start_seconds. A transcript without
        speaker segments comes back as plain text, paged by offset.
        """
        if start_seconds is not None and end_seconds is not None and end_seconds <= start_seconds:
            raise ToolError("end_seconds must be after start_seconds.")
        data = await client.transcript(
            recording_id,
            {"format": "json", "start": start_seconds, "end": end_seconds, "max_segments": max_segments},
        )
        if data.get("kind") == "plain":
            raw = str(data.get("raw") or "")
            page = raw[offset : offset + PLAIN_PAGE_CHARS]
            nxt = offset + PLAIN_PAGE_CHARS
            out = Transcript(
                recording_id=recording_id,
                kind="plain",
                duration_seconds=_round(data.get("duration")),
                text=page,
                next_offset=nxt if nxt < len(raw) else None,
                total_characters=len(raw),
            )
            return result(out, f"Plain transcript, characters {offset}-{offset + len(page)} of {len(raw)}")
        segments = [
            Segment(
                start=_round(s.get("start_time")),
                end=_round(s.get("end_time")),
                speaker=s.get("speaker") or s.get("speaker_label"),
                text=str(s.get("text") or ""),
            )
            for s in data.get("segments") or []
            if str(s.get("text") or "").strip()
        ]
        out = Transcript(
            recording_id=recording_id,
            kind="segments",
            duration_seconds=_round(data.get("duration")),
            segments=segments,
            next_start_seconds=_round(data.get("next_start")),
        )
        if not segments:
            return result(out, "No transcript segments in this range (the recording may not be transcribed yet)")
        summary = f"{len(segments)} segment(s) from {segments[0].start}s" + (
            f"; continue at {out.next_start_seconds}s" if out.next_start_seconds is not None else "; end of transcript"
        )
        return result(out, summary)

    @mcp.tool(annotations=READ_NON_IDEMPOTENT, output_schema=schema(InquireAnswer))
    async def speakr_inquire(
        question: Annotated[str, Field(min_length=3, max_length=10_000, description="The question, in plain words")],
        recording_ids: Annotated[list[int] | None, Field(description="Only these recordings")] = None,
        tags: Annotated[list[str] | None, Field(description="Only recordings with these tag names")] = None,
        folders: Annotated[list[str] | None, Field(description="Only recordings in these folders")] = None,
        speakers: Annotated[list[str] | None, Field(description="Only what these people said")] = None,
        date_from: DateFrom = None,
        date_to: DateTo = None,
        scope: Annotated[Scope, Field(description="own recordings, recordings shared with me, or all")] = "own",
    ) -> ToolResult:
        """Ask a question across many Speakr recordings and get an answer with citations.

        Speakr searches its transcripts and its own language model writes the answer, citing recordings
        and times with [n] markers. Use this for questions such as "what did we decide about X"; use
        speakr_recordings_search to find specific words, and speakr_transcript_get to check a citation.
        Needs a token with the 'process' scope, and Inquire turned on in Speakr. Can take up to two minutes.
        """
        filters: dict[str, Any] = {}
        if recording_ids:
            filters["recording_ids"] = recording_ids
        if tags:
            filters["tag_ids"] = await client.resolve_tags(tags)
        if folders:
            filters["folder_ids"] = await client.resolve_folders(folders)
        if speakers:
            filters["speakers"] = speakers
        if date_from:
            filters["date_from"] = date_from
        if date_to:
            filters["date_to"] = date_to
        body: dict[str, Any] = {"question": question.strip(), "scope": scope, "mode": "auto", "stream": False}
        if filters:
            body["filters"] = filters
        try:
            data = await client.inquire(body)
        except ToolError as exc:
            if "turned off" in str(exc):
                raise ToolError(
                    "Inquire is turned off on this Speakr instance (or its agent mode is). "
                    "Use speakr_recordings_search to find the recordings, then read them."
                ) from None
            raise
        reason = data.get("degraded_reason")
        out = InquireAnswer(
            answer=str(data.get("answer") or "(Speakr returned no answer)"),
            citations=[
                Citation(
                    n=c.get("n"),
                    recording_id=c.get("recording_id"),
                    title=c.get("title"),
                    start_seconds=_round(c.get("start_time")),
                )
                for c in data.get("citations") or []
            ],
            mode_used=data.get("mode_used"),
            note=f"Semantic search unavailable ({reason}); the answer is from a keyword search." if reason else None,
        )
        return result(out, out.answer)

    @mcp.tool(annotations=READ, output_schema=schema(SpeakerList))
    async def speakr_speakers_list(
        name_contains: Annotated[
            str | None, Field(description="Only speakers whose name contains this, any case")
        ] = None,
        response_format: Annotated[
            ResponseFormat, Field(description="detailed adds each speaker's email address and aliases")
        ] = "concise",
        cursor: Annotated[str | None, Field(description="next_cursor from the previous page")] = None,
    ) -> ToolResult:
        """List the people named in Speakr, most used first. Names work as the speaker filter in the other tools."""
        items = await client.speakers()
        if name_contains:
            needle = name_contains.casefold()
            items = [
                s
                for s in items
                if needle in str(s.get("name", "")).casefold()
                or any(needle in str(a).casefold() for a in s.get("aliases") or [])
            ]
        items.sort(key=lambda s: s.get("use_count") or 0, reverse=True)
        chunk, nxt = _page_slice(items, cursor, "speakers")
        detailed = response_format == "detailed"
        out = SpeakerList(
            speakers=[
                Speaker(
                    name=str(s.get("name")),
                    use_count=s.get("use_count"),
                    last_used=utc(s.get("last_used")),
                    has_voice_profile=s.get("has_voice_profile") if detailed else None,
                    email=s.get("email") if detailed else None,
                    aliases=(s.get("aliases") or []) if detailed else [],
                )
                for s in chunk
            ],
            next_cursor=nxt,
        )
        return result(out, f"{len(out.speakers)} of {len(items)} speaker(s)")

    @mcp.tool(annotations=READ, output_schema=schema(TagList))
    async def speakr_tags_list(
        response_format: Annotated[
            ResponseFormat,
            Field(description="detailed adds each tag's group, summary prompt, language and speaker counts"),
        ] = "concise",
        cursor: Annotated[str | None, Field(description="next_cursor from the previous page")] = None,
    ) -> ToolResult:
        """List the Speakr tags this user can use, personal and group. Names work as the tag filter in the other tools."""
        items = sorted(await client.tags(fresh=True), key=lambda t: str(t.get("name", "")).casefold())
        chunk, nxt = _page_slice(items, cursor, "tags")
        detailed = response_format == "detailed"
        out = TagList(
            tags=[
                Tag(
                    name=str(t.get("name")),
                    is_group_tag=t.get("is_group_tag"),
                    can_edit=t.get("can_edit"),
                    group=t.get("group_name") if detailed else None,
                    summary_prompt=clip(t.get("custom_prompt"), MAX_PROMPT_CHARS) if detailed else None,
                    language=t.get("default_language") if detailed else None,
                    min_speakers=t.get("default_min_speakers") if detailed else None,
                    max_speakers=t.get("default_max_speakers") if detailed else None,
                )
                for t in chunk
            ],
            next_cursor=nxt,
        )
        return result(out, f"{len(out.tags)} of {len(items)} tag(s)")

    @mcp.tool(annotations=READ, output_schema=schema(FolderList))
    async def speakr_folders_list(
        response_format: Annotated[
            ResponseFormat,
            Field(description="detailed adds each folder's hotwords, prompts, language, speaker counts and auto-share"),
        ] = "concise",
        cursor: Annotated[str | None, Field(description="next_cursor from the previous page")] = None,
    ) -> ToolResult:
        """List the Speakr folders this user can see, personal and group. Names work as the folder filter in the other tools."""
        items = await client.folders(fresh=True)
        names = {f.get("id"): f.get("name") for f in items}
        items = sorted(items, key=lambda f: str(f.get("name", "")).casefold())
        chunk, nxt = _page_slice(items, cursor, "folders")
        detailed = response_format == "detailed"
        out = FolderList(
            folders=[
                Folder(
                    name=str(f.get("name")),
                    parent=names.get(f.get("parent_id")),
                    is_group_folder=f.get("is_group_folder"),
                    group=f.get("group_name"),
                    recording_count=f.get("recording_count"),
                    **(folder_settings(f) if detailed else {}),
                )
                for f in chunk
            ],
            next_cursor=nxt,
            note=None if items else "No folders. Folders may be turned off on this Speakr instance.",
        )
        return result(out, f"{len(out.folders)} of {len(items)} folder(s)")

    @mcp.tool(annotations=READ, output_schema=schema(SettingsResult))
    async def speakr_settings_get() -> ToolResult:
        """Show the transcription connector and your groups: whether the connector uses hotwords, an initial prompt
        and speaker counts, the models you can pick, and each group you belong to with your role. Check it before
        setting hotwords or putting a folder or tag in a group."""
        data = await client.transcription()
        me = await client.me(fresh=True)
        caps = data.get("capabilities")
        connector = data.get("connector")
        notes = [
            "Hotwords set on a tag in the web UI beat a folder's hotwords, and this server cannot read them: "
            "check tags in the web UI."
        ]
        if connector is None:
            notes.insert(0, "No connector is reported (legacy transcription), so hotword support is unknown.")
        elif isinstance(caps, dict) and caps.get("hotwords") is False:
            notes.insert(0, "This connector ignores hotwords, so hotwords on a folder or a run have no effect.")
        out = SettingsResult(
            connector=connector,
            capabilities=(
                Capabilities(
                    hotwords=caps.get("hotwords"),
                    initial_prompt=caps.get("initial_prompt"),
                    speaker_counts=caps.get("speaker_count_control"),
                )
                if isinstance(caps, dict)
                else None
            ),
            models=[
                ModelChoice(value=str(m.get("value")), label=m.get("label"))
                for m in data.get("models") or []
                if isinstance(m, dict)
            ],
            default_model=data.get("default_model"),
            groups=[
                GroupRole(name=str(m.get("group_name")), role=str(m.get("role")))
                for m in me.get("group_memberships") or []
            ],
            note=" ".join(notes),
        )
        return result(out, f"Connector {connector or 'not reported'}; {len(out.groups)} group(s)")
