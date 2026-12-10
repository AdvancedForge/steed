"""Your own keyboard shortcuts: change, clear, take one from another
command, reset; every window follows and they are kept."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PyQt6.QtCore import QCoreApplication, QEvent, Qt
from PyQt6.QtGui import QKeySequence
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QDialog
from qt_test_support import application, keep_directory

from browser.menus import shortcuts
from browser.menus.shortcuts_dialog import ShortcutsDialog
from browser.window.browser_window import BrowserWindow


def keys(window, name):
    action = dict(shortcuts.commands(window))[name]
    return [
        k.toString(QKeySequence.SequenceFormat.PortableText) for k in action.shortcuts()
    ]


class ShortcutTests(unittest.TestCase):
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

    def tearDown(self):
        for window in list(QApplication.topLevelWidgets()):
            if isinstance(window, BrowserWindow) and not window._closing:
                window.close()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.home.stop()

    def test_change_take_clear_and_reset(self):
        window = self.window
        names = [name for name, _ in shortcuts.commands(window)]
        self.assertIn("Reload", names)
        self.assertEqual(keys(window, "New tab"), ["Ctrl+T"])
        zoom = keys(window, "Zoom in")
        self.assertGreaterEqual(len(zoom), 1)
        other = window.new_window()
        self.assertIsNone(shortcuts.change(window, "Reload", "Ctrl+Alt+K"))
        self.assertEqual(keys(window, "Reload"), ["Ctrl+Alt+K"])
        self.assertEqual(keys(other, "Reload"), ["Ctrl+Alt+K"])  # Every window.
        # Kept by the command's id, not its label (browser/menus/commands.py).
        self.assertEqual(window.config.get("shortcuts"), {"reload": "Ctrl+Alt+K"})
        # Taking New Tab's shortcut leaves New Tab without one.
        self.assertEqual(shortcuts.change(window, "Reload", "Ctrl+T"), "New tab")
        self.assertEqual(keys(window, "New tab"), [])
        shortcuts.change(window, "Print…", "")
        self.assertEqual(keys(window, "Print…"), [])
        self.assertEqual(keys(window, "Zoom in"), zoom)  # Untouched ones keep all.
        shortcuts.reset(window, "Reload")
        self.assertNotEqual(keys(window, "Reload"), ["Ctrl+T"])
        shortcuts.reset(window)
        self.assertEqual(keys(window, "New tab"), ["Ctrl+T"])
        self.assertEqual(keys(window, "Print…"), ["Ctrl+P"])
        self.assertEqual(window.config.get("shortcuts"), {})
        # A new window starts with yours.
        shortcuts.change(window, "Reload", "Ctrl+Alt+K")
        third = window.new_window()
        self.assertEqual(keys(third, "Reload"), ["Ctrl+Alt+K"])

    def test_a_shortcut_saved_in_another_case_finds_its_command(self):
        # Shortcuts were once kept by label: menus went from Title Case to
        # sentence case, and a shortcut saved under the old name ("Command
        # Palette…") keeps working, saved again under the command's id. A
        # name in either case finds its command; one no command has now (an
        # automation's) is kept as it was.
        window = self.window
        palette = next(
            name for name, _ in shortcuts.commands(window) if name.startswith("Command")
        )
        window.config.set(
            "shortcuts",
            {
                "RELOAD": "Ctrl+Alt+K",
                palette.swapcase(): "Ctrl+Alt+P",
                "Run automation: Morning": "Ctrl+Alt+M",
            },
        )
        other = window.new_window()
        self.assertEqual(keys(other, "Reload"), ["Ctrl+Alt+K"])
        self.assertEqual(keys(other, palette), ["Ctrl+Alt+P"])
        self.assertEqual(
            window.config.get("shortcuts"),
            {
                "reload": "Ctrl+Alt+K",
                "command_palette": "Ctrl+Alt+P",
                "Run automation: Morning": "Ctrl+Alt+M",
            },
        )
        # Changed or reset by a name in any case.
        self.assertIsNone(shortcuts.change(window, "reload", "Ctrl+Alt+J"))
        self.assertEqual(keys(window, "Reload"), ["Ctrl+Alt+J"])
        shortcuts.reset(window, "rELOAD")
        self.assertNotIn("reload", window.config.get("shortcuts"))
        # Pages asking for a command's keys get them under the name they ask.
        asked = palette.upper()
        self.assertEqual(
            shortcuts.keys_by_label(window, [asked]), {asked: "Ctrl+Alt+P"}
        )
        # The palette's words find a command by its label in any case too.
        from browser.menus.command_palette import keywords

        self.assertIn("unpin", keywords("pin tab"))

    def test_a_command_keeps_its_shortcut_icon_and_words_when_its_label_changes(self):
        # Labels are display text: shown in another language (or reworded),
        # a command keeps its shortcut, its place, its icon, its tip and the
        # words the palette finds it by, all kept by its id.
        from browser.menus.command_palette import keywords
        from browser.menus.menu_layout import icon

        window = self.window
        self.assertIsNone(shortcuts.change(window, "Reload", "Ctrl+Alt+K"))
        reload = window.reload_action
        pin = dict(shortcuts.commands(window))["Pin tab"]
        sidebar = window.agent_sidebar_action
        reload.setText("Actualiser")
        pin.setText("Épingler l'onglet")
        sidebar.setText("Panneau de l'agent")
        shortcuts.apply(window)
        self.assertEqual(keys(window, "Actualiser"), ["Ctrl+Alt+K"])
        self.assertEqual(icon(reload), "reload")
        self.assertIn("unpin", keywords(pin))
        self.assertIn("beside the page", sidebar.statusTip())
        # Changed again under its new label, it is saved under the same key.
        shortcuts.change(window, "Actualiser", "Ctrl+Alt+L")
        self.assertEqual(window.config.get("shortcuts"), {"reload": "Ctrl+Alt+L"})
        self.assertEqual(shortcuts.command_name(window, "reload"), "Actualiser")
        # And agents are told it by its English label.
        self.assertIn("Reload", dict(shortcuts.commands(window, english=True)))

    def test_reopen_closed_tab_has_one_name_and_keeps_its_old_shortcuts(self):
        # The menu said "Restore closed tab" and the tab's menu "Reopen closed
        # tab" (design walk, round 18): one name everywhere, Chrome's.
        from PyQt6.QtCore import QPoint

        from browser.menus.command_palette import keywords

        window = self.window
        action = window.restore_tab_action
        self.assertEqual(action.text(), "Reopen closed tab")
        with patch.object(window, "_show_html_menu") as shown:
            window._show_tab_menu(0, QPoint(10, 10))
        self.assertIn(
            action.text(), [a.text() for a in shown.call_args.args[0].actions()]
        )
        # A shortcut saved under its old name keeps working, kept by its id.
        window.config.set("shortcuts", {"Restore closed tab": "Ctrl+Alt+R"})
        other = window.new_window()
        self.assertEqual(keys(other, "Reopen closed tab"), ["Ctrl+Alt+R"])
        self.assertEqual(
            window.config.get("shortcuts"), {"restore_closed_tab": "Ctrl+Alt+R"}
        )
        # And the palette still finds it by its old word.
        self.assertIn("restore", keywords(action))

    def test_something_of_yours_named_like_a_command_is_not_that_command(self):
        # An extension, profile or workspace of yours called "Reload" or
        # "Settings…" keeps its own place, shortcut and icon: it is found by
        # its own label, not taken for Steed's command.
        from PyQt6.QtGui import QAction

        from browser.menus import commands
        from browser.menus.menu_layout import icon

        window = self.window
        mine = QAction("Reload", window)
        mine.setProperty("steed_user_text", True)
        window.extensions_menu.addAction(mine)
        self.assertIsNone(commands.id_of(mine))
        self.assertEqual(commands.saved_key(mine), "Reload")
        self.assertEqual(icon(mine), "")
        self.assertEqual(commands.id_of(window.reload_action), "reload")

    def test_menus_are_arranged_by_command_whatever_the_labels_say(self):
        # The menu tables name commands by id: actions labelled in another
        # language still take their places, groups and sub-menus.
        from PyQt6.QtGui import QAction
        from PyQt6.QtWidgets import QMenu

        from browser.menus import commands
        from browser.menus.menu_layout import arrange

        menu = QMenu("Onglets", self.window)
        made = {}
        for command, text in (
            ("close_tab", "Fermer l'onglet"),
            ("duplicate_tab", "Dupliquer l'onglet"),
            ("new_tab", "Nouvel onglet"),
        ):
            made[command] = commands.name(QAction(text, menu), command)
            menu.addAction(made[command])
        arrange({"tabs": menu})
        top = [a for a in menu.actions() if not a.isSeparator()]
        self.assertEqual(top[:2], [made["new_tab"], made["close_tab"]])
        more = top[-1].menu()
        self.assertIsNotNone(more)
        self.assertEqual(commands.id_of(top[-1]), "more_tab_tools")
        self.assertEqual(more.actions(), [made["duplicate_tab"]])

    def test_the_tab_menus_actions_are_commands_that_take_a_shortcut(self):
        # A power user found Pin, Duplicate, Move to Window and Mute in the
        # tab's right-click menu but not in the palette or here ("duplicate"
        # found nothing). Each is a command for the current tab now.
        window = self.window
        names = [name for name, _ in shortcuts.commands(window)]
        for name in ("Duplicate tab", "Pin tab", "Mute tab", "Move tab to new window"):
            self.assertIn(name, names)
        from browser.menus.command_palette import menu_commands

        self.assertIn(
            "Pin tab", [text for _, text, _ in menu_commands(window._layout_menus)]
        )
        window._new_tab(url="about:blank#one")
        before = len(window.tabs)
        tab = window.tabs[window.current_tab_index]
        self.assertIsNone(shortcuts.change(window, "Duplicate tab", "Ctrl+Alt+D"))
        self.assertEqual(keys(window, "Duplicate tab"), ["Ctrl+Alt+D"])
        dict(shortcuts.commands(window))["Duplicate tab"].trigger()
        self.assertEqual(len(window.tabs), before + 1)
        window._switch_tab(window.tabs.index(tab))
        pin = dict(shortcuts.commands(window))["Pin tab"]
        pin.trigger()
        self.assertTrue(tab.pinned)
        self.assertTrue(pin.isChecked())
        pin.trigger()
        self.assertFalse(tab.pinned)
        self.assertFalse(pin.isChecked())
        tab = window.tabs[window.current_tab_index]
        dict(shortcuts.commands(window))["Mute tab"].trigger()
        self.assertTrue(tab.page().isAudioMuted())
        dict(shortcuts.commands(window))["Mute tab"].trigger()
        self.assertFalse(tab.page().isAudioMuted())
        count = len(window.tabs)
        dict(shortcuts.commands(window))["Move tab to new window"].trigger()
        self.assertEqual(len(window.tabs), count - 1)
        self.assertNotIn(tab, window.tabs)

    def test_tooltips_name_the_shortcut_a_command_has_now(self):
        window = self.window
        bar = window.address_bar
        self.assertEqual(bar.reload_btn.toolTip(), "Reload (Ctrl+R / F5)")
        self.assertEqual(window.tab_bar.keys["new_tab"], "Ctrl+T")
        shortcuts.change(window, "Reload", "Ctrl+Alt+K")
        self.assertEqual(bar.reload_btn.toolTip(), "Reload (Ctrl+Alt+K)")
        shortcuts.change(window, "Zoom in", "Ctrl+0")  # Taken from Reset Zoom.
        self.assertEqual(bar.zoom_btn.toolTip(), "Reset page zoom")
        shortcuts.change(window, "Bookmark this page…", "Ctrl+Alt+D")
        self.assertEqual(
            window.bookmarks_bar.empty.text(), "Press Ctrl+Alt+D to bookmark a page"
        )
        shortcuts.change(window, "Bookmark this page…", "")
        self.assertEqual(
            window.bookmarks_bar.empty.text(),
            "Bookmark a page with the star in the address bar",
        )
        shortcuts.change(window, "New tab", "")
        self.assertEqual(window.tab_bar.keys["new_tab"], "")
        shortcuts.reset(window)
        self.assertEqual(bar.reload_btn.toolTip(), "Reload (Ctrl+R / F5)")

    def test_keys_are_named_one_way_in_each_language_as_qt_names_them(self):
        # In French the ☰ menu said Ctrl+Shift+N, the tab strip Ctrl+Maj+E
        # and Settings Ctrl+Maj+P (w18 design walk): menus, the palette and
        # tooltips name keys as Qt does in the language (Qt's own menus too).
        from PyQt6.QtCore import QLibraryInfo, QPoint, QTranslator

        from browser.menus.command_palette import CommandPalette
        from browser.surfaces.html_surface import HtmlSurface

        translator = QTranslator()
        folder = QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)
        if not translator.load("qtbase_fr", folder):
            self.skipTest("Qt's French translation is not installed.")
        QApplication.installTranslator(translator)
        window = self.window
        palette = None
        try:
            self.assertEqual(shortcuts.shown("Ctrl+Shift+N"), "Ctrl+Maj+N")
            published = []
            with patch.object(
                HtmlSurface, "publish", lambda _, state: published.append(state)
            ):
                popup = window._show_html_menu(window.browser_menu, QPoint(0, 0))
                popup.publish()
            popup.close()
            menu = {row["shortcut"] for row in published[-1]["rows"]} - {""}
            self.assertIn("Ctrl+Maj+N", menu)
            palette = CommandPalette(window)
            found = {row.get("shortcut") for row in palette._rows()} - {None, ""}
            self.assertIn("Ctrl+Maj+P", found)
            shortcuts.apply(window)  # Tooltips name them again.
            self.assertEqual(window.tab_bar.keys["search_tabs"], "Ctrl+Maj+E")
            for shown in (*menu, *found, *window.tab_bar.keys.values()):
                self.assertNotIn("Shift", shown)
        finally:
            QApplication.removeTranslator(translator)
            if palette is not None:
                palette.dispose()
        shortcuts.apply(window)
        self.assertEqual(window.tab_bar.keys["search_tabs"], "Ctrl+Shift+E")

    def test_the_page_finds_and_clears(self):
        dialog = ShortcutsDialog(self.window)
        try:
            # A search that finds nothing says so, not "Nothing here yet".
            dialog.search.setText("zzqx")
            self.assertEqual(dialog.table.rowCount(), 0)
            self.assertEqual(dialog.table.property("empty"), "No matches")
            dialog.search.setText("print")
            self.assertEqual(dialog.table.rowCount(), 1)
            dialog.table.selectRow(0)
            dialog.clear_selected()
            self.assertEqual(keys(self.window, "Print…"), [])
            dialog.reset_all()
            self.assertEqual(keys(self.window, "Print…"), ["Ctrl+P"])
        finally:
            dialog.deleteLater()

    def test_the_key_box_grows_to_hold_the_clash_and_keeps_its_margin(self):
        # The clash's two lines squeezed the box, and Move It Here sat right
        # on its bottom edge (power, round 9).
        from PyQt6.QtCore import QPoint

        from browser.menus.shortcuts_dialog import CaptureDialog

        capture = CaptureDialog(
            "Passwords…",
            "",
            self.window,
            owner=lambda s: "Search history…" if s == "Ctrl+Shift+Y" else None,
        )
        try:
            capture.show()
            QApplication.processEvents()
            margin = capture.layout().contentsMargins().bottom()

            def below_buttons():
                bottom = capture.save.mapTo(capture, QPoint(0, capture.save.height()))
                return capture.height() - bottom.y()

            self.assertGreaterEqual(below_buttons(), margin)
            capture.edit.setKeySequence(QKeySequence("Ctrl+Shift+Y"))
            QApplication.processEvents()
            self.assertEqual(capture.save.text(), "Move it here")
            self.assertGreaterEqual(below_buttons(), margin)
            layout = capture.layout()
            self.assertGreaterEqual(
                capture.height(), layout.totalHeightForWidth(capture.width())
            )
        finally:
            capture.close()
            capture.deleteLater()

    def test_enter_confirms_the_keys_and_a_bare_key_is_not_a_shortcut(self):
        # Alt+Shift+P, then Enter to confirm, saved "Return" as the shortcut
        # (power, round 11), though the dialog says to use a modifier. Enter
        # confirms what was pressed; a key without Ctrl, Alt or Meta is not
        # recorded (F-keys are); Escape cancels.
        from browser.menus.shortcuts_dialog import CaptureDialog

        capture = CaptureDialog("Pin tab", "", self.window)
        try:
            capture.show()
            QApplication.processEvents()
            alt_shift = (
                Qt.KeyboardModifier.AltModifier | Qt.KeyboardModifier.ShiftModifier
            )
            QTest.keyClick(capture.edit, Qt.Key.Key_P, alt_shift)
            self.assertEqual(capture.sequence(), "Alt+Shift+P")
            QTest.keyClick(capture.edit, Qt.Key.Key_Return)
            self.assertEqual(capture.result(), QDialog.DialogCode.Accepted)
            self.assertEqual(capture.sequence(), "Alt+Shift+P")
            capture.setResult(0)
            capture.show()
            # The keypad's Enter too.
            QTest.keyClick(
                capture.edit, Qt.Key.Key_Enter, Qt.KeyboardModifier.KeypadModifier
            )
            self.assertEqual(capture.result(), QDialog.DialogCode.Accepted)
            self.assertEqual(capture.sequence(), "Alt+Shift+P")
            capture.setResult(0)
            capture.show()
            # A letter alone (or with Shift only) is typing, not a shortcut:
            # the keys stay as they were and the hint says why.
            QTest.keyClick(capture.edit, Qt.Key.Key_K)
            QTest.keyClick(
                capture.edit, Qt.Key.Key_K, Qt.KeyboardModifier.ShiftModifier
            )
            self.assertEqual(capture.sequence(), "Alt+Shift+P")
            self.assertIn("alone", capture.hint.text())
            self.assertTrue(capture.isVisible())
            # An F-key alone is a shortcut.
            QTest.keyClick(capture.edit, Qt.Key.Key_F9)
            self.assertEqual(capture.sequence(), "F9")
            QTest.keyClick(
                capture.edit, Qt.Key.Key_K, Qt.KeyboardModifier.ControlModifier
            )
            self.assertEqual(capture.sequence(), "Ctrl+K")
            # A modifier pressed and let go alone keeps the keys.
            QTest.keyClick(capture.edit, Qt.Key.Key_Control)
            self.assertEqual(capture.sequence(), "Ctrl+K")
            # Escape cancels rather than becoming the shortcut.
            QTest.keyClick(capture.edit, Qt.Key.Key_Escape)
            self.assertEqual(capture.result(), QDialog.DialogCode.Rejected)
            self.assertFalse(capture.isVisible())
        finally:
            capture.close()
            capture.deleteLater()

    def test_a_used_shortcut_is_named_in_the_same_dialog(self):
        # The clash warning stacked a second dialog over the key box. The key
        # box says whose shortcut it is, and Save moves it: one dialog.
        from browser.menus.shortcuts_dialog import CaptureDialog

        dialog = ShortcutsDialog(self.window)
        try:
            dialog.search.setText("Reload")
            dialog.table.selectRow(0)
            name = dialog.selected()
            before = keys(self.window, name)
            capture = CaptureDialog(
                name,
                "",
                self.window,
                owner=lambda s: shortcuts.owner(self.window, s, besides=name),
            )
            self.assertTrue(capture.clash.isHidden())
            self.assertEqual(capture.save.text(), "Save")
            # Styled like Steed's other fields, in the window's colours.
            colors = self.window.address_bar.colors
            self.assertIn(colors["field"], capture.styleSheet())
            self.assertIn(colors["accent"], capture.styleSheet())
            capture.edit.setKeySequence(QKeySequence("Ctrl+T"))
            self.assertFalse(capture.clash.isHidden())
            self.assertIn("“New tab”", capture.clash.text())
            self.assertEqual(capture.save.text(), "Move it here")
            capture.edit.setKeySequence(QKeySequence("Ctrl+Alt+K"))
            self.assertTrue(capture.clash.isHidden())
            capture.deleteLater()
            with (
                patch("browser.menus.shortcuts_dialog.CaptureDialog") as fake,
                patch(
                    "browser.menus.shortcuts_dialog.MessageBox", create=True
                ) as boxes,
            ):
                # Cancel keeps both as they were.
                fake.return_value.exec.return_value = QDialog.DialogCode.Rejected
                fake.return_value.sequence.return_value = "Ctrl+T"
                dialog.change_selected()
                self.assertEqual(keys(self.window, "New tab"), ["Ctrl+T"])
                self.assertEqual(keys(self.window, name), before)
                # The dialog knows who has which keys.
                owner = fake.call_args.kwargs["owner"]
                self.assertEqual(owner("Ctrl+T"), "New tab")
                # Save moves it, with no second question, and says where from.
                fake.return_value.exec.return_value = QDialog.DialogCode.Accepted
                dialog.change_selected()
                self.assertEqual(keys(self.window, "New tab"), [])
                self.assertEqual(keys(self.window, name), ["Ctrl+T"])
                self.assertIn("New tab", dialog.status.text())
                self.assertFalse(boxes.mock_calls)
        finally:
            dialog.deleteLater()

    def test_ctrl_k_and_ctrl_e_search_from_the_address_bar(self):
        # Chrome and Firefox search from the address bar with Ctrl+K (and
        # Ctrl+E); in Steed Ctrl+K did nothing.
        window = self.window
        self.assertEqual(keys(window, "Web search"), ["Ctrl+K", "Ctrl+E"])
        search = dict(shortcuts.commands(window))["Web search"]
        bar, field = window.address_bar, window.address_bar.address_input
        bar.set_search_suggestions("http://127.0.0.1:9/?q=", False)
        bar.set_search_name("Example Search")
        bar.set_url("https://example.com/page")
        sent = []
        bar.url_changed.connect(sent.append)
        search.trigger()
        # An empty box that says what it does, kept empty while the page
        # changes its address.
        self.assertEqual(field.text(), "")
        self.assertEqual(field.placeholderText(), "Search Example Search")
        bar.set_url("https://example.com/moved")
        self.assertEqual(field.text(), "")
        # What you type is searched, even when it looks like an address.
        field.setText("example.org")
        field.setModified(True)
        bar._on_return_pressed()
        self.assertEqual(sent, ["http://127.0.0.1:9/?q=example.org"])
        # Afterwards the box is the address bar again.
        self.assertNotEqual(field.placeholderText(), "Search Example Search")
        field.setText("example.org")
        bar._on_return_pressed()
        self.assertEqual(sent[-1], "example.org")
        # Escape leaves the search, with the page's address back.
        bar.set_url("https://example.com/page")
        search.trigger()
        QTest.keyClick(field, Qt.Key.Key_Escape)
        self.assertEqual(field.text(), "https://example.com/page")
        self.assertNotEqual(field.placeholderText(), "Search Example Search")


if __name__ == "__main__":
    unittest.main()
