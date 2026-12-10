"""Split view, recently closed tabs in tab search, sites that open in a profile."""

import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import patch

from PyQt6.QtCore import QCoreApplication, QEvent, QPoint, Qt, QUrl
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QWidget
from qt_test_support import WAIT_SECONDS, application, keep_directory

from browser.window.browser_window import BrowserWindow


class Page(BaseHTTPRequestHandler):
    def do_GET(self):
        body = f"<title>Page {self.path}</title><p>x".encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class BrowsingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = application()
        cls.server = HTTPServer(("127.0.0.1", 0), Page)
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
        self.window.resize(1200, 700)
        self.window.show()

    def tearDown(self):
        for window in QApplication.topLevelWidgets():
            if isinstance(window, BrowserWindow) and window is not self.window:
                window.close()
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

    def open(self, path):
        tab = self.window._new_tab(url=self.origin + path, return_tab=True)
        self.wait(lambda: tab.title() == f"Page {path}" and not tab.page().isLoading())
        return tab

    def test_split_view_closed_tabs_and_site_profiles(self):
        window = self.window
        left, right, other = self.open("/left"), self.open("/right"), self.open("/x")
        window._switch_tab(window.tabs.index(left))
        window.show_beside(right)
        self.assertIs(window.split_tab, right)
        self.assertTrue(left.isVisible() and right.isVisible())
        self.assertFalse(other.isVisible())
        self.assertLess(left.geometry().right(), right.geometry().left())
        self.assertTrue(window._tab_keeps_running(right))
        # Clicking into the other side makes it the current tab.
        inside = right.findChildren(QWidget)
        window._focus_changed(None, inside[0] if inside else right)
        if inside:
            self.assertIs(window.tabs[window.current_tab_index], right)
            self.assertIs(window.split_tab, left)
            self.assertTrue(left.isVisible() and right.isVisible())
        window.close_split_view()
        self.assertIsNone(window.split_tab)
        self.assertEqual(
            [t.isVisible() for t in (left, right)].count(True), 1, "one tab shows"
        )
        window.show_beside(other)
        window._close_tab(window.tabs.index(other))
        self.assertIsNone(window.split_tab)

        # Tab search lists the closed tab, and choosing it reopens it.
        from browser.menus.command_palette import CommandPalette

        palette = CommandPalette(window)
        rows = palette._rows()
        (closed,) = [r for r in rows if r["kind"] == "closed"]
        self.assertEqual(closed["detail"], self.origin + "/x")
        palette.command(
            {"context": palette.context, "action": "choose", "id": closed["id"]}
        )
        self.wait(
            lambda: any(t.url().toString() == self.origin + "/x" for t in window.tabs)
        )
        palette.dispose()
        palette.deleteLater()

        # A site set to open in another profile goes there when typed.
        window.profile_manager.create_profile("work")
        window.set_site_profile("127.0.0.1", "work")
        self.assertEqual(window.site_profile("127.0.0.1"), "work")
        count = len(window.tabs)
        left.setUrl(QUrl(self.origin + "/work"))

        def opened_in_work():
            return [
                w
                for w in QApplication.topLevelWidgets()
                if isinstance(w, BrowserWindow)
                and w is not window
                and w.profile_manager.current_profile_name == "work"
                and any(t.url().toString() == self.origin + "/work" for t in w.tabs)
            ]

        self.wait(opened_in_work)
        # The tab keeps its page (the engine shows the declined address briefly).
        self.wait(lambda: left.url().toString() == self.origin + "/left")
        self.assertEqual(len(window.tabs), count)
        window.set_site_profile("127.0.0.1", None)
        self.assertIsNone(window.site_profile("127.0.0.1"))

    def test_split_view_pairs_two_tabs_until_either_closes(self):
        window = self.window
        left, right, other = self.open("/left"), self.open("/right"), self.open("/x")
        window._switch_tab(window.tabs.index(left))
        window.show_beside(right)

        def shown():
            return [t for t in window.tabs if t.isVisible()]

        self.assertEqual(shown(), [left, right])
        # Another tab shows alone; the pair is not re-made with it.
        window._switch_tab(window.tabs.index(other))
        self.assertEqual(shown(), [other])
        self.assertIsNone(window.split_tab)
        # Selecting either tab of the pair shows the pair again.
        window._switch_tab(window.tabs.index(right))
        self.assertEqual(shown(), [left, right])
        self.assertIs(window.split_tab, left)
        # A page opened from the split (History here) shows alone, at full
        # width, not hidden behind the other side.
        history = window._new_tab(url="steed:history", return_tab=True)
        self.app.processEvents()
        self.assertEqual(shown(), [history])
        self.assertEqual(history.width(), window.tab_container.width())
        window._switch_tab(window.tabs.index(left))
        self.assertEqual(shown(), [left, right])
        # Closing either side ends the split: the other shows alone.
        window._close_tab(window.tabs.index(left))
        self.assertIsNone(window.split_pair)
        window._switch_tab(window.tabs.index(right))
        self.assertEqual(shown(), [right])
        window._switch_tab(window.tabs.index(other))
        self.assertEqual(shown(), [other])

    def test_split_sides_share_the_width_and_the_divider_moves_it(self):
        window = self.window
        # A tab opened while the window was narrow once got only part of the
        # width beside one opened while it was wide.
        window.resize(700, 700)
        narrow = self.open("/narrow")
        window.resize(1300, 700)
        self.wait(lambda: window.tab_container.width() > 1100)
        wide = self.open("/wide")
        window.show_beside(narrow)
        self.app.processEvents()
        divider = window.split_divider
        self.assertTrue(divider.isVisible())
        # The current tab on the left, the one put beside it on the right,
        # the divider between them and the width shared evenly.
        self.assertLess(wide.geometry().right(), divider.geometry().left())
        self.assertLess(divider.geometry().right(), narrow.geometry().left())
        self.assertLessEqual(abs(wide.width() - narrow.width()), 1)
        # Each page lays out to its side's width.
        for tab in (wide, narrow):
            width = []
            tab.page().runJavaScript("innerWidth", width.append)
            self.wait(lambda width=width: width)
            self.assertEqual(width[0], tab.width())
        # Dragging the divider gives one side more room…
        middle = divider.rect().center()
        QTest.mousePress(divider, Qt.MouseButton.LeftButton, pos=middle)
        QTest.mouseMove(divider, middle - QPoint(200, 0))
        QTest.mouseRelease(divider, Qt.MouseButton.LeftButton, pos=middle)
        self.app.processEvents()
        self.assertLess(wide.width(), narrow.width() - 300)
        # …and a double-click shares it evenly again.
        QTest.mouseDClick(divider, Qt.MouseButton.LeftButton)
        self.app.processEvents()
        self.assertLessEqual(abs(wide.width() - narrow.width()), 1)
        window.close_split_view()
        self.assertFalse(divider.isVisible())

    def test_split_view_closes_from_its_button_or_the_tab_menu(self):
        window = self.window
        left, right = self.open("/left"), self.open("/right")
        window._switch_tab(window.tabs.index(left))
        window.show_beside(right)
        self.app.processEvents()
        divider = window.split_divider
        button = divider.close_button
        # A button on the divider, over the top of the split.
        self.assertTrue(button.isVisible())
        self.assertLessEqual(
            abs(button.geometry().center().x() - divider.geometry().center().x()), 1
        )
        self.assertLess(button.geometry().top(), 20)

        def tab_menu(tab):
            with patch.object(window, "_show_html_menu") as shown:
                window._show_tab_menu(window.tabs.index(tab), QPoint(10, 10))
            menu = shown.call_args.args[0]
            return {a.text(): a for a in menu.actions() if not a.isSeparator()}

        items = tab_menu(right)
        self.assertIn("Close split view", items)
        self.assertLessEqual(len(items), 16)  # Close Tab stays in reach.
        other = self.open("/other")
        self.assertNotIn("Close split view", tab_menu(other))
        window._switch_tab(window.tabs.index(left))
        tab_menu(left)["Close split view"].trigger()
        self.assertIsNone(window.split_pair)
        self.assertEqual([t for t in window.tabs if t.isVisible()], [left])
        self.assertFalse(button.isVisible())
        # The button ends it too.
        window.show_beside(right)
        self.app.processEvents()
        self.assertTrue(button.isVisible())
        button.click()
        self.assertIsNone(window.split_pair)
        self.assertFalse(button.isVisible())

    def test_side_tabs_menu_says_below_not_to_the_right(self):
        # Power review, round 12: with tabs on the side the tab menu still
        # said "New Tab to the Right".
        window = self.window
        window._new_tab(url="about:blank")

        def labels():
            with patch.object(window, "_show_html_menu") as shown:
                window._show_tab_menu(0, QPoint(10, 10))
            return [a.text() for a in shown.call_args.args[0].actions()]

        self.assertIn("New tab to the right", labels())
        self.assertIn("Close tabs to the right", labels())
        window.set_side_tabs(True)
        self.assertTrue(window.tab_bar.vertical)
        shown = labels()
        self.assertIn("New tab below", shown)
        self.assertIn("Close tabs below", shown)
        self.assertFalse([text for text in shown if "Right" in text])
        before = len(window.tabs)
        with patch.object(window, "_show_html_menu") as menu:
            window._show_tab_menu(0, QPoint(10, 10))
        next(
            a for a in menu.call_args.args[0].actions() if a.text() == "New tab below"
        ).trigger()
        self.assertEqual(len(window.tabs), before + 1)
        self.assertEqual(window.current_tab_index, 1)

    def test_a_split_side_in_the_mini_player_stays_there(self):
        window = self.window
        left, right = self.open("/left"), self.open("/right")
        window._switch_tab(window.tabs.index(left))
        window.show_beside(right)
        player = window.open_mini_player(right)
        self.wait(lambda: right.parentWidget() is player)
        window._switch_tab(window.tabs.index(left))
        self.app.processEvents()
        self.assertIs(right.parentWidget(), player)
        self.assertFalse(window.split_divider.isVisible())
        self.assertEqual(left.width(), window.tab_container.width())
        # Selecting it brings it back, beside its pair.
        window._switch_tab(window.tabs.index(right))
        self.app.processEvents()
        self.assertIs(right.parentWidget(), window.tab_container)
        self.assertEqual([t for t in window.tabs if t.isVisible()], [left, right])


