"""Runs the real bot logic against a fake Telegram client.

    nix build .#checks.x86_64-linux.telegram-unit
"""
import asyncio
import importlib.util
import json
import os
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import mock

from telethon import errors

SCRIPTS = Path(os.environ.get("SCRIPTS", Path(__file__).parent.parent / "scripts"))


def load(name):
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


bot = load("telegram-ingest")
setup = load("telegram-setup")
OWNER = 42
DATE = datetime(2026, 12, 30)


def video(msg_id=1, name="Film.2004.mkv", data=b"x" * 1000, mime="video/x-matroska",
          text="", as_video=False, **extra):
    fields = dict(id=msg_id, document=True, media=True, sticker=None, gif=None, web_preview=None,
                  video=as_video, raw_text=text, date=DATE, data=data,
                  file=NS(name=name, mime_type=mime, size=len(data)))
    return NS(**fields | extra)


class FakeClient:
    def __init__(self):
        self.messages = {}
        self.sent, self.edits, self.deleted, self.pinned = [], [], [], []
        self.chunk = 100
        self.fail = []            # exceptions to raise, one per download
        self.gate = None          # when set, downloads pause after one chunk
        self.started = asyncio.Event()

    async def send_message(self, to, text, buttons=None, reply_to=None, silent=None):
        self.sent.append(NS(id=1000 + len(self.sent), to=to, text=text, buttons=buttons))
        return self.sent[-1]

    async def pin_message(self, to, msg_id, notify):
        self.pinned.append(msg_id)
        return NS(id=9000 + len(self.pinned))

    async def edit_message(self, to, msg_id, text, buttons=None):
        if msg_id in self.deleted:
            raise errors.MessageIdInvalidError(None)
        self.edits.append((msg_id, text))

    async def delete_messages(self, to, ids):
        self.deleted += ids

    async def get_messages(self, to, ids):
        return self.messages.get(ids)

    async def iter_download(self, message, request_size, file_size):
        if self.fail:
            raise self.fail.pop(0)
        for i in range(0, len(message.data), self.chunk):
            yield message.data[i:i + self.chunk]
            self.started.set()
            if self.gate:
                await self.gate.wait()


class Names(unittest.TestCase):
    def name(self, name=None, caption="", mime="video/mp4"):
        return bot.choose_name(name, caption, mime, DATE, 7)

    def test_original_name_is_untouched(self):
        for n in ("Der.Untergang.2004.1080p.mkv", "@Chan My_Film (2004) [x].MKV", "Ås — ü.mp4"):
            self.assertEqual(self.name(n), n)

    def test_fallbacks(self):
        self.assertEqual(self.name(None, "Der Untergang 2004\nmore"), "Der Untergang 2004.mp4")
        self.assertEqual(self.name("Some.Film.2004", mime="video/x-matroska"), "Some.Film.2004.mkv")
        self.assertEqual(self.name(), "video_2026-12-30_7.mp4")

    def test_hostile_names_stay_in_the_folder(self):
        for n in ("../../etc/passwd.mkv", "/etc/x.mkv", "..\\x.mkv", "a\x00b\n.mkv", "...", ".hid.mkv"):
            result = self.name(n)
            self.assertEqual(os.path.basename(result), result)
            self.assertFalse(result.startswith("."), result)
            self.assertNotIn("\x00", result)

    def test_long_names_fit(self):
        result = self.name("ü" * 400 + ".mkv")
        self.assertLess(len(result.encode()), 250)
        self.assertTrue(result.endswith(".mkv"))

    def test_is_video(self):
        self.assertTrue(bot.is_video(video(as_video=True, name=None, mime="video/mp4")))
        self.assertTrue(bot.is_video(video(mime="application/octet-stream")))
        self.assertFalse(bot.is_video(video(name="a.pdf", mime="application/pdf")))
        self.assertFalse(bot.is_video(video(gif=True)))
        self.assertFalse(bot.is_video(video(document=None)))


