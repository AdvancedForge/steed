"""Watches checked while Steed is closed (steed --check-watches): it looks
at the watches that are due in their own profiles, marks what it found for
Steed, and never runs beside Steed: Steed open, it does nothing; Steed
starting, it stops."""

import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from PyQt6.QtCore import QCoreApplication, QEvent, QLockFile, QObject
from qt_test_support import WAIT_SECONDS, application, keep_directory

from browser import watch_check
from browser.config import DATA_ENV
from services import watches

ROOT = Path(__file__).resolve().parents[1]


class Shop(BaseHTTPRequestHandler):
    price = "44"
    delay = 0.0
    asked = 0

    def do_GET(self):
        Shop.asked += 1
        time.sleep(Shop.delay)
        body = (
            f"<title>Kettle</title><h1>Kettle</h1><p id=price>Price: ${Shop.price}</p>"
        ).encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def watch(url, **values):
    return {
        "id": "kettle",
        "url": url,
        "profile": "global",
        "title": "Kettle",
        "instruction": "",
        "selector": "#price",
        "every": "hourly",
        "then": "",
        "then_mode": "ask",
        "created": 1.0,
        "last_checked": 0.0,
        "last_text": "Price: $59",
        "last_change": 0.0,
        "last_summary": "",
        "paused": False,
        "failures": 0,
        "history": [],
        **values,
    }


class CheckTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Shop)
        cls.server.daemon_threads = True
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.server.server_port}/kettle"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        Shop.price, Shop.delay, Shop.asked = "44", 0.0, 0
        self.folder = tempfile.TemporaryDirectory()
        self.data = Path(self.folder.name) / "steed"
        (self.data / "global_profile").mkdir(parents=True)
        (self.data / "profiles").mkdir()
        self.configure(watch_background="timer")
        self.process = None

    def tearDown(self):
        if self.process is not None:
            if self.process.poll() is None:
                self.process.kill()
                self.process.wait()
            if self.process.stdout is not None:
                self.process.stdout.close()
        self.folder.cleanup()

    def configure(self, **values):
        (self.data / "config.json").write_text(json.dumps(values))

    def save(self, *items):
        (self.data / "watches.json").write_text(json.dumps(list(items)))

    def saved(self):
        return json.loads((self.data / "watches.json").read_text())

    def check(self, wait=True):
        environment = dict(
            os.environ,
            QT_QPA_PLATFORM="offscreen",
            QTWEBENGINE_CHROMIUM_FLAGS="--disable-gpu",
            HOME=self.folder.name,
        )
        environment.pop(DATA_ENV, None)
        self.process = subprocess.Popen(
            [sys.executable, "-m", "browser.watch_check", "--data-dir", str(self.data)],
            cwd=ROOT,
            env=environment,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        if wait:
            output, _ = self.process.communicate(timeout=WAIT_SECONDS * 4)
            self.assertEqual(self.process.returncode, 0, output)
            return output
        return None

    def test_a_due_watch_is_looked_at_and_marked_for_steed(self):
        self.save(
            watch(self.url), watch(self.url, id="later", last_checked=time.time())
        )
        self.check()
        looked, later = self.saved()
        self.assertEqual(looked["last_text"], "Price: $44")
        self.assertEqual(looked["last_summary"], "“$59” is now “$44”.")
        # Marked as found while Steed was closed: its look, and what fired.
        self.assertEqual(looked["history"][-1]["found"], "“$59” is now “$44”.")
        self.assertTrue(looked["history"][-1]["closed"])
        self.assertEqual(looked["closed_fire"]["summary"], "“$59” is now “$44”.")
        self.assertGreater(looked["last_checked"], 0)
        # Not due yet (looked at an hour ago or less): left alone.
        self.assertEqual(later["history"], [])
        state = json.loads((self.data / watch_check.STATE).read_text())
        self.assertGreater(state["ran"], 0)

    def test_nothing_happens_while_steed_is_open_or_when_turned_off(self):
        self.save(watch(self.url))
        lock = QLockFile(str(self.data / "browser.lock"))
        self.assertTrue(lock.tryLock(0))  # Steed is open.
        try:
            self.assertIn("Steed is open", self.check())
        finally:
            lock.unlock()
        self.assertEqual(self.saved()[0]["history"], [])
        self.configure(watch_background="off")
        self.assertIn("is off", self.check())
        self.assertEqual(self.saved()[0]["history"], [])

    def test_a_watch_whose_profile_is_gone_pauses_and_incognito_is_skipped(self):
        self.save(
            watch(self.url, profile="Removed"),
            watch(self.url, id="private", profile="search"),
        )
        self.check()
        gone, private = self.saved()
        self.assertTrue(gone["paused"])
        self.assertEqual(gone["last_result"], "Paused: its profile was removed")
        self.assertEqual(private["history"], [])

    def test_steed_starting_stops_the_check_and_looks_again_itself(self):
        Shop.delay = WAIT_SECONDS  # The page takes long: still looking.
        self.save(watch(self.url))
        self.check(wait=False)
        end = time.monotonic() + WAIT_SECONDS
        while not Shop.asked:  # Until it is reading the page.
            self.assertLess(time.monotonic(), end, "the check never looked")
            self.assertIsNone(self.process.poll(), "the check ended")
            time.sleep(0.05)
        lock = QLockFile(str(self.data / "browser.lock"))
        self.assertFalse(lock.tryLock(0))  # Steed starts: the check has it.
        self.assertTrue(watch_check.stop_running(lock))
        self.assertTrue(lock.tryLock(watch_check.STOP_WAIT_MS))
        lock.unlock()
        self.assertEqual(self.process.wait(timeout=WAIT_SECONDS), 0)
        # The look was cut short: nothing kept, so Steed looks again.
        (kept,) = self.saved()
        self.assertEqual(kept["last_checked"], 0.0)
        self.assertEqual(kept["history"], [])
        self.assertTrue(watches.is_due(kept))

    def test_another_steed_holding_the_lock_is_never_stopped(self):
        holder = (
            "import sys, time\n"
            "from PyQt6.QtCore import QLockFile\n"
            "lock = QLockFile(sys.argv[1])\n"
            "print(lock.tryLock(0), flush=True)\n"
            "time.sleep(60)\n"
        )
        self.process = subprocess.Popen(
            [sys.executable, "-c", holder, str(self.data / "browser.lock")],
            stdout=subprocess.PIPE,
            text=True,
        )
        self.assertEqual(self.process.stdout.readline().strip(), "True")
        lock = QLockFile(str(self.data / "browser.lock"))
        self.assertFalse(lock.tryLock(0))
        self.assertFalse(watch_check.stop_running(lock))
        time.sleep(0.5)
        self.assertIsNone(self.process.poll())  # Never signalled.


class HeldTests(unittest.TestCase):
    """What a check may ask an agent, and which watches are due."""

    def setUp(self):
        application()
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        os.environ[DATA_ENV] = self.folder.name
        self.addCleanup(os.environ.pop, DATA_ENV, None)
        from browser.config import Config

        self.config = Config()

    def test_pause_all_agents_holds_while_steed_is_closed(self):
        holder = QObject()
        holder.config = self.config
        holder._tasks = SimpleNamespace(agents_paused=True)
        service = watches.WatchService(holder)
        service.close()  # Steed closes with its agents paused.
        self.assertTrue(self.config.get(watches.AGENTS_HELD))
        self.assertTrue(watch_check.agents_held(self.config))
        holder._tasks.agents_paused = False
        watches.WatchService(holder).close()
        self.assertFalse(watch_check.agents_held(self.config))
        # Agent features off: no agent either.
        self.config.set("agent_features", False)
        self.assertTrue(watch_check.agents_held(self.config))

    def test_due_follows_each_schedule_and_pause(self):
        now = time.time()
        items = [
            watch("x", id="due", every="15m", last_checked=now - 901),
            watch("x", id="soon", every="daily", last_checked=now - 3600),
            watch("x", id="paused", paused=True),
            watch("x", id="incognito", profile="search"),
        ]
        Path(self.folder.name, "watches.json").write_text(json.dumps(items))
        due = watch_check.due_watches(self.folder.name, now)
        self.assertEqual([w["id"] for w in due], ["due"])


class OpenTests(unittest.TestCase):
    """Steed opening after checks while it was closed: what they found is
    shown once, and a watch's Then… is offered now."""

    def setUp(self):
        self.app = application()
        self.directory = tempfile.TemporaryDirectory()
        keep_directory(self.directory)
        home = patch("pathlib.Path.home", return_value=Path(self.directory.name))
        home.start()
        self.addCleanup(home.stop)
        self.data = Path(self.directory.name) / ".custom_browser"
        self.data.mkdir()
        now = time.time()
        found = "“$59” is now “$44”."

        def fired(**values):
            return watch(
                "https://shop.example/kettle",
                last_checked=now,
                last_looked=now,
                last_result=found,
                history=[{"at": now, "found": found, "now": "", "closed": True}],
                closed_fire={"at": now, "summary": found},
                **values,
            )

        items = [fired(), fired(id="pot", title="Pot", then="compare prices")]
        (self.data / "watches.json").write_text(json.dumps(items))
        self.told = []

        def notify(_notifications, summary, body="", *args, **kwargs):
            self.told.append((summary, body))
            return 0

        told = patch("ui.notifications.Notifications.notify", notify)
        told.start()
        self.addCleanup(told.stop)
        self.windows = []

    def tearDown(self):
        for window in self.windows:
            window.close()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def wait(self, predicate, seconds=WAIT_SECONDS):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            self.app.processEvents()
            if predicate():
                return True
            time.sleep(0.01)
        return False

    def test_what_was_found_while_closed_is_shown_once_when_steed_opens(self):
        from browser.browser_window import BrowserWindow
        from ui.management_pages import controller

        window = BrowserWindow()
        window.show()
        self.windows.append(window)
        service = window.profile_manager.registry.watches
        fired = []
        service.fired.connect(
            lambda w, said: fired.append((w["title"], w.get("while_closed"), said))
        )
        self.assertTrue(self.wait(lambda: getattr(window, "_toasts", None)))
        found = "“$59” is now “$44”."
        self.assertEqual(fired, [("Kettle", True, found), ("Pot", True, found)])
        # Told on the desktop while Steed was closed: only the Then… waits.
        self.assertEqual(
            self.told,
            [
                (
                    "Pot",
                    f"While Steed was closed: {found} Click to have your agent "
                    "start on: compare prices",
                )
            ],
        )
        (note,) = window._toasts
        self.assertEqual(note.title.text(), "While Steed was closed")
        self.assertEqual(
            note.body.text(),
            "2 watches changed: Kettle, Pot. Click to see your watches.",
        )
        saved = json.loads((self.data / "watches.json").read_text())
        self.assertFalse(any("closed_fire" in item for item in saved))
        page = controller(window, "watches")
        self.addCleanup(page.deleteLater)
        self.assertTrue(page.items.item(0, 6).text().endswith("(Steed was closed)"))
        # Said once: another window (or a restart) says nothing again.
        again = BrowserWindow()
        again.show()
        self.windows.append(again)
        self.assertFalse(self.wait(lambda: getattr(again, "_toasts", None), 4))
        self.assertEqual(len(fired), 2)


if __name__ == "__main__":
    unittest.main()
