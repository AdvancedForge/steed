"""What a first-time user tripped over (a blind review): typing after Ctrl+T,
stuck suggestions, no bookmark star, Dark doing nothing, empty prompts, a
Start that could not start, History without dates or a way to remove one
page, a tab menu too long to reach Close, and Steed pages named about:blank."""

import time
import unittest
from unittest.mock import PropertyMock, patch

from page_tools.writing_help_support import WritingHelpFixture
from PyQt6.QtCore import QPoint, QUrl
from PyQt6.QtWidgets import QApplication, QComboBox

from browser import paths
from browser.surfaces.management_pages import HistoryDialog, when
from browser.window.browser_window import BrowserWindow


class WhenTests(unittest.TestCase):
    def test_history_says_when(self):
        now = time.time()
        self.assertTrue(when(now).startswith("Today "))
        self.assertTrue(when(now - 86400).startswith("Yesterday "))
        self.assertRegex(when(now - 3 * 86400), r"^\w{3} \d{1,2} \w{3} \d\d:\d\d$")
        self.assertRegex(when(now - 400 * 86400), r"^\d{1,2} \w{3} \d{4}$")
        self.assertEqual(when(0), "")


class WindowTests(unittest.TestCase):
    setUpClass = classmethod(WritingHelpFixture.setUpClass.__func__)
    setUp = WritingHelpFixture.setUp
    tearDown = WritingHelpFixture.tearDown
    wait = WritingHelpFixture.wait

    def test_ctrl_t_opens_at_the_end_ready_to_type(self):
        window = self.window
        window._new_tab(url="about:blank")
        window._switch_tab(0)
        window.activateWindow()
        window.new_tab_from_you()
        self.assertEqual(window.current_tab_index, len(window.tabs) - 1)
        self.app.processEvents()
        self.assertIs(QApplication.focusWidget(), window.address_bar.address_input)

    def test_suggestions_close_when_you_go_and_late_ones_stay_away(self):
        bar = self.window.address_bar
        bar.remote_enabled = True
        bar.address_input.setFocus()
        bar.address_input.setText("weather")
        bar._suggest("weather")
        self.assertTrue(bar.completer.popup().isVisible())
        with patch.object(bar, "url_changed") as went:
            bar._on_return_pressed()
        went.emit.assert_called_once_with("weather")
        self.assertFalse(bar.completer.popup().isVisible())
        # Search suggestions arriving after Enter do not open it again.
        bar._remote_ready("weather", ["weather tomorrow"])
        self.assertFalse(bar.completer.popup().isVisible())

    def test_escape_and_another_tab_close_the_suggestions(self):
        from PyQt6.QtCore import Qt
        from PyQt6.QtTest import QTest

        bar, field = self.window.address_bar, self.window.address_bar.address_input
        bar.set_url("https://example.org/start")
        field.setFocus()
        field.selectAll()
        field.insert("guar")  # Typed: an edit Escape takes back.
        bar._suggest("guar")
        popup = bar.completer.popup()
        self.assertTrue(popup.isVisible())
        # The list has the keyboard while it is open, as on a desktop.
        QTest.keyClick(popup, Qt.Key.Key_Escape)
        self.assertFalse(popup.isVisible())
        self.assertEqual(field.text(), "https://example.org/start")
        # Escape again with nothing typed and the list open closes it too.
        bar._suggest("guar")
        QTest.keyClick(popup, Qt.Key.Key_Escape)
        self.assertFalse(popup.isVisible())
        # The list does not follow onto a new tab (Ctrl+T) or another tab.
        field.setText("guar")
        bar._suggest("guar")
        self.window.new_tab_from_you()
        self.assertFalse(popup.isVisible())
        field.setText("guar")
        bar._suggest("guar")
        self.window._switch_tab(0)
        self.assertFalse(popup.isVisible())

    def test_the_star_shows_and_saves_a_bookmark(self):
        bar = self.window.address_bar
        bar.set_bookmarks([("Example", "https://example.com/")])
        bar.set_url("https://example.com/")
        self.assertTrue(bar.star_action.isVisible())
        self.assertTrue(bar.bookmarked)
        self.assertIn("Edit this bookmark", bar.star_action.toolTip())
        bar.set_url("https://other.test/page")
        self.assertFalse(bar.bookmarked)
        self.assertIn("Bookmark this page", bar.star_action.toolTip())
        bar.set_url("steed:settings")
        self.assertFalse(bar.star_action.isVisible())
        with patch.object(self.window, "_edit_bookmark") as edit:
            bar.set_url("https://other.test/page")
            bar.star_action.trigger()
        edit.assert_called_once()

    def test_bookmarks_are_in_the_main_menu(self):
        menu = self.window._layout_menus["cookies"]
        self.assertEqual(menu.title(), "Bookmarks and history")
        texts = [a.text() for a in menu.actions()]
        self.assertIn("Bookmark this page…", texts)
        self.assertIn("Manage bookmarks…", texts)

    def test_prompts_show_their_list_and_buttons(self):
        from browser.surfaces.prompts import InputDialog

        seen = []

        def shown(box):
            layout = box.layout()
            widgets = (
                [layout.itemAt(i).widget() for i in range(layout.count())]
                if layout
                else []
            )
            seen.append(any(isinstance(w, QComboBox) for w in widgets))
            return 0

        with patch.object(InputDialog, "exec", shown):
            InputDialog.getItem(self.window, "Pick", "Which?", ["A", "B"], 0, False)
        self.assertEqual(seen, [True])

    def test_dark_applies_at_once_from_style(self):
        tab = self.window._new_tab(url="steed:style", return_tab=True)
        page = tab.workspace_controller
        styles = self.window.profile_manager.registry.page_style
        profile = self.window.profile_manager.current_profile_name
        page.command(
            {
                "context": page.context,
                "sequence": page.sequence + 1,
                "action": "theme",
                "value": "dark",
            }
        )
        # Settings → View → Dark appearance: the one setting both pages show.
        self.assertTrue(self.window.config.dark_mode)
        self.assertEqual(styles.get(profile)["theme"], "system")
        self.assertTrue(styles.dark(profile))
        self.assertEqual(page.notice, "Steed is dark, in every window.")
        page.command(
            {
                "context": page.context,
                "sequence": page.sequence + 1,
                "action": "theme",
                "value": "sepia",
            }
        )
        self.assertTrue(page.error)
        self.assertTrue(styles.dark(profile))

    def test_start_without_an_assistant_offers_to_add_one(self):
        self.window._toggle_agent_sidebar(True)
        sidebar = self.window.agent_sidebar
        with (
            patch.object(sidebar, "_agent_choices", return_value=[]),
            patch.object(sidebar, "add_assistant") as add,
            patch.object(
                type(sidebar),
                "state",
                new_callable=PropertyMock,
                return_value={"available": True},
            ),
        ):
            sidebar.start_chat()
        add.assert_called_once()

    def test_history_has_dates_a_menu_and_removes_one_page(self):
        history = self.window.history
        history.record("https://one.test/", "One")
        history.record("https://two.test/", "Two")
        opened = []
        dialog = HistoryDialog(history, self.window, opened.append)
        self.addCleanup(dialog.deleteLater)
        self.assertEqual(
            [dialog.items.horizontalHeaderItem(i).text() for i in range(3)],
            ["Time", "Page", "Site"],
        )
        # The day heads its pages; each shows its time.
        self.assertEqual(dialog.items.item(0, 0).text(), "Today")
        self.assertRegex(dialog.items.item(1, 0).text(), r"^\d\d:\d\d$")
        dialog.items.selectRow(1)
        dialog.items.setCurrentCell(1, 1)
        with patch("PyQt6.QtWidgets.QMenu.popup"):
            dialog.row_menu()
        texts = [a.text() for a in dialog.menu.actions()]
        for expected in ("Open", "Copy address", "Remove from history"):
            self.assertIn(expected, texts)
        self.assertEqual(dialog.selected(), "https://two.test/")
        dialog.remove_selected()
        self.assertEqual([e.url for e in history.entries()], ["https://one.test/"])

    def test_history_says_describing_a_page_goes_to_your_agent(self):
        # Round 11 (everyday): "Describe it instead…" sent page titles to an
        # agent with no word of it on the button.
        from PyQt6.QtWidgets import QPushButton

        history = self.window.history
        history.record("https://one.test/", "One")
        dialog = HistoryDialog(history, self.window, lambda url: None)
        self.addCleanup(dialog.deleteLater)
        texts = {b.text(): b for b in dialog.findChildren(QPushButton)}
        self.assertNotIn("Describe it instead…", texts)
        describe = texts["Ask your agent to find a page…"]
        self.assertIn("Your agent gets the titles", describe.toolTip())
        self.assertIn("no page text", describe.toolTip())
        # Set to an embeddings service, it says that instead.
        self.window.config.set("find_page_with", "embeddings")
        other = HistoryDialog(history, self.window, lambda url: None)
        self.addCleanup(other.deleteLater)
        labels = [b.text() for b in other.findChildren(QPushButton)]
        self.assertIn("Ask your search service to find a page…", labels)
        self.window.config.set("find_page_with", "assistant")

    def test_history_shows_a_long_address_in_one_or_two_lines(self):
        # Amazon's tracking address took twelve lines of the list.
        long = (
            "https://www.amazon.ca/Sony-WH-1000XM6-Headphones-Microphones/dp/"
            "B0F3PQHWTZ/ref=sr_1_1?dib=" + "eyJ2IjoiMSJ9" * 20 + "&keywords=sony&th=1"
        )
        history = self.window.history
        history.record(long, "Sony WH-1000XM6")
        dialog = HistoryDialog(history, self.window, lambda url: None)
        self.addCleanup(dialog.deleteLater)
        # Under Today: the site, and the address on hover, its middle cut.
        self.assertEqual(dialog.items.item(1, 2).text(), "amazon.ca")
        shown = dialog.items.item(1, 2).toolTip()
        self.assertLessEqual(len(shown), 200)
        self.assertTrue(shown.startswith("amazon.ca/Sony-WH-1000XM6"), shown)
        self.assertTrue(shown.endswith("&th=1"), shown)
        # Opening, copying and searching use the whole address.
        dialog.items.selectRow(1)
        self.assertEqual(dialog.selected(), long)
        dialog.search.setText("eyJ2IjoiMSJ9eyJ2")
        self.assertEqual(dialog.items.rowCount(), 2)  # Today, and the page.

    def test_profiles_say_what_they_are_where_they_first_appear(self):
        # "What 'Global' means as a profile name, and how it differs from the
        # picker's 'Global (this window)'" (round 8, power and everyday).

        from browser.newtab.start_pages import PROFILES_EXPLAINED

        window = self.window
        window.profile_manager.create_profile("work")
        window._update_profile_shortcuts()
        button = window.address_bar.profile_btn
        self.assertIn("Profile: Global", button.toolTip())
        self.assertIn(PROFILES_EXPLAINED, button.toolTip())
        window._fill_profile_windows_menu()
        names = [a.text() for a in window.profile_windows_menu.actions()]
        self.assertIn("Global (this window's profile)", names)
        self.assertIn("work", names)
        # Settings → Profile says it too.
        page = paths.WEB / "settings.html"
        self.assertIn(PROFILES_EXPLAINED, page.read_text())

    def test_incognito_says_why_extensions_and_profiles_are_missing(self):
        # The incognito window dropped the extensions and profile buttons
        # without a word (round 8, power). Its badge says why, and whose
        # bookmarks it shows, once, naming that profile (the walk after
        # round 20: the general sentence and the named one said it twice).
        from browser.newtab.start_pages import INCOGNITO_KEEPS, incognito_note

        window = self.window
        window._switch_to_profile("search")
        bar = window.address_bar
        self.assertFalse(bar.buttons["extensions"].isVisibleTo(window))
        tip = bar.profile_btn.toolTip()
        self.assertIn(INCOGNITO_KEEPS, tip)
        self.assertIn("Bookmarks: Global's, the profile this window was opened", tip)
        self.assertIn("Extensions don't run here", incognito_note())

    def test_the_tab_menu_keeps_close_in_reach(self):
        self.window._new_tab(url="about:blank")
        with patch.object(self.window, "_show_html_menu") as shown:
            self.window._show_tab_menu(0, QPoint(10, 10))
        menu = shown.call_args.args[0]
        texts = [a.text() for a in menu.actions() if not a.isSeparator()]
        self.assertIn("Close tab", texts)
        self.assertIn("More", texts)
        self.assertLessEqual(len(texts), 16)
        more = next(a.menu() for a in menu.actions() if a.text() == "More")
        self.assertIn("Keep this tab loaded", [a.text() for a in more.actions()])

    def test_a_steed_page_opened_from_new_tab_takes_its_place(self):
        # As in Chrome, rather than one more tab beside an empty New Tab.
        from browser.newtab.start_pages import page_name

        window = self.window
        blank = window._new_tab(return_tab=True)
        self.wait(
            lambda: page_name(blank.url()) == "newtab" and blank.history().count() == 1
        )
        count = len(window.tabs)
        history = window._open_management("history")
        self.assertIs(history, blank)
        self.assertEqual(len(window.tabs), count)
        self.assertEqual(blank.workspace_name, "history")
        # From a web page a Steed page opens a tab of its own, and one already
        # open is shown again rather than opened twice.
        window._switch_tab(window.tabs.index(self.tab))
        downloads = window._open_management("downloads")
        self.assertIsNot(downloads, self.tab)
        self.assertEqual(len(window.tabs), count + 1)
        self.assertIs(window._open_management("history"), blank)
        self.assertEqual(len(window.tabs), count + 1)
        # Back returns to the New Tab it replaced.
        window._go_back()
        self.wait(
            lambda: page_name(blank.url()) == "newtab" and not blank.workspace_name
        )

    def test_a_tip_goes_when_a_steed_page_takes_new_tabs_place(self):
        # The address bar's tip stayed over History opened from New Tab.
        from browser.newtab.start_pages import page_name
        from browser.window import tips

        window = self.window
        blank = window._new_tab(return_tab=True)
        self.wait(
            lambda: page_name(blank.url()) == "newtab" and blank.history().count() == 1
        )
        tip = window._tip = tips.TipBubble(window, "address", window.address_bar)
        self.assertTrue(tip.isVisible())
        self.assertIs(window._open_management("history"), blank)
        self.assertFalse(tip.isVisible())
        self.assertIsNone(window._tip)

    def test_the_address_tip_leaves_the_bookmarks_bar_showing(self):
        # On New Tab the tip ("Type to search or go…") sat over the bookmarks
        # bar, hiding the start of its hint.
        from PyQt6.QtCore import QPoint, QRect

        from browser.newtab.start_pages import page_name
        from browser.window import tips

        window = self.window
        blank = window._new_tab(return_tab=True)
        self.wait(lambda: page_name(blank.url()) == "newtab")
        bar = window.bookmarks_bar
        self.wait(bar.isVisible)
        tip = window._tip = tips.TipBubble(window, "address", window.address_bar)
        shown = QRect(bar.mapTo(window, QPoint(0, 0)), bar.size())
        self.assertFalse(tip.geometry().intersects(shown), (tip.geometry(), shown))
        self.assertGreaterEqual(tip.geometry().top(), shown.bottom())
        tip.dismiss()

    def test_steed_pages_are_named_in_their_tab(self):
        tab = self.window._new_tab(url="steed:settings", return_tab=True)
        index = self.window.tabs.index(tab)
        self.wait(lambda: self.window.tab_bar.records[index].get("page"))
        self.assertNotEqual(
            self.window.tab_bar.records[index].get("site"), "about:blank"
        )
        self.window._on_tab_url_changed(tab, QUrl("about:blank"))
        self.assertEqual(self.window.tab_bar.records[index].get("page"), "settings")

    def test_describe_it_opens_without_an_assistant(self):
        shown = []
        with (
            patch(
                "browser.agents.providers.assistant_choice.ensure",
                lambda window, then: then(None),
            ),
            patch.object(
                BrowserWindow,
                "_present_dialog",
                lambda self, dialog, **_: shown.append(dialog),
            ),
        ):
            self.window.find_in_history()
        self.assertEqual(len(shown), 1)
        self.assertIsNone(shown[0].command)


if __name__ == "__main__":
    unittest.main()
