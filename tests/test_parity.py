"""Everyday browser basics: printing, new windows and quitting, full screen,
page source, searching a selection, dark websites, opening local files from
other apps, and becoming the default browser."""

import json
import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from PyQt6 import sip
from PyQt6.QtCore import QCoreApplication, QEvent, QUrl
from PyQt6.QtWebEngineCore import QWebEnginePage, QWebEngineSettings
from PyQt6.QtWidgets import QApplication, QMenu
from qt_test_support import WAIT_SECONDS, application, keep_directory

from browser.desktop import default_browser
from browser.desktop.single_instance import launch_urls
from browser.window.browser_window import BrowserWindow


class LaunchTests(unittest.TestCase):
    def test_local_files_and_web_addresses_are_passed_on(self):
        with tempfile.TemporaryDirectory() as directory:
            page = Path(directory) / "notes.html"
            page.write_text("<p>hi")
            urls = launch_urls(
                [
                    "https://example.org/",
                    str(page),
                    QUrl.fromLocalFile(str(page)).toString(),
                    str(Path(directory) / "missing.html"),
                    "--flag",
                    "javascript:alert(1)",
                    "ftp://example.org/",
                ]
            )
        local = QUrl.fromLocalFile(str(page.resolve())).toString()
        self.assertEqual(urls, ["https://example.org/", local, local])


class DefaultBrowserTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.env = patch.dict(os.environ, {"XDG_DATA_HOME": self.directory.name})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.directory.cleanup()

    def test_the_entry_handles_web_links_and_html_files(self):
        path = default_browser.ensure_entry()
        text = path.read_text()
        self.assertIn("MimeType=x-scheme-handler/http;x-scheme-handler/https;", text)
        self.assertIn("text/html;", text)
        self.assertIn("steed.svg", text)  # Steed's own icon.

    def test_making_it_default_uses_xdg_settings_then_xdg_mime(self):
        calls = []

        def run(command):
            calls.append(command)
            code = 1 if command[1] == "set" else 0
            return subprocess.CompletedProcess(command, code, "", "")

        tools = {
            "xdg-settings": "/usr/bin/xdg-settings",
            "xdg-mime": "/usr/bin/xdg-mime",
        }
        with (
            patch.object(default_browser.shutil, "which", side_effect=tools.get),
            patch.object(default_browser, "_run", side_effect=run),
        ):
            message = default_browser.make_default()
        self.assertIn("web links", message)
        self.assertEqual(
            calls[0],
            ["/usr/bin/xdg-settings", "set", "default-web-browser", "steed.desktop"],
        )
        self.assertEqual(
            calls[1][:3], ["/usr/bin/xdg-mime", "default", "steed.desktop"]
        )
        self.assertTrue(default_browser.entry_path().is_file())
        with (
            patch.object(default_browser.shutil, "which", return_value=None),
            self.assertRaises(OSError),
        ):
            default_browser.make_default()
        answer = subprocess.CompletedProcess([], 0, "steed.desktop\n", "")
        with (
            patch.object(default_browser.shutil, "which", side_effect=tools.get),
            patch.object(default_browser, "_run", return_value=answer),
        ):
            self.assertTrue(default_browser.is_default())


