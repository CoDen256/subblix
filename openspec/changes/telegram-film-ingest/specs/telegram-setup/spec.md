## ADDED Requirements

### Requirement: One command configures the bot on the host
The server SHALL provide a `telegram-setup` command that collects the API ID, API hash and bot token, verifies them, links the owner, stores the result and starts the service. No file editing SHALL be needed.

#### Scenario: First run
- **WHEN** the operator runs `telegram-setup` and enters valid credentials
- **THEN** the bot SHALL be running and answering the owner when the command finishes

#### Scenario: Wrong credentials
- **WHEN** Telegram rejects the entered credentials
- **THEN** the command SHALL say so and ask again
- **AND** any existing configuration SHALL be left unchanged

### Requirement: The owner is linked by a one-time code
The command SHALL display a random one-time code and record the Telegram account that sends it to the bot, so the operator never has to look up a numeric user ID.

#### Scenario: Linking
- **WHEN** the operator sends the displayed code to the bot
- **THEN** the command SHALL show that account's name and ask for confirmation before saving it

#### Scenario: Wrong or late code
- **WHEN** a different message arrives, or the code has expired
- **THEN** no account SHALL be linked

### Requirement: Setup can be repeated safely
Running the command again SHALL allow replacing the credentials or the owner while keeping the settings chosen in Telegram.

#### Scenario: Replacing a revoked token
- **WHEN** the operator runs the command again with a new token for the bot
- **THEN** the service SHALL restart with it
- **AND** the settings chosen in Telegram SHALL be kept

### Requirement: Credentials stay on the host
Credentials and the owner's ID SHALL be stored in a file only root can read, outside the repo and the Nix store. They SHALL NOT appear in logs, command arguments or terminal output.

#### Scenario: Inspecting the system
- **WHEN** an unprivileged user reads the service definition, process list and Nix store
- **THEN** no credential SHALL be found

### Requirement: An unconfigured bot does not break the server
Until setup has been run, the service SHALL stay inactive without failing a boot or a rebuild.

#### Scenario: Rebuild before setup
- **WHEN** the server rebuilds with the bot enabled but not set up
- **THEN** the rebuild SHALL succeed and the service SHALL be skipped
