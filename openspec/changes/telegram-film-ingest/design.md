## Context

The server sorts anything placed in `/srv/media/inbox`: `inbox-import` runs every 5 minutes and asks Radarr/Sonarr to identify, rename and move it. This change adds another way into that folder. The repo is public and the server rebuilds itself nightly, so secrets and chat-made settings must live on the host.

Operator decisions: films only, inbox as destination, one user, original filenames, video files only, settings through buttons, original message kept unless deletion is enabled.

## Goals / Non-Goals

**Goals:**
- Films up to Telegram's normal 2 GB upload limit arrive complete and are sorted without further action.
- Host setup is one interactive command.
- Everyday settings are changed in the chat.

**Non-Goals:**
- Renaming, transcoding or identifying films; Radarr and Sonarr do that.
- Reporting whether sorting succeeded. The bot confirms the file was saved; unidentified files stay in the inbox as they do today.
- Several users, downloading from links or channels, and a new Jellyfin library.
- Changing the subtitle jobs.

## Decisions

### Telethon, signed in as a bot

Telethon 1.42 is in the pinned nixpkgs and speaks MTProto directly. `cryptg` moves decryption to native code, which matters at 2 GB on a Haswell CPU.

*Alternatives considered.* A self-hosted `telegram-bot-api` server also lifts the 20 MB limit and is packaged, but it is a second daemon needing the same credentials. Pyrogram has been removed from nixpkgs. Signing in as the user would expose the whole Telegram account to the server.

### Download to a hidden folder, then rename

Downloads go to `/srv/media/.telegram-incoming/<id>.part`. After the size check, the file is moved into the destination. Both are on the same filesystem, so the move is atomic and sorting never sees half a file.

The subtitle extractor's glob and subliminal's scanner both skip hidden folders, so neither touches a download in progress. Every destination must be under `mediaRoot`, checked at build time, to keep the move atomic.

The final step must not overwrite an existing file, even if one appears at the last moment: create a hard link at the destination, which fails if the name exists, then remove the partial file.

### Split between Nix and chat settings

| `settings.nix` | Chat, stored in `/var/lib/telegram-ingest` |
|---|---|
| `enableTelegram` | size limit (default: none) |
| `telegramFolders` (default: the inbox) | duplicates: skip (default) or keep both |
| `telegramMinFreeGB` (default: 20) | pinned live progress (default: on) |
| | delete message after success (default: off) |
| | default folder, if several are listed |

Nix holds what protects the machine and the chat holds preferences. The bot itself writes only to the listed folders.

The systemd sandbox backs this up but is coarser: `mediaRoot` is writable as a whole, with the film and TV libraries read-only unless listed. Listing staging and the inbox as separate writable paths would make each its own mount, and files cannot be linked or renamed between mounts even on one disk.

### SQLite queue, one download at a time

Each accepted message is recorded in SQLite before it is acknowledged. The worker fetches the message again by ID before downloading, because Telegram's file references expire. After a restart, unfinished jobs start again from zero: resuming would save a few minutes at the cost of extra correctness checks.

Telethon's session is kept on disk and opened with `catch_up=True`, so videos sent while the service was down should be picked up. This needs checking against real Telegram.

### Start sorting through a systemd path unit

The bot runs unprivileged and cannot start `inbox-import`. It touches a trigger file in its state directory, and a path unit starts the existing service. If that is missed because sorting is already running, the 5-minute timer still catches the file.

### Service identity

A dedicated `telegram-ingest` system user in the `media` group, with umask 0002, so Radarr and Sonarr can move the files as they do for other uploads.

### `telegram-setup`

An interactive Python program that re-runs itself with sudo, like `media-update`:

1. Explain where to get the credentials: `my.telegram.org` for the API ID and hash, @BotFather for the token.
2. Read them, hiding the hash and token while they are typed.
3. Stop the service if it is running, so two clients don't compete for updates.
4. Sign in with a temporary in-memory session to verify them.
5. Show the bot's username and a one-time code, wait up to 5 minutes for it, and confirm the sender.
6. Write `/var/lib/secrets/telegram.json` atomically with mode 0600.
7. Start the service, check it stays up, and send the owner a welcome message.

If the command fails or is interrupted, it restarts the service with the previous configuration.

The service receives the file through `LoadCredential`. `ConditionPathExists` keeps it inactive until setup has run. If the token belongs to a different bot than the saved session, the session and queue are discarded, because message IDs don't carry over; chat settings are kept.

## Risks / Trade-offs

- [Sending as "video" makes Telegram recompress the film] → Document sending as a file; the bot cannot recover lost quality.
- [A film without a useful name can't be identified] → Fall back to the caption; otherwise it stays in the inbox, as today.
- [Films over 2 GB can't be sent from a normal account] → Samba and File Browser remain available.
- [The film passes through Telegram's servers, and bot chats are not end-to-end encrypted] → State this in `INSTALL.md`.
- [A leaked bot token lets someone impersonate the bot] → Root-only file; re-run setup after revoking the token in @BotFather.
- [Telegram rate limits] → Wait as long as Telegram asks, and edit progress messages only every few seconds.
- [Keeping both duplicates leaves a second copy that Radarr may reject] → Skip is the default.

## Migration Plan

1. Deploy with `enableTelegram = true`. The service stays inactive.
2. Run `telegram-setup` on the host.
3. Send a small video, then a film over 1 GB.

Rollback: set `enableTelegram = false` and rebuild. Other ingest paths are unaffected. Host files can then be removed by hand.

## Open Questions

- Does `catch_up` reliably deliver messages sent to a bot during downtime? To be tested on the host. If not, document that such videos must be sent again.
