"""Per-window sessions, fresh second windows, and moving tabs between windows."""

import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from PyQt6 import sip
from PyQt6.QtCore import QCoreApplication, QEvent, QPoint, QRect, Qt, QUrl
from qt_test_support import WAIT_SECONDS, application, keep_directory

from browser import tab_manager
from browser.browser_window import _TAB_DRAGS, BrowserWindow
from services.start_pages import profile_title


class TabWindowTests(unittest.TestCase):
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
        self.windows = []

    def tearDown(self):
        for window in reversed(self.windows):
            if not sip.isdeleted(window):
                window.close()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        tab_manager._OPEN.clear()
        _TAB_DRAGS.clear()
        self.home_patch.stop()

    def root(self):
        window = BrowserWindow()
        window.show()
        self.windows.append(window)
        return window

    def settle(self):
        deadline = time.monotonic() + 0.3
        while time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(0.01)

    def session(self, window):
        return json.loads(window.tab_manager.tabs_file.read_text())

    def urls(self, window):
        return [window._tab_url(tab) for tab in window.tabs]

    def test_any_profile_opens_in_its_own_window_and_this_one_keeps_its_own(self):
        root = self.root()
        before = root.profile_manager.current_profile_name
        with patch(
            "browser.browser_window.QInputDialog.getText", return_value=("Work", True)
        ):
            root._new_profile_window()
        child = root._child_windows[-1]
        self.windows.append(child)
        self.assertEqual(child.profile_manager.current_profile_name, "Work")
        self.assertEqual(root.profile_manager.current_profile_name, before)
        # The new window says so (it opens in front of this one).
        (toast,) = child._toasts
        self.assertEqual(toast.title.text(), "Work opened in a new window")
        root._fill_profile_windows_menu()
        labels = [a.text() for a in root.profile_windows_menu.actions() if a.text()]
        self.assertIn("Work", labels)
        self.assertIn("Incognito", labels)
        self.assertIn(profile_title(before) + " (this window's profile)", labels)
        work = next(
            a for a in root.profile_windows_menu.actions() if a.text() == "Work"
        )
        work.trigger()
        self.windows.append(root._child_windows[-1])
        self.assertEqual(
            root._child_windows[-1].profile_manager.current_profile_name, "Work"
        )

    def test_a_new_profiles_window_comes_in_front_of_this_one(self):
        # Ctrl+Alt+N left the new window behind this one (power walk, round
        # 18): the dialog naming the profile gave this window the keyboard
        # back as it closed, after the new window had shown.
        from PyQt6.QtCore import QTimer
        from PyQt6.QtWidgets import QApplication

        from ui.html_dialog import HtmlDialog

        root = self.root()
        root.activateWindow()
        self.wait(lambda: QApplication.activeWindow() is root)

        def name_it():
            for widget in QApplication.topLevelWidgets():
                if isinstance(widget, HtmlDialog) and widget.isVisible():
                    if not widget.closed:
                        widget.source.setTextValue("Work")
                        widget.source.accept()
                        return
            QTimer.singleShot(50, name_it)

        QTimer.singleShot(0, name_it)
        root._new_profile_window()
        child = root._child_windows[-1]
        self.windows.append(child)
        self.assertEqual(child.profile_manager.current_profile_name, "Work")
        self.settle()
        self.assertIs(QApplication.activeWindow(), child)

    def test_workspaces_put_tabs_away_and_bring_them_back(self):
        root = self.root()
        root._new_tab(url="https://work.example/doc")
        self.settle()
        with patch(
            "browser.browser_window.QInputDialog.getText", return_value=("Trip", True)
        ):
            root.new_workspace()
        self.assertEqual(root.workspace, "Trip")
        self.assertNotIn("https://work.example/doc", self.urls(root))
        self.assertIn("(Trip)", root.windowTitle())
        root._new_tab(url="https://flights.example/")
        self.settle()
        root.switch_workspace("Main")
        self.assertIn("https://work.example/doc", self.urls(root))
        self.assertNotIn("https://flights.example/", self.urls(root))
        root._fill_workspaces_menu()
        names = [a.text() for a in root.workspaces_menu.actions()]
        self.assertIn("Trip", names)
        # Many workspaces: type to find one.
        with patch(
            "browser.browser_window.QInputDialog.getItem", return_value=("Trip", True)
        ):
            root.choose_workspace()
        self.assertIn("https://flights.example/", self.urls(root))
        with patch(
            "browser.browser_window.QInputDialog.getItem", return_value=("Taxes", True)
        ):
            root.choose_workspace()  # A new name makes a workspace.
        self.assertEqual(root.workspace, "Taxes")
        self.assertEqual(root._workspaces().names(), ["Main", "Taxes", "Trip"])
        root.delete_workspace()
        self.assertEqual(root.workspace, "Main")
        self.assertIn("https://work.example/doc", self.urls(root))
        self.assertNotIn("Taxes", root._workspaces().names())

    def test_workspace_switcher_agent_rules_and_tabs_kept_everywhere(self):
        root = self.root()
        self.assertFalse(root.address_bar.workspace_btn.isVisible())
        root._new_tab(url="https://mail.example/")
        self.settle()
        mail = next(t for t in root.tabs if t.url().host() == "mail.example")
        root._switch_tab(root.tabs.index(mail))
        store = root._workspaces()
        store.toggle_everywhere("https://mail.example/")
        with patch(
            "browser.browser_window.QInputDialog.getText", return_value=("Work", True)
        ):
            root.new_workspace()
        self.assertTrue(root.address_bar.workspace_btn.isVisible())
        self.assertEqual(root.address_bar.workspace_btn.text(), "Work")
        # Kept in every workspace: still open after the switch.
        self.assertIn("https://mail.example/", self.urls(root))
        self.assertEqual(root.workspace_agents(), "allowed")
        root.set_workspace_agents("never")
        self.assertEqual(root.workspace_agents(), "never")
        with self.assertRaises(ValueError):
            root.delegate_tabs("task")
        root._toggle_agent_sidebar(True)
        sidebar = root.agent_sidebar
        sidebar.state["available"] = True
        sidebar.start_chat()
        self.assertIn("not allowed in this workspace", sidebar._error)
        root.switch_workspace("Main")
        self.assertEqual(root.workspace_agents(), "allowed")

    def test_a_new_window_wears_steeds_colour_until_its_page_draws(self):
        # The engine's white showed first in a new window, a flash before New
        # Tab in a dark theme. Websites keep the white they expect.
        import re

        from browser.config import Config

        Config().update({"dark_mode": True})
        window = self.root().new_window()
        self.windows.append(window)
        tab = window.tabs[window.current_tab_index]
        before = tab.page().backgroundColor()
        self.assertLess(before.lightness(), 80)

        def wait(done):
            deadline = time.monotonic() + WAIT_SECONDS
            while not done():
                self.assertLess(time.monotonic(), deadline)
                self.app.processEvents()
                time.sleep(0.01)

        # The colour the page then draws itself: no change when it comes.
        def drawn():
            found = []
            tab.page().runJavaScript(
                "location.protocol === 'steed:' && document.body"
                " ? getComputedStyle(document.body).backgroundColor : ''",
                found.append,
            )
            wait(lambda: found)
            return found[0] if found[0] not in ("", "rgba(0, 0, 0, 0)") else None

        wait(lambda: drawn() is not None)
        colour = drawn()
        rgb = [int(n) for n in re.findall(r"\d+", colour)[:3]]
        self.assertEqual([before.red(), before.green(), before.blue()], rgb)
        tab.setUrl(QUrl("data:text/html,<p>A site</p>"))
        wait(lambda: tab.page().backgroundColor().name() == "#ffffff")

    def test_second_window_starts_fresh_and_each_window_saves_its_own_tabs(self):
        root = self.root()
        root._new_tab(url="about:blank#one")
        before = len(root.tabs)
        root._pop_out_profile_named(root.profile_manager.current_profile_name)
        child = root._child_windows[-1]
        self.assertEqual(len(child.tabs), 1)
        self.assertEqual(len(root.tabs), before)
        child._new_tab(url="about:blank#child")
        root._save_current_tabs()
        windows = self.session(root)["windows"]
        self.assertEqual(len(windows), 2)
        self.assertEqual(self.session(root)["version"], 2)
        # Closing a non-last window drops its tabs from the session.
        child.close()
        self.settle()
        self.assertEqual(len(self.session(root)["windows"]), 1)

    def test_quitting_keeps_every_window_and_restart_reopens_them(self):
        root = self.root()
        root._new_tab(url="about:blank#root")
        root._pop_out_profile_named(root.profile_manager.current_profile_name)
        child = root._child_windows[-1]
        child._new_tab(url="about:blank#child")
        root.quit_steed()  # Ctrl+Q
        self.settle()
        tab_manager._OPEN.clear()
        restarted = self.root()
        self.assertIn("about:blank#root", self.urls(restarted))
        reopened = [w for w in restarted._child_windows if not sip.isdeleted(w)]
        self.assertEqual(len(reopened), 1)
        self.assertIn("about:blank#child", self.urls(reopened[0]))
        self.assertNotIn("about:blank#child", self.urls(restarted))

    def test_closing_the_first_window_leaves_the_other_and_only_it_returns(self):
        root = self.root()
        root._new_tab(url="about:blank#root")
        root._pop_out_profile_named(root.profile_manager.current_profile_name)
        child = root._child_windows[-1]
        child._new_tab(url="about:blank#child")
        root.close()
        self.settle()
        self.assertTrue(child.isVisible() and not child._closing)
        child.close()  # Now the last window: kept for next time.
        self.settle()
        tab_manager._OPEN.clear()
        restarted = self.root()
        self.assertIn("about:blank#child", self.urls(restarted))
        self.assertNotIn("about:blank#root", self.urls(restarted))

    def test_old_single_list_sessions_still_load(self):
        root = self.root()
        root.close()
        self.settle()
        tab_manager._OPEN.clear()
        tabs_file = root.tab_manager.tabs_file
        tabs_file.write_text(
            json.dumps([{"url": "about:blank#legacy", "title": "Legacy"}])
        )
        restarted = self.root()
        self.assertEqual(self.urls(restarted), ["about:blank#legacy"])

    def test_moving_tabs_to_new_and_existing_windows(self):
        root = self.root()
        root._new_tab(url="about:blank#moving")
        root._new_tab(url="about:blank#second")
        moving = root.tabs[-2]
        target = root._move_tab(moving)
        self.assertNotIn(moving, root.tabs)
        self.assertEqual(self.urls(target), ["about:blank#moving"])
        profile = root.profile_manager.current_profile_name
        self.assertFalse(
            any(
                closed.state.url == "about:blank#moving"
                for closed in root.closed_tabs.entries(profile)
            )
        )
        second = root.tabs[-1]
        root._move_tab(second, target)
        self.assertIn("about:blank#second", self.urls(target))
        # A window's last tab cannot be moved away.
        self.assertEqual(len(root.tabs), 1)
        self.assertIsNone(root._move_tab(root.tabs[0], target))
        self.assertEqual(len(root.tabs), 1)

    def test_move_tab_to_window_counts_each_windows_tabs(self):
        # It said "(1 tabs)", in English whatever language Steed was shown in.
        from browser import i18n

        root = self.root()
        root._new_tab(url="about:blank#one")
        root._new_tab(url="about:blank#two")
        target = root._move_tab(root.tabs[-1])
        self.windows.append(target)

        def other_window():
            with patch.object(root, "_show_html_menu") as shown:
                root._show_tab_menu(0, QPoint(10, 10))
            menu = shown.call_args.args[0]
            move = next(
                a.menu()
                for a in menu.actions()
                if a.menu() is not None and a.text() == "Move tab to window"
            )
            # After New window, one line per other window of this profile.
            lines = [a.text() for a in move.actions() if not a.isSeparator()][1:]
            return lines[root._same_profile_windows().index(target)]

        self.assertEqual(len(target.tabs), 1)
        self.assertTrue(other_window().endswith(" (1 tab)"), other_window())
        target._new_tab(url="about:blank#three")
        self.assertTrue(other_window().endswith(" (2 tabs)"), other_window())
        i18n.use("fr-CA")
        try:
            self.assertTrue(other_window().endswith(" (2 onglets)"), other_window())
        finally:
            i18n.use(i18n.ENGLISH)

    def wait(self, predicate, timeout=WAIT_SECONDS):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self.app.processEvents()
            if predicate():
                return
            time.sleep(0.01)
        self.fail("Timed out")

    def js(self, tab, code):
        results = []
        tab.page().runJavaScript(code, results.append)
        self.wait(lambda: bool(results))
        return results[0]

    def test_moved_pages_keep_history_and_live_state(self):
        root = self.root()
        page = (
            Path(__file__).resolve().parent / "fixtures" / "codec_test.html"
        ).as_uri()
        tab = root._new_tab(url=page + "#first", return_tab=True)
        self.wait(
            lambda: (
                self.js(tab, "location.protocol === 'file:' && document.readyState")
                == "complete"
            )
        )
        self.js(tab, "window.kept = 42; location.hash = 'second'; true")
        self.wait(lambda: tab.url().fragment() == "second")
        target = root._move_tab(tab)
        self.assertIn(tab, target.tabs)
        self.assertNotIn(tab, root.tabs)
        self.assertIs(tab.browser_window, target)
        self.assertTrue(tab.history().canGoBack())
        self.assertEqual(self.js(tab, "window.kept"), 42)
        self.assertEqual(len(target.tabs), 1)
        # The new window now drives the page; the old one no longer reacts.
        self.js(tab, "document.title = 'Third'; true")
        self.wait(lambda: target.tab_bar.tab_text(target.tabs.index(tab)) == "Third")
        self.assertNotIn(
            "Third", [root.tab_bar.tab_text(i) for i in range(len(root.tabs))]
        )

    def test_tabs_with_agents_or_devtools_fall_back_to_reopening(self):
        root = self.root()
        tab = root._new_tab(url="about:blank#tools", return_tab=True)
        root.devtools.open(tab)
        target = root._move_tab(tab)
        self.assertNotIn(tab, target.tabs)
        self.assertEqual(self.urls(target), ["about:blank#tools"])

    def test_address_suggestions_find_bookmarks_and_tabs_in_other_windows(self):
        root = self.root()
        profile = root.profile_manager.current_profile_name
        root.profile_manager.registry.start_pages.add_bookmark(
            profile, "https://bookmarked.example/", "Bookmarked reading"
        )
        root._pop_out_profile_named(profile)
        other = root._child_windows[-1]
        page = (
            Path(__file__).resolve().parent / "fixtures" / "codec_test.html"
        ).as_uri()
        target = other._new_tab(url=page + "#reading-tab", return_tab=True)
        self.wait(lambda: target.url().fragment() == "reading-tab")
        other._switch_tab(0)
        root.address_bar._suggest("reading")
        model = root.address_bar.history_model
        kinds = {
            model.item(i).data(Qt.ItemDataRole.UserRole + 2): i
            for i in range(model.rowCount())
        }
        self.assertIn("bookmark", kinds)
        self.assertIn("tab", kinds)
        root.address_bar._on_suggestion(model.index(kinds["tab"], 0))
        self.assertIs(other.tabs[other.current_tab_index], target)

    def test_a_new_incognito_window_has_the_keyboard_in_its_address_bar(self):
        root = self.root()
        root.activateWindow()
        root._pop_out_profile_named("search")  # Ctrl+Shift+N
        incognito = root._child_windows[-1]
        self.windows.append(incognito)
        field = incognito.address_bar.address_input
        # Typing goes to the address bar, as after Ctrl+T, not to a button.
        self.wait(lambda: incognito.focusWidget() is field)
        self.settle()
        self.assertIs(incognito.focusWidget(), field)

    def test_a_tab_closed_in_one_window_can_be_reopened_from_another(self):
        root = self.root()
        other = root.new_window()
        self.windows.append(other)
        page = (
            Path(__file__).resolve().parent / "fixtures" / "codec_test.html"
        ).as_uri() + "#closed"
        tab = root._new_tab(url=page, return_tab=True)
        self.wait(lambda: tab.title() == "Codec test")
        root._close_tab(root.tabs.index(tab))
        # Ctrl+Shift+T and the tab menu's Reopen Closed Tab work in both.
        self.assertTrue(root.restore_tab_action.isEnabled())
        self.assertTrue(other.restore_tab_action.isEnabled())
        other.restore_tab_action.trigger()
        self.wait(lambda: page in self.urls(other))
        # Nothing is left to reopen, in either window.
        self.assertFalse(root.restore_tab_action.isEnabled())
        self.assertFalse(other.restore_tab_action.isEnabled())

    def strip_js(self, window, code):
        results = []
        window.tab_bar.surface.page.runJavaScript(code, results.append)
        self.wait(lambda: bool(results))
        return results[0]

    def drag_out(self, window, tab):
        """Drag a tab out of its window's strip and let it go where no strip
        takes it (the strip's dragend, its drop effect "none")."""
        strip = window.tab_bar
        self.wait(lambda: strip.surface.ready)
        tab_id = strip.records[window.tabs.index(tab)]["id"]
        self.wait(
            lambda: self.strip_js(
                window, f"!!document.querySelector('.tab[data-id=\"{tab_id}\"]')"
            )
        )
        asked = []
        strip.detach_requested.connect(asked.append)
        effect = self.strip_js(
            window,
            "(() => { const tab = document.querySelector("
            f"'.tab[data-id=\"{tab_id}\"]'); const data = new DataTransfer();"
            " const fire = type => tab.dispatchEvent(new DragEvent(type,"
            " {bubbles: true, cancelable: true, dataTransfer: data}));"
            " fire('dragstart'); fire('dragend'); return data.dropEffect; })()",
        )
        self.assertEqual(effect, "none")
        self.wait(lambda: bool(asked))
        strip.detach_requested.disconnect(asked.append)

    def test_a_tab_dragged_out_of_the_strip_tears_off_into_a_new_window(self):
        # Let go where no tab strip takes it, a tab opens in a window of its
        # own where it was let go, as in Chrome and Firefox, with its page
        # (history, scroll and all); let go over its own window, it stays.
        from PyQt6.QtGui import QCursor

        root = self.root()
        root.resize(400, 300)
        root.move(380, 450)
        page = (
            Path(__file__).resolve().parent / "fixtures" / "codec_test.html"
        ).as_uri() + "#torn"
        tab = root._new_tab(url=page, return_tab=True)
        self.wait(lambda: tab.title() == "Codec test")
        tab.setUrl(QUrl(page + "-again"))
        self.wait(lambda: tab.url().fragment() == "torn-again")
        root._new_tab(url="about:blank")
        count = len(root.tabs)
        with patch.object(QCursor, "pos", return_value=root.frameGeometry().center()):
            self.drag_out(root, tab)
        self.settle()
        self.assertIs(tab.browser_window, root)
        self.assertEqual(len(root.tabs), count)
        outside = QPoint(60, 60)  # Up and to the left of the window.
        self.assertFalse(root.frameGeometry().contains(outside))
        with patch.object(QCursor, "pos", return_value=outside):
            self.drag_out(root, tab)
            self.wait(lambda: tab not in root.tabs)
        other = tab.browser_window
        self.windows.append(other)
        self.assertIsNot(other, root)
        self.assertEqual(other.tabs, [tab])  # Only the tab, the page itself.
        self.assertTrue(tab.history().canGoBack())
        self.assertEqual(len(root.tabs), count - 1)
        self.assertTrue(other.frameGeometry().contains(outside))  # Let go there.
        self.assertNotIn(page + "-again", self.urls(root))
        # Its window's only tab, dragged out: it stays (nothing to leave).
        with patch.object(QCursor, "pos", return_value=QPoint(5, 5)):
            self.drag_out(other, tab)
        self.settle()
        self.assertEqual(other.tabs, [tab])
        self.assertFalse(other._closing)

    def test_a_torn_off_tab_lands_under_the_pointer_on_the_screen(self):
        # As in Chrome and Firefox: the tab is under the pointer in its new
        # window, and the window is on the screen. Put with its corner at
        # the pointer, a tab let go near the screen's edge opened a window
        # mostly off the screen.
        from PyQt6.QtGui import QCursor

        root = self.root()
        root.resize(400, 300)
        root.move(380, 450)
        for name in ("one", "two"):
            root._new_tab(url=f"about:blank#{name}")
        self.settle()

        def tear_off(point):
            tab = root.tabs[-1]
            with patch.object(QCursor, "pos", return_value=point):
                self.drag_out(root, tab)
                self.wait(lambda: tab not in root.tabs)
            other = tab.browser_window
            self.windows.append(other)
            self.settle()
            return other

        other = tear_off(QPoint(60, 60))
        strip = other.tab_bar
        self.assertTrue(
            QRect(strip.mapToGlobal(QPoint(0, 0)), strip.size()).contains(
                QPoint(60, 60)
            )
        )
        area = other.screen().availableGeometry()
        corner = QPoint(area.right() - 5, area.bottom() - 5)
        other = tear_off(corner)
        self.assertTrue(area.contains(other.frameGeometry()), other.frameGeometry())
        self.assertTrue(other.frameGeometry().contains(corner))

    def test_drag_tokens_move_tabs_and_forged_tokens_do_nothing(self):
        root = self.root()
        root._new_tab(url="about:blank#dragged")
        root._pop_out_profile_named(root.profile_manager.current_profile_name)
        other = root._child_windows[-1]
        index = len(root.tabs) - 1
        root._tab_drag_started("a" * 32, index)
        other._tab_dropped_here("b" * 32, 0)
        self.assertIn("about:blank#dragged", self.urls(root))
        other._tab_dropped_here("a" * 32, 0)
        self.assertNotIn("about:blank#dragged", self.urls(root))
        self.assertEqual(self.urls(other)[0], "about:blank#dragged")
        # Tokens are single use.
        other._tab_dropped_here("a" * 32, 0)
        self.assertEqual(self.urls(other).count("about:blank#dragged"), 1)


if __name__ == "__main__":
    unittest.main()
