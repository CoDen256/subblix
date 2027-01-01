"""Telegram bot that saves the videos its owner sends into the media inbox.

Speaks MTProto (via Telethon) rather than the HTTP Bot API, because the latter
refuses to give bots anything over 20 MB.

Configuration comes from three places:
  - environment variables, set by modules/telegram.nix: what the bot may touch
  - telegram.json, written by `telegram-setup`: credentials and the owner
  - /settings in the chat, stored in SQLite: everyday preferences
"""
import asyncio
import collections
import json
import logging
import os
import re
import shutil
import signal
import sqlite3
import sys
import time
from pathlib import Path

from telethon import Button, TelegramClient, errors, events, functions, types

log = logging.getLogger("telegram-ingest")

GB = 1024 ** 3
CHUNK = 512 * 1024          # the most Telegram hands out per request
CHUNK_TIMEOUT = 180         # longer than the rate-limit waits Telethon sleeps
PANEL_EVERY = 5             # seconds between updates of the pinned message
PANEL_SETTLE = 1            # lets a burst of changes become one update
RETRY_DELAYS = [10, 30, 120, 600]
EXIT_BAD_CREDENTIALS = 78   # systemd is told not to restart on this one

VIDEO_EXTENSIONS = {
    ".mkv", ".mp4", ".avi", ".m4v", ".webm", ".mov", ".ts", ".m2ts", ".mts",
    ".wmv", ".mpg", ".mpeg", ".flv", ".vob", ".ogv", ".3gp", ".divx",
}
MIME_EXTENSIONS = {
    "video/mp4": ".mp4",
    "video/x-matroska": ".mkv",
    "video/matroska": ".mkv",
    "video/x-msvideo": ".avi",
    "video/avi": ".avi",
    "video/webm": ".webm",
    "video/quicktime": ".mov",
    "video/x-m4v": ".m4v",
    "video/mp2t": ".ts",
    "video/mpeg": ".mpg",
    "video/x-ms-wmv": ".wmv",
    "video/x-flv": ".flv",
    "video/3gpp": ".3gp",
    "video/ogg": ".ogv",
}

DEFAULT_SETTINGS = {
    "max_gb": 0,             # 0 = no limit
    "duplicates": "skip",    # or "keep"
    "progress": True,
    "delete_after": False,
    "detailed_logs": False,
    "folder": None,         # None = first folder in settings.nix
}
SIZE_CHOICES = [0, 1, 2, 4]


class PermanentError(Exception):
    """Trying again by itself won't help; tell the owner."""


# --- logging -----------------------------------------------------------------

class JournalFormatter(logging.Formatter):
    """Adds the severity prefix journald understands, for `journalctl -p`."""
    LEVELS = {logging.DEBUG: 7, logging.INFO: 6, logging.WARNING: 4, logging.ERROR: 3}

    def format(self, record):
        prefix = f"<{self.LEVELS.get(record.levelno, 3)}>"
        # Every line needs its own, or tracebacks lose their severity.
        return "\n".join(prefix + line for line in super().format(record).splitlines())


class RecentLines(logging.Handler):
    """Remembers the latest log lines for /logs in the chat."""

    def __init__(self):
        super().__init__()
        self.lines = collections.deque(maxlen=200)
        self.setFormatter(logging.Formatter("%(asctime)s %(message)s", "%H:%M:%S"))

    def emit(self, record):
        self.lines.append(self.format(record))

    def tail(self, count=30, limit=3500):      # a message holds 4096 characters
        return "\n".join(list(self.lines)[-count:])[-limit:]


recent = RecentLines()


def setup_logging():
    journal = logging.StreamHandler()
    journal.setFormatter(JournalFormatter("%(message)s"))
    logging.basicConfig(handlers=[journal, recent])


def set_log_detail(detailed):
    log.setLevel(logging.DEBUG if detailed else logging.INFO)
    # Telethon's own DEBUG level is a firehose of protocol internals.
    logging.getLogger("telethon").setLevel(logging.INFO if detailed else logging.WARNING)


# --- filenames ---------------------------------------------------------------

def is_video(message):
    if not message.document or message.sticker or message.gif:
        return False
    if message.video:
        return True
    mime = (message.file.mime_type or "").lower()
    ext = os.path.splitext(message.file.name or "")[1].lower()
    return mime.startswith("video/") or ext in VIDEO_EXTENSIONS