class WindowTests(unittest.TestCase):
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
        self.tab = self.window.tabs[self.window.current_tab_index]

    def tearDown(self):
        for window in list(QApplication.topLevelWidgets()):
            if isinstance(window, BrowserWindow) and not window._closing:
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

    def windows(self):
        return [
            w
            for w in QApplication.topLevelWidgets()
            if isinstance(w, BrowserWindow) and not w._closing and w.isVisible()
        ]

    def test_new_windows_links_in_new_windows_and_quit(self):
        self.window.new_window()
        self.assertEqual(len(self.windows()), 2)
        opened = self.tab.createWindow(QWebEnginePage.WebWindowType.WebBrowserWindow)
        self.assertEqual(len(self.windows()), 3)
        self.assertIsNot(opened.browser_window, self.window)
        # A background tab leaves the current tab in front.
        before = self.window.current_tab_index
        self.tab.createWindow(QWebEnginePage.WebWindowType.WebBrowserBackgroundTab)
        self.assertEqual(self.window.current_tab_index, before)
        self.assertEqual(len(self.window.tabs), 2)
        # The engine asks the page, not the view: a middle-click, Ctrl+click,
        # "Open Link in New Tab" or window.open() lands in a new tab too.
        page = self.tab.page()
        opened = page.createWindow(QWebEnginePage.WebWindowType.WebBrowserTab)
        self.assertIn(opened, [tab.page() for tab in self.window.tabs])
        self.assertEqual(len(self.window.tabs), 3)
        page.createWindow(QWebEnginePage.WebWindowType.WebBrowserBackgroundTab)
        self.assertEqual(len(self.window.tabs), 4)
        self.window.quit_steed()
        self.wait(lambda: not self.windows())

    def test_background_tabs_from_one_page_line_up_in_click_order(self):
        # Five links middle-clicked left to right lined up last-first
        # (everyday and power reviews, round 12). As in Chrome, each new
        # background tab goes after the last one opened from the same tab.
        window = self.window
        other = window._new_tab(url="about:blank", return_tab=True)
        window._switch_tab(window.tabs.index(self.tab))
        background = QWebEnginePage.WebWindowType.WebBrowserBackgroundTab
        opened = [self.tab.page().createWindow(background) for _ in range(3)]
        tabs = [next(t for t in window.tabs if t.page() is p) for p in opened]
        start = window.tabs.index(self.tab)
        self.assertEqual(window.tabs[start + 1 : start + 4], tabs)
        self.assertIs(window.tabs[window.current_tab_index], self.tab)
        self.assertIs(window.tabs[start + 4], other)
        # Another tab chosen and back: the next one goes beside the page again.
        window._switch_tab(window.tabs.index(other))
        window._switch_tab(window.tabs.index(self.tab))
        fresh = self.tab.page().createWindow(background)
        self.assertIs(window.tabs[start + 1].page(), fresh)

    def test_closing_a_window_leaves_the_windows_it_opened(self):
        second = self.window.new_window()
        incognito = second._open_window("search")
        self.window.close()
        self.wait(lambda: self.window._closing)
        self.app.processEvents()
        self.assertTrue(second.isVisible() and not second._closing)
        self.assertTrue(incognito.isVisible() and not incognito._closing)
        self.assertIsNone(second._opener)  # On its own now.
        second.close()
        self.assertTrue(incognito.isVisible() and not incognito._closing)

    def test_quitting_keeps_every_window_for_next_time(self):
        second = self.window.new_window()
        with patch.object(type(self.window.tab_manager), "release") as released:
            self.window.quit_steed()
            self.wait(lambda: not self.windows())
        self.assertTrue(all(c.kwargs.get("keep") for c in released.call_args_list))
        self.assertGreaterEqual(len(released.call_args_list), 2)
        self.assertTrue(second._closing)

    def test_print_full_screen_and_page_source(self):
        from PyQt6.QtPrintSupport import QPrintDialog

        self.tab.setHtml("<title>Doc</title><p>text", QUrl("https://doc.test/"))
        self.wait(lambda: self.tab.title() == "Doc")
        printed = []

        def fake_print(printer):
            printed.append(printer)
            self.tab.printFinished.emit(True)

        with (
            patch.object(
                QPrintDialog, "exec", return_value=QPrintDialog.DialogCode.Accepted
            ),
            patch.object(self.tab, "print", side_effect=fake_print),
        ):
            self.window.print_page(self.tab)
        self.assertEqual(len(printed), 1)
        self.assertIsNone(self.tab._printer)  # Kept only until the job ends.
        with patch.object(
            QPrintDialog, "exec", return_value=QPrintDialog.DialogCode.Rejected
        ):
            with patch.object(self.tab, "print") as never:
                self.window.print_page(self.tab)
            never.assert_not_called()
        self.window.toggle_full_screen()
        self.wait(self.window.isFullScreen)
        self.assertTrue(self.window.full_screen_action.isChecked())
        self.window.toggle_full_screen()
        self.wait(lambda: not self.window.isFullScreen())
        self.window.view_source()
        source = self.window.tabs[self.window.current_tab_index]
        self.wait(lambda: source.url().toString() == "view-source:https://doc.test/")

    def test_print_to_a_pdf_file_writes_the_pages_own_pdf(self):
        # Ctrl+P → Print to File (PDF) drew every page as a 1200 dpi picture:
        # an 83 MB PDF of a long recipe, and about half a gigabyte of memory
        # a page while it was made (everyday walk, round 18). It is the
        # engine's own PDF now, as Chrome's Save as PDF writes it.
        from PyQt6.QtPrintSupport import QPrintDialog, QPrinter

        self.tab.setHtml(
            "<title>Recipe</title><h1>Cookies</h1><p>Cream the butter.",
            QUrl("https://recipe.test/"),
        )
        self.wait(lambda: self.tab.title() == "Recipe")
        path = Path(self.directory.name) / "recipe.pdf"

        def to_a_file(dialog):
            printer = dialog.printer()
            printer.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
            printer.setOutputFileName(str(path))
            return QPrintDialog.DialogCode.Accepted

        with (
            patch.object(QPrintDialog, "exec", to_a_file),
            patch.object(self.tab, "print") as drawn,
        ):
            self.window.print_page(self.tab)
        drawn.assert_not_called()
        self.wait(lambda: "Saved “recipe.pdf”" in visible_notes(self.window))
        data = path.read_bytes()
        self.assertTrue(data.startswith(b"%PDF"))
        self.assertIn(b"/Font", data)  # Its words are text, not a picture.

    def test_print_to_file_saves_by_the_pages_title_in_downloads_and_says_where(self):
        # Sandbox walk, round 19: Print to File offered "/home/sandbox/", a
        # folder with no file name, and nothing said the PDF was saved (the
        # status bar is hidden unless asked for). As Chrome's Save as PDF:
        # the page's title in Downloads, never over a file, and a note
        # saying where it went.
        from PyQt6.QtPrintSupport import QPrintDialog, QPrinter
        from PyQt6.QtWidgets import QLineEdit

        from browser.downloads import download_manager

        self.tab.setHtml(
            "<title>Cookies: a recipe</title><p>Cream the butter.",
            QUrl("https://recipe.test/"),
        )
        self.wait(lambda: self.tab.title() == "Cookies: a recipe")
        downloads = download_manager.download_folder()
        offered = []

        def as_offered(dialog):
            field = dialog.findChild(QLineEdit, "filename")  # Output file.
            offered.append(Path(field.text()))
            # Nothing is written anywhere else (on X11 Qt's own was print.pdf
            # in the folder Steed was started from).
            self.assertEqual(offered[-1].parent, downloads)
            printer = dialog.printer()  # Print, as it was offered.
            printer.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
            printer.setOutputFileName(field.text())
            return QPrintDialog.DialogCode.Accepted

        for _ in range(2):
            with (
                patch.object(QPrintDialog, "exec", as_offered),
                patch.object(self.tab, "print") as drawn,
            ):
                self.window.print_page(self.tab)
            drawn.assert_not_called()
            path = offered[-1]
            self.wait(lambda path=path: path.exists() and path.stat().st_size)
            saved = f"Saved “{path.name}”"
            self.wait(lambda saved=saved: saved in visible_notes(self.window))
            note = visible_notes(self.window, bodies=True)[saved]
            self.assertEqual(note, f"In {downloads}. Click to show it in its folder.")
            # Said once (round 19's walk: the note, and "Saved ….pdf." again
            # at the window's foot from the hidden status bar).
            self.assertEqual(said_at_the_foot(self.window), "")
        first, second = offered
        self.assertEqual(first.name, "Cookies_ a recipe.pdf")
        self.assertNotEqual(second, first)  # Never over the first.
        self.assertTrue(second.name.startswith("Cookies_ a recipe ("))
        self.assertTrue(first.read_bytes().startswith(b"%PDF"))

    def test_search_a_selection_and_dark_websites(self):
        class Request:
            def selectedText(self):
                return "  tide   pools  "

        menu = QMenu()
        # The engine's Copy (found by what it does, whatever it is called).
        menu.addAction(self.tab.page().action(QWebEnginePage.WebAction.Copy))
        self.window._add_search_item(menu, self.tab, Request())
        # Right after Copy, as in Chrome.
        action = menu.actions()[1]
        self.assertEqual(action.text(), "Search DuckDuckGo for “tide pools”")
        action.trigger()
        searched = self.window.tabs[self.window.current_tab_index].url()
        self.assertEqual(searched.host(), "www.duckduckgo.com")
        self.assertEqual(searched.query(), "q=tide pools")
        dark = QWebEngineSettings.WebAttribute.ForceDarkMode
        self.assertFalse(self.tab.settings().testAttribute(dark))
        self.window.config.set("dark_pages", True)
        self.window._settings_changed()
        self.assertTrue(all(t.settings().testAttribute(dark) for t in self.window.tabs))
        self.assertTrue(
            self.window._new_tab(return_tab=True).settings().testAttribute(dark)
        )

    def test_the_bookmarks_bar(self):
        from browser.bookmarks.bookmarks_bar import items_of

        self.assertEqual(
            items_of(
                [
                    {"title": "A", "url": "https://a.test/"},
                    {"title": "Docs", "url": "https://d.test/", "folder": "Work"},
                    {"title": "B", "url": "https://b.test/"},
                    {"title": "Qt", "url": "https://q.test/", "folder": "Work"},
                    {"title": "", "url": ""},
                ]
            ),
            [
                ("link", "A", "https://a.test/"),
                (
                    "folder",
                    "Work",
                    [("Docs", "https://d.test/"), ("Qt", "https://q.test/")],
                ),
                ("link", "B", "https://b.test/"),
            ],
        )
        bar = self.window.bookmarks_bar
        self.assertFalse(bar.isVisible())  # Off until you want it.
        pages = self.window.profile_manager.registry.start_pages
        name = self.window.profile_manager.current_profile_name
        pages.add_bookmark(name, "https://a.test/", "A")
        self.window.bookmarks_bar_action.trigger()
        self.assertTrue(bar.isVisible())
        self.assertTrue(self.window.config.get("bookmarks_bar"))
        self.wait(lambda: [b.text() for b in bar.buttons] == ["A"])
        pages.add_bookmark(name, "https://b.test/", "B", folder="Work")
        self.wait(lambda: [b.text() for b in bar.buttons] == ["A", "Work ▾"])
        with patch.object(self.window, "_navigate_tab_to_url") as went:
            bar.buttons[0].click()
        went.assert_called_once_with(self.tab, "https://a.test/")
        before = len(self.window.tabs)
        bar.opened.emit("https://a.test/", "tab")
        self.assertEqual(len(self.window.tabs), before + 1)
        self.window.bookmarks_bar_action.trigger()
        self.assertFalse(bar.isVisible())

    def test_bookmarks_open_where_their_click_asks(self):
        # Middle-clicking News ▸ BBC News in a folder's menu loaded it over
        # the page (everyday review, round 10). As in Chrome: a middle-click
        # or Ctrl+click opens a bookmark in a tab behind this one, at the
        # end of the strip, and Shift+click in a new window, on the bar and
        # in its folders' menus alike.
        from PyQt6.QtCore import QPoint, Qt
        from PyQt6.QtTest import QTest

        window = self.window
        pages = window.profile_manager.registry.start_pages
        name = window.profile_manager.current_profile_name
        pages.add_bookmark(name, "https://a.test/", "A")
        pages.add_bookmark(name, "https://bbc.test/", "BBC News", folder="News")
        window.bookmarks_bar_action.trigger()
        bar = window.bookmarks_bar
        self.wait(lambda: [b.text() for b in bar.buttons] == ["A", "News ▾"])
        here = window.tabs[window.current_tab_index]
        middle, left = Qt.MouseButton.MiddleButton, Qt.MouseButton.LeftButton
        control = Qt.KeyboardModifier.ControlModifier

        def opens_behind(click):
            before = list(window.tabs)
            with patch.object(window, "_navigate_tab_to_url") as went:
                click()
            went.assert_not_called()  # Not over the page in front.
            self.assertEqual(window.tabs[: len(before)], before)
            self.assertEqual(len(window.tabs), len(before) + 1)
            self.assertIs(window.tabs[window.current_tab_index], here)

        button = bar.buttons[0]
        opens_behind(lambda: QTest.mouseClick(button, middle))
        opens_behind(lambda: QTest.mouseClick(button, left, control))
        menu = bar.buttons[1].menu()
        for click in (middle, left):
            menu.popup(QPoint(0, 0))
            self.wait(menu.isVisible)
            point = menu.actionGeometry(menu.actions()[0]).center()
            held = control if click == left else Qt.KeyboardModifier.NoModifier
            opens_behind(
                lambda click=click, held=held, point=point: QTest.mouseClick(
                    menu, click, held, point
                )
            )
        # Shift+click: a new window of this profile; a plain click: here.
        with patch.object(window, "_open_window", return_value=None) as opened:
            QTest.mouseClick(button, left, Qt.KeyboardModifier.ShiftModifier)
        opened.assert_called_once_with(name, states=[])
        with patch.object(window, "_navigate_tab_to_url") as went:
            QTest.mouseClick(button, left)
        went.assert_called_once_with(here, "https://a.test/")

    def test_the_bookmarks_bar_shows_on_new_tab_until_you_choose(self):
        # With nothing imported the bar was hidden, so "missing" (ai review).
        # As in Chrome and Firefox it shows on New Tab until you choose, and
        # empty it says where bookmarks come from and offers to import them.
        window, bar = self.window, self.window.bookmarks_bar
        self.assertIsNone(window.config.get("bookmarks_bar"))
        page = window._new_tab(url="about:blank", return_tab=True)
        self.wait(lambda: bar.isHidden())
        newtab = window._new_tab(url="steed:newtab", return_tab=True)
        self.wait(lambda: bar.isVisible())
        self.assertTrue(bar.import_button.isVisible())
        # Short: how to bookmark, then Import (a whole sentence of help read
        # as wordy, ai review r11); the rest is the hint's tooltip.
        self.assertEqual(bar.empty.text(), "Press Ctrl+D to bookmark a page")
        self.assertIn(
            "Bookmarks bar (Ctrl+Shift+B) shows the bar on every page",
            bar.empty.toolTip(),
        )
        # Readable on the toolbar, glass over a photo too (it was faint grey).
        self.assertIn(window.address_bar.colors["muted"], bar.styleSheet())
        asked = []
        bar.import_requested.connect(lambda: asked.append(True))
        bar.import_button.click()
        self.assertEqual(asked, [True])
        window._switch_tab(window.tabs.index(page))
        self.assertTrue(bar.isHidden())
        # On (Ctrl+Shift+B): every page; off again: none, New Tab too.
        window.bookmarks_bar_action.trigger()
        self.assertTrue(bar.isVisible())
        self.assertNotIn("every page", bar.empty.toolTip())
        window.bookmarks_bar_action.trigger()
        window._switch_tab(window.tabs.index(newtab))
        self.assertTrue(bar.isHidden())

    def test_the_bookmarks_bar_shows_always_on_new_tab_only_or_never(self):
        # Power review, round 12: the bar showed on New Tab and in incognito
        # but not on other pages, and there was no setting for it. View →
        # Bookmarks Bar (and the bar's right-click) offers the three choices,
        # as Firefox does; every window follows, incognito too.
        window, bar = self.window, self.window.bookmarks_bar
        view = next(a.menu() for a in window.menuBar().actions() if a.text() == "View")
        choices = next(a.menu() for a in view.actions() if a.text() == "Bookmarks bar")
        labels = [a.text() for a in choices.actions()]
        self.assertEqual(
            labels,
            [
                "Always show bookmarks bar",
                "Show bookmarks bar on New Tab only",
                "Never show bookmarks bar",
            ],
        )

        def ticked():
            return [a.text() for a in choices.actions() if a.isChecked()]

        self.assertEqual(ticked(), ["Show bookmarks bar on New Tab only"])
        page = window._new_tab(url="about:blank", return_tab=True)
        newtab = window._new_tab(url="steed:newtab", return_tab=True)
        self.wait(lambda: bar.isVisible())
        choices.actions()[0].trigger()  # Always.
        self.assertEqual(ticked(), ["Always show bookmarks bar"])
        window._switch_tab(window.tabs.index(page))
        self.assertTrue(bar.isVisible())
        incognito = window._open_window("search")
        try:
            self.assertTrue(incognito.bookmarks_bar.isVisible())
            choices.actions()[2].trigger()  # Never, New Tab too, everywhere.
            self.assertTrue(bar.isHidden())
            self.assertTrue(incognito.bookmarks_bar.isHidden())
            window._switch_tab(window.tabs.index(newtab))
            self.assertTrue(bar.isHidden())
            self.assertFalse(window.config.get("bookmarks_bar"))
            # New Tab only, chosen: kept so, an import doesn't change it.
            choices.actions()[1].trigger()
            self.assertEqual(ticked(), ["Show bookmarks bar on New Tab only"])
            self.wait(lambda: bar.isVisible())
            window.bookmarks_imported(3)
            self.assertEqual(window.config.get("bookmarks_bar"), "newtab")
            window._switch_tab(window.tabs.index(page))
            self.assertTrue(bar.isHidden())
            # Incognito follows: its New Tab shows the bar.
            self.wait(lambda: incognito.bookmarks_bar.isVisible())
            # The bar's own right-click offers them too.
            menu = window._bookmarks_bar_menu()
            self.assertIn(
                "Never show bookmarks bar", [a.text() for a in menu.actions()]
            )
        finally:
            incognito.close()

    def test_incognito_shows_the_bookmarks_of_the_profile_it_came_from(self):
        pages = self.window.profile_manager.registry.start_pages
        name = self.window.profile_manager.current_profile_name
        self.window.bookmarks_bar_action.trigger()  # The bar on, everywhere.
        incognito = self.window._open_window("search")  # Ctrl+Shift+N
        bar = incognito.bookmarks_bar
        self.assertTrue(bar.isVisible())
        pages.add_bookmark(name, "https://a.test/", "A")
        self.wait(lambda: [b.text() for b in bar.buttons] == ["A"])
        self.assertFalse(bar.empty.isVisible())
        # They open in the incognito window.
        before = len(incognito.tabs)
        bar.opened.emit("https://a.test/", "tab")
        self.assertEqual(len(incognito.tabs), before + 1)
        incognito.close()

    def test_incognito_says_whose_bookmarks_it_shows(self):
        # Its New Tab said it "belongs to none of your profiles" beside Work's
        # bookmarks, which read as a leak (power, round 10): as in Chrome it
        # shows the bookmarks of the profile it came from, and says so.
        from browser.newtab.start_pages import incognito_note, profile_title

        self.assertNotIn("belongs to none of your profiles", incognito_note())
        self.assertIn("profile you opened it from", incognito_note())
        title = profile_title(self.window.profile_manager.current_profile_name)
        self.window.bookmarks_bar_action.trigger()  # The bar on, everywhere.
        incognito = self.window._open_window("search")  # Ctrl+Shift+N
        try:
            badge = incognito.address_bar.profile_btn.toolTip()
            self.assertIn(f"Bookmarks: {title}'s", badge)
            self.assertIn(f"{title}'s bookmarks", incognito.bookmarks_bar.toolTip())
            # Not in a window of the profile itself.
            self.assertEqual(self.window.bookmarks_bar.toolTip(), "")
        finally:
            incognito.close()

    def test_a_bookmark_made_in_incognito_is_kept_in_the_profile_it_came_from(self):
        from browser.bookmarks.bookmarks_dialog import BookmarkDialog
        from browser.newtab.start_pages import profile_title

        pages = self.window.profile_manager.registry.start_pages
        name = self.window.profile_manager.current_profile_name
        self.window.bookmarks_bar_action.trigger()
        incognito = self.window._open_window("search")  # Ctrl+Shift+N
        incognito.address_bar.set_url("https://b.test/")
        star = incognito.address_bar.star_action
        self.assertNotIn("Edit", star.toolTip())
        with patch.object(
            BookmarkDialog,
            "exec",
            lambda dialog: (dialog.save(), dialog.result())[1],
        ):
            incognito._edit_bookmark("https://b.test/", "B")  # Ctrl+D
        # Kept with the profile's bookmarks, and said so.
        self.assertIn(
            "https://b.test/", [b["url"] for b in pages.state(name)["bookmarks"]]
        )
        self.assertEqual(pages.state("search")["bookmarks"], [])
        self.assertEqual(
            incognito.status_bar.currentMessage(),
            f"Saved to {profile_title(name)}'s bookmarks.",
        )
        # The bar and the star follow.
        bar = incognito.bookmarks_bar
        self.wait(lambda: [b.text() for b in bar.buttons] == ["B"])
        self.wait(lambda: "Edit" in star.toolTip())
        incognito.close()

    def test_spell_check_follows_the_setting(self):
        from browser.engine import spellcheck

        registry = self.window.profile_manager.registry
        folder = Path(self.directory.name) / "dicts"
        folder.mkdir()
        with patch.object(spellcheck, "folder", return_value=folder):
            spell = registry.spellcheck
            spell.where = folder
            with patch.object(spell, "fetch") as fetch:
                self.window.config.set("spellcheck_language", "en-GB")
                registry.apply_spellcheck()
                fetch.assert_called_once_with("en-GB")  # Not here yet: download.
            (folder / "en-GB.bdic").write_bytes(b"BDic")
            registry.apply_spellcheck()
            profile = registry.profiles[
                self.window.profile_manager.current_profile_name
            ]
            self.assertTrue(profile.isSpellCheckEnabled())
            self.assertEqual(profile.spellCheckLanguages(), ["en-GB"])
            self.window.config.set("spellcheck_language", "")
            registry.apply_spellcheck()
            self.assertFalse(profile.isSpellCheckEnabled())
        self.assertEqual(
            spellcheck.newest(
                ["en-US-10-1.bdic", "en-US-10-2.bdic", "en-USX-1-1.bdic"], "en-US"
            ),
            "en-US-10-2.bdic",
        )

    def test_agents_menu_puts_everyday_items_first_and_says_what_each_does(self):
        from browser.menus.command_palette import menu_commands
        from browser.menus.menu_layout import label

        # Seventeen items were too many for two reviewers: the Agents menu
        # keeps what people use every day, and the rest is in Settings →
        # Agents, still in the command palette and keeping its shortcuts.
        menu = self.window._layout_menus["agents"]
        top = [a for a in menu.actions() if not a.isSeparator() and a.isVisible()]
        labels = [label(a) for a in top]
        self.assertEqual(
            labels,
            [
                "Agent sidebar",
                "Ask about this page",
                "Give tab control…",
                "Watches…",
                "Automations",
                "Agent activity",
                "Pause all agents",
                "What can my assistant do?",
                "Agent settings…",
            ],
        )
        found = {
            text: path
            for path, text, _action in menu_commands(self.window._layout_menus)
        }
        moved = (
            "Agents in a tab",
            "Skills",
            "Agent dashboards",
            "Website chats",
            "Add an assistant…",
            "Agent permissions…",
            "Approvals…",
            "App connections…",
            "Agent file library…",
            "Agent connection setup…",
            "Enable local agent access",
        )
        for name in moved:
            with self.subTest(name=name):
                self.assertNotIn(name, labels)
                if name in ("Skills", "Website chats"):
                    continue  # Sub-menus: the palette lists what is in them.
                self.assertEqual(found.get(name), "Agents › Agent settings")
        self.assertIn(self.window.file_library_action, self.window.actions())
        self.assertIn(self.window.agent_access_action, self.window.actions())
        # Quick jobs' assistant is chosen in Settings → Agents, not a menu.
        self.assertFalse(hasattr(self.window, "helper_menu"))
        # Agent Settings… opens Settings on Agents, which lists the rest.
        agent_settings = next(a for a in top if label(a) == "Agent settings…")
        with patch.object(self.window, "_open_settings") as opened:
            agent_settings.trigger()
        opened.assert_called_once_with("agents")
        # "Data Panels" said nothing to reviewers: they are the agent's
        # dashboards. A shortcut kept under the old name still works, and the
        # command palette still finds them by it.
        from browser.menus import shortcuts
        from browser.menus.command_palette import keywords
        from browser.surfaces.management_pages import page_title

        self.assertNotIn("Data Panels", labels)
        self.window.config.set("shortcuts", {"Data Panels": "Ctrl+Alt+D"})
        self.assertEqual(
            shortcuts.overrides(self.window.config), {"agent_dashboards": "Ctrl+Alt+D"}
        )
        self.window.config.set("shortcuts", {})
        self.assertIn("data panels", keywords("Agent dashboards"))
        self.assertEqual(page_title("panels"), "Agent dashboards")
        # Only lists (your skills, automations, chats, helpers) open further.
        self.assertLessEqual(
            {label(a) for a in top if a.menu() is not None},
            {"Skills", "Automations", "Website chats"},
        )

        # Approving every request is not one click away in any menu.
        def every(actions):
            for action in actions:
                yield action
                if action.menu() is not None:
                    yield from every(action.menu().actions())

        self.assertNotIn(self.window.auto_approval_action, list(every(menu.actions())))
        for action in top:
            if not action.isSeparator():
                with self.subTest(item=action.text()):
                    self.assertTrue(action.statusTip())


