"""Copy Clean Link, Duplicate with History and Send Tab to Profile."""

import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from PyQt6 import sip
from PyQt6.QtCore import QCoreApplication, QEvent, QUrl
from PyQt6.QtWidgets import QApplication
from qt_test_support import WAIT_SECONDS, application, keep_directory

from browser.privacy.link_cleaning import clean_link
from browser.window.browser_window import BrowserWindow


class Pages(BaseHTTPRequestHandler):
    def do_GET(self):
        body = f"<title>{self.path.strip('/')}</title>".encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class CleanLinkTests(unittest.TestCase):
    def test_tracking_parameters_go_and_the_rest_stay(self):
        self.assertEqual(
            clean_link(
                "https://shop.example/item?id=7&utm_source=mail&fbclid=X&color=red"
                "&UTM_Medium=y&gclid=Z#reviews"
            ),
            "https://shop.example/item?id=7&color=red#reviews",
        )
        self.assertEqual(
            clean_link("https://a.example/?utm_source=x"), "https://a.example/"
        )
        for unchanged in (
            "https://a.example/search?q=utm_source",
            "https://a.example/",
            "file:///tmp/x.html?utm_source=x",
        ):
            self.assertEqual(clean_link(unchanged), unchanged)


class QuickActionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = application()
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Pages)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.origin = f"http://127.0.0.1:{cls.server.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        keep_directory(self.directory)
        self.home = patch("pathlib.Path.home", return_value=Path(self.directory.name))
        self.home.start()
        self.window = BrowserWindow()
        self.window.show()
        self.windows = [self.window]

    def tearDown(self):
        for window in reversed(self.windows + list(self.window._child_windows)):
            if not sip.isdeleted(window):
                window.close()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.home.stop()

    def wait(self, predicate):
        end = time.monotonic() + WAIT_SECONDS
        while time.monotonic() < end:
            self.app.processEvents()
            if predicate():
                return
            time.sleep(0.01)
        self.fail("Timed out")

    def visit(self, tab, name):
        tab.setUrl(QUrl(f"{self.origin}/{name}"))
        self.wait(lambda: tab.title() == name and not tab.page().isLoading())

    def test_copy_clean_link(self):
        tab = self.window._new_tab(
            url=self.origin + "/page?utm_source=x&id=3", return_tab=True
        )
        self.wait(lambda: not tab.page().isLoading())
        link = self.window.copy_clean_link(tab)
        self.assertEqual(link, self.origin + "/page?id=3")
        self.assertEqual(QApplication.clipboard().text(), link)

    def test_duplicate_with_history_can_go_back(self):
        tab = self.window._new_tab(url=self.origin + "/one", return_tab=True)
        self.wait(lambda: tab.title() == "one")
        self.visit(tab, "two")
        self.visit(tab, "three")
        copy = self.window.duplicate_with_history(tab)
        self.wait(lambda: copy.title() == "three" and not copy.page().isLoading())
        self.assertEqual(self.window.tabs.index(copy), self.window.tabs.index(tab) + 1)
        self.assertEqual(copy.history().count(), 3)
        copy.back()
        self.wait(lambda: copy.title() == "two")
        self.assertEqual(tab.title(), "three")

    def test_reopened_tab_keeps_back_and_forward(self):
        tab = self.window._new_tab(url=self.origin + "/one", return_tab=True)
        self.wait(lambda: tab.title() == "one")
        self.visit(tab, "two")
        self.visit(tab, "three")
        tab.back()
        self.wait(lambda: tab.title() == "two" and not tab.page().isLoading())
        index = self.window.tabs.index(tab)
        self.window._close_tab(index)
        self.window._restore_closed_tab()  # Ctrl+Shift+T
        reopened = self.window.tabs[index]
        self.wait(lambda: reopened.title() == "two" and not reopened.page().isLoading())
        self.assertEqual(reopened.history().count(), 3)
        self.assertTrue(self.window.address_bar.back_btn.isEnabled())
        reopened.back()
        self.wait(lambda: reopened.title() == "one")
        reopened.forward()
        self.wait(lambda: reopened.title() == "two")
        reopened.forward()
        self.wait(lambda: reopened.title() == "three")

    def test_switching_profile_and_back_keeps_back_and_forward(self):
        # Switching a window to another profile and back kept each tab's
        # address but not its Back and Forward (left after round 21).
        from browser.tabs import tab_manager

        window = self.window
        first = window._new_tab(url=self.origin + "/one", return_tab=True)
        self.wait(lambda: first.title() == "one")
        self.visit(first, "two")
        self.visit(first, "three")
        first.back()
        self.wait(lambda: first.title() == "two" and not first.page().isLoading())
        other = window._new_tab(url=self.origin + "/four", return_tab=True)
        self.wait(lambda: other.title() == "four")
        self.visit(other, "five")
        first_id, other_id = first.tab_id, other.tab_id
        window._switch_tab(window.tabs.index(first))
        window.profile_manager.create_profile("work")
        window._switch_to_profile("work")
        window._switch_to_profile("global")

        def tab(tab_id):
            return next(t for t in window.tabs if t.tab_id == tab_id)

        shown = tab(first_id)
        self.assertIs(window.tabs[window.current_tab_index], shown)
        self.wait(lambda: shown.title() == "two" and not shown.page().isLoading())
        self.assertEqual(shown.history().count(), 3)
        self.assertTrue(window.address_bar.back_btn.isEnabled())
        shown.back()
        self.wait(lambda: shown.title() == "one")
        shown.forward()
        self.wait(lambda: shown.title() == "two")
        shown.forward()
        self.wait(lambda: shown.title() == "three")
        # A tab not selected since (restored without loading) keeps them
        # through another switch and back too.
        self.assertIsNotNone(tab(other_id).pending_url)
        window._switch_to_profile("work")
        window._switch_to_profile("global")
        later = tab(other_id)
        window._switch_tab(window.tabs.index(later))
        self.wait(lambda: later.title() == "five" and not later.page().isLoading())
        self.assertEqual(later.history().count(), 2)
        later.back()
        self.wait(lambda: later.title() == "four")
        # Incognito's tabs are not kept, nor their pages.
        window._switch_to_profile("search")
        secret = window.tabs[window.current_tab_index]
        secret.setUrl(QUrl(self.origin + "/secret"))
        self.wait(lambda: secret.title() == "secret")
        secret_id = secret.tab_id
        window._switch_to_profile("global")
        self.assertFalse(any(secret_id in kept for kept in tab_manager._PAGES.values()))

    def test_send_tab_to_another_profile_and_to_incognito(self):
        self.window.profile_manager.create_profile("work")
        tab = self.window._new_tab(url=self.origin + "/report", return_tab=True)
        self.wait(lambda: tab.title() == "report")
        opened = self.window.send_tab_to_profile(tab, "work")
        target = opened.browser_window
        self.assertEqual(target.profile_manager.current_profile_name, "work")
        self.wait(lambda: opened.title() == "report")
        self.assertNotIn(tab, self.window.tabs)
        tab = self.window._new_tab(url=self.origin + "/secret", return_tab=True)
        self.wait(lambda: tab.title() == "secret")
        private = self.window.send_tab_to_profile(tab, "search")
        self.assertEqual(
            private.browser_window.profile_manager.current_profile_name, "search"
        )
        self.wait(lambda: private.title() == "secret")
        # A window keeps its last tab.
        only = self.window.tabs[0]
        for other in list(self.window.tabs[1:]):
            self.window._close_tab_object(other)
        self.window.send_tab_to_profile(only, "work")
        self.assertIn(only, self.window.tabs)


if __name__ == "__main__":
    unittest.main()
