"""Watches checked while Steed is closed (steed --check-watches): it looks
at the watches that are due in their own profiles, marks what it found for
Steed, and never runs beside Steed: Steed open, it does nothing; Steed
starting, it stops."""

import json
import os
import shlex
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

import repo
from PyQt6.QtCore import QCoreApplication, QEvent, QLockFile, QObject
from qt_test_support import WAIT_SECONDS, application, keep_directory

from browser.config import DATA_ENV
from browser.watches import watch_check, watch_notice, watches

ROOT = repo.ROOT
FIXTURES = repo.FIXTURES
# A D-Bus of a test's own, which starts nothing by itself: no real
# notification service can turn up on it.
BUS_CONFIG = """<!DOCTYPE busconfig PUBLIC
 "-//freedesktop//DTD D-Bus Bus Configuration 1.0//EN"
 "http://www.freedesktop.org/standards/dbus/1.0/busconfig.dtd">
<busconfig>
  <type>session</type>
  <listen>unix:dir={folder}</listen>
  <auth>EXTERNAL</auth>
  <policy context="default">
    <allow send_destination="*" eavesdrop="true"/>
    <allow eavesdrop="true"/>
    <allow own="*"/>
  </policy>
</busconfig>
"""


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

    def check(self, wait=True, changes=None):
        environment = dict(
            os.environ,
            QT_QPA_PLATFORM="offscreen",
            QTWEBENGINE_CHROMIUM_FLAGS="--disable-gpu",
            HOME=self.folder.name,
        )
        environment.pop(DATA_ENV, None)
        for key, value in (changes or {}).items():
            if value is None:
                environment.pop(key, None)
            else:
                environment[key] = value
        self.process = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "browser.watches.watch_check",
                "--data-dir",
                str(self.data),
            ],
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


class ClickTests(unittest.TestCase):
    """What a check while Steed is closed found: its notification opens
    Steed at the watch's page when clicked (browser.watches.watch_notice waits for
    the click once the check has quit), and where the desktop's
    notifications can't be clicked, it says what to do in Steed instead."""

    setUpClass = classmethod(CheckTests.setUpClass.__func__)
    tearDownClass = classmethod(CheckTests.tearDownClass.__func__)
    save = CheckTests.save
    check = CheckTests.check
    configure = CheckTests.configure

    def setUp(self):
        CheckTests.setUp(self)
        folder = Path(self.folder.name)
        (folder / "bus.conf").write_text(BUS_CONFIG.format(folder=folder))
        self.bus = subprocess.Popen(
            [
                "dbus-daemon",
                "--config-file",
                str(folder / "bus.conf"),
                "--print-address=1",
                "--nofork",
            ],
            stdout=subprocess.PIPE,
            text=True,
        )
        self.address = self.bus.stdout.readline().strip()
        self.assertTrue(self.address.startswith("unix:"), self.address)
        self.record = folder / "shown.jsonl"
        self.opened = folder / "opened.txt"
        self.service = None

    def tearDown(self):
        # The notification service first: what waits for a click goes with it.
        for process in (self.service, self.bus):
            if process is None:
                continue
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=10)
            process.stdout.close()
        CheckTests.tearDown(self)

    def serve(self, how):
        self.service = subprocess.Popen(
            [
                sys.executable,
                str(FIXTURES / "fake_notifications.py"),
                self.address,
                str(self.record),
                how,
            ],
            stdout=subprocess.PIPE,
            text=True,
        )
        self.assertEqual(self.service.stdout.readline().strip(), "ready")

    def look(self, **changes):
        """A check, on the test's bus, with Steed's stand-in noting what it
        is asked to open."""
        opener = (
            "import sys; open(sys.argv[1], 'a').write(' '.join(sys.argv[2:]) + '\\n')"
        )
        self.check(
            changes={
                "DBUS_SESSION_BUS_ADDRESS": self.address,
                watch_notice.OPEN_ENV: shlex.join(
                    [sys.executable, "-c", opener, str(self.opened)]
                ),
                "STEED_NO_DESKTOP_NOTIFICATIONS": None,
                "INVOCATION_ID": None,
                **changes,
            }
        )

    def wait_for(self, predicate, what):
        end = time.monotonic() + WAIT_SECONDS
        while not predicate():
            self.assertLess(time.monotonic(), end, what)
            time.sleep(0.05)

    def shown(self, count=1):
        def lines():
            if not self.record.exists():
                return []
            return [json.loads(x) for x in self.record.read_text().splitlines()]

        self.wait_for(lambda: len(lines()) >= count, "nothing was shown")
        return lines()

    def gone(self, pid):
        self.wait_for(lambda: not Path(f"/proc/{pid}").exists(), "it is still waiting")

    def test_clicking_a_watchs_notification_opens_steed_at_its_page(self):
        self.serve("click")
        self.save(watch(self.url))
        self.look()
        (shown,) = self.shown()
        self.assertEqual(shown["summary"], "Kettle")
        self.assertEqual(
            shown["body"], "“$59” is now “$44”. Click to open the page in Steed."
        )
        self.assertIn("default", shown["actions"])
        self.wait_for(self.opened.exists, "Steed was not opened")
        self.assertEqual(self.opened.read_text().split(), [self.url])
        # Clicked: nothing is left waiting.
        self.gone(shown["pid"])

    def test_a_notification_closed_unclicked_opens_nothing(self):
        self.serve("close")
        self.save(watch(self.url, then="compare prices", then_mode="now"))
        self.look()
        (shown,) = self.shown()
        self.assertEqual(
            shown["body"],
            "“$59” is now “$44”. Click to open it in Steed, where your agent "
            "starts on: compare prices",
        )
        self.gone(shown["pid"])
        self.assertFalse(self.opened.exists())

    def test_where_notifications_cant_be_clicked_they_say_what_to_do(self):
        self.serve("text-only")
        self.save(watch(self.url, then="compare prices"))
        self.look()
        (shown,) = self.shown()
        self.assertEqual(
            shown["body"],
            "“$59” is now “$44”. Open Steed to have your agent start on: "
            "compare prices",
        )
        self.assertEqual(shown["actions"], [])
        self.gone(shown["pid"])  # Nothing to wait for.
        self.assertFalse(self.opened.exists())

    def test_under_a_timer_it_waits_in_a_scope_of_its_own(self):
        # The timer's service ends as the check quits, and everything it
        # started with it: what waits for a click starts in a scope of its
        # own (systemd-run --scope; a stand-in here, noting how it was run).
        folder = Path(self.folder.name) / "bin"
        folder.mkdir()
        scoped = Path(self.folder.name) / "scoped.txt"
        stand_in = folder / "systemd-run"
        stand_in.write_text(
            f"#!{sys.executable}\n"
            "import os, sys\n"
            f"open({str(scoped)!r}, 'a').write(' '.join(sys.argv[1:]) + '\\n')\n"
            "rest = sys.argv[sys.argv.index('--') + 1:]\n"
            "os.execvp(rest[0], rest)\n"
        )
        stand_in.chmod(0o755)
        self.serve("click")
        self.save(watch(self.url))
        self.look(
            INVOCATION_ID="0123456789abcdef",
            PATH=f"{folder}{os.pathsep}{os.environ.get('PATH', '')}",
        )
        (shown,) = self.shown()
        self.wait_for(self.opened.exists, "Steed was not opened")
        self.assertEqual(self.opened.read_text().split(), [self.url])
        (line,) = scoped.read_text().splitlines()
        self.assertTrue(line.startswith("--user --scope --quiet -- "), line)
        self.assertTrue(line.endswith(f"-m {watch_notice.MODULE}"), line)
        self.gone(shown["pid"])

    def test_steed_opens_on_its_own_data_folder(self):
        with patch.dict(os.environ, {watch_notice.OPEN_ENV: ""}):
            command = watch_notice.open_command(self.data, "https://shop.example/")
        self.assertEqual(Path(command[0]).name, "steed")
        self.assertEqual(
            command[1:],
            ["--data-dir", str(self.data.resolve()), "https://shop.example/"],
        )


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


