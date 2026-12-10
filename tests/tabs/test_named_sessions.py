"""Named sessions: windows saved under a name, listed, opened, updated,
renamed and deleted, per profile."""

import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from PyQt6 import sip
from PyQt6.QtCore import QCoreApplication, QEvent, QPoint
from qt_test_support import WAIT_SECONDS, application, keep_directory

from browser.tabs import named_sessions
from browser.tabs.named_sessions import NamedSessions
from browser.tabs.tab_manager import TabState


def state(url, title=""):
    return TabState(url=url, title=title or url)


class StoreTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.sessions = NamedSessions(Path(directory.name))

    def test_save_list_rename_update_and_delete(self):
        trip = self.sessions.save("  Trip   planning ", [[state("https://a.example/")]])
        self.assertEqual(trip["name"], "Trip planning")
        work = self.sessions.save(
            "work", [[state("https://b.example/")], []], scope="all"
        )
        self.assertEqual(len(work["windows"]), 1)
        self.assertEqual(
            [e["name"] for e in self.sessions.entries()], ["Trip planning", "work"]
        )
        with self.assertRaisesRegex(ValueError, "already named"):
            self.sessions.save("TRIP planning", [[state("https://c.example/")]])
        with self.assertRaises(ValueError):
            self.sessions.save("Empty", [[]])
        with self.assertRaises(ValueError):
            self.sessions.save("   ", [[state("https://c.example/")]])
        with self.assertRaisesRegex(ValueError, "already named"):
            self.sessions.rename(work["id"], "trip planning")
        self.sessions.rename(work["id"], "Office")
        self.sessions.update(
            trip["id"], [[state("https://a.example/"), state("https://d.example/")]]
        )
        entry = self.sessions.get(trip["id"])
        self.assertEqual(len(entry["windows"][0]), 2)
        self.assertEqual(entry["scope"], "window")
        self.assertEqual(self.sessions.named("office")["scope"], "all")
        self.sessions.delete(trip["id"])
        self.assertEqual([e["name"] for e in self.sessions.entries()], ["Office"])
        with self.assertRaises(ValueError):
            self.sessions.update(trip["id"], [[state("https://a.example/")]])

    def test_the_file_is_checked_and_incognito_keeps_none(self):
        self.sessions.path.write_text(
            json.dumps(
                [
                    {
                        "id": "a",
                        "name": "Kept",
                        "windows": [[{"url": "https://a.example/"}]],
                    },
                    {
                        "id": "b",
                        "name": "",
                        "windows": [[{"url": "https://b.example/"}]],
                    },
                    {"id": "c", "name": "No tabs", "windows": [[]]},
                    "junk",
                ]
            )
        )
        self.assertEqual([e["name"] for e in self.sessions.entries()], ["Kept"])
        private = NamedSessions(Path())
        with self.assertRaises(ValueError):
            private.save("x", [[state("https://a.example/")]])
        self.assertEqual(private.entries(), [])


class WindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = application()

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        keep_directory(self.directory)
        self.home = patch("pathlib.Path.home", return_value=Path(self.directory.name))
        self.home.start()
        from browser.window.browser_window import BrowserWindow

        self.window = BrowserWindow()
        self.window.show()
        self.windows = [self.window]
        self.profile = self.window.profile_manager.current_profile_name

    def tearDown(self):
        for window in reversed(self.windows):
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

    def urls(self, window):
        return [t.url().toString() or t.pending_url.toString() for t in window.tabs]

    def second_window(self, urls):
        other = self.window._open_window(self.profile)
        self.windows.append(other)
        for url in urls:
            other._new_tab(url=url)
        return other

    def test_save_this_window_or_all_and_open_in_new_windows(self):
        tab = self.window._new_tab(url="https://example.org/trip", return_tab=True)
        self.window._set_tab_group_existing(self.window.tabs.index(tab), "Trip")
        other = self.second_window(["https://example.org/elsewhere"])
        one = named_sessions.save(self.window, "Just this", "window")
        both = named_sessions.save(self.window, "Everything", "all")
        self.assertEqual(len(one["windows"]), 1)
        self.assertEqual(len(both["windows"]), 2)
        self.assertIn(
            "https://example.org/elsewhere",
            [s.url for w in both["windows"] for s in w],
        )
        self.assertEqual([g["name"] for g in both["groups"]], ["Trip"])
        opened = named_sessions.open_session(self.window, both["id"])
        self.windows.extend(opened)
        self.assertEqual(len(opened), 2)
        trip = next(
            t
            for w in opened
            for t in w.tabs
            if t.url().toString().endswith("/trip")
            or (t.pending_url and t.pending_url.toString().endswith("/trip"))
        )
        # Its own tab and group: the open ones are untouched.
        self.assertNotEqual(trip.tab_id, tab.tab_id)
        self.assertEqual(trip.group, "Trip 2")
        self.assertEqual(tab.group, "Trip")
        self.assertIn("https://example.org/elsewhere", self.urls(other))

    def test_open_here_replaces_this_windows_tabs_and_keeps_them_in_history(self):
        self.window._new_tab(url="https://example.org/saved")
        saved = named_sessions.save(self.window, "Saved", "window")
        for tab in list(self.window.tabs):
            if "saved" in self.window._tab_url(tab):
                self.window._close_tab_object(tab)
        self.window._new_tab(url="https://example.org/current")
        before = len(self.window._session_history().entries())
        (window,) = named_sessions.open_session(self.window, saved["id"], True)
        self.assertIs(window, self.window)
        self.wait(lambda: all("current" not in u for u in self.urls(self.window)))
        self.assertIn("https://example.org/saved", self.urls(self.window))
        history = self.window._session_history().entries()
        self.assertEqual(len(history), before + 1)
        self.assertIn(
            "https://example.org/current", [s.url for s in history[0]["windows"][0]]
        )

    def test_open_closes_sessions_and_its_windows_come_in_front(self):
        # After Open, Sessions stayed over the windows it had opened, and
        # closing it brought this window back in front of them (everyday
        # walk, round 18).
        from PyQt6.QtWidgets import QApplication

        self.window._new_tab(url="https://example.org/kept")
        named_sessions.save(self.window, "Kept", "window")
        self.window.activateWindow()
        self.wait(lambda: QApplication.activeWindow() is self.window)
        host = self.window.open_sessions()
        self.wait(host.isVisible)
        host.activateWindow()
        self.wait(lambda: QApplication.activeWindow() is host)
        opened = host.source.open_selected()
        self.windows.extend(opened)
        (window,) = opened
        end = time.monotonic() + 0.5
        while time.monotonic() < end:
            self.app.processEvents()
            time.sleep(0.01)
        self.assertFalse(host.isVisible())
        self.assertIs(QApplication.activeWindow(), window)

    def test_update_takes_what_is_open_now(self):
        self.window._new_tab(url="https://example.org/first")
        entry = named_sessions.save(self.window, "Growing", "window")
        self.window._new_tab(url="https://example.org/second")
        named_sessions.update(self.window, entry["id"])
        urls = [
            s.url
            for s in named_sessions.store(self.window).get(entry["id"])["windows"][0]
        ]
        self.assertIn("https://example.org/second", urls)

    def test_dialog_menus_and_palette(self):
        from browser.menus.command_palette import menu_commands
        from browser.tabs.named_sessions_dialog import NamedSessionsDialog

        names = {text for _, text, _ in menu_commands(self.window._layout_menus)}
        self.assertTrue({"Save session…", "Sessions…"} <= names)
        with patch.object(self.window, "_show_html_menu") as shown:
            self.window._show_tab_menu(0, QPoint(1, 1))
        menu = shown.call_args[0][0]
        more = next(a.menu() for a in menu.actions() if a.text() == "More")
        self.assertIn("Save window as session…", [a.text() for a in more.actions()])
        self.window._new_tab(url="https://example.org/listed")
        dialog = NamedSessionsDialog(self.window, save=True)
        try:
            self.assertTrue(dialog.name.text().startswith("Session "))
            self.assertFalse(dialog.open_button.isEnabled())
            dialog.name.setText("Reading")
            self.assertIsNotNone(dialog.save_new("window"))
            self.assertEqual(dialog.list.count(), 1)
            self.assertIn("Reading", dialog.list.item(0).text())
            tips = [
                dialog.preview.item(i).toolTip() for i in range(dialog.preview.count())
            ]
            self.assertIn("https://example.org/listed", tips)
            dialog.name.setText("reading")
            self.assertIsNone(dialog.save_new("window"))
            self.assertIn("already named", dialog.status.text())
            self.assertEqual(
                dialog.rename_selected("Evening reading")["name"], "Evening reading"
            )
            self.assertIsNotNone(dialog.update_selected())
            with patch.object(
                self.window, "_open_window", wraps=self.window._open_window
            ) as opened:
                self.windows.extend(dialog.open_selected())
            self.assertEqual(opened.call_count, 1)
            dialog.delete_selected()
            self.assertEqual(named_sessions.store(self.window).entries(), [])
        finally:
            dialog.deleteLater()
        saved = self.window._save_window_as_session("From the tab menu")
        self.assertEqual(saved["name"], "From the tab menu")


if __name__ == "__main__":
    unittest.main()