def clean_name(raw):
    """Make a name safe as a single path component, changing nothing else."""
    name = re.sub(r"[/\\\x00-\x1f\x7f]", "_", raw or "")
    # A leading dot would hide the file from the inbox sorter.
    return name.strip().lstrip(".").strip()


def choose_name(name, caption, mime, date, msg_id):
    base = clean_name(name)
    if not base:
        lines = (caption or "").strip().splitlines()
        base = clean_name(lines[0]) if lines else ""
    if not base:
        base = f"video_{date:%Y-%m-%d}_{msg_id}"

    stem, ext = os.path.splitext(base)
    if ext.lower() not in VIDEO_EXTENSIONS:
        # "Der Untergang 2004" or "Some.Film.2004": not a real extension.
        stem, ext = base, MIME_EXTENSIONS.get((mime or "").lower(), ".mp4")
    # Filesystems allow 255 bytes; leave room for a " (12)" suffix.
    room = 240 - len(ext.encode())
    stem = stem.encode()[:room].decode(errors="ignore")
    return stem + ext


def deliver(part, folder, name, keep_both):
    """Move a finished download into place. Never overwrites.

    os.link fails if the target exists, which a rename would silently replace.
    Returns the final path, or None if the name was taken and we should skip.
    """
    stem, ext = os.path.splitext(name)
    n = 1
    while True:
        target = Path(folder) / (name if n == 1 else f"{stem} ({n}){ext}")
        try:
            os.link(part, target)
        except FileExistsError:
            if not keep_both:
                return None
            n += 1
            continue
        os.unlink(part)
        return target


def human(size):
    return f"{size / GB:.1f} GB" if size >= GB else f"{size / 1024 ** 2:.0f} MB"


def time_left(seconds):
    minutes = round(seconds / 60)
    if minutes < 1:
        return "less than a minute left"
    if minutes < 60:
        return f"about {minutes} min left"
    return f"about {minutes // 60} h {minutes % 60} min left"


# --- persistent state --------------------------------------------------------

