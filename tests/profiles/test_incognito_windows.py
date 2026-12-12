"""Every new incognito window starts empty: its own off-the-record profile,
shared only with the tabs and windows opened from it."""

import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from PyQt6 import sip
from PyQt6.QtCore import QCoreApplication, QEvent, QEventLoop, QTimer, QUrl
from PyQt6.QtWidgets import QApplication
from qt_test_support import WAIT_SECONDS, application, keep_directory

from browser.downloads.download_manager import DownloadManager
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
            self.send_header("Set-Cookie", "who=first; Path=/; Max-Age=3600")
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class IncognitoWindowTests(unittest.TestCase):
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
        self.home_patch = patch(
            "pathlib.Path.home", return_value=Path(self.directory.name)
        )
        self.home_patch.start()
        self.window = BrowserWindow()
        self.window.show()
        self.registry = self.window.profile_manager.registry

    def tearDown(self):
        for widget in QApplication.topLevelWidgets():
            if isinstance(widget, BrowserWindow) and widget is not self.window:
                widget.close()
        self.window.close()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.home_patch.stop()

    def wait(self, predicate, timeout=WAIT_SECONDS):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            self.app.processEvents()
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            if predicate():
                return
            time.sleep(0.01)
        self.fail("Timed out")

    def incognito(self, opener=None):
        """A new incognito window (Ctrl+Shift+N)."""
        window = (opener or self.window)._pop_out_profile_named("search")
        self.assertEqual(window.profile_manager.current_profile_name, "search")
        return window

    def load(self, window, path):
        tab = window.tabs[window.current_tab_index]
        tab.setUrl(QUrl(self.origin + path))
        self.wait(lambda: tab.title() == path.strip("/") and not tab.is_loading)
        return tab

    def script(self, tab, source):
        result = []
        tab.page().runJavaScript(source, result.append)
        self.wait(lambda: result)
        return result[0]

    def test_each_new_incognito_window_has_a_profile_of_its_own(self):
        first, second = self.incognito(), self.incognito()
        one = first.profile_manager.current_profile
        two = second.profile_manager.current_profile
        self.assertIsNot(one, two)
        self.assertTrue(one.isOffTheRecord() and two.isOffTheRecord())
        # A cookie and site storage of the first never reach the second.
        tab = self.load(first, "/set")
        self.script(tab, "localStorage.setItem('kept', 'first')")
        self.load(first, "/again")
        self.assertEqual(Site.heard[-1], ("/again", "who=first"))
        other = self.load(second, "/check")
        self.assertEqual(Site.heard[-1], ("/check", ""))
        self.assertIsNone(self.script(other, "localStorage.getItem('kept')"))
        # Nor does its history or its closed tabs.
        self.assertTrue(first.history.entries())
        self.assertFalse(any("/set" in entry.url for entry in second.history.entries()))
        first._new_tab(url=self.origin + "/closed")
        first._close_tab(first.current_tab_index)
        self.assertTrue(first.closed_tabs.available("search"))
        self.assertFalse(second.closed_tabs.available("search"))

    def test_windows_opened_from_an_incognito_window_share_its_profile(self):
        first = self.incognito()
        profile = first.profile_manager.current_profile
        # A tab moved to a window of its own, Ctrl+N and the like.
        beside = first._open_window("search", states=[])
        self.assertIs(beside.profile_manager.current_profile, profile)
        self.assertIn(beside, first._same_profile_windows())
        # Ctrl+Shift+N from it starts empty again.
        fresh = self.incognito(first)
        self.assertIsNot(fresh.profile_manager.current_profile, profile)
        self.assertNotIn(fresh, first._same_profile_windows())

    def test_an_incognito_profile_goes_with_its_last_window(self):
        first, second = self.incognito(), self.incognito()
        beside = first._open_window("search", states=[])
        one = first.profile_manager.current_profile
        two = second.profile_manager.current_profile
        first.close()
        # Its other window still uses it.
        end = time.monotonic() + 1.5
        while time.monotonic() < end:
            self.app.processEvents()
            time.sleep(0.02)
        self.assertIsNotNone(self.registry.session(one))
        beside.close()
        self.wait(lambda: self.registry.session(one) is None)
        self.assertIsNotNone(self.registry.session(two))
        self.assertIs(second.profile_manager.current_profile, two)

    def test_an_incognito_windows_developer_tools_keep_to_its_session(self):
        # Each browsing profile's developer tools have a profile of their
        # own, kept as long as it is (closing a window deletes none): an
        # incognito window's are its session's, and go with it.
        def tools(window):
            window._toggle_devtools()
            tab = window.tabs[window.current_tab_index]
            return window.devtools.views[tab].page().profile()

        yours = tools(self.window)
        first = self.incognito()
        theirs = tools(first)
        beside = first._open_window("search", states=[])
        self.assertIs(tools(beside), theirs)
        other = self.incognito()
        self.assertEqual(len({id(yours), id(theirs), id(tools(other))}), 3)
        session = first.profile_manager.current_profile
        first.close()
        end = time.monotonic() + 1
        while time.monotonic() < end:
            self.app.processEvents()
            time.sleep(0.02)
        self.assertFalse(sip.isdeleted(theirs))  # Its session goes on beside.
        beside.close()
        self.wait(lambda: sip.isdeleted(session))
        self.wait(lambda: sip.isdeleted(theirs))
        self.assertFalse(sip.isdeleted(yours))

    def test_open_link_in_incognito_uses_the_incognito_window_used_last(self):
        url = self.origin + "/link"
        opened = self.window.open_in_incognito(url)
        self.assertEqual(opened.profile_manager.current_profile_name, "search")
        other = self.incognito()
        for window in (opened, other, opened):
            QApplication.sendEvent(window, QEvent(QEvent.Type.WindowActivate))
        count = len(opened.tabs), len(other.tabs)
        self.assertIs(self.window.open_in_incognito(url + "2"), opened)
        self.assertEqual((len(opened.tabs), len(other.tabs)), (count[0] + 1, count[1]))
        QApplication.sendEvent(other, QEvent(QEvent.Type.WindowActivate))
        self.assertIs(self.window.open_in_incognito(url + "3"), other)

    def test_an_incognito_window_closing_holds_up_no_other_window(self):
        # Its profile goes once the engine is done with it; meanwhile your
        # other windows go on (deleting it at once held them all while its
        # renderer ended: 0.3 s, up to 3 s with a busy page).
        first = self.incognito()
        self.load(first, "/page")
        profile = first.profile_manager.current_profile
        ticks = [time.monotonic()]
        timer = QTimer()
        timer.timeout.connect(lambda: ticks.append(time.monotonic()))
        timer.start(20)
        with patch("browser.webengine._quiet", return_value=False):
            first.close()
            self.wait(lambda: self.registry.session(profile) is None)
            self.assertFalse(sip.isdeleted(profile))
            self.wait(lambda: sip.isdeleted(profile))
        ticks.append(time.monotonic())  # The wait that ended it counts too.
        timer.stop()
        longest = max(b - a for a, b in zip(ticks, ticks[1:], strict=False))
        self.assertLess(longest, 1.0)

    def test_an_incognito_profile_waits_out_a_busy_engine_before_it_goes(self):
        # Qt WebEngine's profile destructor runs every task the engine has
        # ready, and goes on while more come: the incognito profile, deleted
        # as a page in another window logged in a loop, held every window
        # until the loop ended. It waits for the engine to calm down first.
        busy = self.load(self.window, "/busy")
        first = self.incognito()
        self.load(first, "/page")
        profile = first.profile_manager.current_profile
        ticks = [time.monotonic()]
        timer = QTimer()
        timer.timeout.connect(lambda: ticks.append(time.monotonic()))
        timer.start(20)
        busy.page().runJavaScript(
            "{ const end = performance.now() + 6000; let i = 0;"
            " while (performance.now() < end) console.log('busy ' + i++); }"
        )
        first.close()
        # In Qt's event loop, as Steed runs (no sleep between turns).
        loop, poll, limit = QEventLoop(), QTimer(), QTimer()
        poll.timeout.connect(lambda: sip.isdeleted(profile) and loop.quit())
        poll.start(10)
        limit.setSingleShot(True)
        limit.timeout.connect(loop.quit)
        limit.start(30000)
        loop.exec()
        poll.stop()
        limit.stop()
        self.assertTrue(sip.isdeleted(profile))
        ticks.append(time.monotonic())  # A wait that ended it counts too.
        timer.stop()
        longest = max(b - a for a, b in zip(ticks, ticks[1:], strict=False))
        self.assertLess(longest, 1.0)


class PrivateDownloadTests(unittest.TestCase):
    def test_a_private_download_is_listed_in_its_own_windows_alone(self):
        with tempfile.TemporaryDirectory() as folder:
            manager = DownloadManager(type("Config", (), {"config_dir": Path(folder)}))
        one, two, yours = object(), object(), object()
        manager.private = {"a", "b"}
        manager.private_engines = {"a": one, "b": two}
        self.assertTrue(manager.shown_in("a", one))
        self.assertFalse(manager.shown_in("a", two))
        self.assertFalse(manager.shown_in("b", yours))
        self.assertTrue(manager.shown_in("c", yours))


if __name__ == "__main__":
    unittest.main()
