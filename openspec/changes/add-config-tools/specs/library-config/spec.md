# Spec Delta

## Purpose

Lets an agent see and change the folder and tag settings that drive transcription, summaries and sharing, and find out which transcription connector and groups those settings work with.

## ADDED Requirements

### Requirement: Config tools are off unless switched on
`speakr_folder_update` and `speakr_tag_update` SHALL be registered only when `SPEAKR_WRITE_TOOLS_ENABLED` and `SPEAKR_CONFIG_TOOLS_ENABLED` are both `true`. They SHALL be classified as write tools. The server SHALL refuse to start when `SPEAKR_CONFIG_TOOLS_ENABLED` is `true` and `SPEAKR_WRITE_TOOLS_ENABLED` is not.

#### Scenario: Write tools on, config tools off
- **WHEN** the server starts with `SPEAKR_WRITE_TOOLS_ENABLED=true` only
- **THEN** listing tools shows the recording write tools and neither config tool

#### Scenario: Both on
- **WHEN** the server starts with both flags `true`
- **THEN** listing tools shows `speakr_folder_update` and `speakr_tag_update`

#### Scenario: Config without write
- **WHEN** the server starts with `SPEAKR_CONFIG_TOOLS_ENABLED=true` and no `SPEAKR_WRITE_TOOLS_ENABLED`
- **THEN** it exits and says to turn on write tools or turn off config tools

### Requirement: Startup checks the share scope
When config tools are on and the token is a scoped token without `share`, the server SHALL start and SHALL warn that group and auto-share changes will fail.

#### Scenario: Token without share
- **WHEN** config tools are on and the token's scopes are `read`, `write` and `process`
- **THEN** the server starts and logs a warning naming the `share` scope

### Requirement: Read transcription and group settings
`speakr_settings_get` SHALL return the active transcription connector, whether it honours hotwords, an initial prompt and speaker counts, the selectable transcription models and the default model, and each group the user belongs to with their role in it. It SHALL change nothing.

#### Scenario: Connector that ignores hotwords
- **WHEN** the active connector does not honour hotwords
- **THEN** the result says so, so the agent knows hotwords on a folder or a transcription run will have no effect

#### Scenario: Groups
- **WHEN** the user is an admin of group "Harbour" and a member of group "Quarry"
- **THEN** the result lists both groups with roles `admin` and `member`

### Requirement: Change a folder without clobbering
`speakr_folder_update` SHALL find a folder by name and change only the fields passed: name, parent, group, auto-share and share-with-group-lead flags, summary prompt, hotwords, initial prompt, language and minimum and maximum speakers. An empty string SHALL clear a text field. It SHALL refuse a call that changes nothing and SHALL return the folder's settings after the change.

#### Scenario: Set hotwords
- **WHEN** the agent passes folder "Harbour" and hotwords "Kestrel, Larkspur"
- **THEN** only the folder's hotwords change and the result shows the new hotwords

#### Scenario: Clear the initial prompt
- **WHEN** the agent passes folder "Harbour" and initial prompt `""`
- **THEN** the folder has no initial prompt, and the result says that account and instance defaults now apply to it

#### Scenario: Unknown folder
- **WHEN** the agent passes folder "Harbor" and no `create`
- **THEN** the tool fails without changing anything and suggests "Harbour"

### Requirement: Create a folder on request
When `create` is `true` and no folder has the given name, `speakr_folder_update` SHALL create it with the fields passed. When a folder with that name exists, it SHALL change that folder as if `create` were not passed.

#### Scenario: New group folder
- **WHEN** the agent passes folder "Harbour", `create: true`, group "Quarry" and auto-share `true`, and no folder "Harbour" exists
- **THEN** a group folder "Harbour" is created in "Quarry" with auto-share on

#### Scenario: Already there
- **WHEN** the agent passes folder "Harbour" with `create: true` and folder "Harbour" exists
- **THEN** the existing folder is changed and no second folder is created

### Requirement: Check names before changing anything
The config tools SHALL check every folder, parent, tag and group name before any write. An unknown group, or a group the user is not an admin of, SHALL fail with the groups the user administers. An unknown parent SHALL fail with the closest folder names. A folder with subfolders SHALL NOT change group.

#### Scenario: Not a group admin
- **WHEN** the agent moves folder "Harbour" into group "Quarry" and the user is a member but not an admin of "Quarry"
- **THEN** the tool fails without changing anything and lists the groups the user administers

#### Scenario: Unknown parent
- **WHEN** the agent passes parent "Clinets" with a new hotword list
- **THEN** the tool fails before changing the hotwords and suggests "Clients"

### Requirement: Sharing changes are stated
The descriptions of `speakr_folder_update` and `speakr_tag_update` SHALL say that changing group, auto-share or share-with-group-lead shares or unshares every recording in the folder or with the tag. After such a change, the result SHALL say how many recordings the folder holds or the tag is on.

#### Scenario: Auto-share on
- **WHEN** the agent turns on auto-share for group folder "Harbour", which holds 12 recordings
- **THEN** the result says the 12 recordings are now shared with the group

#### Scenario: Token without share
- **WHEN** the agent turns on auto-share and the token lacks the `share` scope
- **THEN** the tool fails, nothing changes, and the error names the `share` scope

### Requirement: Change or create a tag
`speakr_tag_update` SHALL find a tag by name, or create it when `create` is `true` and no tag has that name, and SHALL change only the fields passed: name, group, auto-share and share-with-group-lead flags, and summary prompt. A name more than one tag has SHALL be refused. It SHALL return the tag's settings after the change.

#### Scenario: Group project tag
- **WHEN** the agent passes tag "Kestrel", `create: true`, group "Quarry" and auto-share `true`, and no tag "Kestrel" exists
- **THEN** a group tag "Kestrel" is created in "Quarry" with auto-share on

#### Scenario: Summary prompt
- **WHEN** the agent passes tag "Kestrel" and a new summary prompt
- **THEN** only the tag's summary prompt changes

#### Scenario: Ambiguous name
- **WHEN** the user has a personal tag "Kestrel" and can also use group tag "Kestrel"
- **THEN** the tool fails without changing anything and says the name is ambiguous