class Store:
    """The queue and the chat settings."""

    def __init__(self, path):
        self.db = sqlite3.connect(path, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS jobs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                msg_id INTEGER UNIQUE NOT NULL,
                name TEXT NOT NULL,
                size INTEGER NOT NULL,
                folder TEXT NOT NULL,
                -- waiting, downloading, done, failed, cancelled
                state TEXT NOT NULL DEFAULT 'waiting',
                attempts INTEGER NOT NULL DEFAULT 0,
                not_before REAL NOT NULL DEFAULT 0,
                status_msg INTEGER
            );
            CREATE TABLE IF NOT EXISTS kv (key TEXT PRIMARY KEY, value TEXT);
        """)

    def get(self, key, default=None):
        row = self.db.execute("SELECT value FROM kv WHERE key=?", (key,)).fetchone()
        return json.loads(row["value"]) if row else default

    def set(self, key, value):
        self.db.execute("REPLACE INTO kv VALUES (?, ?)", (key, json.dumps(value)))

    def settings(self):
        return {k: self.get(f"setting:{k}", v) for k, v in DEFAULT_SETTINGS.items()}

    def set_setting(self, key, value):
        self.set(f"setting:{key}", value)

    def add(self, msg_id, name, size, folder):
        """Returns the new job id, or None if this message is already known."""
        cur = self.db.execute(
            "INSERT OR IGNORE INTO jobs (msg_id, name, size, folder) VALUES (?,?,?,?)",
            (msg_id, name, size, folder))
        return cur.lastrowid if cur.rowcount else None

    def job(self, job_id):
        return self.db.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()

    def update(self, job_id, **fields):
        sets = ", ".join(f"{k}=?" for k in fields)
        self.db.execute(f"UPDATE jobs SET {sets} WHERE id=?", (*fields.values(), job_id))

    def active(self):
        return self.db.execute(
            "SELECT * FROM jobs WHERE state IN ('waiting','downloading') ORDER BY id").fetchall()

    def recover(self):
        """After a restart nothing is really downloading any more."""
        self.db.execute(
            "UPDATE jobs SET state='waiting', not_before=0 WHERE state IN ('waiting','downloading')")
        # Old rows only serve to recognise a message delivered twice.
        self.db.execute(
            "DELETE FROM jobs WHERE state IN ('done','cancelled') "
            "AND id < (SELECT MAX(id) FROM jobs) - 500")

    def forget_jobs(self):
        self.db.execute("DELETE FROM jobs")


# --- the bot -----------------------------------------------------------------

class Bot:
    def __init__(self, client, store, owner, folders, staging, min_free, trigger=None, inbox=None):
        self.client = client
        self.store = store
        self.owner = owner
        self.folders = folders
        self.staging = Path(staging)
        self.min_free = min_free
        self.trigger = trigger
        self.inbox = inbox
        self.wake = asyncio.Event()
        self.unacknowledged = set()   # jobs whose first reply isn't sent yet
        self.running = None           # (job id, task)
        self.received = 0             # bytes of the running download
        self.began = 0.0              # when the running download started
        self.note_task = None         # marks a video's message as downloading
        self.panel_wake = asyncio.Event()
        self.panel_shown = None       # text currently in the pinned message
        self.strangers = set()

    # -- helpers --

    def part(self, job_id):
        return self.staging / f"{job_id}.part"

    def default_folder(self):
        chosen = self.store.settings()["folder"]
        return chosen if chosen in self.folders else self.folders[0]

    def spare_bytes(self, ignore_queue=False):
        """Free space beyond the reserve and beyond what is already promised."""
        spare = shutil.disk_usage(self.staging).free - self.min_free
        if not ignore_queue:
            spare -= sum(j["size"] for j in self.store.active())
            if self.running:
                spare += self.received       # already on disk, so counted twice
        return spare

    async def say(self, text, **kwargs):
        """Send a message. A chat problem must never lose a download."""
        try:
            return await self.client.send_message(self.owner, text, **kwargs)
        except (errors.RPCError, ConnectionError) as e:
            log.warning("Could not send a message: %s", type(e).__name__)

    async def edit(self, msg_id, text, buttons=None):
        if not msg_id:
            return
        try:
            await self.client.edit_message(self.owner, msg_id, text, buttons=buttons)
        except errors.MessageNotModifiedError:
            pass
        except (errors.RPCError, ConnectionError) as e:
            log.warning("Could not edit a message: %s", type(e).__name__)

    async def remove(self, msg_id):
        try:
            await self.client.delete_messages(self.owner, [msg_id])
            return True
        except (errors.RPCError, ConnectionError) as e:
            log.warning("Could not delete a message: %s", type(e).__name__)
            return False

    def job_buttons(self, job):
        rows = []
        if len(self.folders) > 1:
            for i, folder in enumerate(self.folders):
                mark = "● " if folder == job["folder"] else ""
                rows.append([Button.inline(mark + Path(folder).name, f"to:{job['id']}:{i}")])
        rows.append([Button.inline("✖️ Cancel", f"cancel:{job['id']}")])
        return rows

    def job_text(self, job):
        state = "⬇️ Downloading" if job["state"] == "downloading" else "⏳ Queued"
        return f"{state} ({human(job['size'])})\n{job['name']}"

    # -- the pinned message --

    def panel_text(self, jobs):
        """Progress and queue. Telegram shows the first line above the chat."""
        now = next((j for j in jobs if self.running and j["id"] == self.running[0]), None)
        waiting = [j for j in jobs if j is not now]
        lines = []
        if now:
            size = max(now["size"], 1)
            tenths = 10 * self.received // size
            lines += [f"⬇️ {100 * self.received // size}% · {now['name']}", "",
                      "▰" * tenths + "▱" * (10 - tenths),
                      f"💾 {human(self.received)} of {human(size)}"]
            took = time.monotonic() - self.began
            if self.received and took > 2:
                speed = self.received / took
                lines.append(f"⚡ {speed / 1024 ** 2:.1f} MB/s, {time_left((size - self.received) / speed)}")
        elif waiting:
            lines.append(f"⏳ Waiting to start · {waiting[0]['name']}")
            waiting = waiting[1:]
        if waiting:
            lines += ["", "⏳ Next:"]
            lines += [f"• {j['name']} ({human(j['size'])})" for j in waiting[:5]]
            if len(waiting) > 5:
                lines.append(f"and {len(waiting) - 5} more")
        return "\n".join(lines)

    async def sync_panel(self):
        """Bring the pinned message up to date. Returns whether there is one."""
        jobs = self.store.active()
        panel = self.store.get("panel")
        if not jobs or not self.store.settings()["progress"]:
            if panel:
                await self.remove(panel)          # deleting it also unpins it
                self.store.set("panel", None)
            self.panel_shown = None
            return False

        text = self.panel_text(jobs)
        buttons = None
        if self.running:
            buttons = [[Button.inline("✖️ Cancel this download", f"cancel:{self.running[0]}")]]
        if panel:
            if text == self.panel_shown:
                return True
            try:
                await self.client.edit_message(self.owner, panel, text, buttons=buttons)
            except errors.MessageNotModifiedError:
                pass
            except errors.MessageIdInvalidError:
                panel = None                      # the owner deleted it
            self.panel_shown = text
        if not panel:
            sent = await self.say(text, buttons=buttons, silent=True)
            if sent:
                self.store.set("panel", sent.id)
                self.panel_shown = text
                notice = await self.client.pin_message(self.owner, sent.id, notify=False)
                if notice:
                    await self.remove(notice.id)  # "subblix pinned a message"
        return True

    async def keep_panel(self):
        """The only place that touches the pinned message, so edits can't race."""
        while True:
            self.panel_wake.clear()
            try:
                live = await self.sync_panel()
            except Exception as e:
                # Only cosmetic: it must never get in the way of a download.
                log.warning("Could not update the pinned message: %s", type(e).__name__)
                live = True
            try:
                await asyncio.wait_for(self.panel_wake.wait(), PANEL_EVERY if live else None)
            except TimeoutError:
                continue
            await asyncio.sleep(PANEL_SETTLE)

    # -- incoming messages --

    def is_owner(self, event):
        """Strangers get no reply at all, so the bot looks dead to them."""
        if event.sender_id == self.owner:
            return True
        # Once per account, so nobody can flood the log.
        if event.sender_id not in self.strangers and len(self.strangers) < 1000:
            self.strangers.add(event.sender_id)
            log.warning("Ignoring account %s, which is not the owner", event.sender_id)
        return False

    async def on_message(self, event):
        if not self.is_owner(event) or not event.is_private:
            return
        message = event.message
        if message.document or message.media and not message.web_preview:
            if is_video(message):
                await self.accept(message)
            else:
                log.info("Refused message %s: not a video", message.id)
                await self.say("🎬 I only accept video files.", reply_to=message.id)
            return
        command = (message.raw_text or "").split(maxsplit=1)[:1]
        known = command and command[0] in ("/settings", "/status", "/logs", "/help", "/start")
        log.debug("Message %s: %s", message.id, command[0] if known else "text")
        if command == ["/settings"]:
            await self.say(self.settings_text(), buttons=self.settings_buttons())
        elif command == ["/status"]:
            await self.say(self.status_text())
        elif command == ["/logs"]:
            await self.say(recent.tail() or "Nothing has been logged yet.")
        else:
            await self.say(self.help_text())

    async def accept(self, message):
        # No `await` before the job is stored: two videos arriving together
        # must not both claim the same free space.
        size = message.file.size
        name = choose_name(message.file.name, message.raw_text, message.file.mime_type,
                           message.date, message.id)
        settings = self.store.settings()
        folder = self.default_folder()

        refusal = None
        spare = self.spare_bytes()
        log.debug("Message %s: video, name=%r type=%s size=%s, will be named %r; %s available",
                  message.id, message.file.name, message.file.mime_type, size, name,
                  human(max(spare, 0)))
        if settings["max_gb"] and size > settings["max_gb"] * GB:
            refusal = (f"Too big: {human(size)}, and the limit is {settings['max_gb']} GB. "
                       "Change it in /settings.")
        elif size > spare:
            refusal = (f"Not enough disk space: this needs {human(size)}, "
                       f"{human(max(spare, 0))} is available.")
        elif settings["duplicates"] == "skip":
            queued = any(j["name"] == name and j["folder"] == folder
                         and j["msg_id"] != message.id for j in self.store.active())
            if queued or os.path.lexists(Path(folder) / name):
                refusal = (f"Skipped, there is already a file called\n{name}\n"
                           "To keep both, change Duplicates in /settings.")
        if refusal:
            log.info("Refused %s: %s", name, refusal.splitlines()[0])
            await self.say(f"⚠️ {refusal}", reply_to=message.id)
            return

        job_id = self.store.add(message.id, name, size, folder)
        if job_id is None:
            log.debug("Message %s was delivered twice, ignoring it", message.id)
            return
        log.info("[%s] Queued %s (%s) for %s, %d in the queue",
                 job_id, name, human(size), folder, len(self.store.active()))
        self.unacknowledged.add(job_id)
        try:
            job = self.store.job(job_id)
            sent = await self.say(self.job_text(job), buttons=self.job_buttons(job),
                                  reply_to=message.id)
            if sent:
                self.store.update(job_id, status_msg=sent.id)
        finally:
            self.unacknowledged.discard(job_id)
            self.wake.set()
            self.panel_wake.set()

    # -- buttons --

    async def on_button(self, event):
        if not self.is_owner(event):
            return
        log.debug("Button pressed: %r", event.data)
        action, *args = event.data.decode(errors="replace").split(":")
        answer = None
        try:
            if action == "set":
                self.change_setting(*args)
                await self.edit(event.message_id, self.settings_text(), self.settings_buttons())
            elif action == "cancel":
                answer = await self.cancel(int(args[0]))
            elif action == "retry":
                answer = await self.retry(int(args[0]))
            elif action == "to":
                answer = await self.redirect(int(args[0]), int(args[1]))
        except (ValueError, IndexError, TypeError):
            answer = "That button is out of date."
        try:
            await event.answer(answer)
        except (errors.RPCError, ConnectionError):
            pass                          # only stops the button's spinner

    async def cancel(self, job_id):
        job = self.store.job(job_id)
        if not job or job["state"] not in ("waiting", "downloading"):
            return "Nothing to cancel."
        self.store.update(job_id, state="cancelled")
        log.info("[%s] Cancelled by the owner: %s", job_id, job["name"])
        if self.running and self.running[0] == job_id:
            self.running[1].cancel()      # the worker removes the partial file
        else:
            self.part(job_id).unlink(missing_ok=True)
        self.panel_wake.set()
        await self.drop_note(job_id)
        await self.edit(job["status_msg"], f"🚫 Cancelled\n{job['name']}")
        return "Cancelled."

    async def retry(self, job_id):
        job = self.store.job(job_id)
        if not job or job["state"] != "failed":
            return "Nothing to retry."
        self.store.update(job_id, state="waiting", attempts=0, not_before=0)
        log.info("[%s] Retry requested: %s", job_id, job["name"])
        job = self.store.job(job_id)
        await self.edit(job["status_msg"], self.job_text(job), self.job_buttons(job))
        self.wake.set()
        self.panel_wake.set()
        return "Trying again."

    async def redirect(self, job_id, index):
        job = self.store.job(job_id)
        if not job or job["state"] not in ("waiting", "downloading"):
            return "Too late to change the folder."
        if not 0 <= index < len(self.folders):
            return "That button is out of date."
        # Read again when the download finishes, so this works mid-download.
        self.store.update(job_id, folder=self.folders[index])
        log.info("[%s] Destination changed to %s", job_id, self.folders[index])
        job = self.store.job(job_id)
        await self.edit(job["status_msg"], self.job_text(job), self.job_buttons(job))
        return f"Will be saved to {Path(self.folders[index]).name}."

    # -- texts and settings --

    def help_text(self):
        return ("🎬 Send me a video and I'll save it to the server.\n\n"
                "📎 Send it as a File, not as a Video, otherwise Telegram may compress it. "
                "If the file has no proper name, put the film's title and year in the caption.\n\n"
                "📊 /status - what's downloading, and free space\n"
                "⚙️ /settings - change how I behave\n"
                "📜 /logs - what I've been doing lately")

    def status_text(self):
        jobs = self.store.active()
        lines = [self.panel_text(jobs) or "😴 Nothing is downloading."]
        lines.append(f"💾 Space available for new films: {human(max(self.spare_bytes(), 0))}")
        return "\n\n".join(lines)

    def settings_text(self):
        return f"⚙️ Settings\n\n📂 Saving to: {self.default_folder()}\nTap a button to change it."

    def settings_buttons(self):
        s = self.store.settings()
        rows = [
            [Button.inline(f"📏 Size limit: {s['max_gb']} GB" if s["max_gb"] else "📏 Size limit: none",
                           "set:max_gb")],
            [Button.inline("👯 Duplicates: " + ("keep both" if s["duplicates"] == "keep" else "skip"),
                           "set:duplicates")],
            [Button.inline("📌 Pin live progress: " + ("on" if s["progress"] else "off"),
                           "set:progress")],
            [Button.inline("🧹 Delete my message when done: " + ("on" if s["delete_after"] else "off"),
                           "set:delete_after")],
            [Button.inline("🔍 Detailed logs: " + ("on" if s["detailed_logs"] else "off"),
                           "set:detailed_logs")],
        ]
        if len(self.folders) > 1:
            rows.append([Button.inline(f"📂 Folder: {Path(self.default_folder()).name}",
                                       "set:folder")])
        return rows

    def change_setting(self, key):
        s = self.store.settings()
        if key == "max_gb":
            at = SIZE_CHOICES.index(s[key]) if s[key] in SIZE_CHOICES else -1
            value = SIZE_CHOICES[(at + 1) % len(SIZE_CHOICES)]
        elif key == "duplicates":
            value = "keep" if s[key] == "skip" else "skip"
        elif key in ("progress", "delete_after", "detailed_logs"):
            value = not s[key]
        elif key == "folder":
            at = self.folders.index(self.default_folder())
            value = self.folders[(at + 1) % len(self.folders)]
        else:
            raise ValueError(key)
        self.store.set_setting(key, value)
        if key == "detailed_logs":
            set_log_detail(value)
        log.info("Setting %s changed from %s to %s", key, s[key], value)
        self.panel_wake.set()

    # -- downloading --

    def recover(self):
        self.store.recover()
        for leftover in self.staging.glob("*.part"):
            log.info("Removing unfinished download %s (%s)",
                     leftover.name, human(leftover.stat().st_size))
            leftover.unlink()
        for job in self.store.active():
            log.info("[%s] Still in the queue: %s (%s)",
                     job["id"], job["name"], human(job["size"]))

    def next_job(self):
        """The first job that may start, and how long to wait if there is none."""
        jobs = [j for j in self.store.active() if j["id"] not in self.unacknowledged]
        now = time.time()
        for job in jobs:
            if job["not_before"] <= now:
                return job, None
        return None, min((j["not_before"] - now for j in jobs), default=None)

    async def work(self):
        while True:
            self.wake.clear()
            job, delay = self.next_job()
            if job is None:
                try:
                    await asyncio.wait_for(self.wake.wait(), delay)
                except TimeoutError:
                    pass
                continue
            await self.run(job)

    async def run(self, job):
        job_id = job["id"]
        self.received = 0
        self.store.update(job_id, state="downloading")
        log.info("[%s] Downloading %s (%s), attempt %d",
                 job_id, job["name"], human(job["size"]), job["attempts"] + 1)
        task = asyncio.create_task(self.process(job_id))
        self.running = (job_id, task)
        self.began = time.monotonic()
        self.panel_wake.set()
        try:
            await task
        except asyncio.CancelledError:
            if self.store.job(job_id)["state"] != "cancelled":
                raise                     # the whole service is stopping
        except ConnectionError:
            # An outage isn't the file's fault, so it doesn't use up a retry.
            # If Telethon gives up reconnecting, main() exits and systemd
            # restarts us with the queue intact.
            log.warning("[%s] Connection lost at %s of %s, will start over",
                        job_id, human(self.received), human(job["size"]))
            self.postpone(job_id, 10)
        except errors.FloodWaitError as e:
            log.warning("[%s] Telegram asked us to wait %s seconds", job_id, e.seconds)
            self.postpone(job_id, e.seconds + 1)
        except PermanentError as e:
            await self.fail(job_id, str(e))
        except Exception as e:
            attempts = job["attempts"] + 1
            log.warning("[%s] Attempt %d failed at %s of %s: %r", job_id, attempts,
                        human(self.received), human(job["size"]), e)
            log.debug("[%s] Details", job_id, exc_info=True)
            if attempts > len(RETRY_DELAYS):
                await self.fail(job_id, f"{type(e).__name__}: {e}")
            else:
                self.store.update(job_id, attempts=attempts)
                self.postpone(job_id, RETRY_DELAYS[attempts - 1])
        finally:
            self.running = None
            self.received = 0
            self.panel_wake.set()
            self.part(job_id).unlink(missing_ok=True)

    def postpone(self, job_id, seconds):
        if self.store.job(job_id)["state"] == "downloading":
            self.store.update(job_id, state="waiting", not_before=time.time() + seconds)
            log.info("[%s] Next attempt in %s seconds", job_id, seconds)

    async def fail(self, job_id, reason):
        job = self.store.job(job_id)
        if job["state"] != "downloading":
            return                        # cancelled in the meantime
        self.store.update(job_id, state="failed")
        log.error("[%s] Gave up on %s: %s", job_id, job["name"], reason)
        await self.drop_note(job_id)
        sent = await self.say(f"❌ Download failed\n{job['name']}\n\n{reason}", reply_to=job["msg_id"],
                              buttons=[[Button.inline("🔄 Retry", f"retry:{job_id}")]])
        if sent:
            if job["status_msg"]:
                await self.remove(job["status_msg"])
            self.store.update(job_id, status_msg=sent.id)

    async def process(self, job_id):
        job = self.store.job(job_id)
        # Ask for the message again: the download link inside it expires.
        message = await self.client.get_messages(self.owner, ids=job["msg_id"])
        if not message or not message.document:
            raise PermanentError("The video is no longer in the chat. Please send it again.")
        if job["size"] > self.spare_bytes(ignore_queue=True):
            raise PermanentError("Not enough disk space left.")

        # In the background: a rate-limited edit must not stall the download.
        self.note_task = asyncio.create_task(
            self.edit(job["status_msg"], self.job_text(job), self.job_buttons(job)))
        part = self.part(job_id)
        self.began = time.monotonic()
        with open(part, "wb") as f:
            await self.fetch(message, f, job)
            f.flush()
            await asyncio.to_thread(os.fsync, f.fileno())
        if self.received != job["size"]:
            raise OSError(f"got {self.received} bytes instead of {job['size']}")
        took = max(time.monotonic() - self.began, 0.001)
        log.info("[%s] Download complete: %s in %.0f s (%.1f MB/s), size verified",
                 job_id, human(self.received), took, self.received / took / 1024 ** 2)

        # From here to the state update there is no `await`, so a Cancel press
        # can't land between the file appearing and us recording it.
        job = self.store.job(job_id)
        folder = job["folder"] if job["folder"] in self.folders else self.folders[0]
        settings = self.store.settings()
        target = deliver(part, folder, job["name"], settings["duplicates"] == "keep")
        self.store.update(job_id, state="done")
        if target and self.trigger and folder == self.inbox:
            try:
                Path(self.trigger).write_text(str(time.time()))
                log.info("[%s] Asked for the inbox to be sorted", job_id)
            except OSError as e:
                log.warning("Could not start sorting, the timer will do it: %s", e)

        await self.drop_note(job_id)
        await self.report(job, target, settings)

    async def report(self, job, target, settings):
        if not target:
            log.info("[%s] Skipped, the name is taken: %s", job["id"], job["name"])
            await self.say(f"⚠️ Skipped, a file with this name appeared meanwhile\n{job['name']}",
                           reply_to=job["msg_id"])
        else:
            log.info("[%s] Saved %s", job["id"], target)
            delete = settings["delete_after"]
            sent = await self.say(f"✅ Saved ({human(job['size'])})\n{target}",
                                  reply_to=None if delete else job["msg_id"])
            if delete and sent and not await self.remove(job["msg_id"]):
                await self.say("⚠️ I couldn't delete your message.", reply_to=job["msg_id"])
        if job["status_msg"]:
            await self.remove(job["status_msg"])

    async def fetch(self, message, f, job):
        chunks = self.client.iter_download(message, request_size=CHUNK, file_size=job["size"])
        chunks = chunks.__aiter__()
        logged = 0
        while True:
            try:
                chunk = await asyncio.wait_for(chunks.__anext__(), CHUNK_TIMEOUT)
            except StopAsyncIteration:
                return
            f.write(chunk)
            self.received += len(chunk)
            tenth = 10 * self.received // max(job["size"], 1)
            if logged < tenth < 10:
                logged = tenth
                log.info("[%s] %d%% (%s of %s)", job["id"], 10 * tenth,
                         human(self.received), human(job["size"]))

    async def drop_note(self, job_id):
        """Make sure a late "Downloading" can't overwrite the final message."""
        if self.running and self.running[0] != job_id:
            return
        if self.note_task:
            self.note_task.cancel()
            await asyncio.wait([self.note_task])
            self.note_task = None