class Flow(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for d in ("inbox", "other", "staging"):
            (self.root / d).mkdir()
        self.inbox = self.root / "inbox"
        self.free = 100 * bot.GB
        patch = mock.patch.object(bot.shutil, "disk_usage", lambda _: NS(free=self.free))
        patch.start()
        self.addCleanup(patch.stop)
        self.workers = []
        self.make([str(self.inbox)])

    async def asyncTearDown(self):
        await self.stop()

    def make(self, folders):
        self.client = FakeClient()
        self.store = bot.Store(self.root / "bot.db")
        self.addCleanup(self.store.db.close)
        self.bot = bot.Bot(self.client, self.store, OWNER, folders, self.root / "staging",
                           20 * bot.GB, self.root / "sort-now", str(self.inbox))
        self.bot.recover()

    def start(self):
        self.workers.append(asyncio.create_task(self.bot.work()))

    async def stop(self):
        for w in self.workers:
            w.cancel()
        await asyncio.gather(*self.workers, return_exceptions=True)
        self.workers = []

    async def send(self, message, sender=OWNER, private=True):
        self.client.messages[message.id] = message
        await self.bot.on_message(NS(is_private=private, sender_id=sender, message=message))

    async def press(self, data, sender=OWNER):
        event = NS(sender_id=sender, data=data.encode(), message_id=5, answer=mock.AsyncMock())
        await self.bot.on_button(event)
        return event.answer.await_args and event.answer.await_args.args[0]

    async def until(self, condition):
        async with asyncio.timeout(5):
            while not condition():
                await asyncio.sleep(0.005)

    def state(self, job=1):
        return self.store.job(job)["state"]

    def files(self, d="inbox"):
        return sorted(p.name for p in (self.root / d).iterdir())

    async def finish(self, job=1, state="done"):
        await self.until(lambda: self.state(job) == state and self.bot.running is None)

    async def test_download(self):
        self.start()
        await self.send(video(data=bytes(range(256)) * 10))
        await self.finish()
        self.assertEqual((self.inbox / "Film.2004.mkv").read_bytes(), bytes(range(256)) * 10)
        self.assertEqual(self.files("staging"), [])
        self.assertTrue((self.root / "sort-now").exists())
        self.assertIn(str(self.inbox / "Film.2004.mkv"), self.client.sent[-1].text)
        self.assertNotIn(1, self.client.deleted)

    async def panel_during_download(self):
        """Two videos sent, the first one stuck at 10%, pinned message shown."""
        for name in ("PANEL_EVERY", "PANEL_SETTLE"):
            patch = mock.patch.object(bot, name, 0.01)
            patch.start()
            self.addCleanup(patch.stop)
        self.client.gate = asyncio.Event()
        self.workers.append(asyncio.create_task(self.bot.keep_panel()))
        self.start()
        await self.send(video())
        await self.send(video(2, "B.mkv"))
        await self.until(lambda: any(t.startswith("⬇️ 10% · Film.2004.mkv") for t in self.panel_texts()))
        return self.store.get("panel")

    def panel_texts(self):
        panel = self.store.get("panel")
        return ([m.text for m in self.client.sent if m.id == panel]
                + [text for msg_id, text in self.client.edits if msg_id == panel])

    async def test_pinned_progress(self):
        panel = await self.panel_during_download()
        self.assertEqual(self.client.pinned, [panel])
        self.assertIn(9001, self.client.deleted)         # the "pinned" notice
        self.assertIn("B.mkv", self.panel_texts()[-1])
        self.client.gate.set()
        await self.finish(2)
        await self.until(lambda: self.store.get("panel") is None)
        self.assertIn(panel, self.client.deleted)
        self.assertEqual(self.client.pinned, [panel])    # one for the whole queue

    async def test_pinned_progress_moves_on_after_cancel(self):
        await self.panel_during_download()
        await self.press("cancel:1")
        await self.until(lambda: "10% · B.mkv" in self.panel_texts()[-1])
        self.assertNotIn("Film.2004", self.panel_texts()[-1])

    async def test_pinned_progress_returns_if_deleted(self):
        panel = await self.panel_during_download()
        self.client.deleted.append(panel)
        await self.send(video(3, "C.mkv"))               # changes the text
        await self.until(lambda: len(self.client.pinned) == 2)
        self.assertNotEqual(self.store.get("panel"), panel)

    async def test_pinned_progress_can_be_switched_off(self):
        panel = await self.panel_during_download()
        await self.press("set:progress")
        await self.until(lambda: panel in self.client.deleted)
        self.client.gate.set()
        await self.finish(2)
        self.assertEqual(self.client.pinned, [panel])

    async def test_pinned_progress_is_cleaned_up_after_a_restart(self):
        self.store.set("panel", 77)
        self.workers.append(asyncio.create_task(self.bot.keep_panel()))
        await self.until(lambda: 77 in self.client.deleted)

    async def test_pinning_problems_do_not_stop_downloads(self):
        self.client.pin_message = mock.AsyncMock(side_effect=RuntimeError)
        await self.panel_during_download()
        self.client.gate.set()
        await self.finish(2)
        self.assertEqual(self.files(), ["B.mkv", "Film.2004.mkv"])

    def test_time_left(self):
        self.assertEqual([bot.time_left(s) for s in (5, 130, 3900)],
                         ["less than a minute left", "about 2 min left", "about 1 h 5 min left"])

    async def test_log_tells_the_whole_story(self):
        self.start()
        with self.assertLogs(bot.log, "INFO") as logs:
            await self.send(video())
            await self.finish()
        text = "\n".join(logs.output)
        for step in ("Queued Film.2004.mkv", "Downloading", "50%", "size verified", "Saved"):
            self.assertIn(step, text)

    async def test_logs_command_and_detail_setting(self):
        self.addCleanup(bot.set_log_detail, False)
        bot.recent.lines.extend(["x" * 200] * 100 + ["newest"])
        await self.send(video(document=None, media=None, text="/logs"))
        self.assertTrue(self.client.sent[-1].text.endswith("newest"))
        self.assertLess(len(self.client.sent[-1].text), 4096)
        await self.press("set:detailed_logs")
        self.assertEqual(bot.log.level, bot.logging.DEBUG)

    async def test_strangers_cannot_flood_the_log(self):
        with self.assertLogs(bot.log, "WARNING") as logs:
            for i in range(5):
                await self.send(video(i, text="private words"), sender=666)
        self.assertEqual(len(logs.output), 1)
        self.assertNotIn("private", logs.output[0])

    async def test_strangers_are_ignored(self):
        await self.send(video(), sender=666)
        await self.send(video(), private=False)
        await self.press("set:max_gb", sender=666)
        self.assertEqual((self.client.sent, self.store.active()), ([], []))
        self.assertEqual(self.store.settings(), bot.DEFAULT_SETTINGS)

    async def test_other_files_are_refused(self):
        await self.send(video(name="a.pdf", mime="application/pdf"))
        await self.send(video(document=None))
        self.assertEqual(self.store.active(), [])
        self.assertEqual(len(self.client.sent), 2)

    async def test_unfinished_file_is_not_in_the_inbox(self):
        self.client.gate = asyncio.Event()
        self.start()
        await self.send(video())
        await self.client.started.wait()
        self.assertEqual(self.files(), [])
        self.assertEqual(self.files("staging"), ["1.part"])
        self.client.gate.set()
        await self.finish()
        self.assertEqual(self.files(), ["Film.2004.mkv"])

    async def test_cancel_running_then_next_one_runs(self):
        self.client.gate = asyncio.Event()
        self.start()
        await self.send(video())
        await self.send(video(2, "B.mkv"))
        await self.client.started.wait()
        await self.press("cancel:1")
        self.client.gate.set()
        await self.finish(2)
        self.assertEqual(self.state(1), "cancelled")
        self.assertEqual((self.files(), self.files("staging")), (["B.mkv"], []))

    async def test_cancel_waiting(self):
        await self.send(video())
        await self.press("cancel:1")
        self.start()
        await asyncio.sleep(0.05)
        self.assertEqual((self.state(), self.files()), ("cancelled", []))

    async def test_restart_mid_download(self):
        self.client.gate = asyncio.Event()
        self.start()
        await self.send(video())
        await self.client.started.wait()
        await self.stop()
        (self.root / "staging" / "1.part").write_bytes(b"left over")
        messages = self.client.messages
        self.make([str(self.inbox)])
        self.assertEqual(self.files("staging"), [])
        self.client.messages = messages
        self.start()
        await self.finish()
        self.assertEqual((self.inbox / "Film.2004.mkv").stat().st_size, 1000)

    async def test_message_delivered_twice(self):
        self.start()
        await self.send(video())
        await self.finish()
        (self.inbox / "Film.2004.mkv").unlink()      # sorted into the library
        await self.send(video())
        await asyncio.sleep(0.05)
        self.assertEqual(self.files(), [])

    async def test_retries_then_reports_then_retry_button(self):
        self.client.fail = [OSError("boom")] * 3
        with mock.patch.object(bot, "RETRY_DELAYS", [0, 0]):
            self.start()
            await self.send(video())
            await self.finish(state="failed")
        self.assertIn("boom", self.client.sent[-1].text)
        await self.press("retry:1")
        await self.finish()
        self.assertEqual(self.files(), ["Film.2004.mkv"])

    async def test_outage_and_rate_limit_use_no_attempts(self):
        for error in (ConnectionError(), errors.FloodWaitError(None, 30)):
            with self.subTest(error=error):
                self.make([str(self.inbox)])
                self.store.forget_jobs()
                self.client.fail = [error]
                self.start()
                await self.send(video())
                await self.until(lambda: self.store.active()[0]["not_before"] > 0
                                 and self.bot.running is None)
                job = self.store.active()[0]
                self.assertEqual((job["state"], job["attempts"]), ("waiting", 0))
                await self.stop()

    async def test_short_download_is_not_delivered(self):
        message = video()
        message.file.size = 5000
        with mock.patch.object(bot, "RETRY_DELAYS", []):
            self.start()
            await self.send(message)
            await self.finish(state="failed")
        self.assertEqual((self.files(), self.files("staging")), ([], []))

    async def test_deleted_message(self):
        await self.send(video())
        self.client.messages.clear()
        self.start()
        await self.finish(state="failed")
        self.assertIn("no longer in the chat", self.client.sent[-1].text)

    async def test_disk_space_counts_the_queue(self):
        self.free = 20 * bot.GB + 1500
        await self.send(video())
        await self.send(video(2, "B.mkv"))
        self.assertEqual(len(self.store.active()), 1)
        self.assertIn("Not enough disk space", self.client.sent[-1].text)

    async def test_size_limit(self):
        await self.press("set:max_gb")
        big = video()
        big.file.size = 2 * bot.GB
        await self.send(big)
        self.assertEqual(self.store.active(), [])
        self.assertIn("Too big", self.client.sent[-1].text)

    async def test_duplicates(self):
        old = self.inbox / "Film.2004.mkv"
        old.write_text("old")
        await self.send(video())
        self.assertEqual(self.store.active(), [])
        await self.press("set:duplicates")
        self.start()
        await self.send(video(2))
        await self.finish()
        self.assertEqual(old.read_text(), "old")
        self.assertEqual(self.files(), ["Film.2004 (2).mkv", "Film.2004.mkv"])

    async def test_name_taken_during_download(self):
        await self.send(video())
        (self.inbox / "Film.2004.mkv").write_text("old")
        self.start()
        await self.finish()
        self.assertEqual((self.inbox / "Film.2004.mkv").read_text(), "old")
        self.assertIn("Skipped", self.client.sent[-1].text)

    async def test_delete_after(self):
        await self.press("set:delete_after")
        self.start()
        await self.send(video())
        await self.finish()
        self.assertIn(1, self.client.deleted)

    async def test_settings_survive_a_restart(self):
        await self.press("set:progress")
        self.make([str(self.inbox)])
        self.assertFalse(self.store.settings()["progress"])

    async def test_folders(self):
        await self.send(video())
        self.assertEqual(len(self.client.sent[-1].buttons), 1)     # only Cancel
        await self.press("cancel:1")
        self.make([str(self.inbox), str(self.root / "other")])
        await self.send(video(2))
        self.assertEqual(len(self.client.sent[-1].buttons), 3)
        await self.press("to:2:1")
        self.start()
        await self.finish(2)
        self.assertEqual((self.files(), self.files("other")), ([], ["Film.2004.mkv"]))
        self.assertFalse((self.root / "sort-now").exists())
        await self.press("set:folder")
        self.assertEqual(self.bot.default_folder(), str(self.root / "other"))
        # A folder later removed from settings.nix is no longer used.
        self.make([str(self.inbox)])
        self.assertEqual(self.bot.default_folder(), str(self.inbox))

    async def test_bad_buttons_do_nothing(self):
        for data in ("", "cancel:x", "cancel:99", "retry:1", "set:nope", "set", "to:1:-1"):
            await self.press(data)

    async def test_different_bot_starts_afresh(self):
        await self.send(video())
        await self.press("set:progress")
        bot.prepare_session(self.store, self.root, "1")
        (self.root / "bot.session").write_text("x")
        self.assertEqual(self.store.active(), [])
        bot.prepare_session(self.store, self.root, "1")
        self.assertTrue((self.root / "bot.session").exists())
        bot.prepare_session(self.store, self.root, "2")
        self.assertFalse((self.root / "bot.session").exists())
        self.assertFalse(self.store.settings()["progress"])


class PairingClient:
    """Sends the given texts to the setup's handler, as different people."""
    def __init__(self, script):
        self.script = script

    def remove_event_handler(self, handler):
        pass

    def add_event_handler(self, handler, _):
        async def run():
            for user_id, private, text in self.script:
                async def sender(user_id=user_id):
                    return NS(id=user_id, username=None)
                await handler(NS(is_private=private, raw_text=text(), get_sender=sender))
        self.task = asyncio.ensure_future(run())


class Setup(unittest.IsolatedAsyncioTestCase):
    async def link(self, script, answers, lifetime=0.2):
        with mock.patch.object(setup.secrets, "token_hex", return_value="c0de"), \
                mock.patch.object(setup.utils, "get_display_name", return_value="A\x1b[2J"), \
                mock.patch("builtins.input", side_effect=answers) as asked, \
                mock.patch("builtins.print"):
            return await setup.link_owner(PairingClient(script), "b", lifetime), asked

    async def test_only_the_code_links(self):
        script = [(1, True, lambda: "hello"), (2, False, lambda: "c0de"),
                  (3, True, lambda: "/start c0de"), (4, True, lambda: "c0de")]
        owner, asked = await self.link(script, [""])
        self.assertEqual(owner, {"owner_id": 3, "owner_name": "A[2J"})
        self.assertNotIn("\x1b", asked.call_args.args[0])

    async def test_expired_code(self):
        with self.assertRaises(SystemExit):
            await self.link([(1, True, lambda: "wrong")], ["n"])

    def test_save_is_private_and_atomic(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "telegram.json"
            setup.save(path, json.dumps({"a": 1}))
            setup.save(path, json.dumps({"a": 2}))
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertEqual((setup.load(path), os.listdir(d)), ({"a": 2}, ["telegram.json"]))

    async def test_failed_start_restores_the_old_config(self):
        for before in (None, '{"old": 1}'):
            with self.subTest(before=before), tempfile.TemporaryDirectory() as d:
                path = Path(d) / "telegram.json"
                if before:
                    path.write_text(before)
                client = mock.AsyncMock()
                with mock.patch.object(setup, "CONFIG", path), \
                        mock.patch.object(setup, "sign_in", return_value=(client, {"api_id": 1})), \
                        mock.patch.object(setup, "link_owner", return_value={"owner_id": 1}), \
                        mock.patch.object(setup, "service_stays_up", return_value=False), \
                        mock.patch("builtins.print"), self.assertRaises(SystemExit):
                    await setup.configure({})
                self.assertEqual(path.read_text() if path.exists() else None, before)

    async def test_rejected_credentials_are_asked_again(self):
        clients = [mock.AsyncMock(), mock.AsyncMock()]
        clients[0].sign_in.side_effect = errors.AccessTokenInvalidError(None)
        with mock.patch.object(setup, "TelegramClient", side_effect=clients), \
                mock.patch.object(setup, "ask", side_effect=["1", "h", "t", "2", "h2", "t2"]), \
                mock.patch("builtins.print"):
            client, config = await setup.sign_in({})
        self.assertIs(client, clients[1])
        self.assertEqual(config["api_id"], 2)


if __name__ == "__main__":
    unittest.main()