def visible_notes(window, bodies=False):
    """The notes showing in a window's top-right corner: their titles (with
    their words, as a dict, with bodies)."""
    shown = [
        toast
        for toast in getattr(window, "_toasts", None) or ()
        if not sip.isdeleted(toast) and toast.isVisible()
    ]
    if bodies:
        return {toast.title.text(): toast.body.text() for toast in shown}
    return [toast.title.text() for toast in shown]


def said_at_the_foot(window):
    """What the status line's note at the window's foot shows, if it shows."""
    label = window.status_overlay.label
    return label.text() if label.isVisible() else ""


STAND_IN = """#!{python}
import json, pathlib, shutil, sys
out = pathlib.Path({out!r})
(out / "argv.json").write_text(json.dumps(sys.argv))
if {fail!r}:
    print("lp: The printer or class does not exist.")
    sys.exit(1)
shutil.copy(sys.argv[-1], out / "printed.pdf")
"""


def stand_in_printer(folder, fail=False):
    """A stand-in print command (never a real printer): it keeps what it was
    given in folder."""
    import sys

    out = Path(folder)
    out.mkdir(parents=True, exist_ok=True)
    script = out / "lp"
    python = getattr(sys, "_base_executable", sys.executable)
    script.write_text(STAND_IN.format(python=python, out=str(out), fail=fail))
    script.chmod(0o755)
    return script


