"""Command palette, tab search and Chrome-style tab keyboard shortcuts."""

import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from PyQt6.QtCore import QCoreApplication, QEvent, Qt
from PyQt6.QtTest import QTest
from qt_test_support import WAIT_SECONDS, application, keep_directory

from browser.menus.command_palette import menu_commands
from browser.window.browser_window import BrowserWindow


class CommandPaletteTests(unittest.TestCase):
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
        self.window.resize(1000, 700)
        self.window.show()
        self.window.activateWindow()
        self.windows = [self.window]

    def tearDown(self):
        for window in reversed(self.windows):
            window.close()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.home_patch.stop()

    def wait(self, predicate, timeout=WAIT_SECONDS):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self.app.processEvents()
            if predicate():
                return
            time.sleep(0.01)
        self.fail("Timed out")

    def js(self, palette, code):
        results = []
        palette.surface.page.runJavaScript(code, results.append)
        self.wait(lambda: bool(results))
        return results[0]

    def opened(self, mode=""):
        # A popup closes when another window activates, so settle focus first.
        self.window.raise_()
        self.window.activateWindow()
        deadline = time.monotonic() + 0.5
        while time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(0.01)
        self.window._open_palette(mode)
        palette = self.window._palette
        self.wait(lambda: palette.surface.ready and palette.isVisible())
        self.wait(
            lambda: (
                self.js(palette, "document.querySelectorAll('#results li').length") > 0
            )
        )
        return palette

    def test_the_palette_is_glass_in_the_menus_panel(self):
        # A dark rectangle with no blur and corners of its own (design
        # review): the palette is the menus' rounded glass panel, on the
        # tokens, in the window's light or dark.
        palette = self.opened()
        self.assertTrue(palette.surface.transparent)
        self.assertIsNotNone(palette.backdrop)  # The frosted window behind.
        style = "getComputedStyle(document.body)"
        self.assertEqual(self.js(palette, f"{style}.borderTopLeftRadius"), "14px")
        fill = self.js(
            palette,
            "(() => { const p = document.createElement('i');"
            " p.style.background = 'var(--glass-fill)'; document.body.append(p);"
            " const c = getComputedStyle(p).backgroundColor; p.remove(); return c; })()",
        )
        self.assertEqual(self.js(palette, f"{style}.backgroundColor"), fill)
        self.assertIn("0.94", fill)  # Solid enough to read, glass all the same.
        dark = self.window.profile_manager.registry.page_style.dark(
            self.window.profile_manager.current_profile_name
        )
        self.assertEqual(
            self.js(palette, "document.documentElement.dataset.theme"),
            "dark" if dark else "light",
        )
        palette.hide()

    def test_the_palette_is_as_tall_as_its_results(self):
        # "Export settings" found one command, under which the palette stood
        # 440 px tall, empty down to its footer (round 18's walk): it fits
        # its results, up to its full height, where the rest scroll. Each
        # change is waited for until the palette has settled on it: its
        # height follows the page a moment later, which is long under load
        # (the height read just after opening was sometimes already fitted).
        palette = self.opened()
        full = palette.full_height
        rows = "document.querySelectorAll('#results li').length"
        gap = (
            "document.querySelector('footer').getBoundingClientRect().top"
            " - [...document.querySelectorAll('#results li')].at(-1)"
            ".getBoundingClientRect().bottom"
        )

        def search(text):
            self.js(
                palette,
                f"(q => {{ q.value = {text!r}; q.dispatchEvent(new Event('input'));"
                " })(document.getElementById('query')); true",
            )

        def fitted_to_one():
            return (
                self.js(palette, rows) == 1
                and palette.height() < full - 100
                and 0 <= self.js(palette, gap) < 24
            )

        search("Export settings")
        self.wait(fitted_to_one)
        # Many: its full height, scrolling.
        search(">")
        self.wait(
            lambda: (
                palette.height() == full
                and self.js(
                    palette,
                    "(l => l.scrollHeight > l.clientHeight)"
                    "(document.getElementById('results'))",
                )
            )
        )
        search("Export settings")
        self.wait(fitted_to_one)
        # Opened again (at its full height) for what it fitted before: it
        # fits again. The page sent nothing new, as its own height had not
        # changed, and the palette stayed 440 px tall.
        palette.hide()
        self.wait(lambda: not palette.isVisible())
        palette = self.opened()
        search("Export settings")
        self.wait(fitted_to_one)
        palette.hide()

    def test_steed_pages_are_written_as_the_address_bar_writes_them(self):
        # The palette listed New Tab and Welcome as steed://newtab/ and
        # steed://welcome/ while the address bar writes steed:memory (round
        # 18's walk): it writes them the same way.
        # (Memory first: opened from a New Tab, it takes that tab's place.)
        self.window._new_tab(url="steed:memory")
        self.window._new_tab(url="steed:newtab")
        self.wait(
            lambda: any(
                t.url().toString() == "steed://newtab/" for t in self.window.tabs
            )
        )
        palette = self.opened()
        details = self.js(
            palette,
            "[...document.querySelectorAll('#results li .detail')]"
            ".map(d => d.textContent)",
        )
        self.assertIn("steed:newtab", details)
        self.assertIn("steed:memory", details)
        self.assertFalse([d for d in details if "steed://" in d], details)
        palette.hide()

    def test_menu_commands_include_nested_actions_with_their_path(self):
        commands = {
            text: path for path, text, _ in menu_commands(self.window._layout_menus)
        }
        self.assertIn("New tab", commands)
        self.assertIn("Toggle developer tools", commands)
        self.assertIn("Developer tools", commands["Toggle developer tools"])

    def test_typing_filters_and_enter_runs_a_command(self):
        before = len(self.window.tabs)
        palette = self.opened()
        self.js(
            palette,
            """const q = document.getElementById('query'); q.value = '>new tab';
            q.dispatchEvent(new Event('input')); true""",
        )
        first = self.js(
            palette, "document.querySelector('#results li .title').textContent"
        )
        self.assertEqual(first, "New tab")
        self.js(
            palette,
            "document.getElementById('query').dispatchEvent("
            "new KeyboardEvent('keydown', {key: 'Enter'})); true",
        )
        self.wait(lambda: len(self.window.tabs) == before + 1)
        self.wait(lambda: not palette.isVisible())

    def test_commands_are_found_by_what_they_do(self):
        # A power user typed ">theme" and ">dark" and found nothing: Style is
        # "Page Style…". Commands are found by the words people use too, with
        # or without ">", and the palette says it searches everything.
        palette = self.opened()

        def titles(text):
            self.js(
                palette,
                "(() => { const q = document.getElementById('query'); q.value = "
                + repr(text)
                + "; q.dispatchEvent(new Event('input')); return true; })()",
            )
            return self.js(
                palette,
                "[...document.querySelectorAll('#results li .title')]"
                ".map(t => t.textContent)",
            )

        for text in (">theme", ">dark", "dark", "vertical tabs", ">task manager"):
            found = titles(text)
            self.assertTrue(
                {"Page style…", "Tabs on the side", "Memory & performance…"}
                & set(found[:3]),
                (text, found),
            )
        self.assertIn(
            "search everything",
            self.js(palette, "document.querySelector('footer').textContent").lower(),
        )
        from browser.menus.command_palette import NativeCommandPalette

        native = NativeCommandPalette(self.window)
        try:
            native.present(">theme")
            self.assertEqual(native.results.item(0).text(), "Page style…")
        finally:
            native.hide()
            native.deleteLater()

    def test_settings_are_found_and_open_at_the_setting(self):
        # "theme" and "dark" found Page Style but never Settings' own Dark
        # appearance switch (power review, r11). Settings' settings are in
        # the palette; choosing one opens Settings at it.
        palette = self.opened()

        def rows(text):
            self.js(
                palette,
                "(() => { const q = document.getElementById('query'); q.value = "
                + repr(text)
                + "; q.dispatchEvent(new Event('input')); return true; })()",
            )
            return self.js(
                palette,
                "[...document.querySelectorAll('#results li')].map(li => ["
                "li.querySelector('.badge').textContent,"
                " li.querySelector('.title').textContent,"
                " li.querySelector('.detail').textContent])",
            )

        self.assertIn(["Setting", "Dark appearance", "Settings › View"], rows("theme"))
        self.assertIn(["Setting", "Dark appearance", "Settings › View"], rows(">dark"))
        found = rows("dark")
        self.assertEqual(found[0][:2], ["Setting", "Dark appearance"])
        # By its name, the same in Settings → View and Style.
        self.assertIn(
            ["Setting", "Tab position", "Settings › View"], rows("vertical tabs")
        )
        # Not a form's fields (a new profile's name).
        self.assertNotIn("Profile name", [title for _, title, _ in rows("profile")])
        rows("dark")
        self.js(
            palette,
            "document.getElementById('query').dispatchEvent("
            "new KeyboardEvent('keydown', {key: 'Enter'})); true",
        )
        self.wait(lambda: self.window.settings_dialog is not None)
        dialog = self.window.settings_dialog
        self.assertEqual(dialog._section, "view")
        self.assertEqual(dialog._intent, "find:dark_mode")

        def settings(script):
            results = []
            dialog.surface.page.runJavaScript(script, results.append)
            self.wait(lambda: bool(results))
            return results[0]

        self.wait(lambda: dialog.surface.ready)
        self.wait(
            lambda: settings(
                "document.activeElement === document.getElementById('dark_mode')"
            )
        )
        self.assertTrue(
            settings(
                "!document.querySelector('[data-panel=view]').hidden &&"
                " document.getElementById('dark_mode').closest('.settings-card')"
                ".classList.contains('found')"
            )
        )
        # The lighter palette finds them too.
        from browser.menus.command_palette import NativeCommandPalette

        native = NativeCommandPalette(self.window)
        try:
            native.present("dark")
            self.assertEqual(native.results.item(0).text(), "Setting · Dark appearance")
        finally:
            native.hide()
            native.deleteLater()

    def test_palette_ranks_word_starts_and_drops_scattered_letters(self):
        # A power user typed ">pin" and got Print, Settings, New Profile and
        # Split View: letters scattered through words matched. Whole words and
        # word starts rank first; scattered letters are no match.
        palette = self.opened()

        def titles(text):
            self.js(
                palette,
                "(() => { const q = document.getElementById('query'); q.value = "
                + repr(text)
                + "; q.dispatchEvent(new Event('input')); return true; })()",
            )
            return self.js(
                palette,
                "[...document.querySelectorAll('#results li .title')]"
                ".map(t => t.textContent)",
            )

        junk = {
            "Print…",
            "Settings…",
            "New profile…",
            "New profile in new window…",
            "Split view with next tab",
        }
        self.assertFalse(junk & set(titles(">pin")), titles(">pin"))
        self.assertEqual(titles(">pin")[0], "Pin tab")
        self.assertEqual(titles(">print")[0], "Print…")
        self.assertEqual(titles(">settings")[0], "Settings…")
        # A word's start anywhere in the name still finds it.
        self.assertIn("New profile in new window…", titles(">window"))
        from browser.menus.command_palette import NativeCommandPalette

        native = NativeCommandPalette(self.window)
        try:
            native.present(">pin")
            shown = {
                native.results.item(i).text().split("    ")[0]
                for i in range(native.results.count())
            }
            self.assertFalse(junk & shown, shown)
            native.present(">settings")
            self.assertTrue(native.results.item(0).text().startswith("Settings…"))
        finally:
            native.hide()
            native.deleteLater()

    def test_config_and_about_config_find_every_setting_by_name(self):
        # steed:config (Steed's about:config) is in no menu: the palette
        # finds it by ">config" and "about:config", and opens it.
        palette = self.opened()

        def titles(text):
            self.js(
                palette,
                "(() => { const q = document.getElementById('query'); q.value = "
                + repr(text)
                + "; q.dispatchEvent(new Event('input')); return true; })()",
            )
            return self.js(
                palette,
                "[...document.querySelectorAll('#results li .title')]"
                ".map(t => t.textContent)",
            )

        name = "Every setting by name (steed:config)…"
        self.assertEqual(titles(">config")[0], name)
        self.assertEqual(titles("about:config")[0], name)
        self.assertEqual(titles(">settings")[0], "Settings…")
        self.assertNotIn(
            name,
            [
                a.text()
                for a in self.window._layout_menus["general"].actions()
                if a.isVisible()
            ],
        )
        titles(">config")
        self.js(
            palette,
            "document.getElementById('query').dispatchEvent("
            "new KeyboardEvent('keydown', {key: 'Enter'})); true",
        )
        self.wait(
            lambda: (
                self.window.tabs[self.window.current_tab_index].workspace_name
                == "config"
            )
        )
        from browser.menus.command_palette import NativeCommandPalette

        native = NativeCommandPalette(self.window)
        try:
            native.present(">config")
            self.assertTrue(native.results.item(0).text().startswith(name))
        finally:
            native.hide()
            native.deleteLater()

    def test_at_says_with_this_page_only_where_a_page_goes_with_it(self):
        # On New Tab the rows read "Ask Claude Code: “…” · Your assistant
        # answers, with this page", but New Tab has no page to send.
        from PyQt6.QtCore import QUrl

        from browser.menus.command_palette import NativeCommandPalette

        agents = [("claude", "Claude Code")]
        rows = (
            "[...document.querySelectorAll('#results li')].map(li => "
            "[li.querySelector('.title').textContent,"
            " li.querySelector('.detail').textContent])"
        )

        def asked(text):
            palette = self.opened()
            self.js(
                palette,
                "(() => { const q = document.getElementById('query'); q.value = "
                + repr(text)
                + "; q.dispatchEvent(new Event('input')); return true; })()",
            )
            shown = self.js(palette, rows)
            palette.hide()
            native = NativeCommandPalette(self.window)
            try:
                native.present(text)
                return shown, native.results.item(0).text()
            finally:
                native.hide()
                native.deleteLater()

        with patch.object(self.window, "_suggestion_agents", return_value=agents):
            newtab = self.window._new_tab(url="steed:newtab", return_tab=True)
            self.wait(lambda: newtab.url().scheme() == "steed")
            self.assertEqual(
                asked("@Which is cheaper?"),
                (
                    [
                        [
                            "Ask Claude Code: “Which is cheaper?”",
                            "Your assistant answers",
                        ]
                    ],
                    "Ask · Ask Claude Code: “Which is cheaper?”",
                ),
            )
            self.assertEqual(
                asked("@"),
                (
                    [["Ask Claude Code", "Your assistant answers"]],
                    "Ask · Ask Claude Code",
                ),
            )
            # A web page goes with the question, and the rows say so.
            newtab.setHtml(
                "<title>Kettles</title><p>Steel.</p>", QUrl("https://shop.example/")
            )
            self.wait(lambda: newtab.url().host() == "shop.example")
            self.assertEqual(
                asked("@"),
                (
                    [
                        [
                            "Ask Claude Code about this page",
                            "Your assistant answers, with this page",
                        ]
                    ],
                    "Ask · Ask Claude Code about this page",
                ),
            )

    def test_at_says_which_tab_goes_when_the_question_names_one(self):
        # Round 10 (everyday): "@ Using my RTINGS tab, list…" read "Your
        # assistant answers, with this page" and sent the Guardian in front.
        from PyQt6.QtCore import QUrl

        detail = (
            "[...document.querySelectorAll('#results li .detail')]"
            ".map(node => node.textContent)"
        )

        def opened_with(text):
            palette = self.opened()
            self.js(
                palette,
                "(() => { const q = document.getElementById('query'); q.value = "
                + repr(text)
                + "; q.dispatchEvent(new Event('input')); return true; })()",
            )
            shown = self.js(palette, detail)
            palette.hide()
            return shown

        front = self.window.tabs[self.window.current_tab_index]
        rtings = self.window._new_tab(url="about:blank", return_tab=True)
        for tab, title, address in (
            (front, "Latest news from the Guardian", "https://www.theguardian.com/"),
            (
                rtings,
                "Best Headphones - RTINGS.com",
                "https://www.rtings.com/headphones",
            ),
        ):
            tab.setHtml(f"<title>{title}</title><p>Words.</p>", QUrl(address))
        self.wait(
            lambda: rtings.title() and front.url().host() == "www.theguardian.com"
        )
        self.window._switch_tab(self.window.tabs.index(front))
        self.wait(lambda: self.window.tabs[self.window.current_tab_index] is front)
        with patch.object(
            self.window, "_suggestion_agents", return_value=[("claude", "Claude Code")]
        ):
            for question, words in (
                ("Using my RTINGS tab, list the top 3", "your rtings.com tab"),
                ("in my headphones tab, which lasts longest?", "your rtings.com tab"),
                (
                    "compare this page with my rtings.com tab",
                    "this page and your rtings.com tab",
                ),
                (
                    "is this cheaper than on rtings?",
                    "this page and your rtings.com tab",
                ),
                ("summarize this", ""),
            ):
                with self.subTest(question=question):
                    # As Steed sends it (BrowserWindow.named_tabs).
                    self.assertEqual(self.window.named_pages_words(question), words)
                    self.assertEqual(
                        opened_with("@" + question),
                        ["Your assistant answers, with " + (words or "this page")],
                    )

    def test_at_asks_the_agent_and_percent_searches_tabs(self):
        # "@" asked the agent in the address bar but searched tabs in the
        # palette. It asks the agent in both now; tabs have "%" (Firefox's
        # token for open tabs).
        agents = [("codex", "Codex"), ("claude", "Claude Code")]
        with (
            patch.object(self.window, "_suggestion_agents", return_value=agents),
            patch.object(self.window, "ask_typed") as asked,
        ):
            palette = self.opened()

            def rows(text):
                self.js(
                    palette,
                    "(() => { const q = document.getElementById('query'); q.value = "
                    + repr(text)
                    + "; q.dispatchEvent(new Event('input')); return true; })()",
                )
                return self.js(
                    palette,
                    "[...document.querySelectorAll('#results li')].map(li => "
                    "[li.className.split(' ')[0], li.querySelector('.title').textContent])",
                )

            self.assertEqual(
                rows("@Which is cheaper?"),
                [
                    ["ask", "Ask Codex: “Which is cheaper?”"],
                    ["ask", "Ask Claude Code: “Which is cheaper?”"],
                ],
            )
            self.assertEqual(
                rows("@claude sum it up"), [["ask", "Ask Claude Code: “sum it up”"]]
            )
            self.assertEqual({kind for kind, _ in rows("%")}, {"tab"})
            self.assertIn(
                "% tabs",
                self.js(palette, "document.querySelector('footer').textContent"),
            )
            rows("@claude sum it up")
            self.js(
                palette,
                "document.getElementById('query').dispatchEvent("
                "new KeyboardEvent('keydown', {key: 'Enter'})); true",
            )
            self.wait(lambda: asked.called)
            tab, text = asked.call_args.args
            self.assertIs(tab, self.window.tabs[self.window.current_tab_index])
            self.assertEqual(text, "@claude sum it up")
            self.wait(lambda: not palette.isVisible())
            # A forged question for the page is refused: it must be an "@" one.
            asked.reset_mock()
            palette.command(
                {"context": palette.context, "action": "ask", "text": "steed:x"}
            )
            self.assertFalse(asked.called)
            # The lighter palette asks the same way.
            from browser.menus.command_palette import NativeCommandPalette

            native = NativeCommandPalette(self.window)
            try:
                native.present("@codex hi")
                self.assertEqual(native.results.item(0).text(), "Ask · Ask Codex: “hi”")
                native._choose_current()
                self.assertEqual(asked.call_args.args[1], "@codex hi")
            finally:
                native.hide()
                native.deleteLater()
        # With agent features off, "@" asks nobody and says how to find tabs.
        self.window.address_bar.ask_agents = False
        palette = self.opened()
        rows("@hello")
        self.assertEqual(
            self.js(palette, "document.querySelectorAll('#results li').length"), 0
        )
        self.assertIn(
            "% searches your tabs",
            self.js(palette, "document.getElementById('empty').textContent"),
        )

    def test_tab_search_opens_with_its_scope_as_a_chip(self):
        # Ctrl+Shift+E opened with "%" selected, so the first letter typed
        # replaced it and searched everything (power review, r11); the scope
        # is a chip before the box now, the box empty for the words.
        palette = self.opened("%")
        palette.hide()
        self.window._open_palette("%")
        self.wait(lambda: palette.isVisible())
        self.assertEqual(self.js(palette, "steedPalette.query()"), ["%", "", 0])
        self.assertEqual(
            self.js(
                palette,
                "[document.getElementById('scope').hidden,"
                " document.getElementById('scope-name').textContent]",
            ),
            [False, "Tabs"],
        )
        # Opened with nothing, the box is empty and ready to type in.
        palette.hide()
        self.window._open_palette()
        self.wait(lambda: palette.isVisible())
        self.assertEqual(self.js(palette, "steedPalette.query()"), ["", "", 0])
        self.assertTrue(self.js(palette, "document.getElementById('scope').hidden"))

    def test_backspace_takes_a_whole_scope_prefix_and_a_new_one_replaces_it(self):
        # Opened with "% " from the tab strip's arrow, Backspace took only the
        # space, and ">theme" then searched "%>theme" and found nothing (design
        # review, 2026-12-02, shots 157-159). The scope is a chip: Backspace
        # takes it away, and a prefix typed at the start replaces it.
        palette = self.opened("%")
        keys = palette.surface.view.focusProxy() or palette.surface.view
        query = "steedPalette.query()"
        QTest.keyClick(keys, Qt.Key.Key_Backspace)
        self.wait(lambda: self.js(palette, query) == ["", "", 0])
        QTest.keyClicks(keys, ">theme")
        self.wait(lambda: self.js(palette, query) == [">", "theme", 5])
        first = "document.querySelector('#results li .title').textContent"
        self.wait(lambda: self.js(palette, first) == "Page style…")
        # Another prefix typed at the start of the query replaces the one there.
        palette.hide()
        self.window._open_palette("%")
        self.wait(
            lambda: palette.isVisible() and self.js(palette, query) == ["%", "", 0]
        )
        QTest.keyClicks(keys, ">theme")
        self.wait(lambda: self.js(palette, query) == [">", "theme", 5])
        # Typed further along, the same characters are only text.
        QTest.keyClicks(keys, "%")
        self.wait(lambda: self.js(palette, query) == [">", "theme%", 6])
        # The plain palette does the same.
        from browser.menus.command_palette import NativeCommandPalette

        native = NativeCommandPalette(self.window)
        try:
            native.present("% ")
            native.query.setCursorPosition(2)
            QTest.keyClick(native.query, Qt.Key.Key_Backspace)
            self.assertEqual(
                (native.query.text(), native.query.cursorPosition()), ("", 0)
            )
            native.query.setText("% ")
            native.query.setCursorPosition(2)
            QTest.keyClicks(native.query, ">theme")
            self.assertEqual(native.query.text(), ">theme")
            self.assertEqual(native.results.item(0).text(), "Page style…")
        finally:
            native.hide()
            native.deleteLater()

    def test_scopes_are_chips_set_from_the_footer_keys_and_removed_with_their_x(self):
        # The footer's "only: > commands and settings, % tabs…" wrapped and
        # did nothing when clicked (design review): key-cap chips that set
        # the scope, shown as a chip in the box with an ×.
        palette = self.opened()
        footer = self.js(
            palette,
            "[...document.querySelectorAll('footer [data-scope]')].map(b =>"
            " [b.dataset.scope, b.querySelector('kbd').textContent, b.textContent])",
        )
        self.assertEqual([scope for scope, _, _ in footer], [">", "%", "#", "*", "@"])
        self.assertTrue(all(key == scope for scope, key, _ in footer))
        self.js(palette, "document.querySelector('[data-scope=\"%\"]').click(); true")
        self.wait(lambda: self.js(palette, "steedPalette.query()")[0] == "%")
        kinds = "[...document.querySelectorAll('#results li')].map(li => li.className.split(' ')[0])"
        self.wait(lambda: set(self.js(palette, kinds)) == {"tab"})
        self.assertEqual(self.js(palette, "document.activeElement.id"), "query")
        self.js(palette, "document.getElementById('scope-clear').click(); true")
        self.wait(lambda: self.js(palette, "steedPalette.query()")[0] == "")
        self.assertTrue(self.js(palette, "document.getElementById('scope').hidden"))
        palette.hide()

    def test_the_footers_chips_keep_one_line_in_french(self):
        # In French "@ agent" went to a line of its own under the other
        # chips (w18 design walk): the chips stay on one line together, in
        # the widest palette and the narrowest, and nothing is cut off.
        from browser import i18n

        i18n.use("fr-CA")
        try:
            for width in (1000, 540):
                self.window.resize(width, 700)
                palette = self.opened()
                footer = "document.querySelector('footer')"
                self.assertIn("seulement", self.js(palette, footer + ".textContent"))
                tops = self.js(
                    palette,
                    "[...document.querySelectorAll('footer [data-scope]')]"
                    ".map(b => Math.round(b.getBoundingClientRect().top))",
                )
                self.assertEqual(len(set(tops)), 1, (width, tops))
                self.assertTrue(
                    self.js(
                        palette,
                        f"(f => f.scrollWidth <= f.clientWidth + 1)({footer})",
                    ),
                    width,
                )
                palette.hide()
        finally:
            i18n.use(i18n.ENGLISH)

    def test_rows_show_icons_and_a_setting_turns_on_and_off_in_place(self):
        # A column of TAB / SETTING labels, and settings that didn't say
        # whether they were on (design review): 16 px icons, and a setting's
        # switch, changed in place, the palette staying open.
        palette = self.opened()
        look = self.js(
            palette,
            "(li => [!!li.querySelector('svg.kind-icon'),"
            " getComputedStyle(li.querySelector('.kind-icon')).width,"
            " li.querySelector('.badge').getBoundingClientRect().width])"
            "(document.querySelector('#results li'))",
        )
        self.assertEqual(look[:2], [True, "16px"])
        self.assertLessEqual(look[2], 1)  # The words, for screen readers only.
        self.js(
            palette,
            "(() => { const q = document.getElementById('query'); q.value = 'dark';"
            " q.dispatchEvent(new Event('input')); return true; })()",
        )
        switch = (
            "[...document.querySelectorAll('#results li')].find(li =>"
            " li.querySelector('.title').textContent === 'Dark appearance')"
            ".querySelector('.switch')"
        )
        styles = self.window.profile_manager.registry.page_style
        profile = self.window.profile_manager.current_profile_name
        before = bool(styles.dark(profile))
        self.wait(lambda: self.js(palette, f"!!{switch}"))
        self.assertEqual(
            self.js(palette, f"{switch}.getAttribute('aria-checked')"),
            "true" if before else "false",
        )
        self.js(palette, f"{switch}.click(); true")
        self.wait(lambda: bool(styles.dark(profile)) is not before)
        self.wait(
            lambda: (
                self.js(palette, f"{switch}.getAttribute('aria-checked')")
                == ("false" if before else "true")
            )
        )
        self.assertTrue(palette.isVisible())
        self.assertIsNone(self.window.settings_dialog)
        palette.hide()

    def test_nothing_matches_offers_a_web_search(self):
        # "Nothing matches" in a corner, and nowhere to go (design review): a
        # centred note, and "Search the web for …" (Enter does it too).
        palette = self.opened()
        self.js(
            palette,
            "(() => { const q = document.getElementById('query');"
            " q.value = 'zqxv wplm'; q.dispatchEvent(new Event('input'));"
            " return true; })()",
        )
        self.wait(
            lambda: not self.js(palette, "document.getElementById('empty').hidden")
        )
        self.assertEqual(
            self.js(palette, "document.getElementById('search-web').textContent"),
            "Search the web for “zqxv wplm”",
        )
        self.assertEqual(
            self.js(
                palette, "getComputedStyle(document.getElementById('empty')).alignItems"
            ),
            "center",
        )
        expected = self.window.address_bar.search_address("zqxv wplm")
        with patch.object(self.window, "_new_tab") as opened:  # No real search.
            self.js(palette, "document.getElementById('search-web').click(); true")
            self.wait(lambda: opened.called)
        self.assertEqual(opened.call_args.kwargs, {"url": expected})
        self.wait(lambda: not palette.isVisible())

    def test_nothing_matches_and_its_button_fit_after_a_short_list(self):
        # Typed after a list of one, "Search the web for …" was cut by the
        # palette's bottom and the footer gone (the walk after round 20).
        palette = self.opened()

        def search(text):
            self.js(
                palette,
                f"(q => {{ q.value = {text!r}; q.dispatchEvent(new Event('input'));"
                " })(document.getElementById('query')); true",
            )

        search("Export settings")
        self.wait(lambda: palette.height() < palette.full_height - 100)
        search("zqxv wplm")
        fits = (
            "(() => { const b = document.getElementById('search-web')"
            ".getBoundingClientRect(); const f = document.querySelector('footer')"
            ".getBoundingClientRect(); return !document.getElementById('empty')"
            ".hidden && b.height > 0 && b.bottom <= f.top"
            " && f.bottom <= innerHeight + 1; })()"
        )
        self.wait(lambda: self.js(palette, fits))
        palette.hide()

    def test_private_windows_dont_offer_agents_and_say_which_window_it_is(self):
        # The palette offered "…or @ to ask your agent" and the "@ agent"
        # chip in incognito and the private profile, and @ there said "an
        # incognito window" in the private profile (the walk after round 21).
        from browser.profiles.profile_manager import PRIVATE_NAME

        for kind, words in (
            ("search", "Agents are off in incognito."),
            (PRIVATE_NAME, "Agents are off in the private profile."),
        ):
            self.window._switch_to_profile(kind)
            palette = self.opened()
            self.assertNotIn(
                "@", self.js(palette, "document.getElementById('query').placeholder")
            )
            self.assertTrue(
                self.js(
                    palette,
                    "getComputedStyle(document.querySelector('[data-scope=\"@\"]'))"
                    ".display === 'none'",
                )
            )
            self.js(
                palette,
                "(q => { q.value = '@hello'; q.dispatchEvent(new Event('input'));"
                " })(document.getElementById('query')); true",
            )
            self.wait(
                lambda words=words, palette=palette: (
                    words
                    in self.js(
                        palette, "document.getElementById('empty-text').textContent"
                    )
                )
            )
            # No "@ Ask your agent" chip nor its placeholder over that line
            # (the walk after round 21, second pass): "@" stays as typed,
            # and what follows it can be searched, as the address bar does.
            shown = self.js(
                palette,
                "[document.getElementById('scope').hidden,"
                " document.getElementById('query').value,"
                " document.getElementById('query').placeholder,"
                " document.getElementById('search-web').textContent]",
            )
            self.assertEqual(shown[:2], [True, "@hello"], (kind, shown))
            self.assertNotIn("agent", shown[2].lower())
            self.assertEqual(shown[3], "Search the web for “hello”")
            palette.hide()
            self.wait(lambda palette=palette: not palette.isVisible())
        self.window._switch_to_profile("global")
        palette = self.opened()
        self.assertIn(
            "@", self.js(palette, "document.getElementById('query').placeholder")
        )
        palette.hide()

    def test_a_long_word_with_no_match_stays_inside_the_palette(self):
        # A long unbroken query pushed "Nothing matches …" and "Search the
        # web for …" past both edges of the panel (the walk after round 21).
        palette = self.opened()
        long = "wvzqx" * 60
        self.js(
            palette,
            f"(q => {{ q.value = {long!r}; q.dispatchEvent(new Event('input'));"
            " })(document.getElementById('query')); true",
        )
        inside = (
            "(() => { const w = document.documentElement.clientWidth;"
            " return !document.getElementById('empty').hidden"
            " && ['empty-text', 'search-web'].every(id => {"
            " const r = document.getElementById(id).getBoundingClientRect();"
            " return r.width > 0 && r.left >= 0 && r.right <= w; }); })()"
        )
        self.wait(lambda: self.js(palette, inside))
        palette.hide()

    def test_tab_search_switches_to_tabs_in_other_windows(self):
        profile = self.window.profile_manager.current_profile_name
        self.window._pop_out_profile_named(profile)
        other = self.window._child_windows[-1]
        self.windows.append(other)
        target = other._new_tab(url="about:blank#find-me", return_tab=True)
        other._switch_tab(0)
        palette = self.opened("%")
        kinds = self.js(
            palette,
            "[...document.querySelectorAll('#results li')].map(li => li.className.split(' ')[0])",
        )
        self.assertEqual(set(kinds), {"tab"})
        token = next(key for key, item in palette.items.items() if item[2] is target)
        palette.command({"context": palette.context, "action": "choose", "id": token})
        self.assertIs(other.tabs[other.current_tab_index], target)
        # Stale or forged choices do nothing.
        palette.command({"context": "other", "action": "choose", "id": token})
        palette.command({"context": palette.context, "action": "choose", "id": "x"})

    def test_history_and_bookmarks_are_searched_and_open_in_a_new_tab(self):
        profile = self.window.profile_manager.current_profile_name
        self.window.history.record("https://news.example/article", "Morning article")
        self.window.history.record("https://shop.example/", "Shop")
        self.window.profile_manager.registry.start_pages.add_bookmark(
            profile, "https://docs.example/guide", "Reference guide"
        )
        palette = self.opened()

        def search(text):
            self.js(
                palette,
                "(() => { const q = document.getElementById('query'); q.value = "
                + repr(text)
                + "; q.dispatchEvent(new Event('input')); return true; })()",
            )
            return self.js(
                palette,
                "[...document.querySelectorAll('#results li')].map(li => "
                "[li.className.split(' ')[0], li.querySelector('.title').textContent])",
            )

        # Nothing typed: only tabs, not every visited page.
        self.assertEqual({kind for kind, _ in search("")}, {"tab"})
        self.assertIn(["history", "Morning article"], search("morning"))
        self.assertIn(["bookmark", "Reference guide"], search("guide"))
        self.assertEqual(
            [title for _, title in search("#")], ["Shop", "Morning article"]
        )
        self.assertEqual(search("*"), [["bookmark", "Reference guide"]])
        before = len(self.window.tabs)
        search("#morning")
        self.js(
            palette,
            "document.getElementById('query').dispatchEvent("
            "new KeyboardEvent('keydown', {key: 'Enter'})); true",
        )
        self.wait(lambda: len(self.window.tabs) == before + 1)
        self.assertEqual(
            self.window.tabs[self.window.current_tab_index].url().toString(),
            "https://news.example/article",
        )

    def test_native_palette_searches_history_with_the_same_prefixes(self):
        from browser.menus.command_palette import NativeCommandPalette

        self.window.history.record("https://news.example/article", "Morning article")
        palette = NativeCommandPalette(self.window)
        try:
            palette.present("#morn")
            texts = [
                palette.results.item(i).text() for i in range(palette.results.count())
            ]
            self.assertEqual(texts, ["History · Morning article"])
            palette.present("")
            texts = [
                palette.results.item(i).text() for i in range(palette.results.count())
            ]
            self.assertTrue(texts and all(t.startswith("Tab · ") for t in texts))
        finally:
            palette.hide()
            palette.deleteLater()

    def test_keyboard_shortcuts_move_between_tabs_from_a_web_page(self):
        window = self.window
        for _ in range(3):
            window._new_tab(url="about:blank")
        window._switch_tab(0)
        page = window.tabs[0]
        page.setFocus()
        self.app.processEvents()
        target = page.focusProxy() or page
        QTest.keyClick(target, Qt.Key.Key_Tab, Qt.KeyboardModifier.ControlModifier)
        self.wait(lambda: window.current_tab_index == 1)
        QTest.keyClick(
            window.tabs[1].focusProxy() or window.tabs[1],
            Qt.Key.Key_9,
            Qt.KeyboardModifier.ControlModifier,
        )
        self.wait(lambda: window.current_tab_index == len(window.tabs) - 1)
        window._jump_to_tab(1)
        self.assertEqual(window.current_tab_index, 0)
        window._cycle_tab(-1)
        self.assertEqual(window.current_tab_index, len(window.tabs) - 1)


if __name__ == "__main__":
    unittest.main()
