"""The private profile: one profile kept until Steed quits, its folder in
memory, shared by its windows, forgotten on request and left out of
everything incognito is left out of."""

import os
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from PyQt6.QtCore import QCoreApplication, QEvent, QUrl
from PyQt6.QtWebEngineCore import QWebEngineProfile
from PyQt6.QtWidgets import QApplication
from qt_test_support import WAIT_SECONDS, application, keep_directory

from browser import incognito
from browser.config import Config
from browser.profiles.profile_manager import PRIVATE_NAME
from browser.tabs.tab_manager import last_open_profiles
from browser.utils import sanitize_profile_name
from browser.window.browser_window import BrowserWindow


class Site(BaseHTTPRequestHandler):
    """/set sets a cookie; every page says which cookies it was sent."""

    heard = []

    def do_GET(self):
        if self.path == "/favicon.ico":
            self.send_error(404)
            return
        Site.heard.append((self.path, self.headers.get("Cookie", "")))
        body = f"<title>{self.path.strip('/')}</title>".encode()
        self.send_response(200)
        if self.path == "/set":
            self.send_header("Set-Cookie", "who=private; Path=/; Max-Age=3600")
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class PrivateProfileTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = application()
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Site)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.origin = f"http://127.0.0.1:{cls.server.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        Site.heard = []
        self.directory = tempfile.TemporaryDirectory()
        keep_directory(self.directory)
        home = Path(self.directory.name)
        self.runtime = home / "runtime"
        self.runtime.mkdir(mode=0o700)
        self.patches = [
            patch("pathlib.Path.home", return_value=home),
            patch.dict(os.environ, {"XDG_RUNTIME_DIR": str(self.runtime)}),
        ]
        for each in self.patches:
            each.start()
        self.window = BrowserWindow()
        self.window.show()

    def tearDown(self):
        for widget in QApplication.topLevelWidgets():
            if isinstance(widget, BrowserWindow) and widget is not self.window:
                widget.close()
        self.window.close()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        for each in reversed(self.patches):
            each.stop()

    @property
    def registry(self):
        return self.window.profile_manager.registry

    def wait(self, predicate, timeout=WAIT_SECONDS):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            self.app.processEvents()
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            if predicate():
                return
            time.sleep(0.01)
        self.fail("Timed out")

    def settle(self, seconds=0.5):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            self.app.processEvents()
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            time.sleep(0.01)

    def private(self):
        window = self.window._open_window(PRIVATE_NAME)
        self.assertEqual(window.profile_manager.current_profile_name, PRIVATE_NAME)
        return window

    def load(self, window, path):
        tab = window.tabs[window.current_tab_index]
        tab.setUrl(QUrl(self.origin + path))
        self.wait(lambda: tab.title() == path.strip("/") and not tab.is_loading)
        return tab

    def memory(self):
        return incognito.memory_folder(self.window.config.config_dir)

    def test_a_private_profile_is_kept_in_memory_with_room_for_extensions(self):
        window = self.private()
        profile = window.profile_manager.current_profile
        self.assertIs(profile, self.registry.private_profile)
        # Not off the record, so extensions can run in it, but its folder is
        # in memory and its cookies and cache are kept in memory only.
        self.assertFalse(profile.isOffTheRecord())
        self.assertTrue(
            Path(profile.persistentStoragePath()).is_relative_to(self.memory())
        )
        self.assertTrue(self.memory().is_relative_to(self.runtime))
        self.assertEqual(
            profile.persistentCookiesPolicy(),
            QWebEngineProfile.PersistentCookiesPolicy.NoPersistentCookies,
        )
        self.assertEqual(
            profile.httpCacheType(), QWebEngineProfile.HttpCacheType.MemoryHttpCache
        )
        # Its other windows share it.
        other = self.private()
        self.assertIs(other.profile_manager.current_profile, profile)

    def test_its_sign_ins_outlive_its_windows_until_forgotten(self):
        window = self.private()
        self.load(window, "/set")
        profile = self.registry.private_profile
        window.close()
        self.settle(1)
        # Closing its windows forgets nothing.
        self.assertIs(self.registry.private_profile, profile)
        window = self.private()
        self.load(window, "/again")
        self.assertEqual(Site.heard[-1], ("/again", "who=private"))
        folder = Path(profile.persistentStoragePath()).parent
        window.close()
        self.wait(self.registry.forget_private_profile)
        self.assertIsNone(self.registry.private_profile)
        self.wait(lambda: not folder.exists())
        window = self.private()
        self.assertIsNot(window.profile_manager.current_profile, profile)
        self.load(window, "/after")
        self.assertEqual(Site.heard[-1], ("/after", ""))

    def test_nothing_of_it_outlives_steed(self):
        window = self.private()
        self.load(window, "/set")
        self.assertTrue(self.memory().exists())
        window.close()
        self.window.close()
        self.wait(lambda: not self.memory().exists())
        # Its cookie is in no file of Steed's data folder.
        data = Config().config_dir
        for path in data.rglob("*"):
            if path.is_file():
                self.assertNotIn(b"who=private", path.read_bytes(), path)
        self.window = BrowserWindow()
        window = self.private()
        self.load(window, "/later")
        self.assertEqual(Site.heard[-1], ("/later", ""))

    def test_what_the_engine_writes_late_as_steed_quits_goes_too(self):
        window = self.private()
        self.load(window, "/set")
        memory = self.memory()
        folder = Path(self.registry.private_profile.persistentStoragePath()).parent
        window.close()
        self.window.close()
        # Gone as Steed quits. Steed sweeps again a moment later and as it
        # exits; the test runs those sweeps itself (incognito.sweep_gone)
        # rather than racing the timer, which a slow quit can outlast.
        self.wait(lambda: incognito.sweep_gone() or not memory.exists())
        # The engine writing to its storage later still, after the sweep a
        # moment after quitting: the one as Steed exits (atexit) removes it.
        late = folder / "storage" / "late"
        late.parent.mkdir(parents=True)
        late.write_bytes(b"late")
        incognito.sweep_gone()
        self.assertFalse(memory.exists())
        # Those sweeps never touch a private profile made since, in the same
        # process (the sweep a moment after quitting removed the whole data
        # folder's place, a new private profile's folder with it).
        self.window = BrowserWindow()
        again = self.private()
        kept = Path(again.profile_manager.current_profile.persistentStoragePath())
        incognito.sweep_gone()
        self.assertTrue(kept.parent.is_dir())

    def test_one_left_by_a_crash_is_swept_when_steed_starts(self):
        self.window.close()
        self.wait(lambda: not self.window.isVisible())
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        left = self.memory() / "crashed"
        (left / "storage").mkdir(parents=True)
        (left / "storage" / "Cookies").write_bytes(b"who=crash")
        self.window = BrowserWindow()
        self.assertFalse(left.exists())

    def test_it_is_left_out_as_incognito_is(self):
        window = self.private()
        manager = window.profile_manager
        registry = self.registry
        self.load(window, "/visited")
        self.assertTrue(manager.is_private())
        self.assertFalse(manager.is_search_profile())
        # Not one of your profiles; no window of it comes back next start.
        self.assertNotIn(PRIVATE_NAME, manager.list_profiles())
        self.assertNotIn(PRIVATE_NAME, manager.quick_switch_profiles())
        window._record_open_profiles()
        self.assertNotIn(PRIVATE_NAME, last_open_profiles(window.config.config_dir))
        # No sessions, history or site settings on disk; no passwords.
        self.assertTrue(window.tab_manager.private)
        self.assertIsNone(registry.get_history(PRIVATE_NAME).path)
        self.assertTrue(window.history.entries())
        self.assertIsNone(registry.site_settings(PRIVATE_NAME).path)
        self.assertIsNone(registry.passwords.path(PRIVATE_NAME))
        self.assertIsNone(registry.user_scripts(PRIVATE_NAME))
        self.assertIsNone(registry.containers.folder(PRIVATE_NAME))
        self.assertFalse((window.config.profiles_dir / PRIVATE_NAME).exists())
        # Agents are off, as in incognito.
        QApplication.sendEvent(window, QEvent(QEvent.Type.WindowActivate))
        self.assertFalse(registry.agent_context()["shared_profile_available"])
        self.assertIsNone(window.ask_agent(window.tabs[0]))
        # It says what it is.
        self.assertIn("Private profile", window.windowTitle())
        self.assertEqual(window.address_bar.profile_btn.text(), "Private profile")
        # No profile of yours can be named as it is.
        self.assertEqual(sanitize_profile_name(PRIVATE_NAME), PRIVATE_NAME)
        self.assertFalse(manager.create_profile(PRIVATE_NAME))
        self.assertTrue(manager.create_profile("work"))
        self.assertFalse(manager.rename_profile("work", PRIVATE_NAME))


if __name__ == "__main__":
    unittest.main()
