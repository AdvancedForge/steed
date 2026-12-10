"""History persistence, URL eligibility, private sessions and single-page sites."""

import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from PyQt6.QtCore import QCoreApplication, QEvent
from qt_test_support import WAIT_SECONDS, application, keep_directory

from browser import webengine
from browser.history.browsing_history import BrowsingHistory
from browser.utils import save_json
from browser.window.browser_window import BrowserWindow


class HistoryTests(unittest.TestCase):
    def history(self, path, limit=1000):
        # These checks drive flushing explicitly and do not need a Qt event loop.
        with patch("browser.history.browsing_history.QTimer"):
            return BrowsingHistory(path, limit=limit)

    def test_recent_unique_visits_are_bounded_and_survive_restart(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "history.json"
            history = self.history(path, limit=2)
            history.record("https://example.org/first", "First")
            history.record("https://example.org/second", "Second")
            history.record("https://example.org/first", "Updated first")
            history.record("https://example.org/third", "Third")
            history.close()
            restored = self.history(path, limit=2)
            self.assertEqual(
                [(entry.url, entry.title) for entry in restored.entries()],
                [
                    ("https://example.org/third", "Third"),
                    ("https://example.org/first", "Updated first"),
                ],
            )

    def test_clear_is_persistent_and_closed_history_ignores_late_visits(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "history.json"
            history = self.history(path)
            history.record("https://example.org/", "Example")
            history.clear()
            self.assertEqual(self.history(path).entries(), [])
            history.close()
            history.record("https://example.org/late", "Late")
            self.assertEqual(history.entries(), [])

    def test_private_history_never_schedules_disk_writes(self):
        history = self.history(None)
        history.record("https://example.org/private", "Private")
        self.assertEqual(len(history.entries()), 1)
        history._save_timer.start.assert_not_called()
        with patch("browser.history.browsing_history.save_json") as save:
            history.close()
        save.assert_not_called()

    def test_a_newer_title_replaces_the_old_one_in_place(self):
        history = self.history(None)
        history.record("https://video.example/results?q=a", "Video site")
        history.record("https://video.example/", "Home")
        history.retitle("https://video.example/results?q=a", "a - Results")
        history.retitle("https://video.example/results?q=a", "  ")
        history.retitle("https://video.example/never-visited", "Not recorded")
        self.assertEqual(
            [(entry.url, entry.title) for entry in history.entries()],
            [
                ("https://video.example/", "Home"),
                ("https://video.example/results?q=a", "a - Results"),
            ],
        )

    def test_a_bot_checks_one_time_tokens_are_left_out(self):
        # History kept Reddit's ?solution=… address: its JavaScript challenge
        # sends you on with one-time tokens. The visit is the page without them.
        history = self.history(None)
        history.record(
            "https://www.reddit.com/?solution=689e96fa7a95ae16689e96fa7a95ae16"
            "&js_challenge=1&jsc_token=2824be10929bdc604753c70a67a1c3318&jsc_orig_r=",
            "Reddit - The heart of the internet",
        )
        history.record("https://shop.example/item?__cf_chl_tk=abc.123&id=5", "Item")
        # A page's own "solution" (no challenge) stays.
        history.record("https://maths.example/quiz?solution=3", "Quiz")
        self.assertEqual(
            [entry.url for entry in history.entries()],
            [
                "https://maths.example/quiz?solution=3",
                "https://shop.example/item?id=5",
                "https://www.reddit.com/",
            ],
        )
        # The same page again is one more visit to it, not a new address.
        history.record(
            "https://www.reddit.com/?solution=1&js_challenge=1&jsc_token=2",
            "Reddit - The heart of the internet",
        )
        self.assertEqual(history.entries()[0].url, "https://www.reddit.com/")
        self.assertEqual(history.entries()[0].visits, 2)

    def test_malformed_entries_and_non_web_or_credential_urls_are_skipped(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "history.json"
            save_json(
                path,
                [
                    None,
                    {"url": 42},
                    {"url": "javascript:alert(1)"},
                    {"url": "file:///tmp/private.txt"},
                    {"url": "https://name:secret@example.org/"},
                    {"url": "https://example.org/", "title": "One\nTwo"},
                ],
            )
            history = self.history(path)
            self.assertEqual(len(history.entries()), 1)
            self.assertEqual(history.entries()[0].title, "One Two")
            history.record("about:blank")
            history.record("https://name:secret@example.org/")
            self.assertEqual(len(history.entries()), 1)


class App(BaseHTTPRequestHandler):
    def do_GET(self):
        body = b"<title>Video site</title><h1>Home</h1>"
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class SinglePageSiteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = application()
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), App)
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

    def tearDown(self):
        self.window.close()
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

    def visits(self):
        return [
            (entry.url.removeprefix(self.origin), entry.title)
            for entry in self.window.history.entries()
        ]

    def test_pages_a_single_page_site_shows_are_recorded_with_their_titles(self):
        tab = self.window._new_tab(url=self.origin + "/", return_tab=True)
        self.wait(lambda: self.visits() == [("/", "Video site")])
        # The site shows a search, then a video, without loading a page; each
        # names itself a moment after its address changes.
        for path, title in (
            ("/results?q=sony", "sony - Results"),
            ("/watch?v=1", "Video"),
        ):
            webengine.run_in(
                tab.page(),
                f"history.pushState({{}}, '', '{path}');"
                f" setTimeout(() => document.title = '{title}', 30)",
            )
            self.wait(lambda title=title: tab.title() == title)
        # Rewriting the address in place is not another visit.
        webengine.run_in(tab.page(), "history.replaceState({}, '', '/watch?v=1&t=5')")
        self.wait(lambda: tab.url().toString().endswith("&t=5"))
        # The site's own Back to the search: recorded again, not twice.
        webengine.run_in(tab.page(), "history.back()")
        self.wait(lambda: tab.url().toString().endswith("q=sony"))
        self.wait(
            lambda: (
                self.visits()
                == [
                    ("/results?q=sony", "sony - Results"),
                    ("/watch?v=1", "Video"),
                    ("/", "Video site"),
                ]
            )
        )

    def test_a_sleeping_tab_loaded_again_to_be_read_is_no_visit(self):
        # Summarise Tabs reloaded unloaded tabs to read them, and History
        # listed them again as visits. A load to read a tab for an agent
        # isn't one; you selecting the page later still is.
        from browser.reading.page_text import read_tab_text

        first = self.window._new_tab(url=self.origin + "/first", return_tab=True)
        self.wait(lambda: ("/first", "Video site") in self.visits())
        self.window._new_tab(url=self.origin + "/second", return_tab=True)
        self.wait(lambda: self.visits()[:1] == [("/second", "Video site")])
        webengine.set_tab_state(first.page(), webengine.UNLOADED)
        self.wait(lambda: webengine.tab_state(first.page()) == webengine.UNLOADED)
        read = []
        read_tab_text(first, self.window.config, read.append)
        self.wait(lambda: bool(read))
        self.assertIn("Home", read[0])
        self.app.processEvents()
        self.assertEqual(
            self.visits(), [("/second", "Video site"), ("/first", "Video site")]
        )
        self.assertEqual(self.window.history.entries()[1].visits, 1)
        # Your own visit to it afterwards is recorded as usual.
        self.window._switch_tab(self.window.tabs.index(first))
        first.reload()
        self.wait(lambda: self.visits()[:1] == [("/first", "Video site")])

    def test_a_long_stay_on_a_single_page_site_is_recorded_throughout(self):
        tab = self.window._new_tab(url=self.origin + "/", return_tab=True)
        self.wait(lambda: self.visits() == [("/", "Video site")])
        # A tab keeps 50 pages to go Back to; past that each new one drops the
        # oldest, so the tab's history stops growing.
        for n in range(60):
            webengine.run_in(tab.page(), f"history.pushState({{}}, '', '/v{n}')")
            self.wait(lambda n=n: tab.url().path() == f"/v{n}")
        self.assertEqual(tab.history().count(), 50)
        self.assertEqual(len(self.visits()), 61)
        self.assertEqual(self.visits()[0][0], "/v59")
        # Rewriting the address in place is still no visit.
        webengine.run_in(tab.page(), "history.replaceState({}, '', '/v59?t=5')")
        self.wait(lambda: tab.url().query() == "t=5")
        self.app.processEvents()
        self.assertEqual(len(self.visits()), 61)


if __name__ == "__main__":
    unittest.main()
