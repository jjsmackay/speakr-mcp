## ADDED Requirements

### Requirement: Report the group sharing an update causes
`speakr_recording_update` SHALL report the group auto-shares its folder move or added tags set off, and those a move out of a folder or a removed tag drops, naming the group, who in it, and the folder or tag. It SHALL read them from the folder and tag settings. When internal sharing is off on the Speakr instance, it SHALL say that no share was made.

#### Scenario: Filed into a sharing folder
- **GIVEN** group folder "Site visits" auto-shares with every member of "Field team"
- **WHEN** the agent moves a recording into "Site visits"
- **THEN** the result says the recording is now shared with "Field team" through folder "Site visits"

#### Scenario: Personal folder
- **WHEN** the agent moves a recording into a personal folder
- **THEN** the result reports no sharing

#### Scenario: Out of a sharing folder
- **GIVEN** a recording in group folder "Site visits", which auto-shares with "Field team"
- **WHEN** the agent passes folder `""`
- **THEN** the result says the auto-share with "Field team" through "Site visits" is dropped

#### Scenario: Group tag with settings unknown
- **GIVEN** a Speakr whose tag list has no auto-share fields
- **WHEN** the agent adds group tag "Field team" to a recording
- **THEN** the result says the group tag may share the recording with its group, without claiming that it did

#### Scenario: Group folder with settings unknown
- **GIVEN** an older Speakr whose folder list has no auto-share fields
- **WHEN** the agent moves a recording into a group folder
- **THEN** the result says the folder may share the recording with its group

#### Scenario: Sharing off on the instance
- **GIVEN** internal sharing is turned off on the Speakr instance
- **WHEN** the agent moves a recording into a group folder set to auto-share
- **THEN** the result says no share was made because sharing is off

### Requirement: Explain a refusal for the share scope
When Speakr refuses an update for want of the `share` scope, the tool SHALL say that the folder or tag would share the recording with its group, that the token or sign-in needs `share` for that, and that filing it in a folder or tag that does not share needs no extra scope.

#### Scenario: Token without share
- **GIVEN** a token with `read` and `write` only
- **WHEN** the agent moves a recording into a group folder that auto-shares
- **THEN** the tool fails, nothing changes, and the error names the `share` scope and the non-sharing alternative