class Endless(BaseHTTPRequestHandler):
    """A page that is all there at once, with a picture that never comes."""

    release = threading.Event()

    def do_GET(self):
        if self.path == "/hang":
            Endless.release.wait(WAIT_SECONDS * 2)  # Until the test ends.
            return
        body = b"<title>Endless</title><p>All here.</p><img src='/hang'>"
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class EndlessLoadTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from http.server import ThreadingHTTPServer

        cls.app = application()
        Endless.release.clear()
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Endless)
        cls.server.daemon_threads = True
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.origin = f"http://127.0.0.1:{cls.server.server_port}"

    @classmethod
    def tearDownClass(cls):
        Endless.release.set()
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        keep_directory(self.directory)
        self.home = patch("pathlib.Path.home", return_value=Path(self.directory.name))
        self.home.start()
        self.window = BrowserWindow()
        self.window.resize(1200, 700)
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

    def test_a_page_that_never_finishes_loading_stops_spinning_and_can_unload(self):
        # NYT kept its spinner for over a minute and the Memory page offered
        # no Unload for it (power review, r11): a part of a page that never
        # finishes kept the whole tab "loading". Once the page itself is there,
        # it counts as loaded after a while.
        from browser.engine import memory_modes

        window = self.window
        with patch("browser.window.page_events_part.LOAD_SETTLE_MS", 600):
            tab = window._new_tab(url=self.origin + "/", return_tab=True)
            self.wait(lambda: tab.title() == "Endless")
            window._new_tab(url="about:blank")  # It goes to the background.
            index = window.tabs.index(tab)
            # Still loading, spinning, and kept running at first.
            self.assertTrue(tab.page().isLoading())
            self.assertTrue(window.tab_bar.records[index]["loading"])
            self.assertTrue(window._tab_keeps_running(tab))
            self.wait(lambda: tab.load_settled)
            # Not finished (its picture never came), but done for you: no
            # spinner, and Memory saver and the Memory page may unload it.
            self.assertTrue(tab.page().isLoading())
            self.assertFalse(window.tab_bar.records[index]["loading"])
            self.assertFalse(window._tab_keeps_running(tab))
            self.assertTrue(memory_modes.can_unload(window, tab))
            # Another page in it (the engine signals no new load while the
            # last never finished): it spins again, then settles in turn.
            tab.load(QUrl(self.origin + "/again"))
            self.wait(lambda: not tab.load_settled)
            self.assertTrue(window.tab_bar.records[index]["loading"])
            self.assertTrue(window._tab_keeps_running(tab))
            self.wait(lambda: tab.load_settled)
        self.assertEqual(tab.url().path(), "/again")
        self.assertFalse(window.tab_bar.records[index]["loading"])

    def test_a_long_load_settles_in_the_window_its_tab_moved_to(self):
        window = self.window
        with patch("browser.window.page_events_part.LOAD_SETTLE_MS", 600):
            tab = window._new_tab(url=self.origin + "/moved", return_tab=True)
            window._new_tab(url="about:blank")
            self.wait(lambda: tab.title() == "Endless")
            window._move_tab_to_new_window(tab)
            other = tab.browser_window
            self.assertIsNot(other, window)
            self.addCleanup(other.close)
            self.wait(lambda: tab.load_settled)
        self.assertTrue(tab.page().isLoading())
        self.assertFalse(other.tab_bar.records[other.tabs.index(tab)]["loading"])


if __name__ == "__main__":
    unittest.main()
