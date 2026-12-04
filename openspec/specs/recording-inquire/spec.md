# recording-inquire Specification

## Purpose

Answering a question across recordings with Speakr's own Inquire (Ask Ambrose), with citations back to the recordings.

## Requirements

### Requirement: Ask across recordings
`speakr_inquire` SHALL send a question, with optional filters (recording ids, tag names, folder names, speaker names, date range) and scope, to Speakr's Inquire, and return the answer with its citations (recording id, title, start time). It SHALL NOT stream.

#### Scenario: Answer with citations
- **WHEN** the agent asks "What did we decide about the haul road?"
- **THEN** the result holds Speakr's answer and a citation list naming each cited recording and time

#### Scenario: Inquire turned off
- **WHEN** Speakr answers 403 `feature_disabled`
- **THEN** the tool returns `isError: true` saying Inquire is off on this Speakr instance and to use `speakr_recordings_search` instead

#### Scenario: Token without process scope
- **WHEN** the token lacks the `process` scope
- **THEN** the tool returns `isError: true` naming the `process` scope
