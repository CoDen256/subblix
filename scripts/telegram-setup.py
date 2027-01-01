"""Set up the Telegram bot on this machine: credentials, owner, service.

Run it as `telegram-setup`. Safe to run again to replace the token or owner;
the preferences chosen in the chat are stored elsewhere and are kept.
"""
import asyncio
import getpass
import hmac
import json
import os
import re
import secrets
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from telethon import TelegramClient, errors, events, utils
from telethon.sessions import MemorySession

CONFIG = Path(os.environ.get("TELEGRAM_CONFIG", "/var/lib/secrets/telegram.json"))
SERVICE = "telegram-ingest.service"
CODE_LIFETIME = 300

INTRO = """\
You need two things from Telegram:

  1. An API ID and API hash
     Open https://my.telegram.org, log in, choose "API development tools"
     and create an app. Any name will do.

  2. A bot token
     In Telegram, message @BotFather, send /newbot and follow the steps.
"""


# --- small helpers -----------------------------------------------------------

def printable(text):
    """Names come from Telegram users; don't let them control the terminal."""
    return "".join(c for c in text if c.isprintable()) or "(no name)"


def ask(prompt, pattern, current=None, hidden=False):
    read = getpass.getpass if hidden else input
    suffix = " [Enter keeps the current one]" if current else ""
    while True:
        value = read(f"{prompt}{suffix}: ").strip()
        if not value and current:
            return current
        if re.fullmatch(pattern, value):
            return value
        print("  That doesn't look right, please check and try again.")


def confirm(prompt):
    return input(f"{prompt} [Y/n] ").strip().lower() in ("", "y", "yes")


def load(path):
    try:
        return json.loads(path.read_text())
    except FileNotFoundError:
        return {}
    except ValueError:
        print(f"Ignoring {path}: it is damaged.")
        return {}


def save(path, text):
    """Replace the file in one step. It is never readable by anyone but root."""
    path.parent.mkdir(mode=0o750, parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".telegram-")   # mode 0600
    try:
        with os.fdopen(fd, "w") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        os.unlink(tmp)
        raise


def systemctl(*args):
    return subprocess.run(["systemctl", *args, SERVICE], capture_output=True).returncode == 0


def service_stays_up(seconds=8):
    systemctl("reset-failed")
    if not systemctl("restart"):
        return False
    pid = None
    for _ in range(seconds):
        time.sleep(1)
        shown = dict(line.split("=", 1) for line in subprocess.run(
            ["systemctl", "show", "-p", "ActiveState,MainPID", SERVICE],
            capture_output=True, text=True).stdout.splitlines())
        # A changed PID means it crashed and systemd started it again.
        if shown.get("ActiveState") != "active" or (pid and shown["MainPID"] != pid):
            return False
        pid = shown["MainPID"]
    return True


# --- talking to Telegram -----------------------------------------------------

async def sign_in(old):
    """Ask for credentials until Telegram accepts them."""
    while True:
        api_id = int(ask("API ID", r"\d{1,12}", str(old.get("api_id") or "")))
        api_hash = ask("API hash (hidden)", r"[0-9a-fA-F]{32}", old.get("api_hash"), hidden=True)
        token = ask("Bot token (hidden)", r"\d+:[\w-]{30,}", old.get("bot_token"), hidden=True)
        print("Checking with Telegram...")
        # In memory only: the service creates its own session.
        client = TelegramClient(MemorySession(), api_id, api_hash)
        client.parse_mode = None
        try:
            await client.connect()
            await client.sign_in(bot_token=token)
        except errors.ApiIdInvalidError:
            print("  Telegram rejected the API ID or hash. Let's try again.\n")
        except (errors.AccessTokenInvalidError, errors.AccessTokenExpiredError):
            print("  Telegram rejected the bot token. Let's try again.\n")
        except BaseException:
            await client.disconnect()
            raise
        else:
            return client, {"api_id": api_id, "api_hash": api_hash, "bot_token": token}
        await client.disconnect()
        old = {}


def matches(text, code):
    """True for the code itself, or for "/start CODE" as sent by the link."""
    word = (text or "").strip().removeprefix("/start").strip()
    return hmac.compare_digest(word.encode(), code.encode())


async def link_owner(client, username, lifetime=CODE_LIFETIME):
    """Find out who the owner is: whoever sends the code shown here."""
    while True:
        code = secrets.token_hex(4)
        found = asyncio.get_running_loop().create_future()

        async def on_message(event):
            if event.is_private and not found.done() and matches(event.raw_text, code):
                found.set_result(await event.get_sender())

        client.add_event_handler(on_message, events.NewMessage(incoming=True))
        print(f"\nNow link your account. Open this on your phone or PC and press Start:\n"
              f"\n    https://t.me/{username}?start={code}\n"
              f"\nor send this message to @{username}:  {code}\n"
              f"\nWaiting {lifetime // 60} minutes...")
        try:
            sender = await asyncio.wait_for(found, lifetime)
        except TimeoutError:
            print("The code has expired.")
            if confirm("Show a new one?"):
                continue
            raise SystemExit("Nothing was changed.")
        finally:
            client.remove_event_handler(on_message)

        name = printable(utils.get_display_name(sender))
        handle = f" (@{sender.username})" if sender.username else ""
        if confirm(f"Received from {name}{handle}. Is this you?"):
            return {"owner_id": sender.id, "owner_name": name}


async def configure(old):
    client, config = await sign_in(old)
    try:
        me = await client.get_me()
        print(f"Connected to @{me.username}.")
        if old.get("owner_id") and confirm(f"Keep {printable(old.get('owner_name', ''))} as the owner?"):
            config |= {"owner_id": old["owner_id"], "owner_name": old.get("owner_name", "")}
        else:
            config |= await link_owner(client, me.username)

        previous = CONFIG.read_text() if CONFIG.exists() else None
        save(CONFIG, json.dumps(config))
        print("Starting the bot...")
        if not await asyncio.to_thread(service_stays_up):
            if previous is None:
                CONFIG.unlink()
            else:
                save(CONFIG, previous)
            raise SystemExit("The bot did not start, so the previous configuration was restored.\n"
                             "See what happened with:  journalctl -u telegram-ingest -n 30")
        try:
            await client.send_message(
                config["owner_id"],
                "🎉 All set. Send me a film as a File and I'll put it in the inbox.\n\n"
                "⚙️ /settings changes how I behave, /help explains the rest.")
        except (errors.RPCError, ValueError):
            print("The bot is running, but couldn't message you. Send it /start in Telegram.")
    finally:
        try:
            await client.log_out()        # drop this temporary login
        except (errors.RPCError, ConnectionError):
            await client.disconnect()
    print(f"\nDone. Send a film to @{me.username}.")


def main():
    if os.geteuid() != 0:
        os.execvp("sudo", ["sudo", "--", sys.argv[0], *sys.argv[1:]])

    print(INTRO)
    old = load(CONFIG)
    # Two clients for one bot would compete for the messages.
    was_running = systemctl("is-active")
    if was_running:
        systemctl("stop")
    try:
        asyncio.run(configure(old))
    except (KeyboardInterrupt, EOFError):
        raise SystemExit("\nStopped.")
    except errors.FloodWaitError as e:
        raise SystemExit(f"Telegram asks to wait {e.seconds} seconds. Run this again after that.")
    except OSError as e:
        raise SystemExit(f"Could not reach Telegram: {e}")
    finally:
        if was_running and not systemctl("is-active"):
            systemctl("start")


if __name__ == "__main__":
    main()
