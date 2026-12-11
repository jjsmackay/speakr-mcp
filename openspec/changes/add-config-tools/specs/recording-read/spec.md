# Spec Delta

## ADDED Requirements

### Requirement: Folder and tag settings in detail
`speakr_folders_list` and `speakr_tags_list` SHALL accept `response_format`. With `detailed`, folders SHALL show their summary prompt, hotwords, initial prompt, language, speaker counts, group and auto-share flags. Tags SHALL show their summary prompt, language, speaker counts and group, which is all Speakr's tag list returns. Each prompt SHALL be clipped to 2,000 characters. `concise`, the default, SHALL show no settings.

#### Scenario: Folder settings
- **WHEN** the agent lists folders with `detailed`
- **THEN** each folder shows its hotwords, initial prompt, summary prompt, group and auto-share flag where set

#### Scenario: Concise folders
- **WHEN** the agent lists folders without `response_format`
- **THEN** no folder shows hotwords or prompts