class NotificationTests(unittest.TestCase):
    """A page a check reads while Steed is closed never notifies you: its
    profile drops website notifications instead of falling back to Qt
    WebEngine's default presenter (a tray icon's message), even for a page
    that was given the permission."""

    PAGE = (
        b"<title>Ready</title><p id=price>Price: $44</p><script>"
        b"window.say = async () => {"
        b" const answer = await Notification.requestPermission();"
        b" document.title = 'Asked ' + answer;"
        b" const note = new Notification('Sale!');"
        b" note.onclose = () => { document.title = 'Closed'; }; };"
        b"</script>"
    )

    @classmethod
    def setUpClass(cls):
        page = cls.PAGE

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
                self.send_header("Content-Length", str(len(page)))
                self.end_headers()
                self.wfile.write(page)

            def log_message(self, *args):
                pass

        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        cls.server.daemon_threads = True
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.origin = f"http://127.0.0.1:{cls.server.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        self.app = application()
        self.folder = tempfile.TemporaryDirectory()
        keep_directory(self.folder)
        os.environ[DATA_ENV] = self.folder.name
        self.addCleanup(os.environ.pop, DATA_ENV, None)
        from browser.config import Config

        self.config = Config()
        (self.config.profiles_dir / "reader").mkdir(parents=True)

    def wait(self, predicate):
        end = time.monotonic() + WAIT_SECONDS
        while not predicate():
            self.assertLess(time.monotonic(), end, "timed out")
            self.app.processEvents()
            time.sleep(0.01)

    def test_a_watched_pages_notification_goes_nowhere(self):
        from PyQt6 import sip
        from PyQt6.QtCore import QUrl

        from browser import webengine

        checker = QObject()
        checker.config, checker.adblock = self.config, None
        profile = watch_check.profile_for(checker, "reader")
        page = webengine.Page(profile)
        try:
            # As if it had the permission (nothing in a check answers).
            page.permissionRequested.connect(lambda permission: permission.grant())
            page.setUrl(QUrl(self.origin + "/notify"))
            self.wait(lambda: page.title() == "Ready")
            webengine.run_script(page, "window.say()", world=webengine.PAGE_WORLD)
            self.wait(lambda: page.title() != "Ready")
            self.wait(lambda: getattr(profile, "refused_notifications", 0) == 1)
            self.wait(lambda: page.title() == "Closed")
        finally:
            sip.delete(page)
            sip.delete(profile)
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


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

        told = patch("browser.desktop.notifications.Notifications.notify", notify)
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
        from browser.surfaces.management_pages import controller
        from browser.window.browser_window import BrowserWindow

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
