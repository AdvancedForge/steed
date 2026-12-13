"""Switching a window's profile keeps the tabs it leaves (temporary homes)."""

import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from PyQt6 import sip
from PyQt6.QtCore import QCoreApplication, QEvent, QRect, QUrl
from qt_test_support import WAIT_SECONDS, application, keep_directory

import browser.tabs.tab_manager as tab_manager
from browser.window.browser_window import BrowserWindow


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

    def once_released(self, change):
        """change() succeeds once the pages of the profile a window left are
        gone (a moment after, as the event loop deletes them)."""

        def attempt():
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            return change()

        self.wait(attempt)

    def open_tabs(self, window, pages):
        for page in pages:
            window._new_tab(url=page, index=len(window.tabs))
        window._save_current_tabs()

    def second_window(self, pages, profile=None):
        profile = profile or self.window.profile_manager.current_profile_name
        other = self.window._open_window(profile, states=[])
        self.windows.append(other)
        self.open_tabs(other, pages)
        return other

    def start_again(self):
        """Start as a new process would (nothing of the old one's open
        windows): the first window and the windows it reopened."""
        tab_manager._OPEN.clear()
        getattr(tab_manager, "_AWAY_AT", {}).clear()
        getattr(tab_manager, "_FRAMES", {}).clear()
        getattr(tab_manager, "_PAGES", {}).clear()
        self.window = BrowserWindow()
        self.window.show()
        opened = [self.window, *self.window._child_windows]
        self.windows = list(opened)
        return opened

    def restart(self):
        self.window.quit_steed()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        return self.start_again()

    @staticmethod
    def showing(windows, profile):
        return [w for w in windows if w.profile_manager.current_profile_name == profile]

    def test_every_profiles_windows_come_back_after_a_restart(self):
        # Only the startup profile's windows came back; a Work window lost its
        # tabs until Work was opened again, and no window kept where it was.
        window = self.window
        self.open_tabs(window, ["https://example.org/a"])
        window.setGeometry(QRect(20, 30, 500, 400))
        other = self.second_window(["https://example.org/b", "https://example.org/c"])
        other._set_tab_group_existing(len(other.tabs) - 1, "Reading")
        other._set_pinned(other.tabs[1], True)
        other._save_current_tabs()
        window.profile_manager.create_profile("Work")
        work = self.second_window(["https://example.org/w"], profile="Work")
        work.showMaximized()
        self.app.processEvents()
        work._save_current_tabs()
        window._save_current_tabs()
        opened = self.restart()
        self.assertEqual(len(opened), 3)
        (work,) = self.showing(opened, "Work")
        self.assertIn("https://example.org/w", urls(work))
        self.assertTrue(work.isMaximized())
        first, second = sorted(
            self.showing(opened, "global"), key=lambda w: len(w.tabs)
        )
        self.assertIn("https://example.org/a", urls(first))
        self.assertEqual(first.geometry(), QRect(20, 30, 500, 400))
        self.assertIn("https://example.org/c", urls(second))
        grouped = next(t for t in second.tabs if t.group_id)
        self.assertEqual(second.tab_manager.groups[grouped.group_id].name, "Reading")
        self.assertEqual([t.pinned for t in second.tabs][:1], [True])

    def test_every_profiles_windows_come_back_after_a_crash(self):
        # What a crash leaves: the files as they were while Steed ran.
        window = self.window
        self.open_tabs(window, ["https://example.org/a"])
        window.profile_manager.create_profile("Work")
        work = self.second_window(["https://example.org/w"], profile="Work")
        work.setGeometry(QRect(40, 50, 520, 360))
        self.wait(
            lambda: (
                {"x": 40, "y": 50, "width": 520, "height": 360, "maximized": False}
                in json.loads(work.tab_manager.tabs_file.read_text()).get("frames", [])
            )
        )
        config_dir = window.config.config_dir
        files = [
            config_dir / "open_profiles.json",
            window.tab_manager.tabs_file,
            work.tab_manager.tabs_file,
        ]
        left = {path: path.read_bytes() for path in files if path.exists()}
        self.close_all()  # One by one, as if not quitting.
        for path, data in left.items():
            path.write_bytes(data)
        opened = self.start_again()
        (work,) = self.showing(opened, "Work")
        self.assertIn("https://example.org/w", urls(work))
        self.assertEqual(work.geometry(), QRect(40, 50, 520, 360))
        (mine,) = self.showing(opened, "global")
        self.assertIn("https://example.org/a", urls(mine))

    def test_closed_and_incognito_windows_do_not_come_back(self):
        window = self.window
        self.open_tabs(window, ["https://example.org/a"])
        window.profile_manager.create_profile("Work")
        work = self.second_window(["https://example.org/w"], profile="Work")
        private = self.second_window(["https://example.org/secret"], "search")
        work.close()
        recorded = window.config.config_dir / "open_profiles.json"
        self.assertEqual(json.loads(recorded.read_text())["profiles"], ["global"])
        self.assertTrue(private.isVisible())
        opened = self.restart()
        self.assertEqual(
            [w.profile_manager.current_profile_name for w in opened], ["global"]
        )
        self.assertEqual(urls(self.window)[-1], "https://example.org/a")

    def test_the_profile_open_when_steed_closed_comes_back_not_the_startup_one(
        self,
    ):
        window = self.window
        window.profile_manager.create_profile("Work")
        window._switch_to_profile("Work")
        self.open_tabs(window, ["https://example.org/w"])
        opened = self.restart()
        self.assertEqual(
            [w.profile_manager.current_profile_name for w in opened], ["Work"]
        )
        self.assertIn("https://example.org/w", urls(self.window))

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
        opened = self.restart()
        shown = sorted(tuple(urls(w)) for w in opened)
        self.assertIn(tuple(kept), shown)
        self.assertTrue(any("https://example.org/stayed" in w for w in shown))
        # The window that showed Work comes back showing Work's tabs.
        (work_window,) = self.showing(opened, "Work")
        self.assertEqual(urls(work_window), work)

    def test_a_renamed_or_deleted_profiles_name_starts_clean(self):
        # A window switched away from Work keeps Work's tabs for switching
        # back, and Steed keeps Work's closed tabs, site settings and user
        # scripts by its name. Renamed (Settings offers it for the startup
        # profile too) or deleted, Work left them under that name: a new
        # profile called Work got them, and the renamed one lost the closed
        # tabs.
        window = self.window
        manager = window.profile_manager
        registry = manager.registry
        for verb in ("rename", "delete"):
            manager.create_profile("Work")
            window._switch_to_profile("Work")
            self.open_tabs(
                window, ["https://example.org/work-one", "https://example.org/two"]
            )
            window._close_tab(len(window.tabs) - 1)
            work = urls(window)
            registry.site_settings("Work").set("example.org", "zoom", 1.5)
            registry.user_scripts("Work").save(
                {"name": "Work's style", "sites": "example.org", "css": "p {}"}
            )
            window._switch_to_profile("global")
            if verb == "rename":
                self.once_released(lambda: manager.rename_profile("Work", "Office"))
                window._switch_to_profile("Office")
                self.assertEqual(urls(window), work)
                self.assertTrue(window.closed_tabs.available("Office"))
                site = registry.site_settings("Office").get("example.org")
                self.assertEqual(site["zoom"], 1.5)
                self.assertEqual(len(registry.user_scripts("Office").entries), 1)
                window._switch_to_profile("global")
            else:
                self.once_released(lambda: manager.delete_profile("Work"))
            manager.create_profile("Work")
            window._switch_to_profile("Work")
            self.assertNotIn("https://example.org/work-one", urls(window))
            self.assertFalse(window.closed_tabs.available("Work"))
            self.assertNotEqual(
                registry.site_settings("Work").get("example.org")["zoom"], 1.5
            )
            self.assertEqual(registry.user_scripts("Work").entries, [])
            window._switch_to_profile("global")
            self.once_released(lambda: manager.delete_profile("Work"))

    def test_ctrl_shift_t_reopens_a_closed_window_when_no_tab_closed_since(self):
        other = self.second_window(["https://example.org/closed-one"])
        other.close()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        window = self.window
        self.assertTrue(window.restore_tab_action.isEnabled())
        # A tab closed after the window comes back first, then the window.
        self.open_tabs(window, ["https://example.org/tab"])
        window._close_tab(len(window.tabs) - 1)
        children = list(window._child_windows)
        window.restore_tab_action.trigger()
        self.assertEqual(len(window.tabs), 2)
        self.assertEqual(
            window.tabs[-1].tab_id, window.tab_manager.tab_states[-1].tab_id
        )
        self.assertEqual(window._child_windows, children)
        window.restore_tab_action.trigger()
        reopened = window._child_windows[-1]
        self.windows.append(reopened)
        self.assertIn("https://example.org/closed-one", urls(reopened))
        self.assertFalse(window.restore_tab_action.isEnabled())

    def test_tabs_a_switch_left_are_listed_and_ctrl_shift_t_brings_them_back(self):
        window = self.window
        self.open_tabs(window, ["https://example.org/left"])
        left = urls(window)
        other = self.second_window(["https://example.org/stays"])
        window.profile_manager.create_profile("Work")
        window._switch_to_profile("Work")
        # The other Global window lists them, saying where they went.
        other.closed_windows_menu.aboutToShow.emit()
        labels = [a.text() for a in other.closed_windows_menu.actions()]
        self.assertEqual(len(labels), 1)
        self.assertIn("and 1 more · switched to Work", labels[0])
        self.assertTrue(other.restore_tab_action.isEnabled())
        other.restore_tab_action.trigger()
        reopened = other._child_windows[-1]
        self.windows.append(reopened)
        self.assertEqual(urls(reopened), left)
        # Shown there now: switching back starts this window afresh, once.
        window._switch_to_profile("global")
        self.assertEqual(len(window.tabs), 1)
        other.closed_windows_menu.aboutToShow.emit()
        self.assertEqual(
            [a.text() for a in other.closed_windows_menu.actions()],
            ["No closed windows"],
        )

    def test_a_last_sessions_window_not_reopened_is_listed(self):
        window = self.window
        window.profile_manager.create_profile("Work")
        window._switch_to_profile("Work")
        self.open_tabs(window, ["https://example.org/work-one"])
        self.second_window(["https://example.org/work-two"])
        # Not restored at the start: Work's windows wait in its session.
        window.config.set("restore_tabs_on_startup", False)
        self.restart()
        self.window._switch_to_profile("Work")
        self.assertIn("https://example.org/work-one", urls(self.window))
        self.window._fill_closed_windows_menu()
        (action,) = self.window.closed_windows_menu.actions()
        self.assertIn("from your last session", action.text())
        action.trigger()
        reopened = self.window._child_windows[-1]
        self.windows.append(reopened)
        self.assertIn("https://example.org/work-two", urls(reopened))

    def test_switching_to_a_profile_shown_elsewhere_says_where_its_tabs_are(self):
        window = self.window
        self.open_tabs(window, ["https://example.org/mine"])
        window.profile_manager.create_profile("Work")
        work = window._pop_out_profile_named("Work")
        self.windows.append(work)
        # The Work window switches to Global, which this window shows.
        work._switch_to_profile("global")
        self.assertEqual(len(work.tabs), 1)
        (toast,) = work._toasts
        self.assertEqual(toast.title.text(), "Global is open in another window too")
        with patch.object(window, "raise_") as raised:
            toast.on_click()
        raised.assert_called_once()
        self.assertIn("https://example.org/mine", urls(window))

    def js(self, host, script):
        out = []
        host.surface.page.runJavaScript(script, out.append)
        self.wait(lambda: bool(out))
        return out[0]

    def test_window_shortcuts_close_the_profile_menu_and_run(self):
        # Power review, round 13: with the profile menu open, Ctrl+Shift+1
        # did nothing until Escape. The menu the profile button opens (Steed's
        # own, or Qt's in the plain interface) has the keyboard: the arrow keys
        # move in it, and a window shortcut closes it and runs.
        from PyQt6.QtCore import Qt
        from PyQt6.QtTest import QTest
        from PyQt6.QtWidgets import QApplication

        window = self.window
        window.profile_manager.create_profile("Work")
        button = window.address_bar.profile_btn
        self.wait(button.isVisible)
        held = Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier
        QTest.mouseClick(button, Qt.MouseButton.LeftButton)
        self.wait(lambda: window._html_menu is not None)
        menu = window._html_menu
        self.wait(lambda: menu.surface.ready)
        self.wait(lambda: bool(self.js(menu, "!!state")))
        self.wait(
            lambda: (
                QApplication.focusWidget() is not None
                and QApplication.focusWidget().window() is menu
            )
        )
        self.assertIs(QApplication.activePopupWidget(), menu)
        QTest.keyClick(menu.windowHandle(), Qt.Key.Key_Down)
        focused = "document.activeElement?.querySelector('.label')?.textContent"
        self.wait(lambda: self.js(menu, focused) == "New profile…")
        # Work is Ctrl+Shift+2.
        QTest.keyClick(menu.windowHandle(), Qt.Key.Key_2, held)
        self.wait(lambda: window.profile_manager.current_profile_name == "Work")
        self.assertTrue(menu.closed)
        # The plain interface's Qt menu does the same.
        with patch("browser.surfaces.interface_mode.native", return_value=True):
            QTest.mouseClick(button, Qt.MouseButton.LeftButton)
        qmenu = window._layout_menus["profile"]
        self.wait(qmenu.isVisible)
        QTest.keyClick(qmenu.windowHandle(), Qt.Key.Key_Down)
        self.assertIsNotNone(qmenu.activeAction())
        QTest.keyClick(qmenu.windowHandle(), Qt.Key.Key_1, held)
        self.wait(lambda: window.profile_manager.current_profile_name == "global")
        self.assertFalse(qmenu.isVisible())

    def test_a_shifted_digit_from_a_keyboard_still_matches(self):
        from PyQt6.QtCore import QEvent, Qt
        from PyQt6.QtGui import QKeyEvent

        from browser.menus.menu_keys import window_shortcut

        window = self.window
        window.profile_manager.create_profile("Work")
        # Ctrl+Shift+2 on a US keyboard: "@" with the 2 key's code.
        event = QKeyEvent(
            QEvent.Type.KeyPress,
            Qt.Key.Key_At,
            Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier,
            11,
            0x40,
            0,
            "@",
        )
        run = window_shortcut(window, event)
        self.assertIsNotNone(run)
        run()
        self.assertEqual(window.profile_manager.current_profile_name, "Work")
        # A menu's own keys are not shortcuts.
        plain = QKeyEvent(
            QEvent.Type.KeyPress, Qt.Key.Key_Down, Qt.KeyboardModifier.NoModifier
        )
        self.assertIsNone(window_shortcut(window, plain))

    def test_incognitos_profile_menu_leaves_out_rename_and_delete(self):
        window = self.window
        menu = window._layout_menus["profile"]

        def shown():
            menu.aboutToShow.emit()
            return [a.text() for a in menu.actions() if a.isVisible() and a.text()]

        self.assertIn("Rename profile…", shown())
        self.assertIn("Delete profile…", shown())
        window._switch_to_profile("search")
        items = shown()
        self.assertNotIn("Rename profile…", items)
        self.assertNotIn("Delete profile…", items)
        self.assertIn("Switch to incognito and back", items)
        self.assertIn("Manage profiles…", items)
        window.toggle_incognito()
        self.assertIn("Rename profile…", shown())

    def test_a_windows_profile_notes_go_when_it_switches_again(self):
        window = self.window
        with patch(
            "browser.window.profiles_part.QInputDialog.getText",
            return_value=("Work", True),
        ):
            window._new_profile_window()
        work = window._child_windows[-1]
        self.windows.append(work)
        self.assertEqual(
            [t.title.text() for t in work._toasts], ["Work opened in a new window"]
        )
        work._switch_to_profile("global")
        self.assertEqual(
            [t.title.text() for t in work._toasts],
            ["Global is open in another window too"],
        )

    def test_a_window_of_new_tabs_alone_is_not_kept_to_reopen(self):
        window = self.window
        other = self.second_window([])
        window.profile_manager.create_profile("Work")
        other._switch_to_profile("Work")
        self.assertEqual(window.closed_windows(), [])
        self.assertNotIn("kept", other.status_bar.currentMessage())
        # One tab kept says so in the singular.
        other._switch_to_profile("global")
        other.tabs[0].setUrl(QUrl("https://example.org/only"))
        other._save_current_tabs()
        other._switch_to_profile("Work")
        self.assertIn(
            "Global's 1 tab is kept for this window", other.status_bar.currentMessage()
        )
        self.assertIn("to see it again", other.status_bar.currentMessage())


if __name__ == "__main__":
    unittest.main()
