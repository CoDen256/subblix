## Why

Films currently reach the server over Samba or File Browser, both of which need a LAN connection. Sending a film to a Telegram bot works from anywhere with no open ports. The ordinary Bot API caps bot downloads at 20 MB, so the bot must speak MTProto, which carries files up to Telegram's own upload limit (about 2 GB).

## What Changes

- New long-running service: a Telegram bot, connected over MTProto, that downloads video files sent by the owner and places them in the existing inbox under their original filename. Radarr/Sonarr sorting takes over from there, unchanged.
- The bot answers exactly one Telegram account. Everyone else is ignored.
- Behaviour is configured from Telegram through a `/settings` button menu: size limit, duplicate handling, progress messages, deleting the message after success, and the destination folder when more than one is allowed.
- New `telegram-setup` command, run once on the host. It asks for the Telegram credentials, checks them, links the owner's account and starts the service. Nothing secret or personal enters the public repo.
- New `settings.nix` entries: an on/off switch and the list of folders the bot may write to (the inbox by default).
- A finished download triggers inbox sorting immediately instead of waiting for the 5-minute timer.
- `INSTALL.md` gains a short section on creating the bot and running the setup command.

Not included: renaming files, a new Jellyfin library, multiple users, photos or other non-video files, and any change to the subtitle jobs.

## Capabilities

### New Capabilities
- `telegram-ingest`: receiving video files over Telegram, delivering them safely to the inbox, and configuring that behaviour from the chat.
- `telegram-setup`: one-command host setup of the bot's credentials and owner.

### Modified Capabilities
<!-- None. Sorting, subtitles and existing ingest paths keep their behaviour. -->

## Impact

- **New files**: `modules/telegram.nix`, `scripts/telegram-ingest.py`, `scripts/telegram-setup.py`, `tests/`.
- **Changed files**: `flake.nix`, `settings.nix`, `modules/commands.nix` (status output), `INSTALL.md`.
- **Dependencies**: `telethon` and `cryptg`, both in the pinned nixpkgs.
- **Host state**: `/var/lib/secrets/telegram.json` (credentials and owner) and `/var/lib/telegram-ingest/` (session, queue, chat settings).
- **Network**: outbound only; no firewall change.