# --- startup -----------------------------------------------------------------

def prepare_session(store, state_dir, bot_id):
    """Message ids belong to one bot, so a different bot starts afresh."""
    if store.get("bot_id") != bot_id:
        for f in state_dir.glob("bot.session*"):
            f.unlink()
        store.forget_jobs()
        store.set("panel", None)
        store.set("bot_id", bot_id)
    return str(state_dir / "bot.session")


async def main():
    setup_logging()

    creds = json.loads((Path(os.environ["CREDENTIALS_DIRECTORY"]) / "telegram.json").read_text())
    state_dir = Path(os.environ["STATE_DIRECTORY"])
    store = Store(state_dir / "bot.db")
    set_log_detail(store.settings()["detailed_logs"])
    session = prepare_session(store, state_dir, creds["bot_token"].split(":")[0])

    client = TelegramClient(session, creds["api_id"], creds["api_hash"], catch_up=True)
    client.parse_mode = None              # or My_Film_2004 loses its underscores
    bot = Bot(
        client, store, creds["owner_id"],
        folders=json.loads(os.environ["FOLDERS"]),
        staging=os.environ["STAGING_DIR"],
        min_free=int(os.environ["MIN_FREE_GB"]) * GB,
        trigger=os.environ.get("SORT_TRIGGER"),
        inbox=os.environ.get("INBOX"),
    )
    log.info("Starting. Folders: %s. Keeping %s free, %s available. Settings: %s",
             ", ".join(bot.folders), human(bot.min_free), human(max(bot.spare_bytes(), 0)),
             json.dumps(store.settings()))
    bot.recover()

    # Before connecting, so videos sent while we were off aren't missed.
    client.add_event_handler(bot.on_message, events.NewMessage(incoming=True))
    client.add_event_handler(bot.on_button, events.CallbackQuery())

    # Disconnecting properly saves our place in the message stream, which is
    # what lets us catch up on videos sent while the service is stopped.
    loop = asyncio.get_running_loop()
    loop.add_signal_handler(signal.SIGTERM, asyncio.current_task().cancel)
    try:
        return await serve(client, bot, creds["bot_token"])
    except asyncio.CancelledError:
        log.info("Stopping")
        return 0
    finally:
        await client.disconnect()


