"""Settings → Privacy → Incognito windows: incognito, the private profile or
both, each under its own words and keys, fresh by default."""

import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from PyQt6.QtCore import QCoreApplication, QEvent
from PyQt6.QtGui import QKeySequence
from PyQt6.QtWidgets import QApplication
from qt_test_support import WAIT_SECONDS, application, keep_directory

from browser import incognito
from browser.config import Config
from browser.menus import shortcuts
from browser.profiles.profile_manager import PRIVATE_NAME
from browser.settings import config_settings
from browser.settings.settings_dialog import DEFAULTS, SettingsDialog
from browser.window.browser_window import BrowserWindow


def keys(action):
    return [k.toString() for k in action.shortcuts()]


class IncognitoModeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = application()

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        keep_directory(self.directory)
        home = Path(self.directory.name)
        runtime = home / "runtime"
        runtime.mkdir(mode=0o700)
        self.patches = [
            patch("pathlib.Path.home", return_value=home),
            patch.dict(os.environ, {"XDG_RUNTIME_DIR": str(runtime)}),
        ]
        for each in self.patches:
            each.start()
        self.window = BrowserWindow()
        self.window.show()

    def tearDown(self):
        for widget in QApplication.topLevelWidgets():
            if isinstance(widget, BrowserWindow) and widget is not self.window:
                widget.close()
        self.window.close()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        for each in reversed(self.patches):
            each.stop()

    def wait(self, predicate, timeout=WAIT_SECONDS):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            self.app.processEvents()
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            if predicate():
                return
            time.sleep(0.01)
        self.fail("Timed out")

    def choose(self, mode):
        self.window.config.set("incognito_mode", mode)
        self.window.profile_manager.registry.settings_changed.emit()

    def offered(self):
        """{label: keys} of the private-window commands the menus offer."""
        window = self.window
        window._profile_menu_showing()
        actions = (
            window.new_incognito_action,
            window.new_private_action,
            window.incognito_action,
            window.private_switch_action,
            window.forget_private_action,
        )
        return {a.text(): keys(a) for a in actions if a.isVisible()}

    def by_key(self, sequence):
        wanted = QKeySequence(sequence)
        found = [
            action
            for action in self.window.findChildren(type(self.window.incognito_action))
            if action.isVisible()
            and action.isEnabled()
            and wanted in action.shortcuts()
        ]
        self.assertEqual(len(found), 1, [a.text() for a in found])
        return found[0]

    def test_the_default_is_a_fresh_incognito_window_every_time(self):
        self.assertEqual(DEFAULTS["incognito_mode"], "fresh")
        self.assertEqual(incognito.mode(Config()), "fresh")
        setting = next(s for s in config_settings.SETTINGS if s.key == "incognito_mode")
        self.assertEqual(setting.default, "fresh")
        self.assertEqual(
            self.offered(),
            {
                "New incognito window": ["Ctrl+Shift+N"],
                "Switch to incognito and back": ["Ctrl+Shift+0"],
            },
        )
        before = set(QApplication.topLevelWidgets())
        self.by_key("Ctrl+Shift+N").trigger()
        opened = [
            w
            for w in QApplication.topLevelWidgets()
            if isinstance(w, BrowserWindow) and w not in before
        ]
        self.assertEqual(len(opened), 1)
        self.assertEqual(opened[0].profile_manager.current_profile_name, "search")

    def test_each_choice_offers_its_windows_under_their_words_and_keys(self):
        self.choose("private")
        self.assertEqual(
            self.offered(),
            {
                "New private profile window": ["Ctrl+Shift+N"],
                "Switch to private profile and back": ["Ctrl+Shift+0"],
                "Forget private profile": [],
            },
        )
        # Ctrl+Shift+N opens it.
        window = self.window
        self.by_key("Ctrl+Shift+N").trigger()
        private = window._incognito_window(PRIVATE_NAME)
        self.assertIsNotNone(private)
        self.assertEqual(private.profile_manager.current_profile_name, PRIVATE_NAME)
        self.choose("both")
        self.assertEqual(
            self.offered(),
            {
                "New incognito window": ["Ctrl+Shift+N"],
                "New private profile window": ["Ctrl+Alt+Shift+N"],
                "Switch to incognito and back": ["Ctrl+Shift+0"],
                "Switch to private profile and back": ["Ctrl+Alt+Shift+0"],
                "Forget private profile": [],
            },
        )
        # No other command has these keys.
        for sequence in ("Ctrl+Alt+Shift+N", "Ctrl+Alt+Shift+0"):
            self.by_key(sequence)
        # The menus that name them use the same words.
        window._fill_profile_windows_menu()
        names = [a.text() for a in window.profile_windows_menu.actions()]
        self.assertEqual(names[-2:], ["Incognito", "Private profile"])
        listed = [name for name, _ in shortcuts.commands(window, english=True)]
        self.assertIn("New private profile window", listed)
        self.choose("fresh")
        listed = [name for name, _ in shortcuts.commands(window, english=True)]
        self.assertIn("New incognito window", listed)
        self.assertNotIn("New private profile window", listed)
        window._fill_profile_windows_menu()
        names = [a.text() for a in window.profile_windows_menu.actions()]
        self.assertEqual(names[-1], "Incognito")
        self.assertNotIn("Private profile", names)

    def test_a_private_profile_window_says_so_and_switches_back(self):
        self.choose("both")
        window = self.window
        window.private_switch_action.trigger()
        self.assertEqual(window.profile_manager.current_profile_name, PRIVATE_NAME)
        window._profile_menu_showing()
        self.assertEqual(
            window.private_switch_action.text(), "Switch to private profile and back"
        )
        self.assertEqual(window.incognito_action.text(), "Switch to incognito and back")
        self.assertTrue(window.forget_private_action.isEnabled())
        self.assertIn("Private profile", window.windowTitle())
        window.private_switch_action.trigger()
        self.assertEqual(window.profile_manager.current_profile_name, "global")

    def test_open_link_in_a_private_profile_window_uses_the_one_used_last(self):
        self.choose("private")
        first = self.window.open_in_incognito("http://127.0.0.1:9/a", PRIVATE_NAME)
        second = self.window._pop_out_profile_named(PRIVATE_NAME)
        for window in (second, first):
            QApplication.sendEvent(window, QEvent(QEvent.Type.WindowActivate))
        count = len(first.tabs)
        target = self.window.open_in_incognito("http://127.0.0.1:9/b", PRIVATE_NAME)
        self.assertIs(target, first)
        self.assertEqual(len(first.tabs), count + 1)
        # No incognito window was made for it.
        self.assertIsNone(self.window._incognito_window())

    def test_forget_private_profile_closes_its_windows_and_forgets_it(self):
        self.choose("private")
        registry = self.window.profile_manager.registry
        private = self.window._pop_out_profile_named(PRIVATE_NAME)
        made = registry.private_profile
        self.assertIsNotNone(made)
        with patch(
            "browser.window.browser_window.QMessageBox.confirm",
            return_value=True,
        ) as asked:
            self.window.forget_private_action.trigger()
        asked.assert_called_once()
        self.wait(lambda: private._closing or not private.isVisible())
        self.wait(lambda: registry.private_profile is None)
        self.window._profile_menu_showing()
        self.assertFalse(self.window.forget_private_action.isEnabled())

    def test_after_forget_the_next_private_window_starts_empty_at_once(self):
        self.choose("private")
        registry = self.window.profile_manager.registry
        private = self.window._pop_out_profile_named(PRIVATE_NAME)
        old = registry.private_profile
        folder = Path(old.persistentStoragePath()).parent
        with patch(
            "browser.window.browser_window.QMessageBox.confirm",
            return_value=True,
        ):
            self.window.forget_private_action.trigger()
        self.assertTrue(private._closing)
        # Opened straight after, it gets a new one, not the one going.
        again = self.window._pop_out_profile_named(PRIVATE_NAME)
        self.assertIsNot(again.profile_manager.current_profile, old)
        self.assertIs(registry.private_profile, again.profile_manager.current_profile)
        self.wait(lambda: not folder.exists())

    def test_a_private_profile_can_be_forgotten_once_settings_stop_offering_it(self):
        self.choose("private")
        private = self.window._pop_out_profile_named(PRIVATE_NAME)
        self.choose("fresh")
        # Its window can still leave it, and it can still be forgotten.
        private._profile_menu_showing()
        self.assertTrue(private.private_switch_action.isVisible())
        self.assertEqual(
            private.private_switch_action.text(), "Switch to private profile and back"
        )
        self.window._profile_menu_showing()
        self.assertTrue(self.window.forget_private_action.isVisible())
        self.assertTrue(self.window.forget_private_action.isEnabled())
        self.assertFalse(self.window.private_switch_action.isVisible())
        said = []
        private.clear_browsing_data(0, ["history"], said.append)
        self.assertIn("Forget private profile", said[0])
        with patch(
            "browser.window.browser_window.QMessageBox.confirm",
            return_value=True,
        ):
            self.window.forget_private_action.trigger()
        self.window._profile_menu_showing()
        self.assertFalse(self.window.forget_private_action.isVisible())

    def test_the_browser_menu_lists_one_new_private_window_in_every_mode(self):
        # With both, a fourth row made the ☰ menu taller than an 800-pixel
        # window, so it scrolled: the private profile's is in Profile there.
        def top():
            return [
                a.text()
                for a in self.window.browser_menu.actions()
                if not a.isSeparator() and not a.menu() and a.isVisible()
            ]

        fresh = top()
        self.assertIn("New incognito window", fresh)
        for mode, shown in (
            ("both", "New incognito window"),
            ("private", "New private profile window"),
            ("fresh", "New incognito window"),
        ):
            self.choose(mode)
            self.assertEqual(len(top()), len(fresh), mode)
            self.assertIn(shown, top())
        self.choose("both")
        self.assertNotIn("New private profile window", top())
        # Its keys are still shown, in Profile.
        self.assertTrue(self.window.new_private_action.isVisible())
        self.assertIn(
            self.window.new_private_action,
            self.window._layout_menus["profile"].actions(),
        )
        self.assertEqual(keys(self.window.new_private_action), ["Ctrl+Alt+Shift+N"])

    def test_forget_says_what_it_does_in_its_buttons_and_words(self):
        # Its question's buttons were Yes and No, and in "Start fresh every
        # time" its note said "its next window starts empty" though nothing
        # opens one there (the walk after round 20).
        self.choose("private")
        private = self.window._pop_out_profile_named(PRIVATE_NAME)
        with (
            patch(
                "browser.window.browser_window.QMessageBox.confirm", return_value=False
            ) as asked,
            patch("browser.window.browser_window.QMessageBox.question", return_value=0),
        ):
            self.window.forget_private_action.trigger()
        self.assertEqual(asked.call_args.args[3], "Forget")
        self.assertFalse(private._closing)
        private.close()
        notes = []
        self.window.status_bar.showMessage = lambda text, *_: notes.append(text)
        with patch("browser.window.browser_window.QMessageBox.confirm") as asked:
            self.assertTrue(self.window.forget_private_profile())
        asked.assert_not_called()  # No window of it to close.
        self.assertEqual(
            notes[-1], "The private profile is forgotten: its next window starts empty."
        )
        self.choose("fresh")
        self.window._pop_out_profile_named(PRIVATE_NAME).close()
        self.assertTrue(self.window.forget_private_profile())
        self.assertEqual(notes[-1], "The private profile is forgotten.")

    def test_the_badges_tooltip_says_whose_bookmarks_once(self):
        # It said the bookmarks fact twice: once in general, once naming the
        # profile (the walk after round 20).
        for kind in ("search", PRIVATE_NAME):
            window = self.window._pop_out_profile_named(kind)
            tip = window.address_bar.profile_btn.toolTip()
            self.assertIn("Bookmarks: Global's", tip, kind)
            self.assertNotIn("Its bookmarks bar shows", tip, kind)
            self.assertEqual(tip.lower().count("bookmarks"), 1, tip)

    def test_the_note_after_switching_names_the_key_that_comes_back(self):
        # "switch back (Ctrl+Shift+1)", while back from incognito is
        # Ctrl+Shift+0 (the walk after round 20).
        window = self.window
        window._navigate_tab_to_url(window.tabs[0], "data:text/html,<p>kept</p>")
        self.wait(lambda: window.tabs[0].url().scheme() == "data")
        notes = []
        window.status_bar.showMessage = lambda text, *_: notes.append(text)
        window.toggle_incognito()
        said = [n for n in notes if "kept for this window" in n]
        self.assertTrue(said, notes)
        self.assertIn("(Ctrl+Shift+0)", said[-1])
        self.assertNotIn("Ctrl+Shift+1", said[-1])

    def test_one_name_per_command_and_either_word_finds_it(self):
        # The palette found nothing for "private" with incognito alone, nor
        # for "incognito" with the private profile; Keyboard shortcuts listed
        # a bare "Incognito" and named Ctrl+Shift+0 "Leave incognito" when
        # opened from an incognito window (the walk after round 20).
        from browser.menus.command_palette import keywords

        def listed(window):
            window._fill_profile_windows_menu()
            return dict(
                (name, action.shortcuts())
                for name, action in shortcuts.commands(window, english=True)
            )

        self.assertIn("private", keywords(self.window.new_incognito_action))
        self.assertIn("incognito", keywords(self.window.new_private_action))
        incognito = self.window._pop_out_profile_named("search")
        names = listed(incognito)
        self.assertIn("Switch to incognito and back", names)
        self.assertNotIn("Leave incognito", names)
        self.assertNotIn("Incognito", names)
        self.choose("both")
        self.assertNotIn("Private profile", listed(self.window))

    def test_a_private_profile_window_looks_its_own(self):
        # Same mask, same plum as incognito (the walk after round 20).
        from browser.look.page_style import INCOGNITO_TOOLBAR, PRIVATE_TOOLBAR

        incognito = self.window._pop_out_profile_named("search")
        private = self.window._pop_out_profile_named(PRIVATE_NAME)
        self.assertEqual(incognito.address_bar.colors["toolbar"], INCOGNITO_TOOLBAR)
        self.assertEqual(private.address_bar.colors["toolbar"], PRIVATE_TOOLBAR)
        self.assertTrue(private.address_bar.colors["dark"])
        self.assertEqual(
            incognito.address_bar.profile_btn.objectName(), "IncognitoBadge"
        )
        self.assertEqual(private.address_bar.profile_btn.objectName(), "PrivateBadge")
        self.assertNotEqual(
            incognito.address_bar.profile_btn.icon().pixmap(18, 18).toImage(),
            private.address_bar.profile_btn.icon().pixmap(18, 18).toImage(),
        )
        self.assertEqual(incognito.tab_bar.private, "incognito")
        self.assertEqual(private.tab_bar.private, "private")
        from browser.menus.menu_layout import icon

        self.assertEqual(icon(self.window.new_private_action), "private")
        self.assertEqual(icon(self.window.new_incognito_action), "incognito")
        pages = self.window.profile_manager.registry.start_pages
        html = pages.render(PRIVATE_NAME, "newtab").decode()
        self.assertIn("--newtab-color: #0f1d21", html)

    def test_forget_from_a_private_window_says_so_in_the_window_that_remains(self):
        # Forget run from the private profile's own window closed it, and
        # no note showed anywhere (the walk after round 21).
        self.choose("private")
        private = self.window._pop_out_profile_named(PRIVATE_NAME)
        notes, theirs = [], []
        self.window.status_bar.showMessage = lambda text, *_: notes.append(text)
        private.status_bar.showMessage = lambda text, *_: theirs.append(text)
        with patch(
            "browser.window.browser_window.QMessageBox.confirm", return_value=True
        ):
            private.forget_private_action.trigger()
        self.assertTrue(private._closing)
        self.assertEqual(
            notes, ["The private profile is forgotten: its next window starts empty."]
        )
        self.assertEqual(theirs, [])

    def test_a_private_window_names_its_profile_as_people_read_it(self):
        # The private profile's History said "Profile: :private" and its
        # Passwords "Incognito" (the walk after round 21).
        from browser.passwords.passwords_page import PasswordsPage

        def scope(window):
            tab = window._new_tab(url="steed:history", return_tab=True)
            self.wait(
                lambda: (
                    getattr(tab, "workspace_controller", None) is not None
                    and tab.workspace_controller.surface.ready
                )
            )
            host = tab.workspace_controller
            found = []

            def shown():
                found.clear()
                host.surface.page.runJavaScript(
                    "document.getElementById('scope').textContent", found.append
                )
                self.wait(lambda: found)
                return found[0]

            return shown

        for kind, words in ((PRIVATE_NAME, "Private profile"), ("search", "Incognito")):
            window = self.window._pop_out_profile_named(kind)
            shown = scope(window)
            self.wait(lambda shown=shown, words=words: shown() == words)
            page = PasswordsPage(window)  # Goes with its window.
            self.assertEqual(page._scope("private"), words)
        self.window.profile_manager.create_profile("work")
        page = PasswordsPage(self.window)
        self.assertIn("for the Global profile", page._scope("locked"))

    def test_keyboard_shortcuts_finds_what_the_palette_finds(self):
        # "private" found New incognito window in the palette and nothing in
        # Keyboard shortcuts (the walk after round 21).
        from browser.menus.shortcuts_dialog import ShortcutsDialog

        dialog = ShortcutsDialog(self.window)
        self.addCleanup(dialog.deleteLater)
        dialog.search.setText("private")
        names = [
            dialog.table.item(row, 0).text() for row in range(dialog.table.rowCount())
        ]
        self.assertIn("New incognito window", names)
        self.assertIn("Switch to incognito and back", names)

    def test_settings_refuse_an_unknown_choice(self):
        with self.assertRaises(ValueError):
            SettingsDialog._validate_values({**DEFAULTS, "incognito_mode": "maybe"})
        for mode in incognito.MODES:
            SettingsDialog._validate_values({**DEFAULTS, "incognito_mode": mode})


if __name__ == "__main__":
    unittest.main()
