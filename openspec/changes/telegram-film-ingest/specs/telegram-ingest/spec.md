## ADDED Requirements

### Requirement: Videos sent to the bot reach the inbox
The bot SHALL download every video the owner sends and place it in the configured destination folder, which is the inbox by default. It SHALL support files up to the size Telegram lets the owner upload, not the 20 MB Bot API limit.

#### Scenario: Large film sent as a file
- **WHEN** the owner sends a 1.5 GB `.mkv` as a file
- **THEN** the complete file SHALL appear in the inbox, readable and movable by the `media` group

#### Scenario: Sent as a Telegram video
- **WHEN** the owner sends or forwards a film as a video rather than as a file
- **THEN** it SHALL be downloaded in the same way

### Requirement: Only video files are accepted
The bot SHALL decide by media type or video file extension, and SHALL download nothing else.

#### Scenario: Non-video file
- **WHEN** the owner sends a PDF or a photo
- **THEN** nothing SHALL be downloaded
- **AND** the bot SHALL reply that it accepts only videos

### Requirement: Original filenames are kept
The bot SHALL keep the filename Telegram supplies, changing only characters that are unsafe in a path. When Telegram supplies none, it SHALL use the first line of the caption, and failing that a name built from the date and message number.

#### Scenario: File with a name
- **WHEN** a file named `Der.Untergang.2004.1080p.mkv` is sent
- **THEN** it SHALL be saved as `Der.Untergang.2004.1080p.mkv`

#### Scenario: Video without a name
- **WHEN** a video without a filename is sent with the caption `Der Untergang 2004`
- **THEN** it SHALL be saved as `Der Untergang 2004` with the extension matching its type

#### Scenario: Hostile filename
- **WHEN** a supplied filename contains path separators or `..`
- **THEN** the file SHALL still be written directly inside the destination folder

### Requirement: Partial downloads are never visible to other services
A file SHALL appear in the destination folder only once its size matches the size Telegram reports.

#### Scenario: Sorting runs during a download
- **WHEN** inbox sorting runs while a download is in progress
- **THEN** it SHALL NOT see the unfinished file

### Requirement: Only the owner can use the bot
The bot SHALL ignore messages, commands and button presses from any account other than the owner recorded during setup.

#### Scenario: Stranger sends a video
- **WHEN** another account sends the bot a video or a command
- **THEN** nothing SHALL be downloaded or changed
- **AND** the bot SHALL NOT reply

### Requirement: Accepted videos survive restarts
Accepted videos SHALL be queued on disk, and unfinished ones SHALL be downloaded after a restart without being sent again.

#### Scenario: Nightly upgrade interrupts a download
- **WHEN** the service restarts partway through a download
- **THEN** it SHALL download that file again after starting
- **AND** remove any leftover partial data

#### Scenario: Repeated failure
- **WHEN** a download still fails after several retries
- **THEN** the bot SHALL report the reason and offer a retry button

### Requirement: The disk is protected
The bot SHALL refuse a file that exceeds the configured size limit or would leave less than the reserved free space, counting other queued downloads.

#### Scenario: Not enough space
- **WHEN** a file would use up the reserved free space
- **THEN** it SHALL NOT be downloaded
- **AND** the bot SHALL reply with the space needed and the space available

### Requirement: The owner is told what happened
The bot SHALL acknowledge each video, and SHALL reply with the final path and size once it is saved. Success SHALL mean "saved to the folder", not "added to the library".

#### Scenario: Successful download
- **WHEN** a file has been moved into the inbox
- **THEN** the bot SHALL reply with its path and size
- **AND** inbox sorting SHALL be started without waiting for the timer

#### Scenario: Cancelling
- **WHEN** the owner presses Cancel on a queued or running download
- **THEN** it SHALL stop and its partial data SHALL be removed

### Requirement: Behaviour is configurable from Telegram
A `/settings` menu with buttons SHALL control the size limit, duplicate handling (skip or keep both), progress messages, and deletion of the original message after success. Changes SHALL apply without a restart and survive rebuilds and reboots.

#### Scenario: Changing a setting
- **WHEN** the owner changes the size limit in `/settings`
- **THEN** the next video SHALL be checked against the new limit
- **AND** the value SHALL still apply after a server rebuild

#### Scenario: Default message handling
- **WHEN** a download succeeds and the owner has not enabled deletion
- **THEN** the original message SHALL stay in the chat

#### Scenario: Duplicate name
- **WHEN** a file with the same name already exists in the destination
- **THEN** the existing file SHALL NOT be overwritten
- **AND** the duplicate setting SHALL decide whether the new file is skipped or saved under a numbered name

### Requirement: The current download is always visible
While videos are queued or downloading, the bot SHALL keep one pinned message showing the current film, its progress, speed and time left, and what comes next. It SHALL be removed when the queue is empty, and the owner SHALL be able to switch it off in `/settings`.

#### Scenario: Several films
- **WHEN** the owner sends several films
- **THEN** a single pinned message SHALL follow the queue until the last one is done

#### Scenario: Pinning fails
- **WHEN** Telegram refuses to pin or edit the message
- **THEN** downloads SHALL continue unaffected

### Requirement: Activity is logged and easy to inspect
The bot SHALL log each step of a download, every refusal and every failure to the system journal, never including credentials or the text of strangers' messages. The host SHALL provide a `telegram-bot` command to view logs and to start, stop and restart the bot, and the chat SHALL provide `/logs` and a setting for more detail.

#### Scenario: Watching a download
- **WHEN** the operator runs `telegram-bot follow` while a film is sent
- **THEN** its queueing, progress, completion and sorting SHALL appear as they happen

#### Scenario: More detail
- **WHEN** the owner enables detailed logs in `/settings`
- **THEN** they SHALL apply without a restart

### Requirement: Destinations are limited to folders approved in the configuration
The bot SHALL write only to folders listed in `settings.nix`. When more than one is listed, the owner SHALL be able to pick the default in `/settings` and override it for a single video.

#### Scenario: Only the inbox is listed
- **WHEN** the list holds only the inbox
- **THEN** the bot SHALL use it and show no folder choices

#### Scenario: Several folders are listed
- **WHEN** a second folder is listed and a video is sent
- **THEN** the bot SHALL offer both folders for that video