async def serve(client, bot, token):
    try:
        await client.start(bot_token=token)
    except (errors.AccessTokenInvalidError, errors.AccessTokenExpiredError,
            errors.ApiIdInvalidError) as e:
        log.error("Telegram rejected the credentials (%s). Run telegram-setup again.",
                  type(e).__name__)
        return EXIT_BAD_CREDENTIALS
    except errors.FloodWaitError as e:
        log.error("Telegram wants us to wait %s seconds before logging in", e.seconds)
        await asyncio.sleep(e.seconds)
        return 1
    except ConnectionError as e:
        log.error("No connection: %s", e)
        return 1

    try:
        await client(functions.bots.SetBotCommandsRequest(
            scope=types.BotCommandScopeDefault(), lang_code="", commands=[
                types.BotCommand("status", "Downloads and free space"),
                types.BotCommand("settings", "Change how I behave"),
                types.BotCommand("logs", "Recent activity"),
                types.BotCommand("help", "How to use me"),
            ]))
    except errors.RPCError as e:
        log.warning("Could not set the command menu: %s", type(e).__name__)

    me = await client.get_me()
    log.info("Connected as @%s, ready for videos", me.username)
    worker = asyncio.create_task(bot.work())
    listener = asyncio.create_task(client.run_until_disconnected())
    panel = asyncio.create_task(bot.keep_panel())
    try:
        done, _ = await asyncio.wait({worker, listener}, return_when=asyncio.FIRST_COMPLETED)
    finally:
        worker.cancel()
        listener.cancel()
        panel.cancel()
        await asyncio.gather(worker, listener, panel, return_exceptions=True)
    for task in done:
        task.result()                     # raises if it crashed
    log.error("Disconnected from Telegram")
    return 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
