## 1. Nix configuration

- [x] 1.1 Add `enableTelegram`, `telegramFolders` and `telegramMinFreeGB` to `settings.nix` with comments
- [x] 1.2 Create `modules/telegram.nix`: system user, staging folder, packaged Python programs, and assertions that folders are under `mediaRoot` and that the inbox is used only with `enableArr`
- [x] 1.3 Add the sandboxed service with `LoadCredential`, `ConditionPathExists`, umask 0002 and restart on failure
- [x] 1.4 Add the path unit that starts `inbox-import`
- [x] 1.5 Import the module in `flake.nix` and show the service in `media-status`

## 2. Download service

- [x] 2.1 Connect with Telethon, load credentials, and ignore everyone but the owner for messages and buttons
- [x] 2.2 Detect videos and choose safe filenames, with caption and date fallbacks
- [x] 2.3 Add the SQLite queue, restart recovery and leftover cleanup
- [x] 2.4 Download to staging, verify the size, and move into place without overwriting
- [x] 2.5 Enforce the size limit and reserved free space, including queued files
- [x] 2.6 Handle retries, rate limits and permanent failures
- [x] 2.7 Touch the sorting trigger after a file lands in the inbox

## 3. Chat interface

- [x] 3.1 Send acknowledgement, progress, completion and failure messages, with Cancel and Retry buttons
- [x] 3.2 Add the `/settings` button menu with persistent values
- [x] 3.3 Add folder selection, shown only when several folders are listed
- [x] 3.4 Add `/status` (queue and free space) and `/help`
- [x] 3.5 Delete the original message after success when enabled

## 4. Host setup command

- [x] 4.1 Prompt for credentials with hidden input and verify them with Telegram
- [x] 4.2 Link the owner with a one-time code, expiry and confirmation
- [x] 4.3 Save atomically with mode 0600, start the service and send the welcome message
- [x] 4.4 Support re-running: keep chat settings, reset the session for a different bot, and restore the previous service on failure

## 5. Tests and documentation

- [x] 5.1 Unit tests for filenames, video detection, owner check, limits, duplicates and queue recovery, run by `nix flake check`
- [x] 5.2 NixOS VM test: service inactive without credentials, folder permissions correct, trigger starts sorting
- [x] 5.3 Build the full system configuration
- [x] 5.4 Document bot creation, `telegram-setup`, sending as a file, privacy and token replacement in `INSTALL.md`

## 6. Logging and control

- [x] 6.1 Log every step with severities, plus an optional detailed level
- [x] 6.2 Add the `telegram-bot` host command and `/logs` in the chat
- [x] 6.3 Test and document both
- [x] 6.4 Show live progress in one pinned message

## 7. Checks on the real server

- [ ] 7.1 Run `telegram-setup` and confirm that a second account gets no response
- [ ] 7.2 Send a film over 1 GB and confirm it reaches the Jellyfin library
- [ ] 7.3 Restart the service mid-download and confirm recovery
- [ ] 7.4 Send a video while the service is stopped, start it, and record whether it arrives
