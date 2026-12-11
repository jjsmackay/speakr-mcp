# Spec Delta

## MODIFIED Requirements

### Requirement: Write tools are off by default
The write tools SHALL NOT be registered unless `SPEAKR_WRITE_TOOLS_ENABLED` is `true`. The recording write tools are `speakr_recording_update`, `speakr_recording_process` and `speakr_speakers_assign`. The config write tools, `speakr_folder_update` and `speakr_tag_update`, SHALL also need `SPEAKR_CONFIG_TOOLS_ENABLED`. Every tool SHALL be classified as read or write; a tool in neither class SHALL fail the test suite.

#### Scenario: Default start
- **WHEN** the server starts without `SPEAKR_WRITE_TOOLS_ENABLED`
- **THEN** listing tools shows no write tool

#### Scenario: Write tools on
- **WHEN** the server starts with `SPEAKR_WRITE_TOOLS_ENABLED=true`
- **THEN** listing tools shows all three recording write tools

### Requirement: Queue processing
`speakr_recording_process` SHALL queue re-transcription (`action: transcribe`, with optional language, speaker counts, hotwords, initial prompt and transcription model) or re-summarisation (`action: summarize`, with an optional prompt and prompt mode), and return the queued status. Its description SHALL say that re-transcribing replaces the transcript and summary.

#### Scenario: Re-summarise
- **WHEN** the agent asks to re-summarise recording 412 with extra instructions
- **THEN** Speakr queues the summary and the tool returns the recording's new status

#### Scenario: Re-transcribe with hotwords
- **WHEN** the agent asks to re-transcribe recording 412 with hotwords "Kestrel, Larkspur"
- **THEN** Speakr queues transcription with those hotwords in place of the tag, folder, account and instance hotwords

#### Scenario: Hotwords on a summary
- **WHEN** the agent passes hotwords with `action: summarize`
- **THEN** the tool fails and says hotwords apply only to `transcribe`
