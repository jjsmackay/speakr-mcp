## ADDED Requirements

### Requirement: Folders and tags show who they auto-share with
`speakr_folders_list` and `speakr_tags_list` SHALL report, for each group folder and group tag set to auto-share, who it shares recordings with: the whole group or the group admins only. A folder or tag that shares with no one SHALL carry no such value. When Speakr leaves the settings out, as its tag list does before v0.12.1, the value SHALL be absent rather than guessed.

#### Scenario: Group folder that shares with the group
- **GIVEN** group folder "Site visits" of group "Field team" set to auto-share with every member
- **WHEN** the agent lists folders
- **THEN** "Site visits" shows that it auto-shares with the whole of "Field team"

#### Scenario: Group folder that shares with admins only
- **GIVEN** group folder "Reviews" set to share with the group admins only
- **WHEN** the agent lists folders
- **THEN** "Reviews" shows that it auto-shares with the group admins only

#### Scenario: Personal folder
- **WHEN** the agent lists folders
- **THEN** a personal folder shows no auto-share

#### Scenario: Speakr omits tag settings
- **GIVEN** a Speakr whose tag list has no auto-share fields
- **WHEN** the agent lists tags
- **THEN** each tag has its name and group as before, and no auto-share value
