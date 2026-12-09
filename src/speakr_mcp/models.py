"""Output models. The output schema of each tool comes from these."""

from __future__ import annotations

from pydantic import BaseModel, Field


class Match(BaseModel):
    field: str | None = Field(
        None, description="Where the words matched: title, participants, notes, summary or transcript"
    )
    speaker: str | None = None
    start_seconds: float | None = Field(
        None, description="Start of the transcript segment; pass to speakr_transcript_get"
    )
    text: str | None = Field(default=None, description="Up to 400 characters around the match")


class RecordingSummary(BaseModel):
    recording_id: int
    title: str | None = None
    date: str | None = Field(
        default=None, description="Meeting date, or the upload time where there is none (ISO 8601, UTC)"
    )
    status: str | None = None
    participants: str | None = None
    duration_seconds: float | None = None
    tags: list[str] = Field(default_factory=list)
    folder: str | None = None
    has_summary: bool | None = None
    inbox: bool | None = None
    starred: bool | None = None
    archived: bool | None = Field(default=None, description="Archived for this user; nothing is deleted")
    shared_by: str | None = Field(default=None, description="Owner's name when another user shared this recording")
    matches: list[Match] = Field(default_factory=list)


class SearchResult(BaseModel):
    results: list[RecordingSummary] = Field(default_factory=list)
    next_cursor: str | None = Field(
        default=None, description="Pass back as cursor, with the same filters, for the next page"
    )
    mode_used: str | None = Field(default=None, description="keyword or semantic, for text searches")
    note: str | None = None


class Processing(BaseModel):
    stage: str | None = None
    processing_stage: str | None = None
    queue_position: int | None = None
    progress: dict[str, float] | None = None


class RecordingSpeaker(BaseModel):
    label: str | None = Field(default=None, description="Diarization label, for example SPEAKER_00")
    name: str | None = Field(default=None, description="Name given to the label, if any")
    segment_count: int | None = None


class Event(BaseModel):
    title: str | None = None
    start: str | None = Field(default=None, description="As in the calendar invite; may have no zone")
    end: str | None = None
    location: str | None = None
    description: str | None = None


class RecordingDetail(BaseModel):
    recording_id: int
    title: str | None = None
    status: str | None = None
    date: str | None = Field(
        default=None, description="Meeting date, or the upload time where there is none (ISO 8601, UTC)"
    )
    created_at: str | None = Field(default=None, description="Upload time, UTC")
    participants: str | None = None
    duration_seconds: float | None = None
    tags: list[str] = Field(default_factory=list)
    folder: str | None = None
    inbox: bool | None = None
    starred: bool | None = None
    archived: bool | None = Field(default=None, description="Archived for this user; nothing is deleted")
    summary: str | None = None
    notes: str | None = None
    error_message: str | None = None
    processing: Processing | None = Field(
        default=None, description="Present while the recording is queued or processing"
    )
    speakers: list[RecordingSpeaker] = Field(default_factory=list)
    events: list[Event] = Field(default_factory=list)
    original_filename: str | None = None
    file_size_bytes: int | None = None
    audio_available: bool | None = None
    completed_at: str | None = None
    updated_at: str | None = None


class Segment(BaseModel):
    start: float | None = Field(default=None, description="Seconds from the start of the recording")
    end: float | None = None
    speaker: str | None = None
    text: str


class Transcript(BaseModel):
    recording_id: int
    kind: str = Field(description="segments, or plain for a transcript without speaker segments")
    duration_seconds: float | None = None
    segments: list[Segment] = Field(default_factory=list)
    next_start_seconds: float | None = Field(default=None, description="Pass as start_seconds to read the next page")
    text: str | None = Field(default=None, description="Plain transcripts only: this page of the text")
    next_offset: int | None = Field(
        default=None, description="Plain transcripts only: pass as offset for the next page"
    )
    total_characters: int | None = None


class Citation(BaseModel):
    n: int | None = None
    recording_id: int | None = None
    title: str | None = None
    start_seconds: float | None = None


class InquireAnswer(BaseModel):
    answer: str = Field(description="Speakr's model answer, in Markdown, with [n] citation markers")
    citations: list[Citation] = Field(default_factory=list)
    mode_used: str | None = None
    note: str | None = None


class Speaker(BaseModel):
    name: str
    use_count: int | None = None
    last_used: str | None = None
    has_voice_profile: bool | None = None
    email: str | None = None
    aliases: list[str] = Field(default_factory=list)


class SpeakerList(BaseModel):
    speakers: list[Speaker] = Field(default_factory=list)
    next_cursor: str | None = None


class Tag(BaseModel):
    name: str
    is_group_tag: bool | None = None
    can_edit: bool | None = None


class TagList(BaseModel):
    tags: list[Tag] = Field(default_factory=list)
    next_cursor: str | None = None


class Folder(BaseModel):
    name: str
    parent: str | None = None
    is_group_folder: bool | None = None
    group: str | None = None
    recording_count: int | None = None


class FolderList(BaseModel):
    folders: list[Folder] = Field(default_factory=list)
    next_cursor: str | None = None
    note: str | None = None


class UpdateResult(BaseModel):
    recording_id: int
    title: str | None = None
    tags: list[str] = Field(default_factory=list)
    changed: list[str] = Field(default_factory=list, description="Fields and tags this call changed")
    created_tags: list[str] = Field(default_factory=list, description="Tags this call created")


class ProcessResult(BaseModel):
    recording_id: int
    action: str
    status: str | None = None
    message: str | None = None


class AssignResult(BaseModel):
    recording_id: int
    participants: str | None = Field(default=None, description="The recording's participants after the change")
    assigned: dict[str, str] = Field(default_factory=dict, description="Each key you passed and the name it now has")
