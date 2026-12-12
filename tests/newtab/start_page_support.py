"""A browser window showing a start page, for tests of start pages."""

import tempfile
import time
from pathlib import Path
from unittest.mock import patch

from PyQt6.QtCore import QCoreApplication, QEvent
from qt_test_support import WAIT_SECONDS, application, keep_directory

from browser.window.browser_window import BrowserWindow


class StartPageFixture:
    """A browser window in a temporary home, with helpers that load a start
    page and run script in it."""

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
        self.pages = self.window.profile_manager.registry.start_pages
        # Tests with this fixture cover the classic page's sections (the simple
        # page has its own tests, in test_newtab_simple).
        self.pages.configure(
            "global", {**self.pages.state("global")["settings"], "layout": "classic"}
        )

    def tearDown(self):
        self.window.close()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.home_patch.stop()

    def wait(self, predicate):
        deadline = time.monotonic() + WAIT_SECONDS
        result = predicate()
        while not result and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(0.01)
            result = predicate()
        self.assertTrue(result)

    def js(self, code, tab=None):
        results = []
        (tab or self.window.tabs[self.window.current_tab_index]).page().runJavaScript(
            code, results.append
        )
        self.wait(lambda: bool(results))
        return results[0]

    def loaded(self, tab):
        # Steed reloads its pages shortly after a change (coalesced): first
        # let any such reload start and finish.
        window = getattr(tab, "browser_window", None)
        timer = getattr(window, "_steed_pages_timer", None)
        if timer is not None:
            self.wait(lambda: not timer.isActive() and not tab.is_loading)
        try:
            self.wait(
                lambda: (
                    self.js("location.href", tab)
                    == tab.page().requestedUrl().toString()
                    and self.js("document.readyState", tab) == "complete"
                    and bool(self.js("document.title", tab))
                )
            )
        except AssertionError:
            self.fail(
                f"Page did not finish: {tab.page().requestedUrl().toString()} / {self.js('location.href', tab)} / {self.js('document.title', tab)}"
            )
