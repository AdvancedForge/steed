"""Chrome-style Developer Tools: per-tab panels, shortcuts and docking."""

import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from PyQt6.QtCore import QCoreApplication, QEvent, Qt
from PyQt6.QtWebEngineCore import QWebEnginePage
from qt_test_support import WAIT_SECONDS, application, keep_directory

from browser.window.browser_window import BrowserWindow

# Which pages can't be inspected, and which can.
NOT_INSPECTED = (
    "This Steed page can't be inspected; developer tools work on websites, "
    "New Tab and Welcome."
)


class DevToolsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = application()

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        keep_directory(self.directory)
        self.home_patch = patch(
            "pathlib.Path.home", return_value=Path(self.directory.name)
        )
        self.home_patch.start()
        self.window = BrowserWindow()
        self.window.resize(1100, 700)
        self.window.show()
        self.host = self.window.devtools

    def tearDown(self):
        self.window.close()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.home_patch.stop()

    def wait(self, predicate, timeout=WAIT_SECONDS):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self.app.processEvents()
            if predicate():
                return
            time.sleep(0.01)
        self.fail("Timed out waiting for Developer tools")

    def current(self):
        return self.window.tabs[self.window.current_tab_index]

    def frontend_value(self, tab, expression):
        results = []
        self.host.views[tab].page().runJavaScript(expression, results.append)
        self.wait(lambda: bool(results))
        return results[0]

    def test_shortcut_toggles_a_panel_for_the_current_tab_only(self):
        first = self.current()
        self.window._toggle_devtools()
        self.assertTrue(self.host.is_open(first))
        self.assertIsNotNone(first.page().devToolsPage())
        self.assertTrue(self.host.stack.isVisible())
        self.window._new_tab(url="about:blank")
        self.assertFalse(self.host.stack.isVisible())
        self.window._switch_tab(self.window.tabs.index(first))
        self.assertTrue(self.host.stack.isVisible())
        self.window._toggle_devtools()
        self.assertFalse(self.host.is_open(first))
        self.assertIsNone(first.page().devToolsPage())
        self.assertFalse(self.host.stack.isVisible())

    def test_console_and_element_picker_run_in_the_frontend(self):
        tab = self.current()
        self.window._devtools_console()
        self.wait(
            lambda: (
                self.frontend_value(tab, "window.__steedDevtoolsAction") is not None
            ),
            timeout=30,
        )
        self.assertIs(self.frontend_value(tab, "window.__steedDevtoolsAction"), True)
        self.window._devtools_pick()
        self.wait(
            lambda: self.frontend_value(tab, "window.__steedDevtoolsAction") is True,
            timeout=30,
        )

    def test_docking_sides_are_remembered(self):
        self.window._toggle_devtools()
        self.host.set_side("bottom")
        self.assertEqual(self.host.content.orientation(), Qt.Orientation.Vertical)
        self.host.set_side("window")
        self.assertTrue(self.host.separate.isVisible())
        self.assertEqual(self.window.config.get("devtools_side"), "window")
        self.host.set_side("right")
        self.assertEqual(self.host.content.orientation(), Qt.Orientation.Horizontal)
        self.assertFalse(self.host.separate.isVisible())
        self.assertTrue(self.host.stack.isVisible())

    def test_a_steed_page_is_not_inspected_and_says_so(self):
        # F12 on Settings opened DevTools on the empty page under it
        # (about:blank, not the page you see), and Chromium logged rejected
        # Widget messages: Steed's own pages can't be inspected, and it says so.
        self.window._new_tab(url="steed:settings")
        tab = self.current()
        self.wait(lambda: tab.workspace_name == "settings")
        for ask in (
            self.window._toggle_devtools,
            self.window._devtools_console,
            self.window._devtools_pick,
        ):
            ask()
            self.assertFalse(self.host.is_open(tab))
            self.assertIsNone(tab.page().devToolsPage())
            self.assertFalse(self.host.stack.isVisible())
            self.assertEqual(self.window.status_bar.currentMessage(), NOT_INSPECTED)
        # New Tab and Welcome are pages in the tab, yours with their custom
        # HTML: they are inspected, as websites are, and the note says so.
        from browser.newtab.start_pages import page_name

        blank = self.window._new_tab(return_tab=True)
        self.wait(lambda: page_name(blank.url()) == "newtab")
        self.window._toggle_devtools()
        self.assertTrue(self.host.is_open(blank))
        self.window._switch_tab(0)
        self.assertEqual(page_name(self.current().url()), "welcome")
        self.window._toggle_devtools()
        self.assertTrue(self.host.is_open(self.current()))

    def test_devtools_close_when_a_steed_page_takes_their_tab_over(self):
        # DevTools open on New Tab, then History opened from it in its place:
        # they showed the empty page under History. They close, saying why,
        # and going back to New Tab opens none again.
        from browser.newtab.start_pages import page_name

        blank = self.window._new_tab(return_tab=True)
        self.wait(
            lambda: page_name(blank.url()) == "newtab" and blank.history().count() == 1
        )
        self.window._toggle_devtools()
        self.assertTrue(self.host.is_open(blank))
        self.assertIs(self.window._open_management("history"), blank)
        self.assertEqual(blank.workspace_name, "history")
        self.assertFalse(self.host.is_open(blank))
        self.assertIsNone(blank.page().devToolsPage())
        self.assertFalse(self.host.stack.isVisible())
        self.assertEqual(self.window.status_bar.currentMessage(), NOT_INSPECTED)
        self.window._go_back()
        self.wait(
            lambda: page_name(blank.url()) == "newtab" and not blank.workspace_name
        )
        end = time.monotonic() + 0.3
        while time.monotonic() < end:
            self.app.processEvents()
        self.assertFalse(self.host.is_open(blank))
        self.assertIsNone(blank.page().devToolsPage())
        self.assertFalse(self.host.stack.isVisible())

    def test_a_window_closing_deletes_no_developer_tools_profile(self):
        # A profile per window's developer tools, deleted as it closed, ran
        # the engine's ready work everywhere: every window froze 1.6 s while
        # a page in another logged in a loop. One per browsing profile,
        # shared by its windows and kept as long as it is.
        from PyQt6 import sip

        def tools(window):
            tab = window.tabs[window.current_tab_index]
            return window.devtools.views[tab].page().profile()

        self.window._toggle_devtools()
        profile = tools(self.window)
        second = BrowserWindow()
        second.show()
        self.addCleanup(lambda: sip.isdeleted(second) or second.close())
        second._toggle_devtools()
        self.assertIs(tools(second), profile)
        self.assertIsNot(profile, self.window.profile_manager.current_profile)
        second.close()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.assertFalse(sip.isdeleted(profile))
        self.assertTrue(self.host.is_open(self.current()))

    def test_closing_a_tab_closes_its_panel_and_agent_owned_pages_are_refused(self):
        self.window._new_tab(url="about:blank")
        tab = self.current()
        self.window._toggle_devtools()
        self.window._close_tab(self.window.tabs.index(tab))
        self.assertFalse(self.host.is_open(tab))
        owned = self.current()
        holder = QWebEnginePage(owned)
        owned.page().setDevToolsPage(holder)
        self.window._toggle_devtools()
        self.assertFalse(self.host.is_open(owned))
        self.assertIs(owned.page().devToolsPage(), holder)
        self.assertIn("agent", self.window.status_bar.currentMessage())
        owned.page().setDevToolsPage(None)


if __name__ == "__main__":
    unittest.main()
