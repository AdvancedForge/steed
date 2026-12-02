"""Switching a window's profile keeps the tabs it leaves (temporary homes)."""

import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from PyQt6 import sip
from PyQt6.QtCore import QCoreApplication, QEvent
from qt_test_support import WAIT_SECONDS, application, keep_directory

import browser.tab_manager as tab_manager
from browser.browser_window import BrowserWindow


def urls(window):
    return [
        tab.pending_url.toString()
        if tab.pending_url is not None
        else tab.url().toString()
        for tab in window.tabs
    ]


class ProfileSessionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = application()

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        keep_directory(self.directory)
        self.home = patch("pathlib.Path.home", return_value=Path(self.directory.name))
        self.home.start()
        self.window = BrowserWindow()
        self.window.show()
        self.windows = [self.window]

    def tearDown(self):
        self.close_all()
        self.home.stop()

    def close_all(self):
        for window in reversed(self.windows):
            if not sip.isdeleted(window) and not window._closing:
                window.close()
        for window in list(self.window._child_windows):
            if not sip.isdeleted(window) and not window._closing:
                window.close()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def wait(self, predicate):
        end = time.monotonic() + WAIT_SECONDS
        while time.monotonic() < end:
            self.app.processEvents()
            if predicate():
                return
            time.sleep(0.01)
        self.fail("Timed out")

    def open_tabs(self, window, pages):
        for page in pages:
            window._new_tab(url=page, index=len(window.tabs))
        window._save_current_tabs()

    def second_window(self, pages):
        profile = self.window.profile_manager.current_profile_name
        other = self.window._open_window(profile, states=[])
        self.windows.append(other)
        self.open_tabs(other, pages)
        return other

    def test_switching_back_brings_the_tabs_back_while_another_window_shows_them(
        self,
    ):
        window = self.window
        mine = ["https://example.org/one", "https://example.org/two"]
        self.open_tabs(window, mine)
        before = urls(window)
        other = self.second_window(["https://example.org/elsewhere"])
        window.profile_manager.create_profile("Work")
        window._switch_to_profile("Work")
        self.assertEqual(len(window.tabs), 1)
        # Said where they went, and how to get them back.
        self.assertIn("Global's 3 tabs are kept", window.status_bar.currentMessage())
        self.assertIn("Ctrl+Shift+1", window.status_bar.currentMessage())
        # The other Global window saves without losing them from the session.
        other._save_current_tabs()
        window._switch_to_profile("global")
        self.assertEqual(urls(window), before)
        self.assertEqual(urls(other)[-1], "https://example.org/elsewhere")

    def test_back_and_forth_keeps_each_profiles_tabs(self):
        window = self.window
        self.open_tabs(window, ["https://example.org/a", "https://example.org/b"])
        global_tabs = urls(window)
        window.profile_manager.create_profile("Work")
        window._switch_to_profile("Work")
        self.open_tabs(window, ["https://example.org/work"])
        work_tabs = urls(window)
        for _ in range(2):
            window._switch_to_profile("global")
            self.assertEqual(urls(window), global_tabs)
            window._switch_to_profile("Work")
            self.assertEqual(urls(window), work_tabs)

    def test_kept_tabs_come_back_after_a_restart(self):
        window = self.window
        self.open_tabs(window, ["https://example.org/kept"])
        kept = urls(window)
        self.second_window(["https://example.org/stayed"])
        window.profile_manager.create_profile("Work")
        window._switch_to_profile("Work")
        self.open_tabs(window, ["https://example.org/work"])
        work = urls(window)
        window.quit_steed()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        # A new process: nothing of the old one's open windows.
        tab_manager._OPEN.clear()
        getattr(tab_manager, "_AWAY_AT", {}).clear()
        self.window = BrowserWindow()
        self.window.show()
        self.windows = [self.window]
        opened = [self.window, *self.window._child_windows]
        self.windows.extend(self.window._child_windows)
        shown = sorted(tuple(urls(w)) for w in opened)
        self.assertIn(tuple(kept), shown)
        self.assertTrue(any("https://example.org/stayed" in w for w in shown))
        # The window that showed Work: Work's tabs when it switches there.
        self.window._switch_to_profile("Work")
        self.assertEqual(urls(self.window), work)


if __name__ == "__main__":
    unittest.main()