class PrinterTests(unittest.TestCase):
    """Ctrl+P to a printer: the engine's own PDF to the print system, with
    the dialog's choices, as Chrome and Firefox print on Linux. Drawn by the
    engine, every page was a 1200 dpi picture: about half a gigabyte of
    memory a page (everyday walk, round 18)."""

    @classmethod
    def setUpClass(cls):
        cls.app = application()

    tearDown = WindowTests.tearDown
    wait = WindowTests.wait

    def setUp(self):
        from browser.page_tools import printing

        WindowTests.setUp(self)
        self.out = Path(self.directory.name) / "printed"
        self.lp = patch.object(printing, "LP", str(stand_in_printer(self.out)))
        self.lp.start()
        self.addCleanup(self.lp.stop)
        self.tab.setHtml(
            "<title>Recipe</title><h1>Cookies</h1><p>Cream the butter.",
            QUrl("https://recipe.test/"),
        )
        self.wait(lambda: self.tab.title() == "Recipe")

    def print_with(self, choose=None, duplex=None):
        """Print the tab, the dialog answered by choose(printer), on a
        printer the dialog calls "Steed test printer" (two-sided as duplex
        says: a printer that can't, as the PDF engine here, keeps none)."""
        from PyQt6.QtPrintSupport import QPrintDialog, QPrinter

        def answer(dialog):
            if choose is not None:
                choose(dialog.printer())
            return QPrintDialog.DialogCode.Accepted

        native = QPrinter.OutputFormat.NativeFormat
        with (
            patch.object(QPrintDialog, "exec", answer),
            patch.object(QPrinter, "outputFormat", return_value=native),
            patch.object(QPrinter, "printerName", return_value="Steed test printer"),
            patch.object(
                QPrinter,
                "duplex",
                return_value=duplex or QPrinter.DuplexMode.DuplexNone,
            ),
            patch.object(self.tab, "print") as drawn,
        ):
            self.window.print_page(self.tab)
        return drawn

    def sent(self):
        return json.loads((self.out / "argv.json").read_text())

    def notes(self):
        return visible_notes(self.window)

    def test_a_printer_gets_the_pages_pdf_with_the_dialogs_choices(self):
        import re

        from PyQt6.QtGui import QPageLayout, QPageSize
        from PyQt6.QtPrintSupport import QPrinter

        def choose(printer):
            printer.setCopyCount(2)
            printer.setCollateCopies(True)
            printer.setColorMode(QPrinter.ColorMode.GrayScale)
            printer.setPageSize(QPageSize(QPageSize.PageSizeId.A5))
            printer.setPageOrientation(QPageLayout.Orientation.Landscape)

        drawn = self.print_with(choose, QPrinter.DuplexMode.DuplexLongSide)
        drawn.assert_not_called()  # No page drawn as a picture.
        # Said once, in a note (the status bar is hidden unless asked for).
        self.wait(lambda: "Sent “Recipe” to Steed test printer." in self.notes())
        self.assertEqual(said_at_the_foot(self.window), "")
        argv = self.sent()
        self.assertEqual(argv[1:5], ["-d", "Steed test printer", "-t", "Recipe"])
        options = [argv[i + 1] for i, word in enumerate(argv) if word == "-o"]
        for option in (
            "media=A5",
            "copies=2",
            "Collate=True",
            "sides=two-sided-long-edge",
            "landscape",
            "print-color-mode=monochrome",
        ):
            self.assertIn(option, options)
        data = (self.out / "printed.pdf").read_bytes()
        self.assertTrue(data.startswith(b"%PDF"))
        self.assertIn(b"/Font", data)  # Its words are text, not a picture.
        # On the paper chosen, turned as chosen: A5 across (595 x 420 points).
        width, height = map(
            float, re.search(rb"/MediaBox \[0 0 ([\d.]+) ([\d.]+)\]", data).groups()
        )
        self.assertAlmostEqual(width, 595.3, delta=1)
        self.assertAlmostEqual(height, 419.5, delta=1)
        # The PDF was only kept while it printed.
        self.wait(lambda: not Path(argv[-1]).parent.exists())

    def test_the_print_systems_refusal_is_said_in_its_own_words(self):
        from browser.page_tools import printing

        failing = stand_in_printer(self.out, fail=True)
        with patch.object(printing, "LP", str(failing)):
            self.print_with()
            self.wait(lambda: (self.out / "argv.json").exists())
            self.wait(
                lambda: (
                    "The page could not be printed: lp: The printer or class"
                    " does not exist." in self.notes()
                )
            )
        self.assertEqual(said_at_the_foot(self.window), "")
        self.wait(lambda: not Path(self.sent()[-1]).parent.exists())

    def test_your_own_print_command_gets_the_pdf(self):
        self.window.config.set("print_with", "command")
        self.window.config.set(
            "print_command",
            f"{stand_in_printer(self.out)} --on {{printer}} -n {{copies}} {{file}}",
        )
        self.print_with(lambda printer: printer.setCopyCount(3))
        self.wait(lambda: "Sent “Recipe” to Steed test printer." in self.notes())
        argv = self.sent()
        self.assertEqual(argv[1:5], ["--on", "Steed test printer", "-n", "3"])
        self.assertTrue(argv[-1].endswith("page.pdf"))
        self.assertTrue((self.out / "printed.pdf").read_bytes().startswith(b"%PDF"))

    def test_pages_drawn_as_pictures_are_drawn_at_300_dpi(self):
        # Chosen (for a printer that mis-prints PDFs), or with no lp on the
        # computer: Qt WebEngine's own way, at 300 dpi rather than 1200.
        from browser.page_tools import printing

        self.window.config.set("print_with", "pictures")
        drawn = self.print_with()
        (printer,) = drawn.call_args.args
        self.assertEqual(printer.resolution(), printing.PICTURE_DPI)
        self.assertFalse((self.out / "argv.json").exists())
        self.window.config.set("print_with", "pdf")
        with patch.object(printing, "LP", "/nonexistent/steed-lp"):
            drawn = self.print_with()
        drawn.assert_called_once()
        self.assertFalse((self.out / "argv.json").exists())

    def test_the_dialogs_own_cups_options_go_with_the_job(self):
        # Pages per sheet, odd or even pages, the printer's Properties: Qt
        # keeps them on the printer's engine; its choice of sides wins too.
        from PyQt6.QtPrintSupport import QPrinter

        from browser.page_tools import printing

        class Engine:
            def property(self, key):
                return ["number-up", "2", "page-set", "odd", "sides", "one-sided"]

        printer = QPrinter()
        with (
            patch.object(printer, "printEngine", return_value=Engine()),
            patch.object(
                printer, "duplex", return_value=QPrinter.DuplexMode.DuplexLongSide
            ),
        ):
            options = dict(printing.job_options(printer))
        self.assertEqual(options["number-up"], "2")
        self.assertEqual(options["page-set"], "odd")
        self.assertEqual(options["sides"], "one-sided")
        self.assertEqual(options["print-color-mode"], "color")


if __name__ == "__main__":
    unittest.main()
