"""Address bar edits survive page URL updates, keeping undo and redo."""

import time
import unittest

from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtTest import QTest
from qt_test_support import WAIT_SECONDS, application

from browser.look.chrome_style import chrome_colors
from browser.navigation.address_bar import KIND_ROLE, TITLE_ROLE, AddressBar


class AddressBarEditingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = application()

    def setUp(self):
        self.bar = AddressBar()
        self.bar.show()
        self.bar.activateWindow()
        self.field = self.bar.address_input
        self.bar.set_url("https://example.org/start")
        self.field.setFocus()
        deadline = time.monotonic() + WAIT_SECONDS
        while not self.field.hasFocus() and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(0.01)
        self.assertTrue(self.field.hasFocus())

    def tearDown(self):
        self.bar.close()
        self.bar.deleteLater()

    def type(self, text):
        self.field.selectAll()
        QTest.keyClicks(self.field, text)

    def test_the_star_pops_when_this_page_is_bookmarked(self):
        # "Saved to your bookmarks." duplicated the filled star (design
        # review): the star fills as it swells to 1.15 and back in 200 ms
        # when the page shown is bookmarked; a page already bookmarked, or
        # less motion, just shows it filled.
        from browser.navigation.address_bar import STAR_POP_MS

        bar = self.bar
        bar.colors = dict(bar.colors, glide=True)
        url = "https://example.org/start"
        bar.set_bookmarks([])
        self.assertFalse(bar.bookmarked)
        bar.set_bookmarks([("Start", url)])
        self.assertTrue(bar.bookmarked)
        animation = bar.star_animation
        self.assertEqual(animation.duration(), STAR_POP_MS)
        self.assertEqual(STAR_POP_MS, 200)
        QTest.qWait(STAR_POP_MS + 150)
        # Going to a page already bookmarked: no pop.
        bar.star_animation = None
        bar.set_url("https://example.org/other")
        bar.set_bookmarks([("Start", url), ("Other", "https://example.org/other")])
        self.assertIsNotNone(bar.star_animation)
        QTest.qWait(STAR_POP_MS + 150)
        bar.star_animation = None
        bar.set_url(url)
        self.assertTrue(bar.bookmarked)
        self.assertIsNone(bar.star_animation)
        # Less motion: filled, no pop.
        bar.colors = dict(bar.colors, glide=False)
        bar.set_bookmarks([])
        bar.set_bookmarks([("Start", url)])
        self.assertTrue(bar.bookmarked)
        self.assertIsNone(bar.star_animation)

    def test_page_updates_do_not_erase_typing_or_redo(self):
        self.type("steed docs")
        self.field.undo()
        self.assertTrue(self.field.isRedoAvailable())
        # A single-page app changes its URL while the user is mid-edit.
        self.bar.set_url("https://example.org/start#section")
        self.assertTrue(self.field.isRedoAvailable())
        self.field.redo()
        self.assertEqual(self.field.text(), "steed docs")

    def test_a_long_address_shows_its_start_when_not_typing(self):
        long_url = "https://www.example.org/path?" + "&token=0123456789abcdef" * 20
        self.field.clearFocus()
        self.bar.set_url(long_url)
        self.assertEqual(self.field.cursorPosition(), 0)
        # Leaving the field after looking at the address shows its start too.
        self.field.setFocus()
        self.field.end(False)
        self.field.clearFocus()
        self.assertEqual(self.field.cursorPosition(), 0)
        self.assertEqual(self.field.text(), long_url)

    def test_redo_shortcuts_work_in_the_field(self):
        self.type("abc")
        QTest.keyClick(self.field, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
        undone = self.field.text()
        self.assertNotEqual(undone, "abc")
        QTest.keyClick(
            self.field,
            Qt.Key.Key_Z,
            Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier,
        )
        self.assertEqual(self.field.text(), "abc")
        QTest.keyClick(self.field, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
        QTest.keyClick(self.field, Qt.Key.Key_Y, Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(self.field.text(), "abc")

    def test_escape_restores_and_navigation_commits(self):
        self.type("draft")
        self.bar.set_url("https://example.org/next")
        self.assertEqual(self.field.text(), "draft")
        QTest.keyClick(self.field, Qt.Key.Key_Escape)
        self.assertEqual(self.field.text(), "https://example.org/next")
        self.type("example.com")
        emitted = []
        self.bar.url_changed.connect(emitted.append)
        QTest.keyClick(self.field, Qt.Key.Key_Return)
        self.assertEqual(emitted, ["example.com"])
        self.bar.set_url("https://example.com/")
        self.assertEqual(self.field.text(), "https://example.com/")

    def test_first_click_selects_the_address_later_clicks_place_the_cursor(self):
        # Something else has the keyboard, as when the page was clicked last.
        elsewhere = self.bar.buttons["home"]
        elsewhere.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        elsewhere.setFocus()
        self.assertFalse(self.field.hasFocus())
        middle = QPoint(self.field.width() // 2, self.field.height() // 2)
        QTest.mouseClick(self.field, Qt.MouseButton.LeftButton, pos=middle)
        self.assertTrue(self.field.hasFocus())
        self.assertEqual(self.field.selectedText(), "https://example.org/start")
        # Typing replaces the address instead of adding to its end.
        QTest.keyClicks(self.field, "news")
        self.assertEqual(self.field.text(), "news")
        self.field.setText("https://example.org/start")
        # Once the field has the keyboard, a click places the cursor.
        QTest.mouseClick(self.field, Qt.MouseButton.LeftButton, pos=middle)
        self.assertFalse(self.field.hasSelectedText())
        # A double-click selects one word, not the whole address.
        QTest.mouseDClick(self.field, Qt.MouseButton.LeftButton, pos=middle)
        self.assertTrue(self.field.hasSelectedText())
        self.assertNotEqual(self.field.selectedText(), "https://example.org/start")

    def test_an_at_question_picked_from_the_list_is_asked_once_and_leaves(self):
        # Round 9 walk: after "@claude in one line, what is this page about?"
        # the bar kept the question instead of the page's address; Enter on
        # the row also sent it twice (the list took it, then the box did).
        self.bar.agent_source = lambda: [("claude", "Claude Code")]
        asked = []
        self.bar.url_changed.connect(asked.append)
        for pick in ("keys", "click"):
            with self.subTest(pick=pick):
                asked.clear()
                self.type("@claude in one line, what is this page about?")
                popup = self.bar.completer.popup()
                deadline = time.monotonic() + WAIT_SECONDS
                while not popup.isVisible() and time.monotonic() < deadline:
                    self.app.processEvents()
                if pick == "keys":
                    QTest.keyClick(popup, Qt.Key.Key_Down)
                    QTest.keyClick(popup, Qt.Key.Key_Return)
                else:
                    row = popup.visualRect(self.bar.history_model.index(0, 0))
                    QTest.mouseClick(
                        popup.viewport(), Qt.MouseButton.LeftButton, pos=row.center()
                    )
                QTest.qWait(50)
                self.assertEqual(
                    asked, ["@claude in one line, what is this page about?"]
                )
                self.assertEqual(self.field.text(), "https://example.org/start")
                self.field.setFocus()


class ToolbarStyleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = application()

    def setUp(self):
        self.bar = AddressBar()

    def tearDown(self):
        self.bar.deleteLater()

    def test_site_indicator_follows_the_page_scheme(self):
        for url, kind in (
            ("https://example.org/", "lock"),
            ("http://example.org/", "unlocked"),
            ("steed:welcome", "internal"),
            ("about:blank", "search"),
        ):
            self.bar.set_url(url)
            self.assertEqual(self.bar.site_kind, kind)
        self.bar.set_url("http://x.test/")
        self.assertIn("not encrypted", self.bar.site_action.toolTip())

    def test_new_tab_shows_an_empty_box_other_steed_pages_their_address(self):
        # As in Chrome and Firefox: nothing to delete before typing.
        self.bar.set_url("steed:newtab")
        field = self.bar.address_input
        self.assertEqual(field.text(), "")
        self.assertEqual(field.page_url, "")
        self.assertEqual(self.bar.site_kind, "search")
        self.assertFalse(self.bar.star_action.isVisible())
        self.bar.focus_address()
        self.assertEqual(field.selectedText(), "")
        for url in ("steed:settings", "steed:welcome", "steed:history"):
            self.bar.set_url(url)
            self.assertEqual(field.text(), url)

    def test_a_long_media_title_is_cut_short_with_the_whole_in_its_tooltip(self):
        from browser.navigation.address_bar import MEDIA_TEXT_WIDTH

        title = "Sony WH-1000XM6 Review: the best noise cancelling, again?"
        self.bar.show_media(title, "Playing: " + title)
        button = self.bar.media_btn
        self.assertTrue(button.text().startswith("Sony"))
        self.assertTrue(button.text().endswith("…"))
        # About that wide, far short of the whole title.
        width = button.fontMetrics().horizontalAdvance
        self.assertLess(width(button.text()), MEDIA_TEXT_WIDTH + 10)
        self.assertGreater(width(title), 2 * MEDIA_TEXT_WIDTH)
        self.assertEqual(button.toolTip(), "Playing: " + title)
        # Paused, it says so in a word (the title stayed as if still playing:
        # everyday review, r11); the tooltip names what.
        self.bar.show_media("Song", "Paused: Song", playing=False)
        self.assertEqual(button.text(), "Paused")
        self.assertEqual(button.toolTip(), "Paused: Song")

    def test_the_media_button_leads_with_a_pause_or_play_icon(self):
        # "▶ The Dreamer / 3…": a glyph before a cut-off title didn't read as
        # a media control (everyday review, round 10). An icon first: pause
        # while it plays, play while it's paused, in the toolbar's ink.
        from PyQt6.QtCore import QSize

        from browser.look.chrome_style import icon

        def drawn(which):
            return which.pixmap(QSize(16, 16)).toImage()

        ink = self.bar.colors["ink"]
        button = self.bar.media_btn
        self.bar.show_media("The Dreamer", "Playing: The Dreamer", playing=True)
        self.assertEqual(drawn(button.icon()), drawn(icon("pause", ink, 16)))
        self.assertEqual(button.text(), "The Dreamer")
        self.bar.show_media("The Dreamer", "Paused: The Dreamer", playing=False)
        self.assertEqual(drawn(button.icon()), drawn(icon("play", ink, 16)))
        self.assertNotEqual(drawn(icon("play", ink, 16)), drawn(icon("pause", ink, 16)))

    def test_buttons_use_icons_with_accessible_names_and_a_menu_badge(self):
        for name in ("back", "forward", "reload", "home", "passwords", "menu"):
            button = self.bar.buttons[name]
            self.assertFalse(button.icon().isNull(), name)
            self.assertTrue(button.accessibleName(), name)
            self.assertEqual(button.text(), "")
        self.bar.set_menu_badge("YOLO")
        self.assertEqual(self.bar.menu_btn.text(), "YOLO")
        self.assertEqual(self.bar.menu_btn.objectName(), "WarningBadge")
        self.bar.set_menu_badge("")
        self.assertEqual(self.bar.menu_btn.objectName(), "")

    def rows(self, text):
        self.bar.address_input.setText(text)
        self.bar._suggest(text)
        model = self.bar.history_model
        return [
            (
                model.item(i).data(KIND_ROLE),
                model.item(i).data(TITLE_ROLE),
                model.item(i).data(Qt.ItemDataRole.UserRole),
            )
            for i in range(model.rowCount())
        ]

    def test_suggestions_rank_action_tabs_bookmarks_then_history(self):
        from browser.history.browsing_history import HistoryEntry

        self.bar.set_search_name("DuckDuckGo")
        self.bar.set_history(
            [
                HistoryEntry("https://docs.example/a", "Docs history"),
                HistoryEntry("https://docs.example/b", "Docs bookmarked"),
                HistoryEntry("https://other.example/", "Unrelated"),
            ]
        )
        self.bar.set_bookmarks([("Docs bookmarked", "https://docs.example/b")])
        self.bar.tab_source = lambda: [("Docs tab", "https://docs.example/t", "w:1")]
        rows = self.rows("docs")
        self.assertEqual(
            [kind for kind, _, _ in rows], ["search", "tab", "bookmark", "history"]
        )
        self.assertEqual(rows[0][1], "Search DuckDuckGo for “docs”")
        self.assertEqual(rows[0][2], "docs")
        # The bookmarked page is not repeated from history.
        self.assertEqual([r[2] for r in rows].count("https://docs.example/b"), 1)
        self.assertEqual(self.rows("docs.example")[0][0], "go")
        self.assertEqual(self.rows("docs tab")[1][0], "tab")

    def test_at_offers_your_assistants_straight_away(self):
        self.bar.set_search_name("DuckDuckGo")
        self.bar.agent_source = lambda: [("codex", "Codex"), ("claude", "Claude Code")]
        rows = self.rows("@how long do horses live")
        self.assertEqual(
            rows,
            [
                (
                    "ask",
                    "Ask Codex: “how long do horses live”",
                    "@codex how long do horses live",
                ),
                (
                    "ask",
                    "Ask Claude Code: “how long do horses live”",
                    "@claude how long do horses live",
                ),
            ],
        )  # Not a web search, and nothing sent to the search engine.
        self.assertEqual(
            self.rows("@claude how fast"),
            [("ask", "Ask Claude Code: “how fast”", "@claude how fast")],
        )
        # "With this page" only where a web page goes along: not on New Tab.
        self.bar.set_url("https://example.org/tides")
        self.assertEqual(
            self.rows("@")[0], ("ask", "Ask Codex about this page", "@codex")
        )
        hint = self.bar.history_model.item(0).data(Qt.ItemDataRole.ToolTipRole)
        self.assertEqual(hint, "Your assistant answers, with this page")
        # A question naming another tab says that one goes (round 10: "Using
        # my RTINGS tab…" read "with this page" and sent the page in front).
        self.bar.ask_pages_source = lambda question: (
            "your rtings.com tab" if "RTINGS" in question else ""
        )
        self.rows("@ Using my RTINGS tab, list the top 3")
        hint = self.bar.history_model.item(0).data(Qt.ItemDataRole.ToolTipRole)
        self.assertEqual(hint, "Your assistant answers, with your rtings.com tab")
        self.rows("@ summarize this")
        hint = self.bar.history_model.item(0).data(Qt.ItemDataRole.ToolTipRole)
        self.assertEqual(hint, "Your assistant answers, with this page")
        self.bar.set_url("")
        self.assertEqual(self.rows("@")[0], ("ask", "Ask Codex", "@codex"))
        hint = self.bar.history_model.item(0).data(Qt.ItemDataRole.ToolTipRole)
        self.assertEqual(hint, "Your assistant answers")
        # Nothing set up yet: one row for your assistant.
        self.bar.agent_source = lambda: []
        self.assertEqual(
            self.rows("@what is this"),
            [("ask", "Ask your assistant: “what is this”", "@what is this")],
        )
        navigated = []
        self.bar.url_changed.connect(navigated.append)
        self.bar._on_suggestion(self.bar.history_model.index(0, 0))
        self.assertEqual(navigated, ["@what is this"])

    def test_at_in_incognito_is_a_search_that_says_agents_are_off(self):
        self.bar.set_search_name("DuckDuckGo")
        self.bar.agent_source = lambda: [("codex", "Codex")]
        self.bar.show_profile("Incognito", private=True, shown=True)
        rows = self.rows("@ how long do horses live")
        # Your words, searched (not the assistants, which are off here).
        self.assertEqual(
            rows,
            [
                (
                    "search",
                    "Search DuckDuckGo for “how long do horses live”",
                    "how long do horses live",
                )
            ],
        )
        self.assertEqual(
            self.bar.history_model.item(0).data(Qt.ItemDataRole.ToolTipRole),
            "Agents are off in incognito",
        )

    def test_choosing_a_tab_switches_instead_of_navigating(self):
        self.bar.tab_source = lambda: [("Mail", "https://mail.example/", "w:7")]
        switched, navigated = [], []
        self.bar.tab_switch_requested.connect(switched.append)
        self.bar.url_changed.connect(navigated.append)
        self.rows("mail")
        self.bar._on_suggestion(self.bar.history_model.index(1, 0))
        self.assertEqual((switched, navigated), (["w:7"], []))
        self.bar._on_suggestion(self.bar.history_model.index(0, 0))
        self.assertEqual(navigated, ["mail"])

    def test_suggestions_are_bounded_and_keep_the_active_page_out(self):
        from browser.history.browsing_history import HistoryEntry

        self.bar.set_history(
            [HistoryEntry(f"https://site{i}.example/", f"Site {i}") for i in range(30)]
        )
        self.bar.set_url("https://current.example/")
        self.bar.tab_source = lambda: [
            ("Site current", "https://current.example/", "w:1")
        ]
        rows = self.rows("site")
        self.assertLessEqual(len(rows), 10)
        self.assertNotIn("tab", [kind for kind, _, _ in rows])
        dark = chrome_colors("#1e1e1e", True)
        self.bar.apply_style(dark)
        self.assertIn(dark["accent"], self.bar.styleSheet())


if __name__ == "__main__":
    unittest.main()
